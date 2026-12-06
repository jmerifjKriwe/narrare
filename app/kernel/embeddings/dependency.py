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
"""

from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003  FastAPI reads the annotation at runtime (Depends)

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  read with it

from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

if TYPE_CHECKING:
    from app.kernel.embeddings.contract import EmbeddingProvider


async def get_embedding_provider(
    session: Annotated[AsyncSession, Depends(get_session)],
    user_id: Annotated[UUID, Depends(current_user_id)],
) -> EmbeddingProvider | None:
    """The provider the active profile names, else the environment's."""
    # Imported here: the package's ``__init__`` re-exports this function,
    # so a module-level import would close the cycle (see the docstring).
    from app.kernel.embeddings import resolve_embedding_provider

    return await resolve_embedding_provider(session, user_id)
