"""The shared model-list fetch behind the adapters' ``list_models``.

One implementation of the security-sensitive part of discovery: the URL
choice (``models_url`` when configured, ``{endpoint}/models`` otherwise),
the credential gate, the no-redirect fetch and the wire parse. Each remote
adapter contributes only its kind's headers and delegates here — a provider
kind grows its own headers, never its own copy of the gate.

The credential follows its exact origin — scheme AND host AND port, an
``httpx.URL`` comparison — and never crosses plain http for a remote
endpoint: a list served from another origin, a same-host ``http://…/models``
beside an ``https`` base included, is asked anonymously, and a keyless
endpoint carries no credential at all. Protocol headers ride regardless of
origin. A redirect is not followed — httpx keeps ``follow_redirects`` off —
so a 302 fails the discovery instead of a second request to a host the row
does not name: the key-withholding rule cannot see where a hop would land.
Every transport, status or parse failure becomes
:class:`~app.kernel.llm.contract.ModelDiscoveryError`, cause chained.
"""

from typing import Any, cast

import httpx

from app.kernel.llm.contract import ModelDiscoveryError
from app.kernel.vendor import needs_api_key

DISCOVERY_TIMEOUT = 30.0
"""The discovery request's whole-call timeout: one short ask, not a stream."""


def _same_origin(list_url: httpx.URL, endpoint_url: httpx.URL) -> bool:
    """Scheme, host and port all equal — the exact-origin comparison."""
    return (
        list_url.scheme == endpoint_url.scheme
        and list_url.host == endpoint_url.host
        and list_url.port == endpoint_url.port
    )


async def fetch_model_ids(
    *,
    endpoint: str,
    models_url: str | None,
    api_key: str,
    credential_headers: dict[str, str],
    protocol_headers: dict[str, str],
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """The model ids the endpoint's list URL offers, sorted and deduplicated.

    The request goes to ``models_url`` when it names one, ``{endpoint}/models``
    otherwise. ``credential_headers`` travel only when the list URL sits on
    the endpoint's exact origin, never over plain http for a remote endpoint,
    and only with a key at all; ``protocol_headers`` ride every request. A
    redirect is refused, not followed. Any transport, status or parse failure
    raises :class:`~app.kernel.llm.contract.ModelDiscoveryError` with the
    original exception chained — a list that cannot be parsed is not a list
    of models.
    """
    url = models_url or f"{endpoint}/models"
    list_url = httpx.URL(url)
    endpoint_url = httpx.URL(endpoint)
    send_key = (
        _same_origin(list_url, endpoint_url)
        and not (list_url.scheme == "http" and needs_api_key(endpoint))
        and bool(api_key)
    )
    headers: dict[str, str] = dict(protocol_headers)
    if send_key:
        headers.update(credential_headers)
    try:
        async with httpx.AsyncClient(timeout=DISCOVERY_TIMEOUT, transport=transport) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            payload: Any = response.json()
            data = cast("dict[str, Any]", payload)["data"]
            if not isinstance(data, list):
                # An empty dict would iterate to nothing and read as an empty
                # list — a silent success for a body that is off the wire's
                # shape. The wire's data member is a list, or there is no list.
                raise ValueError("the list body's data member is not a list")
            entries = cast("list[dict[str, Any]]", data)
            return sorted({str(entry["id"]) for entry in entries})
    except ModelDiscoveryError:
        raise
    except Exception as exc:
        raise ModelDiscoveryError("model discovery failed") from exc
