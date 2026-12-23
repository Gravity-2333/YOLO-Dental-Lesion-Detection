"""Bound multipart intake before Starlette can spool an unlimited request."""
from starlette.exceptions import HTTPException
from .errors import error_response
from ..upload_store import MAX_BATCH_BYTES


class UploadBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") != "/api/v1/uploads":
            return await self.app(scope, receive, send)
        # Multipart headers are bounded separately from accepted file bytes.
        limit = MAX_BATCH_BYTES + 1024 * 1024
        headers = dict(scope.get("headers", []))
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = limit + 1
        if length > limit or length < 0:
            from starlette.requests import Request
            return await error_response(Request(scope), "upload_too_large")(scope, receive, send)
        consumed = 0

        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > limit:
                    raise HTTPException(413)
            return message

        await self.app(scope, bounded_receive, send)
