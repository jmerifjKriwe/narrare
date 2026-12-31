"""The interchange format itself: the archive dataclasses, the parser, the serializer.

One novel is one directory (or one ZIP of the same bytes):

    novel/
      metadata.json      { title, title_en?, author?, genre?, blurb?, language?,
                           chapters: [{file, position}],            # ordered index
                           relations: [{from, type, to, note?}] }   # names, not ids
      chapters/<nn>-<slug>.md   frontmatter: title, position, id?, updated?
      kb/<slug>.md              frontmatter: type, name, aliases[], tags[], id?, updated?

``title_en`` is optional display-only demo metadata. The parser preserves any
string verbatim — including an empty or overlong one — and treats every other
JSON type as absent, so unusable display metadata can never block an otherwise
valid novel archive. No import applies it to the novel; the archive's identity
stays ``title`` and ``language``, and every persisted metadata field keeps its
strict type and length checks. The demo picker's reader in ``demos.py`` supplies
the fallback: a missing or empty ``title_en`` reads there as ``title``, and
bundled demo discovery may stay strict.

This module is pure parsing and serialization — no database, no merge rules
(those live in the engine). Everything is deterministic so that exporting an
archive twice, or exporting what was just parsed, yields byte-identical files:
frontmatter keys ride in a fixed order through `yaml.safe_dump`
(`sort_keys=False`), lists keep their order, `metadata.json` sorts its keys in
writing order, file names are slugs with a numeric suffix on collision and a
zero-padded position prefix on chapters. The prefix is the chapter's
position written verbatim (`<nn>`): exports carry the database's 0-based
positions, bundled demos use 1-based positions, and `<nn>` is at least
two digits, so bare (frontmatter-less) archives order correctly only
up to 99 chapters — exports are unaffected because their order rides on
`metadata.json`.

Frontmatter parsing is strict where lying would corrupt a novel (a non-string
title, a non-integer position, a present-but-blank entity name or type, a
blank relation type) and forgiving where a hand-written file can
simply omit things: a file without frontmatter parses with defaults — the
chapter title from the de-slugged filename stem, the position from the order
of appearance (the metadata index wins over appearance, frontmatter over the
index), the entity type `generic`, empty alias and tag lists. Everything
malformed raises `ArchiveError` with the offending file named.

Every non-null frontmatter `id` is unique within its kind: two chapters or
two entities claiming one id refuse as `ArchiveError` naming the later file,
so an archive can never fold two files onto a single standing row (last
write wins, or a revision counted twice). Chapters and entities keep separate
id spaces — each matches only its own table — and id-less files (the
hand-written gesture) never collide.


The archive dataclasses live in archive.py, the parser in parsing.py and
the serializer in serializing.py; this facade re-exports them, so existing
import paths stand.
"""

from app.kernel.interchange.archive import (
    METADATA_NAME,
    ArchiveError,
    ChapterFile,
    EntityFile,
    NovelArchive,
    RelationEdge,
)
from app.kernel.interchange.parsing import parse_archive
from app.kernel.interchange.serializing import serialize_archive, slugify

__all__ = [
    "METADATA_NAME",
    "ArchiveError",
    "ChapterFile",
    "EntityFile",
    "NovelArchive",
    "RelationEdge",
    "parse_archive",
    "serialize_archive",
    "slugify",
]
