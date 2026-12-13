"""Knowledge findings seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import cast
from uuid import UUID  # noqa: TC003

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import (
    FindingAlreadyReviewedError,
    NotFoundError,
)
from app.capabilities.knowledge.evidence import live_scene_ids, spans_with_sources
from app.capabilities.knowledge.repository import ACKNOWLEDGED, DISMISSED, PENDING
from app.capabilities.knowledge.schemas import EvidenceRead, FindingRead, Resolution
from app.kernel.contracts.models import ConsistencyFinding  # noqa: TC001


class FindingMixin(KnowledgeServiceBase):
    async def _compose_findings(self, rows: Sequence[ConsistencyFinding]) -> list[FindingRead]:
        """Each finding with its evidence, in three reads for the whole page.

        One ``evidence_ids`` call for the page, one ``spans_with_sources``
        call over all span ids, one ``live_scene_ids`` call: the reported
        resolution is ``stale`` when a span's scene is gone — derived at the
        read, writing nothing — and the stored state otherwise. The spans
        answer as facts (stamp and scene id), never the manuscript text.
        """
        links = await self.findings.evidence_ids([row.id for row in rows])
        span_ids = [span_id for ids in links.values() for span_id in ids]
        pairs = await spans_with_sources(self.session, self.user_id, span_ids)
        spans = {span.id: (span, facts) for span, facts in pairs}
        live: set[UUID] = (
            await live_scene_ids(self.session, self.user_id, rows[0].novel_id) if rows else set()
        )
        composed: list[FindingRead] = []
        for row in rows:
            evidence: list[EvidenceRead] = []
            for span_id in links.get(row.id, []):
                pair = spans.get(span_id)
                if pair is None:  # another user's link cannot answer here
                    continue
                span, facts = pair
                # The column is String(16); the writer only ever stores the
                # resolver's vocabulary, so the read re-binds it — the one
                # place the stored str meets the read's Resolution.
                resolution = (
                    "stale" if facts.scene_id not in live else cast("Resolution", span.resolution)
                )
                evidence.append(
                    EvidenceRead(
                        quote=span.quote,
                        prefix=span.prefix,
                        suffix=span.suffix,
                        scene_id=facts.scene_id,
                        source_hash=facts.content_hash,
                        resolution=resolution,
                    )
                )
            composed.append(
                FindingRead(
                    id=row.id,
                    novel_id=row.novel_id,
                    summary=row.summary,
                    detail=row.detail,
                    status=row.status,
                    run_id=row.run_id,
                    evidence=evidence,
                    created_at=row.created_at,
                )
            )
        return composed

    async def list_findings(self, novel_id: UUID, status: str = PENDING) -> Sequence[FindingRead]:
        """Return findings in the requested review state, oldest first, each
        with its evidence composed onto the read.

        Default to pending; raise NotFoundError for an absent or unowned novel.
        """
        await self._own_novel(novel_id)
        return await self._compose_findings(await self.findings.list_for_novel(novel_id, status))

    async def acknowledge_finding(self, finding_id: UUID) -> FindingRead:
        """Acknowledge: consume the finding — seen, and the text stays as it is.

        The suggestion queue's exactly-once, for the second review lane: the
        repository's row lock plus the pending check makes a concurrent
        verdict wait for this commit and then read a consumed row.

        Commit and return the composed read. Raise NotFoundError for an absent or
        unowned finding, or FindingAlreadyReviewedError if no longer pending.
        """
        finding = await self.findings.locked(finding_id)
        if finding is None:
            raise NotFoundError("finding not found")
        if finding.status != PENDING:
            raise FindingAlreadyReviewedError
        finding.status = ACKNOWLEDGED
        await self.session.commit()
        return (await self._compose_findings([finding]))[0]

    async def dismiss_finding(self, finding_id: UUID) -> FindingRead:
        """Dismiss: mark the finding dismissed, with acknowledge's exactly-once.

        Commit and return the composed read for the retained row. Raise
        NotFoundError for an absent or unowned finding, or
        FindingAlreadyReviewedError if no longer pending.
        """
        finding = await self.findings.locked(finding_id)
        if finding is None:
            raise NotFoundError("finding not found")
        if finding.status != PENDING:
            raise FindingAlreadyReviewedError
        finding.status = DISMISSED
        await self.session.commit()
        return (await self._compose_findings([finding]))[0]
