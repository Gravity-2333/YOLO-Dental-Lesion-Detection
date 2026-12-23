"""Run isolated real CPU batch capacity or same-process retention checks."""
import argparse
from datetime import datetime
import hashlib
import json
import platform
import shutil
import sqlite3
import sys
from threading import Event, Thread
from time import monotonic
from zoneinfo import ZoneInfo

from p0_runtime import ROOT, isolated_runtime


def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--three-rounds', action='store_true', help='Run P5 three-round API resource check')
    repetitions = 3 if parser.parse_args().three_rounds else 1
    scenario = 'PC36' if repetitions == 3 else 'PC29'
    area = 'P5-02' if repetitions == 3 else 'P3-03'
    settle_seconds = 60 if repetitions == 3 else 0
    stamp = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
    with isolated_runtime(f'{area}/{scenario.lower()}-{stamp}') as (output, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        required_gib = 5 * repetitions
        if shutil.disk_usage(output).free < required_gib * 1024**3:
            raise RuntimeError(f'{scenario} requires at least {required_gib} GiB free disk')
        import psutil
        from fastapi.testclient import TestClient
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_history_lifecycle import HistoryLifecycleTests
        from test_task_api import BASE
        from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
        from src.dental_detection.api.runtime import api_runtime
        from src.dental_detection.config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
        from src.dental_detection.settings_store import AiSettings
        from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup

        manifest = json.loads((ROOT / 'artifacts/P0-05/samples-and-scenarios.json').read_text(encoding='utf-8'))
        sample = manifest['samples'][0]
        source = ROOT / sample['path']
        assert sha(source) == sample['sha256']
        model = MODEL_REGISTRY[DEFAULT_MODEL_NAME]
        model_sha = sha(model['path'])
        assert model_sha == model['weights_sha256']
        process = psutil.Process()
        stop = Event()
        memory = []
        start = monotonic()

        def sample_memory():
            while not stop.is_set():
                memory.append([round(monotonic() - start, 3), process.memory_info().rss])
                stop.wait(0.1)

        sampler = Thread(target=sample_memory, daemon=True)
        result = dict(id=scenario, status='running', batch_size=50, repetitions=repetitions,
            sample=sample, model_id=model['model_id'], weights_sha256=model_sha,
            device='cpu', conf=0.25, iou=0.7, imgsz=1280, clahe=False, auto_save=True,
            platform=platform.platform(), python=sys.version, cpu_count=psutil.cpu_count(),
            physical_memory_bytes=psutil.virtual_memory().total, measurements={}, progress=[], rounds=[])
        report = output / f'{scenario}.json'

        def save():
            report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

        fixture = HistoryLifecycleTests()
        fixture.setUp()
        sampler.start()
        try:
            migrate_batch_report_workspace(fixture.root)
            result['workspace'] = str(output / 'workspace')
            save()
            settings = lambda: AiSettings(enabled=False, api_key='', save_api_key=False, storage_dir=str(fixture.root))
            with api_runtime(fixture.root, passwords=fixture.passwords, settings_provider=settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    tab = f'{scenario.lower()}-isolated-batch'
                    headers = fixture.login(client, tab=tab)
                    content = source.read_bytes()
                    task_ids, all_cases, all_raw, all_assets = set(), set(), set(), set()
                    for round_number in range(1, repetitions + 1):
                        if round_number > 1:
                            lease = fixture.check(client.post('/api/v1/edit-lease/acquire',
                                headers=headers, json={'tab_id': tab}))
                            headers['X-Lease-Epoch'] = str(lease['epoch'])
                        current = {'number': round_number}
                        result['rounds'].append(current)
                        began = monotonic()
                        upload = client.post('/api/v1/uploads', headers=headers,
                            files=[('files', (f'{scenario}-{round_number}-{index:02}.png', content, 'image/png')) for index in range(50)])
                        uploaded = fixture.check(upload)
                        assert len(uploaded['items']) == 50
                        assert all(item['error_code'] is None for item in uploaded['items']), uploaded
                        ids = [item['upload']['upload_id'] for item in uploaded['items']]
                        assert len(set(ids)) == 50
                        current['upload_seconds'] = monotonic() - began
                        body = dict(patient_id=fixture.patient, upload_ids=ids, model_ids=[model['model_id']],
                            device='cpu', conf=0.25, iou=0.7, use_clahe=False, auto_save=True)
                        began = monotonic()
                        accepted = fixture.submit(client, headers, body, key=f'{scenario.lower()}-batch-{round_number}')
                        current['task_id'] = accepted['task_id']
                        assert current['task_id'] not in task_ids
                        task_ids.add(current['task_id'])
                        save()
                        deadline, previous = monotonic() + 1800, -1
                        while True:
                            final = fixture.check(client.get('/api/v1/tasks/' + accepted['task_id']))
                            done = sum(item['status'] not in {'queued', 'running'} for item in final['items'])
                            if done // 5 != previous:
                                previous = done // 5
                                result['progress'].append(dict(round=round_number, done=done, seconds=monotonic()-began, rss=process.memory_info().rss))
                                save()
                                print(f'{scenario} round {round_number}: {done}/50 items; elapsed {monotonic()-began:.1f}s', flush=True)
                            if final['status'] not in {'queued', 'running'}:
                                break
                            if monotonic() > deadline:
                                raise RuntimeError(f'{scenario} round {round_number} exceeded 1800-second batch deadline')
                            stop.wait(0.5)
                        current['batch_seconds'] = monotonic() - began
                        assert final['status'] == 'succeeded', final
                        assert len(final['items']) == 50
                        cases, raw_versions, assets = set(), set(), set()
                        for item in final['items']:
                            assert item['status'] == 'succeeded' and item['persistence_status'] == 'saved', item
                            refs = item['result_refs']
                            cases.add(refs['case_id'])
                            assert len(refs['models']) == 1
                            raw_versions.add(refs['models'][0]['raw_version'])
                            case = fixture.check(client.get('/api/v1/cases/' + refs['case_id']))
                            assert case['task_id'] == accepted['task_id']
                            assets.add(case['original_asset_id'])
                            for entry in case['models']:
                                assets.update([entry['model_input_asset_id'], entry['annotated_asset_id']])
                        assert len(cases) == len(raw_versions) == 50 and len(assets) == 150
                        assert not (all_cases & cases or all_raw & raw_versions or all_assets & assets)
                        all_cases.update(cases)
                        all_raw.update(raw_versions)
                        all_assets.update(assets)
                        current['counts'] = dict(cases=50, raw_results=50, assets=150)
                        if repetitions == 1:
                            result['final_task'] = final
                        if settle_seconds:
                            save()
                            print(f'{scenario} round {round_number}: settling {settle_seconds}s', flush=True)
                            stop.wait(settle_seconds)
                            current['settled_rss_bytes'] = process.memory_info().rss
                        save()
            result['counts'] = dict(cases=len(all_cases), raw_results=len(all_raw), assets=len(all_assets))
            if repetitions == 1:
                result['task_id'] = current['task_id']
                for key in ('upload_seconds', 'batch_seconds'):
                    result['measurements'][key] = current[key]
            else:
                second, third = (r['settled_rss_bytes'] for r in result['rounds'][1:])
                delta = third - second
                result['retention'] = dict(settle_seconds=settle_seconds, second_bytes=second,
                    third_bytes=third, delta_bytes=delta, delta_ratio=delta / second,
                    investigation_required=delta > second * 0.10 and delta > 100 * 1024**2)
                save()
            # Runtime has stopped before making the consistency snapshot.
            with fixture.store.connection() as connection:
                rows = [dict(row) for row in connection.execute('SELECT id,storage_key,sha256 FROM image_assets') if row['id'] in all_assets]
                raw_query = 'SELECT raw_version,content_sha256,payload_json FROM raw_results ORDER BY raw_version'
                raw_rows = [tuple(row) for row in connection.execute(raw_query) if row[0] in all_raw]
                assert len(raw_rows) == 50 * repetitions
                assert len(rows) == 150 * repetitions
                for row in rows:
                    assert sha(fixture.root / row['storage_key']) == row['sha256']
            began = monotonic()
            archive = create_workspace_backup(str(fixture.root), settings=AiSettings(enabled=False, storage_dir=str(fixture.root)))
            result['measurements']['backup_seconds'] = monotonic() - began
            result['backup_bytes'] = archive.stat().st_size
            began = monotonic()
            restored = output / 'restored-workspace'
            restore_workspace_backup(archive, restored, str(fixture.root), activate=False,
                settings=AiSettings(enabled=False, storage_dir=str(fixture.root)))
            result['measurements']['restore_seconds'] = monotonic() - began
            for row in rows:
                assert sha(restored / row['storage_key']) == row['sha256']
            with sqlite3.connect((restored / 'workspace/workspace.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
                assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
                assert not connection.execute('PRAGMA foreign_key_check').fetchall()
                for task_id in task_ids:
                    assert connection.execute('SELECT COUNT(*) FROM saved_cases WHERE task_id=?', (task_id,)).fetchone()[0] == 50
                assert [row for row in connection.execute(raw_query) if row[0] in all_raw] == raw_rows
            assert sha(model['path']) == model_sha and sha(source) == sample['sha256']
            result['limits'] = 'Fixed sample and CPU model in one backend process. Browser page lifecycle and device memory require separate evidence.'
            if result.get('retention', {}).get('investigation_required'):
                raise RuntimeError('Settled RSS exceeded both P5 investigation thresholds')
            result['status'] = 'passed'
        except BaseException as exc:
            result['status'] = 'failed'
            result['error'] = type(exc).__name__ + ': ' + str(exc)[:2000]
            raise
        finally:
            stop.set()
            sampler.join(timeout=2)
            result['memory_peak_rss_bytes'] = max((item[1] for item in memory), default=0)
            result['measurements']['total_seconds'] = monotonic() - start
            (output / 'memory.json').write_text(json.dumps(memory), encoding='utf-8')
            shutil.copytree(fixture.root, output / 'workspace', ignore=shutil.ignore_patterns('.api-writer.lock'))
            save()
            fixture.doCleanups()
            print(str(report), flush=True)


if __name__ == '__main__':
    main()
