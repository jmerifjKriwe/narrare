"""The InterviewService base: session-bound state and the mode/transcript
constants every mixin reads through, split out of interviews.py.
"""

from __future__ import annotations

from typing import Final
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.chat.repository import (
    AssistantSessionRepository,
    EntityRosterRepository,
    NovelRepository,
)

MODE_KNOWLEDGE_ENTITY: Final = "knowledge.entity"
"""The entity interview's mode; the vocabulary is checked at the request boundary."""


MODE_FREE_CHAT: Final = "chat.free"
"""The free conversation's mode: a novel-scoped chat with no entity or target."""


SESSION_MODES: Final = frozenset({MODE_KNOWLEDGE_ENTITY, MODE_FREE_CHAT})
"""Every mode the session list can be narrowed to; anything else is mode-unknown."""


MODEL_ACTS: Final[frozenset[str | None]] = frozenset(
    {None, "accept-suggestion", "no-idea", "fill-all"}
)
"""The acts that call the model: a plain turn and the three model answers."""


TRANSCRIPT_LIMIT: Final = 20
"""How many conversation turns the model sees, the writer's current one included."""


TRANSCRIPT_READ_LIMIT: Final = 10_000
"""The most turns the detail and the suggestion search read: far past any real
session, so nothing a writer can reach is hidden."""


class InterviewServiceBase:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id
        self.sessions = AssistantSessionRepository(session, user_id)
        self.roster = EntityRosterRepository(session, user_id)
        self.novels = NovelRepository(session, user_id)
