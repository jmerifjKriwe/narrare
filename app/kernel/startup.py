"""Capability start-up hooks: the runner the lifespan drives.

A capability may declare ``app/capabilities/<id>/startup.py`` exporting
async ``start(ctx)`` and/or async ``stop(ctx)``; the API layer collects
those into ``StartupHook`` values over the generated registry and
this module runs them. Hooks receive a ``StartupContext`` — today
only the async session factory — never the FastAPI app.

Starts run in registry order and a failed start unwinds the hooks
already started before the error propagates: a silently unstarted
resource or loop is worse than a failed boot. Stops run in reverse
order; a failed stop is logged and never stops the remaining stops.

Cancellation is deferred, never dropped. If the task running the
hooks is cancelled during a start or a stop, the remaining cleanup
still runs — each stop shielded and retried until it actually
finishes — and only then does the original exception (or, from
``stop_hooks``, a ``CancelledError``) propagate. A hook that raises
``CancelledError`` on its own while the surrounding task is not
being cancelled (``task.cancelling() == 0``) is that hook's own
failure result, not external cancellation: a stop hook doing so is
logged like any stop failure, and a start hook doing so unwinds the
already-started hooks like any start failure.
"""

import asyncio
import dataclasses
import logging
from collections.abc import Awaitable, Callable, Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: TC002  the dataclass field evaluates

logger = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class StartupContext:
    session_factory: async_sessionmaker[AsyncSession]


HookFn = Callable[["StartupContext"], Awaitable[None]]


@dataclasses.dataclass(frozen=True)
class StartupHook:
    capability_id: str
    start: HookFn | None = None
    stop: HookFn | None = None


async def _run_stop_hook(
    hook: StartupHook, ctx: StartupContext
) -> tuple[BaseException | None, bool]:
    """Run one stop hook to completion, shielded from external cancellation.

    Returns ``(failure, external_cancelled)``: ``failure`` is the
    exception the hook itself raised — an ``Exception``, or a
    ``CancelledError`` raised as the hook's own result while the
    surrounding task was not being cancelled — or ``None`` on success.
    ``external_cancelled`` is True when the surrounding task's
    ``cancelling()`` count rose above its entry baseline while this
    stop ran. The count is tracked independently of the hook's
    outcome, so a same-tick race — the inner stop finishing (success,
    an ``Exception``, or its own ``CancelledError``) as the outer
    cancellation lands — still records the external cancellation on
    every exit path, while cancellation already pending on entry
    (baseline already raised) does not count, and a hook's own
    ``CancelledError`` with no count rise stays a hook failure. When
    cancellation arrives while the inner task is still running, the
    shielded await is retried until the stop actually finishes, and
    the caller defers re-raising ``CancelledError`` until every stop
    has run.

    The task's cancellation count is deliberately left untouched (no
    ``uncancel()``): the cancellation is deferred, not suppressed, so
    the task still ends cancelled when the caller re-raises, and
    scopes that own the cancellation (``asyncio.timeout``, anyio)
    keep consistent bookkeeping. A hook raising any other
    ``BaseException`` propagates unchanged.
    """
    stop = hook.stop
    if stop is None:
        return None, False

    async def run_stop() -> None:
        await stop(ctx)

    inner = asyncio.create_task(run_stop())
    # External cancellation delivered to the surrounding task during this
    # stop shows up as cancelling() rising above this entry baseline,
    # whatever the inner outcome. The retry flag covers a delivery that a
    # cancelling scope has since uncancel()ed back to the baseline.
    task = asyncio.current_task()
    entry_cancelling = task.cancelling() if task is not None else 0
    retried_after_cancel = False

    def external_cancelled() -> bool:
        return retried_after_cancel or (task is not None and task.cancelling() > entry_cancelling)

    while True:
        try:
            await asyncio.shield(inner)
            return None, external_cancelled()
        except asyncio.CancelledError as exc:
            if not inner.done():
                retried_after_cancel = True
                continue
            if inner.cancelled():
                return exc, external_cancelled()
            # Inner finished in the same tick outer cancellation was
            # delivered: its own outcome wins for this hook, and the
            # count check above still records the external delivery.
            inner_exc = inner.exception()
            if inner_exc is not None:
                return inner_exc, external_cancelled()
            return None, external_cancelled()
        except Exception as exc:  # returned as the hook's failure, logged by the caller
            return exc, external_cancelled()


async def start_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> list[StartupHook]:
    """Start hooks in order, unwinding in reverse on any failure.

    The catch is ``BaseException``, not ``Exception``: cancellation
    (external, or a start hook raising ``CancelledError`` as its own
    result) during a later start must still unwind the hooks already
    started — the lifespan never receives the local ``started`` list
    when ``start_hooks`` raises, so this unwind is the only cleanup
    those hooks get. The unwind's stops are shielded against external
    cancellation (see ``stop_hooks``), and if that cleanup is itself
    cancelled, the cancellation is discarded in favour of the
    original exception: the caller always sees the startup failure
    or cancellation that started the unwind, never a cleanup
    cancellation replacing it.
    """
    started: list[StartupHook] = []
    try:
        for hook in hooks:
            if hook.start is not None:
                await hook.start(ctx)
            started.append(hook)
    except BaseException as original:  # cancellation must unwind too; see docstring
        try:
            await stop_hooks(started, ctx)
        except asyncio.CancelledError:
            if not isinstance(original, asyncio.CancelledError):
                # The deferred cleanup cancellation must not mask the
                # original failure; restore the task's cancellation
                # bookkeeping for the swallowed deliveries.
                task = asyncio.current_task()
                if task is not None:
                    while task.cancelling() > 0:
                        task.uncancel()
        raise
    return started


async def stop_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> None:
    """Run stops in reverse order; never raises for a hook's own failure.

    An ``Exception`` from a stop hook — including a ``CancelledError``
    the hook raises as its own result while the surrounding task is
    not being cancelled — is logged and the remaining stops still
    run. External cancellation delivered during a stop is different:
    the shielded stop is retried until it finishes, the remaining
    stops run, and only then is ``CancelledError`` re-raised, so
    cleanup always completes before cancellation propagates.
    Cancellation already pending on entry (the caller caught it and
    is cleaning up deliberately) is not this function's to raise:
    no new ``CancelledError`` is manufactured unless cancellation
    arrives while a stop here is running.
    """
    external_cancelled = False
    for hook in reversed(hooks):
        if hook.stop is None:
            continue
        failure, cancelled = await _run_stop_hook(hook, ctx)
        external_cancelled = external_cancelled or cancelled
        if failure is not None:
            logger.error(
                "capability %s stop hook failed",
                hook.capability_id,
                exc_info=(type(failure), failure, failure.__traceback__),
            )
    if external_cancelled:
        raise asyncio.CancelledError
