"""Capture exact installed versions in the P0 application dependency closure."""
import importlib.metadata as metadata
from pathlib import Path
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 10):
        raise SystemExit("Generate this candidate from the verified Windows Python 3.10 environment")
    pending = ["gradio", "ultralytics", "torch", "torchvision", "numpy", "pillow", "pandas",
               "pyyaml", "opencv-python", "openai", "python-docx", "setuptools", "wheel"]
    seen = {}
    while pending:
        name = canonicalize_name(pending.pop())
        if name in seen:
            continue
        dist = metadata.distribution(name)
        seen[name] = dist.version
        for text in dist.requires or []:
            dependency = Requirement(text)
            if dependency.marker is None or dependency.marker.evaluate({"extra": ""}):
                pending.append(dependency.name)
    lines = [
        "# P0 candidate lock: Windows x64, Python 3.10.20, CUDA 12.1 wheels.",
        "# Exact installed dependency closure; installation/model validation evidence is in 验收记录.md.",
        "# Custom runtime also requires sibling yolov8-train at 0970a7f5064f8f023209aacfcaa7864aa9e23ba9.",
        "--extra-index-url https://download.pytorch.org/whl/cu121",
    ]
    lines.extend(name + "==" + seen[name] for name in sorted(seen))
    path = Path(__file__).resolve().parents[1] / "requirements-p0-win-cu121.lock"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Pinned {len(seen)} distributions to {path.name}")


if __name__ == "__main__":
    main()
