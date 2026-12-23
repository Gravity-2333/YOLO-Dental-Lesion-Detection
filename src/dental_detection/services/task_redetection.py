"""New managed tasks from verified saved originals, never from reviewed pixels."""
import json
from uuid import uuid4

from ..schemas.detection import DetectionRequest, RedetectionRequest, RedetectionSource
from ..task_store import TaskNotFound, TaskConflict, TERMINAL
from ..upload_store import MAX_BATCH_BYTES, MAX_NORMAL_PIXELS, UploadTooLarge
from .asset_queries import AssetQueries, AssetUnavailable
from .task_preparation import prepare_upload, prepare_sources


def _source_items(connection, owner, patient, task, ordinals):
    row = connection.execute("SELECT patient_id,status FROM detection_tasks WHERE id=? AND owner_user_id=?",
        (task, owner)).fetchone()
    if row is None or row["patient_id"] != patient:
        raise TaskNotFound("Source task not found")
    if row["status"] not in TERMINAL:
        raise TaskConflict("task_state_conflict")
    rows = []
    for ordinal in ordinals:
        row = connection.execute("SELECT * FROM task_items WHERE task_id=? AND owner_user_id=? AND patient_id=? AND ordinal=?",
            (task, owner, patient, ordinal)).fetchone()
        if row is None:
            raise TaskNotFound("Source task item not found")
        rows.append(row)
    return rows


def _parent_inputs(connection, owner, task, cache):
    if task not in cache:
        control = connection.execute(
            "SELECT execution_snapshot_json FROM task_controls WHERE task_id=? AND owner_user_id=?",
            (task, owner),
        ).fetchone()
        snapshot = json.loads(control[0]) if control else {}
        if not isinstance(snapshot, dict):
            raise ValueError("Invalid source task snapshot")
        reference = snapshot.get("redetection_source")
        parent = None
        if reference is not None:
            source = RedetectionSource.model_validate(reference)
            try:
                uploads = snapshot["prepared"]["uploads"]
                matching = [upload["upload_id"] for upload in uploads] == snapshot["request"]["upload_ids"]
            except (KeyError, TypeError) as exc:
                raise ValueError("Invalid source task inputs") from exc
            if not matching or len(uploads) != len(source.item_ordinals):
                raise ValueError("Source inputs do not match admission")
            parent = (source, uploads)
        cache[task] = parent
    return cache[task]


def _check_admitted_original(upload, asset):
    if upload.get("source_asset_id") != (asset["id"] if asset is not None else None):
        raise ValueError("Source original does not match admission")
    if asset is not None and any(upload.get(key) != asset[key] for key in ("sha256", "byte_size", "width", "height")):
        raise ValueError("Admitted source image changed")


def _original_asset(connection, owner, patient, item, cache):
    # An unfinished rerun has no output image of its own. Its admitted input
    # can still be a permanent original from an earlier task.
    input_id = item["image_id"] or item["upload_id"]
    visited = set()
    inherited = []
    while item["image_id"] is None:
        task = item["task_id"]
        if task in visited:
            raise ValueError("Circular redetection source")
        visited.add(task)
        parent = _parent_inputs(connection, owner, task, cache)
        if parent is None:
            break
        source, uploads = parent
        ordinal = item["ordinal"]
        if not 0 <= ordinal < len(uploads) or uploads[ordinal]["upload_id"] != input_id:
            raise ValueError("Source ordinal does not match its admitted input")
        inherited.append(uploads[ordinal])
        item = _source_items(connection, owner, patient, source.task_id, [source.item_ordinals[ordinal]])[0]
        if (item["image_id"] or item["upload_id"]) != input_id:
            raise ValueError("Source original identity changed")

    original_id = item["image_id"]
    asset = None
    if original_id is not None:
        asset = connection.execute("""SELECT * FROM image_assets WHERE id=? AND task_id=?
            AND owner_user_id=? AND patient_id=? AND asset_role='original'""",
            (original_id, item["task_id"], owner, patient)).fetchone()
        if asset is None:
            raise TaskNotFound("Source original not found")
    for upload in inherited:
        _check_admitted_original(upload, asset)
    return asset


def validate_redetection_reference(connection, owner, patient, task, snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Invalid task execution snapshot")
    value = snapshot.get("redetection_source")
    if value is None:
        return None
    source = RedetectionSource.model_validate(value)
    if source.task_id == task:
        raise ValueError("Invalid redetection provenance")
    rows = _source_items(connection, owner, patient, source.task_id, source.item_ordinals)
    uploads = snapshot["prepared"]["uploads"]
    expected = [row["image_id"] or row["upload_id"] for row in rows]
    if snapshot["request"]["upload_ids"] != expected or [item["upload_id"] for item in uploads] != expected:
        raise ValueError("Source items do not match admission")
    cache = {}
    for row, upload in zip(rows, uploads):
        original = _original_asset(connection, owner, patient, row, cache)
        _check_admitted_original(upload, original)
    return source


def _stored_original(root, owner, row):
    if not row["metadata_scrubbed"] or row["width"] * row["height"] > MAX_NORMAL_PIXELS:
        raise AssetUnavailable("Source image needs explicit normalization")
    asset = AssetQueries(root).open(owner, row["id"])
    try:
        if asset.media_type != "image/png":
            raise AssetUnavailable("Source must be a normalized PNG")
        return dict(upload_id=row["id"], source_asset_id=row["id"], image_id=uuid4().hex,
            original_name=row["original_name"], sha256=asset.sha256, byte_size=asset.byte_size,
            original_bytes=asset.byte_size, width=row["width"], height=row["height"])
    finally:
        asset.stream.close()


def stored_uploads(root, connection, owner, source, patient, upload_store):
    rows = _source_items(connection, owner, patient, source.task_id, source.item_ordinals)
    cache = {}

    def read(item):
        row = _original_asset(connection, owner, patient, item, cache)
        if row is None:
            return prepare_upload(upload_store, owner, item["upload_id"])
        return _stored_original(root, owner, row)

    uploads = prepare_sources(((item["ordinal"], item) for item in rows), read)
    if sum(upload["original_bytes"] for upload in uploads) > MAX_BATCH_BYTES:
        raise UploadTooLarge("Source batch exceeds limit")
    return uploads


def submit_redetection(writer, identity, epoch, source_id, body, key):
    body = RedetectionRequest.model_validate(body.model_dump())
    source = RedetectionSource(task_id=source_id, item_ordinals=body.item_ordinals)
    writer.worker.require_available()
    with writer.leases.fenced_write(identity, epoch):
        # Only immutable task ownership/patient is needed before replay lookup.
        # Source pixels/models are checked only for a new admission.
        with writer.store.connection() as connection:
            row = connection.execute("SELECT patient_id FROM detection_tasks WHERE id=? AND owner_user_id=?",
                (source_id, identity.owner_id)).fetchone()
            if row is None:
                raise TaskNotFound("Source task not found")
            patient = row["patient_id"]
            rows = _source_items(connection, identity.owner_id, patient, source.task_id, source.item_ordinals)
            inputs = [item["image_id"] or item["upload_id"] for item in rows]
        request = DetectionRequest(patient_id=patient, upload_ids=inputs,
            **body.model_dump(exclude={"item_ordinals"}))
        root = writer.store.database.parent.parent
        def prepare(connection, owner, admitted):
            uploads = stored_uploads(root, connection, owner, source, patient, writer.prepare.uploads)
            return writer.prepare(connection, owner, admitted, stored=uploads)
        accepted = writer.store.submit(identity.owner_id, identity.session_id, request, key,
            prepare=prepare, redetection_source=source)
    writer.worker.notify()
    return accepted
