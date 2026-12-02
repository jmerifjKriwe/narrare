"""Deterministic canonical-text serializer.

The same AST must produce the same bytes every time. Paragraphs are
separated by one blank line, a single newline is a scene hard break, entity
hard breaks use the backslash form (no trailing spaces), lists are tight and
indent nested blocks by four spaces, and literal text that would be read as
syntax is escaped. The escape set is pinned by the shared corpus.
"""

from __future__ import annotations

import re

from app.kernel.content.ast import (
    Block,
    Blockquote,
    Break,
    Document,
    Emphasis,
    Heading,
    Inline,
    Link,
    ListBlock,
    Paragraph,
    ProfileId,
    Strong,
    Text,
    ThematicBreak,
)
from app.kernel.content.profiles import PROFILES, Profile

_ESCAPE = str.maketrans(
    {
        "\\": "\\\\",
        "*": "\\*",
        "_": "\\_",
        "`": "\\`",
        "[": "\\[",
        "]": "\\]",
        "<": "\\<",
    }
)
_MARKER = re.compile(
    r"^([ \t]*)(#{1,6}(?=[ \t]|$)|>|[-+](?=[ \t]|$)|([0-9]{1,9})([.)])(?=[ \t]|$))"
)
_THEMATIC = re.compile(r"^[ \t]*(-{3,}|_{3,})[ \t]*$")


def _escape_text(value: str) -> str:
    return value.translate(_ESCAPE)


def _serialize_inlines(nodes: list[Inline], profile: Profile) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, Text):
            parts.append(_escape_text(node.value))
        elif isinstance(node, Break):
            parts.append("\\\n" if profile.surface == "entity" else "\n")
        elif isinstance(node, Emphasis):
            parts.append(f"*{_serialize_inlines(node.children, profile)}*")
        elif isinstance(node, Strong):
            parts.append(f"**{_serialize_inlines(node.children, profile)}**")
        elif isinstance(node, Link):
            parts.append(f"[{_serialize_inlines(node.children, profile)}]({node.url})")
    return "".join(parts)


def _guard_block_start(text: str) -> str:
    newline = text.find("\n")
    first = text if newline == -1 else text[:newline]
    rest = "" if newline == -1 else text[newline:]
    marker = _MARKER.match(first)
    if marker is not None:
        indent = marker.group(1)
        body = first[len(indent) :]
        at = len(marker.group(3) or "")
        return f"{indent}{body[:at]}\\{body[at:]}{rest}"
    if _THEMATIC.match(first):
        return f"\\{first}{rest}"
    return text


def _indent(text: str, indent: str) -> str:
    return "\n".join("" if line == "" else f"{indent}{line}" for line in text.split("\n"))


def _serialize_block(block: Block, profile: Profile) -> str:
    if isinstance(block, Paragraph):
        return _guard_block_start(_serialize_inlines(block.children, profile))
    if isinstance(block, Heading):
        return f"{'#' * block.level} {_serialize_inlines(block.children, profile)}"
    if isinstance(block, ThematicBreak):
        return "---"
    if isinstance(block, Blockquote):
        inner = "\n\n".join(_serialize_block(child, profile) for child in block.children)
        return "\n".join(">" if line == "" else f"> {line}" for line in inner.split("\n"))
    if isinstance(block, ListBlock):
        rendered: list[str] = []
        for index, item in enumerate(block.items):
            prefix = f"{block.start + index}. " if block.ordered else "- "
            body = "\n\n".join(_serialize_block(child, profile) for child in item)
            lines = body.split("\n")
            rendered.append(
                "\n".join(
                    f"{prefix}{line}"
                    if line_index == 0
                    else ("" if line == "" else _indent(line, "    "))
                    for line_index, line in enumerate(lines)
                )
            )
        return "\n".join(rendered)
    return ""


def serialize_document(document: Document, profile_id: ProfileId) -> str:
    profile = PROFILES[profile_id]
    blocks: list[str] = []
    for block in document.children:
        rendered = "\n".join(
            line.rstrip(" \t") for line in _serialize_block(block, profile).split("\n")
        )
        if rendered:
            blocks.append(rendered)
    return "\n\n".join(blocks)
