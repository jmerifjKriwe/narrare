"""The one handler that turns a DomainError into its HTTP response.

Registering a single handler for ``DomainError`` catches every subclass by
MRO — plain, coded and deeper — so a capability adds a typed error by
declaring its class and raising it, with no router translation and no
registry here. Anything that is not a ``DomainError`` propagates to
Starlette's server-error handling untouched.
"""

from typing import TYPE_CHECKING

from fastapi.responses import JSONResponse

from app.kernel.errors import DomainError

if TYPE_CHECKING:
    from fastapi import FastAPI, Request


async def _handle_domain_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):
        raise exc
    return JSONResponse(
        status_code=exc.status,
        content=exc.response_body(),
        headers=exc.headers,
    )


def register(app: FastAPI) -> None:
    """Register the single FastAPI handler for every DomainError subclass."""
    app.add_exception_handler(DomainError, _handle_domain_error)
