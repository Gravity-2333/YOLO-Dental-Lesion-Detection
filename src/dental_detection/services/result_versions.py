"""Resolve explicit immutable sources for reports/advice; drafts are never inputs."""
from dataclasses import dataclass
import json

from ..config import MODEL_REGISTRY
from ..review_store import ReviewStore, ReviewNotFound, ReviewConflict, canonical, digest
from ..schemas.reports import RawSource, ReviewedSource
from ..schemas.review import RawResult, FormalResult, DraftSyncRequest


@dataclass(frozen=True)
class BoundResult:
    payload_json: str

    @property
    def payload(self):
        return json.loads(self.payload_json)


class ResultVersions:
    @staticmethod
    def bind(connection, owner, *, task_id, image_id, model_id, target):
        if isinstance(target, RawSource):
            raw_row = connection.execute("""SELECT * FROM raw_results WHERE owner_user_id=?
                AND task_id=? AND image_id=? AND model_id=? AND raw_version=?""",
                (owner, task_id, image_id, model_id, target.raw_version)).fetchone()
            formal_row = None
        elif isinstance(target, ReviewedSource):
            formal_row = connection.execute("""SELECT v.* FROM review_revisions v JOIN raw_results r
                ON r.raw_version=v.raw_version WHERE v.revision_id=? AND r.owner_user_id=?
                AND r.task_id=? AND r.image_id=? AND r.model_id=?""",
                (target.revision_id, owner, task_id, image_id, model_id)).fetchone()
            raw_row = connection.execute("SELECT * FROM raw_results WHERE raw_version=? AND owner_user_id=?",
                                         (formal_row["raw_version"], owner)).fetchone() if formal_row else None
        else:
            raise ValueError("Explicit result source required")
        if raw_row is None:
            raise ReviewNotFound("Matching result version not found")
        raw = RawResult.model_validate_json(raw_row["payload_json"])
        if (raw.task_id, raw.image_id, raw.model_id, raw.raw_version) != (task_id, image_id, model_id, raw_row["raw_version"]):
            raise ReviewConflict("Stored result identity mismatch")
        if digest(raw.model_dump(mode="json")) != raw_row["content_sha256"]:
            raise ReviewConflict("Stored result digest mismatch")
        formal = FormalResult.model_validate_json(formal_row["payload_json"]) if formal_row else None
        if formal:
            if formal.revision.raw_version != raw.raw_version or formal.revision.revision_id != target.revision_id:
                raise ReviewConflict("Stored revision identity mismatch")
            normalized = ReviewStore._boxes(raw.model_dump(mode="json"), DraftSyncRequest(
                raw_version=raw.raw_version, expected_draft_revision=0, epoch=1,
                boxes=formal.boxes, all_confirmed=formal.revision.all_confirmed))
            if formal.revision.all_confirmed and not all(box["confirmed"] for box in normalized):
                raise ReviewConflict("Stored confirmation mismatch")
            content_hash = digest(dict(boxes=normalized, review_status=formal.revision.review_status,
                                       all_confirmed=formal.revision.all_confirmed))
            if content_hash != formal_row["content_sha256"]:
                raise ReviewConflict("Stored revision digest mismatch")
            boxes = normalized
            status = formal.revision.review_status
            confirmed = formal.revision.all_confirmed
        else:
            boxes = [dict(box_id=value.raw_box_id, raw_box_id=value.raw_box_id, source="model", category=value.category,
                          included=True, confirmed=False, rectangle={axis: getattr(value, axis) for axis in ("x1", "y1", "x2", "y2")})
                     for value in raw.predictions]
            status, confirmed = "unreviewed", False
        original = {value.raw_box_id: value for value in raw.predictions}
        detections = []
        for box in boxes:
            if not box["included"]:
                continue
            prediction = original.get(box.get("raw_box_id"))
            detections.append(dict(box_id=box["box_id"], source=box["source"], **{"class": box["category"]},
                                   confidence=prediction.confidence if prediction else None, **box["rectangle"]))
        model = next((dict(model_id=model_id, display_name=name, identity_basis="legacy_model_id")
                      for name, record in MODEL_REGISTRY.items() if record["model_id"] == model_id),
                     dict(model_id=model_id, display_name=model_id))
        input_asset = None
        if connection.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone():
            control = connection.execute("SELECT execution_snapshot_json FROM task_controls WHERE task_id=? AND owner_user_id=?",
                                         (task_id, owner)).fetchone()
            if control:
                snapshot = json.loads(control[0])
                selected = next((value for value in snapshot["prepared"]["models"] if value["model_id"] == model_id), None)
                if selected:
                    model = {key: selected[key] for key in ("model_id", "display_name", "weights_sha256", "class_map", "imgsz", "runtime_commit", "runtime_dirty", "runtime_sha256") if key in selected}
            row = connection.execute("SELECT result_refs_json FROM task_items WHERE task_id=? AND owner_user_id=? AND image_id=? ORDER BY ordinal LIMIT 1",
                                     (task_id, owner, image_id)).fetchone()
            if row:
                ref = next((value for value in json.loads(row[0]).get("models", []) if value["model_id"] == model_id and value["raw_version"] == raw.raw_version), None)
                if ref and ref.get("model_input_asset_id") and connection.execute("""SELECT 1 FROM image_assets
                    WHERE id=? AND owner_user_id=? AND patient_id=? AND task_id=? AND asset_role='model_input'""",
                    (ref["model_input_asset_id"], owner, raw_row["patient_id"], task_id)).fetchone():
                    input_asset = ref["model_input_asset_id"]
        asset = connection.execute("SELECT original_name FROM image_assets WHERE id=? AND owner_user_id=? AND task_id=? AND asset_role='original'",
                                   (image_id, owner, task_id)).fetchone()
        if asset is None:
            raise ReviewNotFound("Original asset not found")
        return BoundResult(canonical(dict(owner_id=owner, patient_id=raw_row["patient_id"], task_id=task_id, image_id=image_id,
                                          model_id=model_id, model=model, target=target.model_dump(mode="json"),
                                          raw_version=raw.raw_version, raw=raw.model_dump(mode="json"), boxes=boxes,
                                          detections=detections, review_status=status, all_confirmed=confirmed,
                                          original_name=asset["original_name"], original_asset_id=image_id,
                                          model_input_asset_id=input_asset)))

    @staticmethod
    def stale(connection, owner, raw_version, target):
        row = connection.execute("""SELECT d.base_revision_id FROM review_drafts d JOIN raw_results r
            ON r.raw_version=d.raw_version WHERE r.raw_version=? AND r.owner_user_id=?""", (raw_version, owner)).fetchone()
        current = row[0] if row else None
        return current is not None if target["source"] == "raw" else current != target["revision_id"]
