"""Application services; importing this package performs no initialization."""
from .detection import DetectionServiceError, detect_model

__all__ = ["DetectionServiceError", "detect_model"]
