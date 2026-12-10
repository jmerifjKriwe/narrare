"""The onnx entry: one catalog model, run in-process over ONNX Runtime.

The adapter owns the rules a catalog entry only names: the role's prefix goes
on exactly once; each batch pads to its own longest sequence, never to
``max_tokens`` (a Qwen batch padded flat at 8192 is a memory burn); an empty
or whitespace-only text embeds as one ``[UNK]`` token, because a zero-length
sequence would pool to the zero vector and L2 normalization would divide by
zero; and the output follows the row's declaration — a row that names its
graph's sentence-level output in ``sentence_output`` has that output returned
unchanged after a shape check against the entry's ``dimensions``, while a row
without one keeps the token path, where the entry's pooling reduces the token
states to the one vector a text embeds into. A graph output the row does not
declare stays unused. Inputs beyond ``input_ids`` and ``attention_mask`` are
fed generically from the session's own declarations — ``position_ids`` as
``0..seq-1`` per row and every other declared input as an empty (zero-length
past) array of its declared type — so a cache-shaped export needs no
model-specific branch. The session and the tokenizer load on the first
``embed`` and are cached per entry for every provider instance — a
request-scoped
dependency must not re-read a 330 MB to 1.2 GB entry's graph and weights, nor
re-parse a tokenizer file. ``configuration_problems``
answers before anything loads, so a missing or deleted model file is a named
``embedding-not-configured`` refusal that carries the file's name, never a
crash and never a silent fallback.
"""

import asyncio
import os
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import onnxruntime as ort  # pyright: ignore[reportMissingTypeStubs]  the wheel ships no stubs
from tokenizers import Tokenizer

from app.kernel.embeddings.catalog import CatalogEntry, CatalogFile, catalog_entry, manifest_pins
from app.kernel.embeddings.catalog import model_dir as model_directory
from app.kernel.errors import ErrorCode, NotConfiguredError

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray

    from app.kernel.embeddings.models import EmbeddingProfile

type InferenceSession = Any
"""The untyped wheel's ``InferenceSession``, typed Any so the strict Unknown reports do
not cascade off the one stub-less import above."""

_ORT: Any = ort
"""The untyped runtime module, as Any: its API is Unknown to the typechecker."""

_SESSIONS: dict[tuple[str, str], InferenceSession] = {}
"""Loaded sessions, keyed ``(entry.id, model file's pin)``: one graph per entry."""

_TOKENIZERS: dict[tuple[str, str], Tokenizer] = {}
"""Parsed tokenizers, keyed ``(entry.id, tokenizer file's pin)``: one parse per entry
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
    # Padding side: the shipped tokenizer.json files declare no padding side,
    # so the adapter's right padding is deliberate — _pool("last") and
    # position_ids both assume it. Upstream's tokenizer_config left-padding
    # does not apply to the bare file loaded here.
    tokenizer = Tokenizer.from_file(str(path))
    # The wheel's stubs type these two calls' kwargs as Unknown; the
    # Any-typed alias takes the calls without a per-line ignore.
    configurable: Any = tokenizer
    configurable.enable_padding(pad_id=0, pad_token="[PAD]")
    configurable.enable_truncation(max_length=max_tokens)
    return tokenizer


def _pinned_file(entry: CatalogEntry, path: str) -> CatalogFile:
    """The entry's pin record for one of its own file paths.

    ``from_mapping`` guarantees ``model_file`` and ``tokenizer_file`` name
    members of ``files``, so the lookup cannot miss on a loaded entry.
    """
    return next(file for file in entry.files if file.path == path)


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


_FLOATING_TYPES = frozenset({"tensor(float)", "tensor(float16)", "tensor(double)"})
"""The ONNX tensor types that count as floating in the output choice below."""

_ARRAY_TYPES: dict[str, Any] = {
    "tensor(float)": np.float32,
    "tensor(float16)": np.float16,
    "tensor(double)": np.float64,
    "tensor(int64)": np.int64,
}
"""The ORT type strings an extra feed can be built for, as numpy dtypes."""


@dataclass(frozen=True)
class OutputChoice:
    """The output an embed run reads: its name, and whether it is the sentence itself."""

    name: str
    direct: bool


def _describe_shape(shape: Sequence[int | str] | None) -> str:
    """A shape as a refusal shows it: ``(1, 8)``, ``(batch, hidden)``, ``unknown``."""
    if shape is None:
        return "unknown"
    return "(" + ", ".join(str(dimension) for dimension in shape) + ")"


def _describe_outputs(specs: Sequence[tuple[str, Sequence[int | str] | None, str]]) -> str:
    """Every output as ``name=shape type`` — the refusal's complete inventory."""
    return ", ".join(
        f"{name}={_describe_shape(shape)} {type_name}" for name, shape, type_name in specs
    )


def _describe_inputs(specs: Sequence[tuple[str, Sequence[int | str] | None, str]]) -> str:
    """Every input as ``name=shape type`` — the refusal's complete inventory."""
    return ", ".join(
        f"{name}={_describe_shape(shape)} {type_name}" for name, shape, type_name in specs
    )


def _choose_output(
    specs: Sequence[tuple[str, Sequence[int | str] | None, str]],
    entry_id: str,
    dimensions: int,
    sentence_output: str | None,
) -> OutputChoice:
    """The output this entry's row selects, decided on session metadata alone.

    With a declaration, the named output must exist, be floating, rank 2 and
    exactly ``dimensions`` wide at a fixed last axis — then it is the sentence
    itself (``direct``). Without one, the single rank-3 floating output is the
    token states; rank-2 outputs beside it are ignored, zero or two candidates
    refuse. Every refusal names the entry, the declaration when one exists and
    every output as ``name=shape type`` — never a model name, only metadata.
    """
    described = _describe_outputs(specs)
    if sentence_output:
        spec = next((spec for spec in specs if spec[0] == sentence_output), None)
        if spec is None:
            raise RuntimeError(
                f"entry {entry_id}: declared sentence output {sentence_output} is missing;"
                f" outputs {described}"
            )
        name, shape, type_name = spec
        if shape is None or len(shape) != 2:
            raise RuntimeError(
                f"entry {entry_id}: declared sentence output {sentence_output} must have"
                f" rank 2 [batch, hidden], not {_describe_shape(shape)}; outputs {described}"
            )
        if type_name not in _FLOATING_TYPES:
            raise RuntimeError(
                f"entry {entry_id}: declared sentence output {sentence_output} must be a"
                f" floating output, not {type_name}; outputs {described}"
            )
        last = shape[-1]
        if isinstance(last, bool) or not isinstance(last, int):
            raise RuntimeError(
                f"entry {entry_id}: declared sentence output {sentence_output} needs a"
                f" fixed last dimension, not {_describe_shape(shape)}; outputs {described}"
            )
        if last != dimensions:
            raise RuntimeError(
                f"entry {entry_id}: declared sentence output {sentence_output} is {last}"
                f" wide, the entry declares {dimensions}; outputs {described}"
            )
        return OutputChoice(name=name, direct=True)
    candidates = [
        spec
        for spec in specs
        if spec[2] in _FLOATING_TYPES and spec[1] is not None and len(spec[1]) == 3
    ]
    if len(candidates) != 1:
        raise RuntimeError(
            f"entry {entry_id}: {len(candidates)} rank-3 floating outputs without a declared"
            f" sentence output, exactly one is selectable; outputs {described}"
        )
    return OutputChoice(name=candidates[0][0], direct=False)


def _concrete_cache_shape(
    shape: Sequence[int | str] | None, batch: int, *, input_name: str | None = None
) -> tuple[int, ...]:
    """One declared cache shape made concrete for a feed of ``batch`` rows.

    Dimension 0 resolves to ``batch`` when symbolic and passes through when
    static — a static ``1`` included: the caller advances one text at a time
    for such a session, so ``1`` is not refused here. A symbolic dimension
    whose name contains ``past`` (case-insensitive), and a static ``0`` at
    position 2 or later, resolve to the empty past length ``0``; every other
    static dimension passes through. Any other symbolic dimension, a ``None``
    shape, or a static dimension 0 that is neither ``batch`` nor ``1`` refuses
    naming the shape; the caller adds the input's name.

    When ``input_name`` names a past input, a static non-zero cache-length
    dimension refuses before that resolution: this adapter fabricates only
    an empty past, so passing a declared length through would hand the graph
    fabricated history its attention mask and position ids never cover. The
    cache-length dimension is the symbolic dim whose name contains ``past``
    when one exists, else the second-to-last dim (``[batch, kv_heads,
    cache_len, head_dim]`` at rank 4, index 1 at rank 3). A symbolic past
    dim or a static ``0`` there is not refused.
    """
    if shape is None:
        raise RuntimeError(f"cannot build a cache feed for shape {_describe_shape(shape)}")
    if input_name is not None and "past" in input_name.lower():
        cache_dim: int | str | None = next(
            (dim for dim in shape if isinstance(dim, str) and "past" in dim.lower()),
            shape[-2] if len(shape) >= 2 else None,
        )
        if isinstance(cache_dim, int) and not isinstance(cache_dim, bool) and cache_dim > 0:
            raise RuntimeError(
                f"cannot build a cache feed for shape {_describe_shape(shape)}: "
                f"past input {input_name} declares a static non-zero cache length"
                f" {cache_dim}, which cannot represent an empty past"
            )
    resolved: list[int] = []
    for position, dimension in enumerate(shape):
        if isinstance(dimension, bool):
            raise RuntimeError(f"cannot build a cache feed for shape {_describe_shape(shape)}")
        if isinstance(dimension, str):
            if position == 0:
                resolved.append(batch)
                continue
            if "past" in dimension.lower():
                resolved.append(0)
                continue
            raise RuntimeError(f"cannot build a cache feed for shape {_describe_shape(shape)}")
        if position == 0 and dimension != batch and dimension != 1:
            raise RuntimeError(f"cannot build a cache feed for shape {_describe_shape(shape)}")
        resolved.append(dimension)
    return tuple(resolved)


def _extra_feed(
    name: str, shape: Sequence[int | str] | None, type_name: str, batch: int, seq: int
) -> NDArray[Any]:
    """The feed for one declared input beyond ``input_ids``/``attention_mask``.

    ``position_ids`` is ``0..seq-1`` tiled over the batch; anything else is an
    empty array of the shape :func:`_concrete_cache_shape` resolves, in the
    dtype its type string names. An unknown type string or an unresolvable
    shape refuses naming the input, its shape and its type; the caller adds
    the entry and the whole input inventory, as ``_choose_output`` does.
    """
    if name == "position_ids":
        return np.tile(np.arange(seq, dtype=np.int64), (batch, 1))
    dtype = _ARRAY_TYPES.get(type_name)
    if dtype is None:
        raise RuntimeError(
            f"input {name} {_describe_shape(shape)}: unknown tensor type {type_name}"
        )
    try:
        concrete = _concrete_cache_shape(shape, batch, input_name=name)
    except RuntimeError as error:
        raise RuntimeError(f"input {name} {_describe_shape(shape)} {type_name}: {error}") from error
    return np.zeros(concrete, dtype=dtype)


class OnnxEmbeddingProvider:
    """One catalog entry, served from the model directory in this process."""

    def __init__(self, entry: CatalogEntry, model_dir: Path | None = None) -> None:
        self._entry = entry
        self._directory = model_dir if model_dir is not None else model_directory()
        self._session: InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None

    @classmethod
    def from_profile(cls, profile: EmbeddingProfile) -> OnnxEmbeddingProvider:
        """The provider an active profile row names, with its pin checked.

        The row is a snapshot: its ``model_revision`` is the graph file's
        sha256 when the profile was minted, and resolution must not serve
        another file just because the catalog's pin moved — a mismatch is
        the named ``embedding-not-configured`` refusal, and the fix is a
        new profile (build fact 3). An entry that has left the catalog
        refuses the same way, naming the model. Construction loads
        nothing: the session and the tokenizer fill on the first ``embed``,
        exactly as on the environment path.
        """
        entry = catalog_entry(profile.model)
        if entry is None:
            raise NotConfiguredError(
                ErrorCode.EMBEDDING_NOT_CONFIGURED,
                detail=(
                    f"model {profile.model!r} is not in the catalog;"
                    " create a profile for a listed entry"
                ),
            )
        pin = _pinned_file(entry, entry.model_file)
        if profile.model_revision != pin.sha256:
            raise NotConfiguredError(
                ErrorCode.EMBEDDING_NOT_CONFIGURED,
                detail=(
                    f"model_revision {profile.model_revision!r} does not match the"
                    f" catalog's pinned sha256 {pin.sha256} for {entry.model_file};"
                    " the profile is a snapshot — create a new one for the"
                    " entry's current file"
                ),
            )
        return cls(entry, model_directory())

    @property
    def batch_size(self) -> int:
        """The entry's batch size: how many texts ride one tokenize-and-run."""
        return self._entry.batch_size

    def describe(self) -> str:
        return f"onnx model={self._entry.id}"

    def configuration_problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready.

        One problem per missing pinned file, named by its path — a named
        entry without its download is a start refusal whether or not a
        manifest exists. A manifest missing beside present files is one too:
        the pins are the catalog's, so a download run — offline adoption
        included — is the named fix. And each manifest record that disagrees
        with its pin is named with the path, so a damaged install says which
        file to replace.
        """
        entry_dir = self._directory / self._entry.id
        problems: list[str] = []
        present: list[bool] = []
        for file in self._entry.files:
            here = (entry_dir / file.path).is_file()
            present.append(here)
            if not here:
                problems.append(f"{file.path} is missing under {entry_dir}")
        manifest_path = entry_dir / "manifest.json"
        if not manifest_path.is_file():
            if any(present):
                problems.append(
                    f"manifest.json is missing under {entry_dir};"
                    " a download run writes it (offline adoption works)"
                )
            return problems
        recorded = manifest_pins(manifest_path)
        if recorded is None:
            problems.append(f"manifest.json under {entry_dir} cannot be read as a manifest")
            return problems
        for file in self._entry.files:
            if file.path not in recorded:
                problems.append(f"the manifest does not record {file.path}")
            elif recorded[file.path] != (file.sha256, file.bytes):
                sha256, size = recorded[file.path]
                problems.append(
                    f"the manifest pins {file.path} at sha256 {sha256}, {size} bytes;"
                    f" the catalog pins sha256 {file.sha256}, {file.bytes} bytes"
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
        key = (self._entry.id, _pinned_file(self._entry, self._entry.model_file).sha256)
        session = _SESSIONS.get(key)
        if session is None:
            async with _CACHE_LOCK:
                session = _SESSIONS.get(key)
                if session is None:
                    path = self._directory / self._entry.id / self._entry.model_file
                    session = await asyncio.to_thread(_build_session, path)
                    _SESSIONS[key] = session
        self._session = session
        return session

    async def _tokenizer_for_embedding(self) -> Tokenizer:
        """The entry's tokenizer, from the process-wide cache or built once under the lock."""
        key = (self._entry.id, _pinned_file(self._entry, self._entry.tokenizer_file).sha256)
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

    def texts_for(self, texts: Sequence[str], role: Literal["passage", "query"]) -> list[str]:
        """The exact texts :meth:`embed` tokenizes for a role.

        The role's prefix applied once, an empty or whitespace-only text as one
        ``[UNK]`` token — the single source of the prefix rule. The embedding
        bench asks for these, so its cross-check reference embeds the same
        texts the primary path embeds and the cosines compare like with like.
        """
        prefix = self._entry.role_rules.get(role, "")
        return [f"{prefix}{text if text.strip() else '[UNK]'}" for text in texts]

    def _embed(
        self,
        texts: list[str],
        role: Literal["passage", "query"],
        session: InferenceSession,
        tokenizer: Tokenizer,
    ) -> list[list[float]]:
        """Tokenize, run and embed, batch by batch, in the caller's order.

        The output choice is made once from the session's metadata before the
        first run: a declared sentence output rides through unchanged, the
        token path pools and normalises per the entry's rule. Every declared
        input is fed: ``input_ids`` and ``attention_mask`` always,
        ``position_ids`` when declared, and every other declared input
        through :func:`_extra_feed` at this slice's actual row count. A cache
        input declaring a static leading dimension of ``1`` advances one text
        at a time instead of the entry's batch.
        """
        specs: list[tuple[str, Sequence[int | str] | None, str]] = [
            (output.name, output.shape, output.type) for output in session.get_outputs()
        ]
        choice = _choose_output(
            specs, self._entry.id, self._entry.dimensions, self._entry.sentence_output
        )
        input_specs: list[tuple[str, Sequence[int | str] | None, str]] = [
            (node.name, node.shape, node.type) for node in session.get_inputs()
        ]
        described_inputs = _describe_inputs(input_specs)
        single_row = False
        if self._entry.batch_size > 1:
            for name, shape, _type_name in input_specs:
                if name in ("input_ids", "attention_mask", "position_ids"):
                    continue
                if (
                    shape
                    and isinstance(shape[0], int)
                    and not isinstance(shape[0], bool)
                    and shape[0] == 1
                ):
                    single_row = True
                    break
        batch_size = 1 if single_row else self._entry.batch_size
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            encodings = tokenizer.encode_batch(self.texts_for(batch, role))
            input_ids = np.array([encoding.ids for encoding in encodings], dtype=np.int64)
            attention_mask = np.array(
                [encoding.attention_mask for encoding in encodings], dtype=np.int64
            )
            feeds: dict[str, Any] = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
            }
            for name, shape, type_name in input_specs:
                if name in feeds:
                    continue
                try:
                    feeds[name] = _extra_feed(
                        name, shape, type_name, len(batch), input_ids.shape[1]
                    )
                except RuntimeError as error:
                    raise RuntimeError(
                        f"entry {self._entry.id}: {error}; inputs {described_inputs}"
                    ) from error
            outputs: list[Any] = session.run([choice.name], feeds)
            if choice.direct:
                vectors.extend(np.asarray(outputs[0], dtype=np.float32).tolist())
            else:
                hidden: NDArray[np.float32] = np.asarray(outputs[0], dtype=np.float32)
                pooled = _pool(hidden, attention_mask, self._entry.pooling)
                for vector in pooled:
                    vectors.append(
                        _l2_normalized(vector) if self._entry.normalize else vector.tolist()
                    )
        return vectors
