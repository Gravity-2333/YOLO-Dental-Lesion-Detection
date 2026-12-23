"""Host-private registered models, selected atomically for the next launch."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
import stat

from .config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
from .host_control_files import checksum, control_bucket, control_path, publish, read_json, valid_id
from .model_contract import CLASS_MAP, file_sha256

MODELS_FILE = "registered-models.json"
MAX_MODELS_BYTES = 8 * 1024 * 1024
MAX_MODELS = 500
SHA = re.compile(r"[a-f0-9]{64}")


class ModelConfigurationError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def model_identity(digest):
    for record in MODEL_REGISTRY.values():
        if record["weights_sha256"] == digest:
            return record["model_id"]
    return "sha256-" + digest


def validate_probe(value, owner):
    fields = {"probe_version", "weights_sha256", "class_map", "input_size", "device", "task", "runtime",
        "runtime_sha256", "module_types", "detection_count", "synthetic_input", "source_path", "owner_id"}
    if (not isinstance(value, dict) or set(value) != fields or value["probe_version"] != 2
            or value["owner_id"] != owner or value["class_map"] != CLASS_MAP or value["input_size"] != 1280
            or value["device"] != "cpu" or value["task"] != "detect"
            or not isinstance(value["weights_sha256"], str) or not SHA.fullmatch(value["weights_sha256"])
            or not isinstance(value["source_path"], str) or not 1 <= len(value["source_path"]) <= 4096
            or not Path(value["source_path"]).is_absolute()
            or not isinstance(value["runtime"], dict) or value["runtime_sha256"] != checksum(value["runtime"])
            or type(value["detection_count"]) is not int or value["detection_count"] < 0
            or not isinstance(value["module_types"], list) or len(value["module_types"]) > 500
            or any(not isinstance(name, str) or len(name) > 256 for name in value["module_types"])
            or value["synthetic_input"] != dict(width=64, height=64, rgb=128)):
        raise ModelConfigurationError("model_preflight_required")
    return value


@dataclass(frozen=True)
class ModelSelection:
    revision: int
    registry: dict
    default_name: str


class HostModels:
    def __init__(self, origin):
        self.origin = Path(origin).expanduser().resolve()

    def _path(self, *, create_control=True):
        bucket = control_bucket(self.origin, create=create_control, allow_missing=not create_control)
        return control_path(bucket, MODELS_FILE) if bucket is not None else None

    def read(self, owner=None, *, create_control=True):
        path = self._path(create_control=create_control)
        if path is None:
            return None
        try:
            value = read_json(path, max_bytes=MAX_MODELS_BYTES)
        except FileNotFoundError:
            return None
        fields = {"format", "owner_id", "revision", "default_model_id", "models", "content_sha256", "applied_run_id", "applied_request_id"}
        if (not isinstance(value, dict) or set(value) != fields or type(value["format"]) is not int or value["format"] != 1
                or not isinstance(value["owner_id"], str) or not value["owner_id"]
                or owner is not None and value["owner_id"] != owner
                or type(value["revision"]) is not int or value["revision"] < 1
                or not isinstance(value["default_model_id"], str) or not valid_id(value["applied_run_id"])
                or not valid_id(value["applied_request_id"])
                or not isinstance(value["models"], list) or len(value["models"]) > MAX_MODELS
                or value["content_sha256"] != checksum({key: item for key, item in value.items() if key != "content_sha256"})):
            raise ModelConfigurationError("model_configuration_invalid")
        seen = set()
        for entry in value["models"]:
            if not isinstance(entry, dict) or set(entry) != {"model_id", "display_name", "probe", "check_run_id", "check_request_id"}:
                raise ModelConfigurationError("model_configuration_invalid")
            checked = validate_probe(entry["probe"], value["owner_id"])
            if (entry["model_id"] != model_identity(checked["weights_sha256"]) or entry["model_id"] in seen
                    or not isinstance(entry["display_name"], str) or not 1 <= len(entry["display_name"].strip()) <= 120
                    or not valid_id(entry["check_run_id"]) or not valid_id(entry["check_request_id"])):
                raise ModelConfigurationError("model_configuration_invalid")
            seen.add(entry["model_id"])
        self._selection(value)
        return value

    @staticmethod
    def _selection(value):
        models = {record["model_id"]: (name, deepcopy(record)) for name, record in MODEL_REGISTRY.items()}
        if value:
            for entry in value["models"]:
                checked = entry["probe"]
                previous = models.get(entry["model_id"], ("", dict(architecture="兼容检测模型", role="已通过主机预检")))[1]
                models[entry["model_id"]] = (entry["display_name"], dict(previous,
                    model_id=entry["model_id"], path=Path(checked["source_path"]),
                    weights_sha256=checked["weights_sha256"], preflight=deepcopy(checked)))
        names = [name for name, record in models.values()]
        if len(models) > MAX_MODELS:
            raise ModelConfigurationError("model_configuration_limit")
        if len(set(names)) != len(names):
            raise ModelConfigurationError("model_name_conflict")
        selected = value["default_model_id"] if value else MODEL_REGISTRY[DEFAULT_MODEL_NAME]["model_id"]
        if selected not in models:
            raise ModelConfigurationError("model_configuration_invalid")
        return ModelSelection(value["revision"] if value else 0, {name: record for name, record in models.values()}, models[selected][0])

    def selection(self, owner, *, create_control=True):
        return self._selection(self.read(owner, create_control=create_control))

    def status(self):
        value = self.read()
        selected = self._selection(value)
        return dict(revision=selected.revision, default_model_id=selected.registry[selected.default_name]["model_id"],
            applied_run_id=value["applied_run_id"] if value else None,
            applied_request_id=value["applied_request_id"] if value else None,
            models=[dict(model_id=record["model_id"], display_name=name, path=str(record["path"]),
                weights_sha256=record["weights_sha256"], preflight=bool(record.get("preflight")))
                for name, record in selected.registry.items()])

    def register(self, owner, body, checked, *, runtime_provider, operation_id, run_id):
        if not valid_id(operation_id) or not valid_id(run_id):
            raise ModelConfigurationError("model_configuration_invalid")
        previous = self.read(owner)
        selected = self._selection(previous)
        if selected.revision != body["expected_revision"]:
            raise ModelConfigurationError("model_configuration_conflict")
        checked = validate_probe(checked, owner)
        source = Path(checked["source_path"])
        if (not source.is_file() or source.is_symlink() or source.parent.resolve() != source.parent
                or getattr(source.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or file_sha256(source) != checked["weights_sha256"]):
            raise ModelConfigurationError("model_digest_mismatch")
        try:
            current_runtime = runtime_provider()
        except (OSError, ValueError) as exc:
            raise ModelConfigurationError("model_runtime_mismatch") from exc
        if checksum(current_runtime) != checked["runtime_sha256"]:
            raise ModelConfigurationError("model_runtime_mismatch")
        identity = model_identity(checked["weights_sha256"])
        entries = deepcopy(previous["models"]) if previous else []
        entries = [entry for entry in entries if entry["model_id"] != identity]
        entries.append(dict(model_id=identity, display_name=body["name"].strip(), probe=deepcopy(checked),
            check_run_id=body["check_run_id"], check_request_id=body["check_request_id"]))
        value = dict(format=1, owner_id=owner, revision=selected.revision + 1, models=entries,
            applied_run_id=run_id, applied_request_id=operation_id,
            default_model_id=identity if body["make_default"] else selected.registry[selected.default_name]["model_id"])
        self._selection(value)
        value["content_sha256"] = checksum(value)
        current = self.read(owner)
        if (current["content_sha256"] if current else None) != (previous["content_sha256"] if previous else None):
            raise ModelConfigurationError("model_configuration_conflict")
        publish(self._path(), value, replace=True, max_bytes=MAX_MODELS_BYTES)
        return dict(model_id=identity, revision=value["revision"], default_model_id=value["default_model_id"])
