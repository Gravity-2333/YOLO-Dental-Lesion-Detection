"""PC25/PC26: compatibility of the exact lock in a fresh Windows venv."""
import importlib.metadata as metadata
import json
from pathlib import Path
import sys

from p0_runtime import ROOT, isolated_runtime


def main():
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("Use the new P0 virtual environment, not the existing application environment")
    if "include-system-site-packages = false" not in (Path(sys.prefix) / "pyvenv.cfg").read_text().lower():
        raise RuntimeError("System packages must not be shared")
    versions = {}
    for line in (ROOT / "requirements-p0-win-cu121.lock").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith(("#", "--")):
            continue
        name, version = line.split("==", 1)
        actual = metadata.version(name)
        if actual != version:
            raise RuntimeError(f"Pinned dependency mismatch: {name}")
        versions[name] = actual
    with isolated_runtime("P0-04") as (output, _):
        from src.dental_detection.inference import DentalDetector
        from src.dental_detection.config import MODEL_REGISTRY
        from src.dental_detection.runtime_paths import CUSTOM_ULTRALYTICS_PATH
        import ultralytics

        source = Path(ultralytics.__file__).resolve()
        if CUSTOM_ULTRALYTICS_PATH.resolve() not in source.parents:
            raise RuntimeError("Expected the fixed custom runtime, not a site-packages fallback")
        manifest = json.loads((ROOT / "artifacts/P0-05/samples-and-scenarios.json").read_text(encoding="utf-8"))
        sample = ROOT / manifest["samples"][0]["path"]
        results = []
        target = output / "clean-models.json"
        if target.exists():
            raise FileExistsError("Compatibility evidence already exists; do not repeat unchanged checks")
        for index, (name, model) in enumerate(MODEL_REGISTRY.items(), 25):
            detector = DentalDetector(model["path"])
            assert detector.names == {0: "Caries", 1: "Periapical_Lesion", 2: "Impacted"}
            original, model_input, annotated, detections = detector.predict(sample, device="cpu", imgsz=1280)
            assert original.size == model_input.size == annotated.size
            custom_module = any(type(module).__name__ == "C2fFasterLite" for module in detector.model.modules())
            if "C2f-Faster-lite" in name:
                assert custom_module, "Optimized weight must load its actual custom module"
            results.append({"id": f"PC{index}", "category": "performance/compatibility", "status": "passed",
                            "model": name, "device": "cpu", "detections": len(detections),
                            "custom_module_loaded": custom_module})
            print(f"PC{index} passed: {name}", flush=True)
        target.write_text(json.dumps({"python": sys.version, "executable": sys.executable,
                                    "system_site_packages": False, "runtime_source": str(source),
                                    "verified_versions": versions, "scenarios": results}, ensure_ascii=False, indent=2),
                          encoding="utf-8")


if __name__ == "__main__":
    main()
