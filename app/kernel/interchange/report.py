"""Interchange report types, split out of engine.py: the conflict and
normalisation records an import files, and the report that carries them.
engine.py re-exports them, so existing import paths stand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID  # noqa: TC003  runtime: Task 4 serializes ImportReport via get_type_hints

ARCHIVE = "<archive>"
"""The whole archive, when no single file is at fault."""


class NovelNotFoundError(LookupError):
    """The novel does not exist for this user.

    A `LookupError` subclass for the engine's own callers (the previous
    contract), distinct enough that a `KeyError` deep in the merge can never
    masquerade as a missing novel at the HTTP surface.
    """


@dataclass
class Conflict:
    """One item the rules refused, with why.

    `file` names the archive side the reason is about: the path parse stamps
    onto the file (`chapters/…`, `kb/…`), falling back to the chapter title
    or entity name when the file was constructed without one, the edge label
    `from -type-> to` for relations, and `metadata.json` for metadata diffs.
    `code` is the stable machine key the receipt localizes, with `params`
    interpolated; `reason` stays the technical detail — the logs', the tests'
    and the fallback a client uses for a code it does not know.
    """

    file: str
    reason: str
    code: str
    params: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class Normalization:
    """One construct the profile changed on import, with what it became.

    ``file`` names the archive side (``chapters/…``, ``kb/…``); ``surface``
    is ``scene`` or ``entity``; ``construct`` and ``action`` are the content
    pipeline's stable keys. It is a receipt, not a second content store.
    """

    file: str
    surface: str
    construct: str
    action: str


@dataclass
class LossWarning:
    """One named loss class a foreign-format converter dropped, with how many.

    ``code`` is the stable machine key (the element class); ``count`` is
    how many instances of the class were dropped; ``source`` names the file
    or package part they lived in (the DOCX part name, ``<archive>`` when no
    single part is at fault). The surface renders a localized plural sentence
    from code and count -- it never parses English.
    """

    code: str
    count: int
    source: str


class LossLedger:
    """Per (class, source) loss counts, emitted in the report's stable class order.

    The one ledger behind the foreign converters (docx.py, epub.py): a
    converter counts its dropped instances per element class and source part
    through `add`, and `warnings` emits one `LossWarning` per counted
    (class, source) pair -- classes in the stable order below, sources
    sorted within a class, so a report's lines never depend on the walk's
    order.
    """

    _ORDER = (
        "table",
        "image",
        "footnote",
        "comment",
        "tracked-change",
        "script",
        "media",
        "unknown-element",
    )

    def __init__(self) -> None:
        self._counts: dict[tuple[str, str], int] = {}

    def add(self, code: str, source: str, amount: int = 1) -> None:
        self._counts[(code, source)] = self._counts.get((code, source), 0) + amount

    def warnings(self) -> list[LossWarning]:
        rows: list[LossWarning] = []
        for code in self._ORDER:
            for (class_code, source), count in sorted(self._counts.items()):
                if class_code == code:
                    rows.append(LossWarning(code, count, source))
        return rows


@dataclass
class ImportReport:
    """What one import did, per class — the receipt, nothing silent.

    Tally semantics: a renamed entity counts once as `entities_renamed`,
    whether or not its body also changed; `entities_revised` counts content
    revisions (body, aliases, tags) without a rename. Every matched item
    increments exactly one of new / revised / renamed / already_current;
    an item refused by a conflict increments nothing. ``normalizations``
    carries every deterministic degradation the content profiles applied.

    ``unanchored_comments`` is written by the caller's lifecycle hooks
    (writing's import-revision anchor pass, design 6.6): passage
    comments of replaced scenes that did not resolve uniquely against
    the chapter's new scenes. The engine itself never counts them --
    it knows no comment table; the field rides the report so the
    receipt stays one object.

    ``warnings`` is the mandatory loss channel (design D2): every
    report carries the list, defaulting to empty, so a foreign-format
    converter can name what it dropped without the channel being
    optional per task. ``LossWarning`` deviates from the Conflict and
    Normalization shapes on purpose: a warning aggregates one element
    CLASS with a count of the dropped instances -- neither existing
    record carries a count, and the receipt names a loss per class,
    not per item. ``code`` is the stable machine key the shelf door
    localizes into a plural sentence; ``source`` names the file or
    package part the losses lived in.
    """

    novel_id: UUID
    chapters_new: int = 0
    chapters_revised: int = 0
    chapters_already_current: int = 0
    entities_new: int = 0
    entities_revised: int = 0
    entities_renamed: int = 0
    entities_already_current: int = 0
    relations_created: int = 0
    relations_already_current: int = 0
    unanchored_comments: int = 0
    conflicts: list[Conflict] = field(default_factory=list[Conflict])
    metadata_conflicts: list[str] = field(default_factory=list[str])
    normalizations: list[Normalization] = field(default_factory=list[Normalization])
    warnings: list[LossWarning] = field(default_factory=list[LossWarning])
