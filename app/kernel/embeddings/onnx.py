"""The onnx entry: one catalog model, run in-process over ONNX Runtime.

The adapter owns the rules a catalog entry only names: the role's prefix goes
on exactly once; each batch pads to its own longest sequence, never to
``max_tokens`` (a Qwen batch padded flat at 8192 is a memory burn); an empty
or whitespace-only text embeds as one ``[UNK]`` token, because a zero-length
sequence would pool to the zero vector and L2 normalization would divide by
zero; and the entry's pooling reduces the token states to the one vector a
text embeds into. The session and the tokenizer load on the first ``embed`` and are
cached per entry for every provider instance — a request-scoped
dependency must not re-read a 300 MB to 1.1 GB graph, nor re-parse a tokenizer
file. ``configuration_problems``
answers before anything loads, so a missing or deleted model file is a named
``embedding-not-configured`` refusal that carries the file's name, never a
crash and never a silent fallback.
"""

import asyncio
import json
import os
from collections.abc import Sequence  # noqa: TC003
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import onnxruntime as ort  # pyright: ignore[reportMissingTypeStubs]  the wheel ships no stubs
from tokenizers import Tokenizer

from app.kernel.embeddings.catalog import CatalogEntry
from app.kernel.embeddings.catalog import model_dir as model_directory
from app.kernel.errors import ErrorCode, NotConfiguredError

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray

type InferenceSession = Any
"""The untyped wheel's ``InferenceSession``, typed Any so the strict Unknown reports do
not cascade off the one stub-less import above."""

_ORT: Any = ort
"""The untyped runtime module, as Any: its API is Unknown to the typechecker."""

_SESSIONS: dict[tuple[str, str], InferenceSession] = {}
"""Loaded sessions, keyed ``(entry.id, entry.sha256)``: one graph per entry in the process."""

_TOKENIZERS: dict[tuple[str, str], Tokenizer] = {}
"""Parsed tokenizers, keyed ``(entry.id, entry.tokenizer_sha256)``: one parse per entry
in the process — a request-scoped provider must not re-read the tokenizer file either."""

_CACHE_LOCK = asyncio.Lock()
"""Guards both caches, so concurrent first embeds parse and load once, not once each."""


def _build_session(path: Path) -> InferenceSession:
    """The session for a model file: the CPU provider, a capped thread budget."""
    options = _ORT.SessionOptions()
    options.intra_op_num_threads = min(os.cpu_count() or 1, 4)
    return _ORT.InferenceSession(
        str(path), sess_options=options, providers=["CPUExecutionProvider"]
    )


def _build_tokenizer(path: Path, max_tokens: int) -> Tokenizer:
    """The entry's tokenizer: padding to each batch's longest, truncation to the window."""
    tokenizer = Tokenizer.from_file(str(path))
    # The wheel's stubs type these two calls' kwargs as Unknown; the
    # Any-typed alias takes the calls without a per-line ignore.
    configurable: Any = tokenizer
    configurable.enable_padding(pad_id=0, pad_token="[PAD]")
    configurable.enable_truncation(max_length=max_tokens)
    return tokenizer


def _manifest_sha256(path: Path) -> str | None:
    """The manifest's recorded ``sha256``, or ``None`` when it cannot be read as one.

    A manifest that is not a mapping cannot be read as one either: the
    ``get`` on a JSON list or scalar raises, and the refusal is ``None``.
    """
    try:
        sha256 = json.loads(path.read_text(encoding="utf-8")).get("sha256")
    except OSError, ValueError, AttributeError:
        return None
    return sha256 if isinstance(sha256, str) else None


def _pool(
    hidden: NDArray[np.float32], attention_mask: NDArray[np.int64], pooling: str
) -> NDArray[np.float32]:
    """One vector per row: ``cls`` (first token), ``mean`` (mask-weighted),
    ``last`` (the last non-pad token)."""
    if pooling == "cls":
        return hidden[:, 0, :]
    if pooling == "mean":
        mask = attention_mask[:, :, None].astype(np.float32)
        summed = (hidden * mask).sum(axis=1)
        return (summed / np.maximum(mask.sum(axis=1), np.float32(1.0))).astype(np.float32)
    last_index = attention_mask.sum(axis=1).astype(np.int64) - 1
    return hidden[np.arange(hidden.shape[0]), last_index].astype(np.float32)


def _l2_normalized(vector: NDArray[np.float32]) -> list[float]:
    """The vector at unit length; a zero vector stays zero instead of NaN."""
    norm = float(np.linalg.norm(vector))
    if norm <= 0.0:
        return vector.tolist()
    return (vector / norm).tolist()


class OnnxEmbeddingProvider:
    """One catalog entry, served from the model directory in this process."""

    def __init__(self, entry: CatalogEntry, model_dir: Path | None = None) -> None:
        self._entry = entry
        self._directory = model_dir if model_dir is not None else model_directory()
        self._session: InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None

    @property
    def batch_size(self) -> int:
        """The entry's batch size: how many texts ride one tokenize-and-run."""
        return self._entry.batch_size

    def describe(self) -> str:
        return f"onnx model={self._entry.id}"

    def configuration_problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready.

        The model file's absence is a problem whether or not a manifest exists
        — a named entry without its download is a start refusal — and a
        manifest whose ``sha256`` differs from the entry's pin is one too.
        """
        entry_dir = self._directory / self._entry.id
        problems: list[str] = []
        if not (entry_dir / self._entry.file).is_file():
            problems.append(f"{self._entry.file} is missing under {entry_dir}")
        if not (entry_dir / self._entry.tokenizer_file).is_file():
            problems.append(f"{self._entry.tokenizer_file} is missing under {entry_dir}")
        manifest_path = entry_dir / "manifest.json"
        if manifest_path.is_file() and _manifest_sha256(manifest_path) != self._entry.sha256:
            problems.append(
                f"the manifest's sha256 does not match the catalog's pin for {self._entry.file}"
            )
        return problems

    async def embed(
        self, texts: Sequence[str], role: Literal["passage", "query"] = "passage"
    ) -> list[list[float]]:
        """One vector per text, in the same order, at the entry's width.

        The configuration answers first: a file deleted after the start is the
        named ``embedding-not-configured`` refusal carrying the file's name.
        """
        problems = self.configuration_problems()
        if problems:
            raise NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED, detail="; ".join(problems))
        session = await self._session_for_embedding()
        tokenizer = await self._tokenizer_for_embedding()
        return await asyncio.to_thread(self._embed, list(texts), role, session, tokenizer)

    async def _session_for_embedding(self) -> InferenceSession:
        """The entry's session, from the process-wide cache or built once under the lock."""
        key = (self._entry.id, self._entry.sha256)
        session = _SESSIONS.get(key)
        if session is None:
            async with _CACHE_LOCK:
                session = _SESSIONS.get(key)
                if session is None:
                    path = self._directory / self._entry.id / self._entry.file
                    session = await asyncio.to_thread(_build_session, path)
                    _SESSIONS[key] = session
        self._session = session
        return session

    async def _tokenizer_for_embedding(self) -> Tokenizer:
        """The entry's tokenizer, from the process-wide cache or built once under the lock."""
        key = (self._entry.id, self._entry.tokenizer_sha256)
        tokenizer = _TOKENIZERS.get(key)
        if tokenizer is None:
            async with _CACHE_LOCK:
                tokenizer = _TOKENIZERS.get(key)
                if tokenizer is None:
                    path = self._directory / self._entry.id / self._entry.tokenizer_file
                    tokenizer = await asyncio.to_thread(
                        _build_tokenizer, path, self._entry.max_tokens
                    )
                    _TOKENIZERS[key] = tokenizer
        self._tokenizer = tokenizer
        return tokenizer

    def _embed(
        self,
        texts: list[str],
        role: Literal["passage", "query"],
        session: InferenceSession,
        tokenizer: Tokenizer,
    ) -> list[list[float]]:
        """Tokenize, run and pool, batch by batch, in the caller's order."""
        prefix = self._entry.role_rules.get(role, "")
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._entry.batch_size):
            batch = texts[start : start + self._entry.batch_size]
            encodings = tokenizer.encode_batch(
                [f"{prefix}{text if text.strip() else '[UNK]'}" for text in batch]
            )
            feeds = {
                "input_ids": np.array([encoding.ids for encoding in encodings], dtype=np.int64),
                "attention_mask": np.array(
                    [encoding.attention_mask for encoding in encodings], dtype=np.int64
                ),
            }
            outputs: list[Any] = session.run(None, feeds)
            hidden: NDArray[np.float32] = np.asarray(outputs[0], dtype=np.float32)
            pooled = _pool(hidden, feeds["attention_mask"], self._entry.pooling)
            for vector in pooled:
                vectors.append(_l2_normalized(vector) if self._entry.normalize else vector.tolist())
        return vectors
