"""EV29 empty synthetic application for narrow-screen read-only UI acceptance."""
import argparse
from datetime import datetime
from p0_runtime import isolated_runtime
from p3_preview_paths import preview_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frontend-dist', required=True)
    parser.add_argument('--port', type=int, default=8013)
    args = parser.parse_args()
    frontend, metadata = preview_build(args.frontend_dist)
    with isolated_runtime('P4-04/ev29-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.workspace_initialization import initialize_workspace
        from src.dental_detection.api.config import ApiConfig
        from src.dental_detection.api.runtime import api_runtime
        import uvicorn
        passwords = PasswordStore(output / 'security/password.json')
        # Public synthetic fixture credential, never a user password.
        passwords.initialize('ev29-synthetic-owner', 'ev29-browser-fixture-only')
        workspace = output / 'workspace'
        initialize_workspace(workspace, passwords)
        config = ApiConfig(port=args.port, frontend_dist=str(frontend))
        with api_runtime(workspace, config, passwords=passwords) as app:
            print('EV29 fixture: ' + str(output), flush=True)
            print('Build: ' + metadata['build_id'], flush=True)
            uvicorn.run(app, host=config.host, port=config.port, workers=1,
                        proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
