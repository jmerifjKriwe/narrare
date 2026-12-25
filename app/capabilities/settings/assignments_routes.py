"""Assignments routes, split out of router.py: assignment and task/driver
handlers delegating to their services. The facade in router.py mounts them
in the original order.
"""

from typing import Annotated

from fastapi import APIRouter, Path

from app.capabilities.settings.deps import ModelServiceDep  # noqa: TC001
from app.capabilities.settings.schemas import (
    AssignmentRead,
    AssignmentRefusalsRead,
    AssignmentUpdate,
    DriverRead,
    KeyUnavailableBody,
    SettingsErrorRead,
    TaskEffectiveRead,
)
from app.kernel.configuration import fakes_allowed
from app.kernel.llm.models import DEFAULT_OUTPUT_PROFILE

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/assignments", response_model=list[AssignmentRead])
async def list_assignments(service: ModelServiceDep) -> list[AssignmentRead]:
    """Every task assignment of the user's, ordered by task key."""
    return [
        AssignmentRead(
            task_key=assignment.task_key,
            profile_id=assignment.profile_id,
            output_profile=assignment.output_profile,
            output_profile_custom=assignment.output_profile_custom,
        )
        for assignment in await service.assignments()
    ]


@router.put(
    "/assignments/{task_key}",
    response_model=AssignmentRead,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        422: {
            "model": AssignmentRefusalsRead,
            "description": (
                "A refused field list, or the coded output-profile conflict"
                " naming the model's known limit"
            ),
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def put_assignment(
    task_key: Annotated[str, Path(min_length=1)],
    payload: AssignmentUpdate,
    service: ModelServiceDep,
) -> AssignmentRead:
    """Point the task at a model, or clear it with ``profile_id: null``.

    Any non-empty task key is accepted — unknown keys are forward-compatible.
    The output profile rides the save; a body that omits it states
    ``balanced`` (the profile column has no two-state semantics, W8).
    """
    assignment = await service.assign(task_key, payload.profile_id, payload.output_choice())
    return AssignmentRead(
        task_key=task_key,
        profile_id=assignment.profile_id if assignment else None,
        # A cleared assignment stores nothing: the default profile answers.
        output_profile=assignment.output_profile if assignment else DEFAULT_OUTPUT_PROFILE,
        output_profile_custom=assignment.output_profile_custom if assignment else None,
    )


@router.get(
    "/tasks",
    response_model=list[TaskEffectiveRead],
    responses={
        503: {
            "model": KeyUnavailableBody,
            "description": "A provider key its tier cannot produce fails the read by name",
        }
    },
)
async def list_tasks(service: ModelServiceDep) -> list[TaskEffectiveRead]:
    """The effective provider per known task key, for the page's task list.

    Reads only: each row is the resolution cascade's answer, never a write
    and never a usage booking. A provider whose key its tier can no longer
    produce fails the read by name — the coded 503, as discovery answers
    the same class — so a lost key is never a bare 500.
    """
    rows = await service.tasks()
    return [
        TaskEffectiveRead(
            task_key=row.task_key,
            profile_id=row.profile_id,
            profile_name=row.profile_name,
            kind=row.kind,
            assignable=row.assignable,
            output_profile=row.output_profile,
            resolved_output_tokens=row.resolved_output_tokens,
        )
        for row in rows
    ]


@router.get(
    "/driver",
    response_model=DriverRead,
    responses={
        503: {
            "model": KeyUnavailableBody,
            "description": "A provider key its tier cannot produce fails the read by name",
        }
    },
)
async def get_driver(service: ModelServiceDep) -> DriverRead:
    """The instance's driver kind as one word, and whether fakes are allowed:
    ``unconfigured`` while nothing serves, ``fake`` while every serving tier
    is the fake adapter, ``disabled`` while the user's own AI switch stands,
    else ``configured``.

    The offline card's one-word truth, the tasks read's own resolution
    reduced — so its failure is the tasks read's failure: a provider whose
    key its tier can no longer produce fails the read by name (the coded
    503, the same mapping as the tasks read), and the card claims nothing.
    The switch's own answer rides beside the word.
    """
    kind = await service.driver()
    return DriverRead(kind=kind, fakeAllowed=fakes_allowed())
