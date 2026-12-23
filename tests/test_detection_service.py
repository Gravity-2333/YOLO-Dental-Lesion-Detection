"""Five selected service boundary scenarios (UL03--UL07)."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image
from src.dental_detection.services import DetectionServiceError, detect_model


class DetectionServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.model = Path(self.temp.name) / "model.pt"
        self.model.touch()
        self.image = Image.new("RGB", (64, 64))
        self.row = {"class": "Caries", "confidence": 0.9,
                    "x1": 1, "y1": 2, "x2": 20, "y2": 30}
        self.runner = Mock(return_value=(self.image, self.image, self.image,
                                       [Mock(as_row=Mock(return_value=self.row))], {0: "Caries"}))

    def detect(self):
        return detect_model("test", self.model, self.image, True, float("nan"), 9,
                            "cpu", inference_runner=self.runner)

    def test_success_preserves_raw_and_parameters(self):
        result = self.detect()
        self.runner.assert_called_once_with(image=self.image, model_path=self.model,
                                           use_clahe=True, conf=0.25, iou=0.99,
                                           imgsz=1280, device="cpu")
        self.assertNotIn("table", result)
        self.assertEqual(result["class_names"], {"0": "Caries"})
        raw = deepcopy(result["raw_detections"])
        result["detections"][0]["class"] = "Impacted"
        self.assertEqual(result["raw_detections"], raw)
        self.assertEqual(self.row["class"], "Caries")

    def test_missing_model(self):
        self.model = self.model.with_name("missing.pt")
        with self.assertRaises(DetectionServiceError) as caught:
            self.detect()
        self.assertEqual(caught.exception.context, "模型文件不存在")
        self.runner.assert_not_called()

    def test_unsupported_model(self):
        self.model = self.model.with_suffix(".txt")
        self.model.touch()
        with self.assertRaises(DetectionServiceError) as caught:
            self.detect()
        self.assertEqual(caught.exception.context, "模型文件格式不支持")
        self.runner.assert_not_called()

    def test_inference_failure(self):
        failure = RuntimeError("prediction failed")
        self.runner.side_effect = failure
        with self.assertRaises(DetectionServiceError) as caught:
            self.detect()
        self.assertIs(caught.exception.__cause__, failure)
        self.assertEqual(caught.exception.context, "推理失败")
        self.runner.assert_called_once()

    def test_empty_predictions(self):
        self.runner.return_value = (self.image, self.image, self.image, [], {})
        result = self.detect()
        self.assertEqual(result["raw_detections"], [])
        self.assertEqual(result["detections"], [])
