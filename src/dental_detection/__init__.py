"""Dental helpers; lightweight host tools must not initialize inference/settings."""

__all__ = ["DentalDetector", "Detection"]


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .inference import DentalDetector, Detection
    globals().update(DentalDetector=DentalDetector, Detection=Detection)
    return globals()[name]
