"""The WritingService base: session-bound state every mixin shares.

The repository attributes and the setup guard live here so each mixin module
reads as its own seam. `get_chapter` and `get_scene` are declared here and
implemented by the chapters and scenes mixins; the facade's MRO puts the
mixins first, so the stubs never answer.
"""

from collections.abc import Awaitable, Callable  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.writing.repository import (
    ChapterRepository,
    DailyWordsRepository,
    EntityRepository,
    NovelRepository,
    ProposalHunkRepository,
    ProposalRepository,
    SceneCommentRepository,
    ScenePassageRepository,
    SceneRepository,
    SceneVersionRepository,
    SeriesRepository,
)
from app.capabilities.writing.schemas import SceneRead  # noqa: TC001
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import Chapter, Scene, User
from app.kernel.interchange.report import ImportReport  # noqa: TC001  the hooks' annotations


class WritingServiceBase:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id
        self.novels = NovelRepository(session, user_id)
        self.chapters = ChapterRepository(session, user_id)
        self.scenes = SceneRepository(session, user_id)
        self.scene_versions = SceneVersionRepository(session, user_id)
        self.scene_comments = SceneCommentRepository(session, user_id)
        self.entities = EntityRepository(session, user_id)
        self.series = SeriesRepository(session, user_id)
        self.daily_words = DailyWordsRepository(session, user_id)
        self.passages = ScenePassageRepository(session, user_id)
        self.proposals = ProposalRepository(session, user_id)
        self.proposal_hunks = ProposalHunkRepository(session, user_id)

    async def _require_user(self) -> User:
        """Writes belong to a user that setup created; without one there is
        nothing to own the row, and the foreign key would say so at the worst
        possible time. The guard says it in the response instead. The row
        comes back for the callers that read the atelier's answers off it."""
        user = await self.session.get(User, self.user_id)
        if user is None:
            raise SetupRequiredError
        return user

    async def get_chapter(self, chapter_id: UUID, message: str = "chapter not found") -> Chapter:
        raise NotImplementedError

    async def get_scene(self, scene_id: UUID) -> Scene:
        raise NotImplementedError

    def _scene_with_words(self, scene: Scene, word_count: int) -> SceneRead:
        raise NotImplementedError

    async def _reresolve_scene(self, scene: Scene) -> None:
        raise NotImplementedError

    def _import_lifecycle_hooks(
        self,
    ) -> tuple[
        Callable[[AsyncSession, UUID, Chapter], Awaitable[None]],
        Callable[[AsyncSession, UUID, Chapter, ImportReport], Awaitable[None]],
    ]:
        """The comment anchor hooks around an import chapter replace
        (design 6.6), implemented by the scenes mixin like the getters
        above: handed to the kernel engine, which knows nothing of
        writing rows."""
        raise NotImplementedError
