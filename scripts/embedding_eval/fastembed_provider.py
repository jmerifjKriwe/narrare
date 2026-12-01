"""In-process embeddings through fastembed, for the models it configures itself.

The app talks HTTP to any OpenAI-compatible endpoint; this is the bench's second
edge, not part of the app. fastembed is an optional extra (`bench`), so the
import stays inside the methods: without the package the bench still runs, and
this provider reports what is missing instead of failing at import time.
"""

import asyncio
import importlib
from typing import TYPE_CHECKING, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

INSTALL_HINT = "fastembed is not installed; run `uv sync --extra bench`"


class _Embedder(Protocol):
    def embed(self, documents: Sequence[str]) -> Iterable[Sequence[float]]: ...


class FastEmbedProvider:
    """One fastembed model, loaded on first use and kept for the run."""

    def __init__(
        self,
        model: str,
        cache_dir: str | None = None,
        embedder: _Embedder | None = None,
    ) -> None:
        self._model = model
        self._cache_dir = cache_dir
        self._embedder = embedder

    def describe(self) -> str:
        return f"fastembed model={self._model}"

    def configuration_problems(self) -> list[str]:
        if not self._model:
            return ["NARRE_EMBEDDING_MODEL is not set"]
        if self._embedder is not None:
            return []
        try:
            module = importlib.import_module("fastembed")
        except ModuleNotFoundError:
            return [INSTALL_HINT]
        supported = [
            entry["model"]
            for entry in getattr(module, "TextEmbedding").list_supported_models()  # noqa: B009
        ]
        if self._model not in supported:
            return [
                f"fastembed does not configure {self._model}; "
                f"supported models: {', '.join(sorted(supported))}"
            ]
        return []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        def encode() -> list[list[float]]:
            embedder = self._embedder or self._load()
            return [[float(value) for value in vector] for vector in embedder.embed(list(texts))]

        return await asyncio.to_thread(encode)

    def _load(self) -> _Embedder:
        module = importlib.import_module("fastembed")
        factory = cast("Callable[..., _Embedder]", getattr(module, "TextEmbedding"))  # noqa: B009
        self._embedder = factory(model_name=self._model, cache_dir=self._cache_dir)
        return self._embedder
