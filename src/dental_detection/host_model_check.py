"""Private host adapter for one disposable offline CPU compatibility check."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from .host_control_files import checksum, control_path, private_directory, read_json, valid_id
from .model_probe import ModelCheckError
from .model_files import SUPPORTED_MODEL_SUFFIXES
from .services.task_preparation import CLASS_MAP, file_sha256

PROBE_TIMEOUT = 180
PROBE_HOME = "YOLO-Dental-model-probes"


def preserve_diagnostics(work, destination):
    for name in ("stdout.log", "stderr.log", "probe-result.json"):
        path = control_path(work, name)
        if path.is_file():
            with path.open("rb") as source, control_path(destination, name).open("xb") as target:
                target.write(source.read(65536))


def remove_owned_scratch(work, parent, request_id):
    # This directory was exclusively created for this request. Check the final
    # absolute delete target, never recurse a computed user/workspace directory.
    if (not valid_id(request_id) or work.resolve() != parent.resolve() / request_id
            or work.is_symlink() or getattr(work.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ModelCheckError("model_scratch_cleanup_failed")
    shutil.rmtree(work)


def check_host_model(folder, request_id, selected):
    if not valid_id(request_id):
        raise ModelCheckError("model_probe_failed")
    source = Path(selected["path"]).expanduser()
    if (not source.is_absolute() or source.is_symlink() or source.parent.resolve() != source.parent
            or not source.is_file() or source.suffix.lower() not in SUPPORTED_MODEL_SUFFIXES
            or getattr(source.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ModelCheckError("model_artifact_invalid")
    expected = selected["expected_sha256"]
    if file_sha256(source) != expected:
        raise ModelCheckError("model_digest_mismatch")
    records = private_directory(Path(folder) / ("probe-" + request_id), create=True)
    home = Path(os.environ["LOCALAPPDATA"]).resolve() / PROBE_HOME
    private_directory(home, create=not home.exists())
    work = home / request_id
    if len(str(work)) > 210:
        raise ModelCheckError("model_probe_path_too_long")
    private_directory(work, create=True)
    candidate = control_path(work, "candidate" + source.suffix.lower())
    response = control_path(work, "probe-result.json")
    # All library settings/caches are local to the private probe folder.
    environment = dict(os.environ, YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", PYTHONDONTWRITEBYTECODE="1",
        USERPROFILE=str(work / "home"), HOME=str(work / "home"), LOCALAPPDATA=str(work / "home/AppData/Local"),
        TEMP=str(work), TMP=str(work), YOLO_CONFIG_DIR=str(work / "ultralytics"), MPLCONFIGDIR=str(work / "matplotlib"),
        TORCH_HOME=str(work / "torch"), GRADIO_TEMP_DIR=str(work / "gradio"), GRADIO_ANALYTICS_ENABLED="False")
    script = Path(__file__).resolve().parents[2] / "scripts/probe_host_model.py"
    try:
        for name in ("home", "ultralytics", "matplotlib", "torch", "gradio"):
            (work / name).mkdir()
        with source.open("rb") as origin, candidate.open("xb") as copy:
            shutil.copyfileobj(origin, copy)
            copy.flush()
            os.fsync(copy.fileno())
        if file_sha256(candidate) != expected:
            raise ModelCheckError("model_digest_mismatch")
        with (work / "stdout.log").open("xb") as stdout, (work / "stderr.log").open("xb") as stderr:
            try:
                process = subprocess.run([sys.executable, str(script), str(candidate), expected, str(response)],
                    cwd=script.parents[1], env=environment, stdout=stdout, stderr=stderr, timeout=PROBE_TIMEOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            except subprocess.TimeoutExpired as exc:
                raise ModelCheckError("model_check_timeout") from exc
            except OSError as exc:
                stderr.write(f"worker_start_os_error={getattr(exc, 'winerror', exc.errno)}\n".encode("ascii"))
                raise ModelCheckError("model_worker_start_failed") from exc
        if process.returncode:
            raise ModelCheckError("model_probe_failed")
        result = read_json(response)
        if result.get("status") == "failed":
            allowed = {"model_digest_mismatch", "model_task_mismatch", "model_classes_mismatch", "model_output_invalid",
                "model_device_mismatch", "model_custom_module_missing", "model_changed_during_check", "model_probe_failed",
                "model_runtime_source_mismatch", "model_runtime_identity_unavailable", "model_runtime_version_mismatch", "model_load_failed",
                "model_dependency_missing", "model_inference_failed"}
            raise ModelCheckError(result.get("code") if result.get("code") in allowed else "model_probe_failed")
        if result.get("status") != "succeeded" or not isinstance(result.get("result"), dict):
            raise ModelCheckError("model_probe_failed")
        checked = result["result"]
        required = {"probe_version", "weights_sha256", "class_map", "input_size", "device", "task", "runtime",
            "runtime_sha256", "module_types", "detection_count", "synthetic_input"}
        if (set(checked) != required or checked["probe_version"] != 2 or checked["class_map"] != CLASS_MAP
                or checked["device"] != "cpu" or checked["task"] != "detect" or checked["input_size"] != 1280
                or not isinstance(checked["runtime"], dict) or checked["runtime_sha256"] != checksum(checked["runtime"])
                or type(checked["detection_count"]) is not int or checked["detection_count"] < 0
                or not isinstance(checked["module_types"], list)
                or any(not isinstance(name, str) for name in checked["module_types"])
                or checked["synthetic_input"] != dict(width=64, height=64, rgb=128)):
            raise ModelCheckError("model_probe_failed")
        if checked.get("weights_sha256") != expected or file_sha256(source) != expected:
            raise ModelCheckError("model_changed_during_check")
        return dict(checked, source_path=str(source.resolve()))
    finally:
        try:
            preserve_diagnostics(work, records)
        finally:
            remove_owned_scratch(work, home, request_id)
