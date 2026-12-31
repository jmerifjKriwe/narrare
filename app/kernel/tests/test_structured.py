"""Structured answers: demand JSON, repair it, retry once, then fail with the reason.

Driven end to end through a stub provider — the one boundary a test may fake.
"""

import asyncio
from json import loads
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.audit import book_attempt
from app.kernel.llm.contract import Delta, IncompleteStreamError, Usage, error_code
from app.kernel.llm.models import LLMProvider, ProviderProfile
from app.kernel.llm.structured import (
    CORRECTION_MESSAGE_ALLOWANCE,
    AuditedCall,
    MalformedAnswerError,
    ask_structured,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.kernel.llm.contract import CompletionEvent, CompletionRequest
    from app.kernel.llm.execution.policy import AttemptObserver

SCHEMA: dict[str, object] = {"type": "array", "items": {"type": "string"}}


def parse_items(answer: str) -> list[str]:
    """The test's contract: a JSON array of strings, nothing else.

    A decode failure becomes the same actionable message a real parse function
    gives — the reason the user ends up reading in ``Job.error``.
    """
    try:
        data = cast("object", loads(answer))
    except ValueError as error:
        raise ValueError("not a JSON array of strings") from error
    if not isinstance(data, list):
        raise ValueError("not a JSON array of strings")
    items: list[str] = []
    for item in cast("list[object]", data):
        if not isinstance(item, str):
            raise ValueError("not a JSON array of strings")
        items.append(item)
    return items


class StubProvider:
    """A TextProvider that answers from a script and records what it was asked."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """One line, as the protocol asks."""
        return "stub"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with the next scripted line."""
        self.requests.append(request)
        yield Delta(self.answers.pop(0))
        yield Usage(input_tokens=1, output_tokens=1)

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


def _audit_into(calls: list[AuditedCall]):
    async def audit(call: AuditedCall) -> None:
        calls.append(call)

    return audit


async def test_ask_structured_returns_an_object() -> None:
    provider = StubProvider(['{"reply": "ok"}'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema={"type": "object"},
        parse=loads,
        audit=_audit_into(calls),
    ) == {"reply": "ok"}

    assert len(provider.requests) == 1
    assert provider.requests[0].response_schema == {"type": "object"}
    assert len(calls) == 1


async def test_ask_structured_returns_none_when_the_answer_is_null() -> None:
    # None is a legitimate parse result, not the failure signal: one call, one
    # audit, nothing retried.
    provider = StubProvider(["null"])
    calls: list[AuditedCall] = []

    assert (
        await ask_structured(
            provider,
            "prompt",
            schema={"type": "null"},
            parse=loads,
            audit=_audit_into(calls),
        )
        is None
    )

    assert len(provider.requests) == 1
    assert provider.requests[0].response_schema == {"type": "null"}
    assert len(calls) == 1


async def test_a_valid_answer_parses_with_one_call_and_one_audit() -> None:
    provider = StubProvider(['["a", "b"]'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse_items,
        audit=_audit_into(calls),
    ) == ["a", "b"]

    assert len(provider.requests) == 1
    assert provider.requests[0].response_schema == SCHEMA
    assert len(calls) == 1
    assert calls[0].parse_error is None


async def test_a_repairable_answer_needs_no_retry() -> None:
    # Python's parser rejects the trailing comma; json_repair fixes it, and a
    # second provider call would be money for nothing.
    provider = StubProvider(['["a", "b",]'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse_items,
        audit=_audit_into(calls),
    ) == ["a", "b"]

    assert len(provider.requests) == 1
    assert len(calls) == 1


async def test_an_unrepairable_answer_is_retried_once_with_the_error() -> None:
    provider = StubProvider(["this is prose, not JSON {{", '["a"]'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse_items,
        audit=_audit_into(calls),
    ) == ["a"]

    assert len(provider.requests) == 2
    retry = provider.requests[1]
    assert retry.response_schema == SCHEMA
    assert len(retry.messages) == 2
    assert retry.messages[0].content == "prompt"
    assert "invalid" in retry.messages[1].content
    assert "not a JSON array of strings" in retry.messages[1].content
    assert len(calls) == 2


async def test_a_second_failure_raises_with_the_parse_reason() -> None:
    provider = StubProvider(["this is prose, not JSON {{", "and again, prose"])
    calls: list[AuditedCall] = []

    with pytest.raises(MalformedAnswerError) as raised:
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
        )

    assert "not a JSON array of strings" in str(raised.value)
    assert len(provider.requests) == 2
    assert len(calls) == 2


async def test_ask_structured_sends_the_output_limit_on_first_and_retry_requests() -> None:
    provider = StubProvider(["this is prose, not JSON {{", '["a"]'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse_items,
        audit=_audit_into(calls),
        max_tokens=777,
    ) == ["a"]

    assert [request.max_tokens for request in provider.requests] == [777, 777]


async def test_ask_structured_without_a_limit_uses_the_safe_default() -> None:
    from app.kernel.llm.models import DEFAULT_MAX_TOKENS

    provider = StubProvider(['["a"]'])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse_items,
        audit=_audit_into(calls),
    ) == ["a"]

    assert provider.requests[0].max_tokens == DEFAULT_MAX_TOKENS


async def test_every_structured_attempt_has_its_own_attempt_identifier() -> None:
    provider = StubProvider(["this is prose, not JSON {{", "and again, prose"])
    calls: list[AuditedCall] = []

    with pytest.raises(MalformedAnswerError):
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
        )

    assert len(calls) == 2
    assert len({call.attempt_id for call in calls}) == 2


async def test_a_long_parse_reason_is_bounded_in_the_retry_correction() -> None:
    """The retry correction is bounded so the budget can reserve it deterministically."""
    long_reason = "x" * 5_000

    def parse(answer: str) -> list[str]:
        if answer == "fix":
            return ["fixed"]
        raise ValueError(long_reason)

    provider = StubProvider(["bad", "fix"])
    calls: list[AuditedCall] = []

    assert await ask_structured(
        provider,
        "prompt",
        schema=SCHEMA,
        parse=parse,
        audit=_audit_into(calls),
    ) == ["fixed"]

    correction = provider.requests[1].messages[1].content
    assert len(correction) <= CORRECTION_MESSAGE_ALLOWANCE
    assert "x" * 500 not in correction


class _RaisingProvider(StubProvider):
    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.requests.append(request)
        raise RuntimeError("the provider died")
        yield Delta("")  # pragma: no cover — the raise above makes this unreachable


async def test_a_raising_attempt_is_audited_with_its_attempt_identifier() -> None:
    provider = _RaisingProvider([])
    calls: list[AuditedCall] = []

    with pytest.raises(RuntimeError, match="the provider died"):
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
            max_tokens=512,
        )

    assert len(calls) == 1
    assert calls[0].attempt_id is not None
    assert isinstance(calls[0].failure, RuntimeError)
    assert "the provider died" in str(calls[0].failure)


class _IncompleteProvider(StubProvider):
    """Reports an input count from a markerless stream, then raises incomplete."""

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.requests.append(request)
        yield Delta("partial")
        yield Usage(input_tokens=7, output_tokens=None)
        raise IncompleteStreamError


async def test_an_incomplete_stream_is_audited_with_its_partial_usage_and_reason() -> None:
    """An adapter's incomplete EOF propagates as its typed error and audits once."""
    provider = _IncompleteProvider([])
    calls: list[AuditedCall] = []

    with pytest.raises(IncompleteStreamError) as raised:
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
            max_tokens=512,
        )

    assert len(calls) == 1
    assert calls[0].attempt_id is not None
    assert isinstance(calls[0].failure, IncompleteStreamError)
    assert raised.value.reason == calls[0].failure.reason
    assert calls[0].usage == Usage(input_tokens=7, output_tokens=None)


class _CancellingProvider(StubProvider):
    """Fails the chosen attempt with cancellation, as a shutting-down worker does."""

    def __init__(self, answers: list[str], *, cancel_on: int) -> None:
        super().__init__(answers)
        self.cancel_on = cancel_on

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.requests.append(request)
        if len(self.requests) == self.cancel_on:
            raise asyncio.CancelledError()
        yield Delta(self.answers.pop(0))
        yield Usage(input_tokens=1, output_tokens=1)


@pytest.mark.parametrize("cancel_on", [1, 2], ids=["first-attempt", "retry-attempt"])
async def test_a_cancelled_attempt_is_audited_then_propagated(cancel_on: int) -> None:
    """Cancellation audits that attempt under its id and leaves the retry id distinct."""
    provider = _CancellingProvider(
        ["this is prose, not JSON {{"] if cancel_on == 2 else [], cancel_on=cancel_on
    )
    calls: list[AuditedCall] = []

    with pytest.raises(asyncio.CancelledError):
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
        )

    assert len(calls) == cancel_on
    assert len({call.attempt_id for call in calls}) == cancel_on
    assert isinstance(calls[-1].failure, asyncio.CancelledError)
    assert isinstance(calls[-1].failure, asyncio.CancelledError)


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_a_cancelled_attempt_books_its_error_row() -> None:
    """Cancellation books provider-error and marks the profile, then propagates."""
    owner = uuid4()
    await seed_user(owner)
    provider_row, profile_row = uuid4(), uuid4()
    async with Session() as session:
        session.add(
            LLMProvider(
                id=provider_row,
                user_id=owner,
                name="provider",
                kind="fake",
                base_url=None,
                api_key="",
            )
        )
        await session.flush()
        session.add(
            ProviderProfile(
                id=profile_row,
                user_id=owner,
                name="model",
                provider_id=provider_row,
                model="stub",
            )
        )
        await session.commit()
    started = asyncio.Event()

    class _HangingProvider(StubProvider):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            self.requests.append(request)
            started.set()
            await asyncio.Event().wait()
            yield Delta("")  # pragma: no cover — cancellation ends the wait

    provider = _HangingProvider([])
    calls: list[AuditedCall] = []

    async def audit(call: AuditedCall) -> None:
        calls.append(call)
        assert call.failure is not None
        await book_attempt(
            attempt_id=call.attempt_id,
            user_id=owner,
            task_key="knowledge.extract-entities",
            provider_kind="fake",
            model="stub",
            latency_ms=call.latency_ms,
            status="error",
            error_code=str(error_code(call.failure)),
            profile_id=profile_row,
            kind="fake",
        )

    task = asyncio.create_task(
        ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=audit,
        )
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(calls) == 1
    assert isinstance(calls[0].failure, asyncio.CancelledError)
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_row)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
        assert profile.last_error_at is not None
        key_id = await session.scalar(text("SELECT attempt_id FROM llm_attempt_keys"))
        bucket = (
            await session.execute(
                text("SELECT calls, errors FROM llm_usage_daily WHERE task_key = :task_key"),
                {"task_key": "knowledge.extract-entities"},
            )
        ).one()
    assert key_id == calls[0].attempt_id
    assert (bucket.calls, bucket.errors) == (1, 1)


class _PartialUsageProvider(StubProvider):
    """Reports input usage, then dies before any output count arrives."""

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.requests.append(request)
        yield Delta("partial")
        yield Usage(input_tokens=7, output_tokens=None)
        raise RuntimeError("the provider died after reporting input tokens")


async def test_a_raising_attempt_keeps_usage_reported_before_the_failure() -> None:
    """The partial usage survives the provider exception into the audited attempt."""
    provider = _PartialUsageProvider([])
    calls: list[AuditedCall] = []

    with pytest.raises(RuntimeError, match="after reporting input tokens"):
        await ask_structured(
            provider,
            "prompt",
            schema=SCHEMA,
            parse=parse_items,
            audit=_audit_into(calls),
        )

    assert len(calls) == 1
    assert calls[0].usage == Usage(input_tokens=7, output_tokens=None)
