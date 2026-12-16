"""Request and response shapes for the notes capability.

The declared error bodies mirror the knowledge capability's #1305 pattern:
the coded ``not-found`` refusal beside the framework's own 422 list, so
every route's documented unions cover both shapes a refusal can answer.
"""

from datetime import datetime  # noqa: TC003  Pydantic resolves these at runtime
from typing import Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel, ConfigDict, Field

NoteType = Literal["idea", "concept", "question", "other"]


class NoteCreate(BaseModel):
    """The capture body: a thought in one action. Title and tags are
    optional; the type defaults to ``other`` for the fastest capture."""

    title: str | None = Field(default=None, max_length=200)
    note_type: NoteType = "other"
    body: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list, max_length=20)


class NoteUpdate(BaseModel):
    """The edit body: only the carried fields change.

    A carried ``title: null`` clears the title. A carried null type, body
    or tags is refused by the service — those fields have no honest empty
    form beside an absent carry meaning "leave it alone".
    """

    title: str | None = Field(default=None, max_length=200)
    note_type: NoteType | None = None
    body: str | None = None
    tags: list[str] | None = Field(default=None, max_length=20)


class NoteRead(BaseModel):
    """One note as the surface reads it. Timestamps are the server's own."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str | None
    note_type: str
    body: str
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class NoteNotFoundDetail(BaseModel):
    """The absent-note refusal's facts: the code and its sentence."""

    code: Literal["not-found"]
    detail: str


class NoteNotFoundBody(BaseModel):
    """The absent-note wire body: the facts nested under ``detail``,
    as every refusal body is."""

    detail: NoteNotFoundDetail


class NotesErrorRead(BaseModel):
    """The sentence refusals' wire body: the setup-required 409 and the
    service's 422 reasons answer in this shape."""

    detail: str


class NotesValidationItem(BaseModel):
    """One of the framework's request-validation failures, mirrored so the
    documented 422 union covers both bodies a route can answer with."""

    loc: list[str | int]
    msg: str
    type: str


class NotesValidationBody(BaseModel):
    """The framework's own 422 body, mirrored for the unions beside the
    sentence refusals."""

    detail: list[NotesValidationItem]
