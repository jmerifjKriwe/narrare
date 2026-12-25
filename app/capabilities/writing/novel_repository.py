"""Novel persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy import and_, delete, func, or_, select, update

from app.capabilities.writing.repository_helpers import apply_changes, word_count_expression
from app.kernel.contracts.models import Chapter, Novel, Scene, Series
from app.kernel.db.base import ScopedRepository
from app.kernel.jobs.models import Job


class NovelRepository(ScopedRepository[Novel]):
    model = Novel

    async def list(self, *, include_archived: bool = False) -> Sequence[Novel]:
        """The shelf's novels, newest first. Archived books stay out of
        the main grid unless ``include_archived`` asks for them — the
        archive view's one knob, default the shelf's own answer."""
        statement = self.query().order_by(Novel.created_at.desc())
        if not include_archived:
            statement = statement.where(Novel.archived_at.is_(None))
        result = await self.session.scalars(statement)
        return result.all()

    async def series_titles(self, novels: Sequence[Novel]) -> dict[UUID, str]:
        """The linked series' title per novel, one scoped query.

        Only the ids the novels actually carry are asked for, and the
        user predicate rides the series row too: a link can only name a
        series the update path already proved owned, and the read keeps
        that promise without trusting it. Novels without a link — or
        whose series is gone — have no entry; the caller reports None.
        """
        series_ids = {novel.series_id for novel in novels if novel.series_id is not None}
        if not series_ids:
            return {}
        rows = await self.session.execute(
            select(Series.id, Series.title).where(
                Series.user_id == self.user_id, Series.id.in_(series_ids)
            )
        )
        # ``.all()`` before ``dict``: the Result itself carries keys(), so
        # dict() would read it as a mapping and subscript it — the rows
        # are the pairs, not the result.
        titles = dict(rows.all())
        return {
            novel.id: titles[novel.series_id]
            for novel in novels
            if novel.series_id is not None and novel.series_id in titles
        }

    async def counts(self, novel_id: UUID | None = None) -> dict[UUID, tuple[int, int]]:
        """Chapter and word counts per novel, one grouped query.

        With ``novel_id``, aggregate that novel's chapters only — the
        single-row ask needs none of the shelf's other bodies. The words
        are the novel's SCENES now (W4 §5): a chapter is a grouping shell,
        its prose lives on its scenes, so the sum rides a left join from
        chapters to scenes — a chapter with no scenes still counts as a
        chapter and contributes zero words. Tokens are separated by the one
        whitespace class (``_WS``), counted by the one expression the
        activity's diff uses too — an empty (or whitespace-only) body is
        worth zero, which a bare split would count as its one empty token.
        The distinct chapter count keeps a chapter with several scenes from
        multiplying into several chapters. Novels with no chapters have no
        row here; the caller reports the zeros.
        """
        words = func.coalesce(func.sum(word_count_expression(Scene.body)), 0)
        statement = (
            select(Chapter.novel_id, func.count(func.distinct(Chapter.id)), words)
            .outerjoin(Scene, and_(Scene.chapter_id == Chapter.id, Scene.user_id == self.user_id))
            .where(Chapter.user_id == self.user_id)
            .group_by(Chapter.novel_id)
        )
        if novel_id is not None:
            statement = statement.where(Chapter.novel_id == novel_id)
        rows = await self.session.execute(statement)
        return {row_novel: (chapters, word_count) for row_novel, chapters, word_count in rows}

    async def get(self, novel_id: UUID) -> Novel | None:
        return await self.session.scalar(self.query().where(Novel.id == novel_id))

    async def list_for_series(self, series_id: UUID) -> Sequence[Novel]:
        """Every volume of one series, scoped, in volume order
        (unnumbered last by creation) - the bulk canon moves' member
        list: touching or unlinking rides the scoped repository, never
        a hand-written user comparison in the service."""
        result = await self.session.scalars(
            self.query()
            .where(Novel.series_id == series_id)
            .order_by(Novel.series_volume.asc().nulls_last(), Novel.created_at)
        )
        return result.all()

    async def save(self, novel: Novel, changes: dict[str, Any]) -> Novel:
        """Apply a metadata edit and flush; the commit is the caller's.

        The novel is its own root — no parent to mark written-in — so
        ``updated_at`` rides the row's UPDATE through the column's
        ``onupdate``, and an empty change set writes nothing at all.
        """
        apply_changes(novel, changes)
        await self.session.flush()
        return novel

    async def create(
        self,
        title: str,
        genre: str | None = None,
        blurb: str | None = None,
        *,
        author: str | None = None,
        language: str | None = None,
        target_words: int | None = None,
        author_typology: str | None = None,
        dramatic_form: str | None = None,
        ai_role: str | None = None,
        canon_strictness: int | None = None,
    ) -> Novel:
        """Flush a new novel for this user, leaving the commit to the caller.

        The wizard's four settings ride as given — the service copies them
        from the atelier's answers on the user row; absent, they stay NULL,
        the honest no-answer.
        """
        novel = Novel(
            user_id=self.user_id,
            title=title,
            genre=genre,
            blurb=blurb,
            author=author,
            language=language,
            target_words=target_words,
            author_typology=author_typology,
            dramatic_form=dramatic_form,
            ai_role=ai_role,
            canon_strictness=canon_strictness,
        )
        self.session.add(novel)
        await self.session.flush()
        return novel

    async def duplicate(self, source: Novel, title: str) -> Novel:
        """Flush a copy of the novel for this user, leaving the commit to the caller.

        The book's own facts ride along: genre, blurb, the export's front
        matter, the wizard's settings, status and the series link. The
        shelf's tracking starts fresh — no volume (the number belongs to
        the original's place in the series), no archive stamp (the copy
        is on the shelf) and no export trace (it has never been exported).
        The timestamps are the copy's own, from the columns' defaults.
        """
        novel = Novel(
            user_id=self.user_id,
            title=title,
            genre=source.genre,
            blurb=source.blurb,
            author=source.author,
            language=source.language,
            target_words=source.target_words,
            author_typology=source.author_typology,
            dramatic_form=source.dramatic_form,
            ai_role=source.ai_role,
            canon_strictness=source.canon_strictness,
            status=source.status,
            series_id=source.series_id,
            inherit_series_voice=source.inherit_series_voice,
        )
        self.session.add(novel)
        await self.session.flush()
        return novel

    async def delete(self, novel: Novel) -> None:
        """Mark the supplied novel for deletion; the caller commits the change.

        One DELETE of the one root row: the novel-scoped foreign keys cascade
        in the database (`ondelete="CASCADE"`), so the chapters, entities and
        their relations, suggestions and findings go with it — no manual
        child deletes, each of which would be a second statement the
        constraint already makes unnecessary.
        """
        await self.session.delete(novel)

    async def lock_for_delete(self, novel_id: UUID) -> Novel | None:
        """Lock the owned novel FOR UPDATE, refreshed under the lock.

        The first lock of deletion: it waits for every active handler's
        foreign-key KEY SHARE lock on the row to commit before the job rows
        are touched, so a handler reporting progress can never meet a delete
        that already holds its job row. A foreign or absent novel answers
        None without touching anything.
        """
        return await self.session.scalar(
            self.query()
            .where(Novel.id == novel_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def chapter_ids(self, novel_id: UUID) -> list[UUID]:
        """The owned novel's chapter ids, for legacy chapter-only job payloads."""
        result = await self.session.scalars(
            select(Chapter.id).where(Chapter.novel_id == novel_id, Chapter.user_id == self.user_id)
        )
        return list(result.all())

    async def delete_jobs_for_novel(self, novel_id: UUID, chapter_ids: list[UUID]) -> None:
        """Delete the owner's job rows naming this novel or its chapters."""
        job_arms = [Job.payload["novel_id"].as_string() == str(novel_id)]
        if chapter_ids:
            job_arms.append(
                Job.payload["chapter_id"].as_string().in_([str(cid) for cid in chapter_ids])
            )
        await self.session.execute(delete(Job).where(Job.user_id == self.user_id, or_(*job_arms)))

    async def delete_by_id(self, novel_id: UUID) -> bool:
        """Delete the owned novel row by id; False when no row matched."""
        result = await self.session.execute(
            delete(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        return getattr(result, "rowcount", 0) != 0

    async def touch_exported(self, novel_id: UUID) -> None:
        """Stamp the novel's export trace; the caller commits the write.

        The export path's own timestamp writer, `touch_novel`'s shape for a
        different rule: only a successful export ever sets the column. One
        Core UPDATE naming both timestamps — the self-assignment is what
        keeps ``updated_at`` where it was (``renumber``'s idiom): an ORM
        flush that left the column unset would fire its ``onupdate`` and
        record the backup as the book's last write, and a later edit would
        no longer read as change against the backup the stamp names.
        """
        await self.session.execute(
            update(Novel)
            .where(Novel.id == novel_id, Novel.user_id == self.user_id)
            .values(last_exported_at=datetime.now(UTC), updated_at=Novel.updated_at)
        )

    async def series_volume_counts(self) -> dict[UUID, int]:
        """How many books each linked series groups, one grouped query
        over this user's novels — the shelf list's derived fact, never
        one count per series row."""
        rows = await self.session.execute(
            select(Novel.series_id, func.count())
            .where(Novel.user_id == self.user_id, Novel.series_id.is_not(None))
            .group_by(Novel.series_id)
        )
        return {series_id: int(count) for series_id, count in rows.all() if series_id is not None}

    async def prior_volume_blurbs(
        self, series_id: UUID, before_volume: int
    ) -> list[tuple[int, str, str]]:
        """Earlier volumes' blurbs for the continuation's prior-volumes block.

        One scoped query (Contract 2.6 Task 4, Decision 5 = A): this user's
        novels in ``series_id`` numbered strictly before ``before_volume``
        with a non-empty blurb, newest volume first — the order the packer
        spends its capped slice in. Later volumes never ride: a continuation
        builds on what precedes the book, not on what follows it. Returns
        ``(series_volume, title, blurb)`` triples.
        """
        rows = (
            await self.session.scalars(
                self.query()
                .where(
                    Novel.series_id == series_id,
                    Novel.series_volume.is_not(None),
                    Novel.series_volume < before_volume,
                    Novel.blurb.is_not(None),
                    Novel.blurb != "",
                )
                .order_by(Novel.series_volume.desc())
            )
        ).all()
        return [
            (novel.series_volume, novel.title, novel.blurb)
            for novel in rows
            if novel.series_volume is not None and novel.blurb and novel.blurb.strip()
        ]
