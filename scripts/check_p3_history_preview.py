"""Read back EV13 preservation after the browser workflow; never changes its data."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import sqlite3

from PIL import Image

from p0_runtime import ROOT
from p3_preview_paths import artifact_path, preview_build


def checksum(value):
    return hashlib.sha256(value).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--download', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    fixture = artifact_path(args.fixture)
    if fixture.parent != (ROOT / 'artifacts/P3-01').resolve() or not fixture.name.startswith('browser-synthetic-'):
        raise ValueError('Only a named synthetic P3 fixture is accepted')
    manifest = json.loads(artifact_path(fixture/'synthetic-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('scenario') != 'EV13' or manifest.get('source') != 'new synthetic fixture' or manifest.get('schema') != 13:
        raise ValueError('Synthetic EV13 manifest required')
    _, build = preview_build(manifest['frontend'])
    if build != manifest['build']:
        raise ValueError('Prepared frontend changed')
    output = artifact_path(args.output)
    if output.parent != (ROOT/'artifacts/P3-01').resolve() or not output.name.startswith('ev13-browser-'):
        raise ValueError('Expected named EV13 evidence directory')
    baseline = manifest['baseline']
    download = Path(args.download).resolve(strict=True)
    with sqlite3.connect(artifact_path(fixture/'workspace/workspace.sqlite3').as_uri()+'?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        raw = [dict(row) for row in connection.execute('SELECT raw_version,content_sha256 FROM raw_results ORDER BY raw_version')]
        if raw != baseline['raw_results']:
            raise ValueError('Original result identities changed')
        for row in connection.execute('SELECT payload_json,content_sha256 FROM raw_results'):
            canonical = json.dumps(json.loads(row['payload_json']), ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
            if checksum(canonical.encode('utf-8')) != row['content_sha256']:
                raise ValueError('Original payload changed')
        assets = [dict(row) for row in connection.execute('SELECT id,storage_key,sha256 FROM image_assets ORDER BY id')]
        if assets != baseline['assets'] or any(checksum(artifact_path(fixture/asset['storage_key']).read_bytes()) != asset['sha256'] for asset in assets):
            raise ValueError('Original image assets changed')
        if [row[0] for row in connection.execute('SELECT case_id FROM saved_cases ORDER BY case_id')] != baseline['saved_case_ids']:
            raise ValueError('Saved case identities changed')
        if checksum((fixture/'history/检测历史.jsonl').read_bytes()) != baseline['legacy_history_sha256']:
            raise ValueError('Legacy JSONL changed')
        states = {table: [dict(row) for row in connection.execute('SELECT state,revision FROM '+table)]
                  for table in ('case_lifecycle', 'report_lifecycle', 'history_lifecycle')}
        expected = dict(state='active', revision=2)
        if states['case_lifecycle'] != [expected] or states['report_lifecycle'] != [expected] or states['history_lifecycle'] != [expected]*3:
            raise ValueError('Expected each selected record recycled and restored exactly once')
        report = connection.execute('SELECT a.storage_key,j.file_sha256,j.byte_size FROM report_assets a JOIN report_jobs j ON j.asset_id=a.id WHERE a.id=?', (manifest['report_id'],)).fetchone()
        content = download.read_bytes()
        if content != artifact_path(fixture/report['storage_key']).read_bytes() or checksum(content) != report['file_sha256'] or len(content) != report['byte_size']:
            raise ValueError('Browser download differs from stored report')
        with Image.open(io.BytesIO(content)) as image:
            saved = json.loads(image.info['dental_result_source'])
        revision = saved['target']['revision_id']
        formal = json.loads(connection.execute('SELECT payload_json FROM review_revisions WHERE revision_id=?', (revision,)).fetchone()[0])
        if formal['boxes'] != saved['boxes'] or formal['revision']['raw_version'] != saved['raw_version'] or connection.execute('SELECT COUNT(*) FROM review_revisions').fetchone()[0] != 1:
            raise ValueError('Saved formal result differs from original report snapshot')
        if 'formal_results' in baseline and [dict(row) for row in connection.execute('SELECT revision_id,content_sha256 FROM review_revisions ORDER BY revision_id')] != baseline['formal_results']:
            raise ValueError('Formal result digests changed')
    shutil.copy2(download, output/'downloaded-report.png')
    result = dict(scenario='EV13', fixture=str(fixture), build=build, states=states,
        download=dict(source=str(download), saved_copy=str(output/'downloaded-report.png'), bytes=len(content), sha256=checksum(content)),
        preserved=['raw payload/digest/count', 'image asset records/actual bytes', 'saved case IDs/count', 'legacy JSONL bytes', 'formal version/boxes matched seeded report snapshot'],
        browser_steps=['login/acquire', 'case recycle/read-only/restore', 'report recycle/download/restore', 'task history single recycle/restore', 'legacy patient fixed two-record batch recycle/restore'],
        limitations=['synthetic one-model case; task has no managed items; no new inference', 'native confirmation/focus interrupted responses; explicit status readback, no write replay', 'generation recheck required explicit GET retries', 'full-page capture unavailable; native viewport screenshots only', 'new-task patient batch, legacy case recycle, Word layout, device/scale/fault combinations unproven'])
    (output/'EV13.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(states=states, download=result['download'], formal_revision=revision), ensure_ascii=False))


if __name__ == '__main__':
    main()
