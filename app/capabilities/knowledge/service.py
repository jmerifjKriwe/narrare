"""Knowledge logic: ingest a text, search it, extract and review entities.

The router only translates; the unit of work lives here. Extraction is the
one thing this capability does in the background: the request enqueues the
job on its own transaction (D14) and the worker's handler — knowledge's
``jobs.py`` — does the provider call.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import NamedTuple, cast
from uuid import UUID  # noqa: TC003

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.chunking import chunk_text
from app.capabilities.knowledge.evidence import live_scene_ids, spans_with_sources
from app.capabilities.knowledge.jobs import KIND, KIND_CHECK, MAX_NAME_LENGTH
from app.capabilities.knowledge.repository import (
    ACCEPTED,
    ACKNOWLEDGED,
    DISCARDED,
    DISMISSED,
    PENDING,
    ChunkRepository,
    ConsistencyFindingRepository,
    DocumentRepository,
    EntityRepository,
    EntitySuggestionRepository,
    RelationRepository,
    entity_search_text,
    touch_novel,
)
from app.capabilities.knowledge.schemas import (
    EntityCreate,
    EntityUpdate,
    EvidenceRead,
    FindingRead,
    RelationPatch,
    Resolution,
)
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import (
    ENTITY_TYPES,
    MAX_RELATIONS,
    Chapter,
    Chunk,
    ConsistencyFinding,
    Document,
    Entity,
    EntityRelation,
    EntitySuggestion,
    Novel,
    User,
)
from app.kernel.db.sqlstate import FOREIGN_KEY_VIOLATION, UNIQUE_VIOLATION
from app.kernel.embeddings import (
    AiDisabled,
    EmbeddingProvider,
    active_generation,
    require_embedding_provider,
)
from app.kernel.embeddings.state import REEMBED_JOB_KIND, EmbeddingState
from app.kernel.embeddings.state import embedding_state as read_embedding_state
from app.kernel.errors import CodedError, DomainError, ErrorCode, NotConfiguredError, coded_detail
from app.kernel.jobs import (
    Job,
    JobLaneBusyError,
    active_job,
    enqueue,
    enqueue_once,
    lock_enqueue_lane,
)
from app.kernel.jobs.models import RUNNING
from app.kernel.llm.resolution import require_provider
from app.kernel.retrieval import EmbeddingMismatchError, Passage, PassageRepository

MAX_UPLOAD_BYTES = 1_000_000
"""One document, at most. Ingestion embeds in-request; an unbounded upload would
hold the worker and, with a paid provider, bill without limit."""

MAX_LABEL_LENGTH = 200
"""The width an alias or tag may carry, the name column's own limit."""


class EmptyDocumentError(CodedError):
    """The upload carries no text to embed."""

    status = 422
    code = ErrorCode.DOCUMENT_EMPTY

    def __init__(self, message: str = "document is empty") -> None:
        super().__init__(message)


class DocumentTooLargeError(DomainError):
    """The upload is larger than MAX_UPLOAD_BYTES."""

    status = 413

    def __init__(self, message: str = "document too large") -> None:
        super().__init__(message)


class NothingStaleError(DomainError):
    """Every document already sits inside the active generation; there is
    nothing for the re-embed job to move."""

    status = 409

    def __init__(self, message: str = "nothing to re-embed") -> None:
        super().__init__(message)


class NotFoundError(DomainError):
    """The row does not exist or belongs to another user; the two are one answer.

    The message is the resource sentence the surface answers — ``document
    not found``, ``novel not found``, ``entity not found`` …; the default keeps a
    bare raise honest.
    """

    status = 404

    def __init__(self, message: str = "not found") -> None:
        super().__init__(message)


class NovelNotFoundError(CodedError):
    """An entity create names an absent or unowned novel: this door's 404
    is the coded ``not-found`` refusal its schema declares, where the novel
    list doors answer the plain sentence."""

    status = 404
    code = ErrorCode.NOT_FOUND

    def __init__(self, message: str = "novel not found") -> None:
        super().__init__(message)


class AlreadyReviewedError(DomainError):
    """The suggestion was accepted or discarded before; review is exactly-once."""

    status = 409

    def __init__(self, message: str = "suggestion already reviewed") -> None:
        super().__init__(message)


class FindingAlreadyReviewedError(DomainError):
    """The finding was acknowledged or dismissed before; review is exactly-once."""

    status = 409

    def __init__(self, message: str = "finding already reviewed") -> None:
        super().__init__(message)


class InvalidEntityUpdateError(CodedError, ValueError):
    """The update breaks the entity contract: a blank or over-long name, a
    type outside the extraction vocabulary, or a blank or over-long alias
    or tag. ``field`` names which one, so the surface can mark it."""

    status = 422
    code = ErrorCode.ENTITY_INVALID

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), field=self.field)


class SelfMergeError(DomainError):
    """The merge names its own source as the target; folding a row into
    itself is a no-op with a delete's blast radius, so it is refused."""

    status = 422

    def __init__(self, message: str = "an entity cannot merge into itself") -> None:
        super().__init__(message)


class CrossNovelMergeError(DomainError):
    """The merge names a target in another novel; a merge folds two entries
    of one story, so the relation is invalid — the target row is neither
    missing nor the caller's to discard."""

    status = 422

    def __init__(self, message: str = "an entity cannot merge into another novel's entity") -> None:
        super().__init__(message)


class InvalidRelationError(CodedError, ValueError):
    """The relation breaks its contract: a blank or over-long relation_type."""

    status = 422
    code = ErrorCode.ENTITY_INVALID

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, f"relation type: {self}", field="relation type")


class RelationExistsError(DomainError):
    """The same directed edge between the same two rows already carries
    this relation_type; the edge, not the wording, is the duplicate."""

    status = 409

    def __init__(self, message: str = "this relation exists already") -> None:
        super().__init__(message)


class DuplicateRelationRowError(CodedError):
    """A create's relation line repeats an earlier line: ``row`` is the
    duplicate line's index in the sent list."""

    status = 422
    code = ErrorCode.RELATION_DUPLICATE

    def __init__(self, row: int) -> None:
        super().__init__(f"relation row {row} duplicates an earlier relation")
        self.row = row

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.row)


class RelationLimitError(CodedError, ValueError):
    """A create carries more relation lines than ``MAX_RELATIONS``.

    ``row`` is the first line over the bound, in the request list's
    indexing, so the answer can name the row the writer has to remove.
    """

    status = 422
    code = ErrorCode.RELATION_LIMIT

    def __init__(self, row: int) -> None:
        super().__init__(f"a create carries at most {MAX_RELATIONS} relation lines")
        self.row = row

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.row)


class RelationTargetInvalidError(CodedError, ValueError):
    """A create's relation line names an entity outside the novel.

    ``index`` is the refused line's position in the request's list, so the
    answer can name the row the writer has to correct.
    """

    status = 422
    code = ErrorCode.RELATION_TARGET_INVALID

    def __init__(self, index: int) -> None:
        super().__init__(f"relation row {index} names an entity outside the novel")
        self.index = index

    def payload(self) -> dict[str, object]:
        return coded_detail(self.code, str(self), row=self.index)


class _EndsMovedError(Exception):
    """Internal: a merge re-pointed the edge between the read and its lock."""


class _RelationFoldedError(Exception):
    """Internal: the edge is gone by the time its row lock is taken."""


class SkippedRelation(NamedTuple):
    """A proposed relation accept could not place. The target's name rides
    as the proposal spelled it; the type rides as accept stores it — the
    stripped form a hand-added edge would carry, not the proposal's raw
    words. The skip is transient — the accept response carries it once
    (D8), nothing persists it."""

    target_name: str
    relation_type: str


def _clean_labels(values: list[str] | None, what: str) -> list[str]:
    """Aliases or tags as the contract stores them: stripped, each nonblank
    and at most MAX_LABEL_LENGTH, deduped case-insensitively (first spelling
    wins). No count limit — a writer's novel, not a form."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        label = value.strip()
        if not label:
            raise InvalidEntityUpdateError(f"an entity's {what} cannot be blank", field=what)
        if len(label) > MAX_LABEL_LENGTH:
            raise InvalidEntityUpdateError(
                f"an entity's {what} is over the {MAX_LABEL_LENGTH} character limit", field=what
            )
        folded = label.casefold()
        if folded not in seen:
            seen.add(folded)
            cleaned.append(label)
    return cleaned


def _validate_entity_name(name: str | None) -> str:
    """The name the contract stores: nonblank after stripping, at most the
    column's width. The one check both the birth and the correction read."""
    if not name or not name.strip():
        raise InvalidEntityUpdateError("an entity needs a name", field="name")
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidEntityUpdateError(
            f"an entity's name is over the {MAX_NAME_LENGTH} character limit", field="name"
        )
    return name


def _validate_entity_type(type_: str | None) -> str:
    """The type the contract stores: one of the extraction vocabulary's."""
    if type_ is None or type_ not in ENTITY_TYPES:
        raise InvalidEntityUpdateError(
            f"an entity's type is not one of {'|'.join(ENTITY_TYPES)}", field="type"
        )
    return type_


def _union_labels(
    base: list[str], additions: Sequence[str], *, taken: Sequence[str] = ()
) -> list[str]:
    """Base labels then the additions not already there, case-insensitively —
    the merge's union, order-stable: the survivor's words keep their order.
    ``taken`` seeds the set with words owned elsewhere, so an addition that
    spells one is dropped: the survivor's own name is not its alias."""
    seen = {label.casefold() for label in base}
    seen.update(label.casefold() for label in taken)
    union = list(base)
    for label in additions:
        folded = label.casefold()
        if folded not in seen:
            seen.add(folded)
            union.append(label)
    return union


def _validate_relation_type(relation_type: str | None) -> str:
    """The relation_type the contract stores: nonblank, at most 80 characters,
    stripped — the stored form is the edge's identity, so a padded twin must
    not dodge the duplicate check by its whitespace."""
    if relation_type is None or not relation_type.strip():
        raise InvalidRelationError("a relation needs a type")
    if len(relation_type) > 80:
        raise InvalidRelationError("a relation's type is over the 80 character limit")
    return relation_type.strip()


def job_lane(user_id: UUID, kind: str, novel_id: UUID) -> str:
    """The advisory-lock lane one user's job kind runs for one novel."""
    return f"knowledge:{user_id}:{kind}:{novel_id}"


class KnowledgeService:
    def __init__(
        self,
        session: AsyncSession,
        user_id: UUID,
        embeddings: EmbeddingProvider | AiDisabled | None,
    ) -> None:
        """Bind knowledge operations to this user's session and embedding provider."""
        self.session = session
        self.user_id = user_id
        self.embeddings = embeddings
        self.documents = DocumentRepository(session, user_id)
        self.chunks = ChunkRepository(session, user_id)
        self.passages = PassageRepository(session, user_id)
        self.entities = EntityRepository(session, user_id)
        self.relations = RelationRepository(session, user_id)
        self.suggestions = EntitySuggestionRepository(session, user_id)
        self.findings = ConsistencyFindingRepository(session, user_id)

    async def list_documents(self) -> list[tuple[Document, int]]:
        """The documents, newest first, each paired with its passage count
        from one grouped query — the list states size and count without a
        query per row."""
        documents = await self.documents.list()
        counts = await self.chunks.count_chunks([document.id for document in documents])
        return [(document, counts.get(document.id, 0)) for document in documents]

    async def chunk_count(self, document_id: UUID) -> int:
        """One document's passage count — the upload response's answer, the
        same grouped count the list runs for every row at once."""
        counts = await self.chunks.count_chunks([document_id])
        return counts.get(document_id, 0)

    async def ingest(self, title: str, text: str) -> Document:
        byte_size = len(text.encode("utf-8"))
        if byte_size > MAX_UPLOAD_BYTES:
            raise DocumentTooLargeError
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        chunks = chunk_text(text)
        if not chunks:
            raise EmptyDocumentError
        embeddings = require_embedding_provider(self.embeddings)
        # The pairing rule: the generation is read once, BEFORE the vectors
        # are made, and the width guard and the stamp use exactly that read.
        # The stamp pairs with the vectors' maker — a profile activated
        # while embed() runs cannot stamp A-vectors with B's generation.
        generation = await active_generation(self.session, self.user_id)
        vectors = await embeddings.embed(chunks)
        width = len(vectors[0])
        stored = await self.passages.stored_width(generation)
        if stored is not None and stored != width:
            raise EmbeddingMismatchError(stored, width)
        document = await self.documents.create(title, width, byte_size, generation)
        await self.chunks.create_many(document.id, chunks, vectors)
        await self.session.commit()
        return document

    async def delete_document(self, document_id: UUID) -> None:
        """Delete a document: the row goes, and its passages go with it.

        The chunks' foreign key cascades, so a wrong upload leaves no
        residue — the text cannot answer a search again (D4's hard delete,
        the export the safety net).

        Commit the deletion; raise NotFoundError for an absent or unowned
        document.
        """
        document = await self.documents.get(document_id)
        if document is None:
            raise NotFoundError("document not found")
        await self.documents.delete(document)
        await self.session.commit()

    async def list_document_chunks(self, document_id: UUID) -> Sequence[Chunk]:
        """One owned document's passages in position (reading) order.

        The ownership gate is the document read itself: a foreign or
        unknown document answers NotFoundError, never an empty list
        another user's passages could hide behind. Raise NotFoundError
        for an absent or unowned document.
        """
        if await self.documents.get(document_id) is None:
            raise NotFoundError("document not found")
        return await self.chunks.of_document(document_id)

    async def search(self, query: str, limit: int) -> Sequence[Passage]:
        embeddings = require_embedding_provider(self.embeddings)
        # The pairing rule, as ingest's: one generation read before the
        # query vector exists, and that same id decides the corpus searched.
        generation = await active_generation(self.session, self.user_id)
        [vector] = await embeddings.embed([query], role="query")
        return await self.passages.search(vector, limit, generation)

    async def embedding_state(self) -> EmbeddingState:
        """The corpus's position: which generation serves, what is stale,
        what the last re-embed job did. The kernel's read — no provider is
        built, so the answer costs a few queries and never loads a model."""
        return await read_embedding_state(self.session, self.user_id)

    async def enqueue_reembed(self) -> Job:
        """Enqueue the job that moves the corpus into the active generation.

        Nothing more (D14): the request computes the stale count, refuses a
        whole corpus, and enqueues once under the user's lane. The payload
        freezes the generation the job moves *to* — ``profile_id`` and the
        ``total_documents`` the progress percentage divides by — so a
        profile switched mid-job is the handler's re-read verdict, not this
        payload's drift. One job runs per user (subjects empty, the lane is
        the user's own), and ``enqueue_once`` commits either way. The
        embedding boundary reads first, exactly as ingest's and search's
        doors do: a switched-off user is refused here, so no job lands in a
        lane it cannot survive.

        Commit and return the job. Raise SetupRequiredError if the user is
        missing, NotConfiguredError when no embedding boundary serves at
        all — or when the user's own switch stands, carrying
        :attr:`ErrorCode.AI_DISABLED` — or NothingStaleError when nothing
        is stale.
        """
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError
        require_embedding_provider(self.embeddings)
        state = await read_embedding_state(self.session, self.user_id)
        if state.source == "none":
            # No boundary serves the move — the refusal the upload answers
            # too, before the lane ever sees the row.
            raise NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED)
        if state.stale_documents == 0:
            raise NothingStaleError
        return await enqueue_once(
            self.session,
            self.user_id,
            REEMBED_JOB_KIND,
            {
                "profile_id": str(state.generation) if state.generation else None,
                "total_documents": state.stale_documents,
            },
            lane=f"knowledge-reembed:{self.user_id}",
            subjects={},
        )

    async def _own_novel(self, novel_id: UUID, message: str = "novel not found") -> Novel:
        """The novel or NotFoundError — every list below answers per novel.

        Reading the novel through the kernel models is the sanctioned seam:
        novels and chapters are shared domain, whichever capability owns their
        write paths."""
        novel = await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if novel is None:
            raise NotFoundError(message)
        return novel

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
        await self._own_novel(novel_id, message="novel or chapter not found")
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

    async def list_entities(
        self,
        novel_id: UUID,
        type: str | None = None,  # pylint: disable=redefined-builtin
        tag: str | None = None,
        q: str | None = None,
    ) -> Sequence[Entity]:
        """The novel's entities, filtered by type and tag or fuzzy-found by
        q (the trigram tier over search_text); raise NotFoundError for an
        absent or unowned novel."""
        await self._own_novel(novel_id)
        return await self.entities.list_for_novel(novel_id, type=type, tag=tag, q=q)

    async def list_suggestions(
        self, novel_id: UUID, status: str = PENDING
    ) -> Sequence[EntitySuggestion]:
        """Return suggestions in the requested review state, oldest first.

        Default to pending; raise NotFoundError for an absent or unowned novel.
        """
        await self._own_novel(novel_id)
        return await self.suggestions.list_for_novel(novel_id, status)

    async def _create_entity_row(
        self,
        novel_id: UUID,
        name: str | None,
        type: str | None,
        content: str,
        *,
        aliases: Sequence[str] | None = None,
        tags: Sequence[str] | None = None,
    ) -> Entity:
        """Validate the entity contract and flush the row; no commit.

        The one birth path: accept and the hand-made create both call it, and
        name, type and labels are checked exactly as ``update_entity`` checks
        them, so a row born here can never carry a value the correction path
        would refuse.
        """
        return await self.entities.create(
            novel_id,
            _validate_entity_name(name),
            _validate_entity_type(type),
            content or "",
            aliases=_clean_labels(list(aliases or []), "alias"),
            tags=_clean_labels(list(tags or []), "tag"),
        )

    async def _lock_ends(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        """Lock the given entity ends FOR KEY SHARE, ascending id order.

        One statement per row, because a sort above a locking clause does
        not decide the order the locks are taken in. The merge walks the
        same ids ascending with ``FOR UPDATE``; every knowledge relation
        write walks them through here first, so the two cannot take
        opposite rows. Absent ends are simply not in the answer.

        Callers that touch more than one edge lock their whole end set in
        one call, not one pair per edge: the ascending rule is global, and
        two pairs walked in payload order can still take opposite rows.
        """
        found: dict[UUID, Entity] = {}
        for entity_id in sorted(set(entity_ids)):
            row = await self.entities.lock_end(entity_id)
            if row is not None:
                found[entity_id] = row
        return found

    async def _relation_under_lock(self, relation_id: UUID) -> EntityRelation | None:
        """The edge, its current ends locked first and its row lock last.

        The ends are read before they can be locked, and a merge can commit
        in between: it re-points the edge, so the pair just locked is stale
        and the new end — which a second merge locks before re-pointing this
        same row — is unprotected. The row lock alone cannot repair that:
        taking it first and locking the ends after it would invert the
        global ends-before-edge order and deadlock with a merge that holds
        the ends and waits for the row.

        A moved pair is therefore discarded through a savepoint, whose
        rollback releases the locks it took, and the walk restarts on the
        ends the row now carries — still ends first, ascending. Each restart
        needs a merge to have committed inside that narrow window, so the
        walk converges as the merges do.

        Return the edge under both locks, or ``None`` when it is absent
        (scoped, or folded away as a duplicate).
        """
        relation = await self.relations.get(relation_id)
        if relation is None:
            return None
        while True:
            ends = sorted({relation.from_entity_id, relation.to_entity_id})
            try:
                async with self.session.begin_nested():
                    await self._lock_ends(ends)
                    locked = await self.relations.locked(relation_id)
                    if locked is None:
                        raise _RelationFoldedError
                    if sorted({locked.from_entity_id, locked.to_entity_id}) != ends:
                        raise _EndsMovedError
                    return locked
            except _RelationFoldedError:
                return None
            except _EndsMovedError:
                relation = await self.relations.get(relation_id)
                if relation is None:
                    return None

    async def _place_relation(
        self,
        entity: Entity,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
    ) -> EntityRelation:
        """Validate one edge from this entity and flush it; no commit.

        The target must be an owned entity of the same novel, the type
        nonblank and at most 80 characters, and the exact edge not already
        present — the add_relation contract, shared with the hand-made create
        and accept's proposal placement so the three cannot drift.

        Both ends are locked FOR KEY SHARE, ascending, before the insert.
        The insert's own foreign-key check takes the same locks but in the
        insert's column order, which an edge added against the higher id
        would take opposite the merge's lower-id-first ``FOR UPDATE`` — the
        pair would wait on each other. One order everywhere is the fix. The
        lock is also the existence check the plain read before it cannot be:
        an end folded away between that read and this lock is the scoped
        absence.
        """
        ends = await self._lock_ends([entity.id, to_entity_id])
        source = ends.get(entity.id)
        target = ends.get(to_entity_id)
        if source is None or target is None or target.novel_id != source.novel_id:
            raise NotFoundError("entity not found")
        checked = _validate_relation_type(relation_type)
        if await self.relations.edge(source.id, target.id, checked) is not None:
            raise RelationExistsError
        return await self.relations.create(source.id, target.id, checked, note)

    async def accept_suggestion(self, suggestion_id: UUID) -> tuple[Entity, list[SkippedRelation]]:
        """Accept: create the entity, place its proposed relations, and consume
        the suggestion, one transaction.

        The repository's row lock plus the pending check is the exactly-once
        guarantee: a concurrent accept waits for this commit and then reads a
        consumed row. Entity, edges and status ride the same commit — there
        is no state in which the entity exists and the suggestion is still
        pending, nor the other way around. Birth per D5: the description
        becomes the body, aliases and tags start empty, and the search text
        is computed before the commit. The proposals resolve
        per D8: trimmed, case-insensitive exact match against the novel's
        existing entities' names and aliases, the just-created entity
        included; multiple matches mean ambiguous, no match means absent,
        and both skip — the note rides the response only, nothing persists
        it.

        Return the entity and the skipped proposals. Raise NotFoundError for
        an absent or unowned suggestion, or AlreadyReviewedError if not
        pending.
        """
        suggestion = await self.suggestions.locked(suggestion_id)
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        if suggestion.status != PENDING:
            raise AlreadyReviewedError
        entity = await self._create_entity_row(
            suggestion.novel_id,
            suggestion.name,
            suggestion.type,
            suggestion.description or "",
            aliases=[],
            tags=[],
        )
        skipped = await self._resolve_proposals(entity, suggestion)
        suggestion.status = ACCEPTED
        # the canon gained a row (D8): the accept is a write to the book
        await touch_novel(self.session, self.user_id, suggestion.novel_id)
        await self.session.commit()
        return entity, skipped

    async def _resolve_proposals(
        self, entity: Entity, suggestion: EntitySuggestion
    ) -> list[SkippedRelation]:
        """Place the suggestion's proposals as edges from the new entity.

        Every target resolves against the novel's existing entities — names
        and aliases, trimmed and case-insensitively, the just-created entity
        included, so a proposal may name its own origin. Exactly one match
        places the edge (a repeated proposal folds into the look-before-write);
        several matches are ambiguous and none is absent — both skip with the
        proposal's own words. The type goes through the manual path's
        validation, so the stored form is the same stripped identity an edge
        added by hand would carry.

        The candidate read is unlocked. The whole end set — the new entity
        and every proposal's target — is locked once, ascending, before the
        first edge is placed: a proposal order that names the higher end
        first would otherwise hold it while a merge holds the lower one,
        and the two would wait on each other across pairs. A target a merge
        folded away before the lock is then simply absent: the placement
        refuses it as the scoped absence and the proposal skips.

        Each insert rides its own savepoint, so a refusal keeps the
        transaction — the entity, the edges already placed — alive and the
        proposal skips with its note like any other target the novel cannot
        resolve. A committed merge or delete cannot fail the edge's foreign
        key under the end lock; that branch stays the defensive backstop.
        A unique violation cannot survive the dedupe; if the constraint's
        race catches one anyway, the answer is add_relation's duplicate
        refusal.
        """
        candidates = await self.entities.list_for_novel(suggestion.novel_id)
        by_name: dict[str, list[Entity]] = {}
        by_alias: dict[str, list[Entity]] = {}
        for candidate in candidates:
            by_name.setdefault(candidate.name.strip().casefold(), []).append(candidate)
            for alias in candidate.aliases:
                by_alias.setdefault(alias.strip().casefold(), []).append(candidate)
        skipped: list[tuple[int, SkippedRelation]] = []
        placements: list[tuple[int, Entity, str, str]] = []
        for index, proposal in enumerate(suggestion.relations):
            target_name = str(proposal.get("target", ""))
            key = target_name.strip().casefold()
            relation_type = _validate_relation_type(str(proposal.get("type", "")))
            matches = {row.id: row for row in [*by_name.get(key, []), *by_alias.get(key, [])]}
            if len(matches) != 1:
                skipped.append((index, SkippedRelation(target_name, relation_type)))
                continue
            placements.append((index, next(iter(matches.values())), target_name, relation_type))
        await self._lock_ends([entity.id, *(target.id for _, target, _, _ in placements)])
        for index, target, target_name, relation_type in placements:
            try:
                async with self.session.begin_nested():
                    await self._place_relation(entity, target.id, relation_type, None)
            except NotFoundError:
                # The target vanished before the end lock was taken: the
                # scoped absence's own semantics — one skip, the rest go on.
                skipped.append((index, SkippedRelation(target_name, relation_type)))
                continue
            except RelationExistsError:
                # A repeated proposal folds into the look-before-write: the
                # queue's wording never becomes a second relation.
                continue
            except IntegrityError as error:
                sqlstate = getattr(error.orig, "sqlstate", None)
                if sqlstate == FOREIGN_KEY_VIOLATION:
                    # Defensive only: the end lock refuses a vanished target
                    # as the scoped absence before the insert can run.
                    skipped.append((index, SkippedRelation(target_name, relation_type)))
                    continue
                if sqlstate == UNIQUE_VIOLATION:
                    raise RelationExistsError from None
                raise
        return [relation for _, relation in sorted(skipped)]

    async def discard_suggestion(self, suggestion_id: UUID) -> EntitySuggestion:
        """Discard: consume without creating, with accept's exactly-once.

        Commit and return the suggestion. Raise NotFoundError for an absent or
        unowned suggestion, or AlreadyReviewedError if it is no longer pending.
        """
        suggestion = await self.suggestions.locked(suggestion_id)
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        if suggestion.status != PENDING:
            raise AlreadyReviewedError
        suggestion.status = DISCARDED
        await self.session.commit()
        return suggestion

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
        await self._own_novel(novel_id)
        return await self._enqueue_once(KIND_CHECK, novel_id, {})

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

    async def update_entity(self, entity_id: UUID, changes: EntityUpdate) -> Entity:
        """Correct an entity by hand: only the fields the body carries.

        The values are checked against the same contract the parse side
        checks — a name that is not blank and fits its column, a type from
        the extraction vocabulary, aliases and tags each nonblank and at
        most 200 characters, deduped case-insensitively — so a hand
        correction can never write a row the review path would have
        refused. ``model_fields_set`` is what makes the update partial: a
        field the body does not carry is not a change, and a carried
        ``null`` content is one (the cleared state, not the skipped field).
        A write that moves the identity words recomputes search_text.

        Commit and return the entity. Raise NotFoundError if it is absent or
        unowned, or InvalidEntityUpdateError for an invalid name, type, alias
        or tag.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        provided = changes.model_fields_set
        # One field at a time, validate and carry together: the
        # assignments are in-memory until the single commit below, so a
        # refusal on any field leaves the row exactly as it was.
        if "name" in provided:
            entity.name = _validate_entity_name(changes.name)
        if "type" in provided:
            entity.type = _validate_entity_type(changes.type)
        if "aliases" in provided:
            entity.aliases = _clean_labels(changes.aliases, "alias")
        if "tags" in provided:
            entity.tags = _clean_labels(changes.tags, "tag")
        if "content" in provided:
            entity.content = changes.content or ""
        if provided & {"name", "aliases", "tags", "content"}:
            # the identity words moved: search_text rides the same commit. A
            # body-only edit moves no identity word, and a type change alone
            # moves nothing, so those are plain column writes.
            entity.search_text = entity_search_text(entity.name, entity.aliases, entity.tags)
        # the canon changed (D8): the correction is a write to the book
        await touch_novel(self.session, self.user_id, entity.novel_id)
        await self.session.commit()
        return entity

    async def delete_entity(self, entity_id: UUID) -> None:
        """Delete an entity: the row goes, and its edges go with it.

        An accepted suggestion keeps its own name/type/description snapshot —
        it is a self-contained copy, never a reference to the entity it
        filed — so the review history outlives the entity. The relations'
        foreign keys cascade (D4): a hard delete takes the edges along, and
        the export is the safety net.

        Commit the deletion; raise NotFoundError for an absent or unowned entity.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        await self.entities.delete(entity)
        # the canon lost a row (D8): the deletion is a write to the book
        await touch_novel(self.session, self.user_id, entity.novel_id)
        await self.session.commit()

    async def novel_relations(self, novel_id: UUID) -> Sequence[EntityRelation]:
        """The novel's whole edge set, oldest first.

        Raise NotFoundError for an absent or unowned novel.
        """
        await self._own_novel(novel_id)
        return await self.relations.list_for_novel(novel_id)

    async def entity_relations(self, entity_id: UUID) -> Sequence[EntityRelation]:
        """The entity's edges, both directions, oldest first.

        Raise NotFoundError for an absent or unowned entity — another
        user's rows are the same absence, including their edges.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        return await self.relations.list_for_entity(entity_id)

    async def create_entity(self, payload: EntityCreate) -> Entity:
        """Create an entity by hand, with every relation line, one transaction.

        The entity and its edges land together or not at all: a line whose
        target is not an owned entity of this novel refuses the whole request
        with the line's index, and a line repeating an earlier one is the
        duplicate refusal — the entity row and the edges already flushed roll
        back with it. Duplicate names are allowed (the graph can merge them);
        the dialog warns without blocking.

        Commit and return the entity. Raise NovelNotFoundError for an absent
        or unowned novel — including one deleted between the ownership check
        and the row's flush — InvalidEntityUpdateError for an invalid name,
        type, alias or tag, RelationLimitError for more than MAX_RELATIONS
        lines, InvalidRelationError for a blank or over-long relation type,
        RelationTargetInvalidError for a line outside the novel, or
        DuplicateRelationRowError for a duplicate line.
        """
        try:
            await self._own_novel(payload.novel_id)
        except NotFoundError:
            raise NovelNotFoundError from None
        if len(payload.relations) > MAX_RELATIONS:
            raise RelationLimitError(MAX_RELATIONS)
        try:
            entity = await self._create_entity_row(
                payload.novel_id,
                payload.name,
                payload.type,
                payload.content,
                aliases=payload.aliases,
                tags=payload.tags,
            )
        except IntegrityError as error:
            # The novel vanished between the ownership check and the flush:
            # the foreign key answers as the scoped absence, not a 500.
            await self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION:
                raise NovelNotFoundError from None
            raise
        # Every end the create will touch is locked once, ascending, before
        # the first line. Per line, the ascending rule is only local: lines
        # [->high, ->low] would lock the high pair first and hold it while a
        # merge holds the low end, and the two wait on each other across
        # pairs. The whole set is the merge's own order; the per-line locks
        # below are then already held.
        await self._lock_ends([entity.id, *(line.to_entity_id for line in payload.relations)])
        try:
            for index, line in enumerate(payload.relations):
                try:
                    await self._place_relation(
                        entity, line.to_entity_id, line.relation_type, line.note
                    )
                except NotFoundError:
                    # A target the end lock did not find — deleted, foreign,
                    # or folded away before the create reached it.
                    raise RelationTargetInvalidError(index) from None
                except RelationExistsError as error:
                    raise DuplicateRelationRowError(index) from error
                except IntegrityError as error:
                    # The unique violation is the concurrent create of the
                    # same edge — both hold the ends key-share, compatible —
                    # so this row's duplicate. The foreign-key branch is a
                    # defensive backstop: the end lock refuses a vanished
                    # target as the invalid row before the insert runs.
                    if getattr(error.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION:
                        raise RelationTargetInvalidError(index) from None
                    if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                        raise DuplicateRelationRowError(index) from None
                    raise
        except InvalidRelationError, RelationTargetInvalidError, DuplicateRelationRowError:
            await self.session.rollback()
            raise
        # the canon gained a row and its edges (D8): the book was written in
        await touch_novel(self.session, self.user_id, payload.novel_id)
        await self.session.commit()
        return entity

    async def add_relation(
        self, entity_id: UUID, to_entity_id: UUID, relation_type: str, note: str | None
    ) -> EntityRelation:
        """Create a directed edge from this entity to another of the same novel.

        Self-relations are allowed — flagging them is the UI's business.
        The type is free text, checked only for blankness and length (D7);
        the exact duplicate — same owner, same ends, same type — is a
        RelationExistsError, both as the look-before-write and as the
        unique constraint's race backstop. The ends are fixed at birth:
        moving an edge is delete plus create.

        Commit and return the edge. Raise NotFoundError when either end is
        absent or unowned or not of this novel, InvalidRelationError for a
        blank or over-long type, or RelationExistsError for the duplicate.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        try:
            relation = await self._place_relation(entity, to_entity_id, relation_type, note)
        except IntegrityError as error:
            # The constraint caught what the look-before-write missed: a
            # concurrent create of the same edge — both hold the ends
            # key-share, compatible — is the unique violation's duplicate
            # 409. The foreign-key branch is a defensive backstop: with the
            # ends locked, a committed delete cannot reach the insert, and
            # the lock already refused a vanished end as the scoped
            # absence. The rollback gives the session back clean; this
            # request has written nothing else.
            await self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise RelationExistsError from None
            raise NotFoundError("entity not found") from None
        # the canon gained an edge (D8): the book was written in
        await touch_novel(self.session, self.user_id, entity.novel_id)
        await self.session.commit()
        return relation

    async def update_relation(self, relation_id: UUID, changes: RelationPatch) -> EntityRelation:
        """Retype or re-note an edge; the ends stay as they are.

        ``model_fields_set`` is what makes the patch partial, the way the
        entity update's is: a carried ``null`` note clears it, an absent
        field is not a change. A changed type may not collide with the
        edge's own sibling — the same uniqueness as creation.

        Commit and return the edge. Raise NotFoundError for an absent or
        unowned edge, InvalidRelationError for a blank or over-long type,
        or RelationExistsError when the new type would duplicate a sibling.
        """
        # The ends' locks come before the edge's own, ascending: the merge
        # takes its pair in that order and its duplicate snapshot is read
        # under them, so a retype that arrives in the fold's window waits
        # for the fold instead of committing under a stale snapshot. A pair
        # that moved under the first read is walked again on the ends the
        # row now carries (see _relation_under_lock), so a later merge on
        # the new source cannot flush onto an unguarded row.
        relation = await self._relation_under_lock(relation_id)
        if relation is None:
            raise NotFoundError("relation not found")
        # The edge's novel, from either end: an edge joins one story —
        # add_relation enforces it at birth and a merge cannot cross
        # novels — so the from-end's row answers for the whole edge. Read
        # before the patch: a later read would autoflush the pending
        # retype outside the race backstop the commit below carries.
        end = await self.entities.get(relation.from_entity_id)
        provided = changes.model_fields_set
        if "relation_type" in provided:
            checked = _validate_relation_type(changes.relation_type)
            if checked != relation.relation_type:
                sibling = await self.relations.edge(
                    relation.from_entity_id, relation.to_entity_id, checked
                )
                if sibling is not None:
                    raise RelationExistsError
            relation.relation_type = checked
        if "note" in provided:
            relation.note = changes.note
        try:
            # the canon changed (D8): the retype is a write to the book,
            # and a refused one rolls back with the retype it rode
            if end is not None:
                await touch_novel(self.session, self.user_id, end.novel_id)
            await self.session.commit()
        except IntegrityError:
            # The constraint caught what the look-before-write missed: a
            # concurrent retype that gave the sibling edge this request's new
            # type between its look and its commit. The rollback gives the
            # session back clean; a retype writes nothing else. The ends are
            # immutable, so no foreign key can fire here — the unique
            # violation's duplicate 409 is the whole backstop.
            await self.session.rollback()
            raise RelationExistsError from None
        return relation

    async def delete_relation(self, relation_id: UUID) -> None:
        """Delete one edge: exactly the edge, nothing else.

        Commit the deletion; raise NotFoundError for an absent or unowned edge.
        """
        # The same ends-then-edge order and restart as the retype (see
        # _relation_under_lock): a delete that arrives in a merge's window
        # waits for the fold, then deletes the row under its current ends or
        # answers its absence — never a row a second merge is re-pointing
        # under a stale read.
        relation = await self._relation_under_lock(relation_id)
        if relation is None:
            raise NotFoundError("relation not found")
        # Either end names the edge's novel (see update_relation): the
        # canon is about to lose an edge (D8), and the book was written in.
        end = await self.entities.get(relation.from_entity_id)
        await self.relations.delete(relation)
        if end is not None:
            await touch_novel(self.session, self.user_id, end.novel_id)
        await self.session.commit()

    async def merge_entities(self, source_id: UUID, target_id: UUID) -> Entity:
        """Fold the source into the target: the target survives, the source
        is deleted, and nothing the source carried is dropped (D3).

        The edges re-point first, both directions, and only exact
        duplicates are dropped — an edge whose re-pointed form collides
        with one the survivor already carries (or with an earlier
        re-pointed edge, oldest first) goes, every other edge moves and a
        re-pointed self-edge stays as the survivor's own. The fields fold:
        the source's name becomes an alias of the survivor — the differing
        name is why both rows existed — aliases and tags union
        (case-insensitively), the source's body is appended under a
        ``## <source name>`` heading when it is non-empty, and the
        survivor's type wins. Then search_text is recomputed for the folded
        row.

        Both ends are read scoped to the caller: the other user's row is
        the same absence as no row, whichever end of the pair it is. Both
        ends must also sit in the same novel: a merge folds two entries of
        one story, so another novel's row is an invalid target, not a
        missing one. Both ends are read under row locks, lower id first,
        so two concurrent merges into one survivor fold one after the
        other instead of each overwriting the other's fold. The same
        locks also serialize a concurrent edge write on the relation
        paths: every knowledge relation write takes ``FOR KEY SHARE`` on
        both entity ends — the same strength its insert's foreign-key check
        needs — in this same ascending id order, and that mode conflicts
        with ``FOR UPDATE``. An insert naming the merged-away source
        that lands before the merge's ``FOR UPDATE`` is folded with the
        source's edges; one that arrives while the lock is held waits
        for this commit and is then refused as the scoped absence — the
        source row is gone beneath its lock; an insert naming only the
        survivor waits on the same lock, lands after the commit, and
        stands. So an edge can be neither accepted and then cascaded
        away by the fold, nor slip past it unvisited.

        Commit and return the folded target. Raise SelfMergeError for equal
        IDs, NotFoundError for either absent or unowned row, or CrossNovelMergeError
        when the two owned entities belong to different novels.
        """
        if source_id == target_id:
            raise SelfMergeError
        # Both rows are read under row locks, the lower id first: the
        # deterministic order cannot deadlock, and the locks serialize two
        # concurrent merges into one survivor — the later one waits for
        # the earlier one's commit and folds from the folded state, where
        # two unlocked reads would both fold from the same pre-fold row
        # and the later commit would overwrite the earlier fold, whose
        # source is gone (see EntityRepository.locked). The same pair of
        # locks stands between a concurrent edge write and the fold: a
        # knowledge relation write takes FOR KEY SHARE on both ends,
        # ascending (see _place_relation), a mode FOR UPDATE conflicts with. An insert
        # naming the merged-away source waits for this commit and is
        # then refused as the scoped absence; an insert naming only the
        # survivor waits on the same lock, lands after the commit, and
        # stands (pinned by the merge race in test_relations.py).
        first_id, second_id = sorted((source_id, target_id))
        first = await self.entities.locked(first_id)
        second = await self.entities.locked(second_id)
        source, target = (first, second) if source_id == first_id else (second, first)
        if source is None or target is None:
            raise NotFoundError("entity not found")
        if target.novel_id != source.novel_id:
            raise CrossNovelMergeError

        # Edges first: the dedupe runs inside this transaction, before the
        # re-pointed rows are written — the unique constraint stays a
        # backstop, not the merge's arithmetic. The surviving edge of a
        # collision is the oldest, so the fold is deterministic.
        source_edges = await self.relations.list_for_entity(source.id)
        target_edges = await self.relations.list_for_entity(target.id)
        occupied = {
            (edge.from_entity_id, edge.to_entity_id, edge.relation_type) for edge in target_edges
        }
        for edge in source_edges:
            moved_from = target.id if edge.from_entity_id == source.id else edge.from_entity_id
            moved_to = target.id if edge.to_entity_id == source.id else edge.to_entity_id
            if (moved_from, moved_to, edge.relation_type) in occupied:
                await self.relations.delete(edge)
                continue
            occupied.add((moved_from, moved_to, edge.relation_type))
            edge.from_entity_id = moved_from
            edge.to_entity_id = moved_to

        # Flush the edge work while the source still exists. The two mappers
        # carry no relationship, so one unit of work is free to delete the
        # entity first; the database's ON DELETE CASCADE would then take the
        # row a duplicate delete below still expects, and that DELETE would
        # match nothing.
        await self.session.flush()

        # The fields, per D3: name to alias, unions, body under a heading,
        # the survivor's type untouched. The survivor's own name seeds the
        # alias dedupe: two rows of one name fold without aliasing the name
        # to itself.
        target.aliases = _union_labels(
            target.aliases, [*source.aliases, source.name], taken=[target.name]
        )
        target.tags = _union_labels(target.tags, source.tags)
        if source.content.strip():
            # The heading opens the fold: a survivor without a body starts at
            # the heading, no leading blank lines before it.
            folded = f"## {source.name}\n\n{source.content}"
            target.content = (
                folded if not target.content.strip() else f"{target.content}\n\n{folded}"
            )
        target.search_text = entity_search_text(target.name, target.aliases, target.tags)
        await self.entities.delete(source)
        # the archive changed three ways — a row gone, its edges re-pointed,
        # its fields folded (D8): the book was written in. The ends share a
        # novel by the check above, so the survivor's novel is the merge's.
        await touch_novel(self.session, self.user_id, target.novel_id)
        await self.session.commit()
        return target
