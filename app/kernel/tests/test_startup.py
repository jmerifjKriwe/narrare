"""The capability start-up hook runner: order, unwind and failure tolerance.

Hooks start in registry order and stop in reverse. A failed start unwinds
the hooks already started and re-raises; a failed stop is logged and never
stops the unwinding (or a shutdown) from reaching the remaining hooks.
"""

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
