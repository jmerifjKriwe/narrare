"""Document, chunk, entity, relation and suggestion persistence. All scoped to one user."""

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID  # noqa: TC003

from sqlalchemy import and_, any_, func, or_, select

from app.capabilities.knowledge.models import (
    AnalysisRun,
    EvidenceSpan,
    FindingEvidence,
    RunSource,
    SourceVersion,
)
from app.kernel.contracts.models import (
    Chunk,
    ConsistencyFinding,
    Document,
    Entity,
    EntityRelation,
    EntitySuggestion,
    Novel,
    Scene,
)
from app.kernel.db.base import ScopedRepository
from app.kernel.jobs.models import Job
from app.kernel.llm.models import LlmCall

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.capabilities.knowledge.prompts import ParsedEntity, ParsedFinding

# The review contract's three states. A suggestion is born pending and is
# consumed exactly once — accepted or discarded — by the service, in one
# transaction; these are the only values the status column ever carries.
PENDING = "pending"
ACCEPTED = "accepted"
DISCARDED = "discarded"

# The finding queue's consumed states; a finding is born pending too, and is
# consumed by acknowledge or dismiss — the same contract, its own words.
ACKNOWLEDGED = "acknowledged"
DISMISSED = "dismissed"

ENTITY_SEARCH_THRESHOLD = 0.5
"""The word_similarity floor of the list's ``q`` tier (D6: measured against
realistic misspellings, starting at 0.5 — the plain-similarity 0.8 of the
dedup tier would not find Katharina typed as Kathrina)."""


def entity_search_text(name: str, aliases: Sequence[str], tags: Sequence[str]) -> str:
    """The maintained concatenation the ``q`` tier searches: identity words.

    One writer keeps the column honest: the repository computes it on
    create, and the service recomputes it on every write that moves the
    identity words (update, merge).
    """
    return " ".join([name, *aliases, *tags])


async def scenes_for_chapter(
    session: AsyncSession, user_id: UUID, chapter_id: UUID
) -> Sequence[Scene]:
    """One chapter's scenes in position order, owner-scoped.

    The extraction job's single scene read (contract 2.1): the prompt's
    joined prose and the run's input versions both derive from this one
    result, so they can never disagree about which text was read.
    """
    result = await session.scalars(
        select(Scene)
        .where(Scene.chapter_id == chapter_id, Scene.user_id == user_id)
        .order_by(Scene.position)
    )
    return result.all()


async def touch_novel(session: AsyncSession, user_id: UUID, novel_id: UUID) -> None:
    """Advance the parent novel's ``updated_at`` from a canon write (D8).

    Writing's ``touch_novel`` shape, this capability's own copy — no
    capability imports another. The scoped select answers absent for
    another user's row, the assignment rides the caller's transaction,
    and the commit is the write path's own: working on the canon counts
    as touching the book, so the bump belongs inside the write that
    earns it. A write that changes nothing the export archive carries
    (documents, findings, enqueues, a discard) never calls this.
    """
    novel = await session.scalar(
        select(Novel).where(Novel.id == novel_id, Novel.user_id == user_id)
    )
    if novel is not None:
        novel.updated_at = datetime.now(UTC)


async def novel_series_id(session: AsyncSession, user_id: UUID, novel_id: UUID) -> UUID | None:
    """The series a novel belongs to, scoped - ``None`` for a standalone
    novel and for one the caller does not own alike (the scope invariant
    reads both as no shared series). Lives here with ``touch_novel``:
    the repository file is where this capability's scoped novel reads
    ride, never hand-written comparisons in the service seams."""
    novel = await session.scalar(
        select(Novel).where(Novel.id == novel_id, Novel.user_id == user_id)
    )
    return novel.series_id if novel is not None else None


async def member_novel_ids(session: AsyncSession, user_id: UUID, series_id: UUID) -> list[UUID]:
    """Every volume id of one series, scoped - the touch policy's member
    list (Contract 2.6, base.py ``_touch_series_volumes``)."""
    rows = await session.scalars(
        select(Novel.id).where(Novel.series_id == series_id, Novel.user_id == user_id)
    )
    return list(rows.all())


class DocumentRepository(ScopedRepository[Document]):
    model = Document

    async def list(self) -> Sequence[Document]:
        result = await self.session.scalars(self.query().order_by(Document.created_at.desc()))
        return result.all()

    async def create(
        self,
        title: str,
        embedding_width: int,
        byte_size: int,
        embedding_profile_id: UUID | None = None,
    ) -> Document:
        """The row, stamped with the generation that embedded it — the active
        profile's id, or None for the environment's."""
        document = Document(
            user_id=self.user_id,
            title=title,
            embedding_width=embedding_width,
            byte_size=byte_size,
            embedding_profile_id=embedding_profile_id,
        )
        self.session.add(document)
        await self.session.flush()
        return document

    async def get(self, document_id: UUID) -> Document | None:
        """The row, scoped: another user's document answers as absent, the
        way every scoped read in this product answers."""
        return await self.session.scalar(self.query().where(Document.id == document_id))

    async def delete(self, document: Document) -> None:
        """Mark the supplied document for deletion; the caller commits the change."""
        await self.session.delete(document)

    async def next_stale(self, generation: UUID | None) -> Document | None:
        """The oldest document outside the generation, or None when the
        corpus sits wholly inside it — the re-embed walk's next step, read
        fresh each round so a concurrent generation switch is seen."""
        return await self.session.scalar(
            self.query()
            .where(Document.embedding_profile_id.is_distinct_from(generation))
            .order_by(Document.created_at)
            .limit(1)
        )


class ChunkRepository(ScopedRepository[Chunk]):
    model = Chunk

    async def count_chunks(self, document_ids: Sequence[UUID]) -> dict[UUID, int]:
        """{document_id: passage count} for the given documents, scoped to
        this user — one GROUP BY, one round trip, however many rows the
        list shows. A document without passages is simply absent from the
        answer; the caller reads the zero."""
        if not document_ids:
            return {}
        result = await self.session.execute(
            select(Chunk.document_id, func.count())
            .where(self.owned(), Chunk.document_id.in_(document_ids))
            .group_by(Chunk.document_id)
        )
        return dict(result.all())

    async def of_document(self, document_id: UUID) -> Sequence[Chunk]:
        """The document's chunks, in reading order."""
        result = await self.session.scalars(
            self.query().where(Chunk.document_id == document_id).order_by(Chunk.position)
        )
        return result.all()

    async def create_many(
        self,
        document_id: UUID,
        texts: Sequence[str],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        for position, (text, vector) in enumerate(zip(texts, vectors, strict=True)):
            self.session.add(
                Chunk(
                    user_id=self.user_id,
                    document_id=document_id,
                    position=position,
                    text=text,
                    embedding=list(vector),
                )
            )
        await self.session.flush()


class EntityRepository(ScopedRepository[Entity]):
    model = Entity

    async def get(self, entity_id: UUID) -> Entity | None:
        """The row, scoped: another user's entity answers as absent, the
        way every scoped read in this product answers."""
        return await self.session.scalar(self.query().where(Entity.id == entity_id))

    async def list(self) -> Sequence[Entity]:
        """Every entity of this user, across novels: oldest first.

        The embedding width is the user corpus's, not a novel's — the
        re-embed must reach every row, whichever novel keeps it."""
        result = await self.session.scalars(self.query().order_by(Entity.created_at))
        return result.all()

    async def list_for_novel(
        self,
        novel_id: UUID,
        *,
        type: str | None = None,  # pylint: disable=redefined-builtin
        tag: str | None = None,
        q: str | None = None,
    ) -> Sequence[Entity]:
        """This user's entities in the novel: oldest first, or — when ``q``
        carries words — ranked by trigram similarity against search_text.

        ``type`` and ``tag`` are exact filters, the tag as JSONB containment.
        The ``q`` tier folds case and diacritics on both sides and keeps
        every row whose word similarity reaches the threshold; the plain
        created_at order stays the answer when nothing narrows it. The
        unaccented expression scans at novel scale, so the index stays a
        plain gin_trgm_ops on the column (§9.1).
        """
        statement = self.query().where(Entity.novel_id == novel_id)
        if type:
            statement = statement.where(Entity.type == type)
        if tag:
            statement = statement.where(Entity.tags.contains([tag]))
        needle = (q or "").strip()
        if needle:
            similarity = func.word_similarity(
                func.unaccent(func.lower(needle)),
                func.unaccent(func.lower(Entity.search_text)),
            )
            statement = statement.where(similarity >= ENTITY_SEARCH_THRESHOLD).order_by(
                similarity.desc(), Entity.created_at
            )
        else:
            statement = statement.order_by(Entity.created_at)
        result = await self.session.scalars(statement)
        return result.all()

    async def create(
        self,
        novel_id: UUID | None,
        name: str,
        type: str,  # pylint: disable=redefined-builtin
        content: str,
        aliases: Sequence[str],
        tags: Sequence[str],
        *,
        series_id: UUID | None = None,
        overrides_entity_id: UUID | None = None,
    ) -> Entity:
        """Flush a new entity for this user without committing the transaction.

        ``search_text`` is computed here from the identity words — the one
        writer, so the column cannot drift from name, aliases and tags.
        Exactly one owner rides the row (Contract 2.6): pass the novel
        for a volume row, the series for a canon row; an overlay passes
        its novel plus the canon it shadows. The table's CHECKs are the
        backstop for a caller that passes neither or both.
        """
        entity = Entity(
            user_id=self.user_id,
            novel_id=novel_id,
            series_id=series_id,
            overrides_entity_id=overrides_entity_id,
            name=name,
            type=type,
            content=content,
            aliases=list(aliases),
            tags=list(tags),
            search_text=entity_search_text(name, aliases, tags),
        )
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def list_for_series(
        self,
        series_id: UUID,
        *,
        type: str | None = None,  # pylint: disable=redefined-builtin
        tag: str | None = None,
        q: str | None = None,
    ) -> Sequence[Entity]:
        """This user's series canon: the series twin of
        :meth:`list_for_novel`, same filters and trigram tier over
        ``search_text``, so a novel's effective list can rank its volume
        rows and its canon by one rule."""
        statement = self.query().where(Entity.series_id == series_id)
        if type:
            statement = statement.where(Entity.type == type)
        if tag:
            statement = statement.where(Entity.tags.contains([tag]))
        needle = (q or "").strip()
        if needle:
            similarity = func.word_similarity(
                func.unaccent(func.lower(needle)),
                func.unaccent(func.lower(Entity.search_text)),
            )
            statement = statement.where(similarity >= ENTITY_SEARCH_THRESHOLD).order_by(
                similarity.desc(), Entity.created_at
            )
        else:
            statement = statement.order_by(Entity.created_at)
        result = await self.session.scalars(statement)
        return result.all()

    async def delete(self, entity: Entity) -> None:
        """Mark the supplied entity for deletion; the caller commits the change."""
        await self.session.delete(entity)

    async def locked(self, entity_id: UUID) -> Entity | None:
        """The row with its row lock taken (SELECT ... FOR UPDATE), scoped.

        The merge's fold reads the survivor's fields before it writes
        them, so two concurrent merges into one survivor must serialize:
        the lock makes the second transaction wait for the first one's
        commit and then read the folded row — one fold on top of the
        other, where two plain reads would both fold from the same
        pre-fold state and the later commit would overwrite the earlier
        fold, whose source is deleted and unrecoverable.

        The same lock also answers a concurrent edge write on the
        relation paths: every knowledge relation write takes
        ``FOR KEY SHARE`` on both entity ends (see :meth:`lock_end`), and
        that mode conflicts with ``FOR UPDATE``. An edge write naming the
        merged-away source
        that lands before the lock is folded with the merge's edge work;
        one that arrives while the lock is held waits for the merge's
        commit, then sees the deleted source row and is refused as the
        scoped absence; one naming only the survivor waits on the same
        lock, lands after the commit, and stands. So an edge can be
        neither accepted and then cascaded away by the merge, nor slip
        past it unvisited.
        """
        # ``populate_existing``: the canon moves peek the row unlocked to
        # choose their novel lock set, then re-read it here under the
        # locks — the re-read must answer the row as it stands after the
        # novel-lock wait, not the instance cached at the peek.
        return await self.session.scalar(
            self.query()
            .where(Entity.id == entity_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def lock_end(self, entity_id: UUID) -> Entity | None:
        """The row with its end lock taken (SELECT ... FOR KEY SHARE), scoped.

        Every knowledge relation write locks an edge's two ends through
        this method, one statement per row in ascending id order. (One
        ordered ``ORDER BY id ... FOR UPDATE`` statement would also lock
        in sorted order — Postgres sorts before locking, the rule the
        kernel bulk move's batched lock relies on — but these callers
        need the per-row scoped answer, absent ends included.) The
        merge walks the same pair ascending with ``FOR UPDATE``, which
        conflicts with this mode; two walks in one order wait for each
        other instead of deadlocking, and the insert's own foreign-key
        check finds each end already held at the strength it needs.
        ``populate_existing`` is the recheck edge of the novel-first
        order: callers peeked the ends unlocked to choose their novel
        lock set, so this re-read must answer what the rows say under
        the locks, not the cached peek.

        Key share, not update: two edge writes that share an end take
        compatible locks and still run together, and a merge or a delete of
        the end is the only thing they wait for. An absent row is the scoped
        absence — including one a merge folded away between the caller's
        read and this lock.

        ``read=True`` is not decoration: SQLAlchemy emits
        ``FOR NO KEY UPDATE`` for ``key_share`` alone, a mode that conflicts
        with itself, and only ``FOR KEY SHARE`` when both flags ride along.
        """
        return await self.session.scalar(
            self.query()
            .where(Entity.id == entity_id)
            .with_for_update(read=True, key_share=True)
            .execution_options(populate_existing=True)
        )


class RelationRepository(ScopedRepository[EntityRelation]):
    model = EntityRelation

    async def get(self, relation_id: UUID) -> EntityRelation | None:
        """The edge, scoped: another user's relation answers as absent, the
        way every scoped read in this product answers."""
        return await self.session.scalar(self.query().where(EntityRelation.id == relation_id))

    async def locked(self, relation_id: UUID) -> EntityRelation | None:
        """The edge with its row lock taken (SELECT ... FOR UPDATE), scoped.

        A retype or delete reads the edge before it knows which entity ends
        to lock (the merge's own order is ends first), so this is the re-read
        once the ends are held: a merge that re-pointed the edge in that
        window has committed and its row is what this answers; one that
        folded the edge away leaves no row, the scoped absence. The lock
        also serializes two retypes of the same edge.

        ``populate_existing`` is the point: the instance carried since the
        first read holds the pre-fold values, and this read is what makes the
        caller write what the row now says.
        """
        return await self.session.scalar(
            self.query()
            .where(EntityRelation.id == relation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def list_for_entity(self, entity_id: UUID) -> Sequence[EntityRelation]:
        """The entity's edges, both directions, oldest first."""
        result = await self.session.scalars(
            self.query()
            .where(
                (EntityRelation.from_entity_id == entity_id)
                | (EntityRelation.to_entity_id == entity_id)
            )
            .order_by(EntityRelation.created_at)
        )
        return result.all()

    async def list_for_novel(self, novel_id: UUID) -> Sequence[EntityRelation]:
        """The novel's whole edge set, oldest first.

        An edge joins one story (the create path enforces it, a merge
        cannot cross novels), so matching either end against this novel's
        entities is the union of the novel's entities' relations — the
        graph canvas's read path, without the client's N+1 fan-out.
        """
        entity_ids = select(Entity.id).where(
            Entity.novel_id == novel_id, Entity.user_id == self.user_id
        )
        result = await self.session.scalars(
            self.query()
            .where(
                (EntityRelation.from_entity_id.in_(entity_ids))
                | (EntityRelation.to_entity_id.in_(entity_ids))
            )
            .order_by(EntityRelation.created_at)
        )
        return result.all()

    async def list_for_both_ends(self, entity_ids: Sequence[UUID]) -> Sequence[EntityRelation]:
        """Every edge whose both ends stand in the given set, oldest first.

        A novel's graph read (Contract 2.6): the effective canon is the
        set, and an edge shows exactly when both its ends show — a
        canon-canon edge with it in every member volume, a volume edge
        only in its own volume, never a dangling half into another
        book's row.
        """
        if not entity_ids:
            return []
        # One array bind per end via ANY (HeyDeer H4), never two IN lists:
        # an IN list binds one parameter per id, twice over, and past
        # ~16k effective entities the pair crosses asyncpg's 32767-
        # argument limit even when no edge exists. ANY binds the whole
        # set as a single array parameter per end, so the parameter count
        # stays bounded (user scope + two arrays) whatever the set size,
        # with semantics identical to the IN pair — both ends in the set,
        # duplicates and order of the set irrelevant, oldest first. A
        # subquery over a VALUES list was the alternative: it keeps one
        # parameter only by inlining the ids as SQL literals and building
        # a derived set per query, where ANY is the driver's one array.
        ids = list(entity_ids)
        result = await self.session.scalars(
            self.query()
            .where(
                EntityRelation.from_entity_id == any_(ids),  # pyright: ignore[reportArgumentType]  # sequence binds as one array
                EntityRelation.to_entity_id == any_(ids),  # pyright: ignore[reportArgumentType]
            )
            .order_by(EntityRelation.created_at)
        )
        return result.all()

    async def edge(
        self, from_entity_id: UUID, to_entity_id: UUID, relation_type: str
    ) -> EntityRelation | None:
        """The exact edge, scoped: the duplicate check's look-before-write."""
        return await self.session.scalar(
            self.query().where(
                EntityRelation.from_entity_id == from_entity_id,
                EntityRelation.to_entity_id == to_entity_id,
                EntityRelation.relation_type == relation_type,
            )
        )

    async def create(
        self,
        from_entity_id: UUID,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
    ) -> EntityRelation:
        """Flush a new edge for this user without committing the transaction."""
        relation = EntityRelation(
            user_id=self.user_id,
            from_entity_id=from_entity_id,
            to_entity_id=to_entity_id,
            relation_type=relation_type,
            note=note,
        )
        self.session.add(relation)
        await self.session.flush()
        return relation

    async def delete(self, relation: EntityRelation) -> None:
        """Mark the supplied edge for deletion; the caller commits the change."""
        await self.session.delete(relation)


class EntitySuggestionRepository(ScopedRepository[EntitySuggestion]):
    model = EntitySuggestion

    async def list_for_novel(self, novel_id: UUID, status: str) -> Sequence[EntitySuggestion]:
        """Return this user's suggestions in the given review state, oldest first."""
        result = await self.session.scalars(
            self.query()
            .where(EntitySuggestion.novel_id == novel_id, EntitySuggestion.status == status)
            .order_by(EntitySuggestion.created_at)
        )
        return result.all()

    async def create_many(
        self, novel_id: UUID, chapter_id: UUID, entities: Sequence[ParsedEntity]
    ) -> None:
        """File one suggestion per parsed entity, all pending review.

        The dedupe ruling: a parsed entity whose (chapter, name, type) is
        already pending files nothing — a re-run, the outage retry's shape,
        answers with the rows the queue already holds instead of stacking a
        second set behind them. The skip reads only pending rows, which is
        the asymmetry by design: accept or discard consumes a suggestion,
        so after a review the same key files fresh on the next run — the
        writer's decision is the only thing that reopens a filed key.
        """
        result = await self.session.scalars(
            self.query().where(
                EntitySuggestion.chapter_id == chapter_id,
                EntitySuggestion.status == PENDING,
            )
        )
        # The set is the filed identity: what the query found still pending,
        # joined by every key this run files — a provider answer naming the
        # same (name, type) twice is one suggestion, not two.
        filed = {(row.name, row.type) for row in result.all()}
        for entity in entities:
            key = (entity.name, entity.type)
            if key in filed:
                continue
            filed.add(key)
            self.session.add(
                EntitySuggestion(
                    user_id=self.user_id,
                    novel_id=novel_id,
                    chapter_id=chapter_id,
                    name=entity.name,
                    type=entity.type,
                    description=entity.description,
                    # the proposals ride the row exactly as parsed — accept
                    # resolves them; the JSON speaks the answer's own keys
                    relations=[
                        {"target": relation.target, "type": relation.relation_type}
                        for relation in entity.relations
                    ],
                    status=PENDING,
                )
            )
        await self.session.flush()

    async def locked(self, suggestion_id: UUID) -> EntitySuggestion | None:
        """The suggestion with its row lock taken (SELECT ... FOR UPDATE).

        Review is exactly-once, and the guarantee must hold for two requests
        in flight at once, not just two sequential ones. The lock makes the
        second transaction wait for the first one's commit and then read the
        consumed status — one winner, one refusal — where two plain reads
        would both see ``pending`` and both consume.
        """
        return await self.session.scalar(
            self.query().where(EntitySuggestion.id == suggestion_id).with_for_update()
        )


class ConsistencyFindingRepository(ScopedRepository[ConsistencyFinding]):
    model = ConsistencyFinding

    async def list_for_novel(self, novel_id: UUID, status: str) -> Sequence[ConsistencyFinding]:
        """Return this user's findings in the given review state, oldest first."""
        result = await self.session.scalars(
            self.query()
            .where(ConsistencyFinding.novel_id == novel_id, ConsistencyFinding.status == status)
            .order_by(ConsistencyFinding.created_at)
        )
        return result.all()

    async def create_many(
        self, novel_id: UUID, findings: Sequence[ParsedFinding], *, run_id: UUID | None = None
    ) -> Sequence[ConsistencyFinding]:
        """File one finding per parsed contradiction, all pending review, and
        answer the rows it filed, in input order.

        The check names the run that found its findings — the run metadata is
        mandatory for a provider run (design §14 rule 2); the default keeps
        the legacy shape available, NULL reading as pre-wave on the read.

        The dedupe ruling, mirroring the suggestion queue's: a parsed finding
        whose summary is already pending files nothing — a re-run, the outage
        retry's shape, answers with the rows the queue already holds instead
        of stacking a second set behind them. The answer carries the filed
        rows only, never the summaries it skipped, so the caller can attach
        evidence to findings that exist and count the skipped ones' quotes.
        The skip reads only pending rows, which is the asymmetry by design:
        acknowledge or dismiss consumes a finding, so after a review the same
        summary files fresh on the next run — the writer's decision is the
        only thing that reopens a filed summary.
        """
        result = await self.session.scalars(
            self.query().where(
                ConsistencyFinding.novel_id == novel_id,
                ConsistencyFinding.status == PENDING,
            )
        )
        # The set is the filed identity: what the query found still pending,
        # joined by every summary this run files — a provider answer naming
        # the same contradiction twice is one finding, not two.
        filed = {row.summary for row in result.all()}
        rows: list[ConsistencyFinding] = []
        for finding in findings:
            if finding.summary in filed:
                continue
            filed.add(finding.summary)
            row = ConsistencyFinding(
                user_id=self.user_id,
                novel_id=novel_id,
                summary=finding.summary,
                detail=finding.detail,
                status=PENDING,
                run_id=run_id,
            )
            self.session.add(row)
            rows.append(row)
        await self.session.flush()
        return tuple(rows)

    async def link_evidence(self, finding_id: UUID, span_ids: Sequence[UUID]) -> None:
        """Write the finding's evidence links; the caller's commit lands them.

        One link per pair — a finding cites a span once — in the order the
        caller resolved the quotes, so the read model's evidence list keeps
        the answer's own order.
        """
        for span_id in span_ids:
            self.session.add(
                FindingEvidence(user_id=self.user_id, finding_id=finding_id, span_id=span_id)
            )
        await self.session.flush()

    async def evidence_ids(self, finding_ids: Sequence[UUID]) -> dict[UUID, list[UUID]]:
        """The span ids behind each of the caller's findings, scoped.

        Grouped in span creation order, so the read model composes each
        finding's evidence in the order the quotes were attached. The order
        rides ``created_at``: :func:`attach_evidence
        <app.capabilities.knowledge.evidence.attach_evidence>` flushes each
        span as it writes it, so the column differs between a finding's
        spans. ``id`` is a random uuid4 — a tie-break for a clock collision,
        never an order."""
        if not finding_ids:
            return {}
        rows = (
            await self.session.execute(
                select(FindingEvidence.finding_id, FindingEvidence.span_id)
                .join(EvidenceSpan, FindingEvidence.span_id == EvidenceSpan.id)
                .where(
                    FindingEvidence.finding_id.in_(finding_ids),
                    FindingEvidence.user_id == self.user_id,
                    EvidenceSpan.user_id == self.user_id,
                )
                .order_by(EvidenceSpan.created_at, EvidenceSpan.id)
            )
        ).all()
        grouped: dict[UUID, list[UUID]] = {}
        for finding_id, span_id in rows:
            grouped.setdefault(finding_id, []).append(span_id)
        return grouped

    async def locked(self, finding_id: UUID) -> ConsistencyFinding | None:
        """The finding with its row lock taken (SELECT ... FOR UPDATE) —
        the suggestion queue's exactly-once guarantee, for the finding's
        acknowledge and dismiss."""
        return await self.session.scalar(
            self.query().where(ConsistencyFinding.id == finding_id).with_for_update()
        )


class UsageFacts(NamedTuple):
    """One run's aggregated audit figures, before the read schema (the
    kernel-liftable shape contract 2.8 reuses, design section 9).

    priced_calls and unpriced_calls are factual coverage counts over
    cost_usd, returned alongside the sum in both readings (see
    usage_facts_for); they default to 0 so the existing positional
    constructions stay valid.
    """

    calls: int
    errors: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None
    priced_calls: int = 0
    unpriced_calls: int = 0


class FindingRefFacts(NamedTuple):
    """One filed finding as the runs detail references it."""

    id: UUID
    summary: str
    status: str


class RunRepository(ScopedRepository[AnalysisRun]):
    model = AnalysisRun

    async def list_for_novel(
        self, novel_id: UUID, analysis: str | None, limit: int
    ) -> Sequence[AnalysisRun]:
        """Return this user's runs for the novel, newest first (the id is
        the tiebreaker, so equal timestamps still order stably)."""
        stmt = self.query().where(AnalysisRun.novel_id == novel_id)
        if analysis is not None:
            stmt = stmt.where(AnalysisRun.analysis == analysis)
        result = await self.session.scalars(
            stmt.order_by(AnalysisRun.created_at.desc(), AnalysisRun.id.desc()).limit(limit)
        )
        return result.all()

    async def get(self, run_id: UUID) -> AnalysisRun | None:
        """The run, scoped: another user's run answers as absent."""
        return await self.session.scalar(self.query().where(AnalysisRun.id == run_id))

    async def findings_counts(self, run_ids: Sequence[UUID]) -> dict[UUID, int]:
        """Filed-findings count per run, in one grouped read."""
        if not run_ids:
            return {}
        rows = (
            await self.session.execute(
                select(ConsistencyFinding.run_id, func.count())
                .where(
                    ConsistencyFinding.user_id == self.user_id,
                    ConsistencyFinding.run_id.in_(list(run_ids)),
                )
                .group_by(ConsistencyFinding.run_id)
            )
        ).all()
        return {run_id: count for run_id, count in rows if run_id is not None}

    async def sources_counts(self, run_ids: Sequence[UUID]) -> dict[UUID, int]:
        """Input-source count per run, in one grouped read."""
        if not run_ids:
            return {}
        rows = (
            await self.session.execute(
                select(RunSource.run_id, func.count())
                .where(
                    RunSource.user_id == self.user_id,
                    RunSource.run_id.in_(list(run_ids)),
                )
                .group_by(RunSource.run_id)
            )
        ).all()
        return dict(rows)

    async def sources_for_run(self, run_id: UUID) -> list[tuple[UUID, str, int]]:
        """One run's source metadata (scene, stamp, length) — never text."""
        rows = (
            await self.session.execute(
                select(SourceVersion.scene_id, SourceVersion.content_hash, SourceVersion.char_count)
                .join(RunSource, RunSource.source_version_id == SourceVersion.id)
                .where(
                    RunSource.run_id == run_id,
                    RunSource.user_id == self.user_id,
                    SourceVersion.user_id == self.user_id,
                )
                .order_by(SourceVersion.created_at, SourceVersion.id)
            )
        ).all()
        return [(scene_id, content_hash, char_count) for scene_id, content_hash, char_count in rows]

    async def findings_for_run(self, run_id: UUID) -> Sequence[FindingRefFacts]:
        """The findings the run filed, oldest first — reference fields only
        (id, summary, status); the unbounded detail text never loads here."""
        rows = (
            await self.session.execute(
                select(
                    ConsistencyFinding.id,
                    ConsistencyFinding.summary,
                    ConsistencyFinding.status,
                )
                .where(
                    ConsistencyFinding.user_id == self.user_id,
                    ConsistencyFinding.run_id == run_id,
                )
                .order_by(ConsistencyFinding.created_at, ConsistencyFinding.id)
            )
        ).all()
        return [FindingRefFacts(*row) for row in rows]


def _run_calls_predicate(
    pairs: Sequence[tuple[UUID, UUID | None]],
) -> Any:
    """The calls one set of runs owns: `run_id` match wins; a call naming
    only the job joins through the run's job (design section 6.3)."""
    arms: list[Any] = []
    for run_id, job_id in pairs:
        if job_id is None:
            arms.append(LlmCall.run_id == run_id)
        else:
            arms.append(
                or_(
                    LlmCall.run_id == run_id,
                    and_(LlmCall.run_id.is_(None), LlmCall.job_id == job_id),
                )
            )
    return or_(*arms) if arms else LlmCall.run_id.is_(None)


class RunCallFacts(NamedTuple):
    """One audited call as the runs read needs it: identification and
    figures only — never the stored prompt or response text, so a list of
    up to 200 runs never loads saved prompts/answers to total them."""

    run_id: UUID | None
    job_id: UUID | None
    task_key: str
    prompt_key: str | None
    provider_kind: str
    model: str
    status: str
    error_code: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int
    created_at: datetime


async def calls_for_runs(
    session: AsyncSession,
    user_id: UUID,
    pairs: Sequence[tuple[UUID, UUID | None]],
) -> Sequence[RunCallFacts]:
    """Every audited call the given runs own, owner-scoped, oldest first in
    one read — needed columns only, never the prompt/response texts.
    Signature-shaped for contract 2.8 to lift unchanged."""
    if not pairs:
        return []
    rows = (
        await session.execute(
            select(
                LlmCall.run_id,
                LlmCall.job_id,
                LlmCall.task_key,
                LlmCall.prompt_key,
                LlmCall.provider_kind,
                LlmCall.model,
                LlmCall.status,
                LlmCall.error_code,
                LlmCall.input_tokens,
                LlmCall.output_tokens,
                LlmCall.cost_usd,
                LlmCall.latency_ms,
                LlmCall.created_at,
            )
            .where(LlmCall.user_id == user_id, _run_calls_predicate(pairs))
            .order_by(LlmCall.created_at, LlmCall.id)
        )
    ).all()
    return [RunCallFacts(*row) for row in rows]


def _sum_or_none[T](values: Sequence[T | None], *, strict: bool = True) -> int | float | None:
    """The sum over the reported values, else NULL.

    Strict (the default, design section 6.3): every counted call must
    have reported the figure, else NULL — unknown is never read as zero.
    Non-strict (contract 2.8's settled O2 reading): the known values sum,
    and NULL answers only when no call reported the figure at all.
    """
    if strict:
        if not values or any(value is None for value in values):
            return None
        return sum(values)  # type: ignore[operator]
    known = [value for value in values if value is not None]
    if not known:
        return None
    return sum(known)  # type: ignore[operator]


async def usage_for_runs(
    session: AsyncSession,
    user_id: UUID,
    pairs: Sequence[tuple[UUID, UUID | None]],
    *,
    strict: bool = True,
) -> dict[UUID, UsageFacts]:
    """One usage record per run, derived from the audit in a single read:
    calls counted once under the section 6.3 predicate, errors are rows
    recorded as failed, and each figure sums under the ``strict``
    reading (see _sum_or_none): strict (the default) nulls the figure
    when any counted call lacks it; ``strict=False`` sums the known
    values (contract 2.8's O2 reading). The priced / unpriced coverage
    counts are factual and returned alongside the cost sum in both
    readings."""
    calls = await calls_for_runs(session, user_id, pairs)
    return facts_for_calls(pairs, calls, strict=strict)


def facts_for_calls(
    pairs: Sequence[tuple[UUID, UUID | None]],
    calls: Sequence[RunCallFacts],
    *,
    strict: bool = True,
) -> dict[UUID, UsageFacts]:
    """Attribute already-loaded call facts to their runs (the section 6.3
    predicate, applied in memory) and total each run's usage record. The
    detail read runs this over the rows it already fetched for its calls
    list instead of loading them a second time."""
    by_run: dict[UUID, list[RunCallFacts]] = {}
    for run_id, _job_id in pairs:
        by_run.setdefault(run_id, [])
    owners = dict(pairs)
    for call in calls:
        if call.run_id is not None and call.run_id in by_run:
            by_run[call.run_id].append(call)
        elif call.job_id is not None:
            for run_id, job_id in owners.items():
                if job_id == call.job_id and call.run_id is None:
                    by_run[run_id].append(call)
                    break
    return {run_id: usage_facts_for(rows, strict=strict) for run_id, rows in by_run.items()}


def usage_facts_for(rows: Sequence[RunCallFacts], *, strict: bool = True) -> UsageFacts:
    """One run's usage record from its attributed call facts, summed under
    the ``strict`` reading (see _sum_or_none): strict (the default)
    nulls the figure when any counted call lacks it; ``strict=False``
    sums the known values (contract 2.8's O2 reading). The priced /
    unpriced coverage counts for cost_usd are factual and are returned
    alongside the sum in both readings, strict or not."""
    input_tokens = _sum_or_none([row.input_tokens for row in rows], strict=strict)
    output_tokens = _sum_or_none([row.output_tokens for row in rows], strict=strict)
    cost = _sum_or_none([row.cost_usd for row in rows], strict=strict)
    latency = _sum_or_none([row.latency_ms for row in rows], strict=strict)
    priced_calls = sum(1 for row in rows if row.cost_usd is not None)
    return UsageFacts(
        calls=len(rows),
        errors=sum(1 for row in rows if row.status != "ok" or row.error_code is not None),
        input_tokens=input_tokens if isinstance(input_tokens, int) else None,
        output_tokens=output_tokens if isinstance(output_tokens, int) else None,
        cost_usd=float(cost) if cost is not None else None,
        latency_ms=latency if isinstance(latency, int) else None,
        priced_calls=priced_calls,
        unpriced_calls=len(rows) - priced_calls,
    )


async def usage_for_run(
    session: AsyncSession,
    user_id: UUID,
    run_id: UUID,
    job_id: UUID | None,
    *,
    strict: bool = True,
) -> UsageFacts:
    """One run's usage record (the single-run shape contract 2.8 lifts)."""
    facts = await usage_for_runs(session, user_id, [(run_id, job_id)], strict=strict)
    return facts.get(run_id, UsageFacts(0, 0, None, None, None, None))


async def job_statuses(
    session: AsyncSession, user_id: UUID, job_ids: Sequence[UUID]
) -> dict[UUID, str]:
    """The lane statuses of the given jobs in one scoped read; a job row
    that is gone simply does not answer (its run outlived it)."""
    if not job_ids:
        return {}
    rows = (
        await session.execute(
            select(Job.id, Job.status).where(Job.user_id == user_id, Job.id.in_(list(job_ids)))
        )
    ).all()
    return dict(rows)
