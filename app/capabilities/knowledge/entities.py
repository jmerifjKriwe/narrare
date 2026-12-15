"""Knowledge entities seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import NamedTuple, cast
from uuid import UUID  # noqa: TC003

from sqlalchemy.exc import IntegrityError

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import (
    AlreadyReviewedError,
    CrossNovelMergeError,
    DuplicateRelationRowError,
    InvalidRelationError,
    InvalidVoiceProfileError,
    NotFoundError,
    NovelNotFoundError,
    RelationExistsError,
    RelationLimitError,
    RelationTargetInvalidError,
    SelfMergeError,
)
from app.capabilities.knowledge.repository import (
    ACCEPTED,
    DISCARDED,
    PENDING,
    entity_search_text,
    touch_novel,
)
from app.capabilities.knowledge.schemas import (  # noqa: TC001
    EntityCreate,
    EntityUpdate,
    VoiceProfileUpdate,
)
from app.capabilities.knowledge.validation import (
    clean_labels,
    union_labels,
    validate_entity_name,
    validate_entity_type,
    validate_relation_type,
)
from app.kernel.contracts.models import MAX_RELATIONS, Entity, EntitySuggestion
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
            relation_type = validate_relation_type(str(proposal.get("type", "")))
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
        provided = changes.model_fields_set
        # A type change takes the entity row lock first (the merge's
        # SELECT ... FOR UPDATE, EntityRepository.locked): it serialises
        # against a concurrent voice-profile PATCH, which takes the same
        # lock, so the profile delete below can never race a PATCH that
        # resurrects the row on a non-character entity. The locked read
        # is also the fresh type the delete decision reads.
        if "type" in provided:
            entity = await self.entities.locked(entity_id)
        else:
            entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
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
        await touch_novel(self.session, self.user_id, target.novel_id)
        await self.session.commit()
        return target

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
        entity = await self.entities.locked(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        if entity.type != "character":
            raise InvalidVoiceProfileError("voice profiles exist only for character entities")
        # Captured now: the race recovery below rolls the session back,
        # which expires the entity instance.
        entity_pk = entity.id
        novel_pk = entity.novel_id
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
                # The rollback released the entity lock: re-take it and
                # re-read the type fresh, so a retype that landed in the
                # window refuses here (400) instead of this apply writing
                # onto a row the retype already deleted.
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
        # the canon gained a voice statement (D8): the book was written in
        await touch_novel(self.session, self.user_id, novel_pk)
        await self.session.commit()
        return row
