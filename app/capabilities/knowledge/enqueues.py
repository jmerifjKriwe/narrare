"""Knowledge enqueues seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.

The preview methods and the enqueue digest guard share the handlers' plan
builders (one prompt snapshot, one render path): a multi-call plan needs the
preview's digest in the request, single-call plans keep today's direct
enqueue. The request only enqueues (D14); the worker does the provider calls.
"""

from uuid import UUID  # noqa: TC003

from sqlalchemy import select

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.consistency import build_consistency_plan
from app.capabilities.knowledge.errors import (
    BudgetRefusedError,
    NotFoundError,
    PlanStaleError,
    PromptRefusedError,
)
from app.capabilities.knowledge.extraction import AnalysisPlan, build_extraction_plan
from app.capabilities.knowledge.jobs import KIND, KIND_CHECK
from app.capabilities.knowledge.prompts import (
    CONSISTENCY_KEY,
    EXTRACTION_KEY,
)
from app.capabilities.knowledge.prose import projected_prose
from app.capabilities.knowledge.repository import scenes_for_chapter
from app.kernel.auth import SetupRequiredError
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.context import BudgetImpossibleError
from app.kernel.contracts.models import Chapter, Novel, Scene, User
from app.kernel.jobs import Job, JobLaneBusyError, active_job, enqueue, lock_enqueue_lane
from app.kernel.jobs.models import RUNNING
from app.kernel.llm.resolution import ResolvedProvider, require_provider
from app.kernel.prompts import PromptRenderError, prompt_fingerprint, prompt_sources


def job_lane(user_id: UUID, kind: str, novel_id: UUID) -> str:
    """The advisory-lock lane one user's job kind runs for one novel."""
    return f"knowledge:{user_id}:{kind}:{novel_id}"


class EnqueueMixin(KnowledgeServiceBase):
    async def _owned_chapter(self, novel_id: UUID, chapter_id: UUID) -> Chapter:
        """The chapter inside the owned novel, or the shared 404 sentence."""
        chapter = await self.session.scalar(
            select(Chapter).where(
                Chapter.id == chapter_id,
                Chapter.novel_id == novel_id,
                Chapter.user_id == self.user_id,
            )
        )
        if chapter is None:
            raise NotFoundError("novel or chapter not found")
        return chapter

    async def _extraction_plan(
        self, novel: Novel, chapter: Chapter, resolved: ResolvedProvider
    ) -> AnalysisPlan:
        """Compute a chapter's extraction plan through its prompt snapshot."""
        scenes = await scenes_for_chapter(self.session, self.user_id, chapter.id)
        body = projected_prose(scenes).get(chapter.id, "")
        series_id = novel.series_id
        try:
            prompt_map = await prompt_sources(
                self.session,
                self.user_id,
                EXTRACTION_KEY,
                chapter.novel_id,
                series_id=series_id,
            )
            prompt_version = await prompt_fingerprint(
                self.session,
                self.user_id,
                EXTRACTION_KEY,
                chapter.novel_id,
                series_id=series_id,
                sources=prompt_map,
            )
            return await build_extraction_plan(
                self.session,
                self.user_id,
                chapter,
                body,
                resolved,
                series_id=series_id,
                prompt_map=prompt_map,
                prompt_version=prompt_version,
            )
        except BudgetImpossibleError as error:
            raise BudgetRefusedError(
                f"the chapter does not fit the model's context window: {error}"
            ) from None
        except PromptRenderError as error:
            raise PromptRefusedError(
                f"the extraction prompt could not be rendered: {error}"
            ) from None

    async def _consistency_plan(self, novel: Novel, resolved: ResolvedProvider) -> AnalysisPlan:
        """Compute a novel's whole-novel consistency plan through its snapshot."""
        chapters = (
            await self.session.scalars(
                select(Chapter)
                .where(Chapter.novel_id == novel.id, Chapter.user_id == self.user_id)
                .order_by(Chapter.position)
            )
        ).all()
        scenes = (
            await self.session.scalars(
                select(Scene)
                .where(
                    Scene.chapter_id.in_([chapter.id for chapter in chapters]),
                    Scene.user_id == self.user_id,
                )
                .order_by(Scene.chapter_id, Scene.position)
            )
        ).all()
        prose = projected_prose(scenes)
        effective = await EffectiveCanonRepository(self.session, self.user_id).list_for_novel(
            novel.id
        )
        canon = [(item.entity.name, item.entity.type, item.scope) for item in effective]
        try:
            prompt_map = await prompt_sources(
                self.session,
                self.user_id,
                CONSISTENCY_KEY,
                novel.id,
                series_id=novel.series_id,
            )
            prompt_version = await prompt_fingerprint(
                self.session,
                self.user_id,
                CONSISTENCY_KEY,
                novel.id,
                series_id=novel.series_id,
                sources=prompt_map,
            )
            return await build_consistency_plan(
                self.session,
                self.user_id,
                novel,
                chapters,
                prose,
                canon,
                resolved,
                prompt_map=prompt_map,
                prompt_version=prompt_version,
            )
        except BudgetImpossibleError as error:
            raise BudgetRefusedError(
                f"the novel does not fit the model's context window: {error}"
            ) from None
        except PromptRenderError as error:
            raise PromptRefusedError(
                f"the consistency prompt could not be rendered: {error}"
            ) from None

    def _require_plan_confirmation(self, plan: AnalysisPlan, plan_digest: str | None) -> None:
        """A multi-call plan requires the exact digest it was previewed with."""
        if plan.planned_calls >= 2 and plan.plan_digest != plan_digest:
            raise PlanStaleError()

    async def plan_extraction(self, novel_id: UUID, chapter_id: UUID) -> AnalysisPlan:
        """The read-only extraction preview: resolve, read, render — no write.

        The same task-provider refusals as the enqueue (missing model,
        switched-off AI, unavailable key), the owned novel and chapter (one
        404), the effective prompt snapshot and the profile-derived plan.
        No provider call, job, run or other row lands.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        resolved = await require_provider(self.session, self.user_id, "knowledge.extract-entities")
        novel = await self._own_novel(novel_id, message="novel or chapter not found")
        chapter = await self._owned_chapter(novel_id, chapter_id)
        return await self._extraction_plan(novel, chapter, resolved)

    async def plan_consistency(self, novel_id: UUID) -> AnalysisPlan:
        """The read-only consistency preview: resolve, read, render — no write."""
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        resolved = await require_provider(self.session, self.user_id, "knowledge.check-consistency")
        novel = await self._own_novel(novel_id)
        return await self._consistency_plan(novel, resolved)

    async def enqueue_extraction(
        self,
        novel_id: UUID,
        chapter_id: UUID,
        plan_digest: str | None = None,
    ) -> Job:
        """Validate the chapter, confirm a multi-call plan, and enqueue the job.

        The request only enqueues (D14): the provider call is the worker's.
        The enqueue rides this transaction and becomes durable on commit.

        The plan is recomputed from the same snapshot and budget the handler
        will use. A plan needing two or more calls requires ``plan_digest``
        to equal the current preview's digest; a missing or stale digest
        refuses 409 ``proposal-stale`` and enqueues nothing (zero provider
        calls). A single-call plan keeps today's direct enqueue without a
        digest. The payload stores ``plan_digest`` and ``planned_calls``
        so the handler can revalidate before any call.

        One extraction runs per novel: a *queued* job for the same chapter is
        adopted — its id is the answer — instead of stacking a second one, and
        its payload is refreshed with this request's confirmation digest and
        planned call count so a scope change between queue and confirmation
        never leaves a stale confirmation on the adopted row. A *running* job
        is refused with JobLaneBusyError (HTTP 409, naming that job) whether or
        not the chapter matches, because it already read its inputs and could
        not cover edits saved since; the caller retries after it settles. A
        queued job for another chapter is refused for the same reason:
        answering its id would pretend the requested chapter was accepted. The
        novel's lane is looked at and written under the lane lock, so a
        concurrent request waits and then takes the same branch.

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
        resolved = await require_provider(self.session, self.user_id, "knowledge.extract-entities")
        novel = await self._own_novel(
            novel_id, message="novel or chapter not found", lock_for_enqueue=True
        )
        chapter = await self._owned_chapter(novel_id, chapter_id)
        plan = await self._extraction_plan(novel, chapter, resolved)
        self._require_plan_confirmation(plan, plan_digest)
        subject = str(chapter_id)
        return await self._enqueue_once(
            KIND,
            novel_id,
            {
                "chapter_id": subject,
                "plan_digest": plan.plan_digest,
                "planned_calls": plan.planned_calls,
            },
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
        matches ``adopt_requires``; its payload is refreshed from this
        request (the current confirmation digest and planned calls), so a
        queued job's stale confirmation is replaced rather than left for the
        worker to reject. A running row already captured its inputs and is
        refused instead, as is a queued row with a mismatched subject (another
        chapter's work). A settled job is not adopted — the lane is free
        again. Nothing outside this novel-and-kind lane waits on it.

        The payload is built here: ``novel_id`` is added from the same value
        the lane and the look use, so the stored subject and the query cannot
        drift.

        Commit either way: the fresh job becomes durable, and the adoption,
        refreshed payload or the 409 only releases the lock. Return the job
        the lane now carries.
        """
        subject = str(novel_id)
        stored = {**payload, "novel_id": subject}
        await lock_enqueue_lane(self.session, job_lane(self.user_id, kind, novel_id))
        existing = await active_job(self.session, self.user_id, kind, {"novel_id": subject})
        if existing is not None:
            if existing.status == RUNNING or any(
                existing.payload.get(key) != value for key, value in (adopt_requires or {}).items()
            ):
                await self.session.commit()
                raise JobLaneBusyError(existing)
            # A queued row has not read anything yet: refresh its payload with
            # this request's confirmation so a changed scope is not left on a
            # stale digest the worker would reject.
            existing.payload = {**existing.payload, **stored}
            await self.session.commit()
            return existing
        job = await enqueue(self.session, self.user_id, kind, stored)
        await self.session.commit()
        return job

    async def enqueue_consistency(self, novel_id: UUID, plan_digest: str | None = None) -> Job:
        """Validate the novel, confirm a multi-call plan, and enqueue the check.

        The request only enqueues (D14): the provider call is the worker's,
        in the check's handler. The enqueue becomes durable on commit. The
        whole novel is the work — a novel without chapters is also valid to
        enqueue.

        The plan is recomputed from the same snapshot and budget the handler
        will use. A plan needing two or more calls requires ``plan_digest``
        to equal the current preview's digest; a missing or stale digest
        refuses 409 ``proposal-stale`` and enqueues nothing (zero provider
        calls). A single-call plan keeps today's direct enqueue without a
        digest. The payload stores ``plan_digest`` and ``planned_calls``
        so the handler can revalidate before any call.

        One check runs per novel: a queued check is adopted — its id is the
        answer — instead of stacking a second one, under the same lane-lock
        mechanism the extraction uses; its payload is refreshed with this
        request's confirmation digest and planned call count so a scope change
        between queue and confirmation never leaves a stale confirmation on
        the adopted row. A running check is refused with JobLaneBusyError
        (HTTP 409) because it already read the novel, so it could not cover
        edits saved since; retry after it settles. A settled job frees the
        lane.

        Commit and return the job. Raise SetupRequiredError if the user is
        missing, or NotFoundError if the novel is absent or unowned.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        # No model, no job: the enqueue refuses before the lane; the handler
        # repeats the check as the race guard.
        resolved = await require_provider(self.session, self.user_id, "knowledge.check-consistency")
        novel = await self._own_novel(novel_id, lock_for_enqueue=True)
        plan = await self._consistency_plan(novel, resolved)
        self._require_plan_confirmation(plan, plan_digest)
        return await self._enqueue_once(
            KIND_CHECK,
            novel_id,
            {"plan_digest": plan.plan_digest, "planned_calls": plan.planned_calls},
        )
