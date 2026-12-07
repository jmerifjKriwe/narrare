"""The FastAPI door: the embedding provider, resolved per request.

The three consumers — knowledge, chat, prompts — keep their
``Depends(get_embedding_provider)``, and the name keeps its meaning: the
provider this request embeds with. The work lives one door over, in the
framework-free :func:`app.kernel.embeddings.resolve_embedding_provider`,
which takes the session and the user id as plain arguments — the same
resolver a job lane or a script calls without an app. The lazy import keeps
the cycle closed: the package's ``__init__`` re-exports this function, so a
module-level import of the resolver here would import the package against
itself.

The door is also where the resolver's *named* refusals become the wire's
coded answers: a snapshot that no longer serves (a moved catalog pin, an
entry that left the catalog) is the ``NotConfiguredError`` the routers
already answer with the coded 409, and a key tier that cannot produce a
key is the ``KeyUnavailableError`` the settings and extraction surfaces
answer with the coded 503, naming the row, never the key. Raised here, at
the door, neither can answer a plain 500 on a route that only wanted its
provider. Refusals raised deeper — a file gone between resolution and the
first ``embed`` — stay each router's own mapping, as before.
"""

from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003  FastAPI reads the annotation at runtime (Depends)

from fastapi import Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  read with it

from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session
from app.kernel.errors import ErrorCode, coded_detail
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from app.kernel.embeddings.contract import EmbeddingProvider
    from app.kernel.llm.resolution import AiDisabled


async def get_embedding_provider(
    session: Annotated[AsyncSession, Depends(get_session)],
    user_id: Annotated[UUID, Depends(current_user_id)],
) -> EmbeddingProvider | AiDisabled | None:
    """The provider the active profile names, else the environment's — or the
    :class:`AiDisabled` sentinel when the user's own switch stands.

    Resolution's named refusals are the coded wire answers, raised here so
    no route 500s on a profile that cannot serve: the not-configured
    problem is the 409 family's coded ``embedding-not-configured`` (with
    its sentence), the lost key the coded ``key-unavailable`` 503. The
    sentinel rides as a value: the consumers go through
    :func:`app.kernel.embeddings.require_embedding_provider`, which maps it
    to the coded ``ai-disabled`` 409.
    """
    # Imported here: the package's ``__init__`` re-exports this function,
    # so a module-level import would close the cycle (see the docstring).
    from app.kernel.embeddings import resolve_embedding_provider
    from app.kernel.errors import NotConfiguredError

    try:
        return await resolve_embedding_provider(session, user_id)
    except NotConfiguredError as error:
        # The named not-configured problem — a moved pin, an entry that
        # left the catalog, a snapshot nothing serves: the same coded 409
        # the routers answer for their own refusals.
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except KeyUnavailableError as error:
        # The row resolved but its key tier cannot produce the key: the
        # coded 503, naming the row, never the key.
        raise HTTPException(
            status_code=503,
            detail=coded_detail(ErrorCode.KEY_UNAVAILABLE, str(error)),
        ) from None
