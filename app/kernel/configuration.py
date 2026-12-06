"""Startup validation, in one place, with one observable line.

Called once from the app's lifespan. The silent failure it refuses: a fallback
to a fake provider that looks like a configured one, or a real provider that is
half configured — that one would otherwise fail with the user's first prompt
instead. No AI configuration at all is valid: both boundaries report ``none``
and every AI surface says so. The fake providers serve only under the
development switch ``NARRE_ALLOW_FAKE=1``; an explicit ``fake`` without it is
refused at start by name. The vector width is not validated here because
nothing fixes it: the column accepts any width, and the corpus guard refuses a
model switch at the moment it happens.

The allowed-origins setting is validated here too: a malformed entry must stop
the process at startup, not turn every browser write into a 403 nobody can
explain. So are the model directory's two operator variables: a download
source that is not an ``http(s)://`` URL and a catalog path that does not
exist would otherwise surface only when the listing or a download reads them.
"""

from logging import getLogger
from os import environ
from pathlib import Path
from typing import TYPE_CHECKING

from httpx import URL, InvalidURL

from app.kernel.embeddings import get_embedding_provider_from_environment
from app.kernel.llm.resolution import environment_provider

if TYPE_CHECKING:
    from collections.abc import Mapping

DEFAULT_ALLOWED_ORIGINS: frozenset[str] = frozenset(
    {
        "http://127.0.0.1:3100",
        "http://localhost:3100",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }
)
"""The loopback origins a local dev or E2E stack serves, on both faces.

Port 3100 is Vite's dev server and 8000 the API, for both spellings of the
loopback address. They are always allowed: local use must need no configuration.
"""

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_MAX_PORT = 65535


def normalize_origin(value: str) -> str:
    """``scheme://host[:port]`` as one exact origin, or ``ValueError``.

    An origin names a scheme, a host and an optional port — nothing else. A
    trailing slash, path, query, fragment, userinfo and a non-HTTP scheme are
    refused rather than dropped: a configured value that is not an origin is a
    mistake, and a lenient reading would allow a different origin than the
    operator wrote. IPv6 hosts are re-bracketed because the URL parser hands
    them back bare. ``httpx.URL`` normalizes case and default ports; the port
    range is checked here because the URL parser accepts any integer.
    """
    origin = value.strip()
    if "?" in origin or "#" in origin:
        raise ValueError(f"query or fragment in {value!r}")
    if origin.endswith("/"):
        raise ValueError(f"path in {value!r}")
    try:
        url = URL(origin)
    except (InvalidURL, ValueError) as error:
        raise ValueError(f"not an origin: {value!r}") from error
    if url.scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"unsupported scheme in {value!r}")
    if not url.host:
        raise ValueError(f"missing host in {value!r}")
    if url.userinfo:
        raise ValueError(f"userinfo in {value!r}")
    # httpx reports an absent path as "/"; anything else is a real path.
    if url.path != "/":
        raise ValueError(f"path in {value!r}")
    if url.query or url.fragment:
        raise ValueError(f"query or fragment in {value!r}")
    port_number = url.port
    if port_number is not None and not 1 <= port_number <= _MAX_PORT:
        raise ValueError(f"invalid port in {value!r}")
    # An explicit default port and its absence are one origin. httpx already
    # drops it for a lowercase scheme, but keeps it when the input's scheme was
    # uppercase; normalizing here makes the two spellings one value.
    port = (
        f":{port_number}"
        if port_number is not None and port_number != _DEFAULT_PORTS[url.scheme]
        else ""
    )
    host = url.host.lower()
    host = f"[{host}]" if ":" in host else host
    return f"{url.scheme}://{host}{port}"


def allowed_origins(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """The loopback defaults plus ``NARRE_ALLOWED_ORIGINS``, normalized.

    The optional setting is a comma-separated list of exact origins; a missing
    or blank value adds nothing. Every entry must pass :func:`normalize_origin`
    or startup is refused by name.
    """
    source = environ if env is None else env
    configured: set[str] = set()
    for entry in source.get("NARRE_ALLOWED_ORIGINS", "").split(","):
        if not entry.strip():
            continue
        try:
            configured.add(normalize_origin(entry))
        except ValueError as error:
            raise RuntimeError(f"NARRE_ALLOWED_ORIGINS is invalid: {error}") from error
    return DEFAULT_ALLOWED_ORIGINS | configured


def fakes_allowed() -> bool:
    """Whether the development switch permits the fake providers.

    Only the exact value ``1`` counts, after stripping surrounding whitespace.
    ``true``, ``yes`` and ``0`` are refusals, not a silent admission: a user who
    types one into a field gets a named error instead of a fake answer.
    """
    return environ.get("NARRE_ALLOW_FAKE", "").strip() == "1"


def _validate_operator_variables() -> None:
    """The model directory's operator knobs refuse a malformed value by name.

    The download source must be an ``http(s)://`` URL and the catalog file
    must exist: both are read long after this call, where the same fault would
    surface as a download error or an empty listing instead of the named
    refusal an operator can act on.
    """
    source = environ.get("NARRE_EMBEDDING_MODEL_SOURCE", "").strip()
    if source:
        try:
            scheme = URL(source).scheme
        except InvalidURL, ValueError:
            scheme = ""
        if scheme not in _ALLOWED_SCHEMES:
            raise RuntimeError(
                f"NARRE_EMBEDDING_MODEL_SOURCE must be an http(s):// URL, not {source!r}"
            )
    catalog = environ.get("NARRE_EMBEDDING_CATALOG", "").strip()
    if catalog and not Path(catalog).is_file():
        raise RuntimeError(f"NARRE_EMBEDDING_CATALOG does not exist: {catalog!r}")


def validate_configuration() -> None:
    _validate_operator_variables()
    origins = allowed_origins()
    resolved = environment_provider()
    text = resolved.provider if resolved is not None else None
    embeddings = get_embedding_provider_from_environment()
    for boundary, provider in (("llm", text), ("embedding", embeddings)):
        if provider is None:
            continue
        problems = provider.configuration_problems()
        if problems:
            raise RuntimeError(
                f"{boundary}={provider.describe()} is not configured: {'; '.join(problems)}"
            )
    getLogger("narrare").info(
        "providers llm=%s embedding=%s",
        text.describe() if text is not None else "none",
        embeddings.describe() if embeddings is not None else "none",
    )
    getLogger("narrare").info("allowed origins %s", ", ".join(sorted(origins)))
