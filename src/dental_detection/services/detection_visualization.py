"""Ephemeral raw-result previews; never publish an asset or change a result."""
import io
import json

from PIL import Image

from ..review_store import ReviewStore
from ..schemas.reports import RawSource
from ..upload_store import MAX_NORMAL_PIXELS
from ..visualization import draw_detections_with_filter
from .asset_queries import AssetQueries, AssetUnavailable
from .result_versions import ResultVersions


def render_detection_visualization(root, owner, task, image, model, raw_version, categories):
    store = ReviewStore(root)
    with store.connection() as connection:
        snapshot = ResultVersions.bind(connection, owner, task_id=task, image_id=image, model_id=model,
                                       target=RawSource(source="raw", raw_version=raw_version)).payload
        if connection.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone():
            row = connection.execute("SELECT result_refs_json FROM task_items WHERE task_id=? AND owner_user_id=? AND image_id=?",
                                     (task, owner, image)).fetchone()
            refs = json.loads(row[0]).get("models", []) if row else []
            ref = next((value for value in refs if value["model_id"] == model and value["raw_version"] == raw_version), None)
            if ref and ref.get("model_input_asset_id") != snapshot["model_input_asset_id"]:
                raise AssetUnavailable("Matching model input unavailable")
    asset = AssetQueries(root).open(owner, snapshot["model_input_asset_id"] or snapshot["original_asset_id"])
    try:
        with Image.open(asset.stream) as source:
            raw = snapshot["raw"]
            if source.size != (raw["width"], raw["height"]) or source.width * source.height > MAX_NORMAL_PIXELS:
                raise AssetUnavailable("Preview dimensions unavailable")
            with draw_detections_with_filter(source, snapshot["detections"], categories) as result:
                output = io.BytesIO()
                result.save(output, format="PNG")
                return output.getvalue()
    finally:
        asset.stream.close()
