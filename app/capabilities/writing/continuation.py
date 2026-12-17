"""Writing continuation seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

from typing import Literal
from uuid import UUID  # noqa: TC003

from sqlalchemy import select

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.prompts import PredecessorScene, render_continuation, scaffold_length
from app.kernel.canon import EffectiveCanonRepository, EffectiveEntity
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.context import allocate
from app.kernel.contracts.models import Chapter, Scene


class ContinuationMixin(WritingServiceBase):
    async def continuation_prompt(
        self,
        scene_id: UUID,
        *,
        context_window: int | None = None,
        max_output_tokens: int | None = None,
        model: str | None = None,
        prompt: str | None = None,
        source: str | None = None,
        render_novel_id: UUID | Literal["scene"] | None = "scene",
        series_id: UUID | None = None,
    ) -> str:
        """The prompt for a scene continuation, or NotFoundError if the scene is not ours.

        `allocate` runs before any gathering, so an impossible pair refuses
        before the database is touched. The three facts default to unset —
        the allocator's own not-yet-resolved fallbacks (D7); the router passes
        the resolved profile's values. The render walks the override chain at
        the scene's novel scope and can refuse by name (`PromptRenderError`)
        when an override's glue grows past the immediate slice. Read-only: the
        streamed answer comes back to the editor, whose autosave writes it.
        The request that streams has no side effect of its own (D14).

        An explicit `source` renders instead of the chain's pick (W8's live
        test): the editor draft under test is what reaches the provider,
        budgeted and refused exactly as a saved override would be.
        ``render_novel_id`` names the scope that source's includes resolve
        in: ``"scene"`` (the default) is the scene's own novel — the
        production continuation's chain — while ``None`` walks the user's
        global chain, the live test's global scope. Without it a global
        test would read the latest scene's novel override over the global
        template the editor shows. ``series_id`` (fix round 1) names the
        request's series context explicitly — the live test's scope — and
        wins over the scene novel's derivation; absent, the derivation
        stands (the novel's series while it inherits the series voice).

        The unit is the scene (W4 §5). The tail is the active scene's own prose;
        the predecessors are the book's earlier scenes in reading order walked
        backwards — the active chapter's earlier scenes (reverse position), then
        earlier chapters' scenes (chapter reverse, scenes reverse within each),
        nearest first, chapter titles as separators. The budgeting machinery is
        the chapter predecessors' own, refined onto scenes: each scene's tail is
        hard-cut to the slice's remaining room and a scene that does not fit
        stops the packing.

        The optional writer instruction (W4 D5) rides the same budgets: the
        schema bounds it (the chat question's 1-2000), the render charges its
        block to the immediate slice — the entity scan window shrinks by it,
        the tail shrinks by it, and a block the slice cannot hold refuses
        `BudgetImpossibleError` before any provider call. None is today's
        continuation, byte for byte.

        The scene's attached passages ride as research material: their
        texts load in attach order and pack whole-prefix within the fixed
        passage budget, financed from the recent-chapters slice first. An
        override that omits the passages section refuses by name
        (`PromptRenderError`) instead of dropping them silently.
        """
        budgets = allocate(
            context_window=context_window, max_output_tokens=max_output_tokens, model=model
        )
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel = await self.novels.get(chapter.novel_id)
        # Only the characters that survive into the rendered tail can name an
        # entity: the fixed scaffolding (header, Text-so-far, instruction) is
        # never part of the tail, so scanning it would rank entities that the
        # builder never renders and spend entity budget on them.
        scan_window = budgets.immediate_text - scaffold_length(
            novel.title if novel else "", chapter.title, prompt
        )
        tail = scene.body[-scan_window:] if scan_window > 0 else ""
        # The scan reads the projection: emphasis markers in the stored tail
        # never split a name the writer marked whole (`**Captain** Mira`).
        folded = project_text(tail, SCENE_PROFILE_ID).casefold()
        ranked: list[tuple[int, EffectiveEntity]] = []
        effective = await EffectiveCanonRepository(self.session, self.user_id).list_for_novel(
            chapter.novel_id
        )
        for item in effective:
            entity = item.entity
            positions = [
                index
                for index in (
                    folded.find(candidate.casefold())
                    for candidate in (entity.name, *entity.aliases)
                )
                if index >= 0
            ]
            if positions:
                ranked.append((min(positions), item))
        ranked.sort(key=lambda pair: (pair[0], pair[1].entity.name))
        predecessors = await self._continuation_predecessors(scene, chapter)
        passages = await self._scene_passage_texts(scene.id)
        # Earlier volumes' blurbs (Decision 5 = A): deterministic text only,
        # fetched only when the book is a numbered series volume.
        prior_volumes: list[tuple[int, str, str]] = []
        if novel is not None and novel.series_id is not None and novel.series_volume is not None:
            prior_volumes = await self.novels.prior_volume_blurbs(
                novel.series_id, novel.series_volume
            )
        scope: UUID | None = (
            chapter.novel_id if isinstance(render_novel_id, str) else render_novel_id
        )
        # The series prompt tier rides only a novel-scoped resolution
        # (Contract 2.6 Task 5): a volume that opted out of the series
        # voice resolves novel -> global exactly as before, and the
        # global live-test scope never reads a series row. An explicit
        # ``series_id`` (the live test's request scope, fix round 1) is
        # the caller's word and wins over the scene novel's derivation —
        # entry template and includes then resolve at the one scope the
        # request named, never at two.
        if series_id is not None:
            series_scope: UUID | None = series_id if scope is not None else None
        else:
            series_scope = (
                novel.series_id
                if novel is not None and scope is not None and novel.inherit_series_voice
                else None
            )
        return await render_continuation(
            self.session,
            self.user_id,
            scope,
            budgets=budgets,
            novel_title=novel.title if novel else "",
            chapter_title=chapter.title,
            body=scene.body,
            entities=[item for _, item in ranked],
            predecessors=predecessors,
            genre=novel.genre if novel else None,
            blurb=novel.blurb if novel else None,
            active_chapter_id=chapter.id,
            prompt=prompt,
            passages=passages,
            prior_volumes=prior_volumes,
            source=source,
            series_id=series_scope,
        )

    async def _scene_passage_texts(self, scene_id: UUID) -> list[str]:
        """One scene's attached passage texts, in attach order.

        The scoped join the dock reads: chunk texts only, the same order
        the list answers in. The caller has already proved the scene, so
        no second ownership read rides here; the packer downstream decides
        which leading texts fit the fixed passage budget.
        """
        rows = await self.passages.for_scene(scene_id)
        return [chunk.text for _, chunk, _ in rows]

    async def latest_scene(self, novel_id: UUID | None) -> Scene | None:
        """The user's most recently touched scene, or ``None`` when none exists.

        The live test's continuation edge (W8): production names the scene the
        editor has open, and this endpoint carries no scene — the freshest
        prose is the honest stand-in, scoped to one novel when the request
        names one. ``updated_at`` answers "touched": a rework of an early
        chapter outranks a newer but untouched one, the way the editor's
        cursor would. ``None`` is the assembly's no-context refusal, never a
        sample swap.
        """
        statement = select(Scene).where(Scene.user_id == self.user_id)
        if novel_id is not None:
            statement = statement.join(Chapter, Chapter.id == Scene.chapter_id).where(
                Chapter.novel_id == novel_id, Chapter.user_id == self.user_id
            )
        return await self.session.scalar(
            statement.order_by(Scene.updated_at.desc(), Scene.id.desc()).limit(1)
        )

    async def _continuation_predecessors(
        self, scene: Scene, chapter: Chapter
    ) -> list[PredecessorScene]:
        """The book's earlier scenes, nearest first — the continuation's context.

        One scoped read of the novel's scenes in book reading order (chapter
        position, then scene position) and one of its chapters: the active
        chapter's earlier scenes reverse, then earlier chapters reverse with
        each chapter's scenes reverse. The active scene itself is excluded
        (only positions before it), and so is everything after it in reading
        order — a continuation builds on what precedes the cursor, not on what
        follows. Each entry carries its chapter's id and title so the packer
        can separate chapters without repeating the active chapter's header.
        """
        chapters = await self.chapters.list_for_novel(chapter.novel_id)
        by_chapter: dict[UUID, list[Scene]] = {}
        for earlier_scene in await self.scenes.list_for_novel(chapter.novel_id):
            by_chapter.setdefault(earlier_scene.chapter_id, []).append(earlier_scene)
        predecessors: list[PredecessorScene] = []
        # The active chapter's earlier scenes: nearest first, no separator (they
        # share the header's chapter). by_chapter holds them in position order.
        for earlier_scene in reversed(by_chapter.get(chapter.id, [])):
            if earlier_scene.position < scene.position:
                predecessors.append(PredecessorScene(chapter.id, chapter.title, earlier_scene.body))
        # Earlier chapters, nearest chapter first; each chapter's scenes nearest
        # first beneath its title separator.
        for earlier_chapter in reversed(chapters):
            if earlier_chapter.position < chapter.position:
                for earlier_scene in reversed(by_chapter.get(earlier_chapter.id, [])):
                    predecessors.append(
                        PredecessorScene(
                            earlier_chapter.id, earlier_chapter.title, earlier_scene.body
                        )
                    )
        return predecessors
