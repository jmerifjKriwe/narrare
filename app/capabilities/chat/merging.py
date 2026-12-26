"""Chat interview proposal merging, split out of interviews.py: the pure
folding of a parsed proposal into the standing slots/relations (and the
dropping of suggested-but-unaccepted material). The service applies the
surviving pieces inside its transaction.
"""

from collections.abc import Mapping  # noqa: TC003
from typing import cast

from app.capabilities.chat.errors import InterviewValidationError
from app.capabilities.chat.models import AssistantTurn  # noqa: TC001
from app.capabilities.chat.parsing import (
    LABEL_KEYS,
    InterviewAnswer,
    as_text,
    normalise_relations,
    normalise_slots,
    proposal_relations,
    proposal_slots,
    suggested_map,
    text_list,
)
from app.capabilities.chat.schemas import Proposal
from app.kernel.contracts.models import MAX_RELATIONS
from app.kernel.errors import ErrorCode
from app.kernel.llm.contract import safe_failure_detail


def _merge_labels(
    now_items: list[str],
    now_marks: list[str],
    given_items: list[str],
    answer_items: list[str],
    act: str | None,
) -> tuple[list[str], list[str]]:
    """Merge the answer's list into the locked list, item by item.

    The locked list keeps every item; the answer's list is read as its changes
    to its input. An item the answer dropped that its input carried leaves; an
    item it added joins. An item the answer restates — its input carried it,
    whatever its case — is neither appended nor re-marked: whether it still
    exists is the locked proposal's to say, so one another turn removed stays
    removed. A restatement that differs only in case keeps the locked spelling.
    The marks follow: an unchanged item keeps the mark the locked proposal gave
    it, a new or changed one is suggested under ``fill-all`` and the writer's
    own after any other act.
    """
    given_by_key = {item.casefold(): item for item in given_items}
    answer_by_key = {item.casefold(): item for item in answer_items}
    merged: list[str] = []
    positions: dict[str, int] = {}
    for item in now_items:
        key = item.casefold()
        if key in given_by_key and key not in answer_by_key:
            continue
        if key in positions:
            continue
        positions[key] = len(merged)
        merged.append(item)
    now_by_key = {item.casefold(): item for item in now_items}
    for item in answer_items:
        key = item.casefold()
        # A restatement is not the answer's change: it neither resurrects an
        # item the locked proposal lost nor re-marks one still there.
        if key in positions or key in given_by_key:
            continue
        positions[key] = len(merged)
        merged.append(item)
    marked_keys = {item.casefold() for item in now_marks}
    marks: list[str] = []
    for item in merged:
        # Identity is case-insensitive here as everywhere else: a restatement
        # that differs only in case is the locked item, so it keeps its mark.
        key = item.casefold()
        locked = now_by_key.get(key)
        suggested = act == "fill-all" if locked is None else key in marked_keys
        if suggested:
            marks.append(item)
    return merged, marks


def _relation_key(relation: Mapping[str, object]) -> tuple[str, str, str]:
    """A relation's unchanged identity for the merge: its target, type and note."""
    return (
        as_text(relation.get("target")).strip().casefold(),
        as_text(relation.get("type")),
        as_text(relation.get("note")),
    )


def _relation_position(relation: Mapping[str, object]) -> tuple[str, str]:
    """A relation's identity for the merge: its target and type; the note is a field."""
    return (as_text(relation.get("target")).strip().casefold(), as_text(relation.get("type")))


def _merge_relations(
    now: list[dict[str, object]],
    given: list[dict[str, object]],
    model: list[dict[str, str]],
    act: str | None,
) -> list[dict[str, object]]:
    """Merge the answer's relations into the locked proposal, relation by relation.

    The answer's list is read as its changes to its input: the locked proposal
    keeps every relation, loses only one the answer dropped that its input
    carried, and takes a changed or new one in place — keyed by target and
    type, so two relations to one target survive with their own types. A
    relation the answer carried unchanged is left to the locked proposal; a new
    or changed one takes its provenance from the act.

    The merged set is bounded like an answer: the entries the answer was not
    shown (the locked proposal's, in their order) stand first, and only as many
    of the answer's additions as fit join them — a new one beyond
    ``MAX_RELATIONS`` is not added, so two answers computed against the same
    older proposal cannot carry the set past the bound.
    """
    given_positions = {_relation_position(relation) for relation in given}
    answer_positions = {_relation_position(relation) for relation in model}
    merged: list[dict[str, object]] = []
    positions: dict[tuple[str, str], int] = {}
    for relation in now:
        position = _relation_position(relation)
        if position in given_positions and position not in answer_positions:
            continue
        if position in positions:
            continue
        positions[position] = len(merged)
        merged.append(dict(relation))
    unchanged = {_relation_key(relation) for relation in given}
    for relation in model:
        if _relation_key(relation) in unchanged:
            continue
        stored: dict[str, object] = {
            "target": relation["target"],
            "type": relation["type"],
            "note": relation["note"],
            "suggested": act == "fill-all",
        }
        position = _relation_position(relation)
        index = positions.get(position)
        if index is None:
            positions[position] = len(merged)
            merged.append(stored)
        else:
            merged[index] = stored
    # The bound holds on the merged set too, not only on one answer: the
    # locked entries the answer was not shown stand first, so the cut can only
    # drop the answer's additions beyond what twelve leave room for.
    return merged[:MAX_RELATIONS]


def merge_proposal(
    now: dict[str, object] | None,
    given: dict[str, object] | None,
    answer: InterviewAnswer,
    act: str | None,
) -> dict[str, object] | None:
    """The locked proposal with the answer's changes, and only its changes.

    A merged proposal with nothing in it — no name, aliases, tags, content or
    relation — is ``None``: a turn that changed nothing leaves the session's
    ``proposal`` as empty as it found it, not an empty object.
    """
    given_slots = proposal_slots(given)
    slots = dict(proposal_slots(now))
    suggested = suggested_map(now)
    name_suggested = bool(now.get("name_suggested")) if now else False
    for key, value in normalise_slots(answer.slots).items():
        if key in LABEL_KEYS:
            merged_items, merged_marks = _merge_labels(
                text_list(slots.get(key)),
                cast("list[str]", suggested[key]),
                text_list(given_slots.get(key)),
                cast("list[str]", value),
                act,
            )
            if merged_items:
                slots[key] = merged_items
            else:
                slots.pop(key, None)
            suggested[key] = merged_marks
            continue
        if value == (given_slots.get(key) or ""):
            # Unchanged relative to its input — including empty both ways — so
            # the locked value stands, with its mark, even when another turn
            # wrote it while the model answered.
            continue
        if not value:
            # The third state: the answer gave the key empty while its input
            # carried a value, so it changed it — the slot is cleared and its
            # mark with it. A list path above reaches the same result through
            # the union: an empty list drops what it was given.
            slots.pop(key, None)
            if key == "name":
                name_suggested = False
            else:
                suggested[key] = False
            continue
        if key == "name":
            name_suggested = act == "fill-all"
        else:
            suggested[key] = act == "fill-all"
        slots[key] = value
    relations = (
        _merge_relations(
            proposal_relations(now),
            proposal_relations(given),
            normalise_relations(answer.relations),
            act,
        )
        if answer.relations is not None
        else proposal_relations(now)
    )
    name = as_text(slots.get("name"))
    aliases = text_list(slots.get("aliases"))
    tags = text_list(slots.get("tags"))
    content = as_text(slots.get("content"))
    if not name and not aliases and not tags and not content and not relations:
        return None
    return {
        "name": name or None,
        "name_suggested": name_suggested and bool(name),
        "aliases": aliases,
        "tags": tags,
        "content": content,
        "suggested": suggested,
        "relations": relations,
    }


def drop_suggested(
    proposal: dict[str, object] | None,
) -> dict[str, object] | None:
    """The proposal without any suggested part; what the writer said stays.

    A proposal with nothing left after the drop — no name, aliases, tags, content
    or relation — is ``None``, as an empty merge is.
    """
    if proposal is None:
        return None
    slots = proposal_slots(proposal)
    suggested = suggested_map(proposal)
    if bool(proposal.get("name_suggested")):
        slots.pop("name", None)
    for key in LABEL_KEYS:
        marked = {item.casefold() for item in cast("list[str]", suggested[key])}
        kept = [item for item in text_list(slots.get(key)) if item.casefold() not in marked]
        if kept:
            slots[key] = kept
        else:
            slots.pop(key, None)
    if bool(suggested["content"]):
        slots.pop("content", None)
    relations = [
        dict(relation)
        for relation in proposal_relations(proposal)
        if not bool(relation.get("suggested"))
    ]
    for relation in relations:
        relation["suggested"] = False
    name = as_text(slots.get("name"))
    aliases = text_list(slots.get("aliases"))
    tags = text_list(slots.get("tags"))
    content = as_text(slots.get("content"))
    if not name and not aliases and not tags and not content and not relations:
        return None
    return {
        "name": name or None,
        "name_suggested": False,
        "aliases": aliases,
        "tags": tags,
        "content": content,
        "suggested": {"aliases": [], "tags": [], "content": False},
        "relations": relations,
    }


def read_proposal(proposal: dict[str, object] | None) -> Proposal | None:
    """The stored proposal as the wire reads it."""
    return Proposal.model_validate(proposal) if proposal is not None else None


def pending_turn(turns: list[AssistantTurn]) -> AssistantTurn | None:
    """The newest assistant turn whose suggestion is still pending, if any."""
    for turn in reversed(turns):
        if turn.suggestion_state == "pending":
            return turn
    return None


def accepted_text(text: str, settled: str | None) -> str:
    """An accepted suggestion's text, or the coded refusal when the client's differs.

    The server owns the answer: the settled suggestion's own text is stored as
    the writer's turn, so a client cannot put words in the writer's mouth. An
    empty ``text`` takes the suggestion; anything else must equal it.
    """
    if not settled:
        raise InterviewValidationError(
            ErrorCode.SUGGESTION_MISMATCH, "there is no pending suggestion to accept"
        )
    if text and text != settled:
        raise InterviewValidationError(
            ErrorCode.SUGGESTION_MISMATCH, "the text is not the pending suggestion"
        )
    return settled


def failure_name(error: BaseException) -> str:
    """A safe failure sentence; a foreign exception contributes only its class name."""
    detail = safe_failure_detail(error)
    return detail or f"the provider call failed ({type(error).__name__})"


def relations_for_prompt(proposal: dict[str, object] | None) -> list[dict[str, str]]:
    """The proposal's relations as the model reads them, without provenance."""
    return [
        {
            "target": as_text(relation.get("target")),
            "type": as_text(relation.get("type")),
            "note": as_text(relation.get("note")),
        }
        for relation in proposal_relations(proposal)
    ]
