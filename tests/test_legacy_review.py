from copy import deepcopy
import unittest
from src.dental_detection.legacy_review import convert_legacy_review, LegacyReviewUnavailable


class LegacyReviewTests(unittest.TestCase):
    def test_ul10_preserves_original_and_decisions(self):
        model = dict(review_confirmed=True)
        model["raw_detections"] = [dict({"class": "Caries"}, confidence=0.913729, x1=1, y1=2, x2=10, y2=12)]
        model["review_decisions"] = {"box-1": {"class": "Impacted", "included": False}}
        model["detections"] = []
        before = deepcopy(model)
        result = convert_legacy_review(model, width=64, height=64)
        self.assertEqual(model, before)
        self.assertEqual(result.predictions[0].category, "Caries")
        self.assertEqual(result.predictions[0].confidence, 0.913729)
        self.assertEqual(result.boxes[0].category, "Impacted")
        self.assertFalse(result.boxes[0].included)
        self.assertTrue(result.boxes[0].confirmed)
        self.assertEqual(result.review_status, "modified")

    def test_ul11_missing_original_is_not_reconstructed(self):
        model = {"detections": [], "reviewed_detections": [], "review_decisions": {}}
        with self.assertRaises(LegacyReviewUnavailable):
            convert_legacy_review(model, width=64, height=64)
