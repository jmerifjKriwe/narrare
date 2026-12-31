"""Booking evidence shared by the audited stream and structured owner tests."""

from datetime import UTC, datetime, tzinfo
from typing import TYPE_CHECKING, Any, NamedTuple, Self

import pytest
from sqlalchemy import text

from app.kernel.db.session import Session
from app.kernel.llm import audit as audit_writer
from app.kernel.llm.audit import book_attempt
from app.kernel.llm.contract import DONE, CompletionEvent, CompletionRequest, Delta
from app.kernel.llm.fake import FakeProvider

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

    from app.kernel.llm.execution.policy import AttemptObserver


class _PinnedClock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(2025, 6, 17, 12, tzinfo=UTC)


@pytest.fixture
def pinned_booking_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the real writer and the independent reads on one UTC day."""
    monkeypatch.setattr(audit_writer, "datetime", _PinnedClock)


class Account(NamedTuple):
    """All eight counters under one bucket key and the user's opaque keys."""

    calls: int
    errors: int
    input_tokens: int
    output_tokens: int
    input_tokens_unknown: int
    output_tokens_unknown: int
    cost_usd: float
    priced_calls: int
    keys: frozenset[UUID]

    def usage_since(self, before: Account) -> tuple[int, ...]:
        """Call, error and token deltas, independently of pricing."""
        return (
            self.calls - before.calls,
            self.errors - before.errors,
            self.input_tokens - before.input_tokens,
            self.output_tokens - before.output_tokens,
            self.input_tokens_unknown - before.input_tokens_unknown,
            self.output_tokens_unknown - before.output_tokens_unknown,
        )


async def account(
    user_id: UUID, *, task_key: str, provider_kind: str = "fake", model: str = "fake"
) -> Account:
    """Read committed state in a separate session, scoped to the entire bucket key."""
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens, output_tokens,"
                    " input_tokens_unknown, output_tokens_unknown, cost_usd, priced_calls"
                    " FROM llm_usage_daily WHERE user_id = :user_id AND day = :day"
                    " AND task_key = :task_key AND provider_kind = :provider_kind"
                    " AND model = :model"
                ),
                {
                    "user_id": user_id,
                    "day": _PinnedClock.now(UTC).date(),
                    "task_key": task_key,
                    "provider_kind": provider_kind,
                    "model": model,
                },
            )
        ).one_or_none()
        keys = frozenset(
            await session.scalars(
                text("SELECT attempt_id FROM llm_attempt_keys WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
        )
    if row is None:
        return Account(0, 0, 0, 0, 0, 0, 0.0, 0, keys)
    return Account._make((*row, keys))


class BookingSpy:
    """Record the exact arguments and perform the real independent booking."""

    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    async def __call__(self, **payload: Any) -> None:
        self.payloads.append(payload)
        await book_attempt(**payload)

    @property
    def ids(self) -> list[UUID]:
        """Return the forwarded identities in order, preserving duplicates."""
        return [payload["attempt_id"] for payload in self.payloads]


class BeginAttempts:
    """The admission double: hands out the scripted identities in order.

    An exception in the script is raised instead — a refusal or a cancellation,
    the veto's two shapes. A call beyond the script fails the test: the kernel
    asked for one more attempt than the scenario allows.
    """

    def __init__(self, *script: UUID | BaseException) -> None:
        self._script = list(script)
        self.calls = 0

    async def __call__(self) -> UUID:
        self.calls += 1
        if not self._script:
            pytest.fail(f"begin_attempt was called {self.calls} times, beyond its script")
        outcome = self._script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class ScriptedAnswers(FakeProvider):
    """Record each provider entry, then return or raise its scripted outcome."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[CompletionRequest] = []
        self.observers: list[AttemptObserver | None] = []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Expose a failure before any event or a full answer without usage."""
        self.requests.append(request)
        self.observers.append(observer)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        yield Delta(answer)
        yield DONE
