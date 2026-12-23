from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from .ai_defaults import SAFETY_NOTICE
from .settings_store import case_dir, ensure_app_dirs, report_dir, storage_root
from .model_info import legend_markdown
from .result_items import iter_model_result_items, model_result_detections, model_result_name
from .result_levels import (
    REGION_NOTICE,
    enrich_detection_row,
    get_class_display_name,
    has_detection_payload,
    iter_detection_items,
    parse_confidence,
)
from .text_utils import text_value
from .workspace_maintenance import persistent_write


def _case_trash_dir(storage_dir: str) -> Path:
    return storage_root(storage_dir) / "cases_trash"


def _safe_case_file_name(file_name: str) -> str:
    name = Path(str(file_name or "")).name
    if name != file_name or not name.startswith("case_") or not name.endswith(".json"):
        raise ValueError("病例文件名无效。")
    return name


def _read_case_file(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("病例文件顶层结构不是对象。")
    return data


def _case_patient_id(data: dict[str, Any]) -> str:
    return text_value(data.get("patient_id"), "personal-self")


def _require_case_patient(data: dict[str, Any], patient_id: str | None) -> None:
    selected_patient = str(patient_id or "").strip()
    if selected_patient and _case_patient_id(data) != selected_patient:
        raise FileNotFoundError("病例记录不存在。")


def _case_detections(data: dict[str, Any]) -> list[dict[str, Any]]:
    model_results = list(iter_model_result_items(data.get("model_results")))
    if model_results:
        rows = []
        for result in model_results:
            model_name = model_result_name(result, "")
            for det in iter_detection_items(model_result_detections(result)):
                if not has_detection_payload(det):
                    continue
                row = enrich_detection_row(det)
                if model_name:
                    row["模型"] = str(model_name)
                rows.append(row)
        if rows:
            return rows
    return [enrich_detection_row(det) for det in iter_detection_items(data.get("detections")) if has_detection_payload(det)]


def _case_classes(detections: list[dict[str, Any]]) -> list[str]:
    classes = []
    for det in detections:
        display = det.get("中文名称") or get_class_display_name(det.get("class", ""))
        if display not in classes:
            classes.append(display)
    return classes


def _case_levels(detections: list[dict[str, Any]]) -> list[str]:
    levels = []
    for det in detections:
        level = str(det.get("关注等级") or "")
        if level and level not in levels:
            levels.append(level)
    return levels


def _highest_confidence(detections: list[dict[str, Any]]) -> Any:
    values = [parse_confidence(det.get("confidence")) for det in detections]
    values = [value for value in values if value is not None]
    return round(max(values), 4) if values else ""


def _row_from_case(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    detections = _case_detections(data)
    classes = _case_classes(detections)
    levels = _case_levels(detections)
    return {
        "保存时间": text_value(data.get("created_at")),
        "病例编号": text_value(data.get("case_id"), "未填写"),
        "图片名称": text_value(data.get("display_name") or data.get("image_name")),
        "检测数量": len(detections),
        "涉及类别": "、".join(classes) if classes else "无检测结果",
        "关注等级": "、".join(levels) if levels else "无检测结果",
        "最高置信度": _highest_confidence(detections),
        "文件名": path.name,
        "患者档案ID": _case_patient_id(data),
        "_data": data,
    }


def _iter_case_records(storage_dir: str, patient_id: str | None = None) -> Iterator[dict[str, Any]]:
    ensure_app_dirs(storage_dir)
    selected_patient = str(patient_id or "").strip()
    for path in sorted(case_dir(storage_dir).glob("case_*.json"), reverse=True):
        try:
            row = _row_from_case(path, _read_case_file(path))
            if selected_patient and row["患者档案ID"] != selected_patient:
                continue
            yield row
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            if selected_patient and selected_patient != "personal-self":
                continue
            yield {
                "保存时间": "",
                "病例编号": "损坏病例文件",
                "图片名称": "",
                "检测数量": "",
                "涉及类别": "",
                "关注等级": "",
                "最高置信度": "",
                "文件名": path.name,
                "患者档案ID": "personal-self",
                "_data": {"错误": f"病例文件损坏或无法读取：{path.name}"},
            }


def list_case_records(
    storage_dir: str,
    patient_id: str | None = None,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    max_rows = max(1, int(limit)) if limit is not None else None
    rows: list[dict[str, Any]] = []
    for row in _iter_case_records(storage_dir, patient_id):
        rows.append(row)
        if max_rows is not None and len(rows) >= max_rows:
            break
    return rows


def find_matching_case_record(
    storage_dir: str,
    patient_id: str | None,
    *,
    task_id: str,
    case_id: str,
    note: str,
    image_name: str,
) -> dict[str, Any] | None:
    expected_task_id = str(task_id or "").strip()
    if not expected_task_id:
        return None
    expected = {
        "task_id": expected_task_id,
        "case_id": str(case_id or "").strip(),
        "note": str(note or "").strip(),
        "image_name": str(image_name or "").strip(),
    }
    for row in _iter_case_records(storage_dir, patient_id):
        data = row.get("_data")
        if not isinstance(data, dict) or "错误" in data:
            continue
        if all(
            text_value(data.get(key)).strip() == value
            for key, value in expected.items()
        ):
            return row
    return None


def search_case_records(
    storage_dir: str,
    keyword: str,
    class_filter: str,
    level_filter: str,
    date_from: str,
    date_to: str,
    patient_id: str | None = None,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    keyword_text = str(keyword or "").strip().casefold()
    class_value = str(class_filter or "全部")
    level_value = str(level_filter or "全部")
    start = str(date_from or "").strip()
    end = str(date_to or "").strip()
    max_rows = max(1, int(limit)) if limit is not None else None
    rows = []
    for row in _iter_case_records(storage_dir, patient_id):
        data = row.get("_data", {})
        detections = _case_detections(data)
        searchable = "\n".join(
            str(value)
            for value in [
                row.get("病例编号", ""),
                row.get("图片名称", ""),
                data.get("note", ""),
                data.get("suggestion", ""),
                row.get("涉及类别", ""),
                row.get("关注等级", ""),
            ]
        ).casefold()
        if keyword_text and keyword_text not in searchable:
            continue
        if class_value != "全部":
            if class_value == "无检测结果":
                if detections:
                    continue
            elif class_value not in row.get("涉及类别", ""):
                continue
        if level_value != "全部":
            if level_value == "无检测结果":
                if detections:
                    continue
            elif level_value not in row.get("关注等级", ""):
                continue
        created_at = str(row.get("保存时间") or "")
        if start and created_at[:10] < start:
            continue
        if end and created_at[:10] > end:
            continue
        rows.append(row)
        if max_rows is not None and len(rows) >= max_rows:
            break
    return rows


def load_case_record(
    storage_dir: str,
    file_name: str,
    patient_id: str | None = None,
) -> dict[str, Any]:
    safe_name = _safe_case_file_name(file_name)
    root = case_dir(storage_dir).resolve()
    path = (root / safe_name).resolve()
    if path.parent != root:
        raise ValueError("病例文件路径无效。")
    if not path.exists():
        raise FileNotFoundError(f"病例文件不存在：{safe_name}")
    data = _read_case_file(path)
    _require_case_patient(data, patient_id)
    return data


@persistent_write
def move_case_to_trash(
    storage_dir: str,
    file_name: str,
    patient_id: str | None = None,
) -> Path:
    safe_name = _safe_case_file_name(file_name)
    ensure_app_dirs(storage_dir)
    source_root = case_dir(storage_dir).resolve()
    source = (source_root / safe_name).resolve()
    if source.parent != source_root:
        raise ValueError("病例文件路径无效。")
    if not source.exists():
        raise FileNotFoundError(f"病例文件不存在：{safe_name}")
    _require_case_patient(_read_case_file(source), patient_id)
    trash = _case_trash_dir(storage_dir)
    trash.mkdir(parents=True, exist_ok=True)
    target = trash / safe_name
    if target.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = trash / f"{Path(safe_name).stem}_{stamp}.json"
    shutil.move(str(source), str(target))
    return target


@persistent_write
def export_case_report(
    storage_dir: str,
    file_name: str,
    patient_id: str | None = None,
) -> Path:
    data = load_case_record(storage_dir, file_name, patient_id)
    snapshot = None
    if data.get("case_format_version", 1) != 1:
        from .case_snapshot import load_case_snapshot

        snapshot = load_case_snapshot(storage_dir, data, patient_id or _case_patient_id(data))
    output_dir = report_dir(storage_dir) / "case_reports"
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = output_dir / f"病例记录报告_{stamp}_{Path(file_name).stem}.docx"
    counter = 1
    while output_path.exists():
        output_path = output_dir / f"病例记录报告_{stamp}_{Path(file_name).stem}_{counter:02d}.docx"
        counter += 1

    from docx import Document

    detections = _case_detections(data)
    document = Document()
    document.add_heading("牙齿病变区域辅助识别病例记录", level=0)
    document.add_paragraph(SAFETY_NOTICE)
    document.add_paragraph(
        "本病例留存原始影像、模型输入和检测标注，影像完整性校验通过。"
        if snapshot else "该旧病例仅保存检测摘要、检测框和辅助建议，未保存影像，无法完整恢复。"
    )
    from .detection_review import review_report_lines
    from .reporting import _add_raw_review_appendix

    for line in review_report_lines(data.get("model_results") or []):
        document.add_paragraph(line)
    document.add_paragraph(f"保存时间：{data.get('created_at', '-')}")
    document.add_paragraph(f"病例编号：{data.get('case_id', '未填写')}")
    image_name = text_value(data.get("image_name"), "-")
    display_name = text_value(data.get("display_name")).strip()
    document.add_paragraph(f"图片名称：{image_name}")
    if display_name and display_name != image_name:
        document.add_paragraph(f"列表显示名：{display_name}")
    if data.get("note"):
        document.add_paragraph(f"病例备注：{data.get('note')}")
    report_path = data.get("report_path") or data.get("word_report_path") or data.get("zip_report_path")
    if report_path:
        document.add_paragraph(f"关联报告路径：{report_path}")

    if snapshot:
        from io import BytesIO
        from docx.shared import Inches

        images = [("原始影像", snapshot["result"]["original"]), ("模型输入", snapshot["result"]["model_input"])]
        images.extend((f"检测标注：{result['model']}", result["annotated"]) for result in snapshot["all_results"])
        document.add_heading("留存影像", level=1)
        for title, image in images:
            document.add_paragraph(title)
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            buffer.seek(0)
            document.add_picture(buffer, width=Inches(6))
        document.add_heading("保存时检测参数", level=1)
        parameters = snapshot["parameters"]
        document.add_paragraph(
            f"置信度阈值：{parameters.get('conf', '-')}；IoU 阈值：{parameters.get('iou', '-')}；"
            f"CLAHE：{'启用' if parameters.get('use_clahe') else '未启用'}"
        )

    document.add_heading("检测框明细", level=1)
    document.add_paragraph(REGION_NOTICE)
    headers = ["序号", "模型", "类别", "中文名称", "置信度", "关注等级", "图像区域", "x1", "y1", "x2", "y2"]
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = header
    if detections:
        for index, row in enumerate(detections, start=1):
            values = [
                index,
                row.get("模型", ""),
                row.get("class", ""),
                row.get("中文名称", ""),
                row.get("confidence", ""),
                row.get("关注等级", ""),
                row.get("图像区域", ""),
                row.get("x1", ""),
                row.get("y1", ""),
                row.get("x2", ""),
                row.get("y2", ""),
            ]
            for cell, value in zip(table.add_row().cells, values):
                cell.text = str(value)
    else:
        for cell, value in zip(table.add_row().cells, ["-", "", "无检测结果", "", "", "", "", "", "", "", ""]):
            cell.text = str(value)

    if data.get("quality_text"):
        document.add_heading("图像质量提示", level=1)
        for line in str(data.get("quality_text")).splitlines():
            document.add_paragraph(line)

    if data.get("suggestion"):
        document.add_heading("辅助建议", level=1)
        for line in str(data.get("suggestion")).splitlines():
            document.add_paragraph(line)

    document.add_heading("图例与类别说明", level=1)
    for line in legend_markdown().splitlines():
        document.add_paragraph(line)

    _add_raw_review_appendix(document, data.get("model_results") or [])
    document.save(output_path)
    return output_path
