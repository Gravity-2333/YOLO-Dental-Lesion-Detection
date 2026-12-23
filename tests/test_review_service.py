"""UL08: one review edit preserves sources and invalidates derived outputs."""
from copy import deepcopy
import unittest
from unittest.mock import Mock
from PIL import Image

from src.dental_detection.detection_review import prepare_review, review_token
from src.dental_detection.services.review import review_item


class ReviewServiceTests(unittest.TestCase):
    def test_review_isolates_models_and_invalidates_outputs(self):
        image = Image.new("RGB", (64, 64))
        first = prepare_review(dict(model="first", original=image, model_input=image,
                                    detections=[dict(class_id=0, **{"class": "Caries"},
                                                     confidence=0.9, x1=1, y1=2, x2=20, y2=30)]))
        second = prepare_review(dict(model="second", detections=[]))
        item = dict(patient_id="patient", task_id="task", result=first, all_results=[first, second],
                    report_path="old.zip", word_report_path="old.docx", zip_report_path="old.zip",
                    report_asset_ids={"zip": "old-id"}, advice="old AI advice", suggestion_type="ai")
        raw = deepcopy(first["raw_detections"])
        renderer = Mock(return_value=image)
        outcome = review_item(item, 0, "patient", review_token(item, first, 0), "edit",
                              first["detections"][0]["review_id"], "Impacted", True, renderer=renderer)
        self.assertTrue(outcome.changed)
        updated = outcome.item
        self.assertEqual(updated["result"]["raw_detections"], raw)
        self.assertEqual(first["raw_detections"], raw)
        self.assertEqual(first["detections"][0]["class"], "Caries")
        self.assertIs(updated["all_results"][1], second)
        self.assertEqual(second["review_revision"], 0)
        self.assertEqual(updated["result"]["detections"][0]["class"], "Impacted")
        self.assertFalse({"report_path", "word_report_path", "zip_report_path", "report_asset_ids"} & updated.keys())
        self.assertEqual(item["report_path"], "old.zip")
        self.assertEqual(updated["suggestion_type"], "default")
        self.assertNotEqual(updated["advice"], item["advice"])
        self.assertEqual(updated["summary"]["模型结果"][0]["原始检测数量"], 1)
        renderer.assert_called_once()
