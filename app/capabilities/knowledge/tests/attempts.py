"""The booking contract of both structured knowledge tasks."""

import asyncio
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from app.capabilities.knowledge import audit_booking
from app.capabilities.knowledge.audit_booking import book_audited_call
from app.capabilities.knowledge.usage_snapshot import RunUsageAccumulator, RunUsageSnapshot
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.contract import ProviderTimeoutError
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.structured import AuditedCall, ask_structured
from app.kernel.testing.attempts import BeginAttempts, BookingSpy, ScriptedAnswers, account
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.kernel.llm.contract import TextProvider
    from app.kernel.llm.resolution import ResolvedProvider


@pytest.fixture
def bookings(monkeypatch: pytest.MonkeyPatch) -> BookingSpy:
    """Capture and forward each knowledge booking, including worker retries."""
    spy = BookingSpy()
    monkeypatch.setattr(audit_booking, "book_attempt", spy)
    return spy


async def check_structured_attempts(
    *,
    task_key: str,
    parse: Callable[[str], object],
    resolve: Callable[[TextProvider], ResolvedProvider],
    malformed: ScriptedAnswers,
    spy: BookingSpy,
) -> None:
    """Compare the run usage, actual attempts and committed ledger after each ending."""
    calls: list[AuditedCall] = []
    accumulator = RunUsageAccumulator()

    async def ask(provider: TextProvider, begin: BeginAttempts | None = None) -> None:
        resolved = resolve(provider)

        async def audit(call: AuditedCall) -> None:
            calls.append(call)
            await book_audited_call(
                call, resolved, user_id=LOCAL_USER_ID, task_key=task_key, accumulator=accumulator
            )

        await ask_structured(
            provider, "prompt", schema={}, parse=parse, audit=audit, begin_attempt=begin
        )

    before = await account(LOCAL_USER_ID, task_key=task_key)
    empty = RunUsageSnapshot(0, 0, None, None, None, None)
    # A proven non-send has an identity and reaches the owner, unlike a veto.
    await book_audited_call(
        AuditedCall(attempt_id=uuid4(), latency_ms=0, usage=None, dispatch="not_dispatched"),
        resolve(malformed),
        user_id=LOCAL_USER_ID,
        task_key=task_key,
        accumulator=accumulator,
    )
    assert accumulator.snapshot() == empty
    assert spy.payloads == []
    assert await account(LOCAL_USER_ID, task_key=task_key) == before

    with chat_vendor() as vendor:
        adapter = OpenAIChatProvider(
            base_url=vendor.base_url, model="vendor-mini", api_key="test-key", request_timeout=5.0
        )
        for veto in (
            NotConfiguredError(ErrorCode.BUDGET_REFUSED, "the order refused the send"),
            asyncio.CancelledError(),
        ):
            with pytest.raises(type(veto)) as raised:
                await ask(adapter, BeginAttempts(veto))
            assert raised.value is veto
            assert calls == []
            assert accumulator.snapshot() == empty
        assert vendor.received == []
        assert spy.payloads == []
        assert await account(LOCAL_USER_ID, task_key=task_key) == before

        first = uuid4()
        with pytest.raises(asyncio.CancelledError):
            await ask(malformed, BeginAttempts(first, asyncio.CancelledError()))
        assert len(malformed.requests) == 1
        assert calls[0].parse_error is not None
        assert spy.ids == [first]
        after_first = await account(LOCAL_USER_ID, task_key=task_key)
        assert after_first.keys - before.keys == {first}
        assert after_first.usage_since(before) == (1, 1, 0, 0, 1, 1)
        assert _run_usage(accumulator) == (1, 1, None, None)

        # A failed first __anext__ is still an entered provider.
        breaking = ScriptedAnswers(ProviderTimeoutError())
        accumulator = RunUsageAccumulator()
        with pytest.raises(ProviderTimeoutError):
            await ask(breaking)
        assert len(breaking.requests) == 1
        after_break = await account(LOCAL_USER_ID, task_key=task_key)
        assert after_break.keys - after_first.keys == {spy.ids[1]}
        assert after_break.usage_since(after_first) == (1, 1, 0, 0, 1, 1)
        assert _run_usage(accumulator) == (1, 1, None, None)

        received = vendor.hold_completions()
        accumulator = RunUsageAccumulator()
        task = asyncio.create_task(ask(adapter))
        assert await asyncio.to_thread(received.wait, 5.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(vendor.received) == 1
        after_cancel = await account(LOCAL_USER_ID, task_key=task_key)
        assert after_cancel.keys - after_break.keys == {spy.ids[2]}
        assert after_cancel.usage_since(after_break) == (1, 1, 0, 0, 1, 1)
        assert _run_usage(accumulator) == (1, 1, None, None)
    assert [call.dispatch for call in calls] == ["unknown"] * 3
    assert spy.ids == [call.attempt_id for call in calls]
    assert len(set(spy.ids)) == 3


def _run_usage(accumulator: RunUsageAccumulator) -> tuple[object, ...]:
    snapshot = accumulator.snapshot()
    return (snapshot.calls, snapshot.errors, snapshot.input_tokens, snapshot.output_tokens)
