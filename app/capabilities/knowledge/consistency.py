"""The check-consistency job handler, split out of jobs.py: quote
resolution and the consistency pass, one transaction (spec section 9 D10).
"""

from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    attach_evidence,
    finish_run,
    materialise_scenes,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.models import (  # noqa: TC001  the NamedTuples' field types evaluate
    SourceVersion,
)
from app.capabilities.knowledge.parsing import parse_findings
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY, ParsedFinding, consistency_variables
from app.capabilities.knowledge.prose import chapter_groups, owner, projected_prose
from app.capabilities.knowledge.repository import ConsistencyFindingRepository
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.evidence import Resolved, resolve_quote
from app.kernel.jobs import JobFailed
from app.kernel.llm.audit import book_call
from app.kernel.llm.contract import error_code
from app.kernel.llm.resolution import require_provider
from app.kernel.llm.structured import AuditedCall, ask_structured
from app.kernel.prompts import prompt_fingerprint, prompt_sources, render

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import ProgressReport


FINDINGS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "detail": {"type": ["string", "null"]},
                    "quotes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"quote": {"type": "string"}},
                            "required": ["quote"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["summary", "detail", "quotes"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


class ResolvedQuote(NamedTuple):
    """One offered reading, resolved: the version whose text answered and
    the hit's offsets into that text's normal form."""

    version: SourceVersion
    hit: Resolved


class EvidenceFinding(NamedTuple):
    """One parsed finding with the resolutions its quotes earned — the
    concrete shape the dedup rides and the filing walks."""

    parsed: ParsedFinding
    evidence: tuple[ResolvedQuote, ...]


def _resolve_quotes(
    finding: ParsedFinding,
    group: Sequence[Chapter],
    version_by_scene: Mapping[UUID, SourceVersion],
    sources_by_chapter: Mapping[UUID, list[SceneSource]],
) -> tuple[ResolvedQuote, ...]:
    """Each offered reading resolved against the group's scene versions, in
    reading order — the chapters of the group, then their scenes by position.
    The first scene whose normal form answers ``Resolved`` names the version;
    a miss elsewhere does not stop the walk, and a quote that resolves
    nowhere rides the finding unresolved."""
    normal_by_scene: dict[UUID, str] = {}
    resolved: list[ResolvedQuote] = []
    for quote in finding.quotes:
        hit: ResolvedQuote | None = None
        for chapter in group:
            for source in sources_by_chapter.get(chapter.id, []):
                version = version_by_scene.get(source.scene_id)
                if version is None:  # a skipped chapter's scene: never read
                    continue
                normal = normal_by_scene.get(source.scene_id)
                if normal is None:
                    normal = project_text(version.text, SCENE_PROFILE_ID)
                    normal_by_scene[source.scene_id] = normal
                found = resolve_quote(normal, quote)
                if isinstance(found, Resolved):
                    hit = ResolvedQuote(version, found)
                    break
            if hit is not None:
                break
        if hit is not None:
            resolved.append(hit)
    return tuple(resolved)


async def check_consistency(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Read the novel in prompt-sized chapter groups and file pending findings.

    Map-reduce over chapters: chapters are packed greedily into groups under
    ``BODY_LIMIT`` (a group is one provider pass), findings are merged across
    groups and deduplicated by summary. A chapter over the bound is never sent
    and is returned as skipped by title — a partially checked chapter would be
    a lie a writer acts on. A novel whose chapters all fit makes exactly one
    pass, which is what the check always did.

    The handler's first act is the idempotency look (design §9.1): a committed
    run for this job means the terminal commit landed and only the lane's
    outcome write died — the stored outcome is returned, and no second
    provider pass, run row or finding set is made. A first attempt that fails
    before its commit leaves nothing, so the retry starts clean.

    The check also writes the run record (design §9.2): the stored scene
    bodies it reads are materialised as versions (``source_versions``, deduped
    by content), the run row (``analysis_runs``) names the job, the novel, the
    prompt and schema fingerprints and the resolved model configuration, and
    ``run_sources`` links the run to the exact versions it read. Skipped
    chapters are never referenced — they leave no version. The prompt's
    chapters read the projected prose as always; the versions keep the stored
    text, whose hash is the scene read's own ``body_version``. Each filed
    finding's offered readings are resolved against those versions (PR 2):
    one span per resolved quote, linked to the finding in the same
    transaction, and the two outcome counters — ``unresolved_quotes`` (every
    quote that made no evidence) and ``deduplicated_quotes`` (the subset the
    summary dedup skipped) — name the quotes that never became evidence. The
    outcome is written once onto the run (:func:`finish_run`) and everything
    that lands — versions, run, links, findings, spans — rides the handler's
    one terminal commit: a raise leaves no run, as it leaves no findings,
    while each real provider attempt is booked in its own short transaction
    via ``book_call`` and keeps its audit row.

    The novel's chapters and entities are read scoped to the job's owner.
    The provider calls happen here, in the worker, never in a request (D14).
    A novel without chapters, or one whose every chapter is over the bound,
    makes no provider call and files no findings — and still leaves its run
    row, written before the group loop.

    ``job.payload['novel_id']`` identifies the novel as a UUID. Missing or invalid IDs,
    or a novel missing from the owner's rows, raise ValueError. Invalid answers
    raise MalformedAnswerError; a prompt render the chain refuses raises
    PromptRenderError the same way — a failed, named row; provider and
    database errors propagate.
    Progress is reported through the lane's callback after each group; success
    commits findings, and returns ``findings`` as the filed count plus
    ``skipped_chapters``. Every real provider attempt is booked durably in its
    own short transaction as it ends, so a failure leaves its attempts in the
    audit even though no run or finding lands.
    """
    # The idempotency look: the run's committed outcome is the answer (§9.1).
    # A committed run always carries its outcome — ``finish_run`` wrote it in
    # the same transaction; a run without one is a defect that fails loudly.
    existing = await run_for_job(session, owner(job), job.id)
    if existing is not None:
        stored = existing.outcome
        if stored is None:
            raise ValueError(f"the run of job {job.id} committed without an outcome")
        return stored
    try:
        novel_id = UUID(str(job.payload["novel_id"]))
    except KeyError as error:
        raise ValueError(f"job {job.id} carries no novel_id") from error
    novel = await session.scalar(
        select(Novel).where(Novel.id == novel_id, Novel.user_id == owner(job))
    )
    if novel is None:
        # Loud, not skipped: a queued job whose novel vanished must surface
        # as a failed row the user can see, not disappear from the lane.
        raise ValueError(f"novel {novel_id} is gone or not the job owner's")
    chapters = (
        await session.scalars(
            select(Chapter)
            .where(Chapter.novel_id == novel_id, Chapter.user_id == owner(job))
            .order_by(Chapter.position)
        )
    ).all()
    effective = await EffectiveCanonRepository(session, owner(job)).list_for_novel(novel_id)

    canon = [(item.entity.name, item.entity.type, item.scope) for item in effective]

    # The scenes are read ONCE, scoped and in reading order, and both views
    # derive from that one result: the projected join the prompt carries (the
    # reading) and the stored bodies the versions keep (the Q1 input, whose
    # hash is the scene read's own ``body_version``). Two separate reads could
    # straddle a concurrent save under READ COMMITTED and make the version
    # newer than the text the prompt carried — one read is the fix.
    scenes = (
        await session.scalars(
            select(Scene)
            .where(
                Scene.chapter_id.in_([chapter.id for chapter in chapters]),
                Scene.user_id == owner(job),
            )
            .order_by(Scene.chapter_id, Scene.position)
        )
    ).all()
    prose = projected_prose(scenes)
    groups, skipped = chapter_groups(chapters, prose)
    sources_by_chapter: dict[UUID, list[SceneSource]] = {}
    for scene in scenes:
        sources_by_chapter.setdefault(scene.chapter_id, []).append(
            SceneSource(novel_id=novel.id, scene_id=scene.id, body=scene.body)
        )
    # Only the chapters a pass will carry are referenced: a skipped chapter
    # was never read, so it leaves no version behind.
    sent = [chapter for group in groups for chapter in group]
    scene_sources = [
        source for chapter in sent for source in sources_by_chapter.get(chapter.id, [])
    ]
    versions = await materialise_scenes(session, owner(job), scene_sources)
    # The scene a finding's quote resolved in: versions and sources share the
    # order, so the map answers the walk's lookups once, before the loop.
    version_by_scene = dict(
        zip([source.scene_id for source in scene_sources], versions, strict=True)
    )

    try:
        resolved = await require_provider(session, owner(job), "knowledge.check-consistency")
    except NotConfiguredError as error:
        if error.code is not ErrorCode.AI_DISABLED:
            # A provider removed between enqueue and run: the race the lane's
            # re-run exists for — the generic path keeps it, as pinned.
            raise
        # Deterministic and chosen: the extraction runner's twin — the
        # switch stands at run time, the job ends terminally naming it, and
        # the lane's re-run stays unspent.
        raise JobFailed("the consistency check cannot run: AI is switched off") from None
    # One snapshot for the fingerprint and every group's render: an override
    # saved between groups cannot move the provider prompt away from the
    # recorded ``prompt_version`` (READ COMMITTED — the re-read would land on
    # the newer row). The hash is computed over the same map the renders use.
    # The series tier rides every versioned walk for a series novel
    # (Contract 2.6 Task 5, Rule 7): a series override the run asked
    # under is inside the recorded fingerprint and the snapshot below.
    sources = await prompt_sources(
        session, owner(job), CONSISTENCY_KEY, novel_id, series_id=novel.series_id
    )
    identity = PromptIdentity(
        CONSISTENCY_KEY,
        await prompt_fingerprint(
            session,
            owner(job),
            CONSISTENCY_KEY,
            novel_id,
            series_id=novel.series_id,
            sources=sources,
        ),
    )
    run = await start_run(
        session,
        owner(job),
        job=job,
        analysis="knowledge.check-consistency",
        novel_id=novel_id,
        versions=versions,
        prompt=identity,
        schema=FINDINGS_SCHEMA,
        resolved=resolved,
    )

    async def audit(call: AuditedCall) -> None:
        # Each real pass — malformed, raising, retried or the final failed
        # job attempt — is booked at once in its own short transaction, so a
        # later rollback of the job handler cannot erase it. The row names the
        # job, the run and the prompt key so the audit joins the run record in
        # one hop; a failed parse or raise carries its own outcome and code.
        failure = call.failure_text
        await book_call(
            attempt_id=call.attempt_id,
            user_id=owner(job),
            task_key="knowledge.check-consistency",
            provider_kind=resolved.kind,
            model=resolved.model,
            latency_ms=call.latency_ms,
            status="error" if failure is not None or call.parse_error is not None else "ok",
            prompt_text=call.prompt,
            response_text=call.answer,
            error=failure or call.parse_error,
            error_code=(
                str(error_code(call.failure))
                if call.failure is not None
                else ErrorCode.EXTRACTION_FAILED
                if call.parse_error is not None
                else None
            ),
            input_tokens=call.usage.input_tokens if call.usage else None,
            output_tokens=call.usage.output_tokens if call.usage else None,
            novel_id=novel_id,
            prompt_key=CONSISTENCY_KEY,
            job_id=job.id,
            run_id=run.id,
            profile_id=resolved.profile_id,
            base_url=resolved.base_url,
            kind=resolved.kind,
            info=resolved.info,
        )

    findings: list[EvidenceFinding] = []
    seen: set[str] = set()
    # The quote counters (design §9.2): every offered reading is either
    # dropped at parse, resolved into a span, or one of the two kinds of
    # evidence-free quote the outcome reports — the dedup-skipped subset and
    # the total that made no span.
    offered_quotes = 0
    dropped_quotes = 0
    deduplicated_quotes = 0
    done = 0
    total = sum(len(group) for group in groups)
    if total:
        # A re-run must not inherit the previous run's percentage.
        await report(0)
    for group in groups:
        # Render through the snapshot: the entry source and every include
        # come from the map the run recorded, so each group renders exactly
        # what the fingerprint hashed. (Without the snapshot the chain would
        # re-read the effective rows and could drift mid-run.)
        rendered = await render(
            session,
            owner(job),
            CONSISTENCY_KEY,
            consistency_variables(
                entities=canon,
                chapters=[(chapter.title, prose.get(chapter.id, "")) for chapter in group],
            ),
            novel_id=novel_id,
            source=sources[CONSISTENCY_KEY],
            sources=sources,
        )
        found = await ask_structured(
            resolved.provider,
            rendered,
            schema=FINDINGS_SCHEMA,
            parse=parse_findings,
            audit=audit,
            max_tokens=resolved.resolved_output_tokens,
        )
        offered_quotes += sum(len(finding.quotes) for finding in found)
        dropped_quotes += sum(finding.dropped_quotes for finding in found)
        for finding in found:
            # Resolve against the producing group before dedup (design §9.2).
            # A duplicate's resolutions are discarded; its quotes count
            # toward deduplicated_quotes and write no spans.
            resolved_quotes = _resolve_quotes(finding, group, version_by_scene, sources_by_chapter)
            if finding.summary in seen:
                deduplicated_quotes += len(finding.quotes)
                continue
            seen.add(finding.summary)
            findings.append(EvidenceFinding(finding, resolved_quotes))
        done += len(group)
        await report(round(done / total * 100))

    repository = ConsistencyFindingRepository(session, owner(job))
    filed = await repository.create_many(
        novel_id, [entry.parsed for entry in findings], run_id=run.id
    )
    filed_by_summary = {row.summary: row for row in filed}
    spans_written = 0
    for entry in findings:
        row = filed_by_summary.get(entry.parsed.summary)
        if row is None:
            # Already pending in the database: the summary dedup skipped the
            # finding, and its well-formed quotes wrote no evidence.
            deduplicated_quotes += len(entry.parsed.quotes)
            continue
        spans = [
            await attach_evidence(session, owner(job), quote.version, quote.hit)
            for quote in entry.evidence
        ]
        if spans:
            # No span for an unfiled finding: the links ride the finding
            # that exists, in the transaction the commit lands them in.
            await repository.link_evidence(row.id, [span.id for span in spans])
        spans_written += len(spans)
    unresolved_quotes = dropped_quotes + offered_quotes - spans_written
    outcome: dict[str, object] = {
        "findings": len(filed),
        "skipped_chapters": skipped,
        "run_id": str(run.id),
        "unresolved_quotes": unresolved_quotes,
        "deduplicated_quotes": deduplicated_quotes,
    }
    await finish_run(session, run, outcome)
    await report(100)
    await session.commit()
    return outcome
