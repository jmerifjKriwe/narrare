"""Refuse cross-origin writes and foreign hosts at the assembly boundary.

A browser sends ``Origin`` on every unsafe request; when that origin is not one
this deployment serves, the request is a CSRF attempt from another site. The
guard compares it with an explicit allowlist and answers one uniform 403 — no
configuration detail, no hint about what would pass.

``Host`` decides only negatively. A request whose Host hostname is not one
the deployment's allowed origins name is refused before anything else —
safe methods and Origin-less calls included — which is the DNS-rebinding
shape: a page served under an attacker's name and rebound to this process
would otherwise read it same-origin. A configured Host never widens the
Origin allowlist, and every forwarded header is ignored. A request without
``Origin`` (a CLI, a server-to-server call) stays allowed on a configured
Host, and safe methods need no Origin guard — but both still need the Host.
"""

from logging import getLogger
from typing import TYPE_CHECKING

from starlette.responses import JSONResponse

from app.kernel.configuration import hostnames_of, normalize_host_header, normalize_origin

if TYPE_CHECKING:
    from collections.abc import Collection

    from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
"""Methods that cannot change state, so a cross-origin call is not a CSRF."""

_REFUSAL_BODY = {"detail": "cross-origin request refused"}
"""The one response body every refusal carries."""


class OriginGuard:
    """ASGI middleware: a foreign ``Host``, or an unsafe method with a
    disallowed ``Origin``, is a 403 before any handler runs."""

    def __init__(
        self,
        app: ASGIApp,
        allowed_origins: Collection[str],
        allowed_hosts: Collection[str] | None = None,
    ) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)
        self.allowed_hosts = (
            frozenset(allowed_hosts)
            if allowed_hosts is not None
            else hostnames_of(self.allowed_origins)
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method", "")).upper()
        hosts = [value for name, value in scope.get("headers", []) if name.lower() == b"host"]
        if len(hosts) != 1:
            await self._refuse_host(scope, method, receive, send)
            return
        try:
            host = normalize_host_header(hosts[0].decode("latin-1"))
        except ValueError:
            await self._refuse_host(scope, method, receive, send)
            return
        if host not in self.allowed_hosts:
            await self._refuse_host(scope, method, receive, send)
            return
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

    @staticmethod
    async def _refuse_host(scope: Scope, method: str, receive: Receive, send: Send) -> None:
        # The Host value stays out of the log entirely: it is
        # caller-controlled, and which name was refused teaches an attacker
        # nothing the uniform body does not. Method and path ride, escaped
        # by ``%r`` exactly as in ``_refuse``.
        getLogger("narrare").warning(
            "host guard refused method=%r path=%r",
            method,
            scope.get("path", ""),
        )
        response = JSONResponse(_REFUSAL_BODY, status_code=403)
        await response(scope, receive, send)
