"""The interview's five endpoints and one turn's three steps.

A stub provider sits at the boundary (the one fake the rules allow) and scripts
the model; the real service, repositories and database run below it. Two users
prove the scope, and the racing test proves the merge under the session's lock.
"""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.capabilities.chat import interviews, merging, parsing
from app.capabilities.chat import turns as chat_turns
from app.capabilities.chat.errors import ProviderCallError
from app.capabilities.chat.prompts import CHAT_KEY, ROSTER_CUT_LINE
from app.capabilities.chat.repository import AssistantSessionRepository
from app.capabilities.chat.schemas import TurnCreate
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import MAX_RELATIONS, Entity, Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.catalog import ModelInfo
from app.kernel.llm.contract import (
    DONE,
    USER_PREFIX,
    CompletionEvent,
    CompletionRequest,
    Delta,
    ProviderTimeoutError,
    TextProvider,
    Usage,
)
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.structured import AuditedCall, ask_structured
from app.kernel.prompts.models import PromptTemplateRepository
from app.kernel.secrets import KeyUnavailableError
from app.kernel.testing.attempts import BeginAttempts, ScriptedAnswers, account
from app.kernel.testing.attempts import pinned_booking_day as pinned_booking_day
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.capabilities.chat.models import AssistantTurn
    from app.capabilities.chat.schemas import TurnAct
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

MODE = "knowledge.entity"
OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


@pytest.fixture
async def two_users(empty_tables: None, schema: None) -> None:
    """The local writer and one stranger: ownership is what the scope reads."""
    await seed_user(OTHER_USER)


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def _resolving(
    provider: TextProvider,
) -> Callable[[AsyncSession, UUID, str], Awaitable[ResolvedProvider]]:
    """A resolve_provider stand-in that always serves the scripted provider."""

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return ResolvedProvider(
            provider=provider,
            profile_id=None,
            kind="fake",
            model="fake",
            context_window=None,
            max_output_tokens=None,
            temperature=None,
            request_timeout=None,
            base_url=None,
            api_key=None,
        )

    return resolve


class _StubProvider:
    """A TextProvider at the boundary: scripted answers, or the slots echoed back."""

    def __init__(self, answers: list[str] | None = None, *, echo: bool = False) -> None:
        self.answers = answers
        self.echo = echo
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the scripted stand-in."""
        return "stub"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Answer with the next scripted line, or with the prompt's own slots."""
        self.requests.append(request)
        prompt = "\n".join(
            message.content for message in request.messages if message.role == "user"
        )
        if self.echo:
            slots = _prompt_json(prompt, "SLOTS: ", {})
            relations = _prompt_json(prompt, "RELATIONS: ", [])
            answer = json.dumps(
                {"reply": "Notiert.", "slots": slots, "relations": relations},
                ensure_ascii=False,
            )
        else:
            assert self.answers, "the stub ran out of scripted answers"
            answer = self.answers.pop(0)
        yield Delta(answer)
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _FailingProvider:
    """A provider that dies on the scripted failure: the provider-error path."""

    def __init__(self, failure: Exception, *, delay: float = 0.0) -> None:
        self.failure = failure
        self.delay = delay
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that refuses to answer."""
        return "failing"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Wait out the scripted delay, then raise before a single event."""
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        raise self.failure
        yield Delta("")  # pragma: no cover — the raise above makes this unreachable

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _RacingProvider:
    """Two calls, held until each has read the same starting proposal.

    The first call parks on an event until the second has arrived; the second
    releases both. Turn A adds an alias, turn B a tag, both echoing the slots
    their own prompt carried — the same starting proposal.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.first_arrived = asyncio.Event()
        self.second_arrived = asyncio.Event()

    def describe(self) -> str:
        """Identify the barrier provider."""
        return "racing"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Hold until both calls have read, then answer each with its own change."""
        self.calls += 1
        call = self.calls
        prompt = "\n".join(
            message.content for message in request.messages if message.role == "user"
        )
        raw_slots = _prompt_json(prompt, "SLOTS: ", {})
        slots = dict(cast("dict[str, object]", raw_slots)) if isinstance(raw_slots, dict) else {}
        relations = _prompt_json(prompt, "RELATIONS: ", [])
        if call == 1:
            self.first_arrived.set()
            await self.second_arrived.wait()
            aliases = cast("list[object]", slots.get("aliases", []))
            slots["aliases"] = [*aliases, "Die Wächterin"]
        else:
            await self.first_arrived.wait()
            self.second_arrived.set()
            tags = cast("list[object]", slots.get("tags", []))
            slots["tags"] = [*tags, "wachsam"]
        yield Delta(
            json.dumps(
                {"reply": "Notiert.", "slots": slots, "relations": relations},
                ensure_ascii=False,
            )
        )
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _AliasRacingProvider:
    """Two calls, both adding an alias to one list slot from the same start.

    The first call parks until the second has read the same starting proposal;
    the second releases both. Each answers with its own alias appended to the
    slots its prompt carried, so the merge must union the two additions.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.first_arrived = asyncio.Event()
        self.second_arrived = asyncio.Event()

    def describe(self) -> str:
        """Identify the barrier provider."""
        return "alias-racing"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Hold until both calls have read, then answer each with its own alias."""
        self.calls += 1
        call = self.calls
        prompt = "\n".join(
            message.content for message in request.messages if message.role == "user"
        )
        raw_slots = _prompt_json(prompt, "SLOTS: ", {})
        slots = dict(cast("dict[str, object]", raw_slots)) if isinstance(raw_slots, dict) else {}
        relations = _prompt_json(prompt, "RELATIONS: ", [])
        if call == 1:
            self.first_arrived.set()
            await self.second_arrived.wait()
            alias = "Die Wächterin"
        else:
            await self.first_arrived.wait()
            self.second_arrived.set()
            alias = "Die Hüterin"
        aliases = cast("list[object]", slots.get("aliases", []))
        slots["aliases"] = [*aliases, alias]
        yield Delta(
            json.dumps(
                {"reply": "Notiert.", "slots": slots, "relations": relations},
                ensure_ascii=False,
            )
        )
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _ClosingProvider:
    """Answers once, but closes the interview from a second session first.

    The close lands while the first call is in flight, after step 1 read the
    session as open and before step 3 takes the lock: the «closed while the
    model answered» race, driven through its real window.
    """

    def __init__(self, session_id: UUID) -> None:
        self.session_id = session_id
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the closing stand-in."""
        return "closing"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Close the session from another session, then answer."""
        self.requests.append(request)
        async with Session() as session:
            repo = AssistantSessionRepository(session, LOCAL_USER_ID)
            row = await repo.get(self.session_id)
            assert row is not None
            if row.closed_at is None:
                await repo.close(row)
                await session.commit()
        yield Delta(
            json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False)
        )
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _NewSuggestionProvider:
    """Answers once, but stores a newer pending suggestion from a second session first.

    The new suggestion lands while the accepted turn's model call is in
    flight, after step 1 captured the pending one and before step 3 takes the
    lock: the window in which the turn must refuse rather than accept the
    newer suggestion under an answer generated for the older one.
    """

    def __init__(self, session_id: UUID, suggestion: str) -> None:
        self.session_id = session_id
        self.suggestion = suggestion
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the racing stand-in."""
        return "new-suggestion"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Store a newer pending suggestion from another session, then answer."""
        self.requests.append(request)
        async with Session() as session:
            repo = AssistantSessionRepository(session, LOCAL_USER_ID)
            seq = await repo.next_seq(self.session_id)
            await repo.append_turn(
                self.session_id,
                seq,
                "assistant",
                "Noch eine Frage?",
                suggestion=self.suggestion,
                suggestion_state="pending",
            )
            await session.commit()
        yield Delta(
            json.dumps(
                {"reply": "Notiert.", "slots": {"name": "Jona"}, "relations": []},
                ensure_ascii=False,
            )
        )
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _ConcurrentSaveProvider:
    """Answers once, but saves a proposal from a second session first.

    The save lands while the turn's model call is in flight, after step 1 read
    the proposal and before step 3 takes the lock: the window in which an
    answer echoing the empty input it was given must not erase what the other
    turn saved, while an answer that changes a value it was given still does.
    """

    def __init__(
        self,
        session_id: UUID,
        proposal: dict[str, object],
        slots: dict[str, object],
    ) -> None:
        self.session_id = session_id
        self.proposal = proposal
        self.slots = slots
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the racing stand-in."""
        return "concurrent-save"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Save the other turn's proposal, then answer with the given slots."""
        self.requests.append(request)
        async with Session() as session:
            repo = AssistantSessionRepository(session, LOCAL_USER_ID)
            row = await repo.get(self.session_id)
            assert row is not None
            await repo.set_proposal(row, self.proposal)
            await session.commit()
        yield Delta(
            json.dumps(
                {"reply": "Notiert.", "slots": self.slots},
                ensure_ascii=False,
            )
        )
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _ConcurrentTurnProvider:
    """Answers A once, but takes turn B from a second session first.

    The first call — A, the outer turn — runs B through the real service while
    A's model call is in flight. A plain B re-enters this stand-in and is
    answered by ``b_answer``; a B act the model does not serve
    (``drop-suggestions``) runs on the stored session alone. A then answers
    ``a_answer``, echoing the input its call was given.
    """

    def __init__(
        self,
        session_id: UUID,
        *,
        act: TurnAct | None,
        b_answer: str | None,
        a_answer: str,
    ) -> None:
        self.session_id = session_id
        self.act: TurnAct | None = act
        self.b_answer = b_answer
        self.a_answer = a_answer
        self.calls = 0
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the racing stand-in."""
        return "concurrent-turn"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Take B's turn from another session, then answer A's call."""
        self.requests.append(request)
        self.calls += 1
        if self.calls == 1:
            async with Session() as session:
                await interviews.InterviewService(session, LOCAL_USER_ID).take_turn(
                    self.session_id,
                    TurnCreate(text="Noch etwas.", act=self.act),
                )
            yield Delta(self.a_answer)
        else:
            assert self.b_answer is not None, "B's plain turn ran without its scripted answer"
            yield Delta(self.b_answer)
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _MalformedThenFailingProvider:
    """First answer is prose; the retry raises before a single event.

    The completed first attempt's row must keep its own extraction failure
    beside the retry's provider error.
    """

    def __init__(self, failure: Exception) -> None:
        self.failure = failure
        self.calls = 0

    def describe(self) -> str:
        """Identify the failing retry stand-in."""
        return "malformed-then-failing"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Answer unordered prose once, then die on the retry."""
        self.calls += 1
        if self.calls == 1:
            yield Delta("this is prose, not JSON {{")
            yield Usage(input_tokens=1, output_tokens=1)
            yield DONE
            return
        raise self.failure

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


def _prompt_json(prompt: str, prefix: str, default: object) -> object:
    """The JSON payload on a marked line, or the default when absent."""
    for line in prompt.splitlines():
        if line.startswith(prefix):
            return json.loads(line.removeprefix(prefix))
    return default


def _prompt_block(prompt: str, start: str, end: str) -> list[str]:
    """The lines between a marker line and the next line that begins ``end``."""
    lines = prompt.splitlines()
    begin = lines.index(start) + 1
    finish = next(index for index in range(begin, len(lines)) if lines[index].startswith(end))
    return lines[begin:finish]


def _user_prompt(request: CompletionRequest) -> str:
    """The prompt text the provider received, joined as the kernel joins it."""
    return "\n".join(message.content for message in request.messages if message.role == "user")


async def _seed_novel(
    title: str = "The Lighthouse",
    genre: str | None = None,
    user_id: UUID = LOCAL_USER_ID,
) -> Novel:
    """A novels row straight through the session — the row's shape, not a flow."""
    async with Session() as session:
        novel = Novel(user_id=user_id, title=title, genre=genre)
        session.add(novel)
        await session.commit()
        return novel


async def _seed_session(
    novel: Novel,
    *,
    proposal: dict[str, object] | None = None,
    closed: bool = False,
    user_id: UUID = LOCAL_USER_ID,
    entity_type: str = "character",
) -> UUID:
    """An open (or closed) interview, optionally already carrying a proposal."""
    async with Session() as session:
        repo = AssistantSessionRepository(session, user_id)
        created = await repo.create(novel.id, MODE, entity_type, None)
        if proposal is not None:
            await repo.set_proposal(created, proposal)
        if closed:
            await repo.close(created)
        await session.commit()
        return created.id


async def _seed_suggestion(session_id: UUID, text_: str = "Vielleicht Mira.") -> None:
    """One pending assistant suggestion, the turn an accept or reject settles."""
    async with Session() as session:
        repo = AssistantSessionRepository(session, LOCAL_USER_ID)
        await repo.append_turn(
            session_id,
            1,
            "assistant",
            "Wie heißt sie?",
            suggestion=text_,
            suggestion_state="pending",
        )
        await session.commit()


async def _stored_turns(session_id: UUID) -> list[AssistantTurn]:
    """Every stored turn, oldest first, as the database holds it."""
    async with Session() as session:
        return await AssistantSessionRepository(session, LOCAL_USER_ID).last_turns(session_id, 100)


async def _seed_turns(session_id: UUID, count: int) -> None:
    """Fill the transcript with ``count`` numbered user turns, oldest first."""
    async with Session() as session:
        repo = AssistantSessionRepository(session, LOCAL_USER_ID)
        for seq in range(1, count + 1):
            await repo.append_turn(session_id, seq, "user", f"Turn {seq}")
        await session.commit()


async def _seed_entities(novel: Novel, count: int) -> None:
    """Put ``count`` roster entities in the novel, name-ordered and distinct."""
    async with Session() as session:
        session.add_all(
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name=f"Entity {index:03d}",
                type="character",
            )
            for index in range(count)
        )
        await session.commit()


async def _seed_entity_id(novel: Novel, name: str = "Mira", user_id: UUID = LOCAL_USER_ID) -> UUID:
    """One stored entity, its id returned for a door's target."""
    async with Session() as session:
        entity = Entity(user_id=user_id, novel_id=novel.id, name=name, type="character")
        session.add(entity)
        await session.commit()
        return entity.id


async def _set_created_at(session_id: UUID, moment: datetime) -> None:
    """Stamp a session's creation so list ordering is checkable, not clock-luck."""
    async with Session() as session:
        await session.execute(
            text("UPDATE assistant_sessions SET created_at = :moment WHERE id = :id"),
            {"moment": moment, "id": session_id},
        )
        await session.commit()


async def _save_override(prompt_key: str, content: str, novel_id: UUID | None) -> None:
    """Store a prompt override the way the prompts editor does, sans validation."""
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(prompt_key, content, novel_id)
        await session.commit()


_CAPTURED_BOOKINGS: list[dict[str, Any]] = []


@pytest.fixture(autouse=True)
def _capture_bookings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Capture the anonymous booking facts; the real writer still lands the bucket."""
    _CAPTURED_BOOKINGS.clear()
    original = chat_turns.book_attempt

    async def recording(**kwargs: Any) -> None:
        _CAPTURED_BOOKINGS.append(dict(kwargs))
        await original(**kwargs)

    monkeypatch.setattr(chat_turns, "book_attempt", recording)
    yield
    _CAPTURED_BOOKINGS.clear()


async def _audit_rows() -> list[tuple[str, str | None, str]]:
    """The booked attempts' task key, absent prompt key and status, in booking order."""
    return [
        (str(booking["task_key"]), None, str(booking["status"])) for booking in _CAPTURED_BOOKINGS
    ]


async def _audit_details() -> list[dict[str, object]]:
    """The booked attempts' outcome facts, in booking order."""
    return [
        {
            "status": booking["status"],
            "error_code": booking.get("error_code"),
            "latency_ms": booking["latency_ms"],
            "attempt_id": booking["attempt_id"],
            "prompt_text": "",
            "response_text": "",
        }
        for booking in _CAPTURED_BOOKINGS
    ]


def _proposal(**overrides: object) -> dict[str, object]:
    """A full proposal in the shape the session stores."""
    proposal: dict[str, object] = {
        "name": None,
        "name_suggested": False,
        "aliases": [],
        "tags": [],
        "content": "",
        "suggested": {"aliases": [], "tags": [], "content": False},
        "relations": [],
    }
    proposal.update(overrides)
    return proposal


COMPLETE = _proposal(
    name="Mira",
    aliases=["Die Wächterin"],
    tags=["wachsam"],
    content="Eine Wächterin am See.",
    suggested={"aliases": [], "tags": ["wachsam"], "content": True},
    relations=[
        {"target": "Haus", "type": "located_in", "note": "", "suggested": False},
    ],
)
"""A proposal with every slot set and mixed provenance: fill-all must not move it."""


def test_the_answer_normalisation_keeps_the_kernel_bound() -> None:
    """The thirteenth proposed relation is the one the answer loses, and the
    bound itself is the kernel's — the interview imports it, never a copy
    (the direction rule 1 allows)."""
    answered = [
        {"target": f"Target {index}", "type": "knows", "note": ""}
        for index in range(MAX_RELATIONS + 1)
    ]

    kept = parsing.normalise_relations(answered)

    assert len(kept) == MAX_RELATIONS
    assert kept[-1]["target"] == f"Target {MAX_RELATIONS - 1}"


def test_the_answer_normalisation_reads_the_kernel_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name the interview bounds by is the kernel's own object, and the
    normalisation reads it: a literal nested back into the function keeps its
    twelve, while lowering the module name here makes the answer follow."""
    assert interviews.MAX_RELATIONS is MAX_RELATIONS

    monkeypatch.setattr("app.capabilities.chat.parsing.MAX_RELATIONS", 3)
    answered = [{"target": f"Target {index}", "type": "knows", "note": ""} for index in range(5)]
    kept = parsing.normalise_relations(answered)
    assert len(kept) == 3


def test_a_merged_relation_set_under_the_bound_is_untouched() -> None:
    """Five locked relations plus an answer adding three: eight, in order."""
    locked = [
        {"target": f"Locked {index}", "type": "knows", "note": "", "suggested": False}
        for index in range(5)
    ]
    echoes: list[dict[str, str]] = [
        {"target": str(row["target"]), "type": str(row["type"]), "note": str(row["note"])}
        for row in locked
    ]
    added = [{"target": f"Added {index}", "type": "knows", "note": ""} for index in range(3)]

    merged = merging._merge_relations(  # pyright: ignore[reportPrivateUsage]  the pure merge is the unit under test
        [dict(row) for row in locked],
        [dict(row) for row in locked],
        [*echoes, *added],
        None,
    )

    assert [(relation["target"], relation["type"]) for relation in merged] == [
        *[(row["target"], row["type"]) for row in locked],
        *[(row["target"], row["type"]) for row in added],
    ]


def test_the_relation_merge_reads_the_kernel_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name the merge cuts by is the kernel's own object, and the merge
    reads it: a literal nested back into the function keeps its twelve, while
    lowering the module name here makes the merged set follow."""
    assert interviews.MAX_RELATIONS is MAX_RELATIONS

    monkeypatch.setattr("app.capabilities.chat.merging.MAX_RELATIONS", 5)
    locked = [
        {"target": f"Locked {index}", "type": "knows", "note": "", "suggested": False}
        for index in range(4)
    ]
    echoes: list[dict[str, str]] = [
        {"target": str(row["target"]), "type": str(row["type"]), "note": str(row["note"])}
        for row in locked
    ]
    added = [{"target": f"Added {index}", "type": "knows", "note": ""} for index in range(3)]

    merged = merging._merge_relations(  # pyright: ignore[reportPrivateUsage]  the pure merge is the unit under test
        [dict(row) for row in locked],
        [dict(row) for row in locked],
        [*echoes, *added],
        None,
    )

    assert [relation["target"] for relation in merged] == [
        *[row["target"] for row in locked],
        "Added 0",
    ]


@pytest.mark.usefixtures("two_users")
async def test_open_requires_a_known_mode_and_type() -> None:
    """A mode or type outside the contract is a coded 422; a valid open lands."""
    novel = await _seed_novel()
    async with _client() as client:
        for body, code in (
            (
                {"mode": "writing.chat", "novel_id": str(novel.id), "entity_type": "character"},
                "mode-unknown",
            ),
            ({"mode": MODE, "novel_id": str(novel.id)}, "entity-type-required"),
            (
                {"mode": MODE, "novel_id": str(novel.id), "entity_type": "dragon"},
                "entity-type-unknown",
            ),
        ):
            response = await client.post("/api/chat/sessions", json=body)
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == code

        opened = await client.post(
            "/api/chat/sessions",
            json={"mode": MODE, "novel_id": str(novel.id), "entity_type": "character"},
        )
    assert opened.status_code == 201
    assert opened.json()["proposal"] is None
    assert opened.json()["closed_at"] is None


@pytest.mark.usefixtures("two_users")
async def test_foreign_novel_is_404() -> None:
    """Opening an interview on another user's novel answers as absent."""
    foreign = await _seed_novel(user_id=OTHER_USER)
    async with _client() as client:
        for novel_id in (foreign.id, uuid4()):
            response = await client.post(
                "/api/chat/sessions",
                json={"mode": MODE, "novel_id": str(novel_id), "entity_type": "character"},
            )
            assert response.status_code == 404
            assert response.json()["detail"]["code"] == "not-found"


@pytest.mark.usefixtures("two_users")
async def test_open_stores_only_a_target_that_is_this_novels() -> None:
    """A target is the novel's own entity: own is stored, foreign and absent are one 404."""
    novel = await _seed_novel()
    other_novel = await _seed_novel(title="The Other Lighthouse")
    own = await _seed_entity_id(novel)
    elsewhere = await _seed_entity_id(other_novel, name="Haus")
    foreign_novel = await _seed_novel(title="Their Lighthouse", user_id=OTHER_USER)
    foreign = await _seed_entity_id(foreign_novel, user_id=OTHER_USER)

    async with _client() as client:
        opened = await client.post(
            "/api/chat/sessions",
            json={
                "mode": MODE,
                "novel_id": str(novel.id),
                "entity_type": "character",
                "target_id": str(own),
            },
        )
        refused = [
            await client.post(
                "/api/chat/sessions",
                json={
                    "mode": MODE,
                    "novel_id": str(novel.id),
                    "entity_type": "character",
                    "target_id": str(target),
                },
            )
            for target in (elsewhere, foreign, uuid4())
        ]

    assert opened.status_code == 201
    assert opened.json()["target_id"] == str(own)
    assert [response.status_code for response in refused] == [404, 404, 404]
    assert refused[0].json() == refused[1].json() == refused[2].json()
    assert all(response.json()["detail"]["code"] == "not-found" for response in refused)


@pytest.mark.usefixtures("two_users")
async def test_list_sessions_is_the_novels_own() -> None:
    """The list is this user's sessions in the novel; a stranger's row is absent."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    # The user predicate on its own: a stranger's session in *this* novel, which
    # the novel check above the list would let through.
    await _seed_session(novel, user_id=OTHER_USER)
    foreign = await _seed_novel(user_id=OTHER_USER)
    async with _client() as client:
        listed = await client.get("/api/chat/sessions", params={"novel_id": str(novel.id)})
        missing = await client.get("/api/chat/sessions", params={"novel_id": str(foreign.id)})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [str(session_id)]
    assert listed.json()["items"][0]["name"] is None
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "not-found"


@pytest.mark.usefixtures("two_users")
async def test_a_session_list_row_carries_the_proposals_name_not_the_proposal() -> None:
    """A row is the summary shape: identity, type, state and the draft's name."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(name="Mira", content="Eine Wächterin am See."),
    )
    async with _client() as client:
        listed = await client.get("/api/chat/sessions", params={"novel_id": str(novel.id)})

    assert listed.status_code == 200
    [row] = listed.json()["items"]
    assert set(row) == {
        "id",
        "novel_id",
        "mode",
        "entity_type",
        "target_id",
        "name",
        "closed_at",
        "created_at",
        "updated_at",
    }
    assert row["id"] == str(session_id)
    assert row["name"] == "Mira"
    assert "proposal" not in row


@pytest.mark.usefixtures("two_users")
async def test_a_turn_writes_two_rows_and_the_proposal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One answer stores the writer's turn and the model's, and merges the proposal."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(
        [
            json.dumps(
                {
                    "reply": "Notiert. Wie sieht sie aus?",
                    "slots": {
                        "name": "Mira",
                        "aliases": ["Die Wächterin"],
                        "tags": ["wachsam"],
                        "content": "Eine Wächterin am See.",
                    },
                    "relations": [{"target": "Haus", "type": "located_in", "note": "am See"}],
                },
                ensure_ascii=False,
            )
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        assert response.status_code == 200
        body = response.json()
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert body["reply"] == "Notiert. Wie sieht sie aus?"
    assert body["suggestion"] is None
    assert body["seq"] == 2
    assert body["proposal"] == _proposal(
        name="Mira",
        aliases=["Die Wächterin"],
        tags=["wachsam"],
        content="Eine Wächterin am See.",
        relations=[{"target": "Haus", "type": "located_in", "note": "am See", "suggested": False}],
    )
    turns = detail.json()["turns"]
    assert [(turn["seq"], turn["role"], turn["text"]) for turn in turns] == [
        (1, "user", "Sie heißt Mira."),
        (2, "assistant", "Notiert. Wie sieht sie aus?"),
    ]
    assert await _audit_rows() == [("chat.ask", None, "ok")]


@pytest.mark.usefixtures("two_users")
async def test_a_written_proposal_round_trips_through_the_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The per-item shape a turn writes is the shape the detail read validates."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(
        [
            json.dumps(
                {
                    "reply": "Notiert.",
                    "slots": {
                        "name": "Mira",
                        "aliases": ["Die Wächterin"],
                        "tags": ["wachsam"],
                        "content": "Eine Wächterin am See.",
                    },
                    "relations": [{"target": "Haus", "type": "located_in", "note": ""}],
                },
                ensure_ascii=False,
            )
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        turn = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert turn.status_code == 200
    written = turn.json()["proposal"]
    assert detail.status_code == 200
    assert detail.json()["proposal"] == written


@pytest.mark.usefixtures("two_users")
async def test_fill_all_marks_its_parts_and_a_plain_turn_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fill-all marks every new part suggested; a plain answer marks it the writer's."""
    answer = json.dumps(
        {
            "reply": "Alles vorgeschlagen.",
            "slots": {
                "name": "Mira",
                "aliases": ["Die Wächterin"],
                "tags": ["wachsam"],
                "content": "Eine Wächterin am See.",
            },
            "relations": [{"target": "Haus", "type": "located_in"}],
        },
        ensure_ascii=False,
    )
    novel = await _seed_novel()
    filled_id = await _seed_session(novel)
    plain_id = await _seed_session(novel)

    async with _client() as client:
        monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))
        filled = await client.post(
            f"/api/chat/sessions/{filled_id}/turns",
            json={"text": "Alles vorschlagen lassen", "act": "fill-all"},
        )
        monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))
        plain = await client.post(
            f"/api/chat/sessions/{plain_id}/turns", json={"text": "Sie heißt Mira."}
        )

    assert filled.status_code == 200
    assert filled.json()["proposal"] == _proposal(
        name="Mira",
        name_suggested=True,
        aliases=["Die Wächterin"],
        tags=["wachsam"],
        content="Eine Wächterin am See.",
        suggested={"aliases": ["Die Wächterin"], "tags": ["wachsam"], "content": True},
        relations=[{"target": "Haus", "type": "located_in", "note": "", "suggested": True}],
    )
    assert plain.status_code == 200
    assert plain.json()["proposal"] == _proposal(
        name="Mira",
        aliases=["Die Wächterin"],
        tags=["wachsam"],
        content="Eine Wächterin am See.",
        relations=[{"target": "Haus", "type": "located_in", "note": "", "suggested": False}],
    )


@pytest.mark.usefixtures("two_users")
async def test_no_idea_sets_a_pending_suggestion_and_keeps_the_proposal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """no-idea proposes an answer, keeps the proposal, and leaves a pending turn.

    The stub returns a changed slot beside its suggestion; the guess must not
    land in the proposal as the writer's own.
    """
    novel = await _seed_novel()
    proposal = _proposal(name="Mira")
    session_id = await _seed_session(novel, proposal=proposal)
    provider = _StubProvider(
        [
            json.dumps(
                {
                    "reply": "Hier ist ein Vorschlag.",
                    "slots": {"name": "Der See", "tags": ["neu"]},
                    "relations": [{"target": "Haus", "type": "located_in"}],
                    "suggestion": "Eine Wächterin, die den See bewacht.",
                },
                ensure_ascii=False,
            )
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Keine Ahnung", "act": "no-idea"},
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 200
    assert response.json()["proposal"] == proposal
    assert detail.json()["proposal"] == proposal
    assert response.json()["suggestion"] == "Eine Wächterin, die den See bewacht."
    assistant = detail.json()["turns"][-1]
    assert assistant["role"] == "assistant"
    assert assistant["suggestion"] == "Eine Wächterin, die den See bewacht."
    assert assistant["suggestion_state"] == "pending"


@pytest.mark.usefixtures("two_users")
async def test_accept_and_reject_settle_the_suggestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Accept marks the pending turn accepted (with a model call); reject settles it silently."""
    novel = await _seed_novel()
    accept_id = await _seed_session(novel)
    await _seed_suggestion(accept_id)
    reject_id = await _seed_session(novel)
    await _seed_suggestion(reject_id)
    accept_provider = _StubProvider(echo=True)
    reject_provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(accept_provider))

    async with _client() as client:
        accepted = await client.post(
            f"/api/chat/sessions/{accept_id}/turns",
            json={"text": "Vielleicht Mira.", "act": "accept-suggestion"},
        )
        monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(reject_provider))
        rejected = await client.post(
            f"/api/chat/sessions/{reject_id}/turns",
            json={"text": "Vielleicht Mira.", "act": "reject-suggestion"},
        )

    assert accepted.status_code == 200
    assert accepted.json()["reply"] == "Notiert."
    accepted_turns = await _stored_turns(accept_id)
    assert [(turn.seq, turn.role, turn.act, turn.suggestion_state) for turn in accepted_turns] == [
        (1, "assistant", None, "accepted"),
        (2, "user", "accept-suggestion", None),
        (3, "assistant", None, None),
    ]
    assert len(accept_provider.requests) == 1

    assert rejected.status_code == 200
    assert rejected.json()["reply"] is None
    rejected_turns = await _stored_turns(reject_id)
    assert [(turn.seq, turn.role, turn.act, turn.suggestion_state) for turn in rejected_turns] == [
        (1, "assistant", None, "rejected"),
        (2, "user", "reject-suggestion", None),
    ]
    assert reject_provider.requests == []


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize("text", ["Vielleicht Mira.", ""], ids=["match", "empty"])
async def test_accept_stores_the_settled_suggestion_text(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The suggestion's own text is stored, whether the client echoes it or sends none."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    await _seed_suggestion(session_id, "Vielleicht Mira.")
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": text, "act": "accept-suggestion"},
        )

    assert response.status_code == 200, response.text
    turns = await _stored_turns(session_id)
    assert [(turn.seq, turn.role, turn.text) for turn in turns] == [
        (1, "assistant", "Wie heißt sie?"),
        (2, "user", "Vielleicht Mira."),
        (3, "assistant", "Notiert."),
    ]
    assert turns[0].suggestion_state == "accepted"
    assert f"{USER_PREFIX}Vielleicht Mira." in _user_prompt(provider.requests[0])


@pytest.mark.usefixtures("two_users")
async def test_accept_with_a_mismatched_text_is_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A client text that is not the pending suggestion is refused before any call."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    await _seed_suggestion(session_id, "Vielleicht Mira.")
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Etwas anderes", "act": "accept-suggestion"},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "suggestion-mismatch"
    turns = await _stored_turns(session_id)
    assert [(turn.seq, turn.role) for turn in turns] == [(1, "assistant")]
    assert turns[0].suggestion_state == "pending"
    assert provider.requests == []


@pytest.mark.usefixtures("two_users")
async def test_accept_refuses_when_another_suggestion_became_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A suggestion stored during the call is never accepted under an answer prepared for another.

    Step 1 settles on the pending suggestion's text and ``seq``; the provider
    stores a newer pending suggestion while the answer is generated; step 3
    finds that its own turn is no longer the pending one and refuses. The
    transcript, the proposal and the older suggestion stand untouched, and the
    completed call's audit row tells that refusal.
    """
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira"))
    await _seed_suggestion(session_id, "Vielleicht Mira.")
    provider = _NewSuggestionProvider(session_id, "Vielleicht Jona.")
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "", "act": "accept-suggestion"},
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "suggestion-mismatch"
    turns = await _stored_turns(session_id)
    assert [
        (turn.seq, turn.role, turn.text, turn.suggestion, turn.suggestion_state) for turn in turns
    ] == [
        (1, "assistant", "Wie heißt sie?", "Vielleicht Mira.", "pending"),
        (2, "assistant", "Noch eine Frage?", "Vielleicht Jona.", "pending"),
    ]
    assert detail.json()["proposal"] == _proposal(name="Mira")
    rows = await _audit_details()
    assert [(row["status"], row["error_code"]) for row in rows] == [
        ("error", "suggestion-mismatch"),
    ]
    assert len(provider.requests) == 1


@pytest.mark.usefixtures("two_users")
async def test_drop_suggestions_removes_the_marked_parts_and_keeps_the_rest() -> None:
    """Every suggested slot and relation leaves; what the writer said stays."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            name_suggested=True,
            aliases=["Die Wächterin"],
            tags=["wachsam"],
            content="Eine Wächterin am See.",
            suggested={"aliases": [], "tags": ["wachsam"], "content": True},
            relations=[
                {"target": "Haus", "type": "located_in", "note": "", "suggested": True},
                {"target": "See", "type": "near", "note": "", "suggested": False},
            ],
        ),
    )

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Vorschläge verwerfen", "act": "drop-suggestions"},
        )

    assert response.status_code == 200
    assert response.json()["proposal"] == _proposal(
        aliases=["Die Wächterin"],
        relations=[{"target": "See", "type": "near", "note": "", "suggested": False}],
    )
    turns = await _stored_turns(session_id)
    assert [(turn.seq, turn.role, turn.act) for turn in turns] == [(1, "user", "drop-suggestions")]


@pytest.mark.usefixtures("two_users")
async def test_dropping_every_suggestion_stores_no_proposal() -> None:
    """A proposal whose every part was suggested drops to ``None``, not an empty object."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            name_suggested=True,
            aliases=["Die Wächterin"],
            tags=["wachsam"],
            content="Eine Wächterin am See.",
            suggested={"aliases": ["Die Wächterin"], "tags": ["wachsam"], "content": True},
            relations=[
                {"target": "Haus", "type": "located_in", "note": "", "suggested": True},
            ],
        ),
    )

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Vorschläge verwerfen", "act": "drop-suggestions"},
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 200
    assert response.json()["proposal"] is None
    assert detail.json()["proposal"] is None


@pytest.mark.usefixtures("two_users")
async def test_reject_and_drop_make_no_provider_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two acts without a model answer from the stored session alone."""
    novel = await _seed_novel()
    reject_id = await _seed_session(novel)
    await _seed_suggestion(reject_id)
    drop_id = await _seed_session(novel)
    provider = _FailingProvider(RuntimeError("the model must not be called"))
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        rejected = await client.post(
            f"/api/chat/sessions/{reject_id}/turns",
            json={"text": "Verwerfen", "act": "reject-suggestion"},
        )
        dropped = await client.post(
            f"/api/chat/sessions/{drop_id}/turns",
            json={"text": "Vorschläge verwerfen", "act": "drop-suggestions"},
        )

    assert rejected.status_code == 200
    assert dropped.status_code == 200
    assert provider.requests == []


@pytest.mark.usefixtures("two_users")
async def test_a_foreign_session_answers_the_absent_404() -> None:
    """A turn, a read and a close on another user's session answer the absent 404.

    The bodies are byte-identical, detail included: the answer cannot tell the
    two apart.
    """
    foreign_novel = await _seed_novel(user_id=OTHER_USER)
    foreign_id = await _seed_session(foreign_novel, user_id=OTHER_USER)

    async with _client() as client:
        foreign = [
            await client.get(f"/api/chat/sessions/{foreign_id}"),
            await client.post(f"/api/chat/sessions/{foreign_id}/turns", json={"text": "Hallo"}),
            await client.post(f"/api/chat/sessions/{foreign_id}/close"),
        ]
        absent_id = uuid4()
        absent = [
            await client.get(f"/api/chat/sessions/{absent_id}"),
            await client.post(f"/api/chat/sessions/{absent_id}/turns", json={"text": "Hallo"}),
            await client.post(f"/api/chat/sessions/{absent_id}/close"),
        ]

    assert [response.status_code for response in (*foreign, *absent)] == [404] * 6
    assert [response.json() for response in foreign] == [response.json() for response in absent]
    assert all(response.json()["detail"]["code"] == "not-found" for response in (*foreign, *absent))


@pytest.mark.usefixtures("two_users")
async def test_fill_all_on_a_complete_proposal_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing left to suggest: fill-all keeps every value and every mark."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=COMPLETE)
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Alles vorschlagen lassen", "act": "fill-all"},
        )

    assert response.status_code == 200
    assert response.json()["proposal"] == COMPLETE


@pytest.mark.usefixtures("two_users")
async def test_two_turns_in_parallel_land_with_distinct_seq_and_keep_both_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two racing turns serialize on the lock: four distinct rows, both answers kept."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira"))
    provider = _RacingProvider()
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        first, second = await asyncio.gather(
            client.post(f"/api/chat/sessions/{session_id}/turns", json={"text": "Ein Alias."}),
            client.post(f"/api/chat/sessions/{session_id}/turns", json={"text": "Ein Schlagwort."}),
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert first.status_code == 200
    assert second.status_code == 200
    turns = detail.json()["turns"]
    assert [turn["seq"] for turn in turns] == [1, 2, 3, 4]
    assert [turn["role"] for turn in turns] == ["user", "assistant", "user", "assistant"]
    proposal = detail.json()["proposal"]
    assert "Die Wächterin" in proposal["aliases"]
    assert "wachsam" in proposal["tags"]
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_two_turns_racing_on_one_list_slot_keep_both_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both racing aliases survive: the merge unions the slot, never replaces it."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira"))
    provider = _AliasRacingProvider()
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        first, second = await asyncio.gather(
            client.post(f"/api/chat/sessions/{session_id}/turns", json={"text": "Ein Alias."}),
            client.post(f"/api/chat/sessions/{session_id}/turns", json={"text": "Noch ein Alias."}),
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert first.status_code == 200
    assert second.status_code == 200
    proposal = detail.json()["proposal"]
    assert set(proposal["aliases"]) == {"Die Wächterin", "Die Hüterin"}
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_two_answers_merged_into_one_proposal_cannot_pass_the_relation_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B's answer lands first, A's second, both computed against the same five
    relations and each proposing eight new ones. The merged set is cut at the
    bound: the locked five in their order, then B's seven that fit; A's new
    ones do not fit and are not added."""
    novel = await _seed_novel()
    original = [
        {"target": f"Original {index}", "type": "knows", "note": "", "suggested": False}
        for index in range(5)
    ]
    session_id = await _seed_session(
        novel, proposal=_proposal(name="Mira", relations=[dict(row) for row in original])
    )

    def answer(prefix: str) -> str:
        """One answer echoing the five it was given, then eight new relations."""
        echoes = [
            {"target": row["target"], "type": row["type"], "note": row["note"]} for row in original
        ]
        added = [{"target": f"{prefix} {index}", "type": "knows", "note": ""} for index in range(8)]
        return json.dumps(
            {"reply": "Notiert.", "slots": {"name": "Mira"}, "relations": [*echoes, *added]},
            ensure_ascii=False,
        )

    provider = _ConcurrentTurnProvider(
        session_id,
        act="fill-all",
        b_answer=answer("B"),
        a_answer=answer("A"),
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Alles vorschlagen lassen", "act": "fill-all"},
        )

    assert response.status_code == 200
    relations = response.json()["proposal"]["relations"]
    assert [(relation["target"], relation["type"]) for relation in relations] == [
        *[(row["target"], row["type"]) for row in original],
        *[(f"B {index}", "knows") for index in range(MAX_RELATIONS - len(original))],
    ]
    assert len(relations) == MAX_RELATIONS


@pytest.mark.usefixtures("two_users")
async def test_a_list_merge_takes_the_answers_changes_not_its_whole_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One item dropped, one added: the untouched item and the answer's change are exact."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(aliases=["A", "B"]))
    answer = json.dumps(
        {
            "reply": "Notiert.",
            "slots": {"aliases": ["A", "C"]},
            "relations": [],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Zwei Aliasse."}
        )

    assert response.status_code == 200
    assert response.json()["proposal"]["aliases"] == ["A", "C"]
    assert response.json()["proposal"]["suggested"]["aliases"] == []


@pytest.mark.usefixtures("two_users")
async def test_a_case_only_restatement_keeps_its_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«mira» restates «Mira»: identity is case-insensitive, so spelling and mark stay."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Die Wächterin",
            aliases=["Mira"],
            suggested={"aliases": ["Mira"], "tags": [], "content": False},
        ),
    )
    answer = json.dumps(
        {
            "reply": "Notiert.",
            "slots": {"aliases": ["mira"]},
            "relations": [],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt mira."}
        )

    assert response.status_code == 200
    assert response.json()["proposal"]["aliases"] == ["Mira"]
    assert response.json()["proposal"]["suggested"]["aliases"] == ["Mira"]


@pytest.mark.usefixtures("two_users")
async def test_an_answer_without_relations_leaves_them_in_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An omitted relations key is untouched, provenance included: no list, no drops."""
    novel = await _seed_novel()
    relations = [
        {"target": "Haus", "type": "located_in", "note": "", "suggested": False},
        {"target": "See", "type": "near", "note": "bei Nacht", "suggested": True},
    ]
    session_id = await _seed_session(
        novel, proposal=_proposal(name="Mira", relations=[dict(row) for row in relations])
    )
    answer = json.dumps({"reply": "Notiert.", "slots": {"name": "Mira"}}, ensure_ascii=False)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )

    assert response.status_code == 200
    assert response.json()["proposal"]["relations"] == relations


@pytest.mark.usefixtures("two_users")
async def test_a_relation_list_drops_only_the_one_it_omits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A given list is the answer's changes: the relation it omits leaves, the rest stays."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            relations=[
                {"target": "Haus", "type": "located_in", "note": "", "suggested": False},
                {"target": "See", "type": "near", "note": "", "suggested": True},
            ],
        ),
    )
    answer = json.dumps(
        {
            "reply": "Notiert.",
            "slots": {"name": "Mira"},
            "relations": [{"target": "Haus", "type": "located_in", "note": ""}],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Nur das Haus."}
        )

    assert response.status_code == 200
    assert response.json()["proposal"]["relations"] == [
        {"target": "Haus", "type": "located_in", "note": "", "suggested": False},
    ]


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize("empty", ["", None], ids=["empty-string", "null"])
async def test_a_cleared_name_leaves_the_proposal_unready(
    empty: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name given "" or null clears the slot; the rest of the proposal stays."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel, proposal=_proposal(name="Mira", content="Eine Wächterin am See.")
    )
    answer = json.dumps({"reply": "Ohne Namen.", "slots": {"name": empty}}, ensure_ascii=False)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Den Namen doch nicht."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["name"] is None
    assert proposal["content"] == "Eine Wächterin am See."


@pytest.mark.usefixtures("two_users")
async def test_clearing_every_alias_empties_the_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty alias list drops every alias its input carried, marks included."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            aliases=["Die Wächterin", "Mira"],
            suggested={"aliases": ["Mira"], "tags": [], "content": False},
        ),
    )
    answer = json.dumps({"reply": "Keine Aliasse.", "slots": {"aliases": []}}, ensure_ascii=False)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Keine anderen Namen."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["aliases"] == []
    assert proposal["suggested"]["aliases"] == []
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_clearing_the_content_unsets_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A content given "" clears the body and its suggested mark."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            content="Eine Wächterin am See.",
            suggested={"aliases": [], "tags": [], "content": True},
        ),
    )
    answer = json.dumps(
        {"reply": "Ohne Beschreibung.", "slots": {"content": ""}}, ensure_ascii=False
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Die Beschreibung weg."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["content"] == ""
    assert proposal["suggested"]["content"] is False


@pytest.mark.usefixtures("two_users")
async def test_an_empty_name_does_not_erase_a_name_another_turn_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A's input carried no name, so A's empty echo leaves B's «Mira» and its mark."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _ConcurrentSaveProvider(
        session_id,
        _proposal(name="Mira", name_suggested=True),
        {"name": ""},
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Wie heißt sie?"}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["name"] == "Mira"
    assert proposal["name_suggested"] is True


@pytest.mark.usefixtures("two_users")
async def test_an_empty_content_does_not_erase_a_content_another_turn_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A's input carried no content, so A's empty echo leaves B's content and its mark."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _ConcurrentSaveProvider(
        session_id,
        _proposal(
            content="Eine Wächterin am See.",
            suggested={"aliases": [], "tags": [], "content": True},
        ),
        {"content": ""},
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Erzähl mir von ihr."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["content"] == "Eine Wächterin am See."
    assert proposal["suggested"]["content"] is True


@pytest.mark.usefixtures("two_users")
async def test_an_empty_name_still_clears_one_its_input_carried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A's input carried «Mira», so A's empty echo is a real clear, B's «Vera» included."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira"))
    provider = _ConcurrentSaveProvider(session_id, _proposal(name="Vera"), {"name": ""})
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Den Namen doch nicht."}
        )

    assert response.status_code == 200
    assert response.json()["proposal"] is None


@pytest.mark.usefixtures("two_users")
async def test_an_unchanged_list_echo_does_not_resurrect_an_item_another_turn_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A's input carried «A»; B's plain turn dropped it; A's echo leaves it gone."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira", aliases=["A"]))
    provider = _ConcurrentTurnProvider(
        session_id,
        act=None,
        b_answer=json.dumps({"reply": "Weg damit.", "slots": {"aliases": []}}, ensure_ascii=False),
        a_answer=json.dumps({"reply": "Notiert.", "slots": {"aliases": ["A"]}}, ensure_ascii=False),
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Noch ein Alias."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["aliases"] == []
    assert proposal["suggested"]["aliases"] == []
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_an_unchanged_list_echo_under_fill_all_does_not_resurrect_it_as_suggested(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A's fill-all echo must not bring back, marked suggested, an item B removed."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira", aliases=["A"]))
    provider = _ConcurrentTurnProvider(
        session_id,
        act=None,
        b_answer=json.dumps({"reply": "Weg damit.", "slots": {"aliases": []}}, ensure_ascii=False),
        a_answer=json.dumps(
            {"reply": "Alles vorgeschlagen.", "slots": {"aliases": ["A"]}}, ensure_ascii=False
        ),
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Alles vorschlagen lassen", "act": "fill-all"},
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["aliases"] == []
    assert proposal["suggested"]["aliases"] == []
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_an_unchanged_list_echo_does_not_resurrect_a_dropped_suggestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B drops suggestions, «A» with its mark; A's unchanged echo leaves it gone."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            aliases=["A"],
            suggested={"aliases": ["A"], "tags": [], "content": False},
        ),
    )
    provider = _ConcurrentTurnProvider(
        session_id,
        act="drop-suggestions",
        b_answer=None,
        a_answer=json.dumps({"reply": "Notiert.", "slots": {"aliases": ["A"]}}, ensure_ascii=False),
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Noch ein Alias."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["aliases"] == []
    assert proposal["suggested"]["aliases"] == []
    assert proposal["name"] == "Mira"


@pytest.mark.usefixtures("two_users")
async def test_an_omitted_slot_is_still_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the key the answer gives moves: name, aliases and content keep their values."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira", aliases=["Die Wächterin"], content="Eine Wächterin am See."
        ),
    )
    answer = json.dumps({"reply": "Notiert.", "slots": {"tags": ["wachsam"]}}, ensure_ascii=False)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie ist wachsam."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["name"] == "Mira"
    assert proposal["aliases"] == ["Die Wächterin"]
    assert proposal["content"] == "Eine Wächterin am See."
    assert proposal["tags"] == ["wachsam"]


@pytest.mark.usefixtures("two_users")
async def test_two_relations_to_one_target_with_different_types_both_survive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A relation's merge identity is its target and type, so both rows stay."""
    novel = await _seed_novel()
    session_id = await _seed_session(
        novel,
        proposal=_proposal(
            name="Mira",
            relations=[
                {"target": "Haus", "type": "located_in", "note": "", "suggested": False},
            ],
        ),
    )
    answer = json.dumps(
        {
            "reply": "Notiert.",
            "slots": {"name": "Mira"},
            "relations": [
                {"target": "Haus", "type": "located_in", "note": ""},
                {"target": "Haus", "type": "guards", "note": "seit Jahren"},
            ],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie bewacht das Haus."}
        )

    assert response.status_code == 200
    relations = response.json()["proposal"]["relations"]
    assert [(relation["target"], relation["type"]) for relation in relations] == [
        ("Haus", "located_in"),
        ("Haus", "guards"),
    ]


@pytest.mark.usefixtures("two_users")
async def test_a_long_model_name_is_cut_to_200(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model name over the limit is cut to 200, not refused and not stored whole."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(
        [
            json.dumps(
                {"reply": "Notiert.", "slots": {"name": "L" * 250}, "relations": []},
                ensure_ascii=False,
            )
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Ihr Name ist lang."}
        )

    assert response.status_code == 200
    assert len(response.json()["proposal"]["name"]) == 200


@pytest.mark.usefixtures("two_users")
async def test_unparseable_twice_is_502_with_two_audit_rows_and_no_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two unreadable answers leave the named 502, two audit rows and no turn."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(["this is prose, not JSON {{", "and again, prose"])
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "extraction-failed"
    assert len(provider.requests) == 2
    assert [request.max_tokens for request in provider.requests] == [4_096, 4_096]
    assert detail.json()["turns"] == []
    assert detail.json()["proposal"] is None
    assert await _audit_rows() == [
        ("chat.ask", None, "error"),
        ("chat.ask", None, "error"),
    ]
    rows = await _audit_details()
    assert len({row["attempt_id"] for row in rows}) == 2
    assert [row["error_code"] for row in rows] == ["extraction-failed", "extraction-failed"]


@pytest.mark.usefixtures("two_users")
async def test_a_successful_turn_booking_stands_when_the_turn_commit_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The anonymous booking is durable; a failed turn commit leaves no turn but keeps the count."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))
    original = chat_turns.TurnMixin._record_calls  # pyright: ignore[reportPrivateUsage]

    async def record_then_fail(self: chat_turns.TurnMixin, *args: Any, **kwargs: Any) -> None:
        await original(self, *args, **kwargs)
        raise RuntimeError("turn commit failed")

    monkeypatch.setattr(chat_turns.TurnMixin, "_record_calls", record_then_fail)
    async with _client() as client:
        with pytest.raises(RuntimeError, match="turn commit failed"):
            await client.post(
                f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
            )
        detail = await client.get(f"/api/chat/sessions/{session_id}")
    assert detail.json()["turns"] == []
    assert await _audit_rows() == [("chat.ask", None, "ok")]


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize(
    ("failure", "expected_detail"),
    [
        (
            RuntimeError("no provider is configured for chat.ask"),
            "the provider could not be resolved (RuntimeError)",
        ),
        (
            ValueError("provider carries unknown kind 'mystery'"),
            "the provider could not be resolved (ValueError)",
        ),
        (
            KeyUnavailableError("the keychain no longer holds the key"),
            "the keychain no longer holds the key",
        ),
    ],
    ids=["runtime", "value", "key-unavailable"],
)
async def test_provider_missing_is_502_provider_unavailable(
    failure: Exception, expected_detail: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cascade with no serving tier answers the reason it carried; nothing is written."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        raise failure

    monkeypatch.setattr(chat_turns, "resolve_provider", missing)

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["detail"] == {
        "code": "provider-unavailable",
        "detail": expected_detail,
    }
    assert detail.json()["turns"] == []
    assert await _audit_rows() == []


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize(
    "failure",
    [RuntimeError("the provider died"), TimeoutError("the provider timed out")],
    ids=["runtime", "timeout"],
)
async def test_provider_error_is_502_provider_error(
    failure: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider that fails mid-call names its class; the turn writes nothing."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _FailingProvider(failure, delay=0.01)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "provider-error"
    assert type(failure).__name__ in response.json()["detail"]["detail"]
    assert detail.json()["turns"] == []
    assert await _audit_rows() == [("chat.ask", None, "error")]
    [row] = await _audit_details()
    assert row["error_code"] == "provider-error"
    # The attempt slept 10 ms before raising: its booking carries the measured time,
    # never the constant zero a missing measurement wrote.
    assert cast("int", row["latency_ms"]) >= 5


@pytest.mark.usefixtures("two_users")
async def test_a_malformed_first_attempt_keeps_its_own_audit_beside_a_raising_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The completed malformed attempt is extraction-failed, not the retry's provider-error."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _MalformedThenFailingProvider(RuntimeError("the retry died"))
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "provider-error"
    assert "the retry died" not in response.text
    assert "this is prose, not JSON" not in response.text
    assert detail.json()["turns"] == []
    assert detail.json()["proposal"] is None
    rows = await _audit_details()
    assert [(row["status"], row["error_code"]) for row in rows] == [
        ("error", "extraction-failed"),
        ("error", "provider-error"),
    ]


@pytest.mark.usefixtures("two_users")
async def test_closed_session_refuses_a_turn_with_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A closed interview refuses the turn in step one, before any model call."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=COMPLETE, closed=True)
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session-closed"
    assert detail.json()["turns"] == []
    assert provider.requests == []


@pytest.mark.usefixtures("two_users")
async def test_a_closed_session_answers_409_before_a_suggestion_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closed outranks a mismatch: the suggestion stays pending and no call runs."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, closed=True)
    await _seed_suggestion(session_id, "Vielleicht Mira.")
    provider = _StubProvider(echo=True)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Etwas anderes", "act": "accept-suggestion"},
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session-closed"
    turns = await _stored_turns(session_id)
    assert [(turn.seq, turn.role) for turn in turns] == [(1, "assistant")]
    assert turns[0].suggestion_state == "pending"
    assert provider.requests == []


@pytest.mark.usefixtures("two_users")
async def test_close_is_idempotent() -> None:
    """Closing twice answers the same closed session; the first stamp stands."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)

    async with _client() as client:
        first = await client.post(f"/api/chat/sessions/{session_id}/close")
        second = await client.post(f"/api/chat/sessions/{session_id}/close")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["closed_at"] is not None
    assert second.json()["closed_at"] == first.json()["closed_at"]


@pytest.mark.usefixtures("two_users")
async def test_a_close_between_the_read_and_the_write_answers_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A session closed while the model answered is the coded 409, not a 500.

    Step 1 read the session as open; the provider then closes it from a second
    session; step 3's lock sees the close, rolls back and writes the completed
    call's audit row without touching the expired locked row.
    """
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _ClosingProvider(session_id)
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session-closed"
    assert len(provider.requests) == 1
    assert detail.json()["turns"] == []
    assert detail.json()["closed_at"] is not None
    assert await _audit_rows() == [("chat.ask", None, "error")]
    [row] = await _audit_details()
    assert row["error_code"] == "session-closed"


@pytest.mark.usefixtures("two_users")
async def test_a_refused_prompt_answers_502_prompt_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An override that no longer renders is a named 502, never a bare 500."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    await _save_override(interviews.INTERVIEW_KEY, "{{ not_a_variable }}", novel.id)
    provider = _StubProvider([])
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "prompt-refused"
    assert "undefined-variable" in response.json()["detail"]["detail"]
    assert provider.requests == []
    assert detail.json()["turns"] == []
    assert await _audit_rows() == []


async def test_the_interview_uses_the_series_override_only_while_the_volume_inherits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract 2.6 fix round: knowledge.entity-interview threads the series tier.

    A series-level override reaches the turn prompt for a volume that

    inherits the series voice; opting out skips the tier and the bundled

    interview frame stands - the chat keys honour inherit_series_voice.

    """
    from app.kernel.contracts.models import Series

    novel = await _seed_novel()
    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title="Echo")
        session.add(series)
        await session.flush()
        await session.execute(
            text(
                "UPDATE novels SET series_id = :series_id, inherit_series_voice = true "
                "WHERE id = :novel_id"
            ),
            {"series_id": series.id, "novel_id": novel.id},
        )
        await session.commit()
        series_id = series.id
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            interviews.INTERVIEW_KEY,
            "SERIENINTERVIEW {{ transcript }}",
            None,
            series_id=series_id,
        )
        await session.commit()
    answer = json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False)
    first_provider = _StubProvider([answer])
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(first_provider))
    first_session = await _seed_session(novel)
    async with _client() as client:
        first = await client.post(
            f"/api/chat/sessions/{first_session}/turns", json={"text": "Sie heißt Mira."}
        )
    assert first.status_code == 200, first.text
    assert "SERIENINTERVIEW" in _user_prompt(first_provider.requests[0])

    async with Session() as session:
        await session.execute(
            text("UPDATE novels SET inherit_series_voice = false WHERE id = :novel_id"),
            {"novel_id": novel.id},
        )
        await session.commit()
    second_provider = _StubProvider([answer])
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(second_provider))
    second_session = await _seed_session(novel)
    async with _client() as client:
        second = await client.post(
            f"/api/chat/sessions/{second_session}/turns", json={"text": "Er heißt Bram."}
        )
    assert second.status_code == 200, second.text
    second_prompt = _user_prompt(second_provider.requests[0])
    assert "SERIENINTERVIEW" not in second_prompt
    assert "PURPOSE: entity-interview" in second_prompt


@pytest.mark.usefixtures("two_users")
async def test_fill_all_marks_only_the_alias_the_model_adds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fill-all appends one alias: only that alias is suggested, the writer's keeps its mark."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(aliases=["Die Wächterin"]))
    answer = json.dumps(
        {
            "reply": "Noch ein Name.",
            "slots": {"aliases": ["Die Wächterin", "Die Hüterin"]},
            "relations": [],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns",
            json={"text": "Alles vorschlagen lassen", "act": "fill-all"},
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert proposal["aliases"] == ["Die Wächterin", "Die Hüterin"]
    assert proposal["suggested"] == {
        "aliases": ["Die Hüterin"],
        "tags": [],
        "content": False,
    }


@pytest.mark.usefixtures("two_users")
async def test_a_turn_that_changes_nothing_keeps_the_proposal_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An answer with no slots leaves ``proposal`` null; it never becomes an empty object."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    provider = _StubProvider(
        [
            json.dumps(
                {"reply": "Erzähl mir mehr.", "slots": {}, "relations": []},
                ensure_ascii=False,
            )
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Ich weiß noch nichts."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 200
    assert response.json()["proposal"] is None
    assert detail.json()["proposal"] is None


@pytest.mark.usefixtures("two_users")
async def test_the_model_output_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Thirteen relations keep twelve; type and content cut; blank labels drop."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    answer = json.dumps(
        {
            "reply": "Alles, was ich habe.",
            "slots": {
                "aliases": ["", "   ", "Mira"],
                "tags": ["", "Wächterin"],
                "content": "x" * 10_050,
            },
            "relations": [{"target": f"Target {index}", "type": "r" * 100} for index in range(13)],
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(_StubProvider([answer])))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )

    assert response.status_code == 200
    proposal = response.json()["proposal"]
    assert len(proposal["relations"]) == 12
    assert all(len(relation["type"]) == 80 for relation in proposal["relations"])
    assert len(proposal["content"]) == 10_000
    assert proposal["aliases"] == ["Mira"]
    assert proposal["tags"] == ["Wächterin"]


@pytest.mark.usefixtures("two_users")
async def test_the_roster_cut_line_closes_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """More than 200 entities: the ROSTER block carries 200 lines and the cut line last."""
    novel = await _seed_novel()
    await _seed_entities(novel, 201)
    session_id = await _seed_session(novel)
    provider = _StubProvider(
        [json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False)]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )

    assert response.status_code == 200
    roster = _prompt_block(_user_prompt(provider.requests[0]), "ROSTER:", "REQUEST:")
    assert len(roster) == 201
    assert roster[0] == "Entity 000 (character; none)"
    assert roster[-1] == ROSTER_CUT_LINE


@pytest.mark.usefixtures("two_users")
async def test_the_prompt_carries_the_last_twenty_turns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Twenty stored turns: the 21st line is the writer's current turn, the first is gone."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    await _seed_turns(session_id, 20)
    provider = _StubProvider(
        [json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False)]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Jetzt."}
        )

    assert response.status_code == 200
    prompt = _user_prompt(provider.requests[0])
    turns = _prompt_block(prompt, "TURNS:", "ROSTER:")
    assert len(turns) == 20
    assert turns[0] == f"{USER_PREFIX}Turn 2"
    assert turns[-1] == f"{USER_PREFIX}Jetzt."
    assert f"{USER_PREFIX}Turn 1" not in turns


@pytest.mark.usefixtures("two_users")
async def test_a_turn_without_a_provider_answers_409_llm_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cascade with no serving tier is the named missing model, not a 502:
    the writer can fix it in Settings, and nothing was written."""

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> None:
        return None

    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    monkeypatch.setattr(chat_turns, "resolve_provider", missing)

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "llm-not-configured"}
    assert detail.json()["turns"] == []
    assert await _audit_rows() == []


@pytest.mark.usefixtures("two_users")
async def test_a_turn_for_a_disabled_user_answers_409_ai_disabled() -> None:
    """The user's own switch is not the missing model: the same door answers
    the new code, and nothing was written here either."""

    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()

    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns", json={"text": "Sie heißt Mira."}
        )
        detail = await client.get(f"/api/chat/sessions/{session_id}")

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "ai-disabled"}
    assert detail.json()["turns"] == []
    assert await _audit_rows() == []


@pytest.mark.usefixtures("two_users")
async def test_the_list_is_newest_first_per_state() -> None:
    """The open sessions lead, newest first; a newer closed one still follows them."""
    novel = await _seed_novel()
    ids = [await _seed_session(novel) for _ in range(3)]
    base = datetime(2026, 11, 1, 12, tzinfo=UTC)
    for offset, session_id in enumerate(ids):
        await _set_created_at(session_id, base + timedelta(minutes=offset))
    ended = await _seed_session(novel, closed=True)
    await _set_created_at(ended, base + timedelta(hours=1))

    async with _client() as client:
        response = await client.get("/api/chat/sessions", params={"novel_id": str(novel.id)})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [
        *(str(session_id) for session_id in reversed(ids)),
        str(ended),
    ]
    assert [item["closed_at"] is None for item in response.json()["items"]] == [
        True,
        True,
        True,
        False,
    ]


def _observe_interview(
    monkeypatch: pytest.MonkeyPatch, begin: BeginAttempts | None = None
) -> list[AuditedCall]:
    """Supply admission at the kernel seam and forward calls to the real owner."""
    calls: list[AuditedCall] = []

    async def admitted(
        *args: Any, audit: Callable[[AuditedCall], Awaitable[None]], **kwargs: Any
    ) -> Any:
        async def record(call: AuditedCall) -> None:
            calls.append(call)
            await audit(call)

        return await ask_structured(*args, audit=record, begin_attempt=begin, **kwargs)

    monkeypatch.setattr(chat_turns, "ask_structured", admitted)
    return calls


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
@pytest.mark.parametrize("stage", ["before-first", "before-correction", "after-receipt"])
async def test_interview_attempt_counts_only_proven_sends(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    """A cancelled interview books every attempted call before propagating the abort."""
    session_id = await _seed_session(await _seed_novel())
    before = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    first = uuid4()
    veto = asyncio.CancelledError("admission cancelled")
    begin = BeginAttempts(veto) if stage == "before-first" else BeginAttempts(first, veto)
    calls = _observe_interview(monkeypatch, begin)
    stub = _StubProvider(["kein JSON"])
    with chat_vendor() as vendor:
        adapter = OpenAIChatProvider(
            base_url=vendor.base_url, model="vendor-mini", api_key="test-key", request_timeout=5.0
        )
        provider = stub if stage == "before-correction" else adapter
        monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))
        received = vendor.hold_completions()

        async with Session() as session:
            service = interviews.InterviewService(session, LOCAL_USER_ID)
            task = asyncio.create_task(service.take_turn(session_id, TurnCreate(text="Mira")))
            if stage == "after-receipt":
                book = chat_turns.book_attempt

                async def interrupt_cleanup(**payload: Any) -> None:
                    # A second disconnect during the real write must neither
                    # interrupt it nor replace the original cancellation.
                    task.cancel("disconnect during cleanup")
                    await book(**payload)

                monkeypatch.setattr(chat_turns, "book_attempt", interrupt_cleanup)
                assert await asyncio.to_thread(received.wait, 5.0)
                assert len(vendor.received) == 1
                task.cancel()
            with pytest.raises(asyncio.CancelledError) as raised:
                await task
        assert len(vendor.received) == int(stage == "after-receipt")
    assert len(stub.requests) == int(stage == "before-correction")
    assert await _stored_turns(session_id) == []
    after = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    if stage != "after-receipt":
        assert raised.value is veto
    if stage == "before-first":
        assert calls == []
        assert _CAPTURED_BOOKINGS == []
        assert after == before
        return
    assert [call.dispatch for call in calls] == ["unknown"]
    assert [booking["attempt_id"] for booking in _CAPTURED_BOOKINGS] == [first]
    assert after.keys - before.keys == {first}
    booked = _CAPTURED_BOOKINGS[0]
    assert booked["status"] == "error"
    if stage == "before-correction":
        assert booked["error_code"] == "extraction-failed"
        assert after.usage_since(before) == (1, 1, 1, 1, 0, 0)
    else:
        assert raised.value is calls[0].failure
        assert booked["error_code"] == "provider-error"
        assert (booked["input_tokens"], booked["output_tokens"]) == (None, None)
        assert after.usage_since(before) == (1, 1, 0, 0, 1, 1)


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
@pytest.mark.parametrize("cancel_again", [False, True], ids=["await", "result"])
async def test_failed_interview_booking_preserves_the_original_cancellation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, cancel_again: bool
) -> None:
    """An absurd usage report books as unknown and must not replace the cancelled outcome."""
    session_id = await _seed_session(await _seed_novel())
    ready = asyncio.Event()

    class OversizedUsageProvider(_StubProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            self.requests.append(request)
            yield Usage(input_tokens=1, output_tokens=10**400)
            ready.set()
            await asyncio.Event().wait()

    provider = OversizedUsageProvider()

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return replace(
            await _resolving(provider)(session, user_id, task_key),
            kind="anthropic",
            model="priced",
            info=ModelInfo(
                context_window=None,
                max_output_tokens=None,
                input_price_per_mtok=1.0,
                output_price_per_mtok=1.0,
                supports_json_schema=False,
                supports_tools=False,
                supports_vision=False,
            ),
        )

    monkeypatch.setattr(chat_turns, "resolve_provider", resolve)
    calls = _observe_interview(monkeypatch)
    key = {"task_key": CHAT_KEY, "provider_kind": "anthropic", "model": "priced"}
    before = await account(LOCAL_USER_ID, **key)
    book = chat_turns.book_attempt
    writers: list[asyncio.Task[Any]] = []

    async def forward(**payload: Any) -> None:
        writer = asyncio.current_task()
        assert writer is not None
        writers.append(writer)
        if cancel_again:
            # Interrupt the wait as the writer fails, so cleanup must retrieve its result.
            turn.cancel("second disconnect")
        await book(**payload)

    monkeypatch.setattr(chat_turns, "book_attempt", forward)
    async with Session() as session:
        service = interviews.InterviewService(session, LOCAL_USER_ID)
        turn = asyncio.create_task(service.take_turn(session_id, TurnCreate(text="private turn")))
        await ready.wait()
        turn.cancel("original disconnect")
        with pytest.raises(asyncio.CancelledError) as raised:
            await turn
        assert len(writers) == 1 and writers[0].done()

    assert len(provider.requests) == len(calls) == 1
    assert raised.value is calls[0].failure
    assert [payload["attempt_id"] for payload in _CAPTURED_BOOKINGS] == [calls[0].attempt_id]
    after = await account(LOCAL_USER_ID, **key)
    assert after.usage_since(before) == (1, 1, 1, 0, 0, 1)
    assert after.keys - before.keys == {calls[0].attempt_id}
    assert await _stored_turns(session_id) == []
    failures = [r for r in caplog.records if r.getMessage() == "chat.ask audit failed"]
    assert failures == []
    assert "private turn" not in caplog.text
    assert "original disconnect" not in caplog.text
    assert "OverflowError" not in caplog.text


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
async def test_cancelled_interview_turn_books_its_sent_attempt_during_lock_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A turn cancelled while waiting for the session lock still books its call."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel)
    answer = json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False)
    provider = _StubProvider([answer, answer])
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))
    calls = _observe_interview(monkeypatch)
    before = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    original_lock = AssistantSessionRepository.lock
    a_holds = asyncio.Event()
    b_waits = asyncio.Event()
    release_a = asyncio.Event()
    entries = 0

    async def coordinated_lock(self: AssistantSessionRepository, target: UUID) -> Any:
        nonlocal entries
        entries += 1
        entry = entries
        if entry == 1:
            locked = await original_lock(self, target)
            a_holds.set()
            await release_a.wait()
            return locked
        b_waits.set()
        return await original_lock(self, target)

    monkeypatch.setattr(AssistantSessionRepository, "lock", coordinated_lock)
    async with Session() as first_session, Session() as second_session:
        service_a = interviews.InterviewService(first_session, LOCAL_USER_ID)
        service_b = interviews.InterviewService(second_session, LOCAL_USER_ID)
        task_a = asyncio.create_task(service_a.take_turn(session_id, TurnCreate(text="Erster.")))
        await a_holds.wait()
        task_b = asyncio.create_task(service_b.take_turn(session_id, TurnCreate(text="Zweiter.")))
        await b_waits.wait()
        task_b.cancel("disconnect during lock wait")
        with pytest.raises(asyncio.CancelledError) as raised:
            await task_b
        assert raised.value.args == ("disconnect during lock wait",)
        release_a.set()
        result_a = await task_a

    assert result_a.seq == 2
    assert result_a.reply == "Notiert."
    assert [call.dispatch for call in calls] == ["unknown", "unknown"]
    sent_by_b = calls[1]
    b_bookings = [b for b in _CAPTURED_BOOKINGS if b["attempt_id"] == sent_by_b.attempt_id]
    assert len(b_bookings) == 1
    assert b_bookings[0]["status"] == "ok"
    assert (b_bookings[0]["input_tokens"], b_bookings[0]["output_tokens"]) == (1, 1)
    after = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    assert after.keys - before.keys == {calls[0].attempt_id, sent_by_b.attempt_id}
    assert after.usage_since(before) == (2, 0, 2, 2, 0, 0)
    stored = await _stored_turns(session_id)
    assert [(turn.seq, turn.role, turn.text) for turn in stored] == [
        (1, "user", "Erster."),
        (2, "assistant", "Notiert."),
    ]


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
async def test_cancelled_interview_turn_books_the_rest_after_a_partial_booking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancel between two attempt bookings leaves both attempts booked once."""
    session_id = await _seed_session(await _seed_novel())
    before = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    provider = _StubProvider(
        [
            "kein JSON",
            json.dumps({"reply": "Notiert.", "slots": {}, "relations": []}, ensure_ascii=False),
        ]
    )
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))
    calls = _observe_interview(monkeypatch)
    recorded = chat_turns.book_attempt
    attempts = 0

    async def interrupt_between_bookings(**payload: Any) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            # The first attempt is durably booked; cancellation arrives before the second.
            raise asyncio.CancelledError("disconnect during booking")
        await recorded(**payload)

    monkeypatch.setattr(chat_turns, "book_attempt", interrupt_between_bookings)
    async with Session() as session:
        service = interviews.InterviewService(session, LOCAL_USER_ID)
        turn = asyncio.create_task(service.take_turn(session_id, TurnCreate(text="Mira")))
        with pytest.raises(asyncio.CancelledError) as raised:
            await turn

    assert raised.value.args == ("disconnect during booking",)
    assert len(provider.requests) == 2
    assert len(calls) == 2
    attempts_by_id = {call.attempt_id for call in calls}
    after = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    assert after.keys - before.keys == attempts_by_id
    assert after.usage_since(before) == (2, 1, 2, 2, 0, 0)
    assert await _stored_turns(session_id) == []


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
async def test_cancel_during_error_rollback_keeps_the_error_booking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancel during the refusal's rollback keeps its coded error booking, once."""
    novel = await _seed_novel()
    session_id = await _seed_session(novel, proposal=_proposal(name="Mira"))
    await _seed_suggestion(session_id, "Vielleicht Mira.")
    provider = _NewSuggestionProvider(session_id, "Vielleicht Jona.")
    monkeypatch.setattr(chat_turns, "resolve_provider", _resolving(provider))
    calls = _observe_interview(monkeypatch)
    before = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    turn: asyncio.Task[Any]

    async with Session() as session:
        service = interviews.InterviewService(session, LOCAL_USER_ID)
        original_rollback = type(session).rollback

        async def cancelling_rollback(db: Any, *args: Any, **kwargs: Any) -> None:
            if db is session and asyncio.current_task() is turn:
                # Cancellation arrives while the refusal branch rolls back.
                raise asyncio.CancelledError("disconnect during rollback")
            await original_rollback(db, *args, **kwargs)

        monkeypatch.setattr(type(session), "rollback", cancelling_rollback)
        turn = asyncio.create_task(
            service.take_turn(session_id, TurnCreate(text="", act="accept-suggestion"))
        )
        with pytest.raises(asyncio.CancelledError) as raised:
            await turn

    assert raised.value.args == ("disconnect during rollback",)
    assert [call.dispatch for call in calls] == ["unknown"]
    attempt_id = calls[0].attempt_id
    bookings = [b for b in _CAPTURED_BOOKINGS if b["attempt_id"] == attempt_id]
    assert bookings
    assert bookings[0]["status"] == "error"
    assert bookings[0]["error_code"] == "suggestion-mismatch"
    after = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    assert after.keys - before.keys == {attempt_id}
    assert after.usage_since(before) == (1, 1, 1, 1, 0, 0)


@pytest.mark.usefixtures("pinned_booking_day", "two_users")
async def test_interview_refusal_non_send_and_unknown_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only proof of a non-send exempts an attempt from the interview ledger."""
    session_id = await _seed_session(await _seed_novel())
    before = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    calls: list[AuditedCall] = []

    async def audit(call: AuditedCall) -> None:
        calls.append(call)

    veto = NotConfiguredError(ErrorCode.BUDGET_REFUSED, "the order refused the send")
    with chat_vendor() as vendor:
        adapter = OpenAIChatProvider(
            base_url=vendor.base_url, model="vendor-mini", api_key="test-key", request_timeout=5.0
        )
        with pytest.raises(NotConfiguredError) as raised:
            await ask_structured(
                adapter,
                "prompt",
                schema={},
                parse=parsing.parse_answer,
                audit=audit,
                begin_attempt=BeginAttempts(veto),
            )
        assert raised.value is veto
        assert calls == []
        assert vendor.received == []

    observed = _observe_interview(monkeypatch)
    breaking = ScriptedAnswers(ProviderTimeoutError())
    resolve = _resolving(breaking)
    monkeypatch.setattr(chat_turns, "resolve_provider", resolve)
    async with Session() as session:
        service = interviews.InterviewService(session, LOCAL_USER_ID)
        resolved = await resolve(session, LOCAL_USER_ID, CHAT_KEY)
        proven = AuditedCall(
            attempt_id=uuid4(), latency_ms=0, usage=None, dispatch="not_dispatched"
        )
        await service._record_calls([proven], resolved)  # pyright: ignore[reportPrivateUsage]
        assert _CAPTURED_BOOKINGS == []
        assert await account(LOCAL_USER_ID, task_key=CHAT_KEY) == before

        with pytest.raises(ProviderCallError):
            await service.take_turn(session_id, TurnCreate(text="Mira"))
    assert len(breaking.requests) == 1
    assert [call.dispatch for call in observed] == ["unknown"]
    assert observed[0].attempt_id == _CAPTURED_BOOKINGS[0]["attempt_id"]
    assert len(_CAPTURED_BOOKINGS) == 1
    after = await account(LOCAL_USER_ID, task_key=CHAT_KEY)
    assert after.keys - before.keys == {_CAPTURED_BOOKINGS[0]["attempt_id"]}
    assert after.usage_since(before) == (1, 1, 0, 0, 1, 1)
    assert await _stored_turns(session_id) == []
