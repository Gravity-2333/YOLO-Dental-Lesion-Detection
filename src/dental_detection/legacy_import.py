"""Host-only, atomic import of one saved legacy model result."""
import hashlib

from .legacy_review import convert_legacy_review, LegacyReviewUnavailable
from .review_store import ReviewStore, ReviewConflict, ReviewNotFound, canonical, digest, now
from .schemas.review import RawResult, FormalResult
from .schemas.common import ResourceId
from pydantic import TypeAdapter
from .model_identity import resolve_legacy_model


def import_legacy_snapshot(store: ReviewStore, owner: str, snapshot: dict,
                           *, model_ids: list[str] | None = None) -> list[FormalResult]:
    """Import a complete v2 snapshot; model identities must be resolved by the host."""
    if snapshot.get("case_format_version", 1) != 2:
        raise LegacyReviewUnavailable("Only complete v2 snapshots can be imported")
    if snapshot.get("owner_user_id") != owner:
        raise ReviewNotFound("Legacy snapshot owner mismatch")
    models, assets = snapshot.get("model_results"), snapshot.get("image_assets")
    if not isinstance(models, list) or not 1 <= len(models) <= 2 or not isinstance(assets, dict):
        raise LegacyReviewUnavailable("Incomplete legacy snapshot")
    if any(not isinstance(model, dict) for model in models):
        raise LegacyReviewUnavailable("Invalid legacy model")
    if model_ids is None:
        model_ids = [resolve_legacy_model(model) for model in models]
    identities = TypeAdapter(list[ResourceId]).validate_python(model_ids)
    if len(identities) != len(models) or len(set(identities)) != len(identities):
        raise LegacyReviewUnavailable("Unique resolved model identities required")
    with store.connection(True) as connection:
        task = connection.execute("SELECT * FROM detection_tasks WHERE id=? AND owner_user_id=?",
                                  (snapshot.get("task_id"), owner)).fetchone()
        if task is None or task["patient_id"] != snapshot.get("patient_id"):
            raise ReviewNotFound("Legacy snapshot patient/task mismatch")
        results = []
        for model, model_id in zip(models, identities):
            if not isinstance(model, dict):
                raise LegacyReviewUnavailable("Invalid legacy model")
            key = model.get("original_asset")
            asset = assets.get(key) if isinstance(key, str) else None
            if not isinstance(asset, dict) or asset.get("role") != "original":
                raise LegacyReviewUnavailable("Original image reference required")
            visited = set()
            while asset.get("reuse_of"):
                if key in visited:
                    raise LegacyReviewUnavailable("Cyclic image reference")
                visited.add(key)
                key = asset["reuse_of"]
                asset = assets.get(key) if isinstance(key, str) else None
                if not isinstance(asset, dict):
                    raise LegacyReviewUnavailable("Invalid image reference")
            record = connection.execute("SELECT * FROM image_assets WHERE id=? AND owner_user_id=? AND task_id=?",
                (asset.get("image_id"), owner, task["id"])).fetchone()
            if record is None or record["patient_id"] != task["patient_id"]:
                raise ReviewNotFound("Legacy image context mismatch")
            if asset.get("role") != record["asset_role"] or any(
                    asset.get(field) != record[field] for field in
                    ("storage_key", "sha256", "byte_size", "width", "height", "asset_role")):
                raise LegacyReviewUnavailable("Legacy image metadata mismatch")
            results.append(_import_model(connection, store, owner, task_id=task["id"],
                image_id=record["id"], model_id=model_id, model=model))
        if connection.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone():
            from .legacy_sources import record_source
            case_ids = {row[0] for result in results for row in connection.execute(
                "SELECT case_id FROM case_results WHERE raw_version=?", (result.revision.raw_version,))}
            if len(case_ids) != 1:
                raise LegacyReviewUnavailable("Snapshot models must reference one original image")
            record_source(connection, owner, snapshot, next(iter(case_ids)))
        return results


def import_legacy_model(store: ReviewStore, owner: str, *, task_id: str, image_id: str,
                        model_id: str, model: dict) -> FormalResult:
    with store.connection(True) as connection:
        return _import_model(connection, store, owner, task_id=task_id, image_id=image_id,
                             model_id=model_id, model=model)


def _import_model(connection, store, owner, *, task_id, image_id, model_id, model):
    store._authorize(connection, owner, task_id, "", 0, "import_legacy")
    asset = connection.execute("""SELECT * FROM image_assets
        WHERE id=? AND owner_user_id=? AND task_id=?""", (image_id, owner, task_id)).fetchone()
    if asset is None:
        raise ReviewNotFound("Legacy image context not found")
    root = store.database.parent.parent
    path = (root / asset["storage_key"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise LegacyReviewUnavailable("Legacy image asset unavailable")
    if path.stat().st_size != asset["byte_size"]:
        raise LegacyReviewUnavailable("Legacy image size mismatch")
    with path.open("rb") as stream:
        checksum = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    if checksum.hexdigest() != asset["sha256"]:
        raise LegacyReviewUnavailable("Legacy image digest mismatch")
    converted = convert_legacy_review(model, width=asset["width"], height=asset["height"])
    normalized = RawResult(raw_version="pending", task_id=task_id, image_id=image_id,
        model_id=model_id, width=asset["width"], height=asset["height"],
        predictions=list(converted.predictions)).model_dump(mode="json", exclude={"raw_version"})
    version = digest({"owner": owner, **normalized})
    raw = RawResult(raw_version=version, **normalized).model_dump(mode="json")
    boxes = sorted((box.model_dump(mode="json") for box in converted.boxes), key=lambda box: box["box_id"])
    content = dict(boxes=boxes, review_status=converted.review_status, all_confirmed=converted.all_confirmed)
    content_hash = digest(content)
    revision_id = digest(dict(source="legacy", raw_version=version, content_sha256=content_hash))
    existing = connection.execute("""SELECT raw_version FROM raw_results
        WHERE task_id=? AND image_id=? AND model_id=?""", (task_id, image_id, model_id)).fetchone()
    if existing and existing[0] != version:
        raise ReviewConflict("Legacy original result conflicts with existing data")
    imported = connection.execute("SELECT * FROM review_revisions WHERE revision_id=?", (revision_id,)).fetchone()
    if imported:
        if imported["raw_version"] != version or imported["source"] != "legacy" or imported["content_sha256"] != content_hash:
            raise ReviewConflict("Legacy revision identity conflict")
        return FormalResult.model_validate_json(imported["payload_json"])
    if connection.execute("SELECT 1 FROM review_drafts WHERE raw_version=?", (version,)).fetchone() or \
            connection.execute("SELECT 1 FROM review_revisions WHERE raw_version=?", (version,)).fetchone():
        raise ReviewConflict("Existing review must not be replaced by legacy import")
    stamp = now()
    if not existing:
        connection.execute("INSERT INTO raw_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (version, owner, asset["patient_id"], task_id, image_id, model_id, digest(raw), canonical(raw), stamp))
    result = FormalResult(revision=dict(revision_id=revision_id, parent_revision_id=None, raw_version=version,
        review_status=converted.review_status, all_confirmed=converted.all_confirmed, created_at=stamp), boxes=boxes)
    connection.execute("INSERT INTO review_revisions VALUES (?, ?, NULL, ?, ?, 'legacy', ?)",
        (revision_id, version, content_hash, canonical(result.model_dump(mode="json")), stamp))
    connection.execute("INSERT INTO review_drafts VALUES (?, 1, ?, ?, 'submitted', ?)",
        (version, revision_id, canonical(dict(boxes=boxes, all_confirmed=converted.all_confirmed)), stamp))
    if connection.execute("SELECT 1 FROM schema_migrations WHERE version=4").fetchone():
        from .case_publication import publish_review_case
        publish_review_case(connection, result)
    return result
