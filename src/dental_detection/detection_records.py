"""Shared normalization of detection records, independent of UI adapters."""
from typing import Any
from .result_levels import enrich_detection_row, has_detection_payload, iter_detection_items
from .text_utils import json_safe_value, text_value
from .result_items import item_model_results, model_result_name, model_result_path, model_result_detections
from .detection_review import review_metadata


def clean_detection_records(detections: Any, image_size: tuple[int, int] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for det in iter_detection_items(detections):
        if not has_detection_payload(det):
            continue
        row = enrich_detection_row(det, image_size)
        if all(value in {"", None} for value in row.values()):
            continue
        rows.append(json_safe_value(row))
    return rows


def model_result_records(item: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for result in item_model_results(item):
        model_name = text_value(model_result_name(result), "unknown")
        detections = []
        for det in clean_detection_records(model_result_detections(result)):
            detections.append({**det, "模型": model_name})
        rows.append(
            {
                "model": model_name,
                "model_path": text_value(model_result_path(result)),
                "detection_count": len(detections),
                "detections": detections,
                **review_metadata(result),
            }
        )
    return rows


def advice_detections(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for result in results:
        if not isinstance(result, dict):
            continue
        model_name = text_value(model_result_name(result), "unknown")
        for det in clean_detection_records(model_result_detections(result)):
            rows.append({**det, "model": model_name, "模型": model_name})
    return rows
