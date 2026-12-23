"""Expose curated model metadata without leaking paths or loading model instances."""
from pathlib import Path
from typing import get_args

from ..config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
from ..schemas.models import ModelCatalog, ModelInfo
from ..schemas.detection import DeviceMode
from .task_preparation import CLASS_MAP, file_sha256
from ..host_control_files import checksum


class ModelCatalogService:
    def __init__(self, *, registry=None, default_name=None, runtime_provider=None, configuration_error=False):
        self.registry = MODEL_REGISTRY if registry is None else registry
        self.default_name = DEFAULT_MODEL_NAME if default_name is None else default_name
        self.runtime_provider = runtime_provider
        self.configuration_error = configuration_error

    def list(self):
        if self.configuration_error:
            raise ValueError("Host model configuration unavailable")
        items = []
        runtime = None
        runtime_failed = False
        for name, record in self.registry.items():
            path = Path(record["path"])
            reason = None
            try:
                if not path.is_file():
                    reason = "model_missing"
                elif file_sha256(path) != record["weights_sha256"]:
                    reason = "model_digest_mismatch"
            except OSError:
                reason = "model_unreadable"
            if reason is None and record.get("preflight"):
                try:
                    if runtime_failed or self.runtime_provider is None:
                        raise ValueError("Runtime unavailable")
                    runtime = runtime or self.runtime_provider()
                    if checksum(runtime) != record["preflight"]["runtime_sha256"]:
                        reason = "model_runtime_mismatch"
                except (OSError, ValueError):
                    runtime_failed = True
                    reason = "model_runtime_mismatch"
            items.append(ModelInfo(model_id=record["model_id"], display_name=name,
                architecture=record.get("architecture", ""), role=record.get("role", ""),
                weights_sha256=record["weights_sha256"], class_map=CLASS_MAP,
                input_size=1280, available=reason is None, unavailable_code=reason))
        default = self.registry.get(self.default_name)
        return ModelCatalog(items=items, default_model_id=default["model_id"] if default else None,
                            device_options=list(get_args(DeviceMode)))
