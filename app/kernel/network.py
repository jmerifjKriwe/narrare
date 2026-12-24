"""Where a model server may live: the private-host predicates, one home.

Both provision gates (the language-model's and the embedding endpoint's)
read the same locality rules: address literals are compared in
:mod:`ipaddress` against explicit RFC1918, loopback, link-local and
unique-local blocks, and names are matched against the homelab suffixes on
an exact suffix boundary. The strict sibling predicate — used only once a
key would ride the cleartext endpoint — trusts literals and exact local
names, never a suffix: a name's ending is not proof of where it resolves.
Family-specific gates and refusal sentences stay in their provision
modules — this module is only the predicates they share, so a future
private-range fix is made once.
"""

import ipaddress
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from collections.abc import Sequence

PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
"""The address blocks a model server in the user's own network lives in."""

PRIVATE_NAME_SUFFIXES = (".lan", ".local", ".internal", ".home.arpa")
"""The name endings a homelab DNS uses; matched on a label boundary, folded."""

STRICT_LOCAL_NAMES = ("localhost", "host.docker.internal")
"""The exact names the strict predicate trusts beside private literals."""


def _private_ip_literal(name: str) -> bool | None:
    """Whether ``name`` is a private IP literal, or ``None`` when it is no literal.

    An IPv4-mapped IPv6 literal (``::ffff:192.168.1.1``) is unwrapped before
    the block comparison, so the homelab form is not "public".
    """
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(
        address.version == network.version and address in network for network in PRIVATE_NETWORKS
    )


_DEFAULT_PORTS = {"http": 80, "https": 443}


def endpoint_origin(url: str) -> str:
    """Normalized scheme, host and effective port; path and default port do not count."""
    parsed = httpx.URL(url.strip())
    scheme = parsed.scheme.lower()
    if not parsed.host:
        raise ValueError(f"endpoint has no host: {url!r}")
    host = parsed.host.lower().rstrip(".")
    host = f"[{host}]" if ":" in host else host
    port = parsed.port
    if port == _DEFAULT_PORTS.get(scheme):
        port = None
    return f"{scheme}://{host}{f':{port}' if port is not None else ''}"


def is_private_endpoint(host: str | None) -> bool:
    """Whether ``host`` is a private target the cleartext rule spares.

    The check deliberately never resolves a name: a validator must not gain
    a network side effect (and its latency) in the request path, and a name
    is private by the suffix its owner chose, not by what it resolves to
    today.
    """
    if not host:
        return False
    name = host.rstrip(".").lower()
    literal = _private_ip_literal(name)
    if literal is not None:
        return literal
    suffixes: Sequence[str] = PRIVATE_NAME_SUFFIXES
    return any(name == suffix[1:] or name.endswith(suffix) for suffix in suffixes)


def is_strict_private_endpoint(host: str | None) -> bool:
    """Whether ``host`` is private enough to carry a key over cleartext.

    The key-bearing sibling of :func:`is_private_endpoint`: only a private
    or loopback IP literal and the exact local names count. A homelab suffix
    (``.lan``, ``.internal``, …) never qualifies here — a public host can
    wear such an ending, and the check never resolves a name to look behind
    it. Keyless calls keep the suffix-inclusive predicate; this one is for
    the moment a credential would cross the wire.
    """
    if not host:
        return False
    name = host.rstrip(".").lower()
    literal = _private_ip_literal(name)
    if literal is not None:
        return literal
    return name in STRICT_LOCAL_NAMES
