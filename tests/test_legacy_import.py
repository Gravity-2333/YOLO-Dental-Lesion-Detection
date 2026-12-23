from contextlib import closing
import sqlite3
from unittest.mock import patch
from test_review_store import ReviewStoreTests
from src.dental_detection import legacy_import
from src.dental_detection.schemas.review import DraftSyncRequest


class LegacyImportTests(ReviewStoreTests):
    def import_model(self):
        return legacy_import.import_legacy_model(self.store, self.owner,
            task_id=self.raw.task_id, image_id=self.raw.image_id, model_id="legacy-model",
            model={"raw_detections": [{"class": "Caries", "confidence": 0.9,
                                      "x1": 1, "y1": 2, "x2": 1.5, "y2": 3}],
                   "review_decisions": {"box-1": {"class": "Impacted", "included": False}},
                   "review_confirmed": True})

    def test_bi34_import_repeat_preserves_later_draft(self):
        imported = self.import_model()
        version = imported.revision.raw_version
        self.assertEqual(self.store.formal(self.owner, version), imported)
        self.assertEqual(self.store.raw(self.owner, version).predictions[0].category, "Caries")
        self.assertEqual(self.store.raw(self.owner, version).predictions[0].x2, 1.5)
        box = imported.boxes[0].model_dump()
        box["category"] = "Periapical_Lesion"
        box["confirmed"] = False
        draft = self.store.sync(self.owner, DraftSyncRequest(raw_version=version,
            expected_draft_revision=1, epoch=1, boxes=[box], all_confirmed=False))
        self.assertEqual(self.import_model(), imported)
        self.assertEqual(self.store.draft(self.owner, version), draft)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT source FROM review_revisions WHERE raw_version=?", (version,)).fetchall(), [("legacy",)])

    def test_bi35_failed_import_rolls_back_all_rows(self):
        original = legacy_import.canonical
        def fail_draft(payload):
            if set(payload) == {"boxes", "all_confirmed"}:
                raise RuntimeError("draft serialization failed")
            return original(payload)
        with patch.object(legacy_import, "canonical", side_effect=fail_draft):
            with self.assertRaisesRegex(RuntimeError, "draft serialization failed"):
                self.import_model()
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM raw_results WHERE model_id='legacy-model'").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_drafts").fetchone()[0], 0)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
