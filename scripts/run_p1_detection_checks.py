"""Explicit P1 detection scenarios, isolated from the real workspace."""
import argparse
import sys
import unittest
from p0_runtime import ROOT, isolated_runtime

SCENARIOS = {
    "UL03": "test_success_preserves_raw_and_parameters",
    "UL04": "test_missing_model",
    "UL05": "test_unsupported_model",
    "UL06": "test_inference_failure",
    "UL07": "test_empty_predictions",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="+", choices=[*SCENARIOS, "BI06+BI11"])
    args = parser.parse_args()
    if args.ids == ["BI06+BI11"]:
        from run_p0_workflow import main as workflow
        workflow(task="P1-01/real", detection_only=True)
        return
    if "BI06+BI11" in args.ids:
        parser.error("Run real inference in a separate process")
    with isolated_runtime("P1-01/unit") as (output, _):
        sys.path.insert(0, str(ROOT / "tests"))
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(
            "test_detection_service.DetectionServiceTests." + SCENARIOS[key]) for key in args.ids)
        with (output / ("-".join(args.ids) + ".txt")).open("x", encoding="utf-8") as log:
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
        print(f"{args.ids}: {result.testsRun} run; failures={len(result.failures)}, errors={len(result.errors)}")
        if not result.wasSuccessful():
            raise SystemExit(1)


if __name__ == "__main__":
    main()
