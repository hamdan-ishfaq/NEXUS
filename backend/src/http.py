"""
HTTP basics for every request: request ID, one structured log line (no bodies,
no query strings), security headers, a body size limit and one error shape:
{"detail": "<message>", "request_id": "<id>"}
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

request_log = logging.getLogger("nexus.request")
if not request_log.handlers:
    request_log.propagate = False  # its lines are JSON already
    request_log.addHandler(logging.StreamHandler())
    request_log.setLevel(logging.INFO)

MAX_BODY = 1024 * 1024                  # 1 MB for normal requests
MAX_UPLOAD = 11 * 1024 * 1024           # PDF upload (10 MB file) and inbound email
_LARGE_PREFIXES = ("/api/documents/upload", "/webhook/sendgrid/", "/webhook/mailgun/")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_SHARE_TOKEN = re.compile(r"(/api/share/(?:view|revoke)/)[^/?\s]+")


class HideShareTokens(logging.Filter):
    """Uvicorn's access log prints the path; a share token in it is a working link."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _SHARE_TOKEN.sub(r"\1[token]", a) if isinstance(a, str) else a
                for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(HideShareTokens())


def _error(request: Request, status: int, detail: str, headers=None) -> JSONResponse:
    return JSONResponse(
        {"detail": detail, "request_id": request.scope.get("request_id", "")},
        status_code=status, headers=headers,
    )


async def http_error_handler(request: Request, exc: StarletteHTTPException):
    return _error(request, exc.status_code, str(exc.detail), exc.headers)


async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Name the fields only. The default response echoes the submitted values.
    fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
    return _error(request, 422, "Invalid request: " + ", ".join(fields))


class RequestMiddleware:
    """Plain ASGI middleware, so that streaming responses are not buffered."""

    def __init__(self, app, hsts: bool = False):
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.monotonic()
        headers = dict(scope["headers"])
        incoming = headers.get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        scope["request_id"] = request_id
        status = 500
        response_started = False

        async def send_wrapped(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                message["headers"] = list(message.get("headers", [])) + self._headers(
                    scope["path"], request_id
                )
            await send(message)

        async def fail(code: int, detail: str):
            response = JSONResponse({"detail": detail, "request_id": request_id}, code)
            await response(scope, receive, send_wrapped)

        try:
            limit = MAX_UPLOAD if scope["path"].startswith(_LARGE_PREFIXES) else MAX_BODY
            body = await self._read_body(headers, receive, limit)
            if body is None:
                await fail(413, "Request body too large")
                return

            sent_body = False

            async def replay():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            await self.app(scope, replay, send_wrapped)
        except Exception:
            request_log.exception("unhandled error request_id=%s", request_id)
            if response_started:
                raise
            await fail(500, "Internal server error")
        finally:
            route = scope.get("route")
            request_log.info(json.dumps({
                "request_id": request_id,
                "method": scope["method"],
                # The route pattern keeps IDs and share tokens out of the log.
                "route": getattr(route, "path", "unmatched"),
                "status": status,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }))

    @staticmethod
    async def _read_body(headers, receive, limit: int) -> bytes | None:
        """Read the whole body, or return None when it is larger than the limit."""
        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return None
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                return None
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        return b"".join(chunks)

    def _headers(self, path: str, request_id: str) -> list[tuple[bytes, bytes]]:
        result = [
            (b"x-request-id", request_id.encode()),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
        ]
        if path not in ("/docs", "/redoc"):  # those pages load scripts from a CDN
            result.append((b"content-security-policy",
                           b"default-src 'none'; frame-ancestors 'none'"))
        if path.startswith(("/api/", "/auth/")) and not path.startswith("/api/stream/"):
            result.append((b"cache-control", b"no-store"))
        if self.hsts:
            result.append((b"strict-transport-security", b"max-age=31536000"))
        return result
