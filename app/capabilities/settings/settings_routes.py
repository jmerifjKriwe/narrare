"""Settings-core routes, split out of router.py: the settings read/update
and theme handlers delegating to SettingsService. The facade in
router.py mounts them in the original order.
"""

from typing import Annotated
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, Query

from app.capabilities.settings.deps import ServiceDep  # noqa: TC001
from app.capabilities.settings.schemas import (
    AuthorVoiceProfileRead,
    AuthorVoiceProfileUpdate,
    SettingsErrorRead,
    SettingsRead,
    SettingsThemeRead,
    SettingsThemeUpdate,
    SettingsUpdate,
    SettingsValidationBody,
)
from app.kernel.contracts.models import User  # noqa: TC001

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _settings(user: User | None) -> SettingsRead:
    """The settings row as every read shows it; an uninstalled instance has
    no answers, and a read creates nothing (D14)."""
    if user is None:
        return SettingsRead(
            locale=None,
            theme=None,
            author_name=None,
            daily_goal_words=None,
            update_check_interval_days=None,
            email=None,
            author_typology=None,
            dramatic_form=None,
            ai_role=None,
            canon_strictness=None,
            ai_disabled=None,
        )
    return SettingsRead(
        locale=user.locale,
        theme=user.theme,
        author_name=user.author_name,
        daily_goal_words=user.daily_goal_words,
        update_check_interval_days=user.update_check_interval_days,
        email=user.email,
        author_typology=user.author_typology,
        dramatic_form=user.dramatic_form,
        ai_role=user.ai_role,
        canon_strictness=user.canon_strictness,
        ai_disabled=user.ai_disabled,
    )


@router.get(
    "",
    response_model=SettingsRead,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def get_settings(service: ServiceDep) -> SettingsRead:
    return _settings(await service.read())


@router.patch(
    "",
    response_model=SettingsRead,
    responses={409: {"model": SettingsErrorRead, "description": "Setup required"}},
)
async def update_settings(payload: SettingsUpdate, service: ServiceDep) -> SettingsRead:
    """The preference row's write in one transaction. Every field is partial:
    an absent field keeps the stored answer, a carried ``null`` clears it —
    the locale's null hands the choice back to the browser, so a flag-only
    body (the AI switch) never carries another tab's language answer. The
    author name, the daily goal and the atelier's four wizard defaults follow
    the same rule. The AI switch is partial without the null: a carried
    boolean sets it, an absent field keeps it, and a carried ``null`` is the
    schema's refusal — a switch has no third state. A body naming no field is
    refused: ``{}`` is a client bug, never a silent no-op."""
    user = await service.write(payload)
    return _settings(user)


@router.patch(
    "/theme",
    response_model=SettingsThemeRead,
    responses={409: {"model": SettingsErrorRead, "description": "Setup required"}},
)
async def update_theme(payload: SettingsThemeUpdate, service: ServiceDep) -> SettingsThemeRead:
    theme = await service.write_theme(payload.theme)
    return SettingsThemeRead(theme=theme)


@router.get(
    "/voice-profile",
    response_model=AuthorVoiceProfileRead,
    responses={
        404: {
            "model": SettingsErrorRead,
            "description": (
                "No voice profile at the resolved scope, or the novel is absent or another user's"
            ),
        },
        422: {"model": SettingsValidationBody, "description": "A framework field list"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def get_author_voice_profile(
    service: ServiceDep, novel_id: Annotated[UUID | None, Query()] = None
) -> AuthorVoiceProfileRead:
    """The resolved author voice profile.

    Resolution (spec A1): the novel's override row wins, else the user-wide
    default row. Raise HTTP 404 when neither stands yet (the UI renders the
    blank form), or when the named novel is absent or another user's.
    """
    profile = await service.read_author_voice_profile(novel_id)
    return AuthorVoiceProfileRead.model_validate(profile)


@router.patch(
    "/voice-profile",
    response_model=AuthorVoiceProfileRead,
    responses={
        400: {
            "model": SettingsErrorRead,
            "description": "A field the author subject may not carry",
        },
        404: {
            "model": SettingsErrorRead,
            "description": "The novel is absent or another user's",
        },
        409: {"model": SettingsErrorRead, "description": "Setup required"},
        422: {"model": SettingsValidationBody, "description": "A framework field list"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def update_author_voice_profile(
    payload: AuthorVoiceProfileUpdate,
    service: ServiceDep,
    novel_id: Annotated[UUID | None, Query()] = None,
) -> AuthorVoiceProfileRead:
    """Upsert the author voice profile at the addressed scope.

    Absent novel_id writes the user-wide default; a novel_id writes that
    book's override row. Meta is read-only and a user PATCH records
    origin="user". Raise HTTP 404 for an absent or foreign novel, HTTP 400
    for a psychological field on the author subject, and HTTP 409 before
    setup.
    """
    profile = await service.write_author_voice_profile(novel_id, payload)
    return AuthorVoiceProfileRead.model_validate(profile)
