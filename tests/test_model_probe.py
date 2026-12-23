import unittest
from src.dental_detection.model_probe import ModelCheckError, checked_names


class ModelProbeTests(unittest.TestCase):
    def test_ul34_wrong_taxonomy_is_refused_without_changing_input(self):
        names = {0: "Caries", 1: "Periapical_Lesion", 2: "Other_Lesion"}
        original = dict(names)
        with self.assertRaises(ModelCheckError) as error:
            checked_names(names)
        self.assertEqual(error.exception.code, "model_classes_mismatch")
        self.assertEqual(names, original)
