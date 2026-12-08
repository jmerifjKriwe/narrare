"""Where a model server may live: the private-host predicate, one home.

Both provision gates (the language-model's and the embedding endpoint's)
read the same locality rule: address literals are compared in
:mod:`ipaddress` against explicit RFC1918, loopback, link-local and
unique-local blocks, and names are matched against the homelab suffixes on
an exact suffix boundary. Family-specific gates and refusal sentences stay
in their provision modules — this module is only the predicate they share,
so a future private-range fix is made once.
"""

import ipaddress
from typing import TYPE_CHECKING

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


def is_private_endpoint(host: str | None) -> bool:
    """Whether ``host`` is a private target the cleartext rule spares.

    The check deliberately never resolves a name: a validator must not gain
    a network side effect (and its latency) in the request path, and a name
    is private by the suffix its owner chose, not by what it resolves to
    today. An IPv4-mapped IPv6 literal (``::ffff:192.168.1.1``) is unwrapped
    before the block comparison, so the homelab form is not "public".
    """
    if not host:
        return False
    name = host.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        suffixes: Sequence[str] = PRIVATE_NAME_SUFFIXES
        return any(name == suffix[1:] or name.endswith(suffix) for suffix in suffixes)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(
        address.version == network.version and address in network for network in PRIVATE_NETWORKS
    )
