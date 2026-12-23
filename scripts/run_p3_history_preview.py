"""Serve only a manifested synthetic EV13 fixture on loopback, with external AI off."""
import argparse
import json

from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path, preview_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--port', type=int, default=8004, choices=range(8004, 8010))
    args = parser.parse_args()
    root = artifact_path(args.fixture)
    if root.parent != (ROOT / 'artifacts/P3-01').resolve() or not root.name.startswith('browser-synthetic-'):
        raise ValueError('Only named synthetic P3 fixtures are accepted')
    manifest_path = artifact_path(root / 'synthetic-manifest.json')
    if manifest_path.stat().st_size > 64 * 1024:
        raise ValueError('Invalid synthetic manifest')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (manifest.get('source') != 'new synthetic fixture' or manifest.get('scenario') != 'EV13'
            or manifest.get('schema') != 13 or root != artifact_path(manifest['fixture'])):
        raise ValueError('An explicitly prepared synthetic EV13 workspace is required')
    for entry in root.rglob('*'):
        artifact_path(entry)
    artifact_path(root / 'workspace/workspace.sqlite3')
    passwords_path = artifact_path(root / 'security/password.json')
    frontend, build = preview_build(manifest['frontend'])
    if manifest.get('build') != build:
        raise ValueError('The prepared frontend build has changed')
    with isolated_runtime('P3-01/browser-runtime-cache') as (_, isolated):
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
            print('EV13 isolated synthetic fixture: ' + str(root), flush=True)
            print('EV13 frontend build: ' + build['build_id'], flush=True)
            uvicorn.run(app, host=config.host, port=config.port, workers=1, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
