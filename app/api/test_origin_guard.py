"""The origin guard refuses cross-origin writes before a handler sees them.

A foreign ``Origin`` on an unsafe method is the CSRF shape this guard closes:
the request is refused at the assembly boundary, so no route, dependency or
database session runs. Safe methods and requests without an ``Origin`` stay
untouched, and no ``Host`` or forwarded header can change the decision.
"""

import logging
from typing import TYPE_CHECKING

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.responses import JSONResponse

from app.api.origin_guard import OriginGuard
from app.kernel.configuration import DEFAULT_ALLOWED_ORIGINS

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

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


async def test_forwarded_headers_cannot_narrow_the_allowlist() -> None:
    response, reached = await _call(
        "POST",
        [
            ("Origin", "https://narrare.example"),
            ("Host", "evil.example"),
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
