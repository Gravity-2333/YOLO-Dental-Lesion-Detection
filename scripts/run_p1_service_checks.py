"""Run explicitly selected followup service checks in isolated storage."""
import sys
import unittest
from p0_runtime import ROOT, isolated_runtime
from run_p0_checks import CASES


def main():
    selected = sys.argv[1:]
    allowed = {"BI17", "BI18", "BI20", "UL02", "BI21", "UL08"}
    if selected == ["BI08", "BI09", "BI10", "BI12", "BI13"]:
        from run_p0_workflow import main as workflow
        workflow(task="P1-01-followup/reports-real", stop_after="BI13")
        return
    if selected in (["BI06"], ["BI07"]):
        from run_p0_workflow import main as workflow
        workflow(task="P1-01-followup/" + ("cases-real" if selected == ["BI06"] else "review-real"), stop_after=selected[0])
        return
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= allowed:
        raise SystemExit("Select BI06 alone, or unique IDs from " + str(sorted(allowed)))
    with isolated_runtime("P1-01-followup/cases") as (output, _):
        sys.path.insert(0, str(ROOT / "tests"))
        suite = unittest.defaultTestLoader.loadTestsFromNames(["test_review_service.ReviewServiceTests.test_review_isolates_models_and_invalidates_outputs" if key == "UL08" else CASES[key] for key in selected])
        path = output / ("-".join(selected) + ".txt")
        with path.open("x", encoding="utf-8") as log:
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
        print(path.read_text(encoding="utf-8"))
        if not result.wasSuccessful():
            raise SystemExit(1)


if __name__ == "__main__":
    main()
