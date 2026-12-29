"""Loopback-only target checks shared by the evaluation transports."""

from __future__ import annotations

import socket
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Generator

LOOPBACK_ADDRESSES = ("127.0.0.1", "::1")
LOOPBACK = (*LOOPBACK_ADDRESSES, "localhost")
_replay_port: ContextVar[int | None] = ContextVar("replay_port", default=None)


def checked_target(base_url: object, model: object) -> tuple[str, int]:
    if not isinstance(base_url, str) or not isinstance(model, str):
        raise ValueError("missing_target")
    if not base_url.strip() or not model.strip():
        raise ValueError("missing_target")
    try:
        parts = urlsplit(base_url)
        host = parts.hostname
        if (
            parts.scheme not in ("http", "https")
            or host not in LOOPBACK
            or parts.username is not None
            or parts.port == 0
            or "\\" in base_url
            or "?" in base_url
            or "#" in base_url
            or any(ord(char) <= 32 or ord(char) == 127 for char in base_url)
        ):
            raise ValueError
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if host == "localhost":
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            if not addresses or any(row[4][0] not in LOOPBACK_ADDRESSES for row in addresses):
                raise ValueError
    except OSError, ValueError:
        raise ValueError("invalid_target") from None
    return base_url.rstrip("/"), port


def check_socket(event: str, args: tuple[object, ...], ports: set[int]) -> None:
    if event in ("socket.getaddrinfo", "socket.gethostbyname") and args[0] not in LOOPBACK:
        raise OSError("non_loopback_dns")
    if event == "socket.connect":
        raw_address = args[1]
        address = cast("tuple[object, ...]", raw_address) if isinstance(raw_address, tuple) else ()
        if len(address) < 2 or address[0] not in LOOPBACK_ADDRESSES or address[1] not in ports:
            raise OSError("non_loopback_connection")


def _check_replay_socket(event: str, args: tuple[object, ...]) -> None:
    if (port := _replay_port.get()) is not None:
        check_socket(event, args, {port})


# Actual connect is checked even if name resolution changes after preflight.
sys.addaudithook(_check_replay_socket)


@contextmanager
def replay_boundary(port: int) -> Generator[None]:
    token = _replay_port.set(port)
    try:
        yield
    finally:
        _replay_port.reset(token)
