"""The anonymous usage buckets, the opaque attempt ledger and the stream writer.

One provider attempt is booked into one daily anonymous bucket by
`book_attempt`; the per-attempt ledger holds only the attempt UUID, its owner
and booking time so a duplicate booking is a no-op. No prompt/answer text or
book/run/job/profile/prompt-key link is stored.
"""

import asyncio
from collections.abc import AsyncIterator  # noqa: TC003
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.kernel.db.base import Base
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.audit import ATTEMPT_KEY_RETENTION_DAYS, audited_stream, book_attempt
from app.kernel.llm.catalog import ModelInfo
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    IncompleteStreamError,
    ModelNotFoundError,
    ProviderAuthError,
    StreamTimeBudgetError,
    Usage,
)
from app.kernel.llm.models import LlmAttemptKey, LLMProvider, ProviderProfile
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.streaming import DONE_FRAME, answer_events
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

BUCKET_COLUMNS = {
    "user_id",
    "day",
    "task_key",
    "provider_kind",
    "model",
    "calls",
    "errors",
    "input_tokens",
    "input_tokens_unknown",
    "output_tokens",
    "output_tokens_unknown",
    "cost_usd",
    "priced_calls",
}
LEDGER_COLUMNS = {"attempt_id", "user_id", "created_at"}


@pytest.mark.usefixtures("schema")
def test_the_usage_bucket_and_ledger_tables_have_exactly_their_columns() -> None:
    tables = Base.metadata.tables
    assert "llm_calls" not in tables
    assert set(tables["llm_usage_daily"].columns.keys()) == BUCKET_COLUMNS
    assert set(tables["llm_attempt_keys"].columns.keys()) == LEDGER_COLUMNS
    assert set(tables["analysis_runs"].columns.keys()) >= {
        "usage_calls",
        "usage_errors",
        "usage_input_tokens",
        "usage_output_tokens",
        "usage_cost_usd",
        "usage_latency_ms",
    }
    assert {"last_error_code", "last_error_at"} <= set(tables["provider_profiles"].columns.keys())


@pytest.mark.usefixtures("schema")
def test_the_jobs_and_contracts_tables_are_still_registered() -> None:
    tables = Base.metadata.tables
    assert "jobs" in tables
    assert "novels" in tables
    assert "chapters" in tables


OWNER = uuid4()
REMOTE_URL = "https://api.vendor.example/v1"
ACME_TURBO = ModelInfo(
    context_window=100_000,
    max_output_tokens=4_096,
    input_price_per_mtok=3.0,
    output_price_per_mtok=15.0,
    supports_json_schema=True,
    supports_tools=True,
    supports_vision=False,
)


async def _bucket(
    *,
    user_id: UUID = OWNER,
    task_key: str = "knowledge.extract-entities",
    provider_kind: str = "fake",
    model: str = "fake",
    day: Any = None,
) -> Any:
    async with Session() as session:
        return (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens, input_tokens_unknown,"
                    " output_tokens, output_tokens_unknown, cost_usd, priced_calls"
                    " FROM llm_usage_daily WHERE user_id = :user_id AND day = :day"
                    " AND task_key = :task_key AND provider_kind = :provider_kind"
                    " AND model = :model"
                ),
                {
                    "user_id": user_id,
                    "day": day or datetime.now(UTC).date(),
                    "task_key": task_key,
                    "provider_kind": provider_kind,
                    "model": model,
                },
            )
        ).one()


async def _count(table: str) -> int:
    async with Session() as session:
        return int(await session.scalar(text(f"SELECT count(*) FROM {table}")))  # noqa: S608


async def _stored_usage_text() -> str:
    """Every value stored in both anonymous accounting tables, as one string."""
    async with Session() as session:
        return str(
            (
                await session.execute(
                    text(
                        "SELECT coalesce("
                        "(SELECT string_agg(row_to_json(t)::text, ' ') FROM llm_usage_daily t), ''"
                        ") || ' ' || coalesce("
                        "(SELECT string_agg(row_to_json(k)::text, ' ') FROM llm_attempt_keys k), ''"
                        ")"
                    )
                )
            ).scalar_one()
        )


@pytest.fixture
async def a_user(empty_tables: None) -> None:
    await seed_user(OWNER)


async def _make_profile(*, profile_id: UUID | None = None) -> tuple[UUID, UUID]:
    provider_id, chosen = uuid4(), profile_id or uuid4()
    async with Session() as session:
        session.add(
            LLMProvider(
                id=provider_id,
                user_id=OWNER,
                name="provider",
                kind="fake",
                base_url=None,
                api_key="",
            )
        )
        await session.flush()
        session.add(
            ProviderProfile(
                id=chosen,
                user_id=OWNER,
                name="model",
                provider_id=provider_id,
                model="fake",
            )
        )
        await session.commit()
    return chosen, provider_id


@pytest.mark.usefixtures("a_user")
async def test_book_attempt_is_idempotent_for_the_same_attempt_identifier() -> None:
    attempt = uuid4()
    for _ in range(2):
        await book_attempt(
            attempt_id=attempt,
            user_id=OWNER,
            task_key="knowledge.extract-entities",
            provider_kind="fake",
            model="fake",
            latency_ms=3,
            status="ok",
        )
    bucket = await _bucket()
    assert bucket.calls == 1
    assert bucket.errors == 0
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        ids = (
            (await session.execute(text("SELECT attempt_id FROM llm_attempt_keys"))).scalars().all()
        )
    assert ids == [attempt]


@pytest.mark.usefixtures("a_user")
async def test_each_new_attempt_identifier_books_its_own_bucket_increment() -> None:
    for _ in range(2):
        await book_attempt(
            attempt_id=uuid4(),
            user_id=OWNER,
            task_key="knowledge.extract-entities",
            provider_kind="fake",
            model="fake",
            latency_ms=3,
            status="ok",
        )
    bucket = await _bucket()
    assert bucket.calls == 2
    assert await _count("llm_attempt_keys") == 2


@pytest.mark.usefixtures("a_user")
async def test_failed_attempt_counts_individually_and_unknowns_stay_explicit() -> None:
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="error",
        error_code="provider-auth",
        kind="fake",
    )
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="fake",
        model="fake",
        latency_ms=4,
        status="ok",
        input_tokens=10,
        output_tokens=0,
        kind="fake",
    )
    bucket = await _bucket(task_key="chat.ask")
    assert bucket.calls == 2
    assert bucket.errors == 1
    assert bucket.input_tokens == 10
    assert bucket.input_tokens_unknown == 1
    assert bucket.output_tokens == 0
    assert bucket.output_tokens_unknown == 1
    assert bucket.priced_calls == 2
    assert bucket.cost_usd == 0.0


@pytest.mark.usefixtures("a_user")
async def test_priced_remote_attempt_accumulates_cost_and_coverage() -> None:
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="openai-chat",
        model="acme/turbo-3",
        latency_ms=120,
        status="ok",
        input_tokens=1_000,
        output_tokens=2_000,
        base_url=REMOTE_URL,
        kind="openai-chat",
        info=ACME_TURBO,
    )
    bucket = await _bucket(task_key="chat.ask", provider_kind="openai-chat", model="acme/turbo-3")
    assert bucket.calls == 1
    assert bucket.cost_usd == pytest.approx(0.033)
    assert bucket.priced_calls == 1
    assert bucket.input_tokens_unknown == 0


@pytest.mark.usefixtures("a_user")
async def test_an_unpriced_attempt_keeps_cost_coverage_zero_and_cost_unknown() -> None:
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="openai-chat",
        model="no-catalog-entry",
        latency_ms=10,
        status="ok",
        input_tokens=1_000,
        output_tokens=50,
        base_url=REMOTE_URL,
        kind="openai-chat",
        info=None,
    )
    bucket = await _bucket(
        task_key="chat.ask", provider_kind="openai-chat", model="no-catalog-entry"
    )
    assert bucket.cost_usd == 0.0
    assert bucket.priced_calls == 0


@pytest.mark.usefixtures("a_user")
async def test_profile_failure_mark_records_only_code_and_time_newest_wins() -> None:
    profile_id, _ = await _make_profile()
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="writing.continuation",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="error",
        error_code="model-not-found",
        profile_id=profile_id,
    )
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "model-not-found"
        first_at = profile.last_error_at
        assert first_at is not None

    # A clean call clears the code and moves the verdict time.
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="writing.continuation",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="ok",
        profile_id=profile_id,
    )
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code is None
        assert profile.last_error_at is not None
        assert profile.last_error_at >= first_at

    # A late-completing older attempt cannot overwrite a newer verdict.
    async with Session() as session:
        await session.execute(
            text(
                "UPDATE provider_profiles SET last_error_code = 'provider-auth',"
                " last_error_at = :future WHERE id = :id"
            ),
            {"future": datetime.now(UTC) + timedelta(hours=1), "id": profile_id},
        )
        await session.commit()
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="writing.continuation",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="error",
        error_code="unknown",
        profile_id=profile_id,
    )
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-auth"


@pytest.mark.usefixtures("a_user")
async def test_a_codeless_error_clears_the_profile_mark() -> None:
    profile_id, _ = await _make_profile()
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="writing.continuation",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="error",
        error_code="provider-auth",
        profile_id=profile_id,
    )
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="writing.continuation",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="error",
        error_code=None,
        profile_id=profile_id,
    )
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code is None


@pytest.mark.usefixtures("a_user")
async def test_booking_prunes_only_the_booking_users_expired_attempt_keys() -> None:
    other = uuid4()
    await seed_user(other)
    now = datetime.now(UTC)
    old, fresh, new = uuid4(), uuid4(), uuid4()
    other_old, other_fresh = uuid4(), uuid4()
    async with Session() as session:
        session.add_all(
            [
                LlmAttemptKey(
                    attempt_id=old,
                    user_id=OWNER,
                    created_at=now - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS + 1),
                ),
                LlmAttemptKey(
                    attempt_id=fresh,
                    user_id=OWNER,
                    created_at=now - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS - 1),
                ),
                LlmAttemptKey(
                    attempt_id=other_old,
                    user_id=other,
                    created_at=now - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS + 1),
                ),
                LlmAttemptKey(
                    attempt_id=other_fresh,
                    user_id=other,
                    created_at=now - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS - 1),
                ),
            ]
        )
        await session.commit()
    await book_attempt(
        attempt_id=new,
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="ok",
    )
    async with Session() as session:
        ids = set(
            (await session.execute(text("SELECT attempt_id FROM llm_attempt_keys"))).scalars().all()
        )
    assert ids == {fresh, new, other_old, other_fresh}
    # The other user's next booking prunes that user's own expired key only.
    await book_attempt(
        attempt_id=uuid4(),
        user_id=other,
        task_key="chat.ask",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="ok",
    )
    async with Session() as session:
        after = set(
            (await session.execute(text("SELECT attempt_id FROM llm_attempt_keys"))).scalars().all()
        )
    assert other_old not in after
    assert {fresh, new, other_fresh} <= after


@pytest.mark.usefixtures("a_user")
async def test_booking_stores_no_prompt_answer_or_subject_columns() -> None:
    await book_attempt(
        attempt_id=uuid4(),
        user_id=OWNER,
        task_key="chat.ask",
        provider_kind="fake",
        model="fake",
        latency_ms=3,
        status="ok",
        input_tokens=1,
        output_tokens=2,
    )
    async with Session() as session:
        for table in ("llm_usage_daily", "llm_attempt_keys"):
            columns = set(
                (
                    await session.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns"
                            " WHERE table_schema = 'public' AND table_name = :table"
                        ),
                        {"table": table},
                    )
                )
                .scalars()
                .all()
            )
            assert columns <= (BUCKET_COLUMNS if table == "llm_usage_daily" else LEDGER_COLUMNS)


class _ScriptedProvider:
    def __init__(
        self, events: tuple[CompletionEvent, ...], *, fail: Exception | None = None
    ) -> None:
        self.events = events
        self.fail = fail

    def describe(self) -> str:
        return "scripted"

    def configuration_problems(self) -> list[str]:
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        if self.fail is not None:
            raise self.fail
        for event in self.events:
            yield event

    async def list_models(self) -> list[str]:
        return []


def _resolved(
    provider: Any,
    *,
    profile_id: UUID | None = None,
    kind: str = "fake",
    model: str = "fake",
    base_url: str | None = None,
) -> ResolvedProvider:
    return ResolvedProvider(
        provider=provider,
        profile_id=profile_id,
        kind=kind,
        model=model,
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=base_url,
        api_key=None,
    )


@pytest.mark.usefixtures("a_user")
async def test_audited_stream_books_a_drained_call_as_ok_without_texts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG", logger="narrare")
    provider = _ScriptedProvider(
        (Delta(text="part "), Usage(input_tokens=3, output_tokens=2), DONE)
    )
    events = [
        event
        async for event in audited_stream(
            _resolved(provider),
            CompletionRequest.user("SECRET PROMPT"),
            user_id=OWNER,
            task_key="test.stream",
        )
    ]
    assert events[-1] is DONE
    bucket = await _bucket(task_key="test.stream")
    assert bucket.calls == 1
    assert bucket.errors == 0
    assert bucket.input_tokens == 3
    assert bucket.output_tokens == 2
    assert bucket.priced_calls == 1
    assert bucket.cost_usd == 0.0
    assert "SECRET PROMPT" not in await _stored_usage_text()
    assert "part " not in await _stored_usage_text()
    assert "test.stream: stream attempt ended (marker)" in caplog.messages


@pytest.mark.usefixtures("a_user")
@pytest.mark.parametrize("failure", [False, True], ids=["done", "error"])
async def test_the_terminal_frame_is_yielded_only_after_the_booking_committed(
    failure: bool,
) -> None:
    """The terminal frame is the barrier: when it is framed, the usage booking
    is already committed, so a reset after the stream cannot race a booking.

    Both endings are pinned: a clean provider done frame and the mid-stream
    failure frame. A regression that moved the booking behind the terminal
    frame (or into the response finalizer) would leave the bucket empty here.
    """

    class _FailingAfterDelta(_ScriptedProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            yield Delta(text="part ")
            raise RuntimeError("provider died mid-stream")

    provider = (
        _FailingAfterDelta((), fail=None)
        if failure
        else _ScriptedProvider((Delta(text="part "), Usage(3, 2), DONE))
    )
    framed = answer_events(
        audited_stream(
            _resolved(provider),
            CompletionRequest.user("SECRET PROMPT"),
            user_id=OWNER,
            task_key="test.stream",
        ),
        log="probe stream failed",
    )
    terminal = ""
    async for frame in framed:
        if frame == DONE_FRAME or frame.startswith("event: error\n"):
            terminal = frame
            bucket = await _bucket(task_key="test.stream")
            if failure:
                assert (bucket.calls, bucket.errors) == (1, 1)
            else:
                assert (bucket.calls, bucket.errors) == (1, 0)
                assert (bucket.input_tokens, bucket.output_tokens) == (3, 2)
            break
    if failure:
        assert terminal.startswith("event: error\n")
    else:
        assert terminal == DONE_FRAME
    await framed.aclose()


@pytest.mark.usefixtures("a_user")
async def test_audited_stream_records_ok_when_consumer_stops_at_done() -> None:
    provider = _ScriptedProvider((Delta(text="part "), DONE))
    stream = audited_stream(
        _resolved(provider),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    async for event in stream:
        if event is DONE:
            break
    await stream.aclose()
    bucket = await _bucket(task_key="test.stream")
    assert bucket.calls == 1 and bucket.errors == 0


@pytest.mark.usefixtures("a_user")
async def test_audited_stream_books_a_raising_call_by_closed_code(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG", logger="narrare")
    provider = _ScriptedProvider(
        (),
        fail=ValueError("reported usage field prompt_tokens sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"),
    )
    stream = audited_stream(
        _resolved(provider),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    with pytest.raises(ValueError):
        async for _ in stream:
            pass
    bucket = await _bucket(task_key="test.stream")
    assert bucket.calls == 1 and bucket.errors == 1
    stored = await _stored_usage_text()
    assert "sk-SENTINEL-KEY-18" not in stored
    assert "SENTINEL-PROSE-18" not in stored
    assert "prompt_tokens" not in stored
    assert "test.stream: stream attempt failed (unknown)" in caplog.messages
    assert not any("(aborted)" in message for message in caplog.messages)


@pytest.mark.usefixtures("a_user")
@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (ModelNotFoundError("glm-5.3"), "model-not-found"),
        (
            ProviderAuthError("the endpoint refused the credential (401): sk-SENTINEL-KEY-18"),
            "provider-auth",
        ),
    ],
)
async def test_a_typed_stream_failure_marks_the_profile_with_its_wire_code(
    failure: Exception, expected_code: str
) -> None:
    profile_id, _ = await _make_profile()
    provider = _ScriptedProvider((), fail=failure)
    stream = audited_stream(
        _resolved(provider, profile_id=profile_id),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    with pytest.raises(type(failure)):
        async for _ in stream:
            pass
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == expected_code
        assert profile.last_error_at is not None
    assert "sk-SENTINEL-KEY-18" not in await _stored_usage_text()


class _EndingWithoutDoneProvider(_ScriptedProvider):
    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        yield Delta(text="part ")
        yield Usage(input_tokens=3, output_tokens=2)


@pytest.mark.usefixtures("a_user")
async def test_an_incomplete_stream_books_once_with_a_code_and_marks_the_profile() -> None:
    """EOF without Done is a coded failure, booked once, with usage kept."""
    profile_id, _ = await _make_profile()
    provider = _EndingWithoutDoneProvider(())
    stream = audited_stream(
        _resolved(provider, profile_id=profile_id),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    with pytest.raises(IncompleteStreamError):
        async for _ in stream:
            pass
    bucket = await _bucket(task_key="test.stream")
    assert (bucket.calls, bucket.errors) == (1, 1)
    assert (bucket.input_tokens, bucket.output_tokens) == (3, 2)
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
        assert profile.last_error_at is not None


@pytest.mark.usefixtures("a_user")
async def test_a_time_budget_failure_books_once_with_its_usage_and_marks_the_profile() -> None:
    """A mid-stream budget expiry is booked once, with the usage already reported."""
    profile_id, _ = await _make_profile()

    class _BudgetAfterUsage(_ScriptedProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            for event in self.events:
                yield event
            raise StreamTimeBudgetError()

    provider = _BudgetAfterUsage((Delta(text="part "), Usage(input_tokens=3, output_tokens=2)))
    stream = audited_stream(
        _resolved(provider, profile_id=profile_id),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    with pytest.raises(StreamTimeBudgetError):
        async for _ in stream:
            pass
    bucket = await _bucket(task_key="test.stream")
    assert (bucket.calls, bucket.errors) == (1, 1)
    assert (bucket.input_tokens, bucket.output_tokens) == (3, 2)
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
        assert profile.last_error_at is not None


@pytest.mark.usefixtures("a_user")
async def test_a_consumer_abort_books_one_coded_error_attempt(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Closing a stream mid-answer explicitly closes the provider and books once."""
    caplog.set_level("DEBUG", logger="narrare")
    profile_id, _ = await _make_profile()
    closed = asyncio.Event()

    class _HangingProvider(_ScriptedProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            try:
                yield Delta(text="part ")
                await asyncio.Event().wait()
            finally:
                closed.set()

    stream = audited_stream(
        _resolved(_HangingProvider(()), profile_id=profile_id),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    async for event in stream:
        assert isinstance(event, Delta)
        break
    await stream.aclose()
    assert closed.is_set()
    bucket = await _bucket(task_key="test.stream")
    assert (bucket.calls, bucket.errors) == (1, 1)
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
    assert "test.stream: stream attempt ended (aborted)" in caplog.messages


@pytest.mark.usefixtures("a_user")
async def test_a_cancelled_stream_logs_aborted_and_books_one_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Task cancellation logs aborted, books one provider-error and propagates."""
    caplog.set_level("DEBUG", logger="narrare")
    profile_id, _ = await _make_profile()
    started = asyncio.Event()

    class _WaitingProvider(_ScriptedProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            started.set()
            await asyncio.Event().wait()
            yield DONE  # pragma: no cover — cancellation ends the wait

    async def consume() -> None:
        async for _ in audited_stream(
            _resolved(_WaitingProvider(()), profile_id=profile_id),
            CompletionRequest.user("SECRET PROMPT"),
            user_id=OWNER,
            task_key="test.stream",
        ):
            pass

    task = asyncio.create_task(consume())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    bucket = await _bucket(task_key="test.stream")
    assert (bucket.calls, bucket.errors) == (1, 1)
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
    assert "test.stream: stream attempt ended (aborted)" in caplog.messages


@pytest.mark.usefixtures("a_user")
async def test_an_answer_events_walkaway_closes_the_provider_transport_and_books_once() -> None:
    """A mid-answer walk-away closes the real HTTP transport and books one error."""
    profile_id, _ = await _make_profile()
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        provider = OpenAIChatProvider(
            base_url=vendor.base_url,
            model="vendor-mini",
            api_key="test-key",
            request_timeout=5.0,
        )
        framed = answer_events(
            audited_stream(
                _resolved(
                    provider,
                    profile_id=profile_id,
                    kind="openai-chat",
                    model="vendor-mini",
                    base_url=vendor.base_url,
                ),
                CompletionRequest.user("Hi"),
                user_id=OWNER,
                task_key="test.stream",
            ),
            log="probe stream failed",
        )
        frames: list[str] = []
        async for frame in framed:
            frames.append(frame)
            if '"delta"' in frame:
                break
        await framed.aclose()
        assert vendor.client_closed.wait(timeout=3.0)
    assert any('"delta"' in frame for frame in frames)
    bucket = await _bucket(task_key="test.stream", provider_kind="openai-chat", model="vendor-mini")
    assert (bucket.calls, bucket.errors) == (1, 1)
    assert await _count("llm_attempt_keys") == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"


@pytest.mark.usefixtures("a_user")
async def test_a_raise_after_done_is_an_error_not_a_contradiction() -> None:
    class RaisingAfterDone(_ScriptedProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            yield Delta(text="part ")
            yield DONE
            raise RuntimeError("sk-SENTINEL-KEY-18 SENTINEL-PROSE-18")

    stream = audited_stream(
        _resolved(RaisingAfterDone((), fail=None)),
        CompletionRequest.user("SECRET PROMPT"),
        user_id=OWNER,
        task_key="test.stream",
    )
    with pytest.raises(RuntimeError):
        async for _ in stream:
            pass
    bucket = await _bucket(task_key="test.stream")
    assert bucket.calls == 1 and bucket.errors == 1
    stored = await _stored_usage_text()
    assert "sk-SENTINEL-KEY-18" not in stored
    assert "SENTINEL-PROSE-18" not in stored


@pytest.mark.usefixtures("a_user")
async def test_stream_cost_follows_the_truth_table() -> None:
    async def cost_for(*, kind: str, model: str, base_url: str | None) -> tuple[float, int]:
        profile_id, _ = await _make_profile()
        provider = _ScriptedProvider(
            (Delta(text="x"), Usage(input_tokens=10, output_tokens=5), DONE)
        )
        events = [
            event
            async for event in audited_stream(
                _resolved(
                    provider, profile_id=profile_id, kind=kind, model=model, base_url=base_url
                ),
                CompletionRequest.user("SECRET PROMPT"),
                user_id=OWNER,
                task_key="test.cost",
            )
        ]
        assert events[-1] is DONE
        async with Session() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT cost_usd, priced_calls FROM llm_usage_daily"
                        " WHERE task_key = 'test.cost' AND model = :model"
                    ),
                    {"model": model},
                )
            ).one()
            await session.execute(text("DELETE FROM llm_usage_daily WHERE task_key = 'test.cost'"))
            await session.commit()
        return row.cost_usd, row.priced_calls

    fake = await cost_for(kind="fake", model="ghost-writer", base_url=None)
    assert fake == (0.0, 1)
    unknown = await cost_for(
        kind="openai-chat", model="no-catalog-entry-for-this-test", base_url=REMOTE_URL
    )
    assert unknown == (0.0, 0)
    local = await cost_for(
        kind="openai-chat", model="no-catalog-entry-for-this-test", base_url="http://127.0.0.1:9/v1"
    )
    assert local == (0.0, 1)
