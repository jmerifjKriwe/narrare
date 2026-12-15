"""Proposal persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import paths stand.
Both repositories are scoped to one user (rule 4): every query starts from
the scoped base, and the locked reads are the accept path's exactly-once
gate — proposal and hunks are taken ``FOR UPDATE`` under the book lock the
service holds first, so two concurrent decisions on one proposal queue
instead of double-applying.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from app.capabilities.writing.models import Proposal, ProposalHunk
from app.kernel.db.base import ScopedRepository


class ProposalRepository(ScopedRepository[Proposal]):
    """The proposals, scoped to one user."""

    model = Proposal

    async def locked(self, proposal_id: UUID) -> Proposal | None:
        """The row with its row lock taken (SELECT ... FOR UPDATE), scoped.

        The accept/discard exactly-once guarantee, the
        ``EntitySuggestionRepository.locked`` pattern: a concurrent decision
        waits for this commit and then reads the decided state.
        """
        return await self.session.scalar(
            self.query().where(Proposal.id == proposal_id).with_for_update()
        )

    async def list_for_scene(self, scene_id: UUID, status: str) -> Sequence[Proposal]:
        """One scene's proposals in the requested state, oldest first."""
        result = await self.session.scalars(
            self.query()
            .where(Proposal.scene_id == scene_id, Proposal.status == status)
            .order_by(Proposal.created_at, Proposal.id)
        )
        return result.all()

    async def create(
        self,
        *,
        novel_id: UUID,
        scene_id: UUID,
        kind: str,
        status: str,
        body_version: str,
        base_passage: str,
        base_start: int,
        instruction: str | None,
        prompt_version: str | None,
        schema_version: str | None,
        model_config_hash: str | None,
        job_id: UUID | None,
        run_id: UUID | None,
        source_version_id: UUID | None,
    ) -> Proposal:
        """Flush a new proposal without committing; the commit is the caller's."""
        proposal = Proposal(
            user_id=self.user_id,
            novel_id=novel_id,
            scene_id=scene_id,
            kind=kind,
            status=status,
            body_version=body_version,
            base_passage=base_passage,
            base_start=base_start,
            instruction=instruction,
            prompt_version=prompt_version,
            schema_version=schema_version,
            model_config_hash=model_config_hash,
            job_id=job_id,
            run_id=run_id,
            source_version_id=source_version_id,
        )
        self.session.add(proposal)
        await self.session.flush()
        return proposal


class ProposalHunkRepository(ScopedRepository[ProposalHunk]):
    """The proposal hunks, scoped to one user."""

    model = ProposalHunk

    async def list_for_proposals(self, proposal_ids: Sequence[UUID]) -> Sequence[ProposalHunk]:
        """Every listed proposal's hunks in review order, one query (the read model)."""
        if not proposal_ids:
            return []
        result = await self.session.scalars(
            self.query()
            .where(ProposalHunk.proposal_id.in_(proposal_ids))
            .order_by(ProposalHunk.proposal_id, ProposalHunk.ordinal)
        )
        return result.all()

    async def locked_for_proposal(self, proposal_id: UUID) -> Sequence[ProposalHunk]:
        """One proposal's hunks with their row locks taken, in review order.

        The decision paths read and mutate the whole set (the status
        recompute counts the pending rest), and every row the decision
        counts must be the committed one: a concurrent decision on a
        sibling hunk waits at this lock, then re-reads the decided state —
        one winner, one refusal, per hunk.
        """
        result = await self.session.scalars(
            self.query()
            .where(ProposalHunk.proposal_id == proposal_id)
            .order_by(ProposalHunk.ordinal)
            .with_for_update()
        )
        return result.all()

    async def create(
        self,
        *,
        proposal_id: UUID,
        ordinal: int,
        base_start: int,
        base_end: int,
        replacement: str,
        quote: str,
        prefix: str,
        suffix: str,
    ) -> ProposalHunk:
        """Flush a new pending hunk without committing; the commit is the caller's."""
        hunk = ProposalHunk(
            user_id=self.user_id,
            proposal_id=proposal_id,
            ordinal=ordinal,
            base_start=base_start,
            base_end=base_end,
            replacement=replacement,
            quote=quote,
            prefix=prefix,
            suffix=suffix,
        )
        self.session.add(hunk)
        await self.session.flush()
        return hunk
