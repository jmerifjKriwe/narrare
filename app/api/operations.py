"""The operation availability pre-check and the mounted-binding lookup.

The one read-only pre-check for a model-backed operation: it reads the
generated operation registry, requires the operation's bound route to be
mounted, checks the target's ownership through the user-scoped novel
repository before any model resolution runs, and then asks the existing
resolution cascade whether a provider serves the operation's task.

It returns state and reason only; no key, destination, model name or
internal message leaves the route.
"""

from collections.abc import Iterable, Iterator, Mapping
from typing import Literal, cast
from uuid import UUID  # noqa: TC003

from fastapi import FastAPI  # noqa: TC002
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.generated.operations import OPERATIONS, OperationView
from app.kernel.contracts.novel import NovelRepository
from app.kernel.llm.resolution import AI_DISABLED, resolve_provider
from app.kernel.secrets import KeyUnavailableError

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "options", "head", "trace")

AvailabilityState = Literal["ready", "unavailable", "forbidden"]
AvailabilityReason = Literal["ai-disabled", "llm-not-configured", "key-unavailable"]


class Availability(BaseModel):
    """One availability answer: the pairing the wire and the tests share.

    "ready" and "forbidden" carry no reason; "unavailable" carries one of the
    three existing setup codes. An inconsistent pairing refuses to build, so
    no caller can state one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: AvailabilityState
    reason: AvailabilityReason | None = None

    @model_validator(mode="after")
    def _consistent_pairing(self) -> Availability:
        if self.state == "unavailable":
            if self.reason is None:
                raise ValueError("an unavailable answer names its reason")
        elif self.reason is not None:
            raise ValueError(f"a {self.state} answer carries no reason")
        return self


class AvailabilityRead(Availability):
    """The route's answer: the operation id beside its state and reason."""

    operation_id: str


def _mounted_api_routes(entries: Iterable[object]) -> Iterator[APIRoute]:
    """Every mounted APIRoute, traversing FastAPI's included-router wrappers."""
    for entry in entries:
        if isinstance(entry, APIRoute):
            yield entry
            continue
        original = getattr(entry, "original_router", None)
        if original is not None:
            yield from _mounted_api_routes(
                cast("Iterable[object]", getattr(original, "routes", ()))
            )
            continue
        nested = getattr(entry, "routes", None)
        if nested is not None:
            yield from _mounted_api_routes(cast("Iterable[object]", nested))


def bound_route(app: FastAPI, binding: str) -> APIRoute | None:
    """The mounted route an OpenAPI operation ID names, or None.

    The operation ID is looked up in the app's OpenAPI document; its path and
    method identify the mounted APIRoute. A binding the document no longer
    names, or one whose route is not mounted, answers None.
    """
    paths = cast("Mapping[str, object]", app.openapi().get("paths", {}))
    for path, item in paths.items():
        if not isinstance(item, Mapping):
            continue
        operations = cast("Mapping[str, object]", item)
        for method, raw_document in operations.items():
            if method not in HTTP_METHODS or not isinstance(raw_document, Mapping):
                continue
            document = cast("Mapping[str, object]", raw_document)
            if document.get("operationId") != binding:
                continue
            for route in _mounted_api_routes(app.routes):
                mounted_methods = route.methods
                if (
                    route.path == path
                    and mounted_methods is not None
                    and method.upper() in mounted_methods
                ):
                    return route
    return None


def _operation(operation_id: str) -> OperationView | None:
    for operation in OPERATIONS:
        if operation.id == operation_id:
            return operation
    return None


async def availability(
    session: AsyncSession,
    app: FastAPI,
    *,
    user_id: UUID,
    operation_id: str,
    target_id: UUID | None,
) -> Availability | None:
    """Answer whether the operation's check can run for this user's target.

    None is the one refusal for an unknown or retired operation, an operation
    without a check target and an operation whose bound route is not mounted.
    The route answers 404 for all of them. A missing or malformed target is
    refused by the route's query validation before this function runs.
    """
    operation = _operation(operation_id)
    if operation is None or operation.check_target is None or operation.task is None:
        return None
    if bound_route(app, operation.binding) is None:
        return None
    if target_id is None:
        return None
    novel = await NovelRepository(session, user_id).get(target_id)
    if novel is None:
        return Availability(state="forbidden")
    try:
        resolved = await resolve_provider(session, user_id, operation.task)
    except KeyUnavailableError:
        return Availability(state="unavailable", reason="key-unavailable")
    if resolved is AI_DISABLED:
        return Availability(state="unavailable", reason="ai-disabled")
    if resolved is None:
        return Availability(state="unavailable", reason="llm-not-configured")
    return Availability(state="ready")
