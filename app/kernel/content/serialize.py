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
    # ("text", value) / ("mark", inner, strong) / ("link", inner, url)
    parts: list[tuple[object, ...]] = []
    for node in nodes:
        if isinstance(node, Text):
            parts.append(("text", _escape_text(node.value)))
        elif isinstance(node, Break):
            parts.append(("text", "\\\n" if profile.surface == "entity" else "\n"))
        elif isinstance(node, Emphasis):
            parts.append(("mark", _serialize_inlines(node.children, profile), False))
        elif isinstance(node, Strong):
            parts.append(("mark", _serialize_inlines(node.children, profile), True))
        elif isinstance(node, Link):
            parts.append(("link", _serialize_inlines(node.children, profile), node.url))

    def first(part: tuple[object, ...] | None) -> str:
        if part is None:
            return ""
        if part[0] == "text":
            return str(part[1])[:1]
        if part[0] == "link":
            return "["
        return str(part[1])[:1]

    out = ""
    for index, part in enumerate(parts):
        if part[0] == "text":
            out += str(part[1])
        elif part[0] == "link":
            out += f"[{part[1]}]({part[2]})"
        else:
            inner = str(part[1])
            strong = bool(part[2])
            previous = out[-1:]
            following = first(parts[index + 1] if index + 1 < len(parts) else None)
            head = inner[:1]
            tail = inner[-1:]
            collides = "*" in {previous, head, tail, following}
            underscore_safe = not previous.isalnum() and not following.isalnum()
            if collides and underscore_safe:
                delimiter = "__" if strong else "_"
            else:
                delimiter = "**" if strong else "*"
            out += f"{delimiter}{inner}{delimiter}"
    return out


def _guard_line(line: str) -> str:
    marker = _MARKER.match(line)
    if marker is not None:
        indent = marker.group(1)
        body = line[len(indent) :]
        at = len(marker.group(3) or "")
        return f"{indent}{body[:at]}\\{body[at:]}"
    if _THEMATIC.match(line):
        return f"\\{line}"
    return line


def _guard_block_start(text: str) -> str:
    """Every line is guarded: a scene hard break starts a new line inside the
    same paragraph, and a heading, quote, list or rule marker there would
    otherwise reclassify on the next read."""
    return "\n".join(_guard_line(line) for line in text.split("\n"))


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
            # A first block that is not a paragraph (a nested list, a divider)
            # cannot share the marker's line: `- ---` reparses as a top-level
            # thematic break. Put the marker alone and indent the block.
            if not item or not isinstance(item[0], Paragraph):
                rendered.append(f"{prefix.rstrip()}\n{_indent(body, '    ')}")
                continue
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
