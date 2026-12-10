"""Reading and writing the user's settings.

The row is the record. A browser store would keep the choice on one device and
lose it on the next, so the language lives on the user and the browser only
speaks when nobody chose. The profile's answers (W4) ride the same row: the
author name and the atelier's daily goal are the user's, not a device's. The
atelier's four wizard defaults (#905) are the same user scope: they are the
explicit source a new book inherits from.
"""

from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import User
from app.kernel.updates.constants import UPDATE_CHECK_INTERVAL_DEFAULT

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import SettingsUpdate


class SettingsService:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id

    async def read(self) -> User | None:
        # No row yet: an uninstalled instance has no preferences, and a read
        # must not create one (D14).
        return await self.session.get(User, self.user_id)

    async def write(self, update: SettingsUpdate) -> User:
        """The preference fields as one write, in one transaction.

        Every field is partial, the novel update's rule: ``model_fields_set``
        tells a carried ``null`` (the cleared state) from an absent field (no
        change — the AI switch carries the flag alone, keeping a language
        choice another tab made). The atelier's four wizard defaults follow
        the same rule, and the AI switch too: absent keeps, a carried boolean
        sets — a carried ``null`` is refused by the schema, never stored. What
        the body carries lands together or not at all; a body that names no
        field is the schema's refusal. The theme keeps its own door
        (``write_theme``), and the write touches only the row of the user this
        service was built for.
        """
        user = await self.session.get(User, self.user_id)
        if user is None:
            raise SetupRequiredError
        if "locale" in update.model_fields_set:
            user.locale = update.locale
        if "author_name" in update.model_fields_set:
            user.author_name = update.author_name
        if "daily_goal_words" in update.model_fields_set:
            user.daily_goal_words = update.daily_goal_words
        if "update_check_interval_days" in update.model_fields_set:
            # A carried null is the user's "no opinion": the column's product
            # default answers, the same value a fresh row carries.
            user.update_check_interval_days = (
                update.update_check_interval_days
                if update.update_check_interval_days is not None
                else UPDATE_CHECK_INTERVAL_DEFAULT
            )
        # The atelier's four wizard defaults (#905), the same partial rule: an
        # absent field keeps the stored answer, a carried null clears it.
        if "author_typology" in update.model_fields_set:
            user.author_typology = update.author_typology
        if "dramatic_form" in update.model_fields_set:
            user.dramatic_form = update.dramatic_form
        if "ai_role" in update.model_fields_set:
            user.ai_role = update.ai_role
        if "canon_strictness" in update.model_fields_set:
            user.canon_strictness = update.canon_strictness
        # The AI switch (PR 3a), the same partial rule minus the null: the
        # schema refuses a carried ``null`` (a switch has no third state), so
        # a carried value is always a bool here.
        if "ai_disabled" in update.model_fields_set:
            assert update.ai_disabled is not None  # the schema refuses the carried null
            user.ai_disabled = update.ai_disabled
        await self.session.commit()
        return user

    async def write_theme(self, theme: str | None) -> str | None:
        user = await self.session.get(User, self.user_id)
        if user is None:
            raise SetupRequiredError
        user.theme = theme
        await self.session.commit()
        return user.theme
