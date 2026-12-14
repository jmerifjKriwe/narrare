"""Knowledge job answer parsing, split out of jobs.py: the pure
functions that turn a provider's JSON answer into validated rows (or
refuse it). Handlers import these; they carry no session and no writes.
"""

from json import JSONDecodeError, loads
from typing import cast

from app.capabilities.knowledge.prompts import ParsedEntity, ParsedFinding, ParsedRelation
from app.kernel.contracts.models import ENTITY_TYPES
from app.kernel.evidence import MAX_QUOTE_LENGTH
from app.kernel.llm.structured import MalformedAnswerError

# The width of EntitySuggestion.name (and Entity.name): String(200). A longer
# name is the provider breaking the contract, and parse_entities is where it
# is refused — the database's own verdict would arrive as a DataError after
# the fact, which is not this contract's error and says nothing about the answer.
MAX_NAME_LENGTH = 200

# The width of ConsistencyFinding.summary: String(200), refused at parse for
# the same reason the name is.
MAX_SUMMARY_LENGTH = 200

# A relation's target names an entity, so it answers to the name column's
# width; its type answers to EntityRelation.relation_type's. Both are refused
# at parse — the database's own verdict would arrive after the fact, as a
# DataError that says nothing about the answer.
MAX_TARGET_LENGTH = 200
MAX_RELATION_TYPE_LENGTH = 80


def _refuse(shape: str, reason: str, shown: object) -> MalformedAnswerError:
    """Build a parse error with at most 200 characters of the rejected value's repr."""
    return MalformedAnswerError(f"not a JSON array of {shape}: {reason} ({repr(shown)[:200]})")


def _items_of(shape: str, document: object) -> list[object]:
    """The answer's items array, refusing every other document shape.

    The root is an object because structured outputs rejects an array root;
    a bare array is therefore a contract violation, not a tolerated variant
    — accepting both would let a prompt regression pass as green.
    """
    if not isinstance(document, dict):
        raise _refuse(shape, "the answer is not an object with an items array", document)
    # JSON object keys are strings by contract (RFC 8259); the cast states
    # that contract on the type level — the value is re-checked right below.
    record = cast("dict[str, object]", document)
    raw_items = record.get("items")
    if not isinstance(raw_items, list):
        raise _refuse(shape, "the answer is not an object with an items array", record)
    # isinstance narrows to list[Unknown]; the cast restates the check above
    # as the type the callers' loops already re-verify per item.
    return cast("list[object]", raw_items)


def parse_entities(answer: str) -> list[ParsedEntity]:
    """The provider's answer as entities, or a loud refusal.

    Defensive on purpose: a non-JSON answer, a non-array document or an item
    without a name, or with one too long for its column, with an unknown
    type, a non-string description, or a missing or malformed relations
    array raises, so the job fails and nothing is written — the alternative,
    skipping bad items, would silently shrink the review queue and hide a
    prompt regression behind a green job.

    Raise MalformedAnswerError for these refusals. Names must be nonblank and
    at most 200 characters; descriptions may be absent or null; the relations
    are required — every proposal needs a nonblank target of at most 200
    characters and a nonblank type of at most 80. An empty array returns an
    empty list, and valid strings are preserved without trimming.
    """
    try:
        document: object = loads(answer)
    except JSONDecodeError as error:
        raise _refuse("entities", "the answer is not JSON", answer) from error
    items = _items_of("entities", document)
    entities: list[ParsedEntity] = []
    for entry in items:
        if not isinstance(entry, dict):
            raise _refuse("entities", "an item is not an object", entry)
        # JSON object keys are strings by contract (RFC 8259); the cast states
        # that contract on the type level — every value is still checked below.
        item = cast("dict[str, object]", entry)
        name = item.get("name")
        type_ = item.get("type")
        description = item.get("description")
        if not isinstance(name, str) or not name.strip():
            raise _refuse("entities", "an item has no name", item)
        if len(name) > MAX_NAME_LENGTH:
            raise _refuse(
                # The name's true length rides the reason: the repr below
                # clips the shown item, so without the count a 2000-character
                # name would look like a 200-character one.
                "entities",
                f"an item's name is {len(name)} characters, over the {MAX_NAME_LENGTH} limit",
                item,
            )
        if type_ not in ENTITY_TYPES:
            raise _refuse(
                "entities", f"an item's type is not one of {'|'.join(ENTITY_TYPES)}", item
            )
        if description is not None and not isinstance(description, str):
            raise _refuse("entities", "an item's description is not a string", item)
        entities.append(ParsedEntity(name, type_, description, _parse_relations(item)))
    return entities


def _parse_relations(item: dict[str, object]) -> list[ParsedRelation]:
    """The item's proposals, or a loud refusal: required, and every proposal
    must carry a target and a type the columns can hold."""
    relations = item.get("relations")
    if not isinstance(relations, list):
        raise _refuse("entities", "an item has no relations array", item)
    # isinstance narrows to list[Unknown]; the cast restates the check above
    # as the type the loop below re-verifies per proposal.
    proposals = cast("list[object]", relations)
    parsed: list[ParsedRelation] = []
    for proposal in proposals:
        if not isinstance(proposal, dict):
            raise _refuse("entities", "a relation is not an object", proposal)
        proposal_item = cast("dict[str, object]", proposal)
        target = proposal_item.get("target")
        relation_type = proposal_item.get("type")
        if not isinstance(target, str) or not target.strip():
            raise _refuse("entities", "a relation has no target", proposal_item)
        if len(target) > MAX_TARGET_LENGTH:
            raise _refuse(
                "entities",
                f"a relation's target is {len(target)} characters,"
                f" over the {MAX_TARGET_LENGTH} limit",
                proposal_item,
            )
        if not isinstance(relation_type, str) or not relation_type.strip():
            raise _refuse("entities", "a relation has no type", proposal_item)
        if len(relation_type) > MAX_RELATION_TYPE_LENGTH:
            raise _refuse(
                "entities",
                f"a relation's type is {len(relation_type)} characters,"
                f" over the {MAX_RELATION_TYPE_LENGTH} limit",
                proposal_item,
            )
        parsed.append(ParsedRelation(target, relation_type))
    return parsed


def parse_findings(answer: str) -> list[ParsedFinding]:
    """The provider's answer as findings, or a loud refusal.

    Defensive the way parse_entities is: a non-JSON answer, a non-array
    document, an item that is not an object, without a summary, with a blank
    or over-long one, or with a non-string detail raises, so the job fails
    and nothing is written — the alternative, skipping bad items, would
    silently shrink the findings queue and hide a prompt regression behind
    a green job.

    Raise MalformedAnswerError for these refusals. Summaries must be nonblank
    and at most 200 characters; details may be absent or null. An empty array
    returns an empty list, and valid strings are preserved without trimming.

    The quotes never refuse the finding (PR 2): a missing ``quotes`` key or a
    non-list value offers no evidence, and a quote entry that is not an
    object, or whose ``quote`` is not a nonblank string of at most
    ``MAX_QUOTE_LENGTH`` characters, is dropped and counted on
    ``dropped_quotes`` — one broken reading costs itself, never the finding.
    An identical well-formed string on one finding parses once, at its first
    occurrence: the repeat is neither evidence nor a drop.
    """
    try:
        document: object = loads(answer)
    except JSONDecodeError as error:
        raise _refuse("findings", "the answer is not JSON", answer) from error
    items = _items_of("findings", document)
    findings: list[ParsedFinding] = []
    for entry in items:
        if not isinstance(entry, dict):
            raise _refuse("findings", "an item is not an object", entry)
        item = cast("dict[str, object]", entry)
        summary = item.get("summary")
        detail = item.get("detail")
        if not isinstance(summary, str) or not summary.strip():
            raise _refuse("findings", "an item has no summary", item)
        if len(summary) > MAX_SUMMARY_LENGTH:
            raise _refuse(
                # The summary's true length rides the reason, the way the
                # entity parse's does: the repr below clips the shown item.
                "findings",
                f"an item's summary is {len(summary)} characters,"
                f" over the {MAX_SUMMARY_LENGTH} limit",
                item,
            )
        if detail is not None and not isinstance(detail, str):
            raise _refuse("findings", "an item's detail is not a string", item)
        quotes, dropped = _parse_quotes(item)
        findings.append(ParsedFinding(summary, detail, quotes, dropped))
    return findings


def _parse_quotes(item: dict[str, object]) -> tuple[tuple[str, ...], int]:
    """The item's offered readings, and how many of its entries broke the shape.

    A missing or non-list ``quotes`` offers no evidence and counts nothing;
    every list entry must carry a nonblank string ``quote`` of at most
    ``MAX_QUOTE_LENGTH`` characters, or it is the one that drops. An
    identical well-formed string within one finding collapses to its first
    occurrence — compared as-is, no folding — and is neither a drop nor an
    offer: a repeated identical reading adds no information, and the
    counters stay honest because the dedupe removes the offer and its
    would-be span together.
    """
    offered = item.get("quotes")
    if not isinstance(offered, list):
        return (), 0
    quotes: list[str] = []
    seen: set[str] = set()
    dropped = 0
    for entry in cast("list[object]", offered):
        quote = cast("dict[str, object]", entry).get("quote") if isinstance(entry, dict) else None
        if not isinstance(quote, str) or not quote.strip() or len(quote) > MAX_QUOTE_LENGTH:
            dropped += 1
            continue
        if quote in seen:
            continue
        seen.add(quote)
        quotes.append(quote)
    return tuple(quotes), dropped
