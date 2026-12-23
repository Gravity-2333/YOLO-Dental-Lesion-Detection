"""Local CLI transport. All operations execute inside the service's barrier."""
from pathlib import Path
import time
from uuid import uuid4

from .host_control_files import MARKER, HostControlError, checksum, command, control_folder, control_path, publish, read_json, valid_id


def endpoint(root):
    root = Path(root).expanduser().resolve()
    marker = read_json(control_path(root, MARKER))
    if not isinstance(marker, dict) or set(marker) != {"format", "run_id"} or type(marker["format"]) is not int or marker["format"] != 1 or not valid_id(marker["run_id"]):
        raise HostControlError("Invalid host-control endpoint")
    control_folder(root, marker["run_id"])
    return marker


def checked_response(request, response):
    if (not isinstance(response, dict) or response.get("format") != 1
            or response.get("run_id") != request["run_id"] or response.get("request_id") != request["request_id"]
            or response.get("request_sha256") != checksum(request)
            or response.get("status") not in {"succeeded", "failed"}):
        raise HostControlError("Host response mismatch")
    return response


def result(root, run_id, request_id):
    """Read a private retained receipt; never create or repeat an operation."""
    if not valid_id(run_id) or not valid_id(request_id):
        raise HostControlError("Invalid host result identity")
    root = Path(root).expanduser().resolve()
    folder = control_folder(root, run_id)
    request = read_json(control_path(folder, request_id + ".request.json"))
    if not isinstance(request, dict) or request.get("run_id") != run_id or request.get("request_id") != request_id:
        raise HostControlError("Host result request mismatch")
    return checked_response(request, read_json(control_path(folder, request_id + ".response.json")))


def submit(root, operation, *, request_id=None, expected_run_id=None, timeout=120):
    root = Path(root).expanduser().resolve()
    marker = endpoint(root)
    if (request_id is not None and expected_run_id is None
            or expected_run_id is not None and marker["run_id"] != expected_run_id):
        raise HostControlError("Retry requires the original live service run ID; operation was not resubmitted")
    folder = control_folder(root, marker["run_id"])
    request_id = request_id or uuid4().hex
    if not valid_id(request_id) or not 0 < timeout <= 3600:
        raise HostControlError("Invalid host request identity or timeout")
    request = dict(format=1, run_id=marker["run_id"], request_id=request_id, command=command(operation))
    path = control_path(folder, request_id + ".request.json")
    try:
        publish(path, request)
    except FileExistsError:
        if read_json(path) != request:
            raise HostControlError("Host request ID already used for different content")
    response_path = control_path(folder, request_id + ".response.json")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = read_json(response_path)
        except FileNotFoundError:
            time.sleep(0.1)
            continue
        return checked_response(request, response)
    raise TimeoutError(f"Host result unconfirmed; request_id={request_id}; run_id={marker['run_id']}. Do not submit a new operation automatically.")
