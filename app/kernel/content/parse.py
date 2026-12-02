"""Canonical text → the raw typed AST. One CommonMark parse, no profile yet."""

from __future__ import annotations

from typing import TYPE_CHECKING

from markdown_it import MarkdownIt

from app.kernel.content.ast import (
    Block,
    Blockquote,
    Break,
    Code,
    CodeBlock,
    Document,
    Drop,
    Emphasis,
    Heading,
    Html,
    HtmlBlock,
    Image,
    Inline,
    Link,
    ListBlock,
    Paragraph,
    Strong,
    Text,
    ThematicBreak,
)

if TYPE_CHECKING:
    from markdown_it.token import Token

# Parse every CommonMark link, including schemes a browser would refuse: the
# profile filter is the security boundary (safe_link_url), and parity with the
# TypeScript parser requires the same tree for the same bytes.
_MD = MarkdownIt("commonmark")
_MD.validateLink = lambda _url: True  # type: ignore[method-assign]


def _attr(token: Token, name: str) -> str | None:
    """A token attribute as text: markdown-it stores `start` as an int."""
    value = token.attrGet(name)
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    return None


def _parse_inline_tokens(tokens: list[Token]) -> list[Inline]:
    out: list[Inline] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type == "text":
            out.append(Text(token.content))
            index += 1
        elif token.type == "softbreak":
            out.append(Text("\n"))
            index += 1
        elif token.type == "hardbreak":
            out.append(Break())
            index += 1
        elif token.type == "code_inline":
            out.append(Code(token.content))
            index += 1
        elif token.type == "html_inline":
            out.append(Html(token.content))
            index += 1
        elif token.type == "image":
            children = token.children or []
            out.append(
                Image("".join(child.content for child in children), _attr(token, "src") or "")
            )
            index += 1
        elif token.type in {"em_open", "strong_open", "link_open"}:
            close = {
                "em_open": "em_close",
                "strong_open": "strong_close",
                "link_open": "link_close",
            }[token.type]
            depth = 1
            end = index + 1
            while end < len(tokens):
                if tokens[end].type == token.type:
                    depth += 1
                elif tokens[end].type == close:
                    depth -= 1
                    if depth == 0:
                        break
                end += 1
            inner = _parse_inline_tokens(tokens[index + 1 : end])
            if token.type == "em_open":
                out.append(Emphasis(inner))
            elif token.type == "strong_open":
                out.append(Strong(inner))
            else:
                out.append(Link(_attr(token, "href") or "", inner))
            index = end + 1
        else:
            index += 1
    return out


class _Walker:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.index = 0

    def _inline(self) -> Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def parse_blocks(self, stop: str | None = None) -> list[Block]:
        blocks: list[Block] = []
        while self.index < len(self.tokens):
            token = self.tokens[self.index]
            if stop is not None and token.type == stop:
                self.index += 1
                return blocks
            if token.type == "paragraph_open":
                self.index += 1
                inline = self._inline()
                blocks.append(Paragraph(_parse_inline_tokens(inline.children or [])))
                self.index += 1  # paragraph_close
            elif token.type == "heading_open":
                level = int(token.tag[1])
                self.index += 1
                inline = self._inline()
                blocks.append(Heading(level, _parse_inline_tokens(inline.children or [])))
                self.index += 1  # heading_close
            elif token.type == "hr":
                self.index += 1
                blocks.append(ThematicBreak())
            elif token.type == "blockquote_open":
                self.index += 1
                blocks.append(Blockquote(self.parse_blocks(stop="blockquote_close")))
            elif token.type in {"bullet_list_open", "ordered_list_open"}:
                ordered = token.type == "ordered_list_open"
                start = int(_attr(token, "start") or 1) if ordered else 1
                self.index += 1
                items: list[list[Block]] = []
                while (
                    self.index < len(self.tokens)
                    and self.tokens[self.index].type == "list_item_open"
                ):
                    self.index += 1
                    items.append(self.parse_blocks(stop="list_item_close"))
                self.index += 1  # *_list_close
                blocks.append(ListBlock(ordered, start, items))
            elif token.type in {"code_block", "fence"}:
                self.index += 1
                blocks.append(CodeBlock(token.content))
            elif token.type == "html_block":
                self.index += 1
                blocks.append(HtmlBlock(token.content))
            else:
                # Link reference definitions and anything else not rendered.
                self.index += 1
                if token.type == "inline":
                    continue
                blocks.append(Drop())
        return blocks


def parse_document(text: str) -> Document:
    tokens = _MD.parse(text)
    return Document(_Walker(tokens).parse_blocks())
