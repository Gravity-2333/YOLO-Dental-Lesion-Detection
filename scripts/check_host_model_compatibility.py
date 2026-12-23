"""PC27/PC28: real owner CLI + disposable CPU preflight, one current model each."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from unittest.mock import patch

from p0_runtime import ROOT, isolated_runtime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="+", choices=("PC27", "PC28"))
    parser.add_argument("--evidence-tag", default="20261023")
    args = parser.parse_args()
    if len(set(args.ids)) != len(args.ids):
        parser.error("Select each scenario only once")
    if not re.fullmatch(r"[a-z0-9-]{1,64}", args.evidence_tag):
        parser.error("Use a short evidence label without paths")
    with isolated_runtime("P3-05/model-compatibility-" + args.evidence_tag) as (output, isolated):
        for name in ("ultralytics", "matplotlib", "gradio"):
            (isolated / name).mkdir()
        from src.dental_detection.config import MODEL_REGISTRY
        from src.dental_detection.host_control import HostControlService
        from src.dental_detection.host_control_files import control_folder
        from src.dental_detection.services.task_preparation import file_sha256
        from src.dental_detection.host_models import HostModels
        from src.dental_detection.model_runtime import runtime_identity
        from src.dental_detection.services.model_catalog import ModelCatalogService
        candidates = dict(zip(("PC27", "PC28"), MODEL_REGISTRY.values()))
        for scenario in args.ids:
            evidence = output / (scenario + ".json")
            if evidence.exists() or any(output.glob(scenario + "-*")):
                raise FileExistsError("Do not repeat an unchanged scenario")
            model = candidates[scenario]
            root = isolated / scenario
            root.mkdir()
            candidate = root / "relocated-model.pt"
            shutil.copyfile(model["path"], candidate)
            service = HostControlService(root, owner_id="synthetic-model-owner")
            with patch.dict(os.environ, LOCALAPPDATA=str(root / "profile"), USERPROFILE=str(root / "home"), HOME=str(root / "home")), \
                    patch("src.dental_detection.workspace_maintenance._restart_target", ""):
                before = file_sha256(model["path"])
                service.start()
                try:
                    operation = ["model-check", "--path", str(candidate), "--expected-sha256", model["weights_sha256"]]
                    base = [sys.executable, str(ROOT / "scripts/host_maintenance.py"), "--workspace", str(root), "--timeout", "240"]

                    def invoke(extra):
                        process = subprocess.run([*base, *extra], env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                            capture_output=True, text=True, encoding="utf-8", timeout=260)
                        if process.returncode:
                            with (output / (scenario + "-failure.json")).open("x", encoding="utf-8") as saved:
                                json.dump(dict(returncode=process.returncode, stdout=process.stdout[:8192], stderr=process.stderr[:8192]), saved, ensure_ascii=False, indent=2)
                            raise RuntimeError(dict(code=process.returncode, stdout=process.stdout, stderr=process.stderr))
                        return json.loads(process.stdout)

                    first = invoke(operation)
                    private = control_folder(root, first["run_id"])
                    record = private / ("probe-" + first["request_id"]) / "probe-result.json"
                    fingerprint = file_sha256(record)
                    changed = record.stat().st_mtime_ns
                    retry = invoke(["--request-id", first["request_id"], "--run-id", first["run_id"], *operation])
                    if retry != first or fingerprint != file_sha256(record) or changed != record.stat().st_mtime_ns:
                        raise AssertionError("Original request was not replayed as a receipt")
                    result = first["result"]
                    if (result["weights_sha256"] != before or before != file_sha256(model["path"])
                            or result["device"] != "cpu" or result["input_size"] != 1280
                            or result["class_map"] != {"0": "Caries", "1": "Periapical_Lesion", "2": "Impacted"}
                            or list(record.parent.glob("candidate.*"))
                            or (root / "profile/YOLO-Dental-model-probes" / first["request_id"]).exists()):
                        raise AssertionError("Preflight identity, contract or cleanup mismatch")
                    registration = ["model-register", "--check-run-id", first["run_id"], "--check-request-id", first["request_id"],
                        "--expected-revision", "0", "--name", scenario + " checked model", "--make-default"]
                    applied = invoke(registration)
                    repeated = invoke(["--request-id", applied["request_id"], "--run-id", applied["run_id"], *registration])
                    if applied != repeated or applied["result"]["model_id"] != model["model_id"]:
                        raise AssertionError("Matching bytes lost identity or registration was repeated")
                    selected = HostModels(root).selection("synthetic-model-owner")
                    catalog = ModelCatalogService(registry=selected.registry, default_name=selected.default_name,
                        runtime_provider=runtime_identity).list()
                    registered = next(value for value in catalog.items if value.model_id == model["model_id"])
                    if (selected.revision != 1 or not registered.available or catalog.default_model_id != model["model_id"]
                            or selected.registry[selected.default_name]["path"] != candidate):
                        raise AssertionError("Restart selection did not read the registered source")
                    evidence.write_text(json.dumps(dict(id=scenario, category="performance/compatibility", status="passed",
                        model_id=model["model_id"], response=first, registration=applied, reloaded_catalog_verified=True,
                        replay_preserved=True, source_unchanged=True,
                        copied_weight_removed=True), ensure_ascii=False, indent=2), encoding="utf-8")
                    print(scenario + " passed", flush=True)
                finally:
                    # Preserve bounded diagnostics before the synthetic profile
                    # is removed, including when a first real check fails.
                    try:
                        if service.folder is not None:
                            for probe_folder in service.folder.glob("probe-*"):
                                for name in ("stdout.log", "stderr.log", "probe-result.json"):
                                    source = probe_folder / name
                                    if source.is_file() and not source.is_symlink():
                                        destination = output / (scenario + "-" + name)
                                        with source.open("rb") as stream, destination.open("xb") as saved:
                                            saved.write(stream.read(65536))
                    finally:
                        service.close()


if __name__ == "__main__":
    main()
