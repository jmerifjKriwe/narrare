"""Knowledge runs seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. The read half of
contract 2.1 (uniform run): one run with its stored outcome, its input
sources' metadata, its findings references and its one usage record —
derived from the `llm_calls` audit at read time, never a second metering
truth (design section 6.3). Metadata only: no source text, no prompt or
response text ever leaves through here (decision D6).
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import NotFoundError
from app.capabilities.knowledge.models import AnalysisRun  # noqa: TC001
from app.capabilities.knowledge.repository import (
    UsageFacts,
    calls_for_runs,
    facts_for_calls,
    job_statuses,
    usage_for_runs,
)
from app.capabilities.knowledge.schemas import (
    FindingRefRead,
    RunCallRead,
    RunDetailRead,
    RunRead,
    RunSourceRead,
    UsageRead,
)


def _usage_read(facts: UsageFacts) -> UsageRead:
    return UsageRead(
        calls=facts.calls,
        errors=facts.errors,
        input_tokens=facts.input_tokens,
        output_tokens=facts.output_tokens,
        cost_usd=facts.cost_usd,
        latency_ms=facts.latency_ms,
    )


class RunMixin(KnowledgeServiceBase):
    def _run_read(
        self,
        run: AnalysisRun,
        *,
        status: str | None,
        findings_count: int,
        sources_count: int,
        usage: UsageFacts,
    ) -> RunRead:
        return RunRead(
            id=run.id,
            analysis=run.analysis,
            novel_id=run.novel_id,
            job_id=run.job_id,
            status=status,
            prompt_key=run.prompt_key,
            prompt_version=run.prompt_version,
            schema_version=run.schema_version,
            provider_kind=run.provider_kind,
            model=run.model,
            model_revision=run.model_revision,
            outcome=run.outcome,
            sources_count=sources_count,
            findings_count=findings_count,
            usage=_usage_read(usage),
            created_at=run.created_at,
        )

    async def list_runs(
        self, novel_id: UUID, analysis: str | None = None, limit: int = 50
    ) -> Sequence[RunRead]:
        """The novel's runs, newest first, capped by the route's limit.

        Raise NotFoundError for an absent or unowned novel. Job statuses are
        read in one bundled query for the whole page; a run whose job row is
        gone (or that no lane drove) reads `status: null`.
        """
        await self._own_novel(novel_id)
        rows = await self.runs.list_for_novel(novel_id, analysis, limit)
        statuses = await job_statuses(
            self.session,
            self.user_id,
            [row.job_id for row in rows if row.job_id is not None],
        )
        counts = await self.runs.findings_counts([row.id for row in rows])
        source_counts = await self.runs.sources_counts([row.id for row in rows])
        usages = await usage_for_runs(
            self.session,
            self.user_id,
            [(row.id, row.job_id) for row in rows],
        )
        return [
            self._run_read(
                row,
                status=statuses.get(row.job_id) if row.job_id is not None else None,
                findings_count=counts.get(row.id, 0),
                sources_count=source_counts.get(row.id, 0),
                usage=usages.get(row.id, UsageFacts(0, 0, None, None, None, None)),
            )
            for row in rows
        ]

    async def get_run(self, run_id: UUID) -> RunDetailRead:
        """One run with its sources, calls and findings references.

        Raise NotFoundError for an absent or unowned run.
        """
        run = await self.runs.get(run_id)
        if run is None:
            raise NotFoundError("run not found")
        statuses = await job_statuses(
            self.session, self.user_id, [run.job_id] if run.job_id is not None else []
        )
        sources = await self.runs.sources_for_run(run.id)
        findings = await self.runs.findings_for_run(run.id)
        # One load, two views: the calls list and the usage record both
        # derive from these facts — the audit rows are not fetched twice.
        calls = await calls_for_runs(self.session, self.user_id, [(run.id, run.job_id)])
        usage = facts_for_calls([(run.id, run.job_id)], calls).get(
            run.id, UsageFacts(0, 0, None, None, None, None)
        )
        base = self._run_read(
            run,
            status=statuses.get(run.job_id) if run.job_id is not None else None,
            findings_count=len(findings),
            sources_count=len(sources),
            usage=usage,
        )
        return RunDetailRead(
            **base.model_dump(),
            sources=[
                RunSourceRead(scene_id=scene_id, content_hash=content_hash, char_count=char_count)
                for scene_id, content_hash, char_count in sources
            ],
            calls=[
                RunCallRead(
                    task_key=call.task_key,
                    prompt_key=call.prompt_key,
                    provider_kind=call.provider_kind,
                    model=call.model,
                    status=call.status,
                    error_code=call.error_code,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    cost_usd=call.cost_usd,
                    latency_ms=call.latency_ms,
                    created_at=call.created_at,
                )
                for call in calls
            ],
            findings=[
                FindingRefRead(id=row.id, summary=row.summary, status=row.status)
                for row in findings
            ],
        )
