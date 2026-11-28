"""Bound API request bodies before JSON/multipart parsing, including chunked transfer."""
from starlette.responses import JSONResponse

MIB = 1024 * 1024
SYNC_LIMIT = 72 * MIB  # 5 x 10 MiB base64 photos in one legacy action, plus metadata.
PHOTO_LIMIT = 12 * MIB


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        limit = (SYNC_LIMIT if path.rstrip("/") == "/api/v1/mobile/sync" else
                 PHOTO_LIMIT if path.startswith("/api/v1/tickets/") and path.rstrip("/").endswith("/attachments")
                 else None)
        if scope["type"] != "http" or scope["method"] != "POST" or limit is None:
            return await self.app(scope, receive, send)

        async def reject():
            response = JSONResponse(status_code=413, content={
                "code": "BODY_TOO_LARGE", "message": "Превышен общий размер запроса",
                "details": {"max_bytes": limit}})
            await response(scope, receive, send)

        lengths = [v for k, v in scope["headers"] if k == b"content-length"]
        if lengths:
            try:
                if len(lengths) != 1 or not lengths[0].isdigit() or int(lengths[0]) > limit:
                    return await reject()
            except ValueError:
                return await reject()
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                return await reject()
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        body = b"".join(chunks)
        chunks.clear()
        delivered = False

        async def replay():
            nonlocal delivered, body
            if not delivered:
                delivered = True
                result = {"type": "http.request", "body": body, "more_body": False}
                body = b""
                return result
            return await receive()

        await self.app(scope, replay, send)
