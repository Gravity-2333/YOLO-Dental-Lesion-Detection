from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
from typing import Any

from .result_items import model_result_detections
from .result_levels import CLASS_DISPLAY_NAMES, enrich_detection_row, get_class_display_name, normalize_class_name
from .text_utils import json_safe_value

REVIEW_FIELDS = (
    "raw_detections", "reviewed_detections", "review_status", "review_decisions",
    "review_updated_at", "review_history", "review_confirmed", "review_revision",
)
REVIEW_LABELS = {"unreviewed": "未经人工复核", "confirmed": "已确认原始结果", "modified": "人工复核已修改"}


def prepare_review(result: dict[str, Any]) -> dict[str, Any]:
    """Copy records, not image assets; raw detections never acquire review-only fields."""
    output = dict(result)
    raw = deepcopy(result.get("raw_detections", model_result_detections(result) or []))
    decisions = deepcopy(result.get("review_decisions"))
    if not isinstance(decisions, dict):
        reviewed = result.get("reviewed_detections", model_result_detections(result) or [])
        by_id = {row.get("review_id"): row for row in reviewed if row.get("review_id")}
        decisions = {}
        for index, row in enumerate(raw, 1):
            key = f"box-{index}"
            current = by_id.get(key) if by_id else (reviewed[index - 1] if index <= len(reviewed) else None)
            decisions[key] = {"included": current is not None,
                              "class": normalize_class_name((current or row).get("class", "未知类别"))}
    output.update(raw_detections=raw, review_decisions=decisions,
                  review_status=result.get("review_status", "unreviewed"),
                  review_updated_at=result.get("review_updated_at", ""),
                  review_history=deepcopy(result.get("review_history", [])),
                  review_confirmed=bool(result.get("review_confirmed", False)),
                  review_revision=int(result.get("review_revision", 0)))
    reviewed = []
    for index, row in enumerate(raw, 1):
        key = f"box-{index}"
        decision = decisions[key]
        if decision["included"]:
            current = enrich_detection_row({**row, "class": decision["class"]})
            reviewed.append({**current, "review_id": key})
    output["reviewed_detections"] = reviewed
    output["detections"] = deepcopy(reviewed)
    return output


def review_metadata(result: dict[str, Any]) -> dict[str, Any]:
    prepared = prepare_review(result)
    return {field: prepared[field] for field in REVIEW_FIELDS}


def review_label(result: dict[str, Any]) -> str:
    status = result.get("review_status", "unreviewed")
    label = REVIEW_LABELS.get(status, REVIEW_LABELS["unreviewed"])
    if status == "modified" and result.get("review_confirmed"):
        label += "（已确认）"
    return label


def review_token(item: dict[str, Any], result: dict[str, Any], model_index: int) -> str:
    payload = [item.get("patient_id"), item.get("task_id"), item.get("display_name") or item.get("name"),
               model_index, result.get("model_path"), result.get("review_revision", 0),
               result.get("raw_detections", model_result_detections(result))]
    return hashlib.sha256(json.dumps(json_safe_value(payload), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def apply_review(result: dict[str, Any], action: str, box_id: str = "", category: str = "", included: bool = True) -> dict[str, Any]:
    output = prepare_review(result)
    before = deepcopy(output["review_decisions"])
    if action == "edit":
        if box_id not in before:
            raise ValueError("检测框已失效，请重新选择。")
        category = normalize_class_name(category)
        if category not in CLASS_DISPLAY_NAMES:
            raise ValueError("请选择受支持的检测类别。")
        output["review_decisions"][box_id] = {"class": category, "included": bool(included)}
        if output["review_decisions"] == before:
            return output
        output["review_confirmed"] = False
        output["review_status"] = "modified"
    elif action == "confirm":
        output["review_confirmed"] = True
        if output["review_status"] == "unreviewed":
            output["review_status"] = "confirmed"
    elif action == "restore":
        output["review_decisions"] = {
            f"box-{index}": {"class": normalize_class_name(row.get("class", "未知类别")), "included": True}
            for index, row in enumerate(output["raw_detections"], 1)
        }
        output["review_status"] = "unreviewed"
        output["review_confirmed"] = False
    else:
        raise ValueError("不支持的复核操作。")
    stamp = datetime.now().isoformat(timespec="microseconds")
    output["review_updated_at"] = stamp
    output["review_revision"] += 1
    changed_keys = [key for key in before if before[key] != output["review_decisions"][key]]
    output["review_history"].append({"action": action, "box_id": box_id if action == "edit" else "",
                                     "at": stamp, "before": {key: before[key] for key in changed_keys},
                                     "after": {key: deepcopy(output["review_decisions"][key]) for key in changed_keys}})
    return prepare_review(output)


def review_report_lines(results: list[dict[str, Any]]) -> list[str]:
    lines = []
    for result in results:
        prepared = prepare_review(result)
        lines.append(f"{result.get('model') or result.get('模型') or '模型'}：{review_label(result)}；"
                     f"模型原始 {len(prepared['raw_detections'])} 框；当前 {len(prepared['reviewed_detections'])} 框")
    return lines


def review_history_lines(result: dict[str, Any]) -> list[str]:
    labels = {"confirm": "确认该模型全部结果", "restore": "恢复该模型原始结果"}
    lines = []
    for entry in result.get("review_history", []):
        key = entry.get("box_id", "")
        if entry.get("action") == "edit":
            before = entry.get("before", {}).get(key, {})
            after = entry.get("after", {}).get(key, {})
            describe = lambda row: f"{get_class_display_name(row.get('class', ''))} / {'保留' if row.get('included') else '排除'}"
            detail = f"{key}：{describe(before)} -> {describe(after)}"
        else:
            detail = labels.get(entry.get("action"), "复核")
        lines.append(f"{entry.get('at', '')} · {detail}")
    return lines
