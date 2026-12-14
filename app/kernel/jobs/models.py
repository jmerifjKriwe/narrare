"""The jobs table: durable work a request enqueues, the lane finishes.

Jobs are kernel-internal machinery, not shared domain vocabulary, so the table
lives here rather than in contracts. No capability touches it directly — a
request enqueues through :func:`enqueue`, a handler registered in the
capability's ``jobs.py`` does the work (spec §9 D10). The enqueue rides the
caller's own transaction, so a rolled-back request leaves no job behind (D14).
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    select,
    text,
)
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base
from app.kernel.errors import CodedError, ErrorCode, coded

if TYPE_CHECKING:
    from collections.abc import Mapping

# The lane's whole state machine, spelled once: a row moves queued → running at
# claim, then to done or failed; a failure may return it to queued once.
QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"

DOWNLOAD_KIND = "embedding-download"
"""The one kind a row may carry without an owner.

The wizard downloads its model before any user exists (spec §5.6, build
fact and owner decision 2026-12-07, recommendation A), so ``jobs.user_id``
is nullable — and the database's own CHECK pins the exception to this kind:
a row without an owner is a download row, never anything else. The handler
module (:mod:`app.kernel.embeddings.jobs`) re-exports the constant as
``KIND``, so one string serves the CHECK, the lane, the doors and the
handler — and the CHECK's SQL carries it from here, never a second literal.
"""


class Job(Base):
    """One unit of background work.

    Owned rows carry the user whose request enqueued them; the one
    exception is the installation download (``DOWNLOAD_KIND``), which the
    wizard runs before any user exists — its rows are ownerless, and the
    table's CHECK fences that exception so it cannot widen. The nullable
    column keeps the users key: an owned row cannot outlive its user, and
    the generic job read's ``user_id == caller`` filter cannot match a
    NULL, so an ownerless row is invisible to every user-scoped read by
    construction (a test pins it, not an assumption).
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            f"user_id IS NOT NULL OR kind = '{DOWNLOAD_KIND}'",
            name="ownerless_is_download",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # What a capability registered: "extract-entities" and friends.
    kind: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), default=QUEUED)
    # 0-100, the handler's to report as it goes; NULL until it first does.
    progress: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    result: Mapped[dict[str, object] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    # The owning user — NULL only for the installation download. The FK and
    # the index are the owned path's own, exactly as ``UserOwned`` kept them;
    # the base class is left behind because the column is no longer
    # not-null-by-construction.
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


async def enqueue(
    session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
) -> Job:
    """Add a job on the caller's session; it becomes durable when the caller commits.

    No commit here, on purpose: the enqueue rides the request's own transaction,
    so a rollback takes the job with it — enqueueing is not a side effect that
    outlives the request that asked for it (D14).
    """
    job = Job(user_id=user_id, kind=kind, payload=payload)
    session.add(job)
    await session.flush()  # the id exists before the caller commits
    return job


async def lock_enqueue_lane(session: AsyncSession, lane: str) -> None:
    """Serialize one enqueue lane for the rest of the caller's transaction.

    The lock is transaction-scoped: it is released by the commit that makes
    the enqueued job durable, or by a rollback that takes it away. Two
    requests naming the same lane therefore execute their active-job look and
    their insert one after the other, and the second one's statement — under
    READ COMMITTED, a fresh snapshot — sees the first one's committed row.
    A different lane is never delayed, so the lock is per subject, not a
    global enqueue mutex.

    ``lane`` is the caller's identity for the subject it guards; the same
    string on both sides is the whole contract.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lane, 0))"), {"lane": lane}
    )


async def active_job(
    session: AsyncSession,
    user_id: UUID,
    kind: str,
    subjects: Mapping[str, str],
) -> Job | None:
    """The user's queued or running job of this kind that names these subjects.

    ``subjects`` are the payload keys that identify the work's subject — the
    novel, for the knowledge lanes — and each must match exactly. A settled
    row is history, not a claim on the lane: only ``queued`` and ``running``
    answer here. Oldest first, id breaking a created_at tie, so an adoption
    is deterministic even when more than one row predates the guard.

    This is the look, not the guard: callers serialize through
    :func:`lock_enqueue_lane`, which is what keeps a concurrent pair from
    both finding nothing.
    """
    return await session.scalar(
        select(Job)
        .where(
            Job.user_id == user_id,
            Job.kind == kind,
            Job.status.in_((QUEUED, RUNNING)),
            *(Job.payload[key].as_string() == value for key, value in subjects.items()),
        )
        .order_by(Job.created_at, Job.id)
        .limit(1)
    )


class JobLaneBusyError(CodedError):
    """This lane is busy with work this request cannot reuse.

    ``job`` is the active row that holds the lane, so the surface can answer
    409 with its id. What a caller may do with the holder — adopt a queued
    row, refuse a running one — is the capability's own adoption rule; this
    error only names it. Generalized from knowledge's novel lanes so a
    second capability's lane can speak the same 409.
    """

    status = 409
    code = ErrorCode.JOB_LANE_BUSY

    def __init__(self, job: Job) -> None:
        super().__init__("this lane is busy with work this request cannot reuse")
        self.job = job

    def payload(self) -> dict[str, object]:
        return coded(self.code, job_id=str(self.job.id))


async def enqueue_once(
    session: AsyncSession,
    user_id: UUID,
    kind: str,
    payload: dict[str, object],
    *,
    lane: str,
    subjects: Mapping[str, str],
) -> Job:
    """Enqueue under the lane lock: one active job per subject, or the holder.

    The look and the insert ride one transaction-scoped advisory lock named
    ``lane``, so two concurrent callers are ordered: the first inserts and
    commits, the second's look — a fresh snapshot after that commit — sees
    the row and raises :class:`JobLaneBusyError` carrying it, instead of
    stacking a second job. A settled row is not an active claim; the lane is
    free again. Nothing outside this lane waits on the lock.

    ``payload`` must already carry ``subjects``: the caller builds it from
    the same values the lane and the look use, so the stored subject and the
    query cannot drift.

    Unlike :func:`enqueue` this helper commits either way — the fresh job
    becomes durable, and the busy refusal only releases the lock. The
    adoption rule is the caller's: knowledge adopts a queued row and refuses
    a running one; a lane that cannot reuse work at all takes this helper's
    plain verdict.
    """
    await lock_enqueue_lane(session, lane)
    existing = await active_job(session, user_id, kind, subjects)
    if existing is not None:
        await session.commit()
        raise JobLaneBusyError(existing)
    job = await enqueue(session, user_id, kind, payload)
    await session.commit()
    return job


async def enqueue_installation_once(
    session: AsyncSession,
    kind: str,
    payload: dict[str, object],
    *,
    lane: str,
    subjects: Mapping[str, str],
) -> Job:
    """Enqueue the installation work: no owner, the same lane lock, one commit.

    The wizard's download runs before any user exists (spec §5.6, build
    fact 2026-12-07): the row is born ownerless — the table's CHECK admits
    exactly the download kind — and the lane lock orders two concurrent
    installation asks for one subject, the first inserting and committing,
    the second's look seeing it and raising :class:`JobLaneBusyError`. The
    look is the ownerless slice of this kind and these subjects: a user's
    own download of the same entry is a different lane (the settings
    surface's), and the installation door refuses once a user row exists
    anyway, so no owned row can shadow an installation claim. One commit
    either way, exactly like :func:`enqueue_once`.
    """
    await lock_enqueue_lane(session, lane)
    existing = await session.scalar(
        select(Job)
        .where(
            Job.user_id.is_(None),
            Job.kind == kind,
            Job.status.in_((QUEUED, RUNNING)),
            *(Job.payload[key].as_string() == value for key, value in subjects.items()),
        )
        .order_by(Job.created_at, Job.id)
        .limit(1)
    )
    if existing is not None:
        await session.commit()
        raise JobLaneBusyError(existing)
    job = Job(user_id=None, kind=kind, payload=payload)
    session.add(job)
    await session.flush()  # the id exists before the caller commits
    await session.commit()
    return job
