"""The voice-profile wire shapes (contract 2.3): one field block, two seams.

The character read/update (knowledge) and the author read/update
(settings) carry the identical kernel row shape — the shared linguistic
core, both subject extensions, and the provenance block — so the
editable fields and the read's shared fields are defined here once.
Each capability schema subclasses these under its own name: the wire
keeps both component names (``VoiceProfileRead`` /
``AuthorVoiceProfileRead``), the field sets never drift, and no
capability imports another capability's schemas.
"""

from datetime import datetime  # noqa: TC003
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict


class VoiceProfileReadBase(BaseModel):
    """The row as both subjects read it: core, both extensions, provenance.

    The subject's own scope fields ride along (``entity_id`` for a
    character row, ``novel_id`` for either the copied or the addressed
    scope); the other subject's extension fields stand as their stored
    NULLs — the shape is the kernel's one row shape (spec 5.1-5.3).
    """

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


class VoiceProfileUpdateBase(BaseModel):
    """The editable fields only, meta read-only (spec 5.4).

    Origin, prompt, shape, evidence and run facts are not carried here:
    a client sending them changes nothing, and a user PATCH records
    origin="user". Both subject extensions ARE carried so each service
    can refuse the other subject's fields through the kernel
    ``validate_subject_fields`` rule (400), never silently ignore them.
    ``model_fields_set`` tells a carried change from a missing one.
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
