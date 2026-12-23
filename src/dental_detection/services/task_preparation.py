"""Freeze validated server-side upload/model identities at admission."""
from pathlib import Path
import subprocess
from uuid import uuid4

from ..config import MODEL_REGISTRY
from ..runtime_paths import CUSTOM_ULTRALYTICS_PATH
from ..upload_store import MAX_BATCH_BYTES, UploadNotFound, UploadTooLarge
from ..review_store import ReviewNotFound
from ..task_store import TaskNotFound
from .asset_queries import AssetUnavailable
from ..model_contract import CLASS_MAP, file_sha256
from ..host_control_files import checksum


class ModelUnavailable(ValueError):
    pass


class CudaUnavailable(ModelUnavailable):
    pass


class UploadReadUnavailable(RuntimeError):
    pass


class DetectionSourceUnavailable(Exception):
    """Only raised during admission, after checking the original request receipt."""

    def __init__(self, ordinals, read_failure):
        self.ordinals = ordinals
        self.read_failure = read_failure
        super().__init__("Selected source images unavailable")


def prepare_sources(indexed_items, read):
    """Check all selected images, without admitting a partial task."""
    uploads = []
    unavailable = []
    read_failure = False
    for ordinal, item in indexed_items:
        try:
            uploads.append(read(item))
        except (TaskNotFound, UploadNotFound, ReviewNotFound):
            unavailable.append(ordinal)
        except (AssetUnavailable, UploadReadUnavailable):
            read_failure = True
            unavailable.append(ordinal)
    if unavailable:
        raise DetectionSourceUnavailable(unavailable, read_failure)
    return uploads


def prepare_upload(store, owner, upload_id):
    try:
        record = store.get(owner, upload_id)
    except OSError as exc:
        raise UploadReadUnavailable("Upload storage unavailable") from exc
    return dict(record, image_id=uuid4().hex)


class TaskPreparation:
    def __init__(self, uploads, *, registry=None, runtime_provider=None):
        self.uploads = uploads
        self.registry = MODEL_REGISTRY if registry is None else registry
        self.runtime_provider = runtime_provider

    def __call__(self, connection, owner, request, *, stored=None):
        import torch
        cuda = torch.cuda.is_available()
        if request.device == "cuda" and not cuda:
            raise CudaUnavailable("CUDA unavailable")
        device = "cuda:0" if request.device == "cuda" or request.device == "auto" and cuda else "cpu"
        try:
            commit = subprocess.run(["git", "-C", str(CUSTOM_ULTRALYTICS_PATH), "rev-parse", "HEAD"],
                                    check=True, capture_output=True, text=True, timeout=10).stdout.strip()
            dirty = bool(subprocess.run(["git", "-C", str(CUSTOM_ULTRALYTICS_PATH), "status", "--porcelain"],
                                       check=True, capture_output=True, text=True, timeout=10).stdout.strip())
        except (OSError, subprocess.SubprocessError) as exc:
            raise ModelUnavailable("Runtime identity unavailable") from exc
        models = []
        current_runtime = None
        for model_id in request.model_ids:
            matches = [(name, value) for name, value in self.registry.items() if value["model_id"] == model_id]
            if len(matches) != 1:
                raise ModelUnavailable("Model unavailable")
            name, record = matches[0]
            try:
                path = Path(record["path"]).resolve()
                if not path.is_file() or file_sha256(path) != record["weights_sha256"]:
                    raise ModelUnavailable("Model digest mismatch")
            except OSError as exc:
                raise ModelUnavailable("Model file unavailable") from exc
            frozen_runtime = {}
            selected_commit, selected_dirty = commit, dirty
            if record.get("preflight"):
                if self.runtime_provider is None:
                    raise ModelUnavailable("Registered model runtime cannot be checked")
                try:
                    current_runtime = current_runtime or self.runtime_provider()
                    if checksum(current_runtime) != record["preflight"]["runtime_sha256"]:
                        raise ValueError("Runtime changed")
                except (OSError, ValueError) as exc:
                    raise ModelUnavailable("Registered model runtime changed") from exc
                frozen_runtime = dict(runtime_sha256=checksum(current_runtime))
                selected_commit, selected_dirty = current_runtime["commit"], current_runtime["dirty"]
            models.append(dict(model_id=model_id, display_name=name, path=str(path),
                               weights_sha256=record["weights_sha256"], class_map=CLASS_MAP,
                               imgsz=1280, runtime_commit=selected_commit, runtime_dirty=selected_dirty, **frozen_runtime))
        uploads = stored if stored is not None else prepare_sources(
            enumerate(request.upload_ids), lambda uid: prepare_upload(self.uploads, owner, uid))
        if [upload["upload_id"] for upload in uploads] != request.upload_ids:
            raise ValueError("Prepared images do not match admission")
        if sum(upload["original_bytes"] for upload in uploads) > MAX_BATCH_BYTES:
            raise UploadTooLarge("Batch exceeds limit")
        return dict(models=models, uploads=uploads, resolved_device=device,
                    cuda_available=cuda,
                    device_notice="cpu_fallback" if request.device == "auto" and not cuda else None)
