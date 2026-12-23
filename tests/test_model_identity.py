import unittest
from src.dental_detection.model_identity import resolve_legacy_model, ModelIdentityUnavailable
from src.dental_detection.legacy_review import convert_legacy_review


class ModelIdentityTests(unittest.TestCase):
    def test_ul15_unknown_digest_does_not_use_name_or_path(self):
        with self.assertRaises(ModelIdentityUnavailable):
            resolve_legacy_model({"weights_sha256": "0" * 64, "model": "YOLOv8m 原始结构",
                                  "model_path": "models/final_candidates/yolov8m_1280_full/weights/best.pt"})

    def test_ul16_legacy_category_spelling(self):
        result = convert_legacy_review({"raw_detections": [{"class": "Periapical Lesion",
            "confidence": 0.7, "x1": 1, "y1": 2, "x2": 10, "y2": 12}],
            "review_decisions": {"box-1": {"class": "根尖周病变", "included": True}},
            "review_confirmed": True}, width=64, height=64)
        self.assertEqual(result.predictions[0].category, "Periapical_Lesion")
        self.assertEqual(result.boxes[0].category, "Periapical_Lesion")
        self.assertEqual(result.review_status, "confirmed")
