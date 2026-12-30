"""The scene-plan aggregate mixin, split out of service.py: reading
and saving one chapter's aggregate with its refusal discipline.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from uuid import UUID  # noqa: TC003

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.capabilities.planning.base import PlanningServiceBase
from app.capabilities.planning.errors import NotFoundError, SceneConflictError, SceneRefusedError
from app.capabilities.planning.models import SCENE_STATUSES, ScenePlan
from app.capabilities.planning.schemas import (
    ManuscriptSceneRead,
    SceneAggregateRead,
    SceneAggregateUpdate,
    SceneCountsRead,
    SceneRead,
    SceneUpsert,
)
from app.kernel.contracts.models import Chapter, Scene  # noqa: TC001


def _is_scene_link_conflict(orig: object) -> bool:
    """Whether a database refusal is the one-plan-per-scene unique index.

    asyncpg exposes the violated constraint on the error itself; SQLAlchemy's
    adapter keeps the asyncpg error as the cause, and the diagnostic
    namespace is the fallback. Anything unrecognized answers False, so the
    caller keeps its existing answer for other conflicts.
    """
    for candidate in (orig, getattr(orig, "__cause__", None)):
        if candidate is None:
            continue
        constraint = getattr(candidate, "constraint_name", None)
        if constraint is None:
            diag = getattr(candidate, "diag", None)
            constraint = getattr(diag, "constraint_name", None)
        if constraint == "uq_scene_plans_scene_id":
            return True
    return False


class SceneAggregateMixin(PlanningServiceBase):
    async def _begin_snapshot(self) -> None:
        """Give the next paired reads one snapshot when no transaction is open.

        GET opens its transaction at the chapter read and the post-save
        response after the save's commit; PostgreSQL refuses
        ``SET TRANSACTION`` once a query has run, so this must execute
        first. In READ COMMITTED a scene created or deleted and linked between
        the written and plan reads would leave an orphan; one REPEATABLE READ
        transaction sees both sources at the same instant. These reads take no
        row locks and write nothing, so the snapshot adds no serialization
        failures to the save path. The 409 branch is sealed by the chapter row
        lock and does not call this.
        """
        if not self.session.in_transaction():
            await self.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))

    def _read(
        self, chapter: Chapter, scenes: list[ScenePlan], written: Sequence[tuple[Scene, int]]
    ) -> SceneAggregateRead:
        """The aggregate shape: the written scenes in manuscript order, the
        plans beside them, the counts that name both, and the chapter's own
        stamp as the version the dock compares against.

        The two sources stay separate — a plan links a written scene by id,
        and an unlinked plan is planned-only; the view appends it after the
        manuscript.
        """
        linked = {scene.scene_id for scene in scenes if scene.scene_id is not None}
        return SceneAggregateRead(
            chapter_id=chapter.id,
            manuscript_scenes=[
                ManuscriptSceneRead(
                    id=scene.id,
                    title=scene.title,
                    position=scene.position,
                    word_count=words,
                )
                for scene, words in written
            ],
            scenes=[SceneRead.model_validate(scene) for scene in scenes],
            counts=SceneCountsRead(
                written=len(written),
                planned=len(linked),
                unplanned=sum(1 for scene, _ in written if scene.id not in linked),
                planned_only=sum(1 for scene in scenes if scene.scene_id is None),
                backfill=sum(
                    1
                    for scene in scenes
                    if scene.scene_id is not None and scene.link_source == "backfill"
                ),
            ),
            version_updated_at=chapter.updated_at,
        )

    async def get_aggregate(self, novel_id: UUID, chapter_id: UUID) -> SceneAggregateRead:
        """Read the chapter's scenes in position order. No auto-create: a
        chapter without plans still lists its written scenes in
        `manuscript_scenes`, with an empty `scenes` list. Raise
        NotFoundError for an absent or unowned chapter."""
        await self._begin_snapshot()
        chapter = await self._require_chapter(novel_id, chapter_id)
        # Written scenes before plans stays the delete-safe order on its own;
        # the snapshot opened above also seals a create-and-link between them.
        written = list(await self.scenes.list_written_scenes(chapter.id))
        scenes = list(await self.scenes.list_for_chapter(chapter.id))
        return self._read(chapter, scenes, written)

    async def save_aggregate(
        self, novel_id: UUID, chapter_id: UUID, payload: SceneAggregateUpdate
    ) -> SceneAggregateRead:
        """Diff the whole aggregate by stable scene id and commit once.

        A known id updates; an id no row owns is an addition — the client
        mints the UUID and the PUT inserts it, with no claim step first. An
        id one of the user's other chapters owns is a 422; a doubled id, a
        doubled scene link in one payload, an unknown written scene id, or a
        scene another chapter already plans is a 422 as well, and the
        duplicate-id and duplicate-link refusals come before any write, so a
        refused PUT leaves the aggregate exactly as the refetch found it.
        An absent id deletes, and positions renumber 1..N by payload order. The PUT
        replaces the chapter's whole scene list. The save is a set diff, not a
        script: links the payload drops or moves away are settled before the
        additions, so a link handed from one plan to another lands the same
        way whatever the payload order. Every aggregate save takes
        the chapter's row lock first, before any scene row, so a guarded save
        and an explicit overwrite of one chapter cannot deadlock on opposite
        lock orders — one waits, then answers. A carried `expected_version`
        makes the save a compare-and-swap: a moved stamp raises
        SceneConflictError carrying the server's current aggregate before any
        write, and an absent version is the writer naming the overwrite.
        Raise NotFoundError for an absent or unowned chapter.
        """
        await self._require_user()
        conditional = payload.expected_version is not None
        chapter = await self._require_chapter(novel_id, chapter_id, for_update=True)
        if conditional and payload.expected_version != chapter.updated_at:
            # The chapter row lock seals both directions here: every writer
            # that links a written scene or deletes one takes this lock first,
            # so neither source can change between the two reads; written
            # before plans stays the delete-safe order for the unlocked case.
            written = list(await self.scenes.list_written_scenes(chapter.id))
            scenes = list(await self.scenes.list_for_chapter(chapter.id))
            raise SceneConflictError(self._read(chapter, scenes, written))
        current = {scene.id: scene for scene in await self.scenes.list_for_chapter(chapter.id)}
        held = await self._refuse_before_write(payload.scenes, set(current), chapter.id)
        created = [upsert.id for upsert in payload.scenes if upsert.id not in current]
        # The links as they stood before the write, so the user-claims rule
        # still sees an explicit null as the change it is even though the
        # removals phase has already cleared the column.
        original_links = {plan_id: scene.scene_id for plan_id, scene in current.items()}
        by_id = {upsert.id: upsert for upsert in payload.scenes}
        try:
            # Phase 1 — settle removals before additions. The whole-list PUT
            # is a set diff, not a script: a link the payload drops or moves
            # away releases its scene first, so the one-plan-per-scene index
            # is free when the new link is written, whatever the payload
            # order or whether the formerly linked plan survives. A plan
            # absent from the payload is deleted in phase 3; freeing its
            # link here changes nothing observable.
            for plan_id, existing in current.items():
                upsert = by_id.get(plan_id)
                if existing.scene_id is not None and (
                    upsert is None or upsert.scene_id != existing.scene_id
                ):
                    await self.scenes.save(existing, {"scene_id": None})
            # Phase 2 — additions and updates in payload order. A changed
            # link is the writer's own choice; an unchanged backfill link
            # becomes theirs only on an explicit confirm.
            for position, upsert in enumerate(payload.scenes, start=1):
                changes = self._changes(upsert, position)
                if upsert.id in current:
                    existing = current[upsert.id]
                    claims = original_links[upsert.id] != upsert.scene_id or (
                        upsert.confirm_link and existing.link_source == "backfill"
                    )
                    if claims:
                        changes["link_source"] = "user"
                    await self.scenes.save(existing, changes)
                else:
                    await self.scenes.create(chapter.id, changes)
            # Phase 3 — deletions, once no live row still claims their place.
            for stale_id in set(current) - held:
                await self.scenes.delete(current[stale_id])
            # The chapter carries the version: an aggregate write counts as
            # touching the chapter, so the stamp the dock compares moves with
            # every PUT — a scenes-only write would leave it honestly stale.
            chapter.updated_at = datetime.now(UTC)
            await self.session.commit()
        except IntegrityError as error:
            await self.session.rollback()
            if _is_scene_link_conflict(error.orig):
                # The partial unique index itself refused: one live plan per
                # scene, the same law the pre-check names in its own words.
                raise SceneRefusedError("scene already planned") from None
            # A client id that reached the INSERT but belongs to another
            # user's plans: the primary key says so, and the answer is the
            # same 422 the elsewhere check gives for this user's own rows —
            # naming the created ids the way that check names its id.
            detail = (
                "unknown scene id"
                if not created
                else (
                    f"unknown scene id: {', '.join(sorted(str(scene_id) for scene_id in created))}"
                )
            )
            raise SceneRefusedError(detail) from None
        # One snapshot covers both response reads after the commit; the fresh
        # plan query refreshes rows the save left in the identity map.
        await self._begin_snapshot()
        written = list(await self.scenes.list_written_scenes(chapter.id))
        scenes = list(await self.scenes.list_for_chapter_fresh(chapter.id))
        # The response's stamp must come from the same snapshot as its rows,
        # not the chapter object cached across the commit (expire_on_commit
        # is off), which a concurrent delete would leave stale.
        reloaded = await self.scenes.require_chapter(novel_id, chapter_id, populate_existing=True)
        if reloaded is None:
            raise NotFoundError("chapter not found")
        return self._read(reloaded, scenes, written)

    async def _refuse_before_write(
        self, upserts: list[SceneUpsert], known: set[UUID], chapter_id: UUID
    ) -> set[UUID]:
        """The diff-sync law's refusals, all before any write.

        A doubled id, a status outside the lifecycle, or an id the user owns
        in another chapter — each names its reason, and a refused PUT writes
        nothing at all. Returns the payload's ids for the delete pass.
        """
        seen: set[UUID] = set()
        linked: set[UUID] = set()
        for upsert in upserts:
            if upsert.id in seen:
                raise SceneRefusedError(f"duplicate scene id: {upsert.id}")
            seen.add(upsert.id)
            if upsert.status not in SCENE_STATUSES:
                raise SceneRefusedError(f"unknown status: {upsert.status}")
            if upsert.scene_id is not None:
                if upsert.scene_id in linked:
                    raise SceneRefusedError(f"duplicate scene link: {upsert.scene_id}")
                linked.add(upsert.scene_id)
        owned_elsewhere = await self.scenes.existing_ids(seen - known)
        for scene_id in sorted(seen & owned_elsewhere, key=str):
            raise SceneRefusedError(f"unknown scene id: {scene_id}")
        if linked:
            owned_scenes = await self.scenes.owned_written_scenes(chapter_id, linked)
            for scene_id in sorted(linked - set(owned_scenes), key=str):
                raise SceneRefusedError(f"unknown written scene id: {scene_id}")
            elsewhere = await self.scenes.linked_elsewhere(linked, seen, chapter_id)
            for scene_id in sorted(elsewhere, key=str):
                raise SceneRefusedError(f"scene already planned: {scene_id}")
        return seen

    @staticmethod
    def _changes(upsert: SceneUpsert, position: int) -> dict[str, object]:
        """The payload's writable fields: positions renumber 1..N by payload
        order, and the timestamps stay the server's — the schema carries no
        field for them, so a forged value never arrives here."""
        return {
            "id": upsert.id,
            "title": upsert.title,
            "purpose": upsert.purpose,
            "conflict": upsert.conflict,
            "resolution": upsert.resolution,
            "beats": list(upsert.beats),
            "status": upsert.status,
            "scene_id": upsert.scene_id,
            "position": position,
        }
