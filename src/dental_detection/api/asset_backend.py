"""Stream an already authorized handle; never reopen a path after validation."""
import sqlite3
from starlette.responses import StreamingResponse

from .errors import ApiError
from ..review_store import ReviewNotFound, ReviewConflict
from ..services.asset_queries import AssetQueries, AssetUnavailable


class VerifiedAssetResponse(StreamingResponse):
    def __init__(self, asset, *, attachment=False):
        self.asset = asset
        def chunks():
            while data := asset.stream.read(64 * 1024):
                yield data
        super().__init__(chunks(), media_type=asset.media_type, headers={
            "Content-Length": str(asset.byte_size),
            "Content-Disposition": f'{"attachment" if attachment else "inline"}; filename="{asset.filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "ETag": f'"{asset.sha256}"',
        })

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.asset.stream.close()


class AssetBackend:
    def __init__(self, root):
        self.queries = AssetQueries(root)

    def get(self, principal, asset_id):
        try:
            return VerifiedAssetResponse(self.queries.open(principal.owner_id, asset_id))
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (AssetUnavailable, ReviewConflict, sqlite3.Error) as exc:
            raise ApiError("capability_unavailable") from exc
