"""Knowledge enqueues seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from uuid import UUID  # noqa: TC003

from sqlalchemy import select

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import NotFoundError
from app.capabilities.knowledge.jobs import KIND, KIND_CHECK
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import Chapter, User
from app.kernel.jobs import Job, JobLaneBusyError, active_job, enqueue, lock_enqueue_lane
from app.kernel.jobs.models import RUNNING
from app.kernel.llm.resolution import require_provider


def job_lane(user_id: UUID, kind: str, novel_id: UUID) -> str:
    """The advisory-lock lane one user's job kind runs for one novel."""
    return f"knowledge:{user_id}:{kind}:{novel_id}"


class EnqueueMixin(KnowledgeServiceBase):
    async def enqueue_extraction(self, novel_id: UUID, chapter_id: UUID) -> Job:
        """Validate the chapter and enqueue the extraction job — nothing more.

        The request only enqueues (D14): the provider call is the worker's.
        The enqueue rides this transaction and becomes durable on commit.

        One extraction runs per novel: a *queued* job for the same chapter is
        adopted — its id is the answer — instead of stacking a second one. A
        *running* job is refused with JobLaneBusyError (HTTP 409, naming that
        job) whether or not the chapter matches, because it already read its
        inputs and could not cover edits saved since; the caller retries after
        it settles. A queued job for another chapter is refused for the same
        reason: answering its id would pretend the requested chapter was
        accepted. The novel's lane is looked at and written under the lane
        lock, so a concurrent request waits and then takes the same branch.

        An extraction job queued before this guard existed carries no
        ``novel_id`` in its payload and is not adopted; until it settles, a
        second job may be enqueued for the novel — a bounded rollout window
        that duplicates work but loses none.

        Commit and return the job. Raise SetupRequiredError if the user is
        missing, or NotFoundError if the novel or its chapter is not owned.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        # No model, no job: the enqueue refuses before the lane, so a run that
        # cannot work never lands. The handler repeats the check as the race
        # guard for a provider removed between enqueue and run.
        await require_provider(self.session, self.user_id, "knowledge.extract-entities")
        await self._own_novel(novel_id, message="novel or chapter not found", lock_for_enqueue=True)
        chapter = await self.session.scalar(
            select(Chapter).where(
                Chapter.id == chapter_id,
                Chapter.novel_id == novel_id,
                Chapter.user_id == self.user_id,
            )
        )
        if chapter is None:
            raise NotFoundError("novel or chapter not found")
        subject = str(chapter_id)
        return await self._enqueue_once(
            KIND,
            novel_id,
            {"chapter_id": subject},
            adopt_requires={"chapter_id": subject},
        )

    async def _enqueue_once(
        self,
        kind: str,
        novel_id: UUID,
        payload: dict[str, object],
        *,
        adopt_requires: dict[str, object] | None = None,
    ) -> Job:
        """Adopt the novel's queued job of this kind, or enqueue one.

        The look and the insert ride one transaction-scoped advisory lock per
        (user, kind, novel), so two concurrent requests are ordered: the
        first inserts and commits, the second's look then sees that row. A
        queued row had not read anything yet, so it is adopted when it also
        matches ``adopt_requires``; a running row already captured its inputs
        and is refused instead, as is a queued row with a mismatched subject
        (another chapter's work). A settled job is not adopted — the lane is
        free again. Nothing outside this novel-and-kind lane waits on it.

        The payload is built here: ``novel_id`` is added from the same value
        the lane and the look use, so the stored subject and the query cannot
        drift.

        Commit either way: the fresh job becomes durable, and the adoption or
        the 409 only releases the lock. Return the job the lane now carries.
        """
        subject = str(novel_id)
        stored = {**payload, "novel_id": subject}
        await lock_enqueue_lane(self.session, job_lane(self.user_id, kind, novel_id))
        existing = await active_job(self.session, self.user_id, kind, {"novel_id": subject})
        if existing is not None:
            await self.session.commit()
            if existing.status == RUNNING or any(
                existing.payload.get(key) != value for key, value in (adopt_requires or {}).items()
            ):
                raise JobLaneBusyError(existing)
            return existing
        job = await enqueue(self.session, self.user_id, kind, stored)
        await self.session.commit()
        return job

    async def enqueue_consistency(self, novel_id: UUID) -> Job:
        """Validate the novel and enqueue the consistency check — nothing more.

        The request only enqueues (D14): the provider call is the worker's,
        in the check's handler. The enqueue becomes durable on commit. The whole novel is the
        work — a novel without chapters is also valid to enqueue.

        One check runs per novel: a queued check is adopted — its id is the
        answer — instead of stacking a second one, under the same lane-lock
        mechanism the extraction uses. A running check is refused with
        JobLaneBusyError (HTTP 409) because it already read the novel, so it
        could not cover edits saved since; retry after it settles. A settled
        job frees the lane.

        Commit and return the job. Raise SetupRequiredError if the user is
        missing, or NotFoundError if the novel is absent or unowned.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        # No model, no job: the enqueue refuses before the lane; the handler
        # repeats the check as the race guard.
        await require_provider(self.session, self.user_id, "knowledge.check-consistency")
        await self._own_novel(novel_id, lock_for_enqueue=True)
        return await self._enqueue_once(KIND_CHECK, novel_id, {})
