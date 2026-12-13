"""Chat interview answer parsing, split out of interviews.py: the pure
normalisation of a model answer into the typed proposal pieces the merge
(in merging.py) and the service apply. No session, no writes.
"""

import json
from dataclasses import dataclass
from typing import Final, cast

from app.kernel.contracts.models import MAX_RELATIONS
from app.kernel.llm import single_line

NAME_LIMIT: Final = 200
"""The longest name, alias, tag or relation target the dialog stores."""

RELATION_TYPE_LIMIT: Final = 80
"""The longest relation type, as the creation endpoint will also bound it."""

CONTENT_LIMIT: Final = 10_000
"""The longest proposal body."""

SLOT_KEYS: Final = ("name", "aliases", "tags", "content")

LABEL_KEYS: Final = ("aliases", "tags")

INTERVIEW_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "slots": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
                "content": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "target": {"type": "string"},
                    "type": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["target", "type"],
                "additionalProperties": False,
            },
        },
        "suggestion": {"type": "string"},
    },
    "required": ["reply", "slots"],
    "additionalProperties": False,
}
"""The one shape the answer must carry; the parse below checks the same fields."""


@dataclass(frozen=True)
class InterviewAnswer:
    """What the model answered, still unnormalised: the parse's typed result.

    ``relations`` is ``None`` when the answer left the key out — untouched —
    and a list, empty included, when it gave one: the list is the answer's
    changes to the relations it was shown.
    """

    reply: str
    slots: dict[str, object]
    relations: list[dict[str, str]] | None
    suggestion: str | None


def as_text(value: object) -> str:
    """A JSON value read as text; anything but a string is the empty text."""
    return value if isinstance(value, str) else ""


def parse_answer(answer: str) -> InterviewAnswer:
    """Read the contracted answer; a refusal names what to fix for the retry."""
    try:
        data = cast("object", json.loads(answer))
    except ValueError as error:
        raise ValueError("the answer is not JSON") from error
    if not isinstance(data, dict):
        raise ValueError("the answer is not a JSON object")
    record = cast("dict[str, object]", data)

    reply = record.get("reply")
    if not isinstance(reply, str):
        raise ValueError("the answer carries no reply sentence")

    raw_slots = record.get("slots", {})
    if not isinstance(raw_slots, dict):
        raise ValueError("the answer's slots are not a JSON object")
    slot_record = cast("dict[str, object]", raw_slots)
    slots: dict[str, object] = {}
    # A slot key's PRESENCE is the contract's first state: a key left out is
    # untouched, while a key given empty — "" or null for name and content,
    # [] for aliases and tags — asks for the clear. So both the key and its
    # empty form are kept here; only an absent key stays absent.
    for key in ("name", "content"):
        if key not in slot_record:
            continue
        value = slot_record[key]
        if value is None:
            slots[key] = ""
            continue
        if not isinstance(value, str):
            raise ValueError(f"the answer's {key} is not a string")
        slots[key] = value
    for key in LABEL_KEYS:
        if key not in slot_record:
            continue
        labels = slot_record[key]
        if labels is None:
            # A null list is no list: the contract names [] as the clear, so
            # a null leaves the slot untouched rather than guessing a meaning.
            continue
        if not isinstance(labels, list):
            raise ValueError(f"the answer's {key} are not a JSON array")
        cleaned: list[str] = []
        for label in cast("list[object]", labels):
            if not isinstance(label, str):
                raise ValueError(f"the answer's {key} are not strings")
            cleaned.append(label)
        slots[key] = cleaned

    relations: list[dict[str, str]] | None = None
    raw_relations = record.get("relations")
    if raw_relations is not None:
        if not isinstance(raw_relations, list):
            raise ValueError("the answer's relations are not a JSON array")
        relations = []
        for entry in cast("list[object]", raw_relations):
            if not isinstance(entry, dict):
                raise ValueError("a relation is not a JSON object")
            relation = cast("dict[str, object]", entry)
            target = relation.get("target")
            type_ = relation.get("type")
            note = relation.get("note")
            if not isinstance(target, str) or not target.strip():
                raise ValueError("a relation carries no target")
            if not isinstance(type_, str) or not type_.strip():
                raise ValueError("a relation carries no type")
            if note is not None and not isinstance(note, str):
                raise ValueError("a relation's note is not a string")
            relations.append({"target": target, "type": type_, "note": note or ""})

    suggestion = record.get("suggestion")
    if suggestion is not None and not isinstance(suggestion, str):
        raise ValueError("the answer's suggestion is not a string")
    return InterviewAnswer(reply=reply, slots=slots, relations=relations, suggestion=suggestion)


def _one_line(value: str, limit: int) -> str:
    """One stored string: a single line, cut to its limit."""
    return single_line(value)[:limit]


def _labels(values: list[str]) -> list[str]:
    """Aliases or tags: non-blank, one line, cut, case-insensitively deduplicated."""
    seen: set[str] = set()
    kept: list[str] = []
    for value in values:
        label = _one_line(value, NAME_LIMIT)
        key = label.casefold()
        if not label or key in seen:
            continue
        seen.add(key)
        kept.append(label)
    return kept


def normalise_slots(slots: dict[str, object]) -> dict[str, object]:
    """The answer's slots after normalisation, each present key kept.

    Presence is the answer's own signal: a key the answer did not give is
    absent here too, while a key it gave empty stays — ``""`` for name and
    content, ``[]`` for a list whose entries were all blank — so the merge can
    apply the clear instead of losing it.
    """
    cleaned: dict[str, object] = {}
    if "name" in slots:
        name = slots["name"]
        cleaned["name"] = _one_line(name, NAME_LIMIT) if isinstance(name, str) else ""
    for key in LABEL_KEYS:
        if key in slots:
            values = slots[key]
            cleaned[key] = _labels(cast("list[str]", values)) if isinstance(values, list) else []
    if "content" in slots:
        content = slots["content"]
        cleaned["content"] = _one_line(content, CONTENT_LIMIT) if isinstance(content, str) else ""
    return cleaned


def normalise_relations(relations: list[dict[str, str]]) -> list[dict[str, str]]:
    """The answer's relations: non-blank, bounded, at most ``MAX_RELATIONS``."""
    kept: list[dict[str, str]] = []
    for relation in relations:
        target = _one_line(relation["target"], NAME_LIMIT)
        type_ = _one_line(relation["type"], RELATION_TYPE_LIMIT)
        if not target or not type_:
            continue
        kept.append({"target": target, "type": type_, "note": single_line(relation["note"])})
        if len(kept) == MAX_RELATIONS:
            break
    return kept


def proposal_slots(proposal: dict[str, object] | None) -> dict[str, object]:
    """The proposal's non-empty slot values, without the provenance marks."""
    if not proposal:
        return {}
    slots: dict[str, object] = {}
    for key in SLOT_KEYS:
        value = proposal.get(key)
        if value:
            slots[key] = value
    return slots


def proposal_relations(
    proposal: dict[str, object] | None,
) -> list[dict[str, object]]:
    """The proposal's relation rows, provenance included, as stored."""
    if not proposal:
        return []
    raw = proposal.get("relations")
    if not isinstance(raw, list):
        return []
    return [
        cast("dict[str, object]", entry)
        for entry in cast("list[object]", raw)
        if isinstance(entry, dict)
    ]


def text_list(value: object) -> list[str]:
    """A list slot's items as strings; anything else is the empty list."""
    if not isinstance(value, list):
        return []
    return [item for item in cast("list[object]", value) if isinstance(item, str)]


def suggested_map(proposal: dict[str, object] | None) -> dict[str, object]:
    """Which parts the proposal marks suggested: item values for lists, a flag for content."""
    marks: dict[str, object] = {"aliases": [], "tags": [], "content": False}
    if not proposal:
        return marks
    raw = proposal.get("suggested")
    if not isinstance(raw, dict):
        return marks
    record = cast("dict[str, object]", raw)
    for key in LABEL_KEYS:
        stored = record.get(key)
        if isinstance(stored, list):
            marks[key] = text_list(cast("object", stored))
    marks["content"] = bool(record.get("content"))
    return marks
