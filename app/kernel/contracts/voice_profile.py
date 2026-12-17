"""The shared voice-profile shape (contract 2.3): one row per speaker.

One kernel table serves an author subject and a character subject. The
linguistic core is identical for both; the subject extensions never
cross (want/need/lie are character-only, the narrative block is
author-only) and validate_subject_fields is the one kernel rule both
capability services call. Provenance rides every row from day one:
origin records who stated the row, shape_version is the row-shape id
(never a run's schema fingerprint), and the prompt / evidence / run
columns stay nullable until a Phase 3 derivation writes them
(spec 5.4, D5).

The author partial unique indexes carry their subject_kind predicate
verbatim: character rows copy novel_id from their entity, so an
unscoped author index would forbid the second character profile in a
novel (review B1).
"""

from collections.abc import Iterable, Sequence  # noqa: TC003
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    any_,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import ScopedRepository, UserOwned

VOICE_PROFILE_SHAPE_VERSION = "voice-profile/1"
"""The row-shape id every row carries from its first version (rule 7)."""

SUBJECT_KINDS = ("author", "character")
"""The closed subject vocabulary, as a check constraint below."""

CORE_FIELDS = (
    "diction",
    "syntax_habits",
    "rhythm_cadence",
    "speech_habits",
    "address_forms",
    "catchphrases",
    "taboo_words",
    "example_lines",
)
"""The shared linguistic core, identical for both subjects (spec 5.1)."""

LIST_FIELDS = ("catchphrases", "taboo_words", "example_lines")
"""The core fields stored as JSONB string lists, edited one entry per line."""

CHARACTER_FIELDS = ("want", "need", "lie")
"""The psychological block: character subjects only (spec 5.2, D4)."""

AUTHOR_FIELDS = ("narrative_person", "tense", "pov_habits", "narrator_distance")
"""The narrative extension: author subjects only (spec 5.2, D7)."""


def validate_subject_fields(subject_kind: str, fields: Iterable[str]) -> None:
    """Refuse fields the subject may not carry, with the field named.

    The one enforcement both services share: a character row never takes
    the narrative block and an author row never takes the psychological
    block (spec 5.2, risk R3). HTTP-agnostic: services map the ValueError
    to their own refusal (knowledge answers 400).
    """
    if subject_kind == "character":
        allowed = set(CORE_FIELDS) | set(CHARACTER_FIELDS)
    elif subject_kind == "author":
        allowed = set(CORE_FIELDS) | set(AUTHOR_FIELDS)
    else:
        raise ValueError(f"unknown voice profile subject kind: {subject_kind!r}")
    refused = sorted(set(fields) - allowed)
    if refused:
        raise ValueError(
            f"field(s) {', '.join(refused)} are not allowed on a {subject_kind} voice profile"
        )


def apply_voice_changes(row: VoiceProfile, provided: Iterable[str], changes: Any) -> None:
    """Carry the PATCH body's fields onto the row: the one apply loop.

    Blank text clears to NULL; carried text is trimmed; list fields
    normalise (trim, drop blanks, dedupe keep-first). Only ``provided``
    carries — the caller's ``model_fields_set`` decides what the body
    named, so an absent field keeps the stored value while a carried
    blank clears it. Both capability seams call this loop (character
    in knowledge, author in settings); ``origin`` stays the caller's
    stamp, set after the carry.
    """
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


def normalize_voice_list(values: Sequence[str] | None) -> list[str]:
    """Trim each entry, drop blanks, drop duplicates keeping the first."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for value in values or []:
        entry = value.strip()
        if entry == "" or entry in seen:
            continue
        seen.add(entry)
        cleaned.append(entry)
    return cleaned


class VoiceProfile(UserOwned):
    """One speaker's voice: an author's (global or per novel) or a character's.

    entity_id hangs the character row off its entity; novel_id follows
    the entity's current novel and is NULL for series canon. For authors,
    NULL is the user-wide default tier. Edits are in-place (D6).
    """

    __tablename__ = "voice_profiles"
    __table_args__ = (
        CheckConstraint(
            "subject_kind IN ('author', 'character')",
            name="subject_kind",
        ),
        # Character rows hang off an entity; author rows never do — the
        # pair is decided here so neither subject can smuggle the other
        # subject's scope into the row (fix round, reviewer ruling).
        CheckConstraint(
            "(subject_kind = 'character') = (entity_id IS NOT NULL)",
            name="subject_entity_pair",
        ),
        UniqueConstraint("entity_id", name="uq_voice_profiles_one_per_entity"),
        Index(
            "uq_voice_profiles_one_author_per_novel",
            "user_id",
            "novel_id",
            unique=True,
            postgresql_where=text("subject_kind = 'author' AND novel_id IS NOT NULL"),
        ),
        Index(
            "uq_voice_profiles_one_author_default",
            "user_id",
            unique=True,
            postgresql_where=text("subject_kind = 'author' AND novel_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    subject_kind: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("entities.id", ondelete="CASCADE"), nullable=True
    )
    novel_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("novels.id", ondelete="CASCADE"), nullable=True, index=True
    )
    diction: Mapped[str | None] = mapped_column(Text)
    syntax_habits: Mapped[str | None] = mapped_column(Text)
    rhythm_cadence: Mapped[str | None] = mapped_column(Text)
    speech_habits: Mapped[str | None] = mapped_column(Text)
    address_forms: Mapped[str | None] = mapped_column(Text)
    catchphrases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    taboo_words: Mapped[list[str]] = mapped_column(JSONB, default=list)
    example_lines: Mapped[list[str]] = mapped_column(JSONB, default=list)
    want: Mapped[str | None] = mapped_column(Text)
    need: Mapped[str | None] = mapped_column(Text)
    lie: Mapped[str | None] = mapped_column(Text)
    narrative_person: Mapped[str | None] = mapped_column(Text)
    tense: Mapped[str | None] = mapped_column(Text)
    pov_habits: Mapped[str | None] = mapped_column(Text)
    narrator_distance: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(32), default="user")
    prompt_key: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(80))
    shape_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default=VOICE_PROFILE_SHAPE_VERSION
    )
    evidence_span_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # A run reference without a foreign key: the generic run of contract
    # 2.1 does not exist yet (AnalysisRun.job_id is the precedent).
    analysis_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class VoiceProfileRepository(ScopedRepository[VoiceProfile]):
    """Voice profiles through the narrowed base: every read is user-scoped.

    The commit always stays with the caller, as everywhere.
    """

    model = VoiceProfile

    async def by_entity(self, entity_id: UUID) -> VoiceProfile | None:
        """The character row for one entity, scoped to this user."""
        return await self.session.scalar(
            self.query().where(
                VoiceProfile.subject_kind == "character",
                VoiceProfile.entity_id == entity_id,
            )
        )

    async def move_character_profiles(
        self, entity_ids: Sequence[UUID], novel_id: UUID | None
    ) -> None:
        """Move existing profiles under their entities' locks in the caller's transaction.

        A move changes scope only; the speaker's voice and its timestamps stay intact.
        """
        if not entity_ids:
            return
        await self.session.execute(
            update(VoiceProfile)
            .where(
                self.owned(),
                VoiceProfile.subject_kind == "character",
                VoiceProfile.entity_id == any_(list(entity_ids)),  # pyright: ignore[reportArgumentType]  # sequence binds as one array
            )
            .values(novel_id=novel_id, updated_at=VoiceProfile.updated_at)
        )

    async def by_author_scope(self, novel_id: UUID | None) -> VoiceProfile | None:
        """The author row for one scope: a novel's override, or the global tier."""
        statement = self.query().where(VoiceProfile.subject_kind == "author")
        if novel_id is None:
            statement = statement.where(VoiceProfile.novel_id.is_(None))
        else:
            statement = statement.where(VoiceProfile.novel_id == novel_id)
        return await self.session.scalar(statement)
