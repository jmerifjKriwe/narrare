"""The fake provider: deterministic prose, so the wire is testable end to end.

It is a catalog entry with the same interface as a real one, not a test branch:
routing, prompt composition, streaming and persistence run the same code
whichever name ``NARRE_LLM_PROVIDER`` selects.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator  # noqa: TC003
from math import isfinite
from os import environ
from typing import cast

from app.kernel.context import CHARS_PER_TOKEN
from app.kernel.contracts.models import ENTITY_TYPES
from app.kernel.llm.contract import (
    DONE,
    PURPOSE_FREE_CHAT,
    PURPOSE_INTERVIEW,
    PURPOSE_PREFIX,
    PURPOSE_REWRITE,
    RELATIONS_PREFIX,
    REQUEST_PREFIX,
    ROSTER_PREFIX,
    SLOTS_PREFIX,
    SOURCE_PREFIX,
    TURNS_PREFIX,
    TYPE_PREFIX,
    USER_PREFIX,
    CompletionEvent,
    CompletionRequest,
    Delta,
    NoEndpointError,
    Usage,
)
from app.kernel.llm.execution.policy import AttemptObserver  # noqa: TC001  runtime: inspect.signature(provider.stream) reads the annotation

PURPOSE_EXTRACT = "extract-entities"
PURPOSE_CHECK = "check-consistency"
# Kept in step with the job kinds whose prompts carry the purpose marker
# (knowledge's extraction and consistency checks) and with the interview's
# purpose. A purpose the fake does not know gets the default prose, whose
# shape the handler's parse refuses loudly — a drifted kind fails at its
# first job instead of silently. PURPOSE_INTERVIEW is imported: the constant
# belongs beside the markers because the template and its contract read it
# too.

PROPOSED_LIMIT = 8
# The answer's ceiling is the vocabulary it cycles: an extraction proposes
# min(distinct candidate names, 8) entities — one per type, in the
# vocabulary's order — so a chapter naming eight candidates yields the whole
# set. The type vocabulary is the extraction contract's own, imported from
# the kernel contracts (knowledge's prompt asks for exactly these); the
# handler's parse refuses anything else, so drift here fails loudly at the
# first extraction instead of silently.

RELATION_TYPE = "related_to"
# The fake's one relation type: entity i proposes this to entity i+1 (the
# last wraps to the first), so every derived answer names its links the way
# the contract now asks — deterministic, off the same names.

CAPITALIZED = re.compile(r"\b[ÄÖÜA-Z][äöüßa-z]+\b")

# A claim: a capitalized subject, a state verb that binds the number to it
# ("Mira ist 34", "Mira war 34", "Mira und Tom sind 34"), then the number. A
# compound subject stays one subject, so a plural finding names the whole
# subject rather than its last name. The match is the reading as written,
# which a finding can quote. A bare label — a scene heading's "Scene 1", a
# place's "Level 4" — carries no such verb, so it states no claim about a
# subject and never becomes a finding on its own.
CLAIM_VERBS = "ist|war|wird|hat|hatte|sind|waren|haben|hatten|is|was|has|had|are|were"
SUBJECT = r"[ÄÖÜA-Z][äöüßa-z]+(?:\s+(?:und|and)\s+[ÄÖÜA-Z][äöüßa-z]+)?"
WORD_NUMBER = re.compile(rf"\b({SUBJECT})\s+(?:{CLAIM_VERBS})\s+(\d+)\b")

# A pronoun says nothing about a named subject: "We were 12" and "Wir waren 34"
# state no continuity fact a check can carry, so even two readings are no
# finding. The list is the English and German pronoun vocabulary the demo and
# the fixtures use; a bare "I" is short of the subject pattern's two letters,
# and is listed so the vocabulary stays whole.
PRONOUN_SUBJECTS = frozenset(
    ("we", "they", "it", "he", "she", "i", "you", "sie", "er", "es", "wir", "ich", "du")
)


def _purpose(prompt: str) -> str | None:
    """The purpose a marked prompt declares; None when no line carries it."""
    return _line_after(prompt, PURPOSE_PREFIX)


def _first_source(prompt: str) -> str | None:
    """Return the first source-marked line without its prefix, or None when absent."""
    for line in prompt.splitlines():
        if line.startswith(SOURCE_PREFIX):
            return line.removeprefix(SOURCE_PREFIX)
    return None


def _passages(prompt: str) -> list[str]:
    """Every passage behind a source marker, in order.

    A passage runs from its marker to the next one, not to the next line: a
    chapter body spans lines, so the marker names where a passage starts. A
    multi-passage prompt carries its later headings inside a passage — the
    fake is a stand-in that reads the marked text, not a prompt parser.
    """
    _, *passages = prompt.split(SOURCE_PREFIX)
    return passages


def _pieces(text: str) -> tuple[str, ...]:
    """Split into small pieces so the stream stays visible on the wire."""
    words = text.split()
    return tuple(
        " ".join(words[index : index + 4]) + (" " if index + 4 < len(words) else "")
        for index in range(0, len(words), 4)
    )


STREAM_CHUNK_DELAY_ENV = "NARRE_FAKE_STREAM_CHUNK_DELAY_MS"
"""The pause between prose deltas, in milliseconds; 0 keeps a bare yield.

The knob exists for the browser E2E: a real model streams slowly enough that
the streaming face stands while axe runs, while this fake crosses localhost in
microseconds and the face would be gone before the assertion starts. The
writing stack sets it; every other consumer keeps 0.
"""


def _stream_delay_problem(raw: str) -> str:
    """The one refusal sentence: the variable, its shape, and what it read."""
    return f"{STREAM_CHUNK_DELAY_ENV} must be a finite number of milliseconds, got {raw!r}"


def _stream_chunk_delay() -> float:
    """The configured pause between prose deltas, in seconds.

    Unset or empty is the default 0 — the bare yield that flushes each event.
    A negative value is clamped to 0 rather than rewinding a clock, and an
    unparsable or non-finite value (``inf`` waits forever, ``nan`` is
    undefined) raises: this is test infrastructure, so a typo refuses startup
    through ``configuration_problems`` and, if the environment moves under a
    running process, fails at the first prose delta — never a silent
    full-speed stream.
    """
    raw = environ.get(STREAM_CHUNK_DELAY_ENV, "").strip()
    if not raw:
        return 0.0
    try:
        milliseconds = float(raw)
    except ValueError:
        raise ValueError(_stream_delay_problem(raw)) from None
    if not isfinite(milliseconds):
        raise ValueError(_stream_delay_problem(raw))
    return max(milliseconds, 0.0) / 1000


def _entities_answer(passage: str) -> str:
    """Deterministic extraction: the passage's capitalized words as entities.

    Names are derived from the prompt, so a test steers the fake with the
    chapter text alone: every distinct capitalized name the passage offers,
    to the vocabulary's ceiling of eight. Types cycle the extraction
    vocabulary in order of appearance, and each entity proposes one relation
    to its neighbor — entity i proposes ``related_to`` to entity i+1, the
    last wrapping to the first, so an answer with at least two entities
    names its links and a lone entity proposes none.
    """
    names = list(dict.fromkeys(CAPITALIZED.findall(passage)))[:PROPOSED_LIMIT]
    # The object root is the structured-outputs contract: an array is not a
    # legal root, so the ask and the answer share the {"items": [...]} shape.
    return json.dumps(
        {
            "items": [
                {
                    "name": name,
                    "type": ENTITY_TYPES[index % len(ENTITY_TYPES)],
                    "description": f"{name} appears in the chapter.",
                    "relations": (
                        [
                            {
                                "target": names[(index + 1) % len(names)],
                                "type": RELATION_TYPE,
                            }
                        ]
                        if len(names) >= 2
                        else []
                    ),
                }
                for index, name in enumerate(names)
            ]
        },
        ensure_ascii=False,
    )


def _findings_answer(text: str) -> str:
    """Deterministic consistency check: a subject given two numbers contradicts itself.

    A real, small continuity check, not a fixture: the text's claims — a
    capitalized subject, a state verb, and a number — are grouped by subject,
    and a subject carrying two distinct numbers is a contradiction: one finding
    that names the numbers and quotes both readings. A label without a verb
    (``Scene 1``, ``Level 4``) makes no claim and is never a finding, and a
    pronoun (``We were 12``) names no subject to contradict. A test steers the
    fake with the chapter texts alone.
    """
    # name -> number -> the first reading that carried the pair; dict order
    # keeps first appearance, so the answer is deterministic.
    readings: dict[str, dict[str, str]] = {}
    for match in WORD_NUMBER.finditer(text):
        name = match.group(1)
        if name.casefold() in PRONOUN_SUBJECTS:
            continue
        number = match.group(2)
        readings.setdefault(name, {}).setdefault(number, match.group(0))
    findings: list[dict[str, object]] = []
    for name, by_number in readings.items():
        if len(by_number) < 2:
            continue
        numbers = list(by_number)
        findings.append(
            {
                "summary": f"{name}: {' vs. '.join(numbers)}",
                "detail": '"' + '" vs. "'.join(by_number.values()) + '"',
                # Each reading as written, once per distinct number — the
                # readings dict is already deduplicated, so the quotes are.
                "quotes": [{"quote": reading} for reading in by_number.values()],
            }
        )
    # The object root is the structured-outputs contract (see the entities).
    return json.dumps({"items": findings}, ensure_ascii=False)


def _rewrite_passage(prompt: str) -> str:
    """The passage behind the rewrite prompt's own source marker.

    The builder anchors the marker at a line start (the passage is the final
    block), so the first line-anchored marker is the prompt's own — an
    instruction collapsed to one line cannot pose as it, and a marker the
    passage itself quotes later in its text stays inside the passage
    instead of truncating it. Everything after that marker is the passage.
    """
    _, sep, passage = prompt.partition("\n" + SOURCE_PREFIX)
    if sep:
        return passage
    _, sep, passage = prompt.partition(SOURCE_PREFIX)
    return passage if sep else ""


def _rewrite_answer(passage: str) -> str:
    """Deterministic rewrite: every paragraph marked as rewritten, in place.

    The fake's rewrite is a stand-in for a model, canned but derived from the
    passage it was handed: each non-empty paragraph gains the same trailing
    marker, separators and paragraph order untouched, so a multi-paragraph
    passage diffs into one hunk per paragraph and the E2E leg can accept
    them in any order. A passage with no paragraph text answers empty.
    """
    paragraphs = passage.split("\n\n")
    rewritten = [
        paragraph if not paragraph.strip() else f"{paragraph.rstrip()} (überarbeitet)"
        for paragraph in paragraphs
    ]
    return "\n\n".join(rewritten)


_INTERVIEW_SUGGESTION = "Ein Name, der zur Geschichte passt, wäre ein guter Anfang."
_INTERVIEW_NOTED = "Notiert."
_INTERVIEW_SUGGESTED = "Hier ist ein Vorschlag."
_INTERVIEW_FILLED = "Alles vorgeschlagen."

_FILL_NAME = "Unbenannt"
_FILL_ALIASES = ("Der Namenlose",)
_FILL_TAGS = ("neu",)
_FILL_CONTENT = "Ein Vorschlag des Fake-Treibers."
"""The canned values ``fill-all`` puts into every open slot — deterministic,
never derived from the story, because the fake stands in for a model."""


SECTION_HEADERS: tuple[str, ...] = (TURNS_PREFIX, ROSTER_PREFIX)
"""The lines that head a section body: the marker alone, nothing after it.

A roster entry can begin with ``ROSTER:`` — the name is user-derived — but never
amounts to the bare header, so an exact match is a section and nothing else.
"""

TOP_LEVEL_MARKERS: tuple[str, ...] = (
    PURPOSE_PREFIX,
    TYPE_PREFIX,
    SLOTS_PREFIX,
    RELATIONS_PREFIX,
    *SECTION_HEADERS,
    REQUEST_PREFIX,
)
"""The markers the template writes as lines of its own, outside every body."""


def _is_roster_entry(line: str) -> bool:
    """Whether a line has a roster line's shape: a name, then ``(type; aliases)``."""
    return line.rstrip().endswith(")") and " (" in line


def _section_bodies(lines: list[str]) -> dict[str, range]:
    """The line indices behind each section header, located independently.

    ``TURNS:`` and ``ROSTER:`` each head one body, and the interview's contract
    lets a re-voice render them in either order, so neither header is read off
    the other: the one that stands first is found first, whichever it is. A
    body runs from its own header line to the next line that is a top-level
    marker — a marker the template writes outside every body. Blank lines stay
    inside it for the re-voiced prompt: a blank line may sit behind the header
    with entries following, and a boundary there would lose that content. The
    bundled template's blank comes from a header whose variable rendered empty,
    where the body is empty either way — the marker line behind it ends it.
    Inside a body every line is an entry, whatever prefix it happens to start
    with: an entity named «ROSTER: X» or «REQUEST: fill-all» is one roster
    line, not a boundary and not a marker.

    A prompt without either header has no bodies, so a reader falls back to
    every line being a marker candidate (the chat and extraction shapes).
    """
    bodies: dict[str, range] = {}
    for header in SECTION_HEADERS:
        header_index = next(
            (index for index, line in enumerate(lines) if line.strip() == header), None
        )
        if header_index is None:
            continue
        end = len(lines)
        for index in range(header_index + 1, len(lines)):
            line = lines[index]
            if line.strip() in SECTION_HEADERS:
                end = index
                break
            if not line.startswith(TOP_LEVEL_MARKERS):
                continue
            if header == ROSTER_PREFIX and _is_roster_entry(line):
                continue
            end = index
            break
        bodies[header] = range(header_index + 1, end)
    return bodies


def _line_after(prompt: str, prefix: str) -> str | None:
    """The value behind the first marker line outside the section bodies.

    The first occurrence outside ``TURNS:`` and ``ROSTER:`` is the template's
    own: each kernel-fed marker renders exactly once there, while a user-derived
    roster entry may begin with the same text. Inside a body every line is an
    entry, so a name that looks like a marker can never be read as one.
    """
    lines = prompt.splitlines()
    bodies = _section_bodies(lines)
    inside = {index for body in bodies.values() for index in body}
    for index, line in enumerate(lines):
        if index in inside:
            continue
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return None


def _json_line(prompt: str, prefix: str, default: object) -> object:
    """The JSON payload on a marked line, or ``default`` when absent or broken."""
    raw = _line_after(prompt, prefix)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _section_lines(prompt: str, header: str) -> list[str]:
    """The non-empty lines of a section body, in order.

    The body's extent comes from ``_section_bodies``, which finds the header
    wherever the re-voice placed it and keeps blank lines inside the body, so
    an entry starting with a marker prefix stays an entry. A blank line behind
    the header is skipped — the bundled template writes one when the roster
    variable rendered empty — and a blank line after the entries ends the block
    early, as the rendered roster has none.
    """
    lines = prompt.splitlines()
    body = _section_bodies(lines).get(header)
    if body is None:
        return []
    found: list[str] = []
    for line in (lines[index] for index in body):
        if not line.strip():
            if found:
                break
            continue
        found.append(line)
    return found


def _last_user_text(prompt: str) -> str:
    """The last ``USER:`` line of the turns body — the writer's latest turn.

    For an interview prompt the turns body is the transcript: when the prompt
    carries a ``TURNS:`` header, only that body is read, so a body that is
    missing or mis-scoped means no user turn at all instead of a ``USER:`` line
    found elsewhere in the frame. A prompt without the header falls back to an
    all-lines scan, which serves a headerless interview frame — a re-voiced
    prompt that dropped the ``TURNS:`` line. The other purposes' answers are
    unchanged because they never call this function.
    """
    lines = prompt.splitlines()
    body = _section_bodies(lines).get(TURNS_PREFIX)
    if body is not None:
        candidates = (lines[index] for index in body)
    elif any(line.strip() == TURNS_PREFIX for line in lines):
        candidates = iter(())
    else:
        candidates = iter(lines)
    text = ""
    for line in candidates:
        if line.startswith(USER_PREFIX):
            text = line.removeprefix(USER_PREFIX).strip()
    return text


def _split_labels(raw: str) -> list[str]:
    """Comma-separated labels, trimmed, blank entries dropped."""
    return [part.strip() for part in raw.split(",") if part.strip()]


_INTERVIEW_KEYS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("Name: ", "Entity name: ", "Nom : "), "name"),
    (("Beschreibung: ", "Description: ", "Description : "), "content"),
    (("Schlagworte: ", "Tags: ", "Mots-clés : "), "tags"),
    (("Alias: ", "Aliases: "), "aliases"),
    (("Beziehung: ", "Relation: ", "Relation : "), "relation"),
)


def _interview_language(text: str) -> str:
    """The acknowledgement language follows the writer's recognized key line."""
    if text.startswith(("Nom : ", "Description : ", "Mots-clés : ", "Relation : ")):
        return "Bien noté."
    if text.startswith(("Entity name: ", "Description: ", "Tags: ", "Aliases: ", "Relation: ")):
        return "Noted."
    return _INTERVIEW_NOTED


def _interview_reply(text: str) -> str:
    """Acknowledge one English object-track answer and ask the next question."""
    if text.startswith("Entity name: "):
        return "Noted. What does it do or open?"
    if text.startswith("Description: "):
        return "Noted. Who made or owns it?"
    if text.startswith("Relation: "):
        return "Noted. Where did it begin?"
    return _interview_language(text)


DEMO_CONTINUATION_INSTRUCTION = "Continue in English with a relay beneath the station."
_DEMO_CONTINUATION_TEXT = (
    "Somewhere behind the console a relay clicked, once. "
    "I held my breath, waiting for Lila to answer. "
    "Her voice came through a heartbeat later, thin with static."
)

# The marked contract: the E2E's marked ask types this exact instruction line,
# and the answer carries `*` and `**` pairs. Its first piece ends mid-pair —
# the opener is on the wire before the closer, what the tolerant streaming
# face must show as a literal star. The pieces are cut by hand: `_pieces`
# splits on words and would never land inside a pair.
MARKED_CONTINUATION_INSTRUCTION = "Schreibe weiter und behalte die Sternchen bei."
_MARKED_CONTINUATION_PIECES = (
    "*Mira ",
    "flüstert.* ",
    "**Kavic** ",
    "horcht im Sturm ",
    "zu.",
)
_MARKED_CONTINUATION_TEXT = "".join(_MARKED_CONTINUATION_PIECES)

# The maintainer demo types three natural sentences, not the marked key-line
# syntax. A whole-line exact match stands in for the model's understanding;
# the marked lines stay for the tests, and a near miss keeps the old fallback.
DEMO_INTERVIEW_THINKING_SECONDS = 0.4
_DEMO_INTERVIEW_TEXTS = (
    "A resonance transponder, an LC-89.",
    "A relay for the station's pressure curve.",
    "It belongs to Dr. Maya Chen.",
)


def _demo_interview_turn(
    text: str, slots: dict[str, object], relations: list[dict[str, str]]
) -> str | None:
    """One exact natural answer from the demo, or None for every other line."""
    if text == _DEMO_INTERVIEW_TEXTS[0]:
        slots["name"] = "Resonance Transponder LC-89"
        return "Noted. What does it do or open?"
    if text == _DEMO_INTERVIEW_TEXTS[1]:
        slots["content"] = "A relay that responds to the station's pressure curve."
        return "Noted. Who made or owns it?"
    if text == _DEMO_INTERVIEW_TEXTS[2]:
        relations.append({"target": "Dr. Maya Chen", "type": "connected to"})
        return "Noted. That completes the proposal."
    return None


def _is_demo_interview_turn(prompt: str) -> bool:
    """Whether the newest answer is one of the demo's three exact sentences."""
    request = _line_after(prompt, REQUEST_PREFIX) or "answer"
    return request == "answer" and _last_user_text(prompt) in _DEMO_INTERVIEW_TEXTS


def _demo_continuation(prompt: str) -> tuple[str, ...] | None:
    """The demo contract: its exact instruction is the prompt's final line."""
    if prompt.rstrip().splitlines()[-1:] != [DEMO_CONTINUATION_INSTRUCTION]:
        return None
    return _pieces(_DEMO_CONTINUATION_TEXT)


def _demo_marked_continuation(prompt: str) -> tuple[str, ...] | None:
    """The marked contract: its exact instruction is the prompt's final line."""
    if prompt.rstrip().splitlines()[-1:] != [MARKED_CONTINUATION_INSTRUCTION]:
        return None
    return _MARKED_CONTINUATION_PIECES


def _apply_interview_line(
    text: str, slots: dict[str, object], relations: list[dict[str, str]]
) -> None:
    """Apply the one recognized key line a writer's turn may carry."""
    for prefixes, field in _INTERVIEW_KEYS:
        for prefix in prefixes:
            if not text.startswith(prefix):
                continue
            value = text.removeprefix(prefix).strip()
            if field == "relation":
                target, _, label = value.partition("|")
                target, label = target.strip(), label.strip()
                if target and label:
                    relations.append({"target": target, "type": label})
            elif field in {"tags", "aliases"}:
                slots[field] = _split_labels(value)
            else:
                slots[field] = value
            return


def _fill_open_slots(slots: dict[str, object]) -> None:
    """Fill every open slot with its canned value; closed slots keep what they hold."""
    if not slots.get("name"):
        slots["name"] = _FILL_NAME
    if not slots.get("aliases"):
        slots["aliases"] = list(_FILL_ALIASES)
    if not slots.get("tags"):
        slots["tags"] = list(_FILL_TAGS)
    if not slots.get("content"):
        slots["content"] = _FILL_CONTENT


def _interview_json(
    reply: str,
    slots: dict[str, object],
    relations: list[dict[str, str]],
    suggestion: str | None,
) -> str:
    """The interview's answer shape: the cumulative slots and the proposed relations."""
    answer: dict[str, object] = {"reply": reply, "slots": slots, "relations": relations}
    if suggestion is not None:
        answer["suggestion"] = suggestion
    return json.dumps(answer, ensure_ascii=False)


def _interview_answer(prompt: str) -> str:
    """The interview's deterministic turn, read from the marked lines.

    The answer is always the cumulative slots: the ones the prompt carried,
    updated by the writer's recognized key line or by ``fill-all``'s canned
    values. ``no-idea`` offers a suggestion and leaves the slots as received;
    ``fill-all`` also proposes one ``related_to`` to the first roster entry;
    ``accept-suggestion`` records the accepted text in ``content`` (set when
    empty, appended with a space otherwise); every other act acknowledges the
    turn. A last user turn of ``unparseable`` answers prose, so the structured
    ask's parse fails loudly instead of deriving a proposal from nothing.
    """
    parsed_slots = _json_line(prompt, SLOTS_PREFIX, {})
    slots = cast("dict[str, object]", parsed_slots) if isinstance(parsed_slots, dict) else {}
    parsed_relations = _json_line(prompt, RELATIONS_PREFIX, [])
    relations: list[dict[str, str]] = []
    if isinstance(parsed_relations, list):
        relations = [
            cast("dict[str, str]", relation)
            for relation in cast("list[object]", parsed_relations)
            if isinstance(relation, dict)
        ]

    user_text = _last_user_text(prompt)
    if user_text == "unparseable":
        return "".join(FakeProvider.CHUNKS)

    request = _line_after(prompt, REQUEST_PREFIX) or "answer"
    if request == "no-idea":
        return _interview_json(_INTERVIEW_SUGGESTED, slots, relations, _INTERVIEW_SUGGESTION)
    if request == "fill-all":
        _fill_open_slots(slots)
        roster = _section_lines(prompt, ROSTER_PREFIX)
        if roster:
            target = roster[0].split(" (", 1)[0].strip()
            if target and not any(relation.get("target") == target for relation in relations):
                relations.append({"target": target, "type": RELATION_TYPE})
        return _interview_json(_INTERVIEW_FILLED, slots, relations, None)
    if request == "accept-suggestion":
        content = slots.get("content")
        body = content if isinstance(content, str) and content else ""
        slots["content"] = f"{body} {user_text}".strip() if body else user_text
        return _interview_json(_INTERVIEW_NOTED, slots, relations, None)
    demo_reply = _demo_interview_turn(user_text, slots, relations)
    if demo_reply is not None:
        return _interview_json(demo_reply, slots, relations, None)
    _apply_interview_line(user_text, slots, relations)
    return _interview_json(_interview_reply(user_text), slots, relations, None)


class FakeProvider:
    """Deterministic prose, streamed in pieces, so the wire is visible end to end.

    Four shapes, because the pipeline has four. A prompt without a purpose
    marker keeps the chat behavior: a fixed continuation, or the first marked
    source quoted back (what lets a test see that retrieval reached the model
    boundary). A prompt that declares its purpose gets the answer that purpose
    contracts, derived from the marked lines: extraction proposes entities
    from its passage, the consistency check derives contradictions from every
    one of them, and the interview answers one turn from its marked slots and
    the writer's key line.
    """

    CHUNKS = (
        "Der Nebel hob sich ",
        "vom See und legte sich ",
        "über die Straße.",
    )

    # The marked contract's pieces: the marked ask streams these, the first
    # ending mid-pair (see the module constant above).
    MARKED_CHUNKS = _MARKED_CONTINUATION_PIECES

    reports_wire_events: bool = False
    """Whether ``stream`` reports observer events. The fake never does, so the
    audit keeps Gesamtbericht 07's accounting for it."""

    def describe(self) -> str:
        """Identify the deterministic fake provider for startup logging."""
        return "fake"

    def configuration_problems(self) -> list[str]:
        """Report a bad streaming-pause setting; empty when the fake is ready.

        The pause is test infrastructure (the writing E2E holds the streaming
        face open with it), so a typo refuses startup by naming the variable
        instead of surfacing after the SSE response has already started.
        """
        try:
            _stream_chunk_delay()
        except ValueError as error:
            return [str(error)]
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield deterministic JSON for recognized extraction, check or interview purposes.

        Other prompts yield the first source line in pieces, or CHUNKS when
        that line is absent or empty. JSON answers arrive as a single piece.
        Prose pieces are spaced by ``NARRE_FAKE_STREAM_CHUNK_DELAY_MS`` (see
        ``_stream_chunk_delay``): the browser E2E holds the streaming face open
        with it. Only user-message contents, joined with newlines, form the
        prompt; other roles and completion options are ignored. Every shape ends
        with Usage, then DONE. Counts are deterministic: prompt and answer
        character lengths divided by the kernel's CHARS_PER_TOKEN, truncated to
        whole tokens — the same constant the allocator budgets with.
        """
        prompt = "\n".join(
            message.content for message in request.messages if message.role == "user"
        )
        purpose = _purpose(prompt)
        passages = _passages(prompt)
        demo_interview_turn = purpose == PURPOSE_INTERVIEW and _is_demo_interview_turn(prompt)
        if purpose == PURPOSE_EXTRACT:
            answer: str | None = _entities_answer("\n".join(passages).strip())
        elif purpose == PURPOSE_CHECK:
            answer = _findings_answer("\n".join(passages))
        elif purpose == PURPOSE_INTERVIEW:
            answer = _interview_answer(prompt)
        elif purpose == PURPOSE_REWRITE:
            # The rewrite answers the passage behind the prompt's own source
            # marker — the first line-anchored one the builder places (the
            # instruction rides before it, collapsed to one line, so it can
            # never pose as the marker) — altered deterministically, as one
            # prose piece. Reading behind the FIRST marker keeps a marker
            # quoted inside the passage itself from truncating it.
            answer = _rewrite_answer(_rewrite_passage(prompt))
        elif purpose == PURPOSE_FREE_CHAT:
            # The free chat takes the prose path below — its first source in
            # pieces, chunk delay included — never a single-piece JSON shape.
            answer = None
        else:
            answer = None
        if answer is not None:
            # One piece is still a stream: the consumer sees the same protocol.
            # The demo's natural answers take one visible "thinking" beat; a
            # near miss and the marked-line path stay synchronous.
            await asyncio.sleep(DEMO_INTERVIEW_THINKING_SECONDS if demo_interview_turn else 0)
            yield Delta(text=answer)
            yield Usage(
                input_tokens=int(len(prompt) / CHARS_PER_TOKEN),
                output_tokens=int(len(answer) / CHARS_PER_TOKEN),
            )
            yield DONE
            return
        source = _first_source(prompt)
        marked_continuation = _demo_marked_continuation(prompt)
        demo_continuation = _demo_continuation(prompt)
        chunks = (
            marked_continuation
            if marked_continuation is not None
            else demo_continuation
            if demo_continuation is not None
            else (_pieces(source) if source else self.CHUNKS)
        )
        # The prose path alone holds the E2E's streaming window: the JSON
        # answers arrive as one piece (above), where a pause would delay the
        # structured door without making anything observable.
        chunk_delay = _stream_chunk_delay()
        for chunk in chunks:
            # Yield to the loop between pieces: the server flushes each event
            # instead of collapsing the whole completion into one write — and
            # hold the configured pause, so a browser can observe the face the
            # fake would otherwise cross before an axe run finishes. A zero
            # value stays the bare yield (``asyncio.sleep(0)``).
            await asyncio.sleep(chunk_delay)
            yield Delta(text=chunk)
        answer_text = "".join(chunks)
        yield Usage(
            input_tokens=int(len(prompt) / CHARS_PER_TOKEN),
            output_tokens=int(len(answer_text) / CHARS_PER_TOKEN),
        )
        yield DONE

    async def list_models(self) -> list[str]:
        """Refuse: the fake has no endpoint to ask for a model list."""
        raise NoEndpointError("the fake provider has no endpoint")
