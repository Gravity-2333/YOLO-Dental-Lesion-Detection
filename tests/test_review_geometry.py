import unittest
from src.dental_detection.legacy_review import convert_legacy_review
from src.dental_detection.schemas.review import DraftSyncRequest, ManualBox
from src.dental_detection.review_store import ReviewStore


class ReviewGeometryTests(unittest.TestCase):
    def setUp(self):
        self.row = {"class": "Caries", "confidence": 0.9, "x1": 1, "y1": 2, "x2": 1.5, "y2": 3}
        self.converted = convert_legacy_review({"raw_detections": [self.row],
            "review_decisions": {"box-1": {"class": "Caries", "included": True}}}, width=64, height=64)
        self.raw = {"width": 64, "height": 64,
                    "predictions": [self.converted.predictions[0].model_dump()]}

    def request(self, box):
        return DraftSyncRequest(raw_version="raw", expected_draft_revision=0, epoch=1, boxes=[box])

    def test_ul12_small_original_survives_conversion_and_sync_validation(self):
        boxes = ReviewStore._boxes(self.raw, self.request(self.converted.boxes[0]))
        self.assertEqual(boxes[0]["rectangle"], {key: self.row[key] for key in ("x1", "y1", "x2", "y2")})

    def test_ul13_small_geometry_edit_rejected(self):
        box = self.converted.boxes[0].model_dump()
        box["rectangle"]["x2"] = 1.75
        with self.assertRaisesRegex(ValueError, "Edited rectangle"):
            ReviewStore._boxes(self.raw, self.request(box))

    def test_ul14_small_manual_box_rejected(self):
        with self.assertRaises(ValueError):
            ManualBox(source="manual", box_id="new-box", category="Caries", included=True,
                      confirmed=False, rectangle={key: self.row[key] for key in ("x1", "y1", "x2", "y2")})
