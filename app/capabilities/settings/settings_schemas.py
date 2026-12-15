"""Settings-core payloads, split out of schemas.py: the settings read
and update bodies, theme, and the shared error-read bodies. schemas.py
re-exports them, so existing import paths stand.
"""

from datetime import datetime  # noqa: TC003
from typing import Any, Literal, Self
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.generated.locales import LOCALES
from app.kernel.contracts.models import (
    AI_ROLES,
    AUTHOR_TYPOLOGIES,
    CANON_STRICTNESS_MAX,
    CANON_STRICTNESS_MIN,
    DRAMATIC_FORM_MAX_LENGTH,
    WORD_GOAL_MAX,
    WORD_GOAL_MIN,
)
from app.kernel.language_tag import LANGUAGE_TAG_MAX_LENGTH
from app.kernel.updates.constants import (
    UPDATE_CHECK_INTERVAL_DEFAULT,
    UPDATE_CHECK_INTERVAL_MAX,
    UPDATE_CHECK_INTERVAL_MIN,
)

THEMES: tuple[str, ...] = ("light", "dark")


class SettingsRead(BaseModel):
    locale: str | None
    theme: str | None
    # The profile's answers (W4 D9/D22, D8): the user block's label and the
    # atelier's daily goal. None is the honest unset — the email label and
    # no goal — never a guessed value.
    author_name: str | None
    daily_goal_words: int | None
    # The update check's interval (design 2026-11-24): the user's answer, seven
    # days by default. None only when the instance is uninstalled — an installed
    # row always carries the product default.
    update_check_interval_days: int | None
    # The row's own email (W4 Task 10): the user block's fallback label when
    # no author name is stored. Read-only — the preference write carries no
    # email; the local instance's row may hold none, and None is the honest
    # answer then.
    email: str | None
    # The atelier's four wizard defaults (#905): user scope, the explicit
    # source a new book inherits from. None is the honest unset — an
    # unanswered atelier does not lie, and the new-book dialog falls back to
    # its own neutral. The read is straight off the row, never a default.
    author_typology: str | None
    dramatic_form: str | None
    ai_role: str | None
    canon_strictness: int | None
    # The user's own AI switch (PR 3a): True while the user has switched AI
    # off, False while AI may answer. None only when the instance is
    # uninstalled — an installed row always carries the switch's answer
    # (the server default False), the same D14 shape the update interval
    # reads with.
    ai_disabled: bool | None


class SettingsErrorRead(BaseModel):
    """The settings write's refusal body: ``HTTPException`` nests its
    sentence under ``detail`` — the pre-setup 409 is this shape, never a
    bare string or a field list."""

    detail: str


class SettingsValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    embedding probe's documented 422 union covers both bodies the route
    answers with (the prompts capability's ``ValidationItem`` pattern). The
    framework adds ``input`` (and ``ctx`` for value errors) to its items."""

    loc: list[str | int]
    msg: str
    type: str
    input: Any = None
    ctx: dict[str, Any] | None = None


class SettingsValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the probe's union."""

    detail: list[SettingsValidationItem]


class JobLaneBusyDetail(BaseModel):
    """The download lane's refusal facts: the code and the running job —
    the coded detail the surfaces localize (the knowledge capability's
    own copy declares the re-embed door's same shape)."""

    code: Literal["job-lane-busy"]
    job_id: UUID


class JobLaneBusyBody(BaseModel):
    """The download lane's wire body: the facts nested under ``detail``,
    as every ``HTTPException`` body is."""

    detail: JobLaneBusyDetail


class KeyUnavailableDetail(BaseModel):
    """The lost-key facts: the code and the sentence naming the row
    whose key its tier cannot produce."""

    code: Literal["key-unavailable"]
    detail: str


class KeyUnavailableBody(BaseModel):
    """The lost-key wire body: the facts nested under ``detail``, as
    every ``HTTPException`` body is."""

    detail: KeyUnavailableDetail


class SettingsUpdate(BaseModel):
    # Partial like every sibling field: an absent locale keeps the stored
    # answer — the AI switch carries the flag alone, so another tab's language
    # write is never reverted — while a carried ``null`` hands the choice back
    # to the browser. ``{}`` names no field at all and is a client bug, not a
    # silent no-op: the validator below refuses it. The width is the column's
    # own (String(LANGUAGE_TAG_MAX_LENGTH)) — the registry's longest code.
    locale: str | None = Field(default=None, max_length=LANGUAGE_TAG_MAX_LENGTH)
    # The profile fields (W4) are present-and-nullable through
    # ``model_fields_set``, the novel update's rule: an absent field keeps the
    # stored answer — the language switchers carry the locale alone — while a
    # carried ``null`` clears it, the author name back to the email label and
    # the daily goal back to no goal. Absent and null are different answers.
    author_name: str | None = None
    # A goal counts from one; the ceiling is the Integer column's own
    # (WORD_GOAL_MAX), a 422 here rather than an overflow at the write.
    daily_goal_words: int | None = Field(default=None, ge=WORD_GOAL_MIN, le=WORD_GOAL_MAX)
    # The update check's interval, partial like the profile fields: absent keeps
    # the stored answer, a carried ``None`` resets to the kernel's product
    # default. The bounds are the kernel constants' own.
    update_check_interval_days: int | None = Field(
        default=None,
        ge=UPDATE_CHECK_INTERVAL_MIN,
        le=UPDATE_CHECK_INTERVAL_MAX,
        # A carried null resets to this value. The key is deliberately not
        # OpenAPI's ``default``: the field's default is ``None`` ("absent, no
        # change"), while this names the value a carried null writes.
        # ``UpdatesSection.contract.test.ts`` is the consumer.
        json_schema_extra={"x-narrare-null-reset": UPDATE_CHECK_INTERVAL_DEFAULT},
    )
    # The atelier's four wizard defaults (#905), partial like the profile
    # fields: an absent field keeps the stored answer, a carried ``null``
    # clears it back to the honest unset. The vocabularies and bounds are the
    # kernel contract's shared constants — the same home setup's request and
    # writing's novel update validate against. ``dramatic_form`` stays a free
    # string until the template wave pins its vocabulary; its width is the
    # column's own.
    author_typology: str | None = None
    dramatic_form: str | None = Field(default=None, max_length=DRAMATIC_FORM_MAX_LENGTH)
    ai_role: str | None = None
    canon_strictness: int | None = Field(
        default=None, ge=CANON_STRICTNESS_MIN, le=CANON_STRICTNESS_MAX
    )
    # The user's own AI switch (PR 3a), partial like the profile fields: an
    # absent field keeps the stored answer, a carried ``true`` or ``false``
    # sets it. A carried ``null`` is refused (the validator below) — the
    # flag is a boolean, and a switch has no third state to clear into;
    # ``false`` is the honest off.
    ai_disabled: bool | None = None

    @field_validator("ai_disabled")
    @classmethod
    def _a_carried_null_is_no_answer(cls, value: bool | None) -> bool | None:
        # The switch is a boolean, carried or absent. ``locale`` is nullable
        # because "no opinion" hands the choice to the browser; the AI switch
        # has no such third state — a carried ``null`` would silently read as
        # "keep", and the carried-null rule says refuse, never guess.
        if value is None:
            raise ValueError("ai_disabled is a boolean: carry true or false, or omit the field")
        return value

    @field_validator("locale")
    @classmethod
    def _carried_by_the_catalog(cls, value: str | None) -> str | None:
        # The registry's entries are the list of languages; a code outside it
        # would render an untranslated page and hide the mistake.
        if value is not None and value not in LOCALES:
            known = ", ".join(LOCALES)
            raise ValueError(f"unknown locale {value!r}; the catalog carries {known}")
        return value

    @field_validator("author_name")
    @classmethod
    def _trimmed_and_bounded(cls, value: str | None) -> str | None:
        # The user block's label, trimmed like the novel's author:
        # whitespace-only is the honest unset (the email label answers),
        # and the width is the column's own (String(200)).
        name = (value or "").strip() or None
        if name is not None and len(name) > 200:
            raise ValueError("author_name is at most 200 characters")
        return name

    @field_validator("dramatic_form", mode="before")
    @classmethod
    def _blank_dramatic_form_is_unset(cls, value: str | None) -> str | None:
        # The column keeps dramatic_form a free string, but a blank answer is
        # the honest unset, never a phantom option in the select: "" and
        # whitespace-only fold to the carried null before the width check runs.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("author_typology")
    @classmethod
    def _typology_is_in_the_vocabulary(cls, value: str | None) -> str | None:
        # A closed vocabulary in code, like the setup request's own check: a
        # typo must fail at the gate, naming this field, not land on the row.
        if value is not None and value not in AUTHOR_TYPOLOGIES:
            known = "|".join(AUTHOR_TYPOLOGIES)
            raise ValueError(f"unknown author_typology {value!r}; known: {known}")
        return value

    @field_validator("ai_role")
    @classmethod
    def _role_is_in_the_vocabulary(cls, value: str | None) -> str | None:
        if value is not None and value not in AI_ROLES:
            known = "|".join(AI_ROLES)
            raise ValueError(f"unknown ai_role {value!r}; known: {known}")
        return value

    @model_validator(mode="after")
    def _an_empty_body_is_a_client_bug(self) -> Self:
        """``{}`` names no field, so it names no change: refused, never a
        silent no-op (and never "clear everything")."""
        if not self.model_fields_set:
            raise ValueError("the settings patch names no field")
        return self


class AuthorVoiceProfileRead(BaseModel):
    """The author subject's row (contract 2.3): the shared core plus the
    narrative extension, with the provenance block every row carries. The
    psychological fields ride as their stored NULLs — the shape is the
    kernel's one row shape, identical to the character read's. novel_id
    NULL is the user-wide default; a resolved per-novel read may answer
    the default row, so the row's own scope is the honest answer here."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    subject_kind: str
    entity_id: UUID | None
    novel_id: UUID | None
    diction: str | None
    syntax_habits: str | None
    rhythm_cadence: str | None
    speech_habits: str | None
    address_forms: str | None
    catchphrases: list[str]
    taboo_words: list[str]
    example_lines: list[str]
    want: str | None
    need: str | None
    lie: str | None
    narrative_person: str | None
    tense: str | None
    pov_habits: str | None
    narrator_distance: str | None
    origin: str
    prompt_key: str | None
    prompt_version: str | None
    shape_version: str
    evidence_span_ids: list[str]
    analysis_run_id: UUID | None
    created_at: datetime
    updated_at: datetime


class AuthorVoiceProfileUpdate(BaseModel):
    """The author PATCH body: editable fields only, meta read-only.

    Origin, prompt, shape, evidence and run facts are not carried here:
    a client sending them changes nothing, and a user PATCH records
    origin="user" (spec 5.4). The psychological fields (want/need/lie)
    ARE carried — deliberately, mirroring the character seam's choice —
    so the service can refuse them for an author subject through the
    kernel validate_subject_fields rule (400), never silently ignore
    them. model_fields_set tells a carried change from a missing one.
    """

    diction: str | None = None
    syntax_habits: str | None = None
    rhythm_cadence: str | None = None
    speech_habits: str | None = None
    address_forms: str | None = None
    catchphrases: list[str] | None = None
    taboo_words: list[str] | None = None
    example_lines: list[str] | None = None
    want: str | None = None
    need: str | None = None
    lie: str | None = None
    narrative_person: str | None = None
    tense: str | None = None
    pov_habits: str | None = None
    narrator_distance: str | None = None


class SettingsThemeRead(BaseModel):
    theme: str | None


class SettingsThemeUpdate(BaseModel):
    # Present and nullable for the same reason as the locale: ``{"theme": null}``
    # hands the choice back to the system, while ``{}`` is a client bug.
    theme: str | None

    @field_validator("theme")
    @classmethod
    def _one_of_the_two(cls, value: str | None) -> str | None:
        if value is not None and value not in THEMES:
            known = ", ".join(THEMES)
            raise ValueError(f"unknown theme {value!r}; the app carries {known}")
        return value
