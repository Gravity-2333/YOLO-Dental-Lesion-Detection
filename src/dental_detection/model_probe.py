"""Model compatibility checks; imported by the disposable CPU probe process."""
import math
from pathlib import Path

from .host_control_files import checksum
from .result_levels import normalize_class_name
from .model_contract import CLASS_MAP, file_sha256
from .model_runtime import runtime_identity as read_runtime_identity, RuntimeIdentityError


class ModelCheckError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def checked_names(names):
    if isinstance(names, list):
        names = dict(enumerate(names))
    if not isinstance(names, dict) or len(names) != 3 or any(not isinstance(value, str) for value in names.values()):
        raise ModelCheckError("model_classes_mismatch")
    normalized = {str(key): normalize_class_name(value).replace(" ", "_") for key, value in names.items()}
    if normalized != CLASS_MAP:
        raise ModelCheckError("model_classes_mismatch")
    return normalized


def runtime_identity():
    try:
        return read_runtime_identity()
    except RuntimeIdentityError as exc:
        raise ModelCheckError(str(exc)) from exc


def probe(path, expected_sha256, *, progress=None):
    progress = progress or (lambda stage: None)
    from .runtime_paths import ensure_project_ultralytics_path
    ensure_project_ultralytics_path()
    progress("numpy-import")
    import numpy as np
    progress("ultralytics-import")
    from ultralytics import YOLO
    progress("weight-digest")
    path = Path(path)
    if file_sha256(path) != expected_sha256:
        raise ModelCheckError("model_digest_mismatch")
    progress("runtime-identity")
    before = runtime_identity()
    progress("model-load")
    try:
        model = YOLO(str(path))
        model.overrides["device"] = "cpu"
        model.overrides["project"] = str(path.parent / "runs")
        classes = checked_names(model.names)
    except ImportError as exc:
        raise ModelCheckError("model_dependency_missing") from exc
    except ModelCheckError:
        raise
    except Exception as exc:
        raise ModelCheckError("model_load_failed") from exc
    if model.task != "detect":
        raise ModelCheckError("model_task_mismatch")
    image = np.full((64, 64, 3), 128, dtype=np.uint8)
    progress("cpu-trial")
    try:
        results = model.predict(source=image, device="cpu", imgsz=1280, conf=0.25, iou=0.7,
            verbose=False, save=False, show=False, stream=False)
    except ImportError as exc:
        raise ModelCheckError("model_dependency_missing") from exc
    except Exception as exc:
        raise ModelCheckError("model_inference_failed") from exc
    progress("result-validation")
    if len(results) != 1 or tuple(results[0].orig_shape) != (64, 64) or results[0].boxes is None:
        raise ModelCheckError("model_output_invalid")
    if checked_names(results[0].names) != classes or tuple(model.predictor.imgsz) != (1280, 1280):
        raise ModelCheckError("model_output_invalid")
    if str(model.predictor.model.device) != "cpu":
        raise ModelCheckError("model_device_mismatch")
    rows = results[0].boxes.data.cpu().tolist()
    for row in rows:
        if (len(row) != 6 or any(not math.isfinite(value) for value in row)
                or not 0 <= row[0] < row[2] <= 64 or not 0 <= row[1] < row[3] <= 64
                or not 0 <= row[4] <= 1 or row[5] not in {0, 1, 2}):
            raise ModelCheckError("model_output_invalid")
    loaded = getattr(model.predictor.model, "model", None)
    modules = sorted({type(value).__module__ + "." + type(value).__qualname__
        for value in loaded.modules()}) if hasattr(loaded, "modules") else []
    if len(modules) > 500 or any(len(name) > 256 for name in modules):
        raise ModelCheckError("model_output_invalid")
    from .config import MODEL_REGISTRY
    optimized = any(item["weights_sha256"] == expected_sha256 and "C2f-Faster-lite" in item.get("architecture", "")
        for item in MODEL_REGISTRY.values())
    if optimized and not any(name.endswith(".C2fFasterLite") for name in modules):
        raise ModelCheckError("model_custom_module_missing")
    progress("runtime-recheck")
    after = runtime_identity()
    if after != before or file_sha256(path) != expected_sha256:
        raise ModelCheckError("model_changed_during_check")
    return dict(probe_version=2, weights_sha256=expected_sha256, class_map=classes, input_size=1280,
        device="cpu", task="detect", runtime=before, runtime_sha256=checksum(before), module_types=modules,
        detection_count=len(rows), synthetic_input=dict(width=64, height=64, rgb=128))
