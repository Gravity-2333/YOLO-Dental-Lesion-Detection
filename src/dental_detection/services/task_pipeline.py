"""Real inference adapter: one normalized upload at a time, no HTTP work here."""
from pathlib import Path
import shutil
from uuid import uuid4

from .detection import detect_model
from .task_preparation import CLASS_MAP, file_sha256
from ..result_levels import normalize_class_name
from ..upload_store import safe_managed_path
from ..workspace_maintenance import persistence_guard
from ..host_control_files import checksum


class DetectionPipeline:
    def __init__(self, root, uploads, *, runtime_provider=None):
        self.root = Path(root).resolve()
        self.uploads = uploads
        self.runtime_provider = runtime_provider

    def _runtime(self, model):
        expected = model.get("runtime_sha256")
        if expected is not None and (self.runtime_provider is None or checksum(self.runtime_provider()) != expected):
            raise ValueError("Admitted model runtime changed")

    def _asset(self, task_id, asset_id, filename, role, *, image=None, source=None, source_stream=None):
        key = f"cases/assets/{task_id}/{asset_id}.png"
        path = safe_managed_path(self.root, key)
        with persistence_guard(write=True):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as destination:
                if source_stream is not None:
                    shutil.copyfileobj(source_stream, destination, 1024 * 1024)
                elif source is not None:
                    with Path(source).open("rb") as stream:
                        shutil.copyfileobj(stream, destination, 1024 * 1024)
                else:
                    image.save(destination, format="PNG")
        if image is not None:
            width, height = image.size
        else:
            from PIL import Image
            with Image.open(path) as loaded:
                width, height = loaded.size
        return dict(id=asset_id, storage_key=key, role=role, original_name=filename,
                    width=width, height=height, sha256=file_sha256(path), byte_size=path.stat().st_size)

    def __call__(self, execution, item):
        snapshot = execution.snapshot
        request, prepared = snapshot["request"], snapshot["prepared"]
        admitted = next(value for value in prepared["uploads"] if value["upload_id"] == item["upload_id"])
        image_id = admitted["image_id"]
        if admitted.get("source_asset_id") is not None:
            from .asset_queries import AssetQueries
            asset = AssetQueries(self.root).open(execution.owner_id, admitted["source_asset_id"])
            try:
                if asset.sha256 != admitted["sha256"] or asset.byte_size != admitted["byte_size"]:
                    raise ValueError("Admitted source asset changed")
                original = self._asset(execution.task_id, image_id, admitted["original_name"], "original", source_stream=asset.stream)
            finally:
                asset.stream.close()
        else:
            current = self.uploads.get(execution.owner_id, item["upload_id"])
            if any(current[field] != admitted[field] for field in ("sha256", "width", "height", "byte_size")):
                raise ValueError("Admitted upload changed")
            upload_path = self.uploads.image_path(item["upload_id"])
            original = self._asset(execution.task_id, image_id, admitted["original_name"], "original", source=upload_path)
        if any(original[field] != admitted[field] for field in ("sha256", "width", "height", "byte_size")):
            raise ValueError("Copied source asset changed")
        source = safe_managed_path(self.root, original["storage_key"])
        output = dict(image_id=image_id, width=admitted["width"], height=admitted["height"], assets=[original], models=[], errors=[])
        for model in prepared["models"]:
            result = None
            try:
                if file_sha256(model["path"]) != model["weights_sha256"]:
                    raise ValueError("Admitted model changed")
                self._runtime(model)
                result = detect_model(model["display_name"], model["path"], source, request["use_clahe"],
                                      request["conf"], request["iou"], prepared["resolved_device"])
                self._runtime(model)
                names = {key: normalize_class_name(value).replace(" ", "_") for key, value in result["class_names"].items()}
                if names != CLASS_MAP:
                    raise ValueError("Model classes do not match the contract")
                if result["original"].size != (admitted["width"], admitted["height"]):
                    raise ValueError("Inference changed the coordinate basis")
                assets = [self._asset(execution.task_id, uuid4().hex, admitted["original_name"], role, image=result[role])
                          for role in ("model_input", "annotated")]
                predictions = [dict(raw_box_id=f"box-{index}", category=normalize_class_name(row["class"]).replace(" ", "_"),
                                    confidence=row["confidence"], **{axis: row[axis] for axis in ("x1", "y1", "x2", "y2")})
                               for index, row in enumerate(result["raw_detections"], 1)]
                output["assets"].extend(assets)
                output["models"].append(dict(model_id=model["model_id"], predictions=predictions,
                                              model_input_asset_id=assets[0]["id"], annotated_asset_id=assets[1]["id"]))
            except Exception:
                # No retry or silent device/input-size change, including OOM.
                output["errors"].append(model["model_id"])
            finally:
                if result:
                    visited = set()
                    for value in result.values():
                        if hasattr(value, "close") and id(value) not in visited:
                            visited.add(id(value))
                            value.close()
        return output
