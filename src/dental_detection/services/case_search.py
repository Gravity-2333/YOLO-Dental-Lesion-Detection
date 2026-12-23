"""Read-only keyword projection of published cases, never draft contents or paths."""
import json
from ..review_store import ReviewConflict, digest
from ..schemas.reports import ReviewedSource, RawSource
from ..result_items import iter_model_result_items, model_result_detections
from ..result_levels import enrich_detection_row, iter_detection_items, has_detection_payload
from .result_versions import ResultVersions


def detection_terms(rows):
    values = []
    for row in rows:
        item = enrich_detection_row(row)
        values.extend((item["class"], item["中文名称"], item["关注等级"]))
    return values or ["无检测结果"]


def legacy_content(row):
    payload = json.loads(row["payload_json"])
    if digest(payload) != row["content_sha256"]:
        raise ReviewConflict("Legacy search source digest mismatch")
    rows = [item for model in iter_model_result_items(payload.get("model_results"))
            for item in iter_detection_items(model_result_detections(model)) if has_detection_payload(item)]
    if not rows:
        rows = [item for item in iter_detection_items(payload.get("detections")) if has_detection_payload(item)]
    return payload, rows


def legacy_terms(row):
    payload, rows = legacy_content(row)
    return [payload.get(key, "") for key in ("case_id", "display_name", "image_name", "note", "suggestion")] + detection_terms(rows)


def matches(connection, owner, row, kind, keyword, *, has_sources, has_advice, filters=None):
    from .case_filters import matches_date, matches_detections
    legacy = kind == "summary_only"
    payload, rows = legacy_content(row) if legacy else ({}, [])
    if filters and not matches_date(filters, payload.get("created_at") if legacy else row["created_at"], legacy=legacy):
        return False
    if not keyword and filters and not filters.category and not filters.attention:
        return True
    patient = connection.execute("SELECT display_name,external_reference FROM patients WHERE id=? AND owner_user_id=?",
                                 (row["patient_id"], owner)).fetchone()
    if patient is None:
        raise ReviewConflict("Case patient unavailable")
    values = [row["patient_id"], patient["display_name"], patient["external_reference"]]
    if legacy:
        values.append(row["source_id"])
        values.extend(payload.get(key, "") for key in ("case_id", "display_name", "image_name", "note", "suggestion"))
        values.extend(detection_terms(rows))
    else:
        values.extend(row[key] for key in ("case_id", "title", "note"))
        records = connection.execute("""SELECT r.model_id,r.raw_version,c.revision_id FROM case_results c
            JOIN raw_results r ON r.raw_version=c.raw_version
            WHERE c.case_id=? AND r.owner_user_id=? AND r.task_id=? AND r.image_id=?""",
            (row["case_id"], owner, row["task_id"], row["image_id"])).fetchall()
        for record in records:
            bound = ResultVersions.bind(connection, owner, task_id=row["task_id"], image_id=row["image_id"],
                model_id=record["model_id"], target=ReviewedSource(source="reviewed", revision_id=record["revision_id"])).payload
            values.append(bound["original_name"])
            values.extend(detection_terms(bound["detections"]))
            rows.extend(bound["detections"])
            if keyword and has_advice:
                # Advice must belong to this published revision, not a stale or unsubmitted result.
                from ..advice_store import AdviceStore
                for advice in connection.execute("""SELECT id FROM advice_jobs WHERE owner_user_id=?
                    AND raw_version=? AND revision_id=? AND status='succeeded'""",
                    (owner, record["raw_version"], record["revision_id"])):
                    values.append(AdviceStore.report_payload(connection, owner, advice["id"], bound)["text"])
                if bound["review_status"] == "unreviewed":
                    raw_bound = ResultVersions.bind(connection, owner, task_id=row["task_id"], image_id=row["image_id"],
                        model_id=record["model_id"], target=RawSource(source="raw", raw_version=record["raw_version"])).payload
                    if bound["detections"] == raw_bound["detections"]:
                        for advice in connection.execute("""SELECT id FROM advice_jobs WHERE owner_user_id=?
                            AND raw_version=? AND source='raw' AND status='succeeded'""", (owner, record["raw_version"])):
                            values.append(AdviceStore.report_payload(connection, owner, advice["id"], raw_bound)["text"])
        if keyword and has_sources:
            for source in connection.execute("SELECT * FROM legacy_case_sources WHERE published_case_id=? AND owner_user_id=?",
                                             (row["case_id"], owner)):
                values.extend(legacy_terms(source))
    return (not filters or matches_detections(filters, rows)) and keyword in "\n".join(str(value or "") for value in values).casefold()
