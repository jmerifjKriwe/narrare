"""The plain-text projection: what word count, search, excerpts and AI
context read. Inline marks vanish; block markers vanish; breaks stay."""

from __future__ import annotations

from app.kernel.content.ast import Block, Break, Document, Emphasis, Inline, Link, Strong, Text


def _project_inlines(nodes: list[Inline]) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, Text):
            parts.append(node.value)
        elif isinstance(node, Break):
            parts.append("\n")
        elif isinstance(node, (Emphasis, Strong, Link)):
            parts.append(_project_inlines(node.children))
    return "".join(parts)


def _project_blocks(blocks: list[Block]) -> str:
    from app.kernel.content.ast import (
        Blockquote,
        Heading,
        ListBlock,
        Paragraph,
        ThematicBreak,
    )

    texts: list[str] = []
    for block in blocks:
        if isinstance(block, (Paragraph, Heading)):
            text = _project_inlines(block.children)
        elif isinstance(block, ThematicBreak):
            text = ""
        elif isinstance(block, Blockquote):
            text = _project_blocks(block.children)
        elif isinstance(block, ListBlock):
            text = "\n".join(_project_blocks(item) for item in block.items)
        else:
            text = ""
        if text.strip():
            texts.append(text)
    return "\n\n".join(texts)


def project_document(document: Document) -> str:
    return _project_blocks(document.children)
