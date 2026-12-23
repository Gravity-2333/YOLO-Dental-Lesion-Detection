"""Export the factory's schema without initializing application storage."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from src.dental_detection.api.app import create_app
    from src.dental_detection.api.schema_identity import schema_bytes
    target = ROOT / "docs/api/openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(schema_bytes(create_app().openapi()))
    print(target)


if __name__ == "__main__":
    main()
