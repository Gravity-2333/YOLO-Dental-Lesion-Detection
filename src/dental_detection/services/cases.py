"""Case use cases. Storage dependencies load only when a use case runs."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3
from typing import Any

from ..ai_defaults import SAFETY_NOTICE
from ..detection_records import clean_detection_records, model_result_records
from ..detection_review import prepare_review
from ..exporters import safe_export_stem
from ..result_items import item_model_results, model_result_detections
from ..workspace_maintenance import persistent_write
from .errors import ServiceError, ensure_storage


@dataclass
class SavedCase:
    file_name: str
    payload: dict[str, Any]
    reused: bool


def unique_case_path(storage_dir: str, stamp: str, safe_case: str) -> Path:
    from ..settings_store import case_dir
    base = case_dir(storage_dir)
    path = base / f"case_{stamp}_{safe_case}.json"
    counter = 1
    while path.exists():
        path = base / f"case_{stamp}_{safe_case}_{counter:02d}.json"
        counter += 1
    return path


@persistent_write
def save_case(item: dict[str, Any], storage_dir: str, patient_id: str | None,
              case_id: str, note: str) -> SavedCase:
    from ..case_store import find_matching_case_record
    from ..case_snapshot import reusable_case_snapshot, save_case_snapshot
    from ..image_quality import quality_message
    from ..workspace_store import WorkspaceError

    if patient_id and item.get("patient_id") != patient_id:
        raise ServiceError("当前检测不属于所选患者，请先切换到对应患者再保存。")
    if not item.get("task_id"):
        raise ServiceError("检测任务尚未保存成功，请检查数据目录并重新检测后再保存病例。")
    result = item.get("result") or item
    ensure_storage(storage_dir)
    now = datetime.now()
    stamp = now.strftime("%Y%m%d_%H%M%S_%f")
    case_id_text = str(case_id or "").strip()
    case_note_text = str(note or "").strip()
    image_name = item.get("name") or item.get("image_name") or "当前单图"
    payload = {
        "created_at": now.isoformat(timespec="seconds"),
        "case_id": case_id_text or "未填写",
        "note": case_note_text,
        "image_name": image_name,
        "display_name": str(item.get("display_name") or item.get("name") or item.get("image_name") or image_name).strip(),
        "patient_id": item.get("patient_id", ""),
        "task_id": item.get("task_id", ""),
        "summary": item.get("summary", {}),
        "model_results": model_result_records(item),
        "detections": clean_detection_records(model_result_detections(result)),
        "quality_text": item.get("quality_text") or quality_message(result.get("original")),
        "quality_level": item.get("quality_level", ""),
        "report_path": item.get("report_path", ""),
        "word_report_path": item.get("word_report_path", ""),
        "zip_report_path": item.get("zip_report_path", ""),
        "suggestion_type": item.get("suggestion_type", "default"),
        "suggestion": item.get("advice", ""),
        "safety_notice": SAFETY_NOTICE,
    }
    existing = find_matching_case_record(
        storage_dir,
        item.get("patient_id"),
        task_id=payload["task_id"],
        case_id=payload["case_id"],
        note=payload["note"],
        image_name=payload["image_name"],
    )
    if existing and reusable_case_snapshot(storage_dir, existing["_data"], payload, item):
        payload = existing["_data"]
        selected_file_name = existing["文件名"]
        reused = True
    else:
        safe_case = safe_export_stem(case_id_text or image_name or "case")
        path = unique_case_path(storage_dir, stamp, safe_case)
        try:
            payload = save_case_snapshot(storage_dir, path.name, payload, item, item_model_results(item))
        except (OSError, sqlite3.Error, WorkspaceError, TypeError, ValueError) as exc:
            raise ServiceError(str(exc), "病例保存失败") from exc
        selected_file_name = path.name
        reused = False
    return SavedCase(selected_file_name, payload, reused)


def reopen_case(file_name: str, storage_dir: str, patient_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from ..case_store import load_case_record
    from ..case_snapshot import load_case_snapshot

    data = load_case_record(storage_dir, file_name, patient_id)
    item = load_case_snapshot(storage_dir, data, patient_id)
    item.pop("_previews", None)
    item.pop("_source_previews", None)
    for result in item["all_results"]:
        result.update(prepare_review(result))
    return data, item
