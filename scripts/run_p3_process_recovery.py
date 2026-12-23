"""EV18: kill only our synthetic API child mid-batch, then verify real restart recovery."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from threading import Event
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def serve(root_value, phase):
    root = artifact_path(root_value)
    if root.name != 'workspace' or root.parent.parent != (ROOT / 'artifacts/P3-03').resolve() or not root.parent.name.startswith('ev18-'):
        raise ValueError('Only an EV18 synthetic workspace is allowed')
    manifest = json.loads(artifact_path(root.parent / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['scenario'] != 'EV18' or manifest['source'] != 'new synthetic fixture':
        raise ValueError('Wrong fixture')
    for entry in root.rglob('*'):
        artifact_path(entry)
    with isolated_runtime('P3-03/' + root.parent.name + '/child-' + phase) as (_, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_task_api import controlled_detection
        from src.dental_detection.api.runtime import api_runtime
        from src.dental_detection.api.config import ApiConfig
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.settings_store import AiSettings
        import uvicorn

        calls_path = root.parent / 'calls.json'
        calls = json.loads(calls_path.read_text()) if calls_path.exists() else []

        def detection(*args, **kwargs):
            calls.append(dict(phase=phase, sequence=len(calls)+1, pid=os.getpid()))
            write(calls_path, calls)
            if phase == 'crash' and len(calls) == 2:
                write(root.parent / 'blocked.json', dict(pid=os.getpid(), sequence=2))
                Event().wait(600)
                raise RuntimeError('Fault barrier expired without intended termination')
            return controlled_detection(*args, **kwargs)

        config = ApiConfig(port=8006)
        settings = lambda: AiSettings(enabled=False, api_key='', save_api_key=False, storage_dir=str(root))
        with patch('src.dental_detection.services.task_pipeline.detect_model', side_effect=detection), \
                api_runtime(root, config, passwords=PasswordStore(root/'security/password.json'), settings_provider=settings) as app:
            @app.get('/__ev18_identity')
            def identity():
                return dict(nonce=manifest['nonce'], pid=os.getpid(), phase=phase)
            uvicorn.run(app, host='127.0.0.1', port=8006, workers=1, proxy_headers=False, access_log=False)


def run():
    stamp = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
    with isolated_runtime('P3-03/ev18-' + stamp) as (output, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        import httpx
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_history_lifecycle import HistoryLifecycleTests
        from test_task_api import PASSWORD
        from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
        from src.dental_detection.config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 8006))
        fixture = HistoryLifecycleTests()
        fixture.setUp()
        root = output / 'workspace'
        try:
            migrate_batch_report_workspace(fixture.root)
            shutil.copytree(fixture.root, root, ignore=shutil.ignore_patterns('backups', '.api-writer.lock'))
            manifest = dict(scenario='EV18', source='new synthetic fixture', nonce=uuid4().hex,
                patient_id=fixture.patient, model_id=MODEL_REGISTRY[DEFAULT_MODEL_NAME]['model_id'])
            write(output/'manifest.json', manifest)
        finally:
            fixture.doCleanups()
        base = 'http://127.0.0.1:8006'
        child = None
        logs = []
        processes = []
        result = dict(id='EV18', status='running', fixture=str(root), inference='controlled synthetic substitute')

        def check(response, status=200):
            if response.status_code != status:
                raise AssertionError((response.status_code, response.text[:1000]))
            return response.json()

        def start(phase):
            nonlocal child
            log = (output / (phase + '.log')).open('wb')
            logs.append(log)
            child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--serve', str(root), '--phase', phase],
                cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            processes.append(child.pid)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError('Synthetic API child exited before readiness')
                try:
                    with httpx.Client(trust_env=False, timeout=1) as probe:
                        value = probe.get(base + '/__ev18_identity').json()
                    if value == dict(nonce=manifest['nonce'], pid=child.pid, phase=phase):
                        return
                    raise RuntimeError('Loopback endpoint belongs to another process')
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
                    time.sleep(0.1)
            raise TimeoutError('Synthetic API readiness timeout')

        def stop_child():
            if child is not None and child.poll() is None:
                child.kill()  # Popen handle only; never enumerate or kill other processes.
                child.wait(timeout=15)

        def login(client):
            csrf = check(client.get('/api/v1/session/bootstrap'))['csrf_token']
            csrf = check(client.post('/api/v1/session/login', headers={'Origin': base, 'X-CSRF-Token': csrf},
                json={'password': PASSWORD}))['csrf_token']
            headers = {'Origin': base, 'X-CSRF-Token': csrf}
            lease = check(client.post('/api/v1/edit-lease/acquire', headers=headers, json={'tab_id': 'ev18-api'}))
            return {**headers, 'X-Tab-ID': 'ev18-api', 'X-Lease-Epoch': str(lease['epoch'])}

        def submit(client, headers, count, key):
            image = (root / 'cases/assets/fixture.png').read_bytes()
            uploaded = check(client.post('/api/v1/uploads', headers=headers,
                files=[('files', (f'synthetic-{i}.png', image, 'image/png')) for i in range(count)]))
            assert all(item['error_code'] is None for item in uploaded['items'])
            body = dict(patient_id=manifest['patient_id'], model_ids=[manifest['model_id']], device='cpu', auto_save=True,
                upload_ids=[item['upload']['upload_id'] for item in uploaded['items']])
            return check(client.post('/api/v1/tasks', headers={**headers, 'Idempotency-Key': key}, json=body), 202)['task_id']

        try:
            start('crash')
            with httpx.Client(base_url=base, trust_env=False, timeout=10) as client:
                headers = login(client)
                task = submit(client, headers, 3, 'before-crash')
                deadline = time.monotonic() + 30
                while not (output/'blocked.json').exists():
                    if child.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError('Fault barrier not reached')
                    time.sleep(0.1)
                before = check(client.get('/api/v1/tasks/' + task))
                assert [item['status'] for item in before['items']] == ['succeeded', 'running', 'queued'], before
                case_id = before['items'][0]['result_refs']['case_id']
                case = check(client.get('/api/v1/cases/' + case_id))
                refs = before['items'][0]['result_refs']['models'][0]
                raw_route = f"/api/v1/reviews/{task}/{before['items'][0]['image_id']}/{refs['model_id']}/raw"
                raw = check(client.get(raw_route))
                asset_ids = [case['original_asset_id'], refs['model_input_asset_id'], refs['annotated_asset_id']]
                hashes = {asset: hashlib.sha256(client.get('/api/v1/assets/'+asset).raise_for_status().content).hexdigest() for asset in asset_ids}
                result.update(before=before, first_case=case, first_raw=raw, asset_sha256=hashes)
                write(output/'EV18.json', result)
                stop_child()
                result['crashed_pid'] = processes[0]
                start('restart')
                assert client.get('/api/v1/tasks/' + task).status_code == 401
                headers = login(client)
                after = check(client.get('/api/v1/tasks/' + task))
                assert after['status'] == 'interrupted'
                assert [item['status'] for item in after['items']] == ['succeeded', 'interrupted', 'interrupted']
                assert [item['persistence_status'] for item in after['items']] == ['saved', 'failed', 'failed']
                assert all(item['error_code'] == 'process_interrupted' for item in after['items'][1:])
                assert after['items'][0] == before['items'][0]
                assert check(client.get('/api/v1/cases/' + case_id)) == case
                assert check(client.get(raw_route)) == raw
                for asset, expected in hashes.items():
                    assert hashlib.sha256(client.get('/api/v1/assets/'+asset).raise_for_status().content).hexdigest() == expected
                # One finite idle window, then a fresh explicit task proves the slot is reusable.
                time.sleep(2)
                assert len(json.loads((output/'calls.json').read_text())) == 2
                following = submit(client, headers, 1, 'after-restart')
                deadline = time.monotonic() + 30
                while True:
                    final = check(client.get('/api/v1/tasks/' + following))
                    if final['status'] not in {'queued', 'running'}:
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError('Fresh task did not finish')
                    time.sleep(0.1)
                assert final['status'] == 'succeeded' and final['items'][0]['persistence_status'] == 'saved'
                assert len(json.loads((output/'calls.json').read_text())) == 3
                result.update(status='passed', after=after, following=final, processes=processes,
                    no_replay_idle_seconds=2, limits='Single crash point before second inference publishes; no power-loss/disk-full/real-model crash proof.')
        except BaseException as exc:
            result.update(status='failed', error=type(exc).__name__ + ': ' + str(exc)[:2000])
            raise
        finally:
            stop_child()
            for log in logs:
                log.close()
            result['children_terminal'] = child is None or child.poll() is not None
            write(output/'EV18.json', result)
            print(str(output/'EV18.json'), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serve')
    parser.add_argument('--phase', choices=['crash', 'restart'])
    args = parser.parse_args()
    if args.serve:
        if not args.phase:
            parser.error('--phase is required with --serve')
        serve(args.serve, args.phase)
    else:
        run()
