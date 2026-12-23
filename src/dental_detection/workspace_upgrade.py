"""Offline copy upgrade using the existing versioned migrations and backup boundary."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat


def _path(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Use absolute workspace paths without parent traversal')
    for parent in (path, *path.parents):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if parent.is_symlink() or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise ValueError('Linked workspace paths are not supported')
    return path


def _source_version(source, owner):
    database = _path(source / 'workspace/workspace.sqlite3')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as connection:
        versions = [row[0] for row in connection.execute('SELECT version FROM schema_migrations ORDER BY version')]
        if not versions or versions[-1] not in range(2, 13) or versions != list(range(1, versions[-1] + 1)):
            raise ValueError('A contiguous v2 through v12 source is required')
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or connection.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Source database integrity check failed')
        if connection.execute('SELECT role,is_active FROM users WHERE id=?', (owner,)).fetchone() != ('owner', 1):
            raise ValueError('Source does not belong to the selected active owner')
        return versions[-1]


def upgrade_workspace_copy(source, target, owner):
    from .api.runtime import workspace_process_lock
    from .api.workspace_validation import validate_workspace_schema
    from .launch_workspace import LaunchWorkspace
    from .legacy_migration import migrate_legacy_copy
    from .workspace_backup import create_workspace_backup, inspect_workspace_backup, restore_workspace_backup
    from .task_schema import migrate_task_workspace
    from .report_schema import migrate_report_workspace
    from .advice_schema import migrate_advice_workspace
    from .draft_trash_schema import migrate_draft_trash_workspace
    from .case_trash_schema import migrate_case_trash_workspace
    from .report_trash_schema import migrate_report_trash_workspace
    from .history_trash_schema import migrate_history_trash_workspace
    from .batch_report_schema import migrate_batch_report_workspace

    source, target = _path(source), _path(target)
    if not source.is_dir() or target.exists() or not target.parent.is_dir():
        raise ValueError('Source must exist and target must be a new directory with an existing parent')
    source, target = source.resolve(), target.resolve()
    if source == target or source in target.parents or target in source.parents:
        raise ValueError('Source and target must be separate, non-nested directories')
    if LaunchWorkspace(target).read(create_control=False) is not None:
        raise ValueError('Target already has a host launch selection')
    report = dict(format_version=1, source=str(source), target=str(target), activated=False,
                  status='running', completed_versions=[])

    def persist(root=target):
        path = root / 'workspace-upgrade-report.json'
        pending = path.with_suffix('.pending')
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        pending.replace(path)

    with workspace_process_lock(source):
        version = _source_version(source, owner)
        report['source_version'] = version
        old_report = source / 'legacy-migration-report.json'
        if version >= 5 and old_report.exists():
            if old_report.is_symlink() or old_report.stat().st_size > 8 * 1024 * 1024:
                raise ValueError('Invalid previous legacy migration report')
            if json.loads(old_report.read_text(encoding='utf-8')).get('status') != 'completed':
                raise ValueError('Resolve previous legacy migration failures before upgrading')
        # The caller must stop legacy writers: they do not honor this API process lock.
        if version < 5:
            legacy_path, legacy = migrate_legacy_copy(source, target, owner, _before_publish=persist)
            report.update(source_backup=legacy['source_backup'], legacy_report=str(legacy_path))
            if legacy['status'] != 'completed':
                report.update(status='legacy_import_failed', database_version=5)
                persist()
                return report
            version = 5
        else:
            archive = create_workspace_backup(str(source), purpose='before_workspace_upgrade_copy')
            if inspect_workspace_backup(archive)['manifest']['database_version'] != version:
                raise ValueError('Source version changed during backup')
            restored = restore_workspace_backup(archive, target, str(source), activate=False,
                                                _before_publish=persist)
            report.update(source_backup=str(archive), restore_safety_backup=restored['safety_backup'])
        persist()
        try:
            with workspace_process_lock(target):
                steps = ((6, migrate_task_workspace), (7, migrate_report_workspace),
                         (8, migrate_advice_workspace), (9, migrate_draft_trash_workspace),
                         (10, migrate_case_trash_workspace), (11, migrate_report_trash_workspace),
                         (12, migrate_history_trash_workspace), (13, migrate_batch_report_workspace))
                for destination, migrate in steps:
                    if destination > version:
                        migrate(target)
                        report['completed_versions'].append(destination)
                        report['database_version'] = destination
                        persist()
                validate_workspace_schema(target, owner)
                report['status'] = 'completed'
                persist()
        except BaseException as exc:
            report.update(status='failed', error_type=type(exc).__name__)
            persist()
            raise
    return report
