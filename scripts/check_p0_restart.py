"""BI22: reopen the restored real case in a fresh process without model loading."""
import hashlib
import json
from unittest.mock import patch

from p0_runtime import ROOT, isolated_runtime


def main():
    with isolated_runtime("P0-03") as (output, _):
        import app
        from src.dental_detection import inference
        from src.dental_detection.personal_workspace import PERSONAL_PATIENT_ID

        root = output / "restored"
        case = max((root / "cases").glob("case_*.json"))
        with patch.object(app, "run_inference", side_effect=AssertionError("must not infer")), \
                patch.object(inference.DentalDetector, "__init__", side_effect=AssertionError("must not load model")):
            reopened = app.reopen_case_to_workbench(case.name, str(root), PERSONAL_PATIENT_ID, PERSONAL_PATIENT_ID, True)
        item = dict(zip(app.COMMON_OUTPUT_KEYS, reopened[1:1 + len(app.COMMON_OUTPUT_KEYS)]))["batch_state"][0]
        assert len(item["all_results"]) == 2
        assert item["result"]["review_status"] == "confirmed"
        result = {"id": "BI22", "category": "backend integration", "status": "passed",
                  "case": case.name, "model_loads": 0, "inference_calls": 0,
                  "review_status": "confirmed", "models": 2,
                  "original_pixels_sha256": hashlib.sha256(item["result"]["original"].tobytes()).hexdigest(),
                  "note": "fresh Python process using restored workspace; no browser/server restart test"}
        (output / "fresh-process-reopen.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("BI22 passed: fresh-process reopen without model loading or inference", flush=True)


if __name__ == "__main__":
    main()
