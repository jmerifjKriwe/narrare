"""The typed content AST shared by the scene and entity profiles.

Canonical text stays the storage format; this tree is the one shape the
parser, normalizer, serializer and plain-text projection agree on. A profile
decides which nodes survive normalization; the parser carries every
CommonMark node it can produce so the normalizer can report degradations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ProfileId = Literal["scene-prose/1", "scene-prose/2", "entity-dossier/1"]
Surface = Literal["scene", "entity"]


@dataclass
class Text:
    value: str


@dataclass
class Break:
    pass


@dataclass
class Emphasis:
    children: list[Inline]


@dataclass
class Strong:
    children: list[Inline]


@dataclass
class Link:
    url: str
    children: list[Inline]


@dataclass
class Code:
    value: str


@dataclass
class Image:
    alt: str
    url: str


@dataclass
class Html:
    value: str


Inline = Text | Break | Emphasis | Strong | Link | Code | Image | Html


@dataclass
class Paragraph:
    children: list[Inline]


@dataclass
class Heading:
    level: int
    children: list[Inline]


@dataclass
class ThematicBreak:
    pass


@dataclass
class Blockquote:
    children: list[Block]


@dataclass
class ListBlock:
    ordered: bool
    start: int
    items: list[list[Block]]


@dataclass
class CodeBlock:
    value: str


@dataclass
class HtmlBlock:
    value: str


@dataclass
class Drop:
    pass


Block = Paragraph | Heading | ThematicBreak | Blockquote | ListBlock | CodeBlock | HtmlBlock | Drop


@dataclass
class Document:
    children: list[Block] = field(default_factory=list[Block])


@dataclass(frozen=True)
class Normalization:
    surface: Surface
    construct: str
    action: str


@dataclass
class Normalized:
    document: Document
    normalizations: list[Normalization]


@dataclass
class Canonicalized:
    text: str
    document: Document
    plain: str
    normalizations: list[Normalization]
