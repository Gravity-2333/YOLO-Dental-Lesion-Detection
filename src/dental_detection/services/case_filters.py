from datetime import datetime, timezone
from typing import get_args

from ..schemas.case_filters import CaseFilterOptions, parse_day
from ..schemas.review import Category
from ..result_levels import enrich_detection_row, get_class_display_name, get_confidence_level

ATTENTION_LABELS = {"high": get_confidence_level(0.7), "medium": get_confidence_level(0.4),
                    "low": get_confidence_level(0.1), "none": "无检测结果"}


def filter_options():
    return CaseFilterOptions(categories=[dict(value=value, label=get_class_display_name(value)) for value in get_args(Category)]
        + [dict(value="none", label="无检测结果")],
        attention_levels=[dict(value=value, label=label) for value, label in ATTENTION_LABELS.items()])


def matches_date(filters, value, *, legacy):
    if not filters.date_from and not filters.date_to:
        return True
    try:
        if legacy:
            day = parse_day(str(value or "")[:10])
        else:
            instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if instant.tzinfo is None:
                return False
            day = instant.astimezone(timezone.utc).date()
    except (ValueError, TypeError, OverflowError):
        return False
    return (not filters.date_from or day >= filters.date_from) and (not filters.date_to or day <= filters.date_to)


def matches_detections(filters, rows):
    if rows and (filters.category == "none" or filters.attention == "none"):
        return False
    enriched = [enrich_detection_row(row) for row in rows]
    if filters.category and filters.category != "none" and not any(
            row["中文名称"] == get_class_display_name(filters.category) for row in enriched):
        return False
    if filters.attention and filters.attention != "none" and not any(
            row["关注等级"] == ATTENTION_LABELS[filters.attention] for row in enriched):
        return False
    return True
