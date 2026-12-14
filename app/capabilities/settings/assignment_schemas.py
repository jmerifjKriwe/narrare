"""Assignment/task payloads, split out of schemas.py: per-task model
assignments, their refusals, effective-task reads and the driver face.
schemas.py re-exports them, so existing import paths stand.
"""

from typing import Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, field_validator

from app.kernel.llm.models import CUSTOM_OUTPUT_PROFILE, OUTPUT_PROFILE_CUSTOM_MAX, OUTPUT_PROFILES
from app.kernel.llm.resolution import OutputProfile


class AssignmentUpdate(BaseModel):
    """``profile_id: null`` clears the task's assignment (back down the cascade).

    ``output_profile`` is the task's output-length choice (W8): a vocabulary
    name (:data:`OUTPUT_PROFILES`) or an explicit number — the number *is*
    the custom profile's carrier, there is no ``"custom"`` string. Absent
    and carried null both mean ``balanced``: the profile column has no
    two-state semantics, so a save that omits the field states ``balanced``
    by that fact. A custom number above the assigned model's stored
    ``max_output_tokens`` is refused by the service's gate (422 naming the
    field). With no stored ceiling the catalog's own output limit is the
    ceiling: a custom number or a named constant above it is refused the same
    way, naming that limit; with neither known nothing bounds the choice.
    """

    profile_id: UUID | None
    output_profile: str | int | None = None

    @field_validator("output_profile", mode="before")
    @classmethod
    def _a_name_of_the_vocabulary_or_an_explicit_number(cls, value: object) -> object:
        # Before the union's coercion: a bool would otherwise arrive as 1 and
        # pass for the custom number 1 — a truth value is no token count.
        if value is None:
            return None
        if isinstance(value, str):
            # A str must name the vocabulary; "custom" is not a name — the
            # number itself rides instead.
            if value == CUSTOM_OUTPUT_PROFILE:
                raise ValueError("the custom output profile rides as its number, not as a name")
            if value not in OUTPUT_PROFILES:
                known = ", ".join(OUTPUT_PROFILES)
                raise ValueError(
                    f"unknown output profile {value!r}; known: {known},"
                    " or a custom token count as a number"
                )
            return value
        if isinstance(value, bool):
            raise ValueError("a token count is a whole number, not a flag")
        if isinstance(value, int):
            if not (1 <= value <= OUTPUT_PROFILE_CUSTOM_MAX):
                raise ValueError(
                    "a custom output profile is a token count between 1 and"
                    f" {OUTPUT_PROFILE_CUSTOM_MAX}"
                )
            return value
        raise ValueError(
            "an output profile is a vocabulary name or a custom token count as a number"
        )

    def output_choice(self) -> OutputProfile | None:
        """The carried choice as the kernel's type; ``None`` means no choice."""
        if self.output_profile is None:
            return None
        if isinstance(self.output_profile, int):
            return OutputProfile(name=CUSTOM_OUTPUT_PROFILE, custom=self.output_profile)
        return OutputProfile(name=self.output_profile)


class AssignmentRead(BaseModel):
    """A stored assignment as every read shows it: the model and the profile.

    The profile fields mirror the row's columns — ``custom`` beside its
    number, the vocabulary's default where no choice was stored.
    """

    task_key: str
    profile_id: UUID | None
    output_profile: str
    output_profile_custom: int | None


class AssignmentFieldRefusalRead(BaseModel):
    """One refused field inside the assignment PUT's field-list 422."""

    loc: list[str]
    msg: str
    type: str


class OutputProfileRefusalRead(BaseModel):
    """The assignment PUT's 422 when the output choice missed a known limit.

    The coded detail the task editor's face reads: the field and the ceiling
    the service compared, so the face names the refusing number instead of
    deriving a second one from the model row.
    """

    code: Literal["output-profile"]
    detail: str
    field: Literal["output_profile"]
    limit: int


class AssignmentRefusalsRead(BaseModel):
    """The assignment PUT's 422 body: a refused field list, or the coded
    output-profile conflict naming its limit."""

    detail: list[AssignmentFieldRefusalRead] | OutputProfileRefusalRead


class TaskEffectiveRead(BaseModel):
    """One known task key and the tier that actually serves it.

    ``profile_id`` and ``profile_name`` are ``None`` exactly when no model
    serves — the environment tier answers, or nothing does. ``kind`` names
    the serving adapter either way (``fake``, ``openai-chat`` or
    ``anthropic``), so the page can say what answers without claiming the
    cascade's stored choice. ``none`` is the honest absence: no tier serves,
    the model fields are ``None`` and the row reserves nothing. An
    audit-only key has no serving tier: ``kind`` is ``audit``, the model
    fields are ``None``, and ``assignable`` is ``False``.

    The output profile is the honesty seam (W8): ``output_profile`` names the
    choice the serving assignment carried (``balanced`` when none did) and
    ``resolved_output_tokens`` is the number a call reserves — the target,
    ``min``-ed with the model's stored ``max_output_tokens`` where one is
    stored, the target itself where none is (an unknown ceiling is never
    invented). An audit-only key names no profile and reserves nothing:
    both fields are ``None`` there.
    """

    task_key: str
    profile_id: UUID | None
    profile_name: str | None
    kind: str
    assignable: bool
    output_profile: str | None
    resolved_output_tokens: int | None


class DriverRead(BaseModel):
    """The instance's driver kind as one word: what actually answers.

    ``unconfigured`` while no assignable task is served; ``fake`` while every
    serving tier is the local fake adapter — the cascade's floor or a stored
    fake row; ``configured`` once any provider adapter serves one;
    ``disabled`` while the user's own AI switch stands — the row read before
    the cascade, because what may answer shadows every tier's word.
    ``fakeAllowed`` carries the development switch's own answer, so no face
    has to guess whether a fake is a development choice or an absence. The
    offline card claims a local driver only on ``fake``, and a stored fake
    row without the switch reads ``unconfigured``. The read is the tasks
    read's own resolution reduced to this word, never a second derivation,
    so it can never disagree with the task list's rows — and it fails as the
    tasks read fails: a provider whose key its tier can no longer produce is
    the 502 the router maps.
    """

    kind: Literal["fake", "configured", "unconfigured", "disabled"]
    fakeAllowed: bool  # noqa: N815 — the wire names this field in camelCase
