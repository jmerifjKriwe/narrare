"""The capability start-up hook runner: order, unwind and failure tolerance.

Hooks start in registry order and stop in reverse. A failed start unwinds
the hooks already started and re-raises; a failed stop is logged and never
stops the unwinding (or a shutdown) from reaching the remaining hooks.
"""

import asyncio

import pytest

from app.kernel.db.session import Session
from app.kernel.startup import StartupContext, StartupHook, start_hooks, stop_hooks


@pytest.fixture
def ctx() -> StartupContext:
    # The fakes never open a session, so the real factory is a throwaway here.
    return StartupContext(session_factory=Session)


def fake_hook(
    capability_id: str,
    calls: list[str],
    fail_start: bool = False,
    fail_stop: bool = False,
) -> StartupHook:
    async def start(_ctx: StartupContext) -> None:
        if fail_start:
            raise RuntimeError(capability_id)
        calls.append(f"start:{capability_id}")

    async def stop(_ctx: StartupContext) -> None:
        calls.append(f"stop:{capability_id}")
        if fail_stop:
            raise RuntimeError(capability_id)

    return StartupHook(capability_id, start, stop)


async def test_starts_in_registry_order_and_returns_started(ctx: StartupContext) -> None:
    calls: list[str] = []
    started = await start_hooks([fake_hook("a", calls), fake_hook("b", calls)], ctx)
    assert calls == ["start:a", "start:b"]
    assert [h.capability_id for h in started] == ["a", "b"]


async def test_start_failure_unwinds_reverse_and_propagates(ctx: StartupContext) -> None:
    calls: list[str] = []
    hooks = [fake_hook("a", calls), fake_hook("b", calls, fail_start=True), fake_hook("c", calls)]
    with pytest.raises(RuntimeError, match="b"):
        await start_hooks(hooks, ctx)
    assert calls == ["start:a", "stop:a"]


async def test_unwind_continues_when_a_stop_raises(ctx: StartupContext) -> None:
    calls: list[str] = []
    hooks = [fake_hook("a", calls, fail_stop=True), fake_hook("b", calls, fail_start=True)]
    with pytest.raises(RuntimeError, match="b"):
        await start_hooks(hooks, ctx)
    assert calls == ["start:a", "stop:a"]


async def test_stop_hooks_reverse_order_and_continues_past_failures(ctx: StartupContext) -> None:
    calls: list[str] = []
    hooks = [fake_hook("a", calls), fake_hook("b", calls, fail_stop=True), fake_hook("c", calls)]
    await stop_hooks(hooks, ctx)  # must not raise
    assert calls == ["stop:c", "stop:b", "stop:a"]


def _hanging_stop_hook(
    capability_id: str,
    calls: list[str],
    entered: asyncio.Event,
    release: asyncio.Event,
) -> StartupHook:
    async def start(_ctx: StartupContext) -> None:
        calls.append(f"start:{capability_id}")

    async def stop(_ctx: StartupContext) -> None:
        calls.append(f"stop:{capability_id}")
        entered.set()
        await release.wait()

    return StartupHook(capability_id, start, stop)


async def test_cancellation_during_start_unwinds_started_hooks(ctx: StartupContext) -> None:
    calls: list[str] = []
    b_entered = asyncio.Event()

    async def b_start(_ctx: StartupContext) -> None:
        b_entered.set()
        await asyncio.Event().wait()

    async def b_stop(_ctx: StartupContext) -> None:
        calls.append("stop:b")

    hooks = [fake_hook("a", calls), StartupHook("b", b_start, b_stop)]
    task = asyncio.create_task(start_hooks(hooks, ctx))
    await asyncio.wait_for(b_entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    # A started, so A unwound; B never finished starting, so B's stop never ran.
    assert calls == ["start:a", "stop:a"]


async def test_external_cancellation_during_stop_runs_remaining_stops(
    ctx: StartupContext,
) -> None:
    calls: list[str] = []
    entered = asyncio.Event()
    release = asyncio.Event()
    hooks = [fake_hook("a", calls), _hanging_stop_hook("b", calls, entered, release)]
    task = asyncio.create_task(stop_hooks(hooks, ctx))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert calls == ["stop:b", "stop:a"]


async def test_cancellation_during_unwind_stop_preserves_original_failure(
    ctx: StartupContext,
) -> None:
    calls: list[str] = []
    entered = asyncio.Event()
    release = asyncio.Event()
    hooks = [
        fake_hook("a", calls),
        _hanging_stop_hook("b", calls, entered, release),
        fake_hook("c", calls, fail_start=True),
    ]
    task = asyncio.create_task(start_hooks(hooks, ctx))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    release.set()
    with pytest.raises(RuntimeError, match="c"):
        await task
    assert calls == ["start:a", "start:b", "stop:b", "stop:a"]


async def test_stop_hook_raising_cancelled_error_itself_is_a_stop_failure(
    ctx: StartupContext,
) -> None:
    # The task is not being cancelled (cancelling() == 0): the hook raised
    # CancelledError as its own result. That is an ordinary stop failure —
    # logged, remaining stops run, stop_hooks does not raise for it.
    calls: list[str] = []

    async def b_stop(_ctx: StartupContext) -> None:
        calls.append("stop:b")
        raise asyncio.CancelledError

    hooks = [fake_hook("a", calls), StartupHook("b", None, b_stop)]
    await stop_hooks(hooks, ctx)  # must not raise
    assert calls == ["stop:b", "stop:a"]


async def test_start_hook_raising_cancelled_error_itself_unwinds(ctx: StartupContext) -> None:
    calls: list[str] = []

    async def b_start(_ctx: StartupContext) -> None:
        raise asyncio.CancelledError

    hooks = [fake_hook("a", calls), StartupHook("b", b_start, None)]
    with pytest.raises(asyncio.CancelledError):
        await start_hooks(hooks, ctx)
    assert calls == ["start:a", "stop:a"]


async def test_external_cancellation_overlapping_a_failing_stop_still_propagates(
    ctx: StartupContext,
) -> None:
    # Same-tick ordering: B's stop becomes runnable and raises, but the
    # surrounding task is cancelled before it resumes, so the delivery
    # overlaps B finishing with an ordinary Exception. The failure is
    # B's (logged, remaining stops run), and the external cancellation
    # must still propagate from stop_hooks after cleanup — tracked by
    # the cancelling() count rising during B's stop, not by which task
    # happened to complete first.
    calls: list[str] = []
    entered = asyncio.Event()
    go = asyncio.Event()

    async def b_stop(_ctx: StartupContext) -> None:
        calls.append("stop:b")
        entered.set()
        await go.wait()
        raise RuntimeError("b")

    hooks = [fake_hook("a", calls), StartupHook("b", None, b_stop)]
    task = asyncio.create_task(stop_hooks(hooks, ctx))
    await asyncio.wait_for(entered.wait(), timeout=5)
    # No await between set() and cancel(): both wakeups are queued before
    # the loop resumes either task, B first (it raises), then the
    # cancellation delivery into the shielded await.
    go.set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert calls == ["stop:b", "stop:a"]
