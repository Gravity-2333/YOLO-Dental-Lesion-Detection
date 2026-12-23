"""Explicit public projection; stored legacy JSON is never returned directly."""
import json
from ..schemas.cases import LegacyCaseSource, CaseSummary


def source_response(row):
    data = json.loads(row["payload_json"])
    histories = []
    for model in data.get("model_results", []):
        operations = []
        for operation in model.get("review_history", []):
            def decisions(key):
                return {box: dict(category=value["class"], included=value["included"])
                        for box, value in operation.get(key, {}).items()}
            operations.append(dict(action=operation.get("action", ""), box_id=operation.get("box_id", ""),
                at=operation.get("at", ""), before=decisions("before"), after=decisions("after")))
        histories.append(dict(model_name=model.get("model", ""), operations=operations))
    return LegacyCaseSource(source_id=row["source_id"], case_number=data.get("case_id", ""),
        saved_at=data.get("created_at", ""), note=data.get("note", ""), histories=histories)


def summary_response(row):
    data = json.loads(row["payload_json"])
    return CaseSummary(case_id=row["source_id"], patient_id=row["patient_id"], task_id=None,
        title=data.get("display_name") or data.get("image_name") or "", note=data.get("note", ""),
        created_at=row["imported_at"], capability="summary_only", time_basis="imported",
        legacy_case_number=data.get("case_id", ""), legacy_saved_at=data.get("created_at", ""))
