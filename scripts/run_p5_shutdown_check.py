"""EV19: real launcher and PowerShell stop, confined to a new synthetic workspace."""
import argparse
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import time
from unittest.mock import patch

from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path


def child(root):
    root = artifact_path(root)
    if root.name != 'workspace' or root.parent.parent != ROOT / 'artifacts/P5-01' or not root.parent.name.startswith(('ev19-', 'ev20-')):
        raise ValueError('Only EV19/EV20 fixtures are allowed')
    with isolated_runtime('P5-01/' + root.parent.name + '/child') as (_, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.settings_store import AiSettings
        sys.path.insert(0, str(ROOT/'tests'))
        from p5_busy_shutdown import busy_inference
        settings = AiSettings(enabled=False, api_key='', save_api_key=False, storage_dir=str(root))
        with (busy_inference(root) if root.parent.name.startswith('ev20-') else nullcontext()), \
                patch('src.dental_detection.api.runtime.PasswordStore', side_effect=lambda: PasswordStore(root/'security/password.json')), \
                patch('src.dental_detection.api.runtime.load_settings', return_value=settings), \
                patch.object(sys, 'argv', ['start_api.py', '--workspace', str(root), '--port', '8007',
                    '--frontend-dist', str(ROOT/'artifacts/P3-05/compare-application-20261025')]):
            runpy.run_path(str(ROOT/'scripts/start_api.py'), run_name='__main__')


def run(busy=False):
    scenario = 'EV20' if busy else 'EV19'
    with isolated_runtime('P5-01/' + scenario.lower() + '-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        sys.path.insert(0, str(ROOT/'tests'))
        from test_history_lifecycle import HistoryLifecycleTests
        from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
        from src.dental_detection.api.runtime import workspace_process_lock
        from src.dental_detection.review_store import ReviewStore
        from p3_chat_preview import baseline
        import httpx

        def free_port():
            with socket.socket() as probe:
                if os.name == 'nt':
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(('127.0.0.1', 8007))

        free_port()
        fixture = HistoryLifecycleTests()
        fixture.setUp()
        root = output/'workspace'
        try:
            migrate_batch_report_workspace(fixture.root)
            shutil.copytree(fixture.root, root, ignore=shutil.ignore_patterns('backups', '.api-writer.lock'))
        finally:
            fixture.doCleanups()
        environment = dict(os.environ, LOCALAPPDATA=str(output/'profile'), PYTHONIOENCODING='utf-8')
        (output/'profile').mkdir()
        with ReviewStore(root).connection() as connection:
            before = baseline(connection)
        assets_before = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in (root/'cases/assets').rglob('*') if p.is_file()}
        result = dict(id=scenario, status='running', scope='controlled busy shutdown' if busy else 'idle real launcher shutdown', fixture=str(root))
        process = None
        try:
            with (output/'server.log').open('wb') as log:
                process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--child', str(root)],
                    cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                result['pid'] = process.pid
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError('Launcher exited before readiness')
                    try:
                        with httpx.Client(trust_env=False, timeout=1) as client:
                            response = client.get('http://127.0.0.1:8007/')
                        if response.status_code == 200 and (root/'.host-control.json').is_file():
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.2)
                else:
                    raise TimeoutError('Launcher readiness')
                result['run_id'] = json.loads((root/'.host-control.json').read_text())['run_id']
                if busy:
                    from p5_busy_shutdown import admit
                    build = json.loads((ROOT/'artifacts/P3-05/compare-application-20261025/build-meta.json').read_text())
                    result['task_id'] = admit(root, process, build)
                shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
                stopped = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-File',
                    str(ROOT/'scripts/stop_api.ps1'), '-Workspace', str(root), '-Python', sys.executable, '-Timeout', '45'],
                    cwd=ROOT, env=environment, capture_output=True, timeout=55,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                (output/'stop.stdout').write_bytes(stopped.stdout)
                (output/'stop.stderr').write_bytes(stopped.stderr)
                assert stopped.returncode == 0, stopped.returncode
                receipt = json.loads(stopped.stdout.decode('utf-8-sig'))
                assert receipt['run_id'] == result['run_id'] and receipt['status'] == 'succeeded'
                assert receipt['result']['shutdown_requested'] and not receipt['result']['process_exited']
                result['receipt'] = receipt
                if busy:
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        pass
                    else:
                        raise AssertionError('Process exited before accepted inference finished')
                    from src.dental_detection.api.runtime import WorkspaceInUseError
                    try:
                        with workspace_process_lock(root):
                            raise AssertionError('Writer lock released before inference finished')
                    except WorkspaceInUseError:
                        result['writer_lock_held_while_draining'] = True
                    (output/'release-inference').write_text('release synthetic inference', encoding='utf-8')
                result['exit_code'] = process.wait(timeout=45)
                assert result['exit_code'] == 0
            assert not (root/'.host-control.json').exists()
            from src.dental_detection.host_control_files import control_bucket
            with patch.dict(os.environ, LOCALAPPDATA=environment['LOCALAPPDATA']):
                log_path = control_bucket(root) / 'lifecycle.jsonl'
            lifecycle = [json.loads(line) for line in log_path.read_text(encoding='utf-8').splitlines()]
            assert [row['event'] for row in lifecycle] == ['starting', 'ready', 'shutdown_requested', 'stopped']
            assert all(set(row) == {'time', 'run_id', 'pid', 'event'} and row['pid'] == process.pid for row in lifecycle)
            assert len({row['run_id'] for row in lifecycle}) == 1
            result['lifecycle_events'] = lifecycle
            free_port()
            with workspace_process_lock(root):
                result['writer_lock_reacquired'] = True
            with ReviewStore(root).connection() as connection:
                after = baseline(connection)
                if busy:
                    assert all(row in after[key] for key, rows in before.items() for row in rows)
                    task = result['task_id']
                    assert connection.execute('SELECT status FROM detection_tasks WHERE id=?', (task,)).fetchone()[0] == 'succeeded'
                    item = connection.execute('SELECT status,persistence_status FROM task_items WHERE task_id=?', (task,)).fetchone()
                    assert tuple(item) == ('succeeded', 'saved')
                    assert len(after['cases']) == len(before['cases']) + 1
                    result['accepted_task_saved_before_exit'] = True
                else:
                    assert after == before
            for key, digest in assets_before.items():
                assert hashlib.sha256((root/key).read_bytes()).hexdigest() == digest
            if not busy:
                assert assets_before == {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                                         for p in (root/'cases/assets').rglob('*') if p.is_file()}
            result.update(status='passed', port_released=True, marker_retired=True, original_assets_unchanged=True)
        except Exception as exc:
            result.update(status='failed', error=type(exc).__name__)
            raise
        finally:
            if process is not None and process.poll() is None:
                process.kill()  # Only the exact child handle created above; failed-test cleanup.
                process.wait(timeout=20)
                result['failure_cleanup_killed_owned_child'] = True
            (output/(scenario+'.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(output, result['status'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--child')
    parser.add_argument('--busy', action='store_true')
    args = parser.parse_args()
    child(args.child) if args.child else run(args.busy)
