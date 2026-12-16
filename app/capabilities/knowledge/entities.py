"""Knowledge entities seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import NamedTuple, cast
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import (
    AlreadyReviewedError,
    CanonConflictError,
    CrossNovelMergeError,
    DuplicateRelationRowError,
    EntityConflictError,
    InvalidDemoteTargetError,
    InvalidRelationError,
    InvalidVoiceProfileError,
    NotFoundError,
    NovelNotFoundError,
    RelationExistsError,
    RelationLimitError,
    RelationScopeError,
    RelationTargetInvalidError,
    SelfMergeError,
)
from app.capabilities.knowledge.repository import (
    ACCEPTED,
    DISCARDED,
    PENDING,
    entity_search_text,
    member_novel_ids,
    novel_series_id,
    touch_novel,
)
from app.capabilities.knowledge.schemas import (  # noqa: TC001
    EntityCreate,
    EntityOverrideCreate,
    EntityUpdate,
    SeriesEntityCreate,
    VoiceProfileUpdate,
)
from app.capabilities.knowledge.validation import (
    clean_labels,
    union_labels,
    validate_entity_name,
    validate_entity_type,
    validate_relation_type,
)
from app.kernel.canon import demote_blocked_detail
from app.kernel.contracts.models import MAX_RELATIONS, Entity, EntitySuggestion, Novel
from app.kernel.contracts.voice_profile import (
    CHARACTER_FIELDS,
    CORE_FIELDS,
    VOICE_PROFILE_SHAPE_VERSION,
    VoiceProfile,
    apply_voice_changes,
    validate_subject_fields,
)
from app.kernel.db.sqlstate import FOREIGN_KEY_VIOLATION, UNIQUE_VIOLATION


class SkippedRelation(NamedTuple):
    """A proposed relation accept could not place. The target's name rides
    as the proposal spelled it; the type rides as accept stores it — the
    stripped form a hand-added edge would carry, not the proposal's raw
    words. The skip is transient — the accept response carries it once
    (D8), nothing persists it."""

    target_name: str
    relation_type: str


class EntityMixin(KnowledgeServiceBase):
    async def list_entities(
        self,
        novel_id: UUID,
        type: str | None = None,  # pylint: disable=redefined-builtin
        tag: str | None = None,
        q: str | None = None,
        include_overridden: bool = False,
    ) -> Sequence[Entity]:
        """The novel's effective entities, filtered by type and tag or
        fuzzy-found by q (the trigram tier over search_text); raise
        NotFoundError for an absent or unowned novel.

        Effective means the kernel's two-tier resolution (Contract 2.6):
        the volume's own rows plus its series' canon, minus the canon a
        volume overlay shadows - the overlay stands in its place. A
        standalone novel reads exactly as before (oldest first, the q
        tier's similarity order); a series novel reads the kernel's
        name order, with the q tier ranking each tier by similarity
        and the volume rows first. ``include_overridden`` keeps the shadowed
        canon rows beside their overlays for UI inspection.
        """
        novel = await self._own_novel(novel_id)
        if novel.series_id is None:
            return await self.entities.list_for_novel(novel_id, type=type, tag=tag, q=q)
        if q:
            volume = await self.entities.list_for_novel(novel_id, type=type, tag=tag, q=q)
            shadowed = {
                item.overridden_canon_id
                for item in await self.canon.list_for_novel(novel_id)
                if item.overridden_canon_id is not None
            }
            series_rows = await self.entities.list_for_series(
                novel.series_id, type=type, tag=tag, q=q
            )
            kept = (
                series_rows
                if include_overridden
                else [row for row in series_rows if row.id not in shadowed]
            )
            return [*volume, *kept]
        effective = await self.canon.list_for_novel(novel_id, include_overridden=include_overridden)
        rows = [item.entity for item in effective]
        if type:
            rows = [row for row in rows if row.type == type]
        if tag:
            rows = [row for row in rows if tag in row.tags]
        return rows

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
            validate_entity_name(name),
            validate_entity_type(type),
            content or "",
            aliases=clean_labels(list(aliases or []), "alias"),
            tags=clean_labels(list(tags or []), "tag"),
        )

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
        # Plan, lock, then insert (fix round 3, M1/#1463): the flush's
        # foreign-key check would otherwise take KEY SHARE on the novel
        # row before any FOR UPDATE lock, and two concurrent accepts or
        # creates in one novel would deadlock upgrading. The suggestion
        # row lock above is kept first (exactly-once); placements are
        # planned against the candidate read (a self-name proposal
        # resolves to the not-yet-inserted entity, marked None), their
        # touch novels are locked ascending, and only then does the
        # entity row insert land. Name/type validation stays first, as
        # the insert's did, so refusal precedence is unchanged.
        validate_entity_name(suggestion.name)
        validate_entity_type(suggestion.type)
        planned, skipped = await self._planned_proposals(suggestion)
        touch_ids: set[UUID] = {suggestion.novel_id}
        for _index, target, _target_name, _relation_type in planned:
            if target is None:
                continue
            if target.novel_id is not None:
                touch_ids.add(target.novel_id)
            elif target.series_id is not None:
                touch_ids.update(
                    await member_novel_ids(self.session, self.user_id, target.series_id)
                )
        locked_novels = await self._lock_novels(sorted(touch_ids))
        entity = await self._create_entity_row(
            suggestion.novel_id,
            suggestion.name,
            suggestion.type,
            suggestion.description or "",
            aliases=[],
            tags=[],
        )
        skipped.extend(await self._place_proposals(entity, planned, locked_novels))
        suggestion.status = ACCEPTED
        # the canon gained a row (D8): the accept is a write to the book
        await touch_novel(self.session, self.user_id, suggestion.novel_id)
        await self.session.commit()
        return entity, [relation for _, relation in sorted(skipped)]

    async def _planned_proposals(
        self, suggestion: EntitySuggestion
    ) -> tuple[list[tuple[int, Entity | None, str, str]], list[tuple[int, SkippedRelation]]]:
        """Resolve the suggestion's proposals before the entity exists.

        Every target resolves against the novel's existing entities —
        names and aliases, trimmed and case-insensitively — plus the
        would-be entity itself: a proposal naming the new entity's own
        name matches it (encoded as target None until the insert gives
        it an id), exactly as the post-insert pool did. Exactly one
        match plans the edge (a repeated proposal folds later, in the
        look-before-write); several matches are ambiguous and none is
        absent — both skip. The candidate read stays unlocked; the
        novel locks and end locks that follow recheck under lock, and
        a target folded away meanwhile skips at placement.
        """
        # The candidate pool is the novel's effective canon (Contract
        # 2.6): a proposal may name series canon, and the overlay
        # standing in a canon row's place is the one match that name
        # answers to - the shadowed row itself never resolves.
        candidates = [item.entity for item in await self.canon.list_for_novel(suggestion.novel_id)]
        by_name: dict[str, list[Entity]] = {}
        by_alias: dict[str, list[Entity]] = {}
        for candidate in candidates:
            by_name.setdefault(candidate.name.strip().casefold(), []).append(candidate)
            for alias in candidate.aliases:
                by_alias.setdefault(alias.strip().casefold(), []).append(candidate)
        self_key = suggestion.name.strip().casefold()
        skipped: list[tuple[int, SkippedRelation]] = []
        planned: list[tuple[int, Entity | None, str, str]] = []
        for index, proposal in enumerate(suggestion.relations):
            target_name = str(proposal.get("target", ""))
            key = target_name.strip().casefold()
            relation_type = validate_relation_type(str(proposal.get("type", "")))
            matched = {row.id: row for row in [*by_name.get(key, []), *by_alias.get(key, [])]}
            self_match = key == self_key
            if len(matched) + (1 if self_match else 0) != 1:
                skipped.append((index, SkippedRelation(target_name, relation_type)))
                continue
            target = None if self_match else next(iter(matched.values()))
            planned.append((index, target, target_name, relation_type))
        return planned, skipped

    async def _place_proposals(
        self,
        entity: Entity,
        planned: list[tuple[int, Entity | None, str, str]],
        locked_novels: dict[UUID, Novel | None],
    ) -> list[tuple[int, SkippedRelation]]:
        """Lock the planned end set once, then place each planned edge.

        The whole end set — the new entity and every planned target —
        is locked once, ascending, before the first edge is placed: a
        proposal order that names the higher end first would otherwise
        hold it while a merge holds the lower one, and the two would
        wait on each other across pairs. A target a merge folded away
        since planning is then simply absent: the placement refuses
        it as the scoped absence and the proposal skips.

        Each insert rides its own savepoint, so a refusal keeps the
        transaction — the entity, the edges already placed — alive and
        the proposal skips with its note like any other target the novel
        cannot resolve. A committed merge or delete cannot fail the
        edge's foreign key under the end lock; that branch stays the
        defensive backstop. A unique violation cannot survive the
        dedupe; if the constraint's race catches one anyway, the answer
        is add_relation's duplicate refusal.
        """
        target_ids = [entity.id if target is None else target.id for _, target, _, _ in planned]
        await self._lock_ends([entity.id, *target_ids])
        skipped: list[tuple[int, SkippedRelation]] = []
        for index, target, target_name, relation_type in planned:
            resolved_id = entity.id if target is None else target.id
            try:
                async with self.session.begin_nested():
                    await self._place_relation(
                        entity, resolved_id, relation_type, None, locked_novels
                    )
            except NotFoundError:
                # The target vanished before the end lock was taken: the
                # scoped absence's own semantics — one skip, the rest go on.
                skipped.append((index, SkippedRelation(target_name, relation_type)))
                continue
            except RelationScopeError:
                # The resolved target stands outside the story world the
                # scope invariant admits (a canon row of another series
                # can only arrive here through a stale name match): the
                # proposal skips like any unplaceable target, and the
                # accept still lands its entity (Rule 6's volume scope).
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
        return skipped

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
        Retyping an entity away from character deletes its voice profile
        in the same transaction: a hidden row that resurrects when the
        entity is retyped back to character would be worse than the
        explicit loss on a deliberate retype, which the edit dialog
        names beforehand when the selected type is no longer character
        (the delete dialog is not the warning for a retype: the entity
        itself survives the retype, only its voice profile goes). The
        type change takes the entity row lock first, so it serialises
        against a concurrent voice-profile PATCH on the same row (see
        upsert_voice_profile) — never a profile on a non-character.

        Commit and return the entity. Raise NotFoundError if it is absent or
        unowned, or InvalidEntityUpdateError for an invalid name, type, alias
        or tag.
        """
        # Novel row(s) before the entity row (fix round 2, completing
        # the order): the peek chooses the touch set, the entity is then
        # locked FOR UPDATE and refreshed under it, and only then are
        # fields assigned — the touch below rides novels already held,
        # never an autoflush that locks the entity first and waits on
        # a novel lock held by a writer waiting on this entity.
        await self._lock_touch_novels([entity_id])
        # A type change serialises against a concurrent voice-profile
        # PATCH through the same entity row lock (the merge's
        # SELECT ... FOR UPDATE, EntityRepository.locked): the profile
        # delete below can never race a PATCH that resurrects the row
        # on a non-character entity, and the locked read is also the
        # fresh type the delete decision reads. The lock is taken for
        # every update here, so the retype holds it a fortiori.
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        provided = changes.model_fields_set
        # One field at a time, validate and carry together: the
        # assignments are in-memory until the single commit below, so a
        # refusal on any field leaves the row exactly as it was.
        if "name" in provided:
            entity.name = validate_entity_name(changes.name)
        if "type" in provided:
            entity.type = validate_entity_type(changes.type)
            if entity.type != "character":
                # The retype ruling (fix round 1): the profile row goes
                # with the speakerhood, in this same transaction — see
                # the docstring. A retype back to character starts blank.
                profile = await self.voice_profiles.by_entity(entity.id)
                if profile is not None:
                    await self.session.delete(profile)
        if "aliases" in provided:
            entity.aliases = clean_labels(changes.aliases, "alias")
        if "tags" in provided:
            entity.tags = clean_labels(changes.tags, "tag")
        if "content" in provided:
            entity.content = changes.content or ""
        if provided & {"name", "aliases", "tags", "content"}:
            # the identity words moved: search_text rides the same commit. A
            # body-only edit moves no identity word, and a type change alone
            # moves nothing, so those are plain column writes.
            entity.search_text = entity_search_text(entity.name, entity.aliases, entity.tags)
        # the canon changed (D8): the correction is a write to the book
        # — a series canon row touches every member volume instead
        # (Contract 2.6 policy in base.py).
        await self._touch_entity_scope(entity)
        await self.session.commit()
        return entity

    async def _lock_entity_scope(
        self, entity_id: UUID, extra_novel_id: UUID | None = None
    ) -> dict[UUID, Novel | None]:
        """Lock every novel the named entity's move rechecks or touches.

        The peek is unlocked and chooses only the lock set: the entity's
        own novel for a volume row, every member volume of its series for
        a canon row (the touch policy's set), plus ``extra_novel_id`` (a
        demote target). The authoritative reads happen after, under the
        locks (``_lock_novels`` ascending, then the entity row — HeyDeer
        H2's global order), with ``populate_existing`` re-reads answering
        what the rows say after any wait. A stale peek can only miss a
        novel membership changed under the peek; the locked recheck then
        refuses or falls back to locking that one novel — never a
        membership answer taken from the peek itself.
        """
        novel_ids: set[UUID] = set()
        if extra_novel_id is not None:
            novel_ids.add(extra_novel_id)
        peek = await self.entities.get(entity_id)
        if peek is not None:
            if peek.novel_id is not None:
                novel_ids.add(peek.novel_id)
                peek_series_id = await novel_series_id(self.session, self.user_id, peek.novel_id)
                if peek_series_id is not None:
                    novel_ids.update(
                        await member_novel_ids(self.session, self.user_id, peek_series_id)
                    )
            elif peek.series_id is not None:
                novel_ids.update(await member_novel_ids(self.session, self.user_id, peek.series_id))
        return await self._lock_novels(sorted(novel_ids))

    async def delete_entity(self, entity_id: UUID) -> None:
        """Delete an entity: the row goes, and its edges go with it.

        An accepted suggestion keeps its own name/type/description snapshot —
        it is a self-contained copy, never a reference to the entity it
        filed — so the review history outlives the entity. The relations'
        foreign keys cascade (D4): a hard delete takes the edges along, and
        the export is the safety net.

        Commit the deletion; raise NotFoundError for an absent or unowned entity.
        """
        # Novel row(s) first, then the entity row (HeyDeer H2 global
        # order; Greptile F1's lock itself retained): the scope novels —
        # every member volume for canon, whose touch this delete rides —
        # are locked ascending before the entity, so a concurrent overlay
        # create either committed before the locks (the recount below
        # sees it and refuses) or waits for this commit and answers
        # against the deleted row. The recount under the locks is the
        # point - a lock taken after the check would change nothing.
        await self._lock_entity_scope(entity_id)
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        novel_id, series_id = entity.novel_id, entity.series_id
        # A series canon row is the one exception to the cascade
        # (Contract 2.6): while any overlay shadows it or any edge still
        # references it, the delete refuses with the typed 409 - silently
        # cascading shared canon out of every volume is the demote
        # guard's whole point. Clear the references first, then it goes.
        if series_id is not None:
            (
                blockers,
                referenced,
                _has_overlay,
                canon_relations,
            ) = await self._canon_reference_counts(entity.id)
            if referenced:
                # Name what to clear: volume blockers when volumes hold
                # references, the canon-canon count when only those stand
                # (finding 5 - an empty blockers list must not read as
                # "other volumes" when no volume is involved).
                message = (
                    "series canon is still referenced by other volumes"
                    if blockers
                    else f"series canon is still referenced by {canon_relations} "
                    "series-canon relation(s); remove the relation(s) first"
                )
                raise CanonConflictError(message, canon_count=1, blockers=blockers)
        await self._touch_scope(novel_id, series_id)
        await self.entities.delete(entity)
        await self.session.commit()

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
        RelationTargetInvalidError for a line outside the entity's scope
        (same novel, same-series canon, or volume against its series canon), or
        DuplicateRelationRowError for a duplicate line.
        """
        try:
            await self._own_novel(payload.novel_id)
        except NotFoundError:
            raise NovelNotFoundError from None
        if len(payload.relations) > MAX_RELATIONS:
            raise RelationLimitError(MAX_RELATIONS)
        # Touch-set novels BEFORE the insert (fix round 3, M1/#1463):
        # the flush's foreign-key check would otherwise take KEY SHARE
        # on the novel row first, and two concurrent creates in one
        # novel would both hold key-share and deadlock upgrading to
        # FOR UPDATE. The peeked target novels plus the payload novel
        # are a superset of every line's touch set by construction
        # (the per-line ensure in _place_relation is the fallback).
        locked_novels = await self._lock_touch_novels(
            [line.to_entity_id for line in payload.relations],
            extra_novel_ids=[payload.novel_id],
        )
        if locked_novels.get(payload.novel_id) is None:
            # Vanished between the ownership peek and the lock.
            raise NovelNotFoundError from None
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
        # Every touch-set novel, then every end the create will touch,
        # is locked once, ascending, before the first line (fix round 2:
        # novels before entities, the global order; per line,
        # _place_relation rechecks scope under those locks). Per line,
        # the ascending rule is only local: lines [->high, ->low] would
        # lock the high pair first and hold it while a merge holds the
        # low end, and the two wait on each other across pairs. The
        # whole set is the merge's own order; the per-line locks below
        # are then already held.
        await self._lock_ends([entity.id, *(line.to_entity_id for line in payload.relations)])
        try:
            for index, line in enumerate(payload.relations):
                try:
                    await self._place_relation(
                        entity, line.to_entity_id, line.relation_type, line.note, locked_novels
                    )
                except NotFoundError:
                    # A target the end lock did not find — deleted, foreign,
                    # or folded away before the create reached it.
                    raise RelationTargetInvalidError(index) from None
                except RelationScopeError:
                    # The target exists but stands outside this story
                    # world (Contract 2.6): the line is invalid by row,
                    # exactly like a target outside the novel.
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
        row. The source's voice profile folds the same way, before the
        source row goes: a character survivor with no profile row takes
        the source row over by re-pointing it, and a survivor that has
        one keeps its own statements and fills only its empty fields
        (NULL texts, empty lists) from the source. The one deliberate
        exception to nothing-dropped: a non-character survivor has no
        home for a speaker profile, so the source's profile is deleted
        with the source row.

        Both ends are read scoped to the caller: the other user's row is
        the same absence as no row, whichever end of the pair it is. Both
        ends must also share one owner: two rows of the same novel, or two
        canon rows of the same series. A merge folds two entries of one
        story, so a row of another novel (or of another series' canon, or
        a mixed volume/canon pair) is an invalid target, not a missing one.
        Both ends are read under row locks, lower id first,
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
        IDs, NotFoundError for either absent or unowned row, CrossNovelMergeError
        when the two owned entities share neither one novel nor one series,
        or CanonConflictError when the source is an overlay or shadowed canon.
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
        # Touch-set novels first (fix round 2): the fold's touch rides
        # novels locked here, ascending, before the pair below — the
        # global novels-then-entities order every other writer takes,
        # so a concurrent overlay create holding a novel lock and
        # waiting on an end can never cycle with the touch UPDATE.
        await self._lock_touch_novels([source_id, target_id])
        first_id, second_id = sorted((source_id, target_id))
        first = await self.entities.locked(first_id)
        second = await self.entities.locked(second_id)
        source, target = (first, second) if source_id == first_id else (second, first)
        if source is None or target is None:
            raise NotFoundError("entity not found")
        # The merge's owners must coincide (Contract 2.6): two rows of
        # one novel, or two canon rows of one series. The old novel-only
        # equality let two series' canon rows pass on None == None; a
        # mixed pair (volume entity into canon, or the reverse) would
        # silently promote or demote the folded content, so it refuses
        # by the same 422.
        same_novel = source.novel_id is not None and source.novel_id == target.novel_id
        same_series = source.series_id is not None and source.series_id == target.series_id
        if not (same_novel or same_series):
            raise CrossNovelMergeError
        # Folding a row away must not silently unshadow its canon or
        # orphan another volume's overlay (the demote guard's semantics):
        # an overlay source refuses outright, and a canon source refuses
        # while any overlay stands on it. Edges re-point below, so
        # relations alone never block a merge.
        if source.overrides_entity_id is not None:
            raise CanonConflictError(
                "a volume overlay cannot merge away while it shadows series canon",
                canon_count=0,
            )
        if source.series_id is not None:
            (
                blockers,
                _referenced,
                has_overlay,
                _canon_relations,
            ) = await self._canon_reference_counts(source.id)
            if has_overlay:
                raise CanonConflictError(
                    "series canon is still referenced by other volumes",
                    canon_count=1,
                    blockers=blockers,
                )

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
        target.aliases = union_labels(
            target.aliases, [*source.aliases, source.name], taken=[target.name]
        )
        target.tags = union_labels(target.tags, source.tags)
        if source.content.strip():
            # The heading opens the fold: a survivor without a body starts at
            # the heading, no leading blank lines before it.
            folded = f"## {source.name}\n\n{source.content}"
            target.content = (
                folded if not target.content.strip() else f"{target.content}\n\n{folded}"
            )
        target.search_text = entity_search_text(target.name, target.aliases, target.tags)
        await self._fold_voice_profile(source, target)
        await self.entities.delete(source)
        # the archive changed three ways — a row gone, its edges re-pointed,
        # its fields folded (D8): the book was written in. The ends share a
        # novel by the check above, so the survivor's novel is the merge's.
        # A series canon survivor (Contract 2.6) has no novel to touch.
        await self._touch_entity_scope(target)
        await self.session.commit()
        return target

    async def _canon_reference_counts(
        self,
        canon_id: UUID,
        *,
        exclude_novel_id: UUID | None = None,
        target_overlay_blocks: bool = False,
    ) -> tuple[list[dict[str, object]], bool, bool, int]:
        """What still references one canon row, counted per volume.

        Returns the blocker dicts (the kernel CanonBlockers wire shape:
        novel id, total, overlay/relation split - in novel id order),
        whether anything references the row at all, whether an overlay
        stands on it, and how many canon-canon relations reference it.
        Overlays count under their owning volume; relations count under
        the far end's volume. The excluded volume (a demote target)
        keeps its own relations valid where the row lands - the edge
        still joins two rows of that book - while its overlay blocks
        when ``target_overlay_blocks`` stands (Greptile F2): demoting
        the canon under its own overlay would leave both versions
        effective, so the move refuses and names the target volume
        instead. A canon-canon edge names no volume in the blockers -
        it never blocks a demote (the far end stays canon of the
        series) though it does make the row referenced for a delete,
        counted in the fourth value so the refusal can name what to
        clear (finding 5). Reads stay scoped.
        """
        overlay_rows = (
            await self.session.scalars(
                self.entities.query().where(
                    Entity.overrides_entity_id == canon_id,
                    Entity.novel_id.is_not(None),
                )
            )
        ).all()
        overlays: dict[UUID, int] = {}
        has_overlay = False
        for row in overlay_rows:
            has_overlay = True
            if row.novel_id is None:
                continue
            if row.novel_id == exclude_novel_id and not target_overlay_blocks:
                continue
            overlays[row.novel_id] = overlays.get(row.novel_id, 0) + 1
        relations_count: dict[UUID, int] = {}
        canon_relations = 0
        referenced = has_overlay
        for relation in await self.relations.list_for_entity(canon_id):
            referenced = True
            far_id = (
                relation.to_entity_id
                if relation.from_entity_id == canon_id
                else relation.from_entity_id
            )
            if far_id == canon_id:
                canon_relations += 1
                continue
            far = await self.entities.get(far_id)
            if far is None:
                continue
            if far.novel_id is None:
                canon_relations += 1
                continue
            if far.novel_id == exclude_novel_id:
                continue
            relations_count[far.novel_id] = relations_count.get(far.novel_id, 0) + 1
        blockers: list[dict[str, object]] = [
            {
                "novel_id": str(novel_id),
                "count": overlays.get(novel_id, 0) + relations_count.get(novel_id, 0),
                "overlay_count": overlays.get(novel_id, 0),
                "relation_count": relations_count.get(novel_id, 0),
            }
            for novel_id in sorted({*overlays, *relations_count}, key=str)
        ]
        return blockers, referenced, has_overlay, canon_relations

    async def list_series_entities(self, series_id: UUID) -> Sequence[Entity]:
        """All canon rows of one owned series, name order.

        The owned-but-empty series answers ``[]``; a series the caller
        does not own answers NotFoundError - the kernel ``get_series``
        read tells the two apart, which a bare canon list cannot.
        """
        if await self.canon.get_series(series_id) is None:
            raise NotFoundError("series not found")
        return await self.canon.list_for_series(series_id)

    async def create_series_entity(self, series_id: UUID, payload: SeriesEntityCreate) -> Entity:
        """Create a series canon row by hand, with its relation lines.

        The series-tier twin of :meth:`create_entity`: an explicit user
        act (Rule 6), the same field contract, the same line refusals -
        and every edge must land inside the series' scope, which the
        shared placement check enforces. One transaction; every member
        volume is touched, the row joins all their effective canons.

        Raise NotFoundError for an absent or unowned series,
        InvalidEntityUpdateError for an invalid field,
        RelationLimitError past the line bound,
        RelationTargetInvalidError for a line outside the scope, or
        DuplicateRelationRowError for a repeated line.
        """
        if await self.canon.get_series(series_id) is None:
            raise NotFoundError("series not found")
        if len(payload.relations) > MAX_RELATIONS:
            raise RelationLimitError(MAX_RELATIONS)
        # Member novels, then the series row, BEFORE the insert (fix
        # round 3, M1/#1463): the flush's foreign-key check would
        # otherwise take KEY SHARE on the series row first and meet a
        # concurrent series deletion's member locks halfway. The order
        # is the deletion's own — novels ascending, then the series
        # row — so the two serialize instead of deadlocking.
        member_ids = await member_novel_ids(self.session, self.user_id, series_id)
        locked_novels = await self._lock_novels(member_ids)
        if await self.canon.locked_series(series_id) is None:
            raise NotFoundError("series not found")
        entity = await self.entities.create(
            None,
            validate_entity_name(payload.name),
            validate_entity_type(payload.type),
            payload.content or "",
            aliases=clean_labels(list(payload.aliases), "alias"),
            tags=clean_labels(list(payload.tags), "tag"),
            series_id=series_id,
        )
        # Any target novel outside the member set is ensured now (the
        # members themselves are already locked above, round 3):
        # every line then rechecks scope under the held novels and
        # pays no further novel-lock statements (round 3, L1).
        locked_novels = await self._ensure_touch_locked(
            [entity.id, *(line.to_entity_id for line in payload.relations)], locked_novels
        )
        await self._lock_ends([entity.id, *(line.to_entity_id for line in payload.relations)])
        try:
            for index, line in enumerate(payload.relations):
                try:
                    await self._place_relation(
                        entity, line.to_entity_id, line.relation_type, line.note, locked_novels
                    )
                except NotFoundError, RelationScopeError:
                    raise RelationTargetInvalidError(index) from None
                except RelationExistsError as error:
                    raise DuplicateRelationRowError(index) from error
                except IntegrityError as error:
                    if getattr(error.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION:
                        raise RelationTargetInvalidError(index) from None
                    if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                        raise DuplicateRelationRowError(index) from None
                    raise
        except InvalidRelationError, RelationTargetInvalidError, DuplicateRelationRowError:
            await self.session.rollback()
            raise
        await self._touch_series_volumes(series_id)
        await self.session.commit()
        return entity

    async def promote_entity(self, entity_id: UUID) -> Entity:
        """Move a volume entity into its novel's series canon, one move.

        The row keeps its content, labels and edges; only the owner
        changes - its novel loses a volume row and every member volume
        gains the canon row, so every member is touched. Refused (409)
        when the novel stands alone, when the row already is canon,
        when it is an overlay (promoting the shadow would strand the
        canon it overrides), or when another volume's overlay already
        stands on it. Raise NotFoundError for an absent or unowned row.
        """
        # Novel row(s) first, then the entity row (HeyDeer H2 global
        # order; Greptile F1's entity lock retained): the entity's novel
        # and every member of its peeked series — the volumes this move
        # touches — are locked ascending before the entity, and ownership
        # plus the overlay recount are rechecked under those locks. A
        # concurrent overlay create either committed before the locks
        # (the recount refuses the promote) or waits for this commit and
        # then shadows the canon row the promote just made - never a row
        # left stranded between owners, and never a promote serializing
        # against a membership change twice.
        scope_novels = await self._lock_entity_scope(entity_id)
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        if entity.series_id is not None:
            raise EntityConflictError("entity is already series canon")
        if entity.overrides_entity_id is not None:
            raise EntityConflictError("a volume overlay cannot be promoted to series canon")
        if entity.novel_id is None:
            raise EntityConflictError("the entity's novel is not part of a series")
        novel = scope_novels.get(entity.novel_id)
        if novel is None and entity.novel_id not in scope_novels:
            # The peek's set missed this novel (its membership moved
            # under the peek): lock it now and recheck under that lock.
            novel = (await self._lock_novels([entity.novel_id])).get(entity.novel_id)
        if novel is None or novel.series_id is None:
            raise EntityConflictError("the entity's novel is not part of a series")
        _blockers, _referenced, has_overlay, _canon_relations = await self._canon_reference_counts(
            entity.id
        )
        if has_overlay:
            raise EntityConflictError("another volume already overrides this entity")
        series_id = novel.series_id
        entity.novel_id = None
        entity.series_id = series_id
        await self._touch_series_volumes(series_id)
        await self.session.commit()
        return entity

    async def demote_entity(self, entity_id: UUID, target_novel_id: UUID) -> Entity:
        """Move one series canon row into a volume of its series.

        Refused by name before anything moves: a target outside the
        series is the 422 (absent, foreign, standalone and another
        series' volumes are one answer, leaking nothing); another
        volume's overlay on or edge into the row is the typed 409 with
        its blockers. The target's own overlay refuses the same way,
        naming the target volume (Greptile F2): landing the canon under
        its shadow would leave both versions effective in that book.
        The target's own edges never block - they stay valid where the
        row lands - and canon-canon edges stay in the series. Every
        member volume is touched: the canon leaves them all.

        Raise NotFoundError for an absent or unowned row,
        EntityConflictError when the row is no canon, or
        CanonConflictError while other volumes reference it.
        """
        # Novel row(s) first, then the canon row (HeyDeer H2 global
        # order; Greptile F1's entity lock retained): every member volume
        # of the peeked series plus the target are locked ascending
        # before the entity, and target membership plus the blocker
        # recount are rechecked under those locks. A concurrent overlay
        # create waits for this commit and then answers against a volume
        # row, never leaving ``overrides_entity_id`` pointing into a book
        # it does not shadow in. The recount under the locks is the
        # point - a lock taken after the check would change nothing.
        scope_novels = await self._lock_entity_scope(entity_id, extra_novel_id=target_novel_id)
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        if entity.series_id is None:
            raise EntityConflictError("entity is not series canon")
        target = scope_novels.get(target_novel_id)
        if target is None:
            raise InvalidDemoteTargetError
        if target.series_id != entity.series_id:
            raise InvalidDemoteTargetError
        blockers, _referenced, _has_overlay, _canon_relations = await self._canon_reference_counts(
            entity.id, exclude_novel_id=target.id, target_overlay_blocks=True
        )
        if blockers:
            # The target's own overlay blocks too (Greptile F2): demoting
            # the canon into the volume whose overlay shadows it would
            # leave both versions effective there. The blockers payload
            # names the target volume; the sentence says so when it is
            # the (or a) blocker. The target's relations stay valid - an
            # edge into the row lands in the same book either way.
            target_blocked = any(blocker["novel_id"] == str(target.id) for blocker in blockers)
            fallback = (
                "series canon is still referenced by the demote target volume and other volumes"
                if target_blocked
                else "series canon is still referenced by other volumes"
            )
            message = demote_blocked_detail(
                [UUID(str(blocker["novel_id"])) for blocker in blockers],
                target.id,
                fallback=fallback,
            )
            raise CanonConflictError(message, canon_count=1, blockers=blockers)
        series_id = entity.series_id
        entity.series_id = None
        entity.novel_id = target.id
        await self._touch_series_volumes(series_id)
        await self.session.commit()
        return entity

    async def create_volume_overlay(
        self, novel_id: UUID, canon_entity_id: UUID, payload: EntityOverrideCreate
    ) -> Entity:
        """Create a volume's overlay on one series canon row.

        The overlay is a copy-first row: its name and type are the
        canon's, its content, aliases and tags are the body's where
        carried and the canon's where not - so wiring "customize" from
        a bare call starts from the canon text. It shadows the canon
        for this novel only; the sibling volumes keep the base row.
        Refused (409) when the canon stands outside the novel's series
        or an overlay already shadows it there (the partial unique
        index is the race backstop, mapped to the same 409).

        Raise NotFoundError for an absent or unowned novel or canon row.
        """
        # The novel row first, then the canon row (HeyDeer H2 global
        # order; Greptile F1's canon lock retained): membership is
        # rechecked under the novel's FOR UPDATE lock, so a concurrent
        # unlink or voice-tier change either committed before this lock
        # (the recheck refuses the overlay against the former series)
        # or waits for this commit — the overlay can never land against
        # a series the book has already left, nor past an unlink whose
        # blocker recount raced it. The canon row lock then serializes
        # a concurrent demote, promote, delete or merge of the row: it
        # waits for this commit, or committed first and the recheck
        # below answers against the row's new owner. Without both locks
        # both writes succeed and the overlay points at a row that is
        # no longer series canon.
        novel = (await self._lock_novels([novel_id])).get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        canon_entity = await self.entities.locked(canon_entity_id)
        if canon_entity is None:
            raise NotFoundError("entity not found")
        if canon_entity.series_id is None or novel.series_id != canon_entity.series_id:
            raise EntityConflictError("canon entity is not in this novel's series")
        existing = (
            await self.session.scalars(
                self.entities.query().where(
                    Entity.novel_id == novel_id,
                    Entity.overrides_entity_id == canon_entity_id,
                )
            )
        ).first()
        if existing is not None:
            raise EntityConflictError("this volume already overrides that canon entity")
        try:
            overlay = await self.entities.create(
                novel_id,
                canon_entity.name,
                canon_entity.type,
                payload.content if payload.content is not None else canon_entity.content,
                aliases=(
                    clean_labels(list(payload.aliases), "alias")
                    if payload.aliases is not None
                    else list(canon_entity.aliases)
                ),
                tags=(
                    clean_labels(list(payload.tags), "tag")
                    if payload.tags is not None
                    else list(canon_entity.tags)
                ),
                overrides_entity_id=canon_entity_id,
            )
        except IntegrityError as error:
            await self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise EntityConflictError(
                    "this volume already overrides that canon entity"
                ) from None
            raise
        await touch_novel(self.session, self.user_id, novel_id)
        await self.session.commit()
        return overlay

    async def _fold_voice_profile(self, source: Entity, target: Entity) -> None:
        """Fold the source's voice profile into the survivor, pre-delete.

        No survivor row takes the source row itself (re-pointed onto the
        survivor, provenance intact); an existing survivor row keeps
        every statement it carries and fills only its empty fields —
        NULL texts and empty lists — from the source. A non-character
        survivor has no home for the row: it is left to cascade with
        the source, the merge docstring's stated exception.
        """
        if target.type != "character":
            return
        source_row = await self.voice_profiles.by_entity(source.id)
        if source_row is None:
            return
        target_row = await self.voice_profiles.by_entity(target.id)
        if target_row is None:
            source_row.entity_id = target.id
            return
        for field in (*CORE_FIELDS, *CHARACTER_FIELDS):
            current = getattr(target_row, field)
            if current is not None and current != []:
                continue
            incoming = getattr(source_row, field)
            if incoming is None or incoming == []:
                continue
            setattr(
                target_row,
                field,
                list(cast("list[str]", incoming)) if isinstance(incoming, list) else incoming,
            )

    async def _character_entity(self, entity_id: UUID) -> Entity:
        """The owned character entity, or the seam's refusals: 404 when the
        row is absent or unowned, 400 when it is not a character (D9)."""
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        if entity.type != "character":
            raise InvalidVoiceProfileError("voice profiles exist only for character entities")
        return entity

    async def get_voice_profile(self, entity_id: UUID) -> VoiceProfile:
        """The entity's character voice profile; 404 until a row exists.

        The UI renders the honest blank form on that 404 (G5). Raise
        NotFoundError for an absent/unowned entity or a missing row, or
        InvalidVoiceProfileError (400) for a non-character entity.
        """
        entity = await self._character_entity(entity_id)
        row = await self.voice_profiles.by_entity(entity.id)
        if row is None:
            raise NotFoundError("voice profile not found")
        return row

    async def upsert_voice_profile(
        self, entity_id: UUID, changes: VoiceProfileUpdate
    ) -> VoiceProfile:
        """Create or update the character row from the carried fields only.

        novel_id is copied from the entity at creation and never moves;
        a user PATCH records origin="user"; list fields normalise (trim,
        drop blanks, dedupe keep-first); blank text clears to NULL.
        Narrative-extension fields are refused through the kernel
        validate_subject_fields rule (400), for a character subject as
        for the entity type itself. Commit and return the row.
        """
        # The character check reads the entity under its row lock (the
        # merge's FOR UPDATE), held through the commit below: a
        # concurrent retype away from character takes the same lock
        # (see update_entity), so this write either lands first — and
        # the retype's profile delete then takes the row just written —
        # or waits here and refuses 400 on the retyped entity. A
        # character profile never stands on a non-character entity.
        # Novel row(s) first, then the entity row (the Contract 2.6
        # global order): the touch below rides novels already held, so
        # its UPDATE can never wait on a novel lock while this write
        # holds the entity lock — the cycle a retype (which locks
        # novels before the entity, see update_entity) would close
        # into a 40P01.
        await self._lock_touch_novels([entity_id])
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        if entity.type != "character":
            raise InvalidVoiceProfileError("voice profiles exist only for character entities")
        # Captured now: the race recovery below rolls the session back,
        # which expires the entity instance.
        entity_pk = entity.id
        novel_pk = entity.novel_id
        series_pk = entity.series_id
        provided = changes.model_fields_set
        try:
            validate_subject_fields("character", provided)
        except ValueError as error:
            raise InvalidVoiceProfileError(str(error)) from None
        row = await self.voice_profiles.by_entity(entity.id)
        if row is None:
            candidate = VoiceProfile(
                user_id=self.user_id,
                subject_kind="character",
                entity_id=entity.id,
                novel_id=entity.novel_id,
                origin="user",
                shape_version=VOICE_PROFILE_SHAPE_VERSION,
            )
            self.session.add(candidate)
            try:
                async with self.session.begin_nested():
                    await self.session.flush()
            except IntegrityError:
                # A concurrent first PATCH created the row between the
                # read above and this insert (UNIQUE(entity_id)): roll
                # the failed flush back, and the winner — committed,
                # hence visible to the re-read — takes the update below
                # instead of a 500. One row, both PATCHes' fields,
                # origin user either way. Under the entity lock above a
                # competing first PATCH waits before it can insert at
                # all, so this is the backstop — kept with the author
                # seam's twin, which has no entity lock to serialise on.
                await self.session.rollback()
                row = await self.voice_profiles.by_entity(entity_pk)
                if row is None:
                    raise
                # The rollback released the entity and novel locks:
                # re-take them in the global order (novels first) and
                # re-read the type fresh, so a retype that landed in the
                # window refuses here (400) instead of this apply writing
                # onto a row the retype already deleted.
                await self._lock_touch_novels([entity_pk])
                fresh = await self.entities.locked(entity_pk)
                if fresh is None:
                    raise NotFoundError("entity not found") from None
                if fresh.type != "character":
                    raise InvalidVoiceProfileError(
                        "voice profiles exist only for character entities"
                    ) from None
            else:
                row = candidate
        apply_voice_changes(row, provided, changes)
        row.origin = "user"
        # the canon gained a voice statement (D8): the book was written in —
        # by the row's own scope (Contract 2.6): its own novel for a volume
        # character, every member volume for a series canon character.
        await self._touch_scope(novel_pk, series_pk)
        await self.session.commit()
        return row
