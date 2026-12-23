"""Errors shared by service adapters; no UI dependencies."""


class ServiceError(ValueError):
    def __init__(self, message: str, context: str | None = None):
        super().__init__(message)
        self.context = context


def ensure_storage(storage_dir: str):
    from ..settings_store import ensure_app_dirs

    try:
        return ensure_app_dirs(storage_dir)
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise ServiceError(str(exc), "存储目录不可用") from exc
