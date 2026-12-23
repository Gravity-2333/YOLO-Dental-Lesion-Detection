"""Strict conversion of saved legacy review metadata; never infer original boxes."""
from dataclasses import dataclass

from .schemas.review import RawPrediction, ModelBox
from .result_levels import normalize_class_name


class LegacyReviewUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class LegacyReview:
    predictions: tuple[RawPrediction, ...]
    boxes: tuple[ModelBox, ...]
    all_confirmed: bool
    review_status: str


def convert_legacy_review(model: dict, *, width: int, height: int) -> LegacyReview:
    """Only explicit original predictions and complete decisions are recoverable."""
    raw = model.get("raw_detections")
    decisions = model.get("review_decisions")
    confirmed = model.get("review_confirmed", False)
    if not isinstance(raw, list) or not isinstance(decisions, dict) or type(confirmed) is not bool:
        raise LegacyReviewUnavailable("Explicit original predictions and review decisions required")
    if width <= 0 or height <= 0:
        raise LegacyReviewUnavailable("Valid image dimensions required")
    keys = {f"box-{index}" for index in range(1, len(raw) + 1)}
    if set(decisions) != keys:
        raise LegacyReviewUnavailable("Legacy review references are incomplete")
    predictions, boxes = [], []
    modified = False
    for index, row in enumerate(raw, 1):
        key = f"box-{index}"
        if not isinstance(row, dict):
            raise LegacyReviewUnavailable("Invalid original prediction")
        prediction = RawPrediction(raw_box_id=key, category=normalize_class_name(row.get("class", "")).replace(" ", "_"),
            confidence=row.get("confidence"), **{axis: row.get(axis) for axis in ("x1", "y1", "x2", "y2")})
        if prediction.x2 > width or prediction.y2 > height:
            raise LegacyReviewUnavailable("Original prediction is outside the image")
        decision = decisions[key]
        if not isinstance(decision, dict) or type(decision.get("included")) is not bool:
            raise LegacyReviewUnavailable("Invalid legacy review decision")
        box = ModelBox(source="model", box_id=key, raw_box_id=key,
            category=normalize_class_name(decision.get("class", "")).replace(" ", "_"), included=decision["included"], confirmed=confirmed,
            rectangle={axis: getattr(prediction, axis) for axis in ("x1", "y1", "x2", "y2")})
        modified = modified or not box.included or box.category != prediction.category
        predictions.append(prediction)
        boxes.append(box)
    return LegacyReview(tuple(predictions), tuple(boxes), confirmed,
                        "modified" if modified else ("confirmed" if confirmed else "unreviewed"))
