"""EV16 only: newly seeded synthetic workspace, loopback UI, no external AI."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from unittest.mock import patch
from zoneinfo import ZoneInfo

from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path, preview_build


def baseline(connection):
    def digest(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
    for row in connection.execute('SELECT payload_json,content_sha256 FROM raw_results'):
        if digest(json.loads(row['payload_json'])) != row['content_sha256']:
            raise ValueError('Original result payload digest mismatch')
    for row in connection.execute('SELECT payload_json,content_sha256 FROM review_revisions'):
        formal = json.loads(row['payload_json'])
        content = dict(boxes=formal['boxes'], review_status=formal['revision']['review_status'],
                       all_confirmed=formal['revision']['all_confirmed'])
        if digest(content) != row['content_sha256']:
            raise ValueError('Formal result payload digest mismatch')
    return {name: [dict(row) for row in connection.execute(query)] for name, query in (
        ('raw', 'SELECT raw_version,content_sha256 FROM raw_results ORDER BY raw_version'),
        ('formal', 'SELECT revision_id,content_sha256 FROM review_revisions ORDER BY revision_id'),
        ('assets', 'SELECT id,storage_key,sha256 FROM image_assets ORDER BY id'),
        ('cases', 'SELECT case_id FROM saved_cases ORDER BY case_id'))}


def task_reference(connection, owner, patient, task, image, model, raw):
    snapshot = json.dumps(dict(request=dict(model_ids=[model]), prepared=dict(models=[])))
    connection.execute('INSERT INTO task_controls(task_id,owner_user_id,session_id,execution_snapshot_json) VALUES (?,?,?,?)',
                       (task, owner, 'synthetic-preview-seed', snapshot))
    refs = json.dumps(dict(models=[dict(model_id=model, raw_version=raw)]))
    connection.execute('''INSERT INTO task_items
        (task_id,owner_user_id,patient_id,ordinal,upload_id,image_id,status,persistence_status,result_refs_json)
        VALUES (?,?,?,0,'synthetic-chat-upload',?,'succeeded','saved',?)''', (task, owner, patient, image, refs))


def prepare(frontend_dist):
    frontend, build = preview_build(frontend_dist)
    stamp = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
    target = ROOT / 'artifacts/P3-04' / ('browser-chat-' + stamp)
    artifact_path(target.parent)
    if target.exists():
        raise FileExistsError(target)
    with isolated_runtime('P3-04/chat-browser-preparation') as (_, isolated):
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
                connection.execute("UPDATE patients SET display_name='合成对话验收患者' WHERE id=?", (fixture.patient,))
                connection.execute("UPDATE detection_tasks SET status='succeeded' WHERE id=?", (fixture.raw.task_id,))
                task_reference(connection, fixture.owner, fixture.patient, fixture.raw.task_id,
                               fixture.raw.image_id, fixture.raw.model_id, fixture.raw.raw_version)
                source = baseline(connection)
            shutil.copytree(fixture.root, target, ignore=shutil.ignore_patterns('backups', '.api-writer.lock'))
            manifest = dict(scenario='EV16', source='new synthetic chat fixture', schema=13,
                fixture=str(target), frontend=str(frontend), build=build, baseline=source,
                patient_id=fixture.patient, task_id=fixture.raw.task_id,
                image_id=fixture.raw.image_id, model_id=fixture.raw.model_id,
                revision_id=formal.revision.revision_id)
            (target / 'synthetic-chat-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(manifest, ensure_ascii=True))
        finally:
            fixture.doCleanups()


def prepared(value):
    root = artifact_path(value)
    if root.parent != (ROOT / 'artifacts/P3-04').resolve() or not root.name.startswith('browser-chat-'):
        raise ValueError('Only a named synthetic chat fixture is accepted')
    manifest_path = artifact_path(root / 'synthetic-chat-manifest.json')
    if manifest_path.stat().st_size > 64 * 1024:
        raise ValueError('Invalid chat fixture manifest')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (manifest.get('scenario') != 'EV16' or manifest.get('source') != 'new synthetic chat fixture'
            or manifest.get('schema') != 13 or root != artifact_path(manifest['fixture'])):
        raise ValueError('A new EV16 fixture is required')
    for path in root.rglob('*'):
        artifact_path(path)
    frontend, build = preview_build(manifest['frontend'])
    if build != manifest['build']:
        raise ValueError('Prepared application build changed')
    return root, manifest, frontend


def serve(value, port):
    root, manifest, frontend = prepared(value)
    with isolated_runtime('P3-04/chat-browser-runtime') as (_, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated / name).mkdir()
        from src.dental_detection.api.config import ApiConfig
        from src.dental_detection.api.runtime import api_runtime
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.settings_store import AiSettings
        import uvicorn
        calls_path = root / 'synthetic-chat-calls.json'
        calls = json.loads(calls_path.read_text(encoding='utf-8')) if calls_path.exists() else []

        def completion(config, messages, **options):
            calls.append(dict(sequence=len(calls) + 1, message_count=len(messages),
                              request_retries=options.get('request_retries')))
            calls_path.write_text(json.dumps(calls, indent=2), encoding='utf-8')
            return ('合成验收回复：当前对话固定在创建时选择的结果版本。这里只验证文本展示和持久化。'
                    '\n<script>synthetic-text-only</script>')

        settings = lambda: AiSettings(enabled=True, key_mode='直接 Key 值', api_key='synthetic-ev16-not-a-real-key',
            base_url='https://ai.invalid/v1', model='synthetic-browser-model', storage_dir=str(root),
            save_api_key=False, followup_generation_enabled=False, title_generation_mode='本地规则')
        config = ApiConfig(port=port, frontend_dist=str(frontend))
        with patch('src.dental_detection.services.chat_engine.chat_completion', side_effect=completion), \
                api_runtime(root, config, passwords=PasswordStore(artifact_path(root/'security/password.json')),
                            settings_provider=settings) as app:
            print('EV16 SYNTHETIC CHAT: ' + str(root), flush=True)
            print('EV16 application: ' + manifest['build']['build_id'], flush=True)
            uvicorn.run(app, host=config.host, port=config.port, workers=1, proxy_headers=False, access_log=False)


def verify(value, download_path, output_path):
    root, manifest, _ = prepared(value)
    with sqlite3.connect(artifact_path(root/'workspace/workspace.sqlite3').as_uri()+'?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        if baseline(connection) != manifest['baseline']:
            raise ValueError('Original results, formal versions, assets or cases changed')
        for asset in manifest['baseline']['assets']:
            if hashlib.sha256(artifact_path(root/asset['storage_key']).read_bytes()).hexdigest() != asset['sha256']:
                raise ValueError('Original image bytes changed')
    records = []
    for path in sorted((root/'conversations/versioned').glob('*.json')):
        artifact_path(path)
        payload = json.loads(path.read_text(encoding='utf-8'))
        records.append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), payload=payload))
    if len(records) != 2:
        raise ValueError('Expected the original conversation and one independent blank conversation')
    original = next(item['payload'] for item in records if len(item['payload']['messages']) == 2)
    blank = next(item['payload'] for item in records if not item['payload']['messages'])
    if (original['conversation_id'] == blank['conversation_id'] or original['revision'] != 4
            or blank['revision'] != 0 or original['lifecycle']['state'] != 'active'
            or original['lifecycle']['revision'] != 2 or blank.get('generations')
            or original['result_context'] != blank['result_context']
            or original['result_context']['target'] != dict(source='reviewed', revision_id=manifest['revision_id'])):
        raise ValueError('Blank/original/lifecycle/version preservation failed')
    generation = original['generations'][original['latest_generation_id']]
    if generation['status'] != 'succeeded':
        raise ValueError('Reply did not complete')
    calls = json.loads((root/'synthetic-chat-calls.json').read_text(encoding='utf-8'))
    if len(calls) != 1 or calls[0]['request_retries'] != 0:
        raise ValueError('Unexpected replay or provider retry')
    download = Path(download_path).resolve(strict=True)
    content = download.read_bytes()
    exported = json.loads(content)
    # The public Contract fills optional nulls absent from private JSON storage.
    # Compare every declared message field, retaining the exact role/content/metadata values.
    public_messages = []
    for message in original['messages']:
        metadata = message.get('metadata')
        if metadata is not None:
            fields = ('title', 'followups', 'followup_action', 'automation_warnings')
            if not set(metadata) <= set(fields):
                raise ValueError('Unexpected stored message metadata')
            metadata = {key: metadata.get(key) for key in fields}
        public_messages.append(dict(role=message['role'], content=message['content'], metadata=metadata))
    if (exported['export_format'] != 'dental-conversation' or exported['export_version'] != 1
            or exported['conversation_id'] != original['conversation_id'] or exported['revision'] != 3
            or exported['lifecycle_state'] != 'trashed' or exported['lifecycle_revision'] != 1
            or exported['target'] != original['result_context']['target']
            or exported['messages'] != public_messages
            or exported['generation']['generation_id'] != original['latest_generation_id']
            or any(key in exported for key in ('owner_id', 'request_sha256', 'result_context'))
            or 'synthetic-ev16-not-a-real-key' in content.decode('utf-8')):
        raise ValueError('Browser export did not preserve the public recycled revision')
    output = artifact_path(output_path)
    if output.parent != (ROOT/'artifacts/P3-04').resolve() or not output.name.startswith('ev16-browser-'):
        raise ValueError('Expected a named EV16 evidence directory')
    if (output/'downloaded-conversation.json').exists():
        raise FileExistsError('Do not overwrite prior download evidence')
    shutil.copy2(download, output/'downloaded-conversation.json')
    result = dict(scenario='EV16', fixture=str(root), build=manifest['build'], original_state_preserved=True,
        conversations=[dict(id=item['payload']['conversation_id'], revision=item['payload']['revision'],
                            message_count=len(item['payload']['messages']), sha256=item['sha256']) for item in records],
        fixed_target=exported['target'], lifecycle=dict(state='active', revision=2),
        download=dict(source=str(download), bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
                      revision=3, lifecycle_state='trashed'), provider_calls=len(calls),
        limitations=['synthetic fixed provider reply; no external AI connectivity or clinical claim',
                     'no cancel/rewrite/branch/legacy/automation/device/scale/fault coverage in this scenario'])
    with (output/'EV16.json').open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))


def repair_unstarted_fixture(value):
    root, manifest, _ = prepared(value)
    if any((root/'conversations/versioned').glob('*.json')):
        raise ValueError('Repair is only for an unstarted synthetic conversation workflow')
    with isolated_runtime('P3-04/chat-browser-repair') as (_, isolated):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (isolated/name).mkdir()
        from src.dental_detection.api.runtime import workspace_process_lock
        with workspace_process_lock(root), sqlite3.connect(root/'workspace/workspace.sqlite3') as connection:
            connection.row_factory = sqlite3.Row
            if baseline(connection) != manifest['baseline']:
                raise ValueError('Synthetic input baseline changed')
            owner, = connection.execute('SELECT owner_user_id FROM raw_results WHERE raw_version=?',
                                       (manifest['baseline']['raw'][0]['raw_version'],)).fetchone()
            control = connection.execute('SELECT execution_snapshot_json FROM task_controls WHERE task_id=?',
                                         (manifest['task_id'],)).fetchone()
            if control:
                snapshot = json.loads(control[0])
                if snapshot != dict(request=dict(model_ids=[manifest['model_id']])):
                    raise ValueError('Only the known incomplete fixture snapshot can be repaired')
                snapshot['prepared'] = dict(models=[])
                connection.execute('UPDATE task_controls SET execution_snapshot_json=? WHERE task_id=?',
                                   (json.dumps(snapshot), manifest['task_id']))
            else:
                task_reference(connection, owner, manifest['patient_id'], manifest['task_id'],
                               manifest['image_id'], manifest['model_id'], manifest['baseline']['raw'][0]['raw_version'])
        record = dict(reason='Initial fixture omitted managed task references required by review context API',
                      raw_formal_assets_cases_unchanged=True, task_id=manifest['task_id'])
        record['prepared_model_metadata'] = 'empty legacy model catalog; no model inference claimed'
        with (root/('preparation-repair-'+datetime.now().strftime('%H%M%S')+'.json')).open('x', encoding='utf-8') as stream:
            json.dump(record, stream, indent=2)
        print(json.dumps(record))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('prepare').add_argument('--frontend-dist', required=True)
    serving = commands.add_parser('serve')
    serving.add_argument('--fixture', required=True)
    serving.add_argument('--port', type=int, default=8004, choices=range(8004, 8010))
    verifying = commands.add_parser('verify')
    verifying.add_argument('--fixture', required=True)
    verifying.add_argument('--download', required=True)
    verifying.add_argument('--output', required=True)
    commands.add_parser('repair-unstarted-fixture').add_argument('--fixture', required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args.frontend_dist)
    elif args.command == 'serve':
        serve(args.fixture, args.port)
    elif args.command == 'verify':
        verify(args.fixture, args.download, args.output)
    else:
        repair_unstarted_fixture(args.fixture)


if __name__ == '__main__':
    main()
