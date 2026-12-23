import io
import json
import os
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from test_advice_api import AdviceApiTests
from test_host_control import HostControlTests
from test_task_api import BASE
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.host_ai import HostAiConnection
from src.dental_detection.host_control_files import control_bucket
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class HostAiTests(AdviceApiTests):
    cli = HostControlTests.cli

    def setUp(self):
        super().setUp()
        profile = patch.dict(os.environ, LOCALAPPDATA=str(self.root / 'synthetic-local-profile'))
        profile.start()
        self.addCleanup(profile.stop)
        restart = patch('src.dental_detection.workspace_maintenance._restart_target', '')
        restart.start()
        self.addCleanup(restart.stop)
        self.config = ApiConfig(host_control=True, launch_workspace=str(self.root))

    def hidden_cli(self, args, prompt, expected=0):
        from scripts.host_maintenance import main
        output, error = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['host_maintenance.py', '--workspace', str(self.root), *args]), \
                patch('src.dental_detection.host_credentials.prompt_key', prompt), \
                redirect_stdout(output), redirect_stderr(error):
            self.assertEqual(main(), expected)
        return json.loads(output.getvalue()), output.getvalue() + error.getvalue()

    def test_bi113_private_key_save_retry_reopen_and_session_only_key(self):
        saved_key, temporary_key = 'synthetic-dpapi-key-for-test', 'synthetic-session-only-key'
        calls, probes = [], []
        def generated(settings, messages, **kwargs):
            calls.append((settings.api_key, settings.base_url, settings.model, settings.task_model))
            return 'synthetic host-configured reply'
        def probed(settings, messages, **kwargs):
            probes.append((settings.api_key, settings.model, messages, kwargs))
            return 'synthetic provider output containing ' + saved_key
        args = ['ai-configure', '--expected-revision', '0', '--enabled', 'yes',
            '--base-url', 'https://configured.invalid/v1', '--model', 'configured-model',
            '--task-model', 'configured-helper', '--save-key']
        settings = self.ai_settings
        with patch('src.dental_detection.services.advice_engine.chat_completion', side_effect=generated), \
                patch('src.dental_detection.host_ai_probe.chat_completion', side_effect=probed):
            with api_runtime(self.root, self.config, passwords=self.passwords, settings_provider=settings) as app:
                # Recover from an atomic publication failure without changing selection.
                with patch('src.dental_detection.host_ai.publish', side_effect=OSError('synthetic publish failure')):
                    failed, failed_output = self.hidden_cli(args, Mock(return_value=saved_key), expected=1)
                self.assertEqual(failed['status'], 'failed')
                self.assertIsNone(HostAiConnection(self.root).read(self.owner))
                accepted, output = self.hidden_cli(args, Mock(return_value=saved_key))
                retry, retry_output = self.hidden_cli(['--request-id', accepted['request_id'], '--run-id', accepted['run_id'], *args],
                    Mock(side_effect=AssertionError('Retry must not ask for or encrypt a new key')))
                self.assertEqual(retry, accepted)
                status = self.cli('ai-status')
                self.assertTrue(status['has_saved_key'])
                self.assertEqual(status['revision'], 1)
                self.assertNotIn('protected_key', status['connection'])
                for text in (failed_output, output, retry_output, json.dumps(status)):
                    self.assertNotIn(saved_key, text)
                bucket = control_bucket(self.root)
                for path in bucket.rglob('*.json'):
                    self.assertNotIn(saved_key, path.read_text(encoding='utf-8'))
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    response = client.post('/api/v1/patients', headers={**headers, 'Idempotency-Key': 'must-restart'}, json={'display_name':'blocked'})
                    self.assertEqual(response.status_code, 409)
                self.assertEqual(calls, [])
            with patch('src.dental_detection.workspace_maintenance._restart_target', ''):
                with api_runtime(self.root, self.config, passwords=self.passwords, settings_provider=settings) as app:
                    probe_args = ['ai-test', '--expected-revision', '1', '--target', 'task']
                    tested = self.cli(*probe_args)
                    probe_retry = self.cli('--request-id', tested['request_id'], '--run-id', tested['run_id'], *probe_args)
                    self.assertEqual(probe_retry, tested)
                    self.assertEqual(tested['result']['connected'], True)
                    self.assertEqual(set(tested['result']), {'connected', 'target', 'configuration_revision', 'code', 'elapsed_ms'})
                    self.assertEqual(probes, [(saved_key, 'configured-helper', [{'role':'user', 'content':'请只回复 OK'}],
                        {'temperature':0, 'max_tokens':8, 'request_retries':0})])
                    self.assertNotIn(saved_key, json.dumps(tested))
                    self.assertNotIn('synthetic provider output', json.dumps(tested))
                    with TestClient(app, base_url=BASE) as client:
                        headers = self.login(client)
                        accepted_advice = self.submit_advice(client, headers, self.advice_body(mode='ai'), 'saved-host-key')
                        self.assertEqual(self.wait_advice(client, accepted_advice['advice_id'])['provider'], 'ai')
                        self.assertEqual(calls[-1], (saved_key, 'https://configured.invalid/v1', 'configured-model', 'configured-helper'))
                    archive = create_workspace_backup(str(self.root))
                    with ZipFile(archive) as package:
                        self.assertFalse(any('ai-connection' in name for name in package.namelist()))
                        for name in package.namelist():
                            self.assertNotIn(saved_key.encode(), package.read(name))
                    with TemporaryDirectory() as temporary:
                        target = Path(temporary) / 'restored'
                        restore_workspace_backup(archive, target, str(self.root))
                        self.assertIsNone(HostAiConnection(target).read(self.owner))
                        self.assertEqual(HostAiConnection(self.root).status()['revision'], 1)
                    switched = self.cli('ai-configure', '--expected-revision', '1', '--enabled', 'yes',
                        '--base-url', 'https://configured.invalid/v1', '--model', 'configured-model', '--prompt-key')
                    self.assertEqual(switched['result']['revision'], 2)
                    self.assertFalse(HostAiConnection(self.root).status()['has_saved_key'])
            prompt = Mock(return_value=temporary_key)
            with patch('src.dental_detection.workspace_maintenance._restart_target', ''):
                with api_runtime(self.root, self.config, passwords=self.passwords, settings_provider=settings, credential_prompt=prompt) as app:
                    with TestClient(app, base_url=BASE) as client:
                        headers = self.login(client)
                        accepted_advice = self.submit_advice(client, headers, self.advice_body(mode='ai'), 'session-host-key')
                        self.assertEqual(self.wait_advice(client, accepted_advice['advice_id'])['provider'], 'ai')
                        self.assertEqual(calls[-1][0], temporary_key)
                    prompt.assert_called_once_with()
                for path in bucket.rglob('*.json'):
                    self.assertNotIn(temporary_key, path.read_text(encoding='utf-8'))
                # No startup prompt means no ephemeral key and no old-key fallback.
                with api_runtime(self.root, self.config, passwords=self.passwords, settings_provider=settings) as app:
                    unavailable, _ = self.hidden_cli(['ai-test', '--expected-revision', '2'],
                        Mock(side_effect=AssertionError('Probe must not ask for a new key')), expected=1)
                    self.assertFalse(unavailable['result']['connected'])
                    self.assertEqual(unavailable['result']['code'], 'ai_unavailable')
                    with TestClient(app, base_url=BASE) as client:
                        headers = self.login(client)
                        accepted_advice = self.submit_advice(client, headers, self.advice_body(mode='ai'), 'no-session-key')
                        result = self.wait_advice(client, accepted_advice['advice_id'])
                        self.assertEqual(result['provider'], 'local')
                        self.assertEqual(result['warning_code'], 'ai_unavailable')
                self.assertEqual(len(calls), 2)
                self.assertEqual(len(probes), 1)
                for path in bucket.rglob('*.json'):
                    text = path.read_text(encoding='utf-8')
                    self.assertNotIn(saved_key, text)
                    self.assertNotIn(temporary_key, text)
                    self.assertNotIn('synthetic provider output', text)
