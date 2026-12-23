from .errors import ApiError
from ..services.model_catalog import ModelCatalogService


class ModelBackend:
    def __init__(self, catalog=None):
        self.catalog = catalog or ModelCatalogService()

    def list(self, principal):
        try:
            return self.catalog.list()
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ApiError("capability_unavailable") from exc
