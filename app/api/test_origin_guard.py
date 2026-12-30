"""The origin guard refuses cross-origin writes before a handler sees them.

A foreign ``Origin`` on an unsafe method is the CSRF shape this guard closes:
the request is refused at the assembly boundary, so no route, dependency or
database session runs. Safe methods and requests without an ``Origin`` stay
untouched, but a ``Host`` outside the configured origins is refused
before either — safe methods and Origin-less calls included. A
configured Host never widens the Origin allowlist.
"""

import logging
from typing import TYPE_CHECKING

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.responses import JSONResponse

from app.api.origin_guard import OriginGuard
from app.kernel.configuration import DEFAULT_ALLOWED_ORIGINS

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.types import Message, Receive, Scope, Send

ALLOWED_ORIGINS = DEFAULT_ALLOWED_ORIGINS | {
    "https://narrare.example",
    "https://narrare.example:8443",
    "http://[::1]:3100",
}
REFUSAL = {"detail": "cross-origin request refused"}


class _Handler:
    """A stub ASGI app: the guard's decision is the only thing under test."""

    def __init__(self) -> None:
        self.reached = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.reached = True
        await JSONResponse({"reached": True})(scope, receive, send)


async def _call(method: str, headers: list[tuple[str, str]] | None = None) -> tuple[Response, bool]:
    handler = _Handler()
    guarded = OriginGuard(handler, ALLOWED_ORIGINS)
    transport = ASGITransport(app=guarded)
    async with AsyncClient(transport=transport, base_url="https://narrare.example") as client:
        response = await client.request(method, "/api/setup", headers=headers or [])
    return response, handler.reached


async def _call_raw(
    headers: list[tuple[bytes, bytes]], method: str = "GET"
) -> tuple[int, bool, bytes]:
    """One raw ASGI call: the guard sees exactly these headers, Host included."""
    handler = _Handler()
    guarded = OriginGuard(handler, ALLOWED_ORIGINS)
    scope: Scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": "/api/setup",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("narrare.example", 443),
    }
    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        messages.append(message)

    await guarded(scope, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")  # type: ignore[typeddict-item]
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")  # type: ignore[typeddict-item]
    return status, handler.reached, body


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "PROPFIND"])
async def test_an_unsafe_method_refuses_a_foreign_origin_before_the_handler(
    method: str,
) -> None:
    response, reached = await _call(method, [("Origin", "https://evil.example")])
    assert response.status_code == 403
    assert response.json() == REFUSAL
    assert reached is False


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "TRACE"])
async def test_a_safe_method_passes_a_foreign_origin(method: str) -> None:
    response, reached = await _call(method, [("Origin", "https://evil.example")])
    assert reached is True
    assert response.status_code == 200


async def test_a_same_origin_write_is_delegated() -> None:
    response, reached = await _call("POST", [("Origin", "https://narrare.example")])
    assert reached is True
    assert response.status_code == 200


async def test_a_write_without_an_origin_is_delegated() -> None:
    response, reached = await _call("POST")
    assert reached is True
    assert response.status_code == 200


@pytest.mark.parametrize("origin", sorted(DEFAULT_ALLOWED_ORIGINS))
async def test_every_default_loopback_origin_is_delegated(origin: str) -> None:
    response, reached = await _call("POST", [("Origin", origin)])
    assert reached is True
    assert response.status_code == 200


async def test_an_ipv6_origin_is_compared_in_its_bracketed_form() -> None:
    response, reached = await _call("POST", [("Origin", "http://[::1]:3100")])
    assert reached is True
    assert response.status_code == 200


async def test_a_configured_non_default_port_matches_after_normalization() -> None:
    response, reached = await _call("POST", [("Origin", "HTTPS://Narrare.Example:8443")])
    assert reached is True
    assert response.status_code == 200


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "not a url",
        "https://narrare.example/app",
        "https://narrare.example/",
        "https://narrare.example, https://narrare.example",
        "https://narrare.example:70000",
        "https://user:secret@narrare.example",
        "ftp://narrare.example",
        "http://::1:3100",
    ],
)
async def test_present_but_unacceptable_origins_are_refused(origin: str) -> None:
    response, reached = await _call("POST", [("Origin", origin)])
    assert response.status_code == 403
    assert response.json() == REFUSAL
    assert reached is False


async def test_duplicate_origin_headers_are_refused() -> None:
    response, reached = await _call(
        "POST",
        [
            ("Origin", "https://narrare.example"),
            ("Origin", "https://narrare.example"),
        ],
    )
    assert response.status_code == 403
    assert response.json() == REFUSAL
    assert reached is False


async def test_a_refusal_is_logged_with_the_untrusted_origin_repr(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="narrare"):
        response, reached = await _call("POST", [("Origin", "https://evil.example")])
    assert reached is False
    assert response.status_code == 403
    assert response.json() == REFUSAL
    assert "origin guard refused" in caplog.text
    # %r keeps the caller-controlled value quoted and escaped in the log.
    assert "origin=['https://evil.example']" in caplog.text


async def test_forwarded_headers_cannot_widen_trust() -> None:
    response, reached = await _call(
        "POST",
        [
            ("Origin", "https://evil.example"),
            ("Host", "narrare.example"),
            ("X-Forwarded-Host", "narrare.example"),
            ("Forwarded", "host=narrare.example;proto=https"),
            ("X-Forwarded-Proto", "https"),
        ],
    )
    assert response.status_code == 403
    assert response.json() == REFUSAL
    assert reached is False


async def test_forwarded_headers_cannot_narrow_an_allowed_request() -> None:
    """Forwarded headers are ignored in both directions.

    The real ``Host`` here is the transport's ``narrare.example`` — a real
    ``Host: evil.example`` is refused by the host tests above; the
    forwarded copies of it change nothing.
    """
    response, reached = await _call(
        "POST",
        [
            ("Origin", "https://narrare.example"),
            ("X-Forwarded-Host", "evil.example"),
            ("Forwarded", "host=evil.example;proto=http"),
            ("X-Forwarded-Proto", "http"),
        ],
    )
    assert reached is True
    assert response.status_code == 200


async def test_create_app_refuses_a_cross_origin_setup_write_before_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real assembly: the guard answers the invalid body, not the route.

    ``novel_title`` is empty, so a request that reached the route would be a
    422. The 403 proves the guard runs before validation and needs no database.
    """
    from app.api.main import create_app

    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://narrare.example") as client:
        refused = await client.post(
            "/api/setup",
            json={"novel_title": ""},
            headers={"Origin": "https://evil.example"},
        )
        validated = await client.post(
            "/api/setup",
            json={"novel_title": ""},
            headers={"Origin": "https://narrare.example"},
        )
    assert refused.status_code == 403
    assert refused.json() == REFUSAL
    assert validated.status_code == 422


async def test_a_missing_host_is_refused_before_the_handler() -> None:
    status, reached, body = await _call_raw([])
    assert status == 403
    assert reached is False
    assert b"cross-origin request refused" in body


async def test_duplicate_host_headers_are_refused() -> None:
    status, reached, _body = await _call_raw(
        [(b"host", b"narrare.example"), (b"host", b"narrare.example")]
    )
    assert status == 403
    assert reached is False


async def test_a_safe_method_still_refuses_a_non_configured_host() -> None:
    """The rebinding read shape: a GET from an unconfigured name never runs."""
    status, reached, _body = await _call_raw([(b"host", b"evil.example")], method="GET")
    assert status == 403
    assert reached is False


async def test_a_write_without_an_origin_still_refuses_a_non_configured_host() -> None:
    status, reached, _body = await _call_raw([(b"host", b"evil.example")], method="POST")
    assert status == 403
    assert reached is False


async def test_a_configured_host_with_any_port_is_delegated() -> None:
    status, reached, _body = await _call_raw([(b"host", b"narrare.example:8443")], method="POST")
    assert status == 200
    assert reached is True


async def test_a_configured_host_is_matched_case_insensitively_with_trailing_dot() -> None:
    status, reached, _body = await _call_raw([(b"host", b"NARRARE.EXAMPLE.:8443")], method="GET")
    assert status == 200
    assert reached is True


async def test_a_refused_host_never_reaches_the_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="narrare"):
        status, reached, _body = await _call_raw([(b"host", b"evil.example")], method="GET")
    assert status == 403
    assert reached is False
    assert "host guard refused" in caplog.text
    assert "evil.example" not in caplog.text


@pytest.mark.parametrize("host", ["[::1]:3100", "[::1]", "narrare.example", "localhost"])
async def test_configured_ipv6_and_portless_hosts_are_delegated(host: str) -> None:
    status, reached, _body = await _call_raw([(b"host", host.encode())], method="GET")
    assert status == 200
    assert reached is True


async def test_a_bare_ipv6_host_is_refused() -> None:
    status, reached, _body = await _call_raw([(b"host", b"::1")], method="GET")
    assert status == 403
    assert reached is False


async def test_create_app_refuses_a_get_with_a_non_configured_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The assembled app refuses the rebinding read shape end to end."""
    from app.api.main import create_app

    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://evil.example") as client:
        refused = await client.get("/api/health")
    async with AsyncClient(transport=transport, base_url="https://narrare.example") as client:
        validated = await client.get("/api/health")
    assert refused.status_code == 403
    assert refused.json() == REFUSAL
    assert validated.status_code == 200


async def test_create_app_refuses_ready_for_a_non_configured_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.main import create_app

    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://evil.example") as client:
        refused = await client.get("/api/ready")
    assert refused.status_code == 403
    assert refused.json() == REFUSAL


async def test_create_app_reaches_ready_on_a_configured_host_without_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.main import create_app

    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://narrare.example") as client:
        response = await client.get("/api/ready")
    assert response.status_code in {200, 503}
    assert response.json() == {"status": "ready" if response.status_code == 200 else "not ready"}


async def test_create_app_reaches_ready_from_the_loopback_probe_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.main import create_app

    monkeypatch.delenv("NARRE_ALLOWED_ORIGINS", raising=False)
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        response = await client.get("/api/ready")
    assert response.status_code in {200, 503}
    assert response.json() == {"status": "ready" if response.status_code == 200 else "not ready"}


SHELL = "<!doctype html><title>Narrare</title>"
ASSET = "console.log('narrare')"
RECOVERY = "reader"


def _static_dist(root: Path) -> Path:
    (root / "assets").mkdir(parents=True)
    (root / "recovery").mkdir()
    (root / "index.html").write_text(SHELL, encoding="utf-8")
    (root / "assets" / "app-abc123.js").write_text(ASSET, encoding="utf-8")
    (root / "recovery" / "index.html").write_text(RECOVERY, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("path", "served_body"),
    [
        ("/", SHELL),
        ("/assets/app-abc123.js", ASSET),
        ("/recovery/", RECOVERY),
    ],
)
async def test_create_app_refuses_static_surfaces_on_a_non_configured_host(
    path: str,
    served_body: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Host guard covers the built shell, its assets and the recovery page.

    The assembled app serves static files outside /api; a rebinding read must
    not reach them. The allowed-host control proves the same paths are served
    when the Host is configured, so the refusal is not vacuous.
    """
    from app.api.main import create_app

    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    app = create_app(dist=_static_dist(tmp_path))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://evil.example") as client:
        refused = await client.get(path)
    async with AsyncClient(transport=transport, base_url="https://narrare.example") as client:
        allowed = await client.get(path)
    assert refused.status_code == 403
    assert refused.json() == REFUSAL
    assert served_body not in refused.text
    assert allowed.status_code == 200
    assert allowed.text == served_body
