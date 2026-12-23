import sys
import unittest
from p0_runtime import ROOT, isolated_runtime

SCENARIOS = dict(zip((f"AC{i:02}" for i in range(1, 9)), (
    "unauthenticated_case", "reject_path_input", "revision_conflict", "foreign_asset",
    "unavailable_backend", "health", "missing_revision", "internal_error_redaction")))
SCENARIOS.update(AC09="case_response", AC10="case_rejects_internal_fields",
                 UL09="rejects_nonlocal_configuration")
SCENARIOS.update(AC11="duplicate_review_boxes", AC12="manual_confidence_rejected",
                 AC13="draft_then_explicit_commit")
SCENARIOS.update(AC33="maintenance_status_requires_auth_and_redacts_restart_target")
INTEGRATION = {
    "BI23": "test_patient_api.PatientApiTests.test_bi23_readonly_patient_query",
    "BI24": "test_patient_api.PatientApiTests.test_bi24_foreign_patient_rejected",
}


def main():
    selected = sys.argv[1:]
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= (SCENARIOS.keys() | INTEGRATION.keys()):
        raise SystemExit("Specify unique IDs: " + ", ".join([*SCENARIOS, *INTEGRATION]))
    with isolated_runtime("P1-02/contracts") as (output, _):
        sys.path.insert(0, str(ROOT / "tests"))
        names = [INTEGRATION[key] if key in INTEGRATION else
                 f"test_api_contracts.ApiContractTests.test_{key.lower()}_{SCENARIOS[key]}" for key in selected]
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        with (output / ("-".join(selected) + ".txt")).open("x", encoding="utf-8") as log:
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
        print(f"{result.testsRun} scenarios; failures={len(result.failures)}, errors={len(result.errors)}")
        if not result.wasSuccessful():
            raise SystemExit(1)


if __name__ == "__main__":
    main()
