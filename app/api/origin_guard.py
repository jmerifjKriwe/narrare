"""Refuse cross-origin writes at the assembly boundary.

A browser sends ``Origin`` on every unsafe request; when that origin is not one
this deployment serves, the request is a CSRF attempt from another site. The
guard compares it with an explicit allowlist and answers one uniform 403 — no
configuration detail, no hint about what would pass.

Only the ``Origin`` header decides. ``Host`` and every forwarded header are
caller-controlled at some hop, so they cannot widen or narrow the trust; a
request without ``Origin`` (a CLI, a server-to-server call) stays allowed, and
safe methods never need a guard.
"""

from logging import getLogger
from typing import TYPE_CHECKING

from starlette.responses import JSONResponse

from app.kernel.configuration import normalize_origin

if TYPE_CHECKING:
    from collections.abc import Collection

    from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
"""Methods that cannot change state, so a cross-origin call is not a CSRF."""

_REFUSAL_BODY = {"detail": "cross-origin request refused"}
"""The one response body every refusal carries."""


class OriginGuard:
    """ASGI middleware: an unsafe method with a disallowed ``Origin`` is a 403."""

    def __init__(self, app: ASGIApp, allowed_origins: Collection[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method", "")).upper()
        if method in SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        origins = [value for name, value in scope.get("headers", []) if name.lower() == b"origin"]
        if not origins:
            await self.app(scope, receive, send)
            return
        if len(origins) > 1:
            await self._refuse(scope, method, origins, receive, send)
            return
        try:
            origin = normalize_origin(origins[0].decode("latin-1"))
        except UnicodeDecodeError, ValueError:
            await self._refuse(scope, method, origins, receive, send)
            return
        if origin not in self.allowed_origins:
            await self._refuse(scope, method, origins, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _refuse(
        scope: Scope,
        method: str,
        origins: list[bytes],
        receive: Receive,
        send: Send,
    ) -> None:
        # The values are caller-controlled: %r on the decoded list escapes
        # newlines and control characters, so a crafted Origin cannot forge a
        # log line. The response stays the fixed body; only the server log
        # learns which origin was refused.
        getLogger("narrare").warning(
            "origin guard refused method=%r path=%r origin=%r",
            method,
            scope.get("path", ""),
            [value.decode("latin-1") for value in origins],
        )
        response = JSONResponse(_REFUSAL_BODY, status_code=403)
        await response(scope, receive, send)
