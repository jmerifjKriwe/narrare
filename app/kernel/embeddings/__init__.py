"""The embedding boundary: a catalog of entries, chosen explicitly.

Same shape as the text boundary in ``app/kernel/llm/``. Adding an entry is one
line here, plus one fetch strategy module when the vendor speaks a new API
shape.

``NARRE_EMBEDDING_PROVIDER`` must name the entry; there is no default. A fresh
install that has not chosen one stops at startup, because the ``fake`` entry
matches words, not meaning, while document search and chat citations present
its cosine as similarity. Tests and a keyless demo name ``fake``; real
retrieval names ``openai-compatible`` with its model and endpoint.

No width is fixed anywhere in the schema: which model a user picks is not
knowable, so the column accepts any width and the corpus guard
(kernel/retrieval) keeps one knowledge base to one model.
"""

from collections.abc import Callable  # noqa: TC003
from os import environ

from app.kernel.embeddings.contract import EmbeddingProvider
from app.kernel.embeddings.fake import FakeEmbeddingProvider
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider

EMBEDDING_PROVIDERS: dict[str, Callable[[], EmbeddingProvider]] = {
    "fake": FakeEmbeddingProvider,
    "openai-compatible": OpenAICompatibleEmbeddingProvider.from_environment,
}

__all__ = [
    "EMBEDDING_PROVIDERS",
    "EmbeddingProvider",
    "FakeEmbeddingProvider",
    "get_embedding_provider",
]


def get_embedding_provider() -> EmbeddingProvider:
    """FastAPI dependency: the embedding provider the environment names.

    An unset variable is a configuration error, not a fallback: the fake's
    word-hashing must never be the answer a fresh install never chose. The
    error names the variable and the entries, so startup says what to write.
    """
    name = environ.get("NARRE_EMBEDDING_PROVIDER", "").strip()
    if not name:
        raise RuntimeError(
            "NARRE_EMBEDDING_PROVIDER is not set or blank; name an embedding provider "
            "explicitly in .env (copy .env.example) or the process environment: "
            f"{', '.join(sorted(EMBEDDING_PROVIDERS))} "
            "(fake matches words, not meaning)"
        )
    if name not in EMBEDDING_PROVIDERS:
        raise RuntimeError(
            f"unknown embedding provider {name!r}; known: {', '.join(sorted(EMBEDDING_PROVIDERS))}"
        )
    return EMBEDDING_PROVIDERS[name]()
