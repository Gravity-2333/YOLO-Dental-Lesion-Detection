from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_review_store import ReviewStoreTests
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection.task_schema import migrate_task_workspace
from src.dental_detection.report_schema import migrate_report_workspace
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.draft_trash_schema import migrate_draft_trash_workspace
from src.dental_detection.draft_lifecycle import DraftLifecycle
from src.dental_detection.edit_lease import EditLease, LeaseIdentity
from src.dental_detection.review_store import ReviewConflict, ReviewNotFound
from src.dental_detection.schemas.review import ReviewCommitRequest
from src.dental_detection.schemas.draft_lifecycle import DraftRestoreRequest
from src.dental_detection.services.leased_review import LeasedReview
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup
from src.dental_detection import draft_trash_schema


class DraftLifecycleTests(ReviewStoreTests):
    def test_bi89_migration_failure_keeps_v8_schema_and_rows(self):
        for migrate in (migrate_case_workspace, migrate_legacy_source_workspace, migrate_task_workspace,
                        migrate_report_workspace, migrate_advice_workspace):
            migrate(self.root)
        def snapshot():
            with self.store.connection() as connection:
                definitions = [tuple(row) for row in connection.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name")]
                tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
                records = {name: [tuple(row) for row in connection.execute(f'SELECT * FROM "{name}"')]
                           for name in tables}
                return definitions, records
        before = snapshot()
        with patch.object(draft_trash_schema, "now", side_effect=RuntimeError("injected v9 DDL failure")):
            with self.assertRaisesRegex(RuntimeError, "injected v9"):
                migrate_draft_trash_workspace(self.root)
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
        self.assertTrue(list((self.root / "backups").glob("*.zip")))

    def test_bi88_latest_discard_restore_old_content_and_backup(self):
        # One continuous draft lifecycle; no model execution or real workspace.
        for migrate in (migrate_case_workspace, migrate_legacy_source_workspace, migrate_task_workspace,
                        migrate_report_workspace, migrate_advice_workspace):
            migrate(self.root)
        migrated = migrate_draft_trash_workspace(self.root)
        self.assertTrue(migrated.backup.is_file())
        self.assertEqual(migrated.version, 9)
        self.assertFalse(migrate_draft_trash_workspace(self.root).migrated)
        leases = EditLease(lambda session, owner: session == "owner-session" and owner == self.owner)
        identity = LeaseIdentity("owner-session", self.owner, "tab")
        epoch = leases.acquire(identity).epoch
        service = LeasedReview(self.root, leases)
        reader = DraftLifecycle(self.root)
        raw_version = self.raw.raw_version
        other = self.store.register_raw(self.owner, task_id=self.raw.task_id, image_id=self.raw.image_id,
            model_id="other-model", width=64, height=64,
            predictions=[p.model_dump() for p in self.raw.predictions])

        def sync(revision, category):
            self.box["category"] = category
            return service.sync(identity, self.request(revision).model_copy(update={"epoch": epoch}))

        def command(draft):
            return ReviewCommitRequest(epoch=epoch, expected_draft_revision=draft.draft_revision)

        draft = sync(0, "Impacted")
        reset = service.discard(identity, raw_version, command(draft))
        first = reader.discarded(self.owner, raw_version)
        self.assertEqual(first.draft.boxes[0].category, "Impacted")
        self.assertIsNone(reset.base_revision_id)
        self.assertFalse(reset.boxes[0].confirmed)
        self.assertEqual(reset.boxes[0].category, "Caries")
        self.assertGreater(reset.draft_revision, draft.draft_revision)
        with self.assertRaises(ReviewConflict):
            service.discard(identity, raw_version, command(draft))
        with self.assertRaises(ReviewNotFound):
            reader.discarded("foreign-owner", raw_version)
        with self.assertRaises(ReviewNotFound):
            reader.discarded(self.owner, other.raw_version)
        new = sync(reset.draft_revision, "Periapical_Lesion")
        with self.assertRaises(ReviewConflict):
            service.restore(identity, raw_version, DraftRestoreRequest(**command(new).model_dump(), snapshot_id=first.snapshot_id))
        self.assertEqual(self.store.draft(self.owner, raw_version), new)
        reset = service.discard(identity, raw_version, command(new))
        latest = reader.discarded(self.owner, raw_version)
        self.assertNotEqual(latest.snapshot_id, first.snapshot_id)
        self.assertEqual(latest.draft.boxes[0].category, "Periapical_Lesion")
        # New formal revision after discard; restoring must not roll it back.
        confirmed = sync(reset.draft_revision, "Caries")
        formal = service.commit(identity, raw_version, command(confirmed))
        # Editing then undoing leaves active storage state but no pending content.
        changed = sync(confirmed.draft_revision, "Impacted")
        confirmed = sync(changed.draft_revision, "Caries")
        self.assertEqual(confirmed.boxes, formal.boxes)
        with self.store.connection() as connection:
            self.assertEqual(connection.execute("SELECT state FROM review_drafts WHERE raw_version=?", (raw_version,)).fetchone()[0], "active")
        restored = service.restore(identity, raw_version,
            DraftRestoreRequest(**command(confirmed).model_dump(), snapshot_id=latest.snapshot_id))
        self.assertEqual(restored.draft.base_revision_id, formal.revision.revision_id)
        self.assertEqual(restored.draft.boxes[0].category, "Periapical_Lesion")
        self.assertTrue(restored.source.from_older_version)
        self.assertIsNone(restored.source.source_base_revision_id)
        self.assertEqual(reader.recovery_source(self.owner, raw_version), restored.source)
        self.assertEqual(self.store.formal(self.owner, raw_version), formal)
        with self.assertRaises(ReviewNotFound):
            reader.discarded(self.owner, raw_version)
        with self.store.connection() as connection:
            records = {name: connection.execute(f"SELECT * FROM {name}").fetchall()
                       for name in ("raw_results", "review_revisions", "review_drafts", "review_draft_trash", "review_draft_recoveries")}
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 1)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as folder:
            target = Path(folder) / "restored"
            result = restore_workspace_backup(archive, target, str(self.root))
            reopened = DraftLifecycle(target)
            self.assertEqual(result["counts"]["review_draft_recoveries"], 1)
            self.assertEqual(reopened.draft(self.owner, raw_version), restored.draft)
            self.assertEqual(reopened.recovery_source(self.owner, raw_version), restored.source)
            self.assertEqual(reopened.raw(self.owner, raw_version), self.raw)
            self.assertEqual(reopened.raw(self.owner, other.raw_version), other)
            with reopened.connection() as connection:
                for name, expected in records.items():
                    self.assertEqual([tuple(row) for row in connection.execute(f"SELECT * FROM {name}")],
                                     [tuple(row) for row in expected])
        # Discard recovered draft back to current formal, then restore/submit it.
        reset = service.discard(identity, raw_version, command(restored.draft))
        self.assertEqual(reset.boxes, formal.boxes)
        latest = reader.discarded(self.owner, raw_version)
        restored = service.restore(identity, raw_version,
            DraftRestoreRequest(**command(reset).model_dump(), snapshot_id=latest.snapshot_id))
        self.assertFalse(restored.source.from_older_version)
        submitted = service.commit(identity, raw_version, command(restored.draft))
        self.assertEqual(submitted.revision.parent_revision_id, formal.revision.revision_id)
        self.assertEqual(submitted.boxes[0].category, "Periapical_Lesion")
        with self.assertRaises(ReviewNotFound):
            reader.recovery_source(self.owner, raw_version)
        self.assertEqual(self.store.raw(self.owner, raw_version), self.raw)
