"""ebooklib's re-read of EPUB bytes, one helper for every suite that opens
the writer's book back (the kernel writer tests, the API tests, the E2E
legs): ebooklib's reader names its first parameter nowhere (reader.py:485),
so the one cast alias lives here, beside the other shared test harnesses —
not once per file.
"""

from __future__ import annotations

import io
from typing import Any, cast

from ebooklib import epub

_READ_EPUB = cast("Any", epub.read_epub)  # pyright: ignore[reportUnknownMemberType]
"""ebooklib's reader, as Any: no stubs, one alias, every suite's convention."""


def read_book(data: bytes) -> Any:
    """The writer's bytes reopened with ebooklib — the reader independent of
    the writer, the parsed structure the contract reads."""
    return _READ_EPUB(io.BytesIO(data))
