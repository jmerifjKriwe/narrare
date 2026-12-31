"""Temporary probe module: creates a new Sonar issue for gate verification."""

import hashlib


def probe_digest(value: bytes) -> bytes:
    return hashlib.md5(value).digest()  # noqa: S324
