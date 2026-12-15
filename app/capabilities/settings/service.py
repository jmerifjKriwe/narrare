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

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.voice_errors import (
    AuthorVoiceProfileNotFoundError,
    InvalidAuthorVoiceProfileError,
)
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import Novel, User
from app.kernel.contracts.voice_profile import (
    AUTHOR_FIELDS,
    CORE_FIELDS,
    LIST_FIELDS,
    VOICE_PROFILE_SHAPE_VERSION,
    VoiceProfile,
    VoiceProfileRepository,
    normalize_voice_list,
    validate_subject_fields,
)
from app.kernel.updates.constants import UPDATE_CHECK_INTERVAL_DEFAULT

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import AuthorVoiceProfileUpdate, SettingsUpdate

# The author row's editable fields: the shared core plus the narrative
# extension. The first per-book write seeds exactly these from the
# user-wide default (copy-on-first-write, F2).
EDITABLE_FIELDS = (*CORE_FIELDS, *AUTHOR_FIELDS)


class SettingsService:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id
        # The author subject rides the kernel voice-profile repository
        # (contract 2.3 D1): settings owns no repository of its own, and
        # every read through it is narrowed to this user (rule 4).
        self.voice_profiles = VoiceProfileRepository(session, user_id)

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

    async def _owned_novel(self, novel_id: UUID) -> Novel:
        """The novel or the seam's 404: an absent or another user's book is
        one answer (rule 4) — a foreign scope is never resolved or written."""
        novel = await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if novel is None:
            raise AuthorVoiceProfileNotFoundError("novel not found")
        return novel

    async def read_author_voice_profile(self, novel_id: UUID | None) -> VoiceProfile:
        """The resolved author row for a scope (spec A1): the novel's own
        override row wins, else the user-wide default row, else the 404 the
        UI renders blank (G5). A named novel must be the user's — an absent
        or foreign novel answers the same 404, before any resolution."""
        if novel_id is not None:
            await self._owned_novel(novel_id)
            row = await self.voice_profiles.by_author_scope(novel_id)
            if row is not None:
                return row
        row = await self.voice_profiles.by_author_scope(None)
        if row is None:
            raise AuthorVoiceProfileNotFoundError("voice profile not found")
        return row

    async def write_author_voice_profile(
        self, novel_id: UUID | None, changes: AuthorVoiceProfileUpdate
    ) -> VoiceProfile:
        """Create or update the author row at the addressed scope only.

        Absent novel_id is the user-wide default; a novel_id addresses that
        book's override row and never moves between rows. The first write
        at a novel scope with no override row yet seeds the new row's
        editable fields from the user-wide default (copy-on-first-write),
        so a sparse per-book PATCH inherits instead of blanking; carried
        fields then apply over the seed, an explicit null/blank clearing
        at this scope. entity_id stays
        NULL (the kernel CHECK), origin records "user" on every user PATCH,
        and meta is read-only — the update schema carries editable fields
        only, so a meta fact in the body changes nothing. List fields
        normalise (trim, drop blanks, dedupe keep-first) and blank text
        clears to NULL, exactly like the character seam. The psychological
        block is refused through the kernel validate_subject_fields rule
        (400). Commit and return the row.
        """
        user = await self.session.get(User, self.user_id)
        if user is None:
            raise SetupRequiredError
        if novel_id is not None:
            await self._owned_novel(novel_id)
        provided = changes.model_fields_set
        try:
            validate_subject_fields("author", provided)
        except ValueError as error:
            raise InvalidAuthorVoiceProfileError(str(error)) from None
        row = await self.voice_profiles.by_author_scope(novel_id)
        if row is None:
            candidate = VoiceProfile(
                user_id=self.user_id,
                subject_kind="author",
                entity_id=None,
                novel_id=novel_id,
                origin="user",
                shape_version=VOICE_PROFILE_SHAPE_VERSION,
            )
            if novel_id is not None:
                # Copy-on-first-write (F2): the first sparse per-book PATCH
                # seeds the new override row from the user-wide default, so
                # a diction-only book edit never blanks the inherited
                # tense/catchphrases/siblings. Carried fields apply below
                # and win — a carried explicit null/blank still clears at
                # this scope. Row-wholesale resolution is unchanged: once
                # this row exists it is the novel's row, whole.
                default_row = await self.voice_profiles.by_author_scope(None)
                if default_row is not None:
                    for field in EDITABLE_FIELDS:
                        value = getattr(default_row, field)
                        setattr(
                            candidate, field, list(value or []) if field in LIST_FIELDS else value
                        )
            self.session.add(candidate)
            try:
                async with self.session.begin_nested():
                    await self.session.flush()
            except IntegrityError:
                # A concurrent first PATCH created the scope's row between
                # the read above and this insert (the author partial
                # uniques): roll the failed flush back, and the winner —
                # committed, hence visible to the re-read — takes the
                # update below instead of a 500. The character seam's
                # recovery, on the author scope.
                await self.session.rollback()
                row = await self.voice_profiles.by_author_scope(novel_id)
                if row is None:
                    raise
            else:
                row = candidate
        for field in provided:
            value = getattr(changes, field)
            if field in LIST_FIELDS:
                setattr(row, field, normalize_voice_list(value))
            elif value is None or (isinstance(value, str) and value.strip() == ""):
                setattr(row, field, None)
            elif isinstance(value, str):
                setattr(row, field, value.strip())
            else:
                setattr(row, field, value)
        row.origin = "user"
        await self.session.commit()
        return row
