from contextlib import closing
from copy import deepcopy
import sqlite3
from test_review_store import ReviewStoreTests
from src.dental_detection.legacy_import import import_legacy_snapshot
from src.dental_detection.legacy_review import LegacyReviewUnavailable
from src.dental_detection.schemas.review import DraftSyncRequest
from src.dental_detection.config import MODEL_REGISTRY


class LegacySnapshotImportTests(ReviewStoreTests):
    def snapshot(self):
        with self.store.connection() as connection:
            asset = dict(connection.execute("SELECT * FROM image_assets WHERE id=?", (self.raw.image_id,)).fetchone())
        model = dict(original_asset="original", raw_detections=[{"class": "Caries", "confidence": 0.9,
            "x1": 1, "y1": 2, "x2": 1.5, "y2": 3}],
            review_decisions={"box-1": {"class": "Impacted", "included": False}}, review_confirmed=True)
        models = [model, deepcopy(model)]
        for saved, registered in zip(models, MODEL_REGISTRY.values()):
            saved["weights_sha256"] = registered["weights_sha256"]
            saved["model_path"] = "missing/historical/weights.pt"
        return dict(case_format_version=2, owner_user_id=self.owner, patient_id=asset["patient_id"],
            task_id=self.raw.task_id, image_assets={"original": {**asset, "image_id": asset["id"], "role": "original"}},
            model_results=models)

    def run_import(self, snapshot):
        return import_legacy_snapshot(self.store, self.owner, snapshot)

    def test_bi36_complete_snapshot_repeat_preserves_edits(self):
        snapshot = self.snapshot()
        before = deepcopy(snapshot)
        results = self.run_import(snapshot)
        self.assertEqual(len(results), 2)
        self.assertEqual([self.store.raw(self.owner, result.revision.raw_version).model_id for result in results],
                         [record["model_id"] for record in MODEL_REGISTRY.values()])
        version = results[0].revision.raw_version
        box = results[0].boxes[0].model_dump()
        box.update(category="Periapical_Lesion", confirmed=False)
        draft = self.store.sync(self.owner, DraftSyncRequest(raw_version=version,
            expected_draft_revision=1, epoch=1, boxes=[box]))
        self.assertEqual(self.run_import(snapshot), results)
        self.assertEqual(self.store.draft(self.owner, version), draft)
        self.assertEqual(snapshot, before)
        for result in results:
            raw = self.store.raw(self.owner, result.revision.raw_version)
            self.assertEqual(raw.predictions[0].category, "Caries")
            self.assertEqual(raw.predictions[0].x2, 1.5)
            self.assertEqual(self.store.formal(self.owner, raw.raw_version), result)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT source FROM review_revisions").fetchall(), [("legacy",), ("legacy",)])

    def test_bi37_second_model_failure_rolls_back_first(self):
        snapshot = self.snapshot()
        snapshot["model_results"][1]["original_asset"] = "broken"
        with self.assertRaises(LegacyReviewUnavailable):
            self.run_import(snapshot)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT model_id FROM raw_results").fetchall(), [("model",)])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_drafts").fetchone()[0], 0)
