"""Migrate a new restored copy; never activate or upgrade the source workspace."""
import hashlib
import json
from pathlib import Path

from .legacy_import import import_legacy_snapshot
from .legacy_review import LegacyReviewUnavailable
from .model_identity import ModelIdentityUnavailable
from .review_schema import migrate_review_workspace
from .case_schema import migrate_case_workspace
from .legacy_source_schema import migrate_legacy_source_workspace
from .legacy_sources import import_legacy_summary
from .review_store import ReviewStore, ReviewConflict, ReviewNotFound
from .workspace_backup import create_workspace_backup, restore_workspace_backup, MAX_METADATA_BYTES


def migrate_legacy_copy(source_dir, target_dir, owner, *, _before_publish=None):
    source = Path(source_dir).expanduser().resolve()
    target = Path(target_dir).expanduser()
    # Reject invalid destinations before creating even the source safety backup.
    if not target.is_absolute():
        raise ValueError("Absolute target directory required")
    target = target.resolve()
    if target.exists() or source == target or source in target.parents or target in source.parents:
        raise ValueError("A new directory outside the source workspace is required")
    if not target.parent.is_dir():
        raise ValueError("Target parent must exist")
    archive = create_workspace_backup(str(source), purpose="before_legacy_copy")
    restored = restore_workspace_backup(archive, target, str(source), activate=False,
                                        _before_publish=_before_publish)
    migration = migrate_review_workspace(target)
    publication = migrate_case_workspace(target)
    sources = migrate_legacy_source_workspace(target)
    def authorize(connection, context):
        return connection.in_transaction and context.owner_id == owner and context.action == "import_legacy"
    store = ReviewStore(target, authorize=authorize)
    report = dict(format_version=1, activated=False, schema_version=sources.version,
                  source_backup=str(archive), restore_safety_backup=restored["safety_backup"],
                  schema_backup=str(migration.backup) if migration.backup else None,
                  case_schema_backup=str(publication.backup) if publication.backup else None,
                  source_schema_backup=str(sources.backup) if sources.backup else None, cases=[])
    report_path = target / "legacy-migration-report.json"
    def persist():
        pending = report_path.with_suffix(".pending")
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(report_path)
    report["status"] = "running"
    persist()
    for path in sorted((target / "cases").glob("case_*.json")):
        item = dict(file=path.name, status="failed")
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(target) or path.stat().st_size > MAX_METADATA_BYTES:
                raise LegacyReviewUnavailable("Invalid snapshot file")
            content = path.read_bytes()
            item["sha256"] = hashlib.sha256(content).hexdigest()
            snapshot = json.loads(content)
            if not isinstance(snapshot, dict):
                raise LegacyReviewUnavailable("Invalid snapshot object")
            if snapshot.get("case_format_version", 1) == 1:
                source_id = import_legacy_summary(store, owner, snapshot)
                item.update(status="summary_only", code="original_snapshot_unavailable", source_id=source_id)
            else:
                results = import_legacy_snapshot(store, owner, snapshot)
                item.update(status="imported", revision_ids=[result.revision.revision_id for result in results])
        except ModelIdentityUnavailable:
            item["code"] = "model_identity_unavailable"
        except ReviewNotFound:
            item["code"] = "context_mismatch"
        except ReviewConflict:
            item["code"] = "review_conflict"
        except (ValueError, TypeError, KeyError, OSError):
            item["code"] = "invalid_or_unavailable_snapshot"
        report["cases"].append(item)
        persist()
    report["status"] = "completed_with_failures" if any(item["status"] == "failed" for item in report["cases"]) else "completed"
    persist()
    return report_path, report
