"""The content pipeline in one door: parse → profile filter → canonical text
and plain projection. Every consumer that reads canonical text calls this,
never a string of its own.
"""

from __future__ import annotations

from app.kernel.content.ast import Canonicalized, ProfileId
from app.kernel.content.normalize import normalize_document
from app.kernel.content.parse import parse_document
from app.kernel.content.project import project_document
from app.kernel.content.serialize import serialize_document
from app.kernel.content.whitespace import WHITESPACE

__all__ = [
    "WHITESPACE",
    "canonicalize",
    "normalize_document",
    "parse_document",
    "project_document",
    "project_text",
    "serialize_document",
]


def canonicalize(text: str, profile: ProfileId, name: str | None = None) -> Canonicalized:
    raw = parse_document(text)
    normalized = normalize_document(raw, profile, name)
    return Canonicalized(
        text=serialize_document(normalized.document, profile),
        document=normalized.document,
        plain=project_document(normalized.document),
        normalizations=normalized.normalizations,
    )


def project_text(text: str, profile: ProfileId, name: str | None = None) -> str:
    return canonicalize(text, profile, name).plain
