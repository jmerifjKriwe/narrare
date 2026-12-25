"""The KnowledgeService base: session-bound state every mixin shares.

The repository attributes and the owned-novel guard live here so each mixin
module reads as its own seam. `_lock_ends` and `_place_relation` are declared
here and implemented by the relations mixin; the facade's MRO puts the
mixins first, so the stubs never answer.
"""

from collections.abc import Callable, Coroutine, Sequence  # noqa: TC003
from functools import wraps
from typing import Any, cast
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.errors import NotFoundError
from app.capabilities.knowledge.repository import (
    ChunkRepository,
    ConsistencyFindingRepository,
    DocumentRepository,
    EntityRepository,
    EntitySuggestionRepository,
    RelationRepository,
    RunRepository,
    member_novel_ids,
    touch_novel,
)
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import Entity, EntityRelation, Novel  # noqa: TC001
from app.kernel.contracts.novel import NovelRepository
from app.kernel.contracts.voice_profile import VoiceProfileRepository
from app.kernel.embeddings import AiDisabled, EmbeddingProvider  # noqa: TC001
from app.kernel.retrieval import PassageRepository


class TouchScopeMovedError(Exception):
    """Internal: a touch-set novel is not held by this attempt.

    The touch set is chosen by an unlocked peek, so a canon move can change
    it before the lock. Acquiring a novel late - on either side of the held
    set - can invert the shared lock order (novels, series row, ends) and
    deadlock a concurrent move; the attempt is rolled back and the door
    restarts.
    """


class KnowledgeServiceBase:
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
        self.canon = EffectiveCanonRepository(session, user_id)
        self.voice_profiles = VoiceProfileRepository(session, user_id)
        self.runs = RunRepository(session, user_id)

    async def _own_novel(
        self,
        novel_id: UUID,
        message: str = "novel not found",
        *,
        lock_for_enqueue: bool = False,
    ) -> Novel:
        """The novel or NotFoundError — every list below answers per novel.

        Reading the novel through the kernel repository is the sanctioned
        seam: novels and chapters are shared domain, whichever capability owns
        their write paths. With ``lock_for_enqueue`` the row is taken FOR KEY
        SHARE and re-read under it, held until the caller's job insert commits
        so book deletion and enqueue serialize."""
        repository = NovelRepository(self.session, self.user_id)
        novel = await (
            repository.get_key_share_locked(novel_id)
            if lock_for_enqueue
            else repository.get(novel_id)
        )
        if novel is None:
            raise NotFoundError(message)
        return novel

    async def _lock_novels(self, novel_ids: Sequence[UUID]) -> dict[UUID, Novel | None]:
        """Lock the named novel rows FOR UPDATE, ascending (HeyDeer H2).

        The canon moves' first lock step under the global order — novel
        row(s) ascending, then canon row ascending: every novel the move
        membership-rechecks or touches (its own book for a volume row,
        every member volume for series canon, plus a demote target) is
        locked here, before any entity row lock, so a concurrent
        membership or tier change either committed before the locks and
        is seen by the recheck, or waits for this commit. One statement
        per row, ascending, through the kernel's one novel-lock seam
        (``EffectiveCanonRepository.locked_novel``, beside its owned
        read): per-row reads keep the absent-vs-present answer per id
        (Postgres would also lock one ordered statement in sorted
        order — see the kernel bulk lock — but the dict shape is the
        recheck's evidence). Already-locked rows re-lock at once.
        """
        locked: dict[UUID, Novel | None] = {}
        for novel_id in sorted(set(novel_ids)):
            locked[novel_id] = await self.canon.locked_novel(novel_id)
        return locked

    async def _lock_touch_novels(
        self, entity_ids: Sequence[UUID], extra_novel_ids: Sequence[UUID] = ()
    ) -> dict[UUID, Novel | None]:
        """Lock the touch-set novels of the named entities, ascending.

        The relation-write, merge and update arm of the novel-first
        order (fix round 2, completing H2): the peek chooses only the
        set — a volume entity's own novel, a canon entity's every
        member volume (the touch policy's set, see ``_touch_scope``),
        plus any extra novels — and ``_lock_novels`` takes them
        FOR UPDATE ascending before any entity lock. Every writer that
        touches a book after locking entities (relation writes, the
        merge, an entity correction) takes this first, so its touch
        UPDATE can never wait on a novel lock held by a writer that is
        itself waiting on the entity locks — the cycle the novel-first
        overlay/promote/demote order would otherwise close into a
        40P01. The dict answers the locked novels for scope rechecks.
        """
        return await self._lock_novels(
            sorted(await self._touch_novel_ids(entity_ids, extra_novel_ids))
        )

    async def _touch_novel_ids(
        self, entity_ids: Sequence[UUID], extra_novel_ids: Sequence[UUID] = ()
    ) -> set[UUID]:
        """The touch-set novel ids for the named entities, peeked unlocked.

        A volume entity names its novel; a canon entity names every
        member volume of its series (the touch policy's set). Absent
        peeks contribute nothing — the locked re-reads downstream
        answer absence, never this peek.
        """
        novel_ids: set[UUID] = set(extra_novel_ids)
        for entity_id in entity_ids:
            peek = await self.entities.get(entity_id)
            if peek is None:
                continue
            if peek.novel_id is not None:
                novel_ids.add(peek.novel_id)
            elif peek.series_id is not None:
                novel_ids.update(await member_novel_ids(self.session, self.user_id, peek.series_id))
        return novel_ids

    async def _require_touch_locked(
        self,
        entity_ids: Sequence[UUID],
        locked_novels: dict[UUID, Novel | None],
        extra_novel_ids: Sequence[UUID] = (),
    ) -> dict[UUID, Novel | None]:
        """Require every touch-set novel to be locked already.

        The batch doors' reuse seam (fix round 3, L1): callers that
        pre-locked the whole touch set pass their map in and pay no
        further novel-lock statements per line. The map is a superset by
        construction at those call sites (computed from the same targets
        before the first lock), so a novel outside it means a target's
        owner or a series member moved under the unlocked peek.

        Acquiring it here is never safe: the caller may already hold a
        higher novel, the series row or entity ends, and the shared order
        is novels ascending, then the series row, then the ends. A late
        lock on any side of the held set can deadlock a canon move that
        holds it and waits for what the caller holds (#1489). The answer
        is stale instead: TouchScopeMovedError tells the door to roll
        back and re-peek, which sees the move that committed.
        """
        wanted = await self._touch_novel_ids(entity_ids, extra_novel_ids)
        missing = sorted(wanted - set(locked_novels))
        if not missing:
            return locked_novels
        raise TouchScopeMovedError(f"touch novels not held: {missing}")

    async def _touch_series_volumes(
        self, series_id: UUID, locked_novels: dict[UUID, Novel | None] | None = None
    ) -> None:
        """Touch every member volume of a series (D8, Contract 2.6).

        The touch policy, decided once for every series-tier mutation:
        a write to series canon moves the effective canon of every
        volume in the series, so every member's ``updated_at`` advances
        and no book's export trace reads fresher than its canon. A
        volume-tier write (an overlay, a plain row) touches only its
        own novel — see :meth:`_touch_scope`.

        With ``locked_novels`` (a door that already holds its novel set) a
        member outside the map is a stale touch set: raise
        TouchScopeMovedError so the door retries instead of locking the
        member late (#1489).
        """
        members = await member_novel_ids(self.session, self.user_id, series_id)
        if locked_novels is not None:
            for novel_id in members:
                if novel_id not in locked_novels:
                    raise TouchScopeMovedError(f"series member not held: {novel_id}")
        for novel_id in members:
            await touch_novel(self.session, self.user_id, novel_id)

    async def _touch_scope(self, novel_id: UUID | None, series_id: UUID | None) -> None:
        """Touch the novel(s) whose effective canon a row's write moves:
        its own novel for a volume row, every member volume for a
        series canon row (the policy in :meth:`_touch_series_volumes`)."""
        if novel_id is not None:
            await touch_novel(self.session, self.user_id, novel_id)
        elif series_id is not None:
            await self._touch_series_volumes(series_id)

    async def _touch_entity_scope(self, entity: Entity) -> None:
        """Touch by the row's own scope (see :meth:`_touch_scope`)."""
        await self._touch_scope(entity.novel_id, entity.series_id)

    async def _lock_ends(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        raise NotImplementedError

    async def _place_relation(
        self,
        entity: Entity,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
        locked_novels: dict[UUID, Novel | None] | None = None,
    ) -> EntityRelation:
        raise NotImplementedError


def restarts_on_moved_touch[**P, R](
    door: Callable[P, Coroutine[Any, Any, R]],
) -> Callable[P, Coroutine[Any, Any, R]]:
    """Restart a door whose touch set moved under its unlocked peek.

    Acquiring a novel late - below one already held, or after the
    series row or entity ends - would invert the shared lock order and
    can deadlock a concurrent move (#1489); the attempt is rolled back
    instead and the door re-peeks on the next pass. Each restart needs
    a competing move to have committed, so the loop converges as those
    moves do (the argument _locked_relation makes for its savepoint
    walk).
    """

    @wraps(door)
    async def attempt(*args: P.args, **kwargs: P.kwargs) -> R:
        while True:
            try:
                return await door(*args, **kwargs)
            except TouchScopeMovedError:
                service = cast("KnowledgeServiceBase", args[0])
                await service.session.rollback()

    return attempt
