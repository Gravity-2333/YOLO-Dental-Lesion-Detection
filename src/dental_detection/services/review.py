"""Review orchestration independent of page state and table rendering."""
from dataclasses import dataclass
from typing import Any, Callable

from ..advice import default_advice
from ..detection_records import advice_detections
from ..detection_review import apply_review, prepare_review, review_token, review_label, review_report_lines
from ..result_items import item_model_results, model_result_name, model_result_detections
from .errors import ServiceError


@dataclass
class ReviewedItem:
    item: dict[str, Any]
    changed: bool


def review_item(item: dict[str, Any], model_index: str | int, patient_id: str,
                token: str, action: str, box_id: str, category: str, included: bool,
                *, renderer: Callable | None = None) -> ReviewedItem:
    if item.get("patient_id") != patient_id:
        raise ServiceError("患者已切换，请重新打开对应检测结果。")
    models = item_model_results(item)
    try:
        index = int(model_index)
        if index < 0 or index >= len(models) or token != review_token(item, models[index], index):
            raise ValueError("结果已更新，请等待页面刷新后再操作。")
        reviewed = apply_review(models[index], action, box_id, category, included)
    except (ValueError, TypeError) as exc:
        raise ServiceError(str(exc)) from exc
    if reviewed["review_revision"] == models[index].get("review_revision", 0):
        return ReviewedItem(item, False)
    base = reviewed.get("model_input")
    if base is None:
        base = reviewed.get("original")
    if base is None:
        raise ServiceError("当前结果缺少影像，无法进行复核。")
    if renderer is None:
        from ..visualization import draw_detections_with_filter
        renderer = draw_detections_with_filter
    reviewed["annotated"] = renderer(base, reviewed["detections"])
    reviewed["full_annotated"] = reviewed["annotated"]
    reviewed.pop("table", None)
    reviewed.pop("_visible_detections", None)
    models = list(models)
    models[index] = reviewed
    updated = dict(item, result=models[0], all_results=models)
    for key in ("view_cache", "report_path", "word_report_path", "zip_report_path", "report_asset_ids"):
        updated.pop(key, None)
    summary = dict(item.get("summary") or {})
    prior = list(summary.get("模型结果") or [])
    summary["模型结果"] = [
        {**(prior[i] if i < len(prior) else {}), "模型": model_result_name(row),
         "检测数量": len(model_result_detections(row) or []), "原始检测数量": len(prepare_review(row)["raw_detections"]),
         "复核状态": review_label(row)} for i, row in enumerate(models)
    ]
    updated["summary"] = summary
    updated["advice"] = ("【结果复核状态】\n" + "\n".join(review_report_lines(models))
                         + "\n置信度为模型原始分数，人工改类不产生新类别的模型置信度。\n\n"
                         + default_advice(advice_detections(models)))
    updated["suggestion_type"] = "default"
    return ReviewedItem(updated, True)
