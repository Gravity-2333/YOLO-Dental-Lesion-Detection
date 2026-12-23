"""EV22: one offline legacy copy upgrade through the real CLI, with source rollback proof."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from p0_runtime import ROOT, isolated_runtime


def main():
    with isolated_runtime('P5-01/ev22-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_legacy_migration import LegacyMigrationTests
        fixture = LegacyMigrationTests()
        fixture.setUp()
        source, target = output / 'source-v2', output / 'target-v13'
        try:
            fixture.prepare_source()
            shutil.copytree(fixture.root, source)
            owner = fixture.owner
        finally:
            fixture.doCleanups()
        database = source / 'workspace/workspace.sqlite3'
        before = hashlib.sha256(database.read_bytes()).hexdigest()
        assets = {p.relative_to(source).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (source / 'cases').rglob('*') if p.is_file()}
        home = output / 'home'
        home.mkdir()
        environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                           LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8')
        run = subprocess.run([sys.executable, str(ROOT / 'scripts/upgrade_workspace_copy.py'),
                              '--source', str(source), '--target', str(target), '--owner', owner],
                             cwd=ROOT, env=environment, capture_output=True, timeout=180,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        (output / 'cli.stdout').write_bytes(run.stdout)
        (output / 'cli.stderr').write_bytes(run.stderr)
        assert run.returncode == 0, 'Migration CLI failed; inspect retained stdout/stderr'
        result = json.loads(run.stdout.decode('utf-8-sig'))
        assert result['status'] == 'completed' and result['database_version'] == 13 and not result['activated']
        assert hashlib.sha256(database.read_bytes()).hexdigest() == before
        for key, digest in assets.items():
            assert hashlib.sha256((source / key).read_bytes()).hexdigest() == digest
            assert hashlib.sha256((target / key).read_bytes()).hexdigest() == digest
        with closing(sqlite3.connect((target / 'workspace/workspace.sqlite3').as_uri() + '?mode=ro', uri=True)) as connection:
            assert connection.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
            assert connection.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 13
            assert connection.execute('SELECT COUNT(*) FROM review_revisions').fetchone()[0] == 2
            assert connection.execute('SELECT COUNT(*) FROM saved_cases').fetchone()[0] == 1
        # The original v2 API still reads its retained data: no downgrade of the new copy.
        from src.dental_detection.workspace_store import WorkspaceStore
        original = WorkspaceStore(source)
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as connection:
            assert connection.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 2
            patient_id = connection.execute('SELECT id FROM patients LIMIT 1').fetchone()[0]
        assert original.get_patient(owner, patient_id) is not None
        evidence = dict(id='EV22', passed=True, cli_exit_code=run.returncode,
                        source_database_sha256=before, source_assets_preserved=len(assets),
                        target_version=13, imported_review_revisions=2, saved_cases=1,
                        activated=False, rollback_scope='retained v2 source read with original store; no GUI launch')
        (output / 'EV22.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        print(json.dumps(dict(output=str(output), **evidence)))


if __name__ == '__main__':
    main()
