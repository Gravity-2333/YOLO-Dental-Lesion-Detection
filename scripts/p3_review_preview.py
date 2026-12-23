"""EV17 synthetic geometry review preparation/server. No real data or external AI."""
import argparse
from datetime import datetime
import json
import shutil
import sys
from zoneinfo import ZoneInfo
from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path, preview_build
from p3_chat_preview import baseline, task_reference

def prepare(frontend_dist):
    frontend, build = preview_build(frontend_dist)
    stamp = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
    target = ROOT / 'artifacts/P3-02' / ('browser-review-' + stamp)
    artifact_path(target.parent)
    if target.exists():
        raise FileExistsError(target)
    with isolated_runtime('P3-02/review-browser-preparation') as (_, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_history_lifecycle import HistoryLifecycleTests
        from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
        from src.dental_detection.case_publication import publish_review_case
        fixture = HistoryLifecycleTests()
        fixture.setUp()
        try:
            migrate_batch_report_workspace(fixture.root)
            draft = fixture.store.sync(fixture.owner, fixture.request())
            formal = fixture.store.commit(fixture.owner, fixture.raw.raw_version,
                expected_draft_revision=draft.draft_revision, epoch=1, publish=publish_review_case)
            with fixture.store.connection(True) as connection:
                connection.execute("UPDATE patients SET display_name='合成几何复核患者' WHERE id=?", (fixture.patient,))
                connection.execute("UPDATE detection_tasks SET status='succeeded' WHERE id=?", (fixture.raw.task_id,))
                task_reference(connection, fixture.owner, fixture.patient, fixture.raw.task_id,
                               fixture.raw.image_id, fixture.raw.model_id, fixture.raw.raw_version)
                source = baseline(connection)
            shutil.copytree(fixture.root, target, ignore=shutil.ignore_patterns('backups', '.api-writer.lock'))
            manifest = dict(scenario='EV17', source='new synthetic review fixture', schema=13,
                fixture=str(target), frontend=str(frontend), build=build, baseline=source,
                patient_id=fixture.patient, task_id=fixture.raw.task_id,
                image_id=fixture.raw.image_id, model_id=fixture.raw.model_id,
                revision_id=formal.revision.revision_id)
            (target / 'synthetic-review-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(manifest, ensure_ascii=True))
        finally:
            fixture.doCleanups()


def serve():
    parser = argparse.ArgumentParser(description="Serve EV17 synthetic geometry fixture")
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--port', type=int, default=8004, choices=range(8004, 8010))
    args = parser.parse_args()
    root = artifact_path(args.fixture)
    if root.parent != (ROOT / 'artifacts/P3-02').resolve() or not root.name.startswith('browser-review-'):
        raise ValueError('Only named synthetic P3 fixtures are accepted')
    manifest_path = artifact_path(root / 'synthetic-review-manifest.json')
    if manifest_path.stat().st_size > 64 * 1024:
        raise ValueError('Invalid synthetic manifest')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (manifest.get('source') != 'new synthetic review fixture' or manifest.get('scenario') != 'EV17'
            or manifest.get('schema') != 13 or root != artifact_path(manifest['fixture'])):
        raise ValueError('An explicitly prepared synthetic EV17 workspace is required')
    for entry in root.rglob('*'):
        artifact_path(entry)
    artifact_path(root / 'workspace/workspace.sqlite3')
    passwords_path = artifact_path(root / 'security/password.json')
    frontend, build = preview_build(manifest['frontend'])
    if manifest.get('build') != build:
        raise ValueError('The prepared frontend build has changed')
    with isolated_runtime('P3-02/review-browser-runtime') as (_, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        from src.dental_detection.api.config import ApiConfig
        from src.dental_detection.api.runtime import api_runtime
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.settings_store import AiSettings
        import uvicorn
        config = ApiConfig(port=args.port, frontend_dist=str(frontend))
        settings = lambda: AiSettings(enabled=False, api_key='', save_api_key=False, storage_dir=str(root), auto_save=False)
        with api_runtime(root, config, passwords=PasswordStore(passwords_path), settings_provider=settings) as app:
            print('EV17 isolated synthetic fixture: ' + str(root), flush=True)
            print('EV17 frontend build: ' + build['build_id'], flush=True)
            uvicorn.run(app, host=config.host, port=config.port, workers=1, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'prepare':
        parser = argparse.ArgumentParser()
        parser.add_argument('command', choices=['prepare'])
        parser.add_argument('--frontend-dist', required=True)
        prepare(parser.parse_args().frontend_dist)
    else:
        serve()
