"""Isolation shared by P0 verification tools, never used by the application."""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def isolated_runtime(task):
    output = ROOT / "artifacts" / task
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="isolated-", dir=output) as temporary:
        isolated = Path(temporary)
        original_connect = socket.socket.connect

        def local_connect(sock, address):
            if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1", "localhost"):
                return original_connect(sock, address)
            raise RuntimeError("P0 verification prohibits external network connections")

        environment = {
            "TEMP": temporary, "TMP": temporary,
            "GRADIO_ANALYTICS_ENABLED": "False",
            "YOLO_CONFIG_DIR": str(isolated / "ultralytics"),
            "MPLCONFIGDIR": str(isolated / "matplotlib"),
            "GRADIO_TEMP_DIR": str(isolated / "gradio"),
        }
        with patch.dict(os.environ, environment), patch.object(tempfile, "tempdir", temporary), \
                patch.object(Path, "home", return_value=isolated), \
                patch.object(socket.socket, "connect", local_connect):
            yield output, isolated
