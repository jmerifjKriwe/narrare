"""Auth boundary.

One interface, one fixed local implementation. When a real auth mechanism arrives
(Wave 3.9), only this module changes: routers and repositories already receive a user id.
"""

from uuid import UUID

from app.kernel.errors import DomainError

LOCAL_USER_ID = UUID("00000000-0000-0000-0000-000000000001")


class SetupRequiredError(DomainError):
    """The local user does not exist yet. Setup creates it; writes refuse."""

    status = 409

    def __init__(self, message: str = "setup required") -> None:
        super().__init__(message)


async def current_user_id() -> UUID:
    """FastAPI dependency: the requesting user.

    Local build: every request is the local user. The function is async so a real
    implementation can read a session cookie without changing a single caller.
    """
    return LOCAL_USER_ID
