"""Resolve saved identities without loading weights or interpreting historical paths."""
import re
from .config import MODEL_REGISTRY


class ModelIdentityUnavailable(ValueError):
    pass


def resolve_legacy_model(model: dict) -> str:
    checksum = model.get("weights_sha256")
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
        raise ModelIdentityUnavailable("Saved weight digest required")
    matches = [record["model_id"] for record in MODEL_REGISTRY.values()
               if record.get("weights_sha256") == checksum.lower()]
    if len(matches) != 1:
        raise ModelIdentityUnavailable("Saved weight digest does not identify a registered model")
    return matches[0]
