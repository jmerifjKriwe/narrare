"""Knowledge enqueues seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.

The preview methods and the enqueue digest guard share the handlers' plan
builders (one prompt snapshot, one render path): a supplied digest must equal
the recomputed plan's at any pass count, two or more passes always need one,
and a fresh submission may omit it if the current plan needs zero or one call.
The computed digest and call count are persisted for the worker's revalidation.
A queued job is adopted only on an exact match and is never rewritten. The
request only enqueues (D14); the worker does the provider calls.
"""

from uuid import UUID  # noqa: TC003

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.consistency import build_consistency_plan
from app.capabilities.knowledge.errors import (
    BudgetRefusedError,
    NotFoundError,
    PlanStaleError,
    PromptRefusedError,
)
from app.capabilities.knowledge.extraction import (
    AnalysisPlan,
    build_extraction_plan,
    saved_plan_binding,
)
from app.capabilities.knowledge.jobs import KIND, KIND_CHECK
from app.capabilities.knowledge.prompts import (
    CONSISTENCY_KEY,
    EXTRACTION_KEY,
)
from app.capabilities.knowledge.prose import projected_prose
from app.capabilities.knowledge.repository import (
    chapters_for_novel,
    owned_chapter,
    scenes_for_chapter,
    scenes_for_chapters,
)
from app.kernel.auth import SetupRequiredError
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.context import BudgetImpossibleError
from app.kernel.contracts.models import Chapter, Novel, User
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
        chapter = await owned_chapter(self.session, self.user_id, novel_id, chapter_id)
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
        chapters = await chapters_for_novel(self.session, self.user_id, novel.id)
        scenes = await scenes_for_chapters(
            self.session, self.user_id, [chapter.id for chapter in chapters]
        )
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
        """Refuse a plan whose confirmation is missing or names another scope.

        A supplied digest must equal the recomputed plan's — at any pass count,
        including after a preview shrank. A fresh submission may omit the
        digest if the current plan needs zero or one call; every job is bound.
        """
        if plan_digest is None:
            if plan.planned_calls >= 2:
                raise PlanStaleError()
            return
        if plan_digest != plan.plan_digest:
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
        will use. A supplied ``plan_digest`` must equal the current preview's
        digest at any pass count; a differing one refuses 409
        ``proposal-stale`` and enqueues nothing (zero provider calls), also
        after a multi-pass preview shrank to one pass. A plan needing two or
        more calls always requires the digest; only a fresh single-call plan
        enqueues without one. The payload stores ``plan_digest`` and
        ``planned_calls`` so the handler can revalidate before any call.

        One extraction runs per novel: a *queued* job for the same chapter is
        adopted — its id is the answer — instead of stacking a second one, but
        only when its stored digest and call count equal this request's plan;
        it is never rewritten. A queued job with another binding is refused
        with JobLaneBusyError (HTTP 409, naming that job), as a *running* job
        is whether or not the chapter matches: the running one already read its
        inputs and could not cover edits saved since — the caller retries after
        it settles — and the queued one holds a confirmation this request
        cannot replace. A queued job for another chapter is refused for the
        same reason: answering its id would pretend the requested chapter was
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
        )

    async def _enqueue_once(
        self,
        kind: str,
        novel_id: UUID,
        payload: dict[str, object],
    ) -> Job:
        """Answer the novel's queued job of this kind when it is this request's own
        plan, refuse it otherwise, or enqueue one.

        The look and the insert ride one transaction-scoped advisory lock per
        (user, kind, novel), so two concurrent requests are ordered: the
        first inserts and commits, the second's look then sees that row. A
        queued row is adopted only when the stored payload equals this
        request's — subject, digest and call count — and is then answered
        unchanged: its binding is the confirmation it was given, never
        rewritten. A queued row with another binding is refused with
        ``JobLaneBusyError``, as a running row is (it already captured its
        inputs), and so is a queued row for another subject (another
        chapter's work). A settled job is not adopted — the lane is free
        again. Nothing outside this novel-and-kind lane waits on it.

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
            if (
                existing.status == RUNNING
                or saved_plan_binding(existing.payload) is None
                or any(existing.payload.get(key) != value for key, value in stored.items())
            ):
                raise JobLaneBusyError(existing)
            # A queued row whose binding equals this request's plan: the same
            # job, its payload exactly as it was confirmed.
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
        will use. A supplied ``plan_digest`` must equal the current preview's
        digest at any pass count; a differing one refuses 409
        ``proposal-stale`` and enqueues nothing (zero provider calls), also
        after a multi-pass preview shrank to one pass. A plan needing two or
        more calls always requires the digest; a fresh zero- or one-call
        submission can omit it. The payload always stores ``plan_digest`` and
        ``planned_calls`` so the handler can revalidate before any call.

        One check runs per novel: a queued check is adopted — its id is the
        answer — instead of stacking a second one, under the same lane-lock
        mechanism the extraction uses, but only when its stored digest and
        call count equal this request's plan; it is never rewritten. A queued
        check with another binding is refused with JobLaneBusyError (HTTP 409),
        as a running check is because it already read the novel and could not
        cover edits saved since; retry after it settles. A settled job frees
        the lane.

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
