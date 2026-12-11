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
"""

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


async def start_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> list[StartupHook]:
    started: list[StartupHook] = []
    try:
        for hook in hooks:
            if hook.start is not None:
                await hook.start(ctx)
            started.append(hook)
    except Exception:
        await stop_hooks(started, ctx)
        raise
    return started


async def stop_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> None:
    for hook in reversed(hooks):
        if hook.stop is None:
            continue
        try:
            await hook.stop(ctx)
        except Exception:
            logger.exception("capability %s stop hook failed", hook.capability_id)
