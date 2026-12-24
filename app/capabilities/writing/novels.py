"""Writing novels seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    DuplicateSeriesError,
    DuplicateSeriesVolumeError,
    FieldRefusedError,
    NotFoundError,
    SeriesCanonConflictError,
    SeriesNotFoundError,
)
from app.capabilities.writing.metadata import (
    InvalidNovelUpdateError,
    duplicated_title,
    normalized_novel_updates,
)
from app.capabilities.writing.schemas import (
    ActivityNovel,
    ActivityPoint,
    ActivityRead,
    NovelRead,
    NovelUpdate,
    SeriesDeleteRequest,
    SeriesDetailRead,
    SeriesRead,
    SeriesUpdate,
    SeriesVolumeRead,
)
from app.kernel.canon import (
    CanonBlockedError,
    EffectiveCanonRepository,
    demote_blocked_detail,
)
from app.kernel.contracts.models import Chapter, Novel, Series, User
from app.kernel.db.sqlstate import UNIQUE_VIOLATION
from app.kernel.jobs.models import Job

MIN_ACTIVITY_DAYS = 1

MAX_ACTIVITY_DAYS = 365
"""The activity window's inclusive bounds. The route's query validation and
the service's own guard both read them, so a caller that bypasses the route
cannot hand the points loop an unbounded window (CWE-606)."""


class NovelShelfMixin(WritingServiceBase):
    async def create_novel(
        self,
        title: str,
        genre: str | None = None,
        blurb: str | None = None,
        target_words: int | None = None,
    ) -> Novel:
        """Commit a novel with optional genre, blurb and word target; return
        the created row.

        The new-book dialog's inheritance note is the row's truth: the four
        wizard settings — author typology, dramatic form, AI role and canon
        strictness — are copied from the atelier's answers on the user row,
        the explicit source the settings surface owns. ``_require_user()``
        already read it, and a create never writes it: the copy is a read of
        the source, so editing a book (the oldest or any other) leaves the
        atelier's answers where they are. A column without an answer stays
        without one; an unanswered atelier leaves all four NULL. The
        atelier's standard author name rides the same promise (W4 Task 19,
        D22 — the book-settings note „wird automatisch in neue Manuskripte
        eingesetzt"): the user row's ``author_name`` becomes the new book's
        author, the unset name stays unset — the email label is the chrome's
        rendering, never a guessed book author.

        Raise SetupRequiredError if setup has not created the owning user.
        """
        user = await self._require_user()
        # Fold an empty/whitespace genre to None at the create boundary, the
        # way PATCH does, so "no genre" is one value everywhere.
        genre = (genre or "").strip() or None
        novel = await self.novels.create(
            title,
            genre=genre,
            blurb=blurb,
            target_words=target_words,
            author=user.author_name,
            author_typology=user.author_typology,
            dramatic_form=user.dramatic_form,
            ai_role=user.ai_role,
            canon_strictness=user.canon_strictness,
        )
        await self.session.commit()
        return novel

    async def list_novels(self, *, include_archived: bool = False) -> Sequence[NovelRead]:
        """The shelf's rows, each carrying its derived counts and series.

        The counts arrive as one grouped query (never one per novel, the
        bodies never in Python) and the series titles as one scoped
        lookup; the rows are the response shape because only they can
        carry what the raw novel has no column for. Archived books stay
        out unless ``include_archived`` asks for them.
        """
        novels = await self.novels.list(include_archived=include_archived)
        counts = await self.novels.counts()
        titles = await self.novels.series_titles(novels)
        return [
            self._with_counts(novel, counts.get(novel.id, (0, 0)), titles.get(novel.id))
            for novel in novels
        ]

    async def get_novel(self, novel_id: UUID) -> NovelRead:
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        titles = await self.novels.series_titles([novel])
        return self._with_counts(
            novel,
            (await self.novels.counts(novel_id)).get(novel_id, (0, 0)),
            titles.get(novel.id),
        )

    def _with_counts(
        self, novel: Novel, counts: tuple[int, int], series_title: str | None = None
    ) -> NovelRead:
        """One novel row as the response shape, its derived facts filled in."""
        chapter_count, word_count = counts
        return NovelRead.model_validate(novel).model_copy(
            update={
                "chapter_count": chapter_count,
                "word_count": word_count,
                "series_title": series_title,
            }
        )

    async def update_novel(self, novel_id: UUID, changes: NovelUpdate) -> NovelRead:
        """Correct a novel's metadata fields: only the fields the body carries.

        The values are checked by ``metadata.normalized_novel_updates``, so a
        hand-written call cannot skip the contract: it normalizes only the
        carried fields and refuses an invalid one by name. The series link
        is checked here, where the database is: a carried ``series_id``
        must name a series the user owns, a carried ``series_volume``
        needs a series to belong to after the update, and leaving a
        series takes the volume number with it — the number belongs to
        the link, not the book.
        ``model_fields_set`` is what makes the update partial: a field the
        body does not carry is not a change, and a carried ``null`` is one —
        the cleared state. The write is one UPDATE through the repository's
        save, and ``updated_at`` rides it through the column's ``onupdate``,
        so an edit makes the export trace honestly stale; an empty body
        carries no field and writes nothing.

        Commit and return the novel, its derived facts filled the way the
        read paths fill them. Raise NotFoundError if it is absent or
        unowned, or InvalidNovelUpdateError for an invalid field, named.
        """
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        updates = normalized_novel_updates(changes)
        # Membership and voice-tier changes serialize with canon-reference
        # creation (HeyDeer H2): the novel row is locked FOR UPDATE before
        # the series-membership and unlink-blocker rechecks below, under
        # the one global order novel row(s) ascending, then canon row.
        # An overlay creation either committed before this lock (the
        # recount sees it and refuses the unlink) or waits for this
        # commit and answers against the book's new series — never the
        # stale-blocker unlink that commits past a landed overlay.
        if "series_id" in updates or "inherit_series_voice" in updates:
            locked = await EffectiveCanonRepository(self.session, self.user_id).locked_novel(
                novel_id
            )
            if locked is None:
                raise NotFoundError("novel not found")
            novel = locked
        if changes.series_id is not None and await self.series.get(changes.series_id) is None:
            raise InvalidNovelUpdateError("series_id")
        if changes.series_volume is not None:
            linked = updates.get("series_id", novel.series_id)
            if linked is None:
                raise InvalidNovelUpdateError("series_volume")
        # The unlink invariant (Contract 2.6 Task 2): leaving the old
        # series — clearing the link or moving to another — refuses with
        # the named 409 while this novel's overlays on the old series'
        # canon or its edges into that canon stand. Nothing is mutated:
        # the check runs before any write, and the kernel counts the
        # blockers (``app/kernel/canon.py``) so the refusal lists them.
        old_series_id = novel.series_id
        if old_series_id is not None and "series_id" in updates:
            carried = updates["series_id"]
            new_series_id = carried if isinstance(carried, UUID) else None
            if new_series_id != old_series_id:
                canon = EffectiveCanonRepository(self.session, self.user_id)
                blockers = await canon.novel_unlink_blockers(novel.id, old_series_id)
                if blockers:
                    raise SeriesCanonConflictError(
                        await canon.count_for_series(old_series_id),
                        blockers=blockers.to_dicts(),
                        message="novel still references series canon",
                    )
        if "series_id" in updates and updates["series_id"] is None:
            updates["series_volume"] = None
        # An empty body carries no field and must not advance updated_at:
        # save nothing, commit nothing, so "last written" stays where it was.
        if updates:
            try:
                novel = await self.novels.save(novel, updates)
                await self.session.commit()
            except IntegrityError as error:
                # The volume index's backstop (Contract 2.6, Decision 4):
                # a second book claiming a series' number is the named
                # 409, never a bare integrity failure. Only that index's
                # verdict maps — any other violation surfaces as itself.
                await self.session.rollback()
                constraint = getattr(error.orig, "constraint_name", None)
                if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION and (
                    constraint == "uq_novels_series_volume"
                    or "uq_novels_series_volume" in str(error)
                ):
                    raise DuplicateSeriesVolumeError from None
                raise
        titles = await self.novels.series_titles([novel])
        return self._with_counts(
            novel,
            (await self.novels.counts(novel_id)).get(novel_id, (0, 0)),
            titles.get(novel.id),
        )

    async def create_series(self, title: str) -> Series:
        """Commit a new series for this user: the name trimmed like a
        book's, a whitespace-only one refused by field (the schema carries
        the width), a name the user already carries refused as a duplicate
        (409) — the select resolves a book's link by title, so one atelier
        holds one series per name, case-insensitively. The check is the
        cheap answer and reads the same ``lower(title)`` rule the table's
        unique index enforces; the index is the last word, so only a create
        that raced another past the check reaches the insert's backstop —
        the same named refusal instead of a bare ``IntegrityError`` (#902).
        The book-settings link rides the novel PATCH's own series check.

        Raise SetupRequiredError if setup has not created the owning user.
        """
        await self._require_user()
        name = title.strip()
        if not name:
            raise FieldRefusedError(("title",), "a series needs a name")
        if await self.series.find_by_title(name) is not None:
            raise DuplicateSeriesError
        try:
            series = await self.series.create(name)
        except IntegrityError as error:
            # The failed flush aborts the transaction; the caller answers
            # 409, so roll back first and leave the session usable. Only the
            # unique violation is the duplicate verdict — a vanished user's
            # foreign key is not, and surfaces as itself.
            await self.session.rollback()
            if getattr(error.orig, "sqlstate", None) != UNIQUE_VIOLATION:
                raise
            raise DuplicateSeriesError from None
        await self.session.commit()
        return series

    async def list_series(self) -> Sequence[SeriesRead]:
        """The user's own series, alphabetical — the settings select's list,
        each row carrying its derived volume count (one grouped query)."""
        counts = await self.novels.series_volume_counts()
        rows = await self.series.list()
        canon_counts = await EffectiveCanonRepository(self.session, self.user_id).counts_for_series(
            [row.id for row in rows]
        )
        return [
            SeriesRead.model_validate(row).model_copy(
                update={
                    "volume_count": counts.get(row.id, 0),
                    "canon_count": canon_counts.get(row.id, 0),
                }
            )
            for row in rows
        ]

    async def _series_read(self, series: Series, volume_count: int) -> SeriesRead:
        """One series row as the response shape, its derived facts filled in:
        the real canon count through the kernel's canon repository."""
        canon_count = await EffectiveCanonRepository(self.session, self.user_id).count_for_series(
            series.id
        )
        return SeriesRead.model_validate(series).model_copy(
            update={"volume_count": volume_count, "canon_count": canon_count}
        )

    async def get_series(self, series_id: UUID) -> SeriesDetailRead:
        """One owned series with its volumes in number order (Contract 2.6
        Task 1): each volume carries its status, word count, target and
        blurb for the shelf-adjacent canvas. Raise SeriesNotFoundError
        for an absent or unowned series — another user's row reads as
        absent, never as an empty shell."""
        found = await self.series.get_with_volumes(series_id)
        if found is None:
            raise SeriesNotFoundError()
        series, volumes = found
        counts = await self.novels.counts()
        detail = SeriesDetailRead.model_validate(series).model_copy(
            update={
                "volume_count": len(volumes),
                "canon_count": await EffectiveCanonRepository(
                    self.session, self.user_id
                ).count_for_series(series_id),
                "volumes": [
                    SeriesVolumeRead(
                        id=volume.id,
                        title=volume.title,
                        series_volume=volume.series_volume,
                        status=volume.status,
                        word_count=counts.get(volume.id, (0, 0))[1],
                        target_words=volume.target_words,
                        blurb=volume.blurb,
                        inherit_series_voice=volume.inherit_series_voice,
                    )
                    for volume in volumes
                ],
            }
        )
        return detail

    async def update_series(self, series_id: UUID, payload: SeriesUpdate) -> SeriesRead:
        """Rename or describe an owned series: only the carried fields change.

        The title is trimmed like a book's and refused by field when
        nameless; renaming onto another series' name (case-insensitively)
        is the duplicate 409, while naming itself again in another case
        (echo -> Echo) stands — the conflict check skips the series'
        own row. A carried null description clears it. The table's
        unique index is the race backstop, mapped to the same 409.
        Raise SeriesNotFoundError for an absent or unowned series.
        """
        series = await self.series.get(series_id)
        if series is None:
            raise SeriesNotFoundError()
        title = series.title
        description = series.description
        provided = payload.model_fields_set
        if "title" in provided and payload.title is not None:
            trimmed = payload.title.strip()
            if not trimmed:
                raise FieldRefusedError(("title",), "a series needs a name")
            found = await self.series.find_by_title(trimmed)
            if found is not None and found.id != series_id:
                raise DuplicateSeriesError
            title = trimmed
        if "description" in provided:
            description = (payload.description or "").strip() or None
        if "title" in provided or "description" in provided:
            try:
                series = await self.series.update(series, title=title, description=description)
            except IntegrityError as error:
                await self.session.rollback()
                if getattr(error.orig, "sqlstate", None) != UNIQUE_VIOLATION:
                    raise
                raise DuplicateSeriesError from None
            await self.session.commit()
        return await self._series_read(series, await self.series.volume_count(series_id))

    async def delete_series(
        self, series_id: UUID, payload: SeriesDeleteRequest | None = None
    ) -> None:
        """Delete an owned series and ungroup its books in one transaction.

        The canon choice is explicit (Contract 2.6, Decision 3 = A): while
        the series owns canon, a bare delete refuses with the named 409
        carrying the real count; ``canon_action="demote"`` needs a target
        volume of this series (else the field refusal, 422) and refuses
        again with blockers while another volume's overlay or edge
        references the canon — the kernel helper refuses the same way and
        nothing is mutated or silently cleared; ``canon_action="delete"``
        takes the canon (overlays keep their content standalone). Only
        then do the books ungroup — one bulk UPDATE clearing link and
        number together — and the row go, all in this one transaction.
        Raise SeriesNotFoundError for an absent or unowned series.
        """
        series = await self.series.get(series_id)
        if series is None:
            raise SeriesNotFoundError()
        request = payload or SeriesDeleteRequest()
        canon = EffectiveCanonRepository(self.session, self.user_id)
        canon_count = await canon.count_for_series(series_id)
        canon_moved = 0
        if request.canon_action == "demote":
            target_id = request.demote_to_novel_id
            if target_id is None:
                raise FieldRefusedError(
                    ("demote_to_novel_id",),
                    "demoting series canon needs a volume of this series",
                )
            # Every member novel locked ascending before the target
            # recheck, the blocker recount and the kernel's canon locks
            # (HeyDeer H2 global order): the touch and unlink below ride
            # these rows, so an overlay creation on any member serializes
            # against the whole move instead of deadlocking on the touch.
            members = await self.novels.list_for_series(series_id)
            locked_novels: dict[UUID, Novel | None] = {}
            for member_id in sorted({member.id for member in members} | {target_id}):
                locked_novels[member_id] = await canon.locked_novel(member_id)
            target = locked_novels.get(target_id)
            if target is None or target.series_id != series_id:
                raise FieldRefusedError(
                    ("demote_to_novel_id",),
                    "demoting series canon needs a volume of this series",
                )
            blockers = await canon.series_canon_blockers(series_id, target.id)
            if blockers:
                raise SeriesCanonConflictError(
                    canon_count,
                    blockers=blockers.to_dicts(),
                    message=demote_blocked_detail(
                        [novel_id for novel_id, _count in blockers.pairs],
                        target.id,
                        fallback="series still owns canon",
                    ),
                )
            try:
                canon_moved = await canon.demote_all_series_canon(series_id, target.id)
            except CanonBlockedError as blocked:
                # A blocker landed between the check and the move: the
                # kernel refused and moved nothing; answer the same 409.
                await self.session.rollback()
                raise SeriesCanonConflictError(
                    canon_count,
                    blockers=blocked.blockers.to_dicts(),
                    message=demote_blocked_detail(
                        [novel_id for novel_id, _count in blocked.blockers.pairs],
                        target.id,
                        fallback="series still owns canon",
                    ),
                ) from None
        elif canon_count > 0:
            if request.canon_action != "delete":
                raise SeriesCanonConflictError(canon_count)
            # Member novels locked ascending before the canon delete
            # (HeyDeer H2 global order, as the demote branch above): the
            # touch and unlink below ride these rows.
            members = await self.novels.list_for_series(series_id)
            for member_id in sorted(member.id for member in members):
                await canon.locked_novel(member_id)
            canon_moved = await canon.delete_all_series_canon(series_id)
        if canon_moved:
            # The touch policy's bulk arm (Contract 2.6 Task 3): the canon
            # leaving every member's effective canon is a write to every
            # member book - the demote target included, first of all - so
            # each volume's updated_at advances inside this transaction
            # before the books ungroup below.
            members = await self.novels.list_for_series(series_id)
            for member in members:
                member.updated_at = datetime.now(UTC)
        await self.series.unlink_all_volumes(series_id)
        await self.series.delete(series)
        await self.session.commit()

    async def delete_novel(self, novel_id: UUID) -> None:
        """Delete a novel and its AI job rows in one transaction.

        Verify ownership first (an absent or foreign novel answers 404 with no
        side effects), capture its chapter ids, delete the user's ``jobs``
        rows whose payload names this novel or only one of its chapters, then
        delete the novel row. The novel-scoped foreign keys cascade the rest of
        the book — chapters, entities, suggestions, findings, runs, spans and
        the entities' relations — while documents survive as library rows.
        The anonymous usage totals carry no book link and stay intact.
        """
        owned = await self.session.scalar(
            select(Novel.id).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if owned is None:
            raise NotFoundError("novel not found")
        chapter_ids = list(
            (
                await self.session.scalars(
                    select(Chapter.id).where(
                        Chapter.novel_id == novel_id, Chapter.user_id == self.user_id
                    )
                )
            ).all()
        )
        job_arms = [Job.payload["novel_id"].as_string() == str(novel_id)]
        if chapter_ids:
            job_arms.append(
                Job.payload["chapter_id"].as_string().in_([str(cid) for cid in chapter_ids])
            )
        await self.session.execute(delete(Job).where(Job.user_id == self.user_id, or_(*job_arms)))
        result = await self.session.execute(
            delete(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if getattr(result, "rowcount", 0) == 0:
            await self.session.rollback()
            raise NotFoundError("novel not found")
        await self.session.commit()

    async def duplicate_novel(self, novel_id: UUID) -> NovelRead:
        """Copy a novel and all its chapters as one new book, in one transaction.

        The copy carries the book's own facts — genre, blurb, the export's
        front matter, the wizard's settings, status and the series link —
        under the name ``„<title> (Kopie)"``. The shelf's tracking starts
        fresh: no volume (the number belongs to the original's place in
        the series), no archive stamp (the copy is on the shelf) and no
        export trace (it has never been exported). The chapters ride with
        titles and positions as read, and each chapter's scenes with their
        prose, overline and in-story label; each scene's attached passages
        (the same chunks at the same attach positions) re-link onto the
        copied scenes; the new novel has no other
        writers yet, so the positions need no allocator's lock. Novel,
        chapters and scenes commit together or not at all.

        Return the copy with its derived facts, the read paths' shape.
        Raise SetupRequiredError if setup has not created the owning user,
        or NotFoundError for an absent or unowned novel.
        """
        await self._require_user()
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        chapters = await self.chapters.list_for_novel(novel_id)
        copy = await self.novels.duplicate(novel, duplicated_title(novel.title))
        copied_chapters = await self.chapters.copy_into(copy.id, chapters)
        # The prose rides the scenes now: each original chapter's scenes
        # copy into its own copy, positions and labels preserved.
        for original, copied in zip(chapters, copied_chapters, strict=True):
            scenes = await self.scenes.list_for_chapter(original.id)
            await self.scenes.copy_into(copied.id, scenes)
            # The scene passages ride the copy too: the same chunks at the
            # same attach positions, re-linked onto the copied scenes.
            # ``copy_into`` returns None, so the copied scenes are re-read
            # by chapter and matched to their originals by position —
            # unique per chapter, so the mapping is exact.
            copied_by_position = {
                scene.position: scene.id for scene in await self.scenes.list_for_chapter(copied.id)
            }
            for scene in scenes:
                for link in await self.passages.list_for_scene(scene.id):
                    await self.passages.create(
                        copied_by_position[scene.position], link.chunk_id, position=link.position
                    )
        await self.session.commit()
        titles = await self.novels.series_titles([copy])
        return self._with_counts(
            copy,
            (await self.novels.counts(copy.id)).get(copy.id, (0, 0)),
            titles.get(copy.id),
        )

    async def activity(self, days: int = 30) -> ActivityRead:
        """The atelier's activity across all the user's novels.

        ``points`` cover the requested window oldest-first, zero-days
        included; ``streak_days`` counts consecutive days with a nonzero
        net ending today — or yesterday, which keeps the streak alive
        until the day after tomorrow without writing; ``weekly_average``
        is the mean net words per day over ALL days of the window, one
        decimal; ``today_words`` is today's net. The day boundary is the
        server's UTC date, the clock every other timestamp here rides.

        The daily goal (W4 row 25) is the user's stored answer — the
        settings PATCH owns the write; an absent user row or a null
        column is the honest unset, never a book target standing in.
        The progress is derived here the way the streak and the average
        are: met when today's net reaches the goal, remaining what the
        day still owes (a negative day owes the removal too).
        ``novels`` breaks the window down per book from the same single
        read the totals derive from, titles joined in that read.
        """
        if not MIN_ACTIVITY_DAYS <= days <= MAX_ACTIVITY_DAYS:
            raise FieldRefusedError(
                ("days",),
                f"days must be between {MIN_ACTIVITY_DAYS} and {MAX_ACTIVITY_DAYS}",
            )
        today = datetime.now(UTC).date()
        by_novel = await self.daily_words.daily_by_novel(today)
        totals: dict[date, int] = {}
        for _title, day_words in by_novel.values():
            for day, words in day_words.items():
                totals[day] = totals.get(day, 0) + words
        start = today - timedelta(days=days - 1)
        window = [start + timedelta(days=offset) for offset in range(days)]
        points = [ActivityPoint(date=day, words=totals.get(day, 0)) for day in window]
        novels = [
            ActivityNovel(
                novel_id=novel_id,
                title=by_novel[novel_id][0],
                points=[
                    ActivityPoint(date=day, words=by_novel[novel_id][1].get(day, 0))
                    for day in window
                ],
            )
            for novel_id in sorted(by_novel)
            if any(day in by_novel[novel_id][1] for day in window)
        ]
        # The streak anchors on today when today has a nonzero net, else on
        # yesterday — a streak survives until the day after tomorrow without
        # writing — and walks back through consecutive nonzero days. A day
        # nets across novels first: +50 in one book and -50 in another is a
        # zero day, not two active ones. The walk is not bounded by the
        # window: a 40-day streak reads 40 on a 7-day window.
        anchor = today if totals.get(today, 0) != 0 else today - timedelta(days=1)
        streak = 0
        day = anchor
        while totals.get(day, 0) != 0:
            streak += 1
            day -= timedelta(days=1)
        # The average's basis is every day of the window, zero-days included:
        # the honest daily rate, rest days and all. The net is the numerator,
        # so a window that removed more than it wrote averages negative.
        today_words = totals.get(today, 0)
        user = await self.session.get(User, self.user_id)
        goal = user.daily_goal_words if user is not None else None
        return ActivityRead(
            points=points,
            streak_days=streak,
            weekly_average=round(sum(point.words for point in points) / days, 1),
            today_words=today_words,
            daily_goal_words=goal,
            goal_met=goal is not None and today_words >= goal,
            goal_remaining=max(0, goal - today_words) if goal is not None else 0,
            novels=novels,
        )
