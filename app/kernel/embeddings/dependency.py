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

The resolver's *named* refusals — a snapshot that no longer serves (a
moved catalog pin, an entry that left the catalog) and a key tier that
cannot produce a key — are self-describing errors now: they propagate
through this door unchanged, and the central handler answers them with
their coded 409 and 503, naming the row, never the key, so neither can
answer a plain 500 on a route that only wanted its provider. Refusals
raised deeper — a file gone between resolution and the first embed —
stay each router's own mapping, as before.
"""

from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003  FastAPI reads the annotation at runtime (Depends)

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  read with it

from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

if TYPE_CHECKING:
    from app.kernel.embeddings.contract import EmbeddingProvider
    from app.kernel.llm.resolution import AiDisabled


async def get_embedding_provider(
    session: Annotated[AsyncSession, Depends(get_session)],
    user_id: Annotated[UUID, Depends(current_user_id)],
) -> EmbeddingProvider | AiDisabled | None:
    """The provider the active profile names, else the environment's — or the
    :class:`AiDisabled` sentinel when the user's own switch stands.

    Resolution's named refusals propagate unchanged, so no route 500s on a
    profile that cannot serve: the not-configured problem is the 409
    family's coded ``embedding-not-configured`` (with its sentence), the
    lost key the coded ``key-unavailable`` 503 — both answered by the
    central handler from the errors themselves. The sentinel rides as a
    value: the consumers go through
    :func:`app.kernel.embeddings.require_embedding_provider`, which maps it
    to the coded ``ai-disabled`` 409.
    """
    # Imported here: the package's ``__init__`` re-exports this function,
    # so a module-level import would close the cycle (see the docstring).
    from app.kernel.embeddings import resolve_embedding_provider

    return await resolve_embedding_provider(session, user_id)
