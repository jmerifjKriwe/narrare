"""Profile filtering and deterministic degradation.

Every unsupported construct becomes a documented text fallback and one
``Normalization`` entry; nothing is silently dropped. The entity profile
additionally drops a leading H1 whose text equals the entity's name, because
the dossier header already carries that name.
"""

from __future__ import annotations

from app.kernel.content.ast import (
    Block,
    Blockquote,
    Break,
    Code,
    CodeBlock,
    Document,
    Emphasis,
    Heading,
    HtmlBlock,
    Image,
    Inline,
    Link,
    ListBlock,
    Normalization,
    Normalized,
    Paragraph,
    ProfileId,
    Strong,
    Text,
    ThematicBreak,
)
from app.kernel.content.profiles import PROFILES, Profile, safe_link_url


def _inline_text(nodes: list[Inline]) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, Text):
            parts.append(node.value)
        elif isinstance(node, Break):
            parts.append("\n")
        elif isinstance(node, (Emphasis, Strong, Link)):
            parts.append(_inline_text(node.children))
    return "".join(parts)


def _trim_breaks(nodes: list[Inline]) -> list[Inline]:
    start = 0
    end = len(nodes)
    while start < end and isinstance(nodes[start], Break):
        start += 1
    while end > start and isinstance(nodes[end - 1], Break):
        end -= 1
    return nodes[start:end]


def _clean(nodes: list[Inline]) -> list[Inline]:
    out: list[Inline] = []
    for node in nodes:
        if isinstance(node, Text):
            if node.value == "":
                continue
            previous = out[-1] if out else None
            if isinstance(previous, Text):
                previous.value += node.value
            else:
                out.append(Text(node.value))
        elif isinstance(node, Break):
            if out and isinstance(out[-1], Text):
                out[-1] = Text(out[-1].value.rstrip(" \t"))
            out.append(node)
        elif isinstance(node, Emphasis):
            children = _trim_breaks(_clean(node.children))
            previous = out[-1] if out else None
            if isinstance(previous, Emphasis):
                previous.children = _clean([*previous.children, *children])
            else:
                out.append(Emphasis(children))
        elif isinstance(node, Strong):
            children = _trim_breaks(_clean(node.children))
            previous = out[-1] if out else None
            if isinstance(previous, Strong):
                previous.children = _clean([*previous.children, *children])
            else:
                out.append(Strong(children))
        elif isinstance(node, Link):
            out.append(Link(node.url, _clean(node.children)))
        # The parser's raw-only inline types never reach a normalized list.
    return out


def _text_inlines(value: str, profile: Profile) -> list[Inline]:
    if profile.surface == "entity":
        return [Text(value.replace("\n", " "))] if "\n" in value else [Text(value)]
    parts = value.split("\n")
    out: list[Inline] = []
    for index, part in enumerate(parts):
        if index > 0:
            out.append(Break())
        if part != "":
            out.append(Text(part))
    return out


def _normalize_inline(
    node: Inline, profile: Profile, normalizations: list[Normalization]
) -> list[Inline]:
    if isinstance(node, Text):
        return _text_inlines(node.value, profile)
    if isinstance(node, Break):
        return [Break()]
    if isinstance(node, Emphasis):
        children = _normalize_inlines(node.children, profile, normalizations)
        if not profile.emphasis:
            normalizations.append(Normalization(profile.surface, "emphasis", "text"))
            return children
        return [Emphasis(children)]
    if isinstance(node, Strong):
        children = _normalize_inlines(node.children, profile, normalizations)
        if not profile.strong:
            normalizations.append(Normalization(profile.surface, "strong", "text"))
            return children
        return [Strong(children)]
    if isinstance(node, Link):
        children = _normalize_inlines(node.children, profile, normalizations)
        if profile.links and safe_link_url(node.url):
            return [Link(node.url.strip(), children)]
        normalizations.append(Normalization(profile.surface, "link", "link_text"))
        return children
    if isinstance(node, Code):
        normalizations.append(Normalization(profile.surface, "code", "text"))
        return [] if node.value == "" else _text_inlines(node.value, profile)
    if isinstance(node, Image):
        normalizations.append(Normalization(profile.surface, "image", "alt_text"))
        return [] if node.alt == "" else _text_inlines(node.alt, profile)
    normalizations.append(Normalization(profile.surface, "raw_html", "text"))
    return [] if node.value == "" else _text_inlines(node.value, profile)


def _normalize_inlines(
    nodes: list[Inline], profile: Profile, normalizations: list[Normalization]
) -> list[Inline]:
    return _clean(
        [item for node in nodes for item in _normalize_inline(node, profile, normalizations)]
    )


def _normalize_blocks(
    blocks: list[Block], profile: Profile, normalizations: list[Normalization]
) -> list[Block]:
    out: list[Block] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            children = _trim_breaks(_normalize_inlines(block.children, profile, normalizations))
            if _inline_text(children).strip():
                out.append(Paragraph(children))
        elif isinstance(block, Heading):
            children = _normalize_inlines(block.children, profile, normalizations)
            if not _inline_text(children).strip():
                continue
            if profile.headings:
                out.append(Heading(max(1, min(6, block.level)), children))
            else:
                normalizations.append(Normalization(profile.surface, "heading", "paragraph"))
                out.append(Paragraph(children))
        elif isinstance(block, ThematicBreak):
            if profile.thematic_breaks:
                out.append(ThematicBreak())
        elif isinstance(block, Blockquote):
            inner = _normalize_blocks(block.children, profile, normalizations)
            if profile.blockquotes:
                if inner:
                    out.append(Blockquote(inner))
            else:
                normalizations.append(Normalization(profile.surface, "blockquote", "paragraph"))
                out.extend(inner)
        elif isinstance(block, ListBlock):
            items = [
                item
                for item in (
                    _normalize_blocks(entry, profile, normalizations) for entry in block.items
                )
                if item
            ]
            if profile.lists:
                if items:
                    out.append(ListBlock(block.ordered, block.start, items))
            else:
                normalizations.append(Normalization(profile.surface, "list", "paragraph"))
                for item in items:
                    out.extend(item)
        elif isinstance(block, CodeBlock):
            normalizations.append(Normalization(profile.surface, "code_block", "text"))
            collapsed = " ".join(part for part in block.value.split() if part)
            if collapsed:
                out.append(Paragraph(_text_inlines(collapsed, profile)))
        elif isinstance(block, HtmlBlock):
            normalizations.append(Normalization(profile.surface, "raw_html", "text"))
            if block.value.strip():
                out.append(Paragraph(_text_inlines(block.value, profile)))
        # Drop is parser-only metadata and reaches no normalized tree.
    return out


def _drop_duplicate_title(
    document: Document, name: str, normalizations: list[Normalization]
) -> None:
    if not document.children:
        return
    first = document.children[0]
    if not isinstance(first, Heading) or first.level != 1:
        return
    if _inline_text(first.children).strip().casefold() != name.strip().casefold():
        return
    document.children.pop(0)
    normalizations.append(Normalization("entity", "heading", "dropped"))


def normalize_document(
    document: Document, profile_id: ProfileId, name: str | None = None
) -> Normalized:
    profile = PROFILES[profile_id]
    normalizations: list[Normalization] = []
    children = _normalize_blocks(document.children, profile, normalizations)
    normalized = Document(children)
    if profile.surface == "entity" and name is not None and name.strip():
        _drop_duplicate_title(normalized, name, normalizations)
    return Normalized(normalized, normalizations)
