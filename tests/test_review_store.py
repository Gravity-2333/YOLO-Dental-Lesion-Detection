from copy import deepcopy
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from src.dental_detection.review_schema import migrate_review_workspace
from src.dental_detection.review_store import ReviewStore, ReviewConflict
from src.dental_detection.schemas.review import DraftSyncRequest
from src.dental_detection.workspace_store import WorkspaceStore


class ReviewStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        store = WorkspaceStore(self.root)
        self.owner = store.create_user("owner", "owner").id
        patient = store.create_patient(self.owner, "patient")
        task = store.create_detection_task(self.owner, patient.id, "model")
        image_path = self.root / "cases/assets/fixture.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        from PIL import Image
        Image.new("RGB", (64, 64)).save(image_path)
        image = store.register_image(self.owner, patient.id, task.id,
            original_name="fixture.png", storage_key="cases/assets/fixture.png", mime_type="image/png",
            sha256=hashlib.sha256(image_path.read_bytes()).hexdigest(), byte_size=image_path.stat().st_size,
            width=64, height=64)
        migrate_review_workspace(self.root)
        self.contexts = []
        def authorize(connection, context):
            self.assertTrue(connection.in_transaction)
            self.contexts.append(context)
            return True
        self.store = ReviewStore(self.root, authorize=authorize)
        self.raw = self.store.register_raw(self.owner, task_id=task.id, image_id=image.id,
            model_id="model", width=64, height=64, predictions=[dict(raw_box_id="box-1", category="Caries",
                                                                  confidence=0.9, x1=1, y1=2, x2=20, y2=30)])
        self.box = dict(source="model", box_id="box-1", raw_box_id="box-1", category="Caries",
                        rectangle=dict(x1=1, y1=2, x2=20, y2=30), included=True, confirmed=True)

    def request(self, revision=0):
        return DraftSyncRequest(raw_version=self.raw.raw_version, expected_draft_revision=revision,
                                epoch=1, boxes=[self.box], all_confirmed=True)

    def test_bi27_commit_reopen_and_idempotency(self):
        before = self.raw.model_dump()
        draft = self.store.sync(self.owner, self.request())
        published = []
        def publish(connection, result):
            self.assertTrue(connection.in_transaction)
            published.append(result.revision.revision_id)
            return True
        result = self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=draft.draft_revision,
                                   epoch=1, publish=publish)
        self.assertEqual(result.revision.review_status, "confirmed")
        repeated = self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=draft.draft_revision,
                                     epoch=1, publish=publish)
        self.assertEqual(repeated, result)
        self.assertEqual(len(published), 1)
        reopened = ReviewStore(self.root)
        self.assertEqual(reopened.raw(self.owner, self.raw.raw_version).model_dump(), before)
        self.assertEqual(reopened.draft(self.owner, self.raw.raw_version).base_revision_id, result.revision.revision_id)
        self.box["category"] = "Impacted"
        changed = self.store.sync(self.owner, self.request(draft.draft_revision))
        self.box["category"] = "Caries"
        restored = self.store.sync(self.owner, self.request(changed.draft_revision))
        same = self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=restored.draft_revision,
                                 epoch=1, publish=publish)
        self.assertEqual(same.revision.revision_id, result.revision.revision_id)
        self.assertEqual(len(published), 1)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT state FROM review_drafts").fetchone()[0], "submitted")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 1)

    def test_bi28_stale_draft_rejected(self):
        saved = self.store.sync(self.owner, self.request())
        self.box["category"] = "Impacted"
        with self.assertRaises(ReviewConflict):
            self.store.sync(self.owner, self.request())
        self.assertEqual(self.store.draft(self.owner, self.raw.raw_version), saved)

    def test_bi29_publication_failure_rolls_back(self):
        saved = self.store.sync(self.owner, self.request())
        def fail(connection, result):
            connection.execute("UPDATE patients SET notes='must rollback'")
            raise RuntimeError("publication failure")
        with self.assertRaisesRegex(RuntimeError, "publication failure"):
            self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=saved.draft_revision,
                              epoch=1, publish=fail)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT notes FROM patients").fetchone()[0], "")
        self.assertEqual(self.store.draft(self.owner, self.raw.raw_version), saved)
