"""ASGI middleware."""

import json
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings
from app.services.canvas import MAX_SCENE_BYTES

# Room for multipart boundaries and the other form fields around a maximum-size file.
_OVERHEAD = 1024 * 1024
# the only routes that take more than an ordinary body; matched whole, so no look-alike gets it
_UPLOAD = re.compile(r"/api/files/(upload|[^/]+/versions)")
_SCENE = re.compile(r"/api/files/[^/]+/scene")


def body_limit(method: str, path: str) -> tuple[int, str]:
    """(the most bytes this request may send, what to say when it sends more)."""
    settings = get_settings()
    if method == "POST" and _UPLOAD.fullmatch(path):
        mb = settings.max_upload_bytes // (1024 * 1024)
        return settings.max_upload_bytes + _OVERHEAD, f"File is too large (limit {mb} MB)"
    if method == "PUT" and _SCENE.fullmatch(path):
        # a little over the scene limit, so that the route itself answers for a near miss
        return MAX_SCENE_BYTES + 64 * 1024, "Canvas is too large"
    return settings.max_json_body_bytes, "Request is too large"


class _BodyTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Reject request bodies larger than the route's limit before they are buffered.

    FastAPI spools a multipart body to disk before the endpoint runs, so the limit has to be
    enforced here: by Content-Length when present, and by counting bytes as they arrive.
    The exact per-file limit is checked again in `services/storage.py`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit, message = body_limit(scope["method"], scope["path"])
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await self._discard(receive, cap=4 * limit)
            await self._reject(send, message)
            return

        received = 0
        started = exceeded = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            event = await receive()
            if event["type"] == "http.request":
                received += len(event.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge
            return event

        async def tracking_send(event: Message) -> None:
            nonlocal started
            # FastAPI turns the error above into its own 400 "error parsing the body": drop
            # that reply, and send the 413 below instead
            if exceeded and not started:
                return
            started = started or event["type"] == "http.response.start"
            await send(event)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            pass
        if exceeded and not started:
            await self._reject(send, message)

    @staticmethod
    async def _discard(receive: Receive, cap: int) -> None:
        """Read and drop the body (nothing is stored) so a proxy in front can still deliver
        the 413 instead of reporting a broken connection. Gives up after `cap` bytes."""
        dropped = 0
        while dropped <= cap:
            message = await receive()
            if message["type"] != "http.request":
                return
            dropped += len(message.get("body", b""))
            if not message.get("more_body"):
                return

    @staticmethod
    async def _reject(send: Send, message: str) -> None:
        body = json.dumps({"detail": message}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
