"""Shared report formatting, paths and existing asset association rules."""
from collections import Counter
from pathlib import Path
import sqlite3
from typing import Any
from ..detection_records import clean_detection_records as _clean_detection_records
from ..result_items import item_model_results as _item_results, model_result_name, model_result_detections, iter_model_result_items
from ..text_utils import text_value
from ..ui_constants import DETECTION_TABLE_COLUMNS
from ..exporters import unique_export_root, zip_path_for_root

def _first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None



def _report_annotated_image(result: dict[str, Any]) -> Any:
    return _first_present(result.get("full_annotated"), result.get("annotated"))



def _html_escape(value: Any) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )



def _detections_html(detections: list[dict[str, Any]]) -> str:
    detections = _clean_detection_records(detections)
    if not detections:
        return "<p>未检测到目标框。</p>"
    rows = []
    for det in detections:
        cells = "".join(
            f"<td>{_html_escape(det.get(key, ''))}</td>" for key in DETECTION_TABLE_COLUMNS
        )
        rows.append(f"<tr>{cells}</tr>")
    headers = "".join(f"<th>{name}</th>" for name in DETECTION_TABLE_COLUMNS)
    return f"<table><thead><tr>{headers}</tr></thead><tbody>{''.join(rows)}</tbody></table>"



def _model_detections_html(results: list[dict[str, Any]]) -> str:
    if len(results) <= 1:
        return _detections_html(model_result_detections(results[0]) if results else [])
    sections = []
    for result in results:
        model = _html_escape(model_result_name(result))
        detections = _clean_detection_records(model_result_detections(result))
        sections.append(f"<h3>{model}</h3>{_detections_html(detections)}")
    return "".join(sections)



def _model_result_images_html(model_items: list[dict[str, Any]]) -> str:
    image_items = []
    for item in model_items:
        model = _html_escape(model_result_name(item))
        image_files = item.get("image_files") if isinstance(item.get("image_files"), dict) else {}
        result_file = image_files.get("result") if image_files else ""
        if result_file:
            image_items.append(f'<figure><img src="{_html_escape(result_file)}"><figcaption>{model}</figcaption></figure>')
    if not image_items:
        return ""
    return '<div class="grid">' + "".join(image_items) + "</div>"



def _unique_report_paths(storage_dir: str, stamp: str) -> tuple[Path, Path]:
    from ..settings_store import report_dir
    root = unique_export_root(report_dir(storage_dir), "single_report", stamp)
    return root, zip_path_for_root(root)



def _report_match_key(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("display_name") or value.get("name") or value.get("image_name") or "").strip()
    return str(value or "").strip()



def _item_display_name(item: dict[str, Any], fallback: str = "") -> str:
    return str(item.get("display_name") or item.get("name") or item.get("image_name") or fallback).strip()



def _summary_model_name(summary_data: dict[str, Any]) -> str:
    model_results = summary_data.get("模型结果")
    for result in iter_model_result_items(model_results):
        model_name = model_result_name(result, "")
        if model_name:
            return model_name
    return text_value(summary_data.get("模型"))



def _sync_report_path(batch_state: list[dict[str, Any]], image_refs: list[Any], path: str | Path, field: str) -> None:
    exact_ref_ids = {id(ref) for ref in image_refs if isinstance(ref, dict)}
    match_keys = {_report_match_key(ref) for ref in image_refs if not isinstance(ref, dict) and _report_match_key(ref)}
    if not exact_ref_ids and not match_keys:
        return
    path_text = str(path)
    for item in batch_state or []:
        if id(item) in exact_ref_ids or _report_match_key(item) in match_keys:
            item[field] = path_text
            item["report_path"] = path_text



def _summary_lines(batch_state: list[dict[str, Any]], export_info: dict[str, Any]) -> list[str]:
    class_counts: Counter[str] = Counter()
    total_boxes = 0
    model_counts: Counter[str] = Counter()
    for item in batch_state:
        for result in _item_results(item):
            detections = _clean_detection_records(model_result_detections(result))
            total_boxes += len(detections)
            model_counts.update([model_result_name(result)])
            class_counts.update(str(det.get("class", "unknown")) for det in detections)

    lines = [
        "YOLO Dental Lesion Detection Batch Export",
        f"导出时间: {export_info['exported_at']}",
        f"图片总数: {export_info.get('image_count', len(batch_state))}",
        f"成功处理: {export_info.get('success_count', len(batch_state))}",
        f"处理失败: {export_info.get('failed_count', 0)}",
        f"检测到的总框数: {total_boxes}",
        f"是否使用 CLAHE: {export_info['use_clahe']}",
        f"conf: {export_info['conf']}",
        f"iou: {export_info['iou']}",
        f"models: {', '.join(export_info.get('models') or [export_info.get('model', 'unknown')])}",
        f"模型结果组数: {sum(model_counts.values())}",
        "",
        "各类别数量:",
    ]
    if class_counts:
        lines.extend(f"- {name}: {count}" for name, count in sorted(class_counts.items()))
    else:
        lines.append("- 无检测框")
    lines.extend(["", "各模型处理数量:"])
    if model_counts:
        lines.extend(f"- {name}: {count}" for name, count in sorted(model_counts.items()))
    else:
        lines.append("- 无模型结果")
    return lines



def _unique_batch_export_paths(storage_dir: str, stamp: str) -> tuple[Path, Path]:
    from ..settings_store import export_dir
    export_root = unique_export_root(export_dir(storage_dir), "batch_result", stamp)
    return export_root, zip_path_for_root(export_root)



def _register_workspace_report(
    item: dict[str, Any],
    report_path: str | Path,
    storage_dir: str,
    report_format: str,
) -> str:
    from ..personal_workspace import register_personal_report
    from ..workspace_store import WorkspaceError
    from ..error_messages import friendly_error_message

    patient_id = str(item.get("patient_id") or "").strip()
    task_id = str(item.get("task_id") or "").strip()
    if not patient_id or not task_id:
        return ""
    models = [model_result_name(result) for result in _item_results(item)]
    model_version = "、".join(model for model in models if model)
    try:
        report = register_personal_report(
            storage_dir,
            patient_id,
            task_id,
            report_path,
            report_format=report_format,
            model_version=model_version,
        )
    except (OSError, sqlite3.Error, WorkspaceError, TypeError, ValueError) as exc:
        message = friendly_error_message(exc, "报告记录保存失败").splitlines()[0]
        return f"报告文件已生成，但未能写入患者档案：{message}"
    report_assets = item.setdefault("report_asset_ids", {})
    if isinstance(report_assets, dict):
        report_assets[report_format] = report.id
    return ""

