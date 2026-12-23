"""Report use cases returning paths, business items and warnings only."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from ..ai_defaults import SAFETY_NOTICE
from ..batch_summary import build_batch_summary
from ..detection_records import clean_detection_records as _clean_detection_records
from ..detection_review import review_metadata
from ..result_items import item_model_results as _item_results, model_result_name, model_result_path, model_result_detections
from ..exporters import unique_export_root
from ..workspace_maintenance import persistent_write
from .errors import ServiceError, ensure_storage
from .report_support import (_item_display_name, _report_annotated_image, _summary_model_name,
    _sync_report_path, _register_workspace_report)


@dataclass
class ReportExport:
    path: Path
    items: list[dict[str, Any]]
    warnings: list[str]


def finish_report(items: list[dict[str, Any]], path: str | Path, storage_dir: str,
                  field: str, report_format: str | None = None) -> ReportExport:
    from ..history_store import update_history_report_paths
    _sync_report_path(items, items, path, field)
    update_history_report_paths(items, path, storage_dir)
    warnings = []
    if report_format:
        for item in items:
            warning = _register_workspace_report(item, path, storage_dir, report_format)
            if warning:
                warnings.append(warning)
    return ReportExport(Path(path), items, warnings)


@persistent_write
def export_single_zip(item: dict[str, Any], storage_dir: str) -> ReportExport:
    from .report_single_zip import build_single_zip
    ensure_storage(storage_dir)
    path = build_single_zip(item, storage_dir)
    return finish_report([item], path, storage_dir, "zip_report_path", "zip")


@persistent_write
def export_batch_zip(items: list[dict[str, Any]], storage_dir: str) -> ReportExport:
    from .report_batch_zip import build_batch_zip
    if not items:
        raise ServiceError("请先完成批量检测，再导出结果。")
    ensure_storage(storage_dir)
    path = build_batch_zip(items, storage_dir)
    return finish_report(items, path, storage_dir, "zip_report_path")


@persistent_write
def export_single_word(item: dict[str, Any], storage_dir: str) -> ReportExport:
    from ..settings_store import report_dir
    from ..reporting import SingleReportData, export_single_docx_report
    from ..image_quality import quality_message
    result = item.get("result") or item
    name = item.get("name") or item.get("image_name") or "当前单图"
    display_name = _item_display_name(item, str(name))
    summary_data = item.get("summary", {})
    if not isinstance(summary_data, dict):
        summary_data = {}

    original_img = result.get("original")
    annotated_img = _report_annotated_image(result)
    if original_img is None or annotated_img is None:
        raise ServiceError(f"{name} 的结果不完整（缺少图片数据），无法导出 Word 报告。")

    model_name = model_result_name(result, "")
    if not model_name:
        model_name = _summary_model_name(summary_data)
    if not model_name:
        model_name = "unknown"

    ensure_storage(storage_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = unique_export_root(report_dir(storage_dir), "word_report", stamp, str(name))

    report_data = SingleReportData(
        image_name=f"{display_name}（原始文件：{name}）" if display_name != str(name) else str(name),
        created_at=datetime.now().isoformat(timespec="seconds"),
        model_name=str(model_name),
        original_image=original_img,
        model_input_image=result.get("model_input"),
        annotated_image=annotated_img,
        detections=_clean_detection_records(model_result_detections(result)),
        advice=item.get("advice") or "",
        quality_text=quality_message(original_img),
        summary=summary_data,
        safety_notice=SAFETY_NOTICE,
        model_results=[
            {
                "model": model_result_name(model_result),
                "model_path": model_result_path(model_result),
                "detections": _clean_detection_records(model_result_detections(model_result)),
                **review_metadata(model_result),
                "annotated": _report_annotated_image(model_result),
            }
            for model_result in _item_results(item)
        ],
    )
    try:
        path = export_single_docx_report(report_data, output_dir)
    except Exception as exc:
        raise ServiceError(str(exc), "Word 报告导出失败") from exc
    return finish_report([item], path, storage_dir, "word_report_path", "docx")



@persistent_write
def export_batch_word(batch_state: list[dict[str, Any]], storage_dir: str) -> ReportExport:
    from ..settings_store import report_dir
    from ..reporting import export_batch_docx_report
    if not batch_state:
        raise ServiceError("请先完成批量检测，再导出合并 Word 报告。")
    batch_errors = batch_state[0].get("batch_errors", []) if batch_state else []
    if not isinstance(batch_errors, list):
        batch_errors = []
    overview = build_batch_summary(batch_state, batch_errors)
    overview["生成时间"] = datetime.now().isoformat(timespec="seconds")
    ensure_storage(storage_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = unique_export_root(report_dir(storage_dir), "batch_word_report", stamp)
    try:
        path = export_batch_docx_report(batch_state, overview, output_dir)
    except Exception as exc:
        raise ServiceError(str(exc), "批量 Word 报告导出失败") from exc
    return finish_report(batch_state, path, storage_dir, "word_report_path")



@persistent_write
def export_result_image(item: dict[str, Any], storage_dir: str) -> ReportExport:
    from ..visualization import save_result_image
    result = item.get("result") or item
    image = result.get("annotated")
    if image is None:
        raise ServiceError("当前没有可下载的检测结果图。")
    name = item.get("name") or item.get("image_name") or "当前单图"
    ensure_storage(storage_dir)
    try:
        path = save_result_image(image, storage_dir, name)
    except Exception as exc:
        raise ServiceError(str(exc), "检测结果图保存失败") from exc
    return ReportExport(Path(path), [item], [])

