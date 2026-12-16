"""Chat logic: retrieve the passages, build the prompt. The router streams."""

from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.chat.prompts import (
    CHAT_KEY,
    FREE_CHAT_KEY,
    RETRIEVAL_LIMIT,
    novel_variables,
    sources_block,
)
from app.capabilities.chat.repository import NovelRepository
from app.kernel.embeddings import (
    AiDisabled,
    EmbeddingProvider,
    active_generation,
    require_embedding_provider,
)
from app.kernel.prompts import render
from app.kernel.retrieval import Passage, PassageRepository


class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        user_id: UUID,
        embeddings: EmbeddingProvider | AiDisabled | None,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.embeddings = embeddings
        self.passages = PassageRepository(session, user_id)

    async def prepare(self, question: str, limit: int) -> tuple[str, list[Passage]]:
        """The prompt and the passages it cites.

        Read-only: chat writes nothing in the request path (D14). The returned
        passages are the sources the response carries. The prompt renders
        through the registry's effective chain — the user's global override,
        else the bundled template; chat has no novel scope. The sources ride
        pre-joined behind the kernel's marker (`sources_block`), and a render
        the chain refuses raises `PromptRenderError` — the router's error
        frame, never a silent bundled swap.
        """
        embeddings = require_embedding_provider(self.embeddings)
        # The pairing rule: the generation is read once, before the query
        # vector exists — the corpus searched is the one active when the
        # question was asked, whatever changed while it embedded.
        generation = await active_generation(self.session, self.user_id)
        [vector] = await embeddings.embed([question], role="query")
        passages = await self.passages.search(vector, limit, generation)
        prompt = await render(
            self.session,
            self.user_id,
            CHAT_KEY,
            {"question": question, "sources": sources_block(passages)},
        )
        return prompt, passages

    async def prepare_free(
        self,
        *,
        question: str,
        transcript: str,
        novel_id: UUID,
        novel_title: str,
        novel_genre: str,
    ) -> tuple[str, list[Passage]]:
        """The free prompt and the passages it cites, at the novel's scope.

        The pairing rule holds as in :meth:`prepare`: the generation is read
        once, before the query vector exists. The query is the turn's
        question — for a regenerate, the stored question it answers again —
        and retrieval rides the shared default limit. The render walks the
        effective chain at the novel's scope, so a novel override re-voices
        the free chat for that novel alone, and the series tier (Contract
        2.6) stands behind it while the novel inherits the series voice;
        a refused render raises
        `PromptRenderError` for the lane's prompt-refused frame.
        """
        embeddings = require_embedding_provider(self.embeddings)
        generation = await active_generation(self.session, self.user_id)
        [vector] = await embeddings.embed([question], role="query")
        passages = await self.passages.search(vector, RETRIEVAL_LIMIT, generation)
        voice = await NovelRepository(self.session, self.user_id).series_voice(novel_id)
        series_id = voice[0] if voice is not None and voice[1] else None
        prompt = await render(
            self.session,
            self.user_id,
            FREE_CHAT_KEY,
            {
                **novel_variables(novel_title, novel_genre),
                "question": question,
                "sources": sources_block(passages),
                "transcript": transcript,
            },
            novel_id=novel_id,
            series_id=series_id,
        )
        return prompt, passages
