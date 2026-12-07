import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _UploadBodyTooLarge(Exception):
    pass


class UploadBodyLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        max_body_size_bytes: int,
        upload_path: str,
    ) -> None:
        self.app = app
        self.max_body_size_bytes = max_body_size_bytes
        self.upload_path = upload_path

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != self.upload_path
        ):
            await self.app(scope, receive, send)
            return

        content_length = next(
            (
                value.decode("ascii")
                for name, value in scope.get("headers", [])
                if name.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > self.max_body_size_bytes:
                    await self._reject(scope, send)
                    return
            except ValueError:
                pass

        received_bytes = 0

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_size_bytes:
                    raise _UploadBodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _UploadBodyTooLarge:
            await self._reject(scope, send)

    async def _reject(
        self,
        scope: Scope,
        send: Send,
    ) -> None:
        body = json.dumps(
            {
                "error": {
                    "code": "upload_too_large",
                    "message": "The uploaded request exceeds the configured size limit",
                    "details": None,
                    "request_id": scope.get("state", {}).get("request_id"),
                }
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
