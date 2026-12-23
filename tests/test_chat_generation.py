import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from test_versioned_conversations import VersionedConversationTests
from test_task_api import BASE
from test_advice_api import TOKEN
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.services.conversation_generation import ConversationGeneration
from src.dental_detection.services.versioned_conversations import VersionedConversations
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class ChatGenerationTests(VersionedConversationTests):
    def wait_chat(self, client, identity):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            response = client.get('/api/v1/conversations/' + identity)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            if result['generation']['status'] not in {'queued', 'running', 'cancelling'}:
                return result
            time.sleep(0.02)
        self.fail('Chat generation did not finish')

    def test_bi111_old_context_send_cancel_retry_and_backup(self):
        entered, release = Event(), Event()
        calls = []
        settings = self.ai_settings()
        settings.auto_save = False
        settings.history_limit = 1
        settings.title_generation_mode = 'AI 自动生成'
        metadata_calls = []
        def metadata_completion(config, messages, **options):
            metadata_calls.append((config.task_model, messages, {**options, "configured_tokens": config.task_max_tokens}))
            if len(metadata_calls) == 1:
                return '{"title":"旧结果解读"}'
            if len(metadata_calls) == 3:
                raise RuntimeError('Synthetic followup failure')
            return '{"follow_ups":["还需补充什么信息？","优先复核哪里？"]}'
        def completion(config, messages, **options):
            calls.append((config.custom_prompt, messages, options))
            if len(calls) == 1:
                entered.set()
                if not release.wait(10):
                    raise RuntimeError('Synthetic generation not released')
            if len(calls) == 2:
                settings.followup_click_action = '直接发送'
            if len(calls) == 4:
                raise RuntimeError('Synthetic rewrite failure')
            return 'synthetic reply'
        with patch('src.dental_detection.services.chat_engine.chat_completion', side_effect=completion), \
                patch('src.dental_detection.chat_automation.chat_completion', side_effect=metadata_completion), \
                api_runtime(self.root, passwords=self.passwords, settings_provider=lambda: settings) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                preferences = client.get('/api/v1/settings').json()
                preference_body = {key: preferences[key] for key in ('detection','viewing','advice','chat')}
                preference_body.update(expected_revision=preferences['revision'])
                preference_body['chat'].update(task_max_tokens=240)
                saved_preferences = client.put('/api/v1/settings', headers={**headers, 'Idempotency-Key': 'chat-preferences'}, json=preference_body)
                self.assertEqual(saved_preferences.status_code, 200, saved_preferences.text)
                created = self.create_context(client, headers, self.conversation_body(title=''))
                identity = created['conversation_id']
                route = '/api/v1/conversations/' + identity
                self.commit(client, headers, self.edited_boxes())
                self.assertTrue(client.get(route).json()['stale'])
                body = dict(expected_revision=0, message='请解释旧结果')
                request_headers = {**headers, 'Idempotency-Key': 'send-once'}
                try:
                    first = client.post(route + '/messages', headers=request_headers, json=body)
                    self.assertEqual(first.status_code, 202, first.text)
                    job = first.json()['generation']['generation_id']
                    self.assertTrue(entered.wait(10))
                    settings.custom_prompt = 'later-host-prompt'
                    retried = client.post(route + '/messages', headers=request_headers, json=body)
                    self.assertEqual(retried.status_code, 202, retried.text)
                    self.assertEqual(retried.json()['generation']['generation_id'], job)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(client.post(route + '/title', headers={**headers, 'Idempotency-Key': 'busy-title'},
                        json=dict(expected_revision=1, title='cannot change while generating')).status_code, 409)
                    cancelled = client.post(route + '/generations/' + job + '/cancel', headers=headers)
                    self.assertEqual(cancelled.status_code, 200, cancelled.text)
                    self.assertEqual(cancelled.json()['generation']['status'], 'cancelling')
                finally:
                    release.set()
                result = self.wait_chat(client, identity)
                self.assertEqual(result['generation']['status'], 'cancelled')
                self.assertEqual(metadata_calls, [], 'Cancelled reply must not trigger automation')
                self.assertEqual(result['messages'], [dict(role='user', content=body['message'], metadata=None)])
                retry = client.post(route + '/messages', headers={**headers, 'Idempotency-Key': 'explicit-retry'},
                    json=dict(expected_revision=result['revision'], message=body['message'], retry_generation_id=job))
                self.assertEqual(retry.status_code, 202, retry.text)
                final = self.wait_chat(client, identity)
                self.assertEqual(final['generation']['status'], 'succeeded')
                self.assertEqual(final['title'], '旧结果解读')
                self.assertEqual(final['messages'][-1]['metadata']['followups'], ['还需补充什么信息？','优先复核哪里？'])
                self.assertEqual(final['messages'][-1]['metadata']['followup_action'], 'fill')
                self.assertEqual([value['role'] for value in final['messages']], ['user', 'assistant'])
                self.assertTrue(final['stale'])
                self.assertEqual(final['target'], created['target'])
                self.assertEqual(len(calls), 2)
                self.assertIn('synthetic-instructions', calls[0][0])
                self.assertEqual(calls[1][0], 'synthetic-instructions', 'Saved workspace prompt must override later host defaults')
                self.assertTrue(all(call[2]['request_retries'] == 0 for call in calls))
                sent = json.dumps([value[1] for value in calls], ensure_ascii=False)
                self.assertNotIn(str(self.root), sent)
                self.assertNotIn(self.patient, sent)
                self.assertNotIn(TOKEN, sent)
                self.assertTrue(all(call[2]['configured_tokens'] == 240 for call in metadata_calls))
                preference_body.update(expected_revision=saved_preferences.json()['revision'])
                preference_body['chat'].update(followup_click_action='直接发送', task_max_tokens=300)
                preference_body['advice']['custom_prompt'] = 'later-saved-chat-prompt'
                updated_preferences = client.put('/api/v1/settings', headers={**headers, 'Idempotency-Key': 'chat-preferences-later'}, json=preference_body)
                self.assertEqual(updated_preferences.status_code, 200, updated_preferences.text)
                source_path = self.root / 'conversations/versioned' / (identity + '.json')
                source_before = source_path.read_bytes()
                branch_body = dict(expected_revision=final['revision'], message_index=1)
                branch_headers = {**headers, 'Idempotency-Key': 'branch-once'}
                response = client.post(route + '/branches', headers=branch_headers, json=branch_body)
                self.assertEqual(response.status_code, 201, response.text)
                branch = response.json()
                self.assertNotEqual(branch['conversation_id'], identity)
                self.assertEqual(branch['messages'], final['messages'])
                self.assertEqual(branch['target'], final['target'])
                self.assertIsNone(branch['generation'])
                self.assertEqual(branch['branch_origin'], dict(conversation_id=identity, revision=final['revision'], message_index=1))
                self.assertEqual(len(calls), 2, 'Branch must not call AI')
                branch_route = '/api/v1/conversations/' + branch['conversation_id']
                sent_branch = client.post(branch_route + '/messages', headers={**headers, 'Idempotency-Key': 'branch-followup'},
                    json=dict(expected_revision=0, message='分支后续提问'))
                self.assertEqual(sent_branch.status_code, 202, sent_branch.text)
                branch_final = self.wait_chat(client, branch['conversation_id'])
                self.assertEqual(branch_final['generation']['status'], 'succeeded')
                self.assertEqual(branch_final['title'], branch['title'])
                self.assertEqual(branch_final['messages'][-1]['metadata']['followup_action'], 'send')
                self.assertEqual(branch_final['messages'][-1]['metadata']['automation_warnings'], ['followups_failed'])
                repeated_branch = client.post(route + '/branches', headers=branch_headers, json=branch_body)
                self.assertEqual(repeated_branch.status_code, 201, repeated_branch.text)
                self.assertEqual(repeated_branch.json(), branch_final)
                self.assertEqual(source_path.read_bytes(), source_before)
                before_edit = branch_final
                rewrite_headers = {**headers, 'Idempotency-Key': 'edit-once'}
                rewrite_body = dict(expected_revision=before_edit['revision'], message_index=0,
                    operation='edit', message='编辑后的提问')
                edited = client.post(branch_route + '/rewrite', headers=rewrite_headers, json=rewrite_body)
                self.assertEqual(edited.status_code, 202, edited.text)
                failed = self.wait_chat(client, branch['conversation_id'])
                self.assertEqual(failed['generation']['status'], 'failed')
                self.assertEqual([m['content'] for m in failed['messages']], ['编辑后的提问'])
                archived = client.get(branch_route + '/message-history/' + str(before_edit['revision']))
                self.assertEqual(archived.status_code, 200, archived.text)
                self.assertEqual(archived.json()['messages'], before_edit['messages'])
                regenerated = client.post(branch_route + '/rewrite', headers={**headers, 'Idempotency-Key': 'regenerate-once'},
                    json=dict(expected_revision=failed['revision'], message_index=0, operation='regenerate'))
                self.assertEqual(regenerated.status_code, 202, regenerated.text)
                branch_final = self.wait_chat(client, branch['conversation_id'])
                self.assertEqual(branch_final['generation']['status'], 'succeeded')
                self.assertEqual(branch_final['messages'][0]['content'], '编辑后的提问')
                self.assertEqual(len(branch_final['message_history']), 2)
                self.assertEqual(branch_final['target'], before_edit['target'])
                repeated = client.post(branch_route + '/rewrite', headers=rewrite_headers, json=rewrite_body)
                self.assertEqual(repeated.status_code, 202, repeated.text)
                self.assertEqual(repeated.json()['generation']['generation_id'], edited.json()['generation']['generation_id'])
                self.assertEqual(client.get(branch_route).json(), branch_final)
                self.assertEqual(len(calls), 5)
                self.assertTrue(all(call[0] == 'later-saved-chat-prompt' for call in calls[2:]))
                self.assertEqual(len(metadata_calls), 4)
                self.assertEqual([call[2]['configured_tokens'] for call in metadata_calls], [240,240,300,300])
                self.assertTrue(all(call[2]['request_retries'] == 0 for call in metadata_calls))
                auxiliary_sent = json.dumps([call[1] for call in metadata_calls], ensure_ascii=False)
                self.assertNotIn(str(self.root), auxiliary_sent)
                self.assertNotIn(self.patient, auxiliary_sent)
                self.assertNotIn(TOKEN, auxiliary_sent)
                self.assertEqual(source_path.read_bytes(), source_before)

        self.assertEqual(len(list((self.root / 'conversations/versioned').glob('*.json'))), 2)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / 'restored'
            restore_workspace_backup(archive, target, str(self.root))
            reopened = VersionedConversations(target).detail(self.owner, identity).model_dump(mode='json')
            self.assertEqual(reopened, final)
            self.assertEqual(VersionedConversations(target).detail(self.owner, branch['conversation_id']).model_dump(mode='json'), branch_final)
            content = (target / 'conversations/versioned' / (identity + '.json')).read_text(encoding='utf-8')
            self.assertNotIn(TOKEN, content)
            from src.dental_detection.services.conversation_history import read_history
            restored_history = read_history(VersionedConversations(target), self.owner,
                branch['conversation_id'], before_edit['revision']).model_dump(mode='json')
            self.assertEqual(restored_history, archived.json())
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi112_restart_interrupts_chat_without_resending(self):
        conversations = VersionedConversations(self.root)
        created = conversations.create(self.owner, 'old-session', self.conversation_body(), 'old-create')
        identity = created.conversation_id
        generations = ConversationGeneration(conversations, self.owner)
        receipt, _, _ = generations.submit(self.owner, 'old-session', identity,
            dict(expected_revision=0, message='interrupted question'), 'old-send')
        execution = generations.claim()
        self.assertEqual(execution['id'], receipt['generation'].generation_id)
        with patch('src.dental_detection.services.chat_engine.chat_completion', side_effect=AssertionError('Must not resend')) as call:
            with api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    response = client.get('/api/v1/conversations/' + identity)
                    self.assertEqual(response.status_code, 200, response.text)
                    result = response.json()
                    self.assertEqual(result['generation']['status'], 'interrupted')
                    self.assertEqual(result['generation']['error_code'], 'generation_interrupted')
                    self.assertEqual(len(result['messages']), 1)
                    self.assertEqual(result['revision'], 2)
            call.assert_not_called()
        self.assertEqual(conversations.detail(self.owner, identity).model_dump(mode='json'), result)
