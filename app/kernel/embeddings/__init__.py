"""The embedding boundary: a catalog of entries, chosen explicitly.

Same shape as the text boundary in ``app/kernel/llm/``. Adding an entry is one
line here, plus one fetch strategy module when the vendor speaks a new API
shape.

``NARRE_EMBEDDING_PROVIDER`` names the entry; there is no default. An unset or
blank value serves nothing — the app starts without an embedding boundary and
every AI surface says so — because the ``fake`` entry matches words, not
meaning, while document search and chat citations present its cosine as
similarity. That fake serves only under the development switch
``NARRE_ALLOW_FAKE=1``; tests and a keyless demo set both. Real retrieval names
``openai-compatible`` with its model and endpoint. A downloaded local model is
the ``onnx`` entry: the environment names a catalog entry in
``NARRE_EMBEDDING_MODEL`` and the adapter runs it in-process. A download alone
serves nothing — no entry is served that the environment does not name — so a
finished download changes no surface until then.

No width is fixed anywhere in the schema: which model a user picks is not
knowable, so the column accepts any width and the corpus guard
(kernel/retrieval) keeps one knowledge base to one model.
"""

from collections.abc import Callable  # noqa: TC003
from os import environ

from app.kernel.embeddings.catalog import catalog_entry, load_catalog, model_dir
from app.kernel.embeddings.contract import EmbeddingProvider
from app.kernel.embeddings.fake import FakeEmbeddingProvider
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider
from app.kernel.errors import ErrorCode, NotConfiguredError


def _from_catalog() -> OnnxEmbeddingProvider:
    """The onnx entry's builder: the catalog entry ``NARRE_EMBEDDING_MODEL`` names.

    An empty or unknown name refuses with the catalog's known ids. Only the
    provider is built — no session loads at construction; the process caches
    fill on the first ``embed``, and a download that is missing or unverified
    is what ``configuration_problems`` reports at the start.
    """
    entry_id = environ.get("NARRE_EMBEDDING_MODEL", "").strip()
    entry = catalog_entry(entry_id) if entry_id else None
    if entry is None:
        known = ", ".join(known.id for known in load_catalog().entries)
        raise RuntimeError(f"NARRE_EMBEDDING_MODEL must name a catalog entry; known: {known}")
    return OnnxEmbeddingProvider(entry, model_dir())


EMBEDDING_PROVIDERS: dict[str, Callable[[], EmbeddingProvider]] = {
    "fake": FakeEmbeddingProvider,
    "openai-compatible": OpenAICompatibleEmbeddingProvider.from_environment,
    "onnx": _from_catalog,
}

__all__ = [
    "EMBEDDING_PROVIDERS",
    "EmbeddingProvider",
    "FakeEmbeddingProvider",
    "get_embedding_provider",
    "require_embedding_provider",
]


def get_embedding_provider() -> EmbeddingProvider | None:
    """FastAPI dependency: the embedding provider the environment names.

    An unset or blank variable serves nothing: the app starts without an
    embedding boundary, and every AI surface says so instead of inheriting the
    fake's word-hashing. The fake is an explicit choice and only under the
    development switch ``NARRE_ALLOW_FAKE=1``; without it the refusal names
    both variables. An unknown name refuses by name as before.
    """
    # Imported here: configuration imports this module, so a module-level
    # import would close the cycle.
    from app.kernel.configuration import fakes_allowed

    name = environ.get("NARRE_EMBEDDING_PROVIDER", "").strip()
    if not name:
        return None
    if name not in EMBEDDING_PROVIDERS:
        raise RuntimeError(
            f"unknown embedding provider {name!r}; known: {', '.join(sorted(EMBEDDING_PROVIDERS))}"
        )
    if name == "fake" and not fakes_allowed():
        raise RuntimeError(
            "NARRE_EMBEDDING_PROVIDER=fake is a development-only provider; "
            "set NARRE_ALLOW_FAKE=1 to allow it"
        )
    return EMBEDDING_PROVIDERS[name]()


def require_embedding_provider(provider: EmbeddingProvider | None) -> EmbeddingProvider:
    """The provider, or the named refusal that no embedding model serves.

    The consumers that embed text — ingest, search, re-embed, chat retrieval,
    the prompts live test — cannot proceed without a boundary; each maps
    :class:`app.kernel.errors.NotConfiguredError` carrying
    :attr:`ErrorCode.EMBEDDING_NOT_CONFIGURED` to its 409 or SSE error frame.
    A surface that never embeds (listing documents, entity CRUD) never calls
    this, so a missing embedding boundary does not close it.
    """
    if provider is None:
        raise NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED)
    return provider
