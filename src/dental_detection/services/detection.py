"""Detection orchestration without Gradio, tables or persistence side effects."""
import math
from pathlib import Path
from typing import Any

from ..detection_records import clean_detection_records
from ..detection_review import prepare_review
from ..model_files import SUPPORTED_MODEL_SUFFIXES, SUPPORTED_MODEL_DIR_SUFFIXES, is_supported_model_artifact


class DetectionServiceError(RuntimeError):
    """Failure carrying the existing user-facing context for adapters."""

    def __init__(self, message, context):
        super().__init__(message)
        self.context = context


def class_name_mapping(names: Any) -> dict[str, Any]:
    if isinstance(names, dict):
        return {str(key): value for key, value in names.items()}
    if isinstance(names, (list, tuple)):
        return {str(index): value for index, value in enumerate(names)}
    return {}


def bounded_float(value: Any, *, default: float, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if not math.isfinite(number):
        number = default
    return max(minimum, min(maximum, number))


def validate_model_artifact(path: Path, role: str = "模型") -> None:
    if not path.exists():
        raise DetectionServiceError(f"{role}: model file not found: {path}", "模型文件不存在")
    supported_suffixes = SUPPORTED_MODEL_SUFFIXES | SUPPORTED_MODEL_DIR_SUFFIXES
    if path.suffix.lower() not in supported_suffixes:
        raise DetectionServiceError(
            f"{role}: unsupported model format {path.suffix}; supported: {', '.join(sorted(supported_suffixes))}",
            "模型文件格式不支持",
        )
    if not is_supported_model_artifact(path):
        raise DetectionServiceError(
            f"{role}: model path is not a file or supported model package: {path}",
            "模型路径无效",
        )


def detect_model(model_name: str, model_path: str | Path, image, use_clahe: bool, conf: float, iou: float, device, *, inference_runner=None):
    model_path = Path(model_path)
    validate_model_artifact(model_path, model_name)
    conf = bounded_float(conf, default=0.25, minimum=0.01, maximum=0.99)
    iou = bounded_float(iou, default=0.7, minimum=0.01, maximum=0.99)
    if inference_runner is None:
        from ..inference import run_inference
        inference_runner = run_inference
    try:
        original, model_input, annotated, detections, names = inference_runner(
            image=image,
            model_path=model_path,
            use_clahe=use_clahe,
            conf=conf,
            iou=iou,
            imgsz=1280,
            device=device,
        )
    except Exception as exc:
        raise DetectionServiceError(exc, "推理失败") from exc
    records = clean_detection_records((det.as_row() for det in detections), model_input.size)
    return prepare_review({
        "model": model_name,
        "original": original,
        "model_input": model_input,
        "annotated": annotated,
        "full_annotated": annotated,
        "detections": records,
        "class_names": class_name_mapping(names),
        "model_path": str(Path(model_path).resolve()),
    })
