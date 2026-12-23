"""Loopback-only P2 real-model UI fixture; never opens a user workspace."""
import argparse
import stat
from pathlib import Path
from p0_runtime import ROOT, isolated_runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--create', action='store_true')
    parser.add_argument('--port', type=int, default=8003)
    parser.add_argument('--frontend-dist', default=str(ROOT / 'artifacts/P2-04/workbench-application-build'))
    args = parser.parse_args()
    parent = (ROOT / 'artifacts/P2-04/workbench-runtime').resolve()
    root = Path(args.fixture).absolute()
    if root.parent.resolve() != parent or not root.name.startswith('ev04-'):
        raise ValueError('Expected a named EV04 fixture directly under workbench-runtime')
    for part in (root, *root.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)):
            raise ValueError('Fixture paths cannot be links')
    frontend = Path(args.frontend_dist).resolve(strict=True)
    if not frontend.is_relative_to((ROOT / 'artifacts/P2-04').resolve()):
        raise ValueError('Fixture build must be under artifacts/P2-04')
    with isolated_runtime('P2-04/workbench-runtime/cache'):
        from src.dental_detection.workspace_store import WorkspaceStore
        from src.dental_detection.review_schema import migrate_review_workspace
        from src.dental_detection.case_schema import migrate_case_workspace
        from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
        from src.dental_detection.task_schema import migrate_task_workspace
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.api.runtime import api_runtime
        from src.dental_detection.api.config import ApiConfig
        import uvicorn

        if args.create:
            root.mkdir(parents=True, exist_ok=False)
            store = WorkspaceStore(root)
            owner = store.create_user('p2-synthetic-owner', 'owner')
            migrate_review_workspace(root)
            migrate_case_workspace(root)
            migrate_legacy_source_workspace(root)
            migrate_task_workspace(root)
            passwords = PasswordStore(root / 'security/password.json')
            # Public synthetic credential for this isolated loopback fixture only.
            passwords.initialize(owner.id, 'p2-fixture-password-only')
        else:
            if not (root / 'workspace/workspace.sqlite3').is_file():
                raise ValueError('Existing EV04 fixture required for restart')
            passwords = PasswordStore(root / 'security/password.json')
        config = ApiConfig(port=args.port, frontend_dist=str(frontend))
        with api_runtime(root, config, passwords=passwords) as app:
            print('EV04 isolated workspace: ' + str(root), flush=True)
            uvicorn.run(app, host=config.host, port=config.port, workers=1,
                        proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
