"""Internal disposable worker. Do not use this as an activation command."""
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def denied(*args, **kwargs):
    raise RuntimeError("Model preflight does not allow network access")


def main():
    def progress(stage):
        print("stage=" + stage, file=sys.stderr, flush=True)
    progress("worker-started")
    # Child only: no process-wide patch in the running service. This is a
    # connectivity guard for this workflow, not a malicious-pickle sandbox.
    socket.socket.connect = denied
    socket.socket.connect_ex = denied
    socket.create_connection = denied
    socket.getaddrinfo = denied
    from src.dental_detection.host_control_files import publish
    from src.dental_detection.model_probe import ModelCheckError, probe
    progress("validators-imported")
    destination = Path(sys.argv[3])
    try:
        result = dict(status="succeeded", result=probe(sys.argv[1], sys.argv[2], progress=progress))
    except ModelCheckError as exc:
        result = dict(status="failed", code=exc.code)
    except Exception:
        result = dict(status="failed", code="model_probe_failed")
    publish(destination, result)


if __name__ == "__main__":
    main()
