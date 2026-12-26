"""Fetch strategy for the OpenAI-shaped embeddings API, answered as JSON.

One shape covers OpenAI, Azure-compatible gateways, OpenRouter's embedding
routes and local servers (Ollama, llama.cpp, vLLM): they differ in base URL,
model and key, not in protocol. A vendor with a different protocol gets its own
module next to this one.

The width is the model's to answer: nothing is sent unless a truncation hint is
configured (``NARRE_EMBEDDING_DIMENSIONS`` — OpenAI's v3 models can deliver less
than their native width, which saves storage). The corpus guard, not this
strategy, keeps one knowledge base to one model.

Texts are sent in batches of ``NARRE_EMBEDDING_BATCH_SIZE`` (default 16): an
ingest hands over every chunk of a document at once, and a whole chapter of a
slow local model can outlast the read timeout of a single request; lower the
batch size for such a model. One batch is one request; the vectors come back in
the order of the texts either way.
"""

from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from os import environ
from typing import TYPE_CHECKING, Any, cast

import httpx

from app.kernel.errors import SafeRuntimeError
from app.kernel.secrets import load_key
from app.kernel.vendor import needs_api_key

if TYPE_CHECKING:
    from app.kernel.embeddings.models import EmbeddingProfile

DEFAULT_BASE_URL = "https://api.openai.com/v1"

TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
"""Batch embedding is request/response, not a stream: a minute is generous."""

DEFAULT_BATCH_SIZE = 16
"""Texts per request: a starting point; lower it for a slow model."""


def effective_base_url(base_url: str | None) -> str:
    return (base_url or DEFAULT_BASE_URL).rstrip("/")


def _positive_whole_number(name: str, value: str) -> int:
    """``value`` as a whole number of at least one, or startup refuses by name."""
    try:
        number = int(value)
    except ValueError:
        raise RuntimeError(f"{name} is not a whole number: {value!r}") from None
    if number < 1:
        raise RuntimeError(f"{name} must be at least 1, not {number}")
    return number


@dataclass(frozen=True)
class OpenAIEmbeddingSettings:
    """Where to send the texts. Read from the environment, or passed in tests."""

    base_url: str
    model: str
    api_key: str
    dimensions: int | None = None
    batch_size: int = DEFAULT_BATCH_SIZE

    @classmethod
    def from_environment(cls) -> OpenAIEmbeddingSettings:
        hint = environ.get("NARRE_EMBEDDING_DIMENSIONS", "").strip()
        batch = environ.get("NARRE_EMBEDDING_BATCH_SIZE", "").strip()
        return cls(
            base_url=effective_base_url(environ.get("NARRE_EMBEDDING_BASE_URL")),
            model=environ.get("NARRE_EMBEDDING_MODEL", ""),
            api_key=environ.get("NARRE_EMBEDDING_API_KEY", ""),
            dimensions=(
                _positive_whole_number("NARRE_EMBEDDING_DIMENSIONS", hint) if hint else None
            ),
            batch_size=(
                _positive_whole_number("NARRE_EMBEDDING_BATCH_SIZE", batch)
                if batch
                else DEFAULT_BATCH_SIZE
            ),
        )

    def problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready."""
        problems: list[str] = []
        if not self.model:
            problems.append("NARRE_EMBEDDING_MODEL is not set")
        if not self.api_key and needs_api_key(self.base_url):
            problems.append("NARRE_EMBEDDING_API_KEY is not set (a remote endpoint needs one)")
        return problems


class OpenAICompatibleEmbeddingProvider:
    """Embeds texts through any OpenAI-shaped ``/embeddings`` endpoint."""

    def __init__(self, settings: OpenAIEmbeddingSettings) -> None:
        self.settings = settings

    @classmethod
    def from_environment(cls) -> OpenAICompatibleEmbeddingProvider:
        """The catalog's factory: configuration comes from the environment."""
        return cls(OpenAIEmbeddingSettings.from_environment())

    @classmethod
    def from_profile(cls, profile: EmbeddingProfile) -> OpenAICompatibleEmbeddingProvider:
        """The provider an active endpoint profile names: the row, not the environment.

        The row carries its own base URL, model and optional width and
        batch hints. The key follows the LLM providers' two-tier rule
        (:func:`app.kernel.secrets.load_key`): a stored column or hint
        names a key whichever tier holds it must produce again, and a
        remote endpoint the row's base URL implies refuses by name rather
        than calling out silently keyless. Neither, on a local endpoint,
        is the gate-allowed keyless configuration: no key, no header.
        """
        base_url = effective_base_url(profile.base_url)
        if profile.api_key or profile.api_key_hint is not None or needs_api_key(base_url):
            api_key = load_key(profile.id, profile.api_key)
        else:
            api_key = ""
        # A legacy row saved before the strict cleartext rule is re-vetted
        # here, at construction: refuse by name instead of posting the key
        # over http to a suffix-named host. Imported locally because the
        # provision module imports this one.
        from app.kernel.embeddings.provision import gate_endpoint

        gate_endpoint(base_url=base_url, has_key=bool(api_key))
        return cls(
            OpenAIEmbeddingSettings(
                base_url=base_url,
                model=profile.model,
                api_key=api_key,
                dimensions=profile.dimensions,
                batch_size=profile.batch_size if profile.batch_size else DEFAULT_BATCH_SIZE,
            )
        )

    def describe(self) -> str:
        described = (
            f"openai-compatible model={self.settings.model or '(unset)'}"
            f" base_url={self.settings.base_url}"
        )
        if self.settings.dimensions is not None:
            described += f" dimensions={self.settings.dimensions}"
        if self.settings.batch_size != DEFAULT_BATCH_SIZE:
            described += f" batch_size={self.settings.batch_size}"
        return described

    def configuration_problems(self) -> list[str]:
        return self.settings.problems()

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        """One request per batch, vectors in the order of the texts.

        The role rides the contract only: the API embeds passages and queries
        into one space, so the request body carries no role and the answer
        is the same either way.
        """
        if not texts:
            return []
        headers = (
            {"Authorization": f"Bearer {self.settings.api_key}"} if self.settings.api_key else {}
        )
        size = self.settings.batch_size
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            for start in range(0, len(texts), size):
                batch = list(texts[start : start + size])
                body: dict[str, Any] = {"model": self.settings.model, "input": batch}
                if self.settings.dimensions is not None:
                    body["dimensions"] = self.settings.dimensions
                try:
                    response = await client.post(
                        f"{self.settings.base_url}/embeddings", json=body, headers=headers
                    )
                except httpx.HTTPError:
                    raise SafeRuntimeError("the embedding endpoint could not be reached") from None
                if response.status_code >= 300:
                    raise SafeRuntimeError(
                        f"the embedding endpoint answered {response.status_code}"
                    )
                try:
                    payload = response.json()
                except ValueError:
                    raise SafeRuntimeError("the embedding endpoint answered invalid JSON") from None
                vectors.extend(self._vectors(payload, len(batch)))
        # ``_vectors`` keeps one width inside a batch; this keeps it across
        # batches, so a vendor that changes width mid-list is still refused
        # instead of corrupting the corpus with two widths in one column.
        widths = {len(vector) for vector in vectors}
        if len(widths) != 1:
            raise SafeRuntimeError(f"the embedding vendor answered {len(widths)} widths")
        return vectors

    def _vectors(self, payload: Any, expected: int) -> list[list[float]]:
        """The vectors in the order of the texts, one width for all of them.

        Vendors may answer in their own order, so the ``index`` decides; the
        caller pairs vectors with chunks by position and would otherwise store
        every chunk under another chunk's meaning. A body of another shape is
        a fixed safe refusal, never a raw parse exception; two widths in one
        batch would silently corrupt the corpus, so that is a refusal too.
        """
        wrong_shape = "the embedding endpoint answered an unexpected shape"
        if not isinstance(payload, dict):
            raise SafeRuntimeError(wrong_shape)
        rows = cast("dict[str, object]", payload).get("data")
        if not isinstance(rows, list):
            raise SafeRuntimeError(wrong_shape)
        ordered: list[dict[str, object]] = []
        for candidate in cast("list[object]", rows):
            if not isinstance(candidate, dict):
                raise SafeRuntimeError(wrong_shape)
            row = cast("dict[str, object]", candidate)
            index = row.get("index")
            embedding = row.get("embedding")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not isinstance(embedding, list)
            ):
                raise SafeRuntimeError(wrong_shape)
            values = cast("list[object]", embedding)
            if not all(
                isinstance(value, int | float) and not isinstance(value, bool) for value in values
            ):
                raise SafeRuntimeError(wrong_shape)
            ordered.append(row)
        ordered.sort(key=lambda row: cast("int", row["index"]))
        vectors: list[list[float]] = [cast("list[float]", row["embedding"]) for row in ordered]
        if len(vectors) != expected:
            raise SafeRuntimeError(
                f"the embedding vendor returned {len(vectors)} vectors for {expected} texts"
            )
        widths = {len(vector) for vector in vectors}
        if len(widths) != 1:
            raise SafeRuntimeError(f"the embedding vendor answered {len(widths)} widths")
        return vectors
