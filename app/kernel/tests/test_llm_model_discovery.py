"""Model discovery through the adapters: the contract operation on real sockets.

The adapter tests run against the vendor stand-ins from
:mod:`app.kernel.testing.vendor` — real HTTP, the same discipline as the
stream tests. The helper tests pin the credential gate, the redirect refusal
and the parse against an ``httpx.MockTransport`` that records every request it
sees, so a withheld credential is proven by what went on the wire, not by a
mock's say-so.
"""

from collections.abc import Callable  # noqa: TC003

import httpx
import pytest

from app.kernel.llm.anthropic_messages import ANTHROPIC_VERSION, AnthropicMessagesProvider
from app.kernel.llm.contract import ModelDiscoveryError, NoEndpointError
from app.kernel.llm.discovery import fetch_model_ids
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.testing.vendor import (
    CHAT_MODELS,
    LIST_MODELS,
    MESSAGES_MODELS,
    chat_vendor,
    list_vendor,
    messages_vendor,
)


def _serving(
    seen: list[httpx.Request], body: bytes = b'{"data": [{"id": "vendor-mini"}]}'
) -> Callable[[httpx.Request], httpx.Response]:
    """A MockTransport handler that records each request and answers ``body``."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    return handler


async def test_openai_adapter_lists_models_from_the_default_path() -> None:
    """The default ask goes to ``{base_url}/models`` with the bearer credential.

    The list vendor answers every path with an unsorted catalog carrying one
    duplicate, so the ids coming back prove the parse's sort and dedupe — and
    the recorded path proves the conventional default was asked, with the key
    riding for a same-origin list from a keyless local endpoint.
    """
    with list_vendor() as vendor:
        provider = OpenAIChatProvider(
            base_url=vendor.base_url, model="vendor-mini", api_key="SECRET"
        )
        models = await provider.list_models()
        assert [entry["path"] for entry in vendor.received] == ["/models"]
        assert vendor.authorization == "Bearer SECRET"
    assert models == sorted(set(LIST_MODELS))


async def test_openai_adapter_asks_its_models_url_when_configured() -> None:
    """A configured ``models_url`` is asked exactly once; the default path never is.

    The chat vendor serves the list at a second path of the test's choosing:
    the one request that arrives there — and no request at ``/v1/models`` —
    is what pins the URL choice against the real wire.
    """
    with chat_vendor() as vendor:
        vendor.serve_models_at("/custom/models")
        provider = OpenAIChatProvider(
            base_url=vendor.base_url,
            model="vendor-mini",
            api_key="test-key",
            models_url=f"{vendor.origin}/custom/models",
        )
        models = await provider.list_models()
    assert [entry["path"] for entry in vendor.received] == ["/custom/models"]
    assert vendor.list_requests == 1
    assert models == sorted(set(CHAT_MODELS))


async def test_anthropic_adapter_lists_models_with_its_headers() -> None:
    """The Messages wire's own headers ride the list request; no bearer scheme.

    The stand-in refuses a list request that skips ``anthropic-version`` or
    ``x-api-key`` with a 401 — the same rule the real wire applies — so a
    successful list already proves both headers; the recorded request pins
    them, and the absent Authorization, by name.
    """
    with messages_vendor() as vendor:
        provider = AnthropicMessagesProvider(
            base_url=vendor.base_url, model="vendor-mini", api_key="test-key"
        )
        models = await provider.list_models()
        sent = vendor.last
    assert sent["path"] == "/v1/models"
    assert sent["headers"]["x-api-key"] == "test-key"
    assert sent["headers"]["anthropic-version"] == ANTHROPIC_VERSION
    assert "authorization" not in sent["headers"]
    assert models == sorted(set(MESSAGES_MODELS))


async def test_the_fake_provider_has_no_endpoint_to_list() -> None:
    """The fake raises the contract's no-endpoint refusal."""
    with pytest.raises(NoEndpointError):
        await FakeProvider().list_models()


async def test_fetch_withholds_the_credential_cross_origin() -> None:
    """A list on another host is asked anonymously, whatever its port shares."""
    seen: list[httpx.Request] = []
    models = await fetch_model_ids(
        endpoint="http://127.0.0.1:8000/v1",
        models_url="http://localhost:8000/v1/models",
        api_key="SECRET",
        credential_headers={"Authorization": "Bearer SECRET"},
        protocol_headers={},
        transport=httpx.MockTransport(_serving(seen)),
    )
    assert models == ["vendor-mini"]
    assert len(seen) == 1
    assert str(seen[0].url) == "http://localhost:8000/v1/models"
    assert "authorization" not in seen[0].headers


async def test_fetch_withholds_the_credential_on_a_different_port() -> None:
    """A list on the same host at another port is asked anonymously."""
    seen: list[httpx.Request] = []
    await fetch_model_ids(
        endpoint="http://127.0.0.1:8000/v1",
        models_url="http://127.0.0.1:9999/models",
        api_key="SECRET",
        credential_headers={"Authorization": "Bearer SECRET"},
        protocol_headers={},
        transport=httpx.MockTransport(_serving(seen)),
    )
    assert len(seen) == 1
    assert str(seen[0].url) == "http://127.0.0.1:9999/models"
    assert "authorization" not in seen[0].headers


async def test_fetch_withholds_the_credential_over_remote_http() -> None:
    """A remote plain-http endpoint never carries its credential, even same-origin."""
    seen: list[httpx.Request] = []
    await fetch_model_ids(
        endpoint="http://203.0.113.10/v1",
        models_url="http://203.0.113.10/models",
        api_key="SECRET",
        credential_headers={"Authorization": "Bearer SECRET"},
        protocol_headers={},
        transport=httpx.MockTransport(_serving(seen)),
    )
    assert len(seen) == 1
    assert "authorization" not in seen[0].headers


async def test_fetch_sends_the_protocol_header_cross_origin() -> None:
    """The wire's protocol header rides every request, beside a withheld credential."""
    seen: list[httpx.Request] = []
    await fetch_model_ids(
        endpoint="http://203.0.113.10/v1",
        models_url="http://203.0.113.10/models",
        api_key="SECRET",
        credential_headers={"x-api-key": "SECRET"},
        protocol_headers={"anthropic-version": ANTHROPIC_VERSION},
        transport=httpx.MockTransport(_serving(seen)),
    )
    assert len(seen) == 1
    assert seen[0].headers["anthropic-version"] == ANTHROPIC_VERSION
    assert "x-api-key" not in seen[0].headers


async def test_fetch_sends_no_credential_for_a_keyless_endpoint() -> None:
    """An empty key means no credential header, whatever headers were offered."""
    seen: list[httpx.Request] = []
    await fetch_model_ids(
        endpoint="http://127.0.0.1:8000/v1",
        models_url=None,
        api_key="",
        credential_headers={"Authorization": "Bearer whatever"},
        protocol_headers={},
        transport=httpx.MockTransport(_serving(seen)),
    )
    assert len(seen) == 1
    assert str(seen[0].url) == "http://127.0.0.1:8000/v1/models"
    assert "authorization" not in seen[0].headers


async def test_a_redirect_is_a_discovery_failure_not_a_follow() -> None:
    """A 302 fails the discovery; no second request leaves for the hop."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "https://elsewhere.example/v1/models"})

    with pytest.raises(ModelDiscoveryError):
        await fetch_model_ids(
            endpoint="http://127.0.0.1:8000/v1",
            models_url=None,
            api_key="SECRET",
            credential_headers={"Authorization": "Bearer SECRET"},
            protocol_headers={},
            transport=httpx.MockTransport(handler),
        )
    assert len(seen) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"{}",
        b'{"data": {}}',
        b'{"data": [{"name": "x"}]}',
    ],
    ids=["non-json", "no-data", "data-object", "entry-without-id"],
)
async def test_a_list_body_off_the_wire_shape_is_a_discovery_failure(body: bytes) -> None:
    """A body that is not the wire's shape fails the discovery, never partial ids."""
    seen: list[httpx.Request] = []
    with pytest.raises(ModelDiscoveryError):
        await fetch_model_ids(
            endpoint="http://127.0.0.1:8000/v1",
            models_url=None,
            api_key="SECRET",
            credential_headers={"Authorization": "Bearer SECRET"},
            protocol_headers={},
            transport=httpx.MockTransport(_serving(seen, body)),
        )
    assert len(seen) == 1


async def test_an_unreachable_endpoint_is_a_discovery_failure() -> None:
    """A transport failure becomes the typed discovery failure, cause dropped."""

    marker = "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(marker, request=request)

    with pytest.raises(ModelDiscoveryError) as raised:
        await fetch_model_ids(
            endpoint="http://127.0.0.1:8000/v1",
            models_url=None,
            api_key="SECRET",
            credential_headers={"Authorization": "Bearer SECRET"},
            protocol_headers={},
            transport=httpx.MockTransport(handler),
        )
    assert raised.value.__cause__ is None
    assert str(raised.value) == "model discovery failed"
    assert marker not in str(raised.value)
