"""The onnx adapter: a catalog model embeds in-process, by the entry's rules.

The tiny model is a committed test asset (``app/kernel/testing/assets/tiny-embedder``):
an 8-dimensional gather graph and a WordLevel tokenizer, generated once. The env
tier's ``onnx`` map entry is production (Task 6): ``_from_catalog`` in
``app/kernel/embeddings/__init__.py`` resolves ``NARRE_EMBEDDING_MODEL``, so
every env-riding test here runs against the real map. The test catalog stands in
for the shipped one because its entries carry no ``tiny-embedder-test`` — an
environment override, not a simulated piece of the app.
"""

import dataclasses
import json
import math
import shutil
from collections.abc import Generator, Iterator  # noqa: TC003
from pathlib import Path

import pytest

from app.kernel.configuration import validate_configuration
from app.kernel.embeddings import get_embedding_provider_from_environment
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings.catalog import CatalogEntry, load_catalog
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.testing.vendor import EmbeddingsVendor
from app.kernel.testing.vendor import embeddings_vendor as vendor_embeddings

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"
SENTENCE_ASSETS = (
    Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-sentence-embedder"
)
MULTIFILE_ASSETS = (
    Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-multifile-embedder"
)
KV_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-kv-embedder"


def write_manifest(entry_dir: Path, entry: CatalogEntry) -> None:
    """The downloader's manifest, exactly what ``entry_state`` verifies against."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"path": file.path, "sha256": file.sha256, "bytes": file.bytes}
                    for file in entry.files
                ]
            }
        ),
        encoding="utf-8",
    )


def _install_tiny(entry: CatalogEntry, directory: Path, assets: Path = TINY_ASSETS) -> CatalogEntry:
    """The committed tiny assets under ``<directory>/<entry.id>/``, manifest included."""
    entry_dir = directory / entry.id
    entry_dir.mkdir(parents=True, exist_ok=True)
    for file in entry.files:
        shutil.copy(assets / file.path, entry_dir / file.path)
    write_manifest(entry_dir, entry)
    return entry


@pytest.fixture
def env_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test catalog as the one the environment names.

    The production map entry resolves ``NARRE_EMBEDDING_MODEL`` through the
    catalog, and the shipped one carries no ``tiny-embedder-test`` — this
    override is the test environment, not a simulated piece of the app.
    """
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))


@pytest.fixture
def tmp_model_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env_catalog: None) -> Path:
    """The model directory the env tier reads: ``NARRE_MODEL_DIR`` at a tmp path."""
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def tiny_installed(entry: CatalogEntry, tmp_model_dir: Path) -> CatalogEntry:
    """The tiny entry's files under the model directory: a completed download."""
    return _install_tiny(entry, tmp_model_dir)


@pytest.fixture
def embeddings_vendor() -> Generator[EmbeddingsVendor]:
    """The embeddings stand-in as a fixture, the way the env-tier test names it."""
    with vendor_embeddings() as vendor:
        yield vendor


@pytest.fixture(autouse=True)
def clear_sessions() -> Iterator[None]:
    """No session and no tokenizer survive a test: pytest-randomly's order cannot warm one in."""
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    yield
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test


@pytest.fixture
def entry() -> CatalogEntry:
    return load_catalog(TEST_CATALOG).entries[0]


@pytest.fixture
def multifile_entry() -> CatalogEntry:
    """The test catalog's external-data row: the graph plus its weight file."""
    entries = load_catalog(TEST_CATALOG).entries
    return next(candidate for candidate in entries if candidate.id == "tiny-multifile-test")


@pytest.fixture
def entry_with_rules(entry: CatalogEntry) -> CatalogEntry:
    """The entry with both role prefixes and no normalization: the prefix test's.

    The query prefix carries ``t0``, a word the tiny vocab knows: an empty
    query then rides prefix + ``[UNK]`` to two tokens whose mean differs from
    the bare ``[UNK]`` vector, so a dropped prefix fails the witness — a
    prefix outside the vocab would tokenize both sides to the same
    ``[UNK]``s and hide the drop.
    """
    return dataclasses.replace(entry, role_rules={"query": "t0 ", "passage": ""}, normalize=False)


@pytest.fixture
def sentence_entry() -> CatalogEntry:
    """The declared-output entry of the test catalog: ``tiny-sentence-test``."""
    entries = load_catalog(TEST_CATALOG).entries
    return next(candidate for candidate in entries if candidate.id == "tiny-sentence-test")


@pytest.fixture
def sentence_provider(sentence_entry: CatalogEntry, tmp_path: Path) -> OnnxEmbeddingProvider:
    """The declared-output entry installed and served from ``tmp_path``."""
    return OnnxEmbeddingProvider(
        _install_tiny(sentence_entry, tmp_path, assets=SENTENCE_ASSETS), tmp_path
    )


@pytest.fixture
def kv_entry() -> CatalogEntry:
    """The KV-shaped entry of the test catalog: ``tiny-kv-test``."""
    entries = load_catalog(TEST_CATALOG).entries
    return next(candidate for candidate in entries if candidate.id == "tiny-kv-test")


@pytest.fixture
def kv_provider(kv_entry: CatalogEntry, tmp_path: Path) -> OnnxEmbeddingProvider:
    """The KV-shaped entry installed and served from ``tmp_path``."""
    return OnnxEmbeddingProvider(_install_tiny(kv_entry, tmp_path, assets=KV_ASSETS), tmp_path)


@pytest.fixture
def provider(entry: CatalogEntry, tmp_path: Path) -> OnnxEmbeddingProvider:
    return OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)


async def test_the_tiny_model_embeds_at_eight_dimensions_in_order(
    provider: OnnxEmbeddingProvider,
) -> None:
    vectors = await provider.embed(["t1 t2", "t3 t4 t5"], role="passage")
    assert [len(v) for v in vectors] == [8, 8]
    assert all(abs(sum(x * x for x in v) - 1.0) < 1e-5 for v in vectors)  # normalized


async def test_an_empty_text_embeds_as_one_unknown_token(
    provider: OnnxEmbeddingProvider,
) -> None:
    empty = (await provider.embed([""], role="passage"))[0]
    unknown = (await provider.embed(["[UNK]"], role="passage"))[0]
    assert empty == unknown and not any(math.isnan(value) for value in empty)


async def test_a_whitespace_only_text_embeds_as_one_unknown_token(
    provider: OnnxEmbeddingProvider,
) -> None:
    blank = (await provider.embed(["   "], role="passage"))[0]
    unknown = (await provider.embed(["[UNK]"], role="passage"))[0]
    assert blank == unknown and not any(math.isnan(value) for value in blank)


async def test_the_three_pooling_rules_differ_on_one_sequence(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry, tmp_path)
    sequence = ["t1 t2 t3"]
    vectors = {
        pooling: (
            await OnnxEmbeddingProvider(
                dataclasses.replace(entry, pooling=pooling, normalize=False), tmp_path
            ).embed(sequence)
        )[0]
        for pooling in ("cls", "mean", "last")
    }
    assert len({tuple(vector) for vector in vectors.values()}) == 3


async def test_the_three_pooling_rules_differ_on_a_padded_batch(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry, tmp_path)
    batch = ["t1 t2 t3 t4 t5", "t1"]  # one batch: the short row pads to the long one
    vectors = {
        pooling: (
            await OnnxEmbeddingProvider(
                dataclasses.replace(entry, pooling=pooling), tmp_path
            ).embed(batch)
        )
        for pooling in ("cls", "mean", "last")
    }
    first_row = {pooling: pooled[0] for pooling, pooled in vectors.items()}
    assert len({tuple(vector) for vector in first_row.values()}) == 3
    assert all(abs(sum(x * x for x in v) - 1.0) < 1e-5 for v in first_row.values())
    # The padded row carries one real token: last stays on the non-pad position and
    # mean's count is the mask's — so all three rules land on the same vector.
    assert vectors["cls"][1] == vectors["mean"][1] == vectors["last"][1]
    # The mask-count denominator, unpinned: normalize=True would rescale both
    # shapes to unit length and hide a sequence-length denominator, so the raw
    # mean must already agree across the two batch shapes — a denominator that
    # counts pads would divide the padded row by five and this one by one.
    raw_mean = OnnxEmbeddingProvider(
        dataclasses.replace(entry, pooling="mean", normalize=False), tmp_path
    )
    padded_short_row = (await raw_mean.embed(batch))[1]
    unpadded_single = (await raw_mean.embed([batch[1]]))[0]
    assert padded_short_row == unpadded_single


async def test_batches_follow_the_entry_and_keep_the_order(
    provider: OnnxEmbeddingProvider,
) -> None:
    vectors = await provider.embed([f"t{i}" for i in range(10)])
    assert len(vectors) == 10 and vectors[3] != vectors[4]


async def test_the_role_prefix_is_applied_once_per_role(
    entry_with_rules: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry_with_rules, tmp_path)  # same id/sha: only rules replaced
    provider = OnnxEmbeddingProvider(entry_with_rules, tmp_path)
    query = (await provider.embed(["t1"], role="query"))[0]
    passage = (await provider.embed(["t1"], role="passage"))[0]
    double_prefix = (await provider.embed(["t0 t1"], role="passage"))[0]
    assert query != passage and query == double_prefix


async def test_an_empty_query_rides_its_prefix_and_one_unknown_token(
    entry_with_rules: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry_with_rules, tmp_path)
    provider = OnnxEmbeddingProvider(entry_with_rules, tmp_path)
    empty_query = (await provider.embed([""], role="query"))[0]
    explicit = (await provider.embed(["t0 [UNK]"], role="passage"))[0]
    # Two tokens by design: the prefix rides once, and the [UNK] substitution
    # is what keeps the zero-length sequence from pooling to the zero vector.
    # ``t0`` is in the vocab, so the prefixed side pools t0 and [UNK] — a
    # dropped prefix would pool [UNK] alone and fail the equality.
    assert empty_query == explicit


async def test_a_declared_sentence_output_is_returned_unchanged(
    sentence_provider: OnnxEmbeddingProvider,
) -> None:
    """The graph's own ``[batch, 8]`` output rides through, unpooled and unnormalized.

    ``"t1 t2"`` sums to ``weights[id(t1)] + weights[id(t2)]`` = [56, 58, ..., 70],
    the graph's own masked sum over the sequence. The vector is deliberately not
    unit length: a pooled or L2-normalised vector fails both assertions.
    """
    vector = (await sentence_provider.embed(["t1 t2"]))[0]
    assert vector == pytest.approx(list(range(56, 72, 2)))
    assert abs(sum(v * v for v in vector) ** 0.5 - 1.0) > 1e-3


async def test_an_undeclared_rank_2_auxiliary_is_ignored(
    sentence_entry: CatalogEntry, tmp_path: Path
) -> None:
    """Granite's shape: the graph carries a rank-2 output, the row does not declare it.

    The adapter must pool ``hidden_states`` (mean) and L2-normalise it —
    [28, ..., 35] / norm, never the declared sum [56, ..., 70].
    """
    entry = dataclasses.replace(sentence_entry, sentence_output=None)
    _install_tiny(entry, tmp_path, assets=SENTENCE_ASSETS)
    vector = (await OnnxEmbeddingProvider(entry, tmp_path).embed(["t1 t2"]))[0]
    mean = [28 + i for i in range(8)]
    norm = sum(value * value for value in mean) ** 0.5
    assert vector == pytest.approx([value / norm for value in mean], rel=1e-5)
    assert sum(value * value for value in vector) == pytest.approx(1.0)


async def test_the_kv_shaped_tiny_model_embeds_last_token_positions(
    kv_provider: OnnxEmbeddingProvider,
) -> None:
    """The KV graph embeds at the entry's last-token positions, load-bearing.

    Vocab ids ``t1``=3, ``t2``=4, ``t3``=5 and ``[UNK]``=1; the row for a
    token is ``arange(32 * 8).reshape(32, 8) / 8`` and the graph adds
    ``position * arange(8) * 0.01``, so ``position_ids`` is load-bearing:
    omitting or zeroing it changes the vectors and fails these. ``"t3"``
    sits at position 0, so its vector is the bare row 5 normalised;
    ``"t1 t2"`` pools its last token ``t2`` at position 1 — row 4 plus one
    times the scale. The blank text becomes the literal ``[UNK]``, which
    this WordLevel tokenizer encodes as three ``[UNK]`` tokens, so it pools
    row 1 at position 2 — the blank-text ``[UNK]`` path. The three texts at
    ``batch_size`` 2 also pin the partial final slice: the one-row slice
    embeds in order after the full slice. What this does not pin: a cache
    fed at ``entry.batch_size`` — ORT accepts that on the symbolic batch
    dim, so a cache-batch mismatch is not detectable through this graph.
    """
    vectors = await kv_provider.embed(["t1 t2", "t3", ""], role="passage")
    assert [len(vector) for vector in vectors] == [8, 8, 8]
    assert all(abs(sum(x * x for x in vector) - 1.0) < 1e-5 for vector in vectors)

    def expected(token_id: int, position: int) -> list[float]:
        raw = [(token_id * 8 + column) / 8 + position * column * 0.01 for column in range(8)]
        norm = sum(value * value for value in raw) ** 0.5
        return [value / norm for value in raw]

    assert vectors[0] == pytest.approx(expected(4, 1), rel=1e-5)
    assert vectors[1] == pytest.approx(expected(5, 0), rel=1e-5)
    assert vectors[2] == pytest.approx(expected(1, 2), rel=1e-5)


def test_the_cache_shape_resolver_names_what_it_cannot_build() -> None:
    """Symbolic batch and past dims resolve, and a static leading 1 passes through.

    Other symbolic dims, a static leading dim that is neither the batch nor
    1, and a missing shape refuse by shape.
    """
    concrete = onnx_embeddings._concrete_cache_shape  # pyright: ignore[reportPrivateUsage]
    extra_feed = onnx_embeddings._extra_feed  # pyright: ignore[reportPrivateUsage]
    assert concrete(["batch", 2, "past", 4], 2) == (2, 2, 0, 4)
    assert concrete(["batch", 2, 0, 4], 2) == (2, 2, 0, 4)
    assert concrete([1, 2, "past", 4], 4) == (1, 2, 0, 4)
    with pytest.raises(RuntimeError, match=r"\(batch, mystery\)"):
        concrete(["batch", "mystery"], 2)
    with pytest.raises(RuntimeError, match=r"\(3, 2\)"):
        concrete([3, 2], 2)
    with pytest.raises(RuntimeError, match="unknown"):
        concrete(None, 2)
    assert extra_feed("position_ids", ["batch", "seq"], "tensor(int64)", 2, 3).tolist() == [
        [0, 1, 2],
        [0, 1, 2],
    ]
    assert extra_feed(
        "past_key_values.0.key", ["batch", 2, "past", 4], "tensor(float)", 2, 3
    ).shape == (2, 2, 0, 4)
    with pytest.raises(RuntimeError, match="mystery"):
        extra_feed("mystery", ["batch", "seq"], "tensor(float)", 2, 3)
    with pytest.raises(RuntimeError, match=r"tensor\(bfloat16\)"):
        extra_feed("past_key_values.0.key", ["batch", 2], "tensor(bfloat16)", 2, 3)


def test_a_past_input_declaring_a_static_nonzero_cache_length_is_refused() -> None:
    """A past input demanding history refuses by name; an empty past still builds.

    Fabricating zeros at a declared cache length would run the graph with
    history its attention mask and position ids never cover, so a static
    non-zero cache length is refused. A symbolic ``past`` dim and a static
    ``0`` both resolve to the empty past, and a non-past input is untouched.
    """
    extra_feed = onnx_embeddings._extra_feed  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(RuntimeError, match=r"past_key_values\.0\.key"):
        extra_feed("past_key_values.0.key", ["batch", 8, 16, 128], "tensor(float)", batch=2, seq=4)
    with pytest.raises(RuntimeError, match=r"past_key_values\.0\.key"):
        extra_feed("past_key_values.0.key", ["batch", 16, 128], "tensor(float)", batch=2, seq=4)
    symbolic = extra_feed(
        "past_key_values.0.key", ["batch", 8, "past", 128], "tensor(float)", batch=2, seq=4
    )
    assert symbolic.shape == (2, 8, 0, 128)
    assert str(symbolic.dtype) == "float32"
    empty = extra_feed(
        "past_key_values.0.key", ["batch", 8, 0, 128], "tensor(float)", batch=2, seq=4
    )
    assert empty.shape == (2, 8, 0, 128)
    assert extra_feed("other_input", ["batch", 8, 16, 128], "tensor(float)", 2, 4).shape == (
        2,
        8,
        16,
        128,
    )


def test_a_declared_name_that_is_not_an_output_is_refused_by_name() -> None:
    """A declared name the graph does not carry names itself in the refusal."""
    specs = [("hidden_states", (1, 2, 8), "tensor(float)")]
    with pytest.raises(RuntimeError, match="sentence_embedding"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, "sentence_embedding"
        )


def test_a_declared_output_of_rank_3_is_refused_by_name() -> None:
    """A rank-3 output under a sentence declaration is a named rank refusal."""
    specs = [("hidden_states", (1, 2, 8), "tensor(float)")]
    with pytest.raises(RuntimeError, match="rank"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, "hidden_states"
        )


def test_a_declared_output_of_another_type_is_refused_by_name() -> None:
    """Only a floating type counts as a sentence output; an int64 one refuses."""
    specs = [("sentence_embedding", (1, 8), "tensor(int64)")]
    with pytest.raises(RuntimeError, match="float"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, "sentence_embedding"
        )


def test_a_declared_output_width_that_contradicts_the_entry_is_refused() -> None:
    """A fixed last dimension off the entry's width refuses, naming the width."""
    specs = [("sentence_embedding", (1, 9), "tensor(float)")]
    with pytest.raises(RuntimeError, match="9"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, "sentence_embedding"
        )


def test_a_declared_output_with_a_symbolic_width_is_refused() -> None:
    """A symbolic last dimension hides the width, so it refuses by name."""
    specs = [("sentence_embedding", ("batch", "hidden"), "tensor(float)")]
    with pytest.raises(RuntimeError, match="sentence_embedding"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, "sentence_embedding"
        )


def test_two_rank_3_outputs_without_a_declaration_are_refused_by_name() -> None:
    """Without a declaration exactly one rank-3 floating output is selectable."""
    specs = [("a", (1, 2, 8), "tensor(float)"), ("b", (1, 2, 8), "tensor(float)")]
    with pytest.raises(RuntimeError, match="tiny-sentence-test"):
        onnx_embeddings._choose_output(  # pyright: ignore[reportPrivateUsage]
            specs, "tiny-sentence-test", 8, None
        )


async def test_a_ready_manifest_over_missing_files_is_a_named_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    write_manifest(tmp_path / entry.id, entry)
    provider = OnnxEmbeddingProvider(entry, tmp_path)
    assert any("model.onnx" in problem for problem in provider.configuration_problems())


def test_a_manifest_pin_that_differs_from_the_files_is_a_named_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry, tmp_path)
    wrong = dataclasses.replace(
        entry,
        files=tuple(
            dataclasses.replace(file, sha256="0" * 64) if file.path == entry.model_file else file
            for file in entry.files
        ),
    )
    write_manifest(tmp_path / entry.id, wrong)
    provider = OnnxEmbeddingProvider(entry, tmp_path)
    assert any("sha256" in problem for problem in provider.configuration_problems())


def test_a_missing_model_file_without_a_manifest_is_a_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    provider = OnnxEmbeddingProvider(entry, tmp_path)  # no manifest, no file
    assert any("model.onnx" in problem for problem in provider.configuration_problems())


def test_every_missing_file_is_named(multifile_entry: CatalogEntry, tmp_path: Path) -> None:
    """The external-data row names every file it is missing, path by path.

    A graph whose weights sit in ``model.onnx_data`` is not configured by the
    graph file alone: the refusal carries the whole set, so a half-copied
    hand placement is named for what it lacks.
    """
    provider = OnnxEmbeddingProvider(multifile_entry, tmp_path)
    problems = provider.configuration_problems()
    assert {"model.onnx", "model.onnx_data", "tokenizer.json"} <= {
        word for problem in problems for word in problem.split()
    }


def test_a_missing_manifest_beside_present_files_is_named(
    multifile_entry: CatalogEntry, tmp_path: Path
) -> None:
    """Files present, manifest gone: the problem names ``manifest.json``.

    The named fix is a download run — it needs no source, because the run
    adopts the present files by hashing them against the catalog's pins.
    """
    entry_dir = tmp_path / multifile_entry.id
    entry_dir.mkdir()
    for file in multifile_entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    provider = OnnxEmbeddingProvider(multifile_entry, tmp_path)
    problems = provider.configuration_problems()
    assert any("manifest.json" in problem for problem in problems)


async def test_the_multifile_graph_loads_only_with_its_data_file_beside_it(
    multifile_entry: CatalogEntry, tmp_path: Path
) -> None:
    """The external-data proof: the graph runs with its weight file, and only then.

    The tiny multi-file graph keeps its weights in ``model.onnx_data``; the
    session loads and embeds only when that file sits beside the graph at its
    pinned path — the shape every onnx-community external-data row installs.
    With the data file gone, the provider refuses at start, naming it.
    """
    provider = OnnxEmbeddingProvider(
        _install_tiny(multifile_entry, tmp_path, assets=MULTIFILE_ASSETS), tmp_path
    )
    vectors = await provider.embed(["t1"])
    assert len(vectors[0]) == 8 and any(value != 0.0 for value in vectors[0])
    (tmp_path / multifile_entry.id / "model.onnx_data").unlink()
    with pytest.raises(NotConfiguredError) as raised:
        await OnnxEmbeddingProvider(multifile_entry, tmp_path).embed(["t1"])
    assert raised.value.code is ErrorCode.EMBEDDING_NOT_CONFIGURED
    assert "model.onnx_data" in str(raised.value)


def test_a_named_model_without_a_download_refuses_at_start(
    entry: CatalogEntry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_catalog: None
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match=r"model\.onnx"):
        validate_configuration()


async def test_a_deleted_model_file_is_a_named_request_error(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    provider = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    (tmp_path / entry.id / entry.model_file).unlink()
    with pytest.raises(NotConfiguredError) as raised:
        await provider.embed(["t1"])
    assert raised.value.code is ErrorCode.EMBEDDING_NOT_CONFIGURED
    assert "model.onnx" in str(raised.value)


async def test_the_model_loads_once_and_lazily(provider: OnnxEmbeddingProvider) -> None:
    assert provider._session is None  # pyright: ignore[reportPrivateUsage]  laziness is the pin
    await provider.embed(["t1"])
    assert provider._session is not None  # pyright: ignore[reportPrivateUsage]  laziness is the pin


async def test_two_providers_share_one_session(entry: CatalogEntry, tmp_path: Path) -> None:
    first = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    second = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    await first.embed(["t1"])
    await second.embed(["t1"])
    assert first._session is second._session  # pyright: ignore[reportPrivateUsage]  sharing is the pin


async def test_two_providers_share_one_tokenizer(entry: CatalogEntry, tmp_path: Path) -> None:
    first = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    second = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    await first.embed(["t1"])
    await second.embed(["t1"])
    assert (
        first._tokenizer is second._tokenizer  # pyright: ignore[reportPrivateUsage]  sharing is the pin
    )


def test_validate_configuration_does_not_load_the_model(
    entry: CatalogEntry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_catalog: None
) -> None:
    _install_tiny(entry, tmp_path)
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    validate_configuration()
    assert onnx_embeddings._SESSIONS == {}  # pyright: ignore[reportPrivateUsage]  not loading is the pin


def test_a_downloaded_entry_alone_serves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_model_dir: Path, tiny_installed: CatalogEntry
) -> None:
    monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    assert get_embedding_provider_from_environment() is None


def test_the_env_entry_onnx_serves_the_named_catalog_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_model_dir: Path, tiny_installed: CatalogEntry
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "tiny-embedder-test")
    provider = get_embedding_provider_from_environment()
    assert isinstance(provider, OnnxEmbeddingProvider) and provider.describe() == (
        "onnx model=tiny-embedder-test"
    )


def test_onnx_without_a_model_name_refuses_by_name(
    monkeypatch: pytest.MonkeyPatch, tmp_model_dir: Path
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL"):
        get_embedding_provider_from_environment()


def test_the_unknown_model_refusal_names_exactly_the_catalogs_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_model_dir: Path, env_catalog: None
) -> None:
    """The refusal's known list is the active catalog's own ids, never a copy.

    The catalog churns — Task 9 adds and retires entries — so a hardcoded list
    would go stale and the refusal would lie about what is known.
    """
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "no-such-entry")
    with pytest.raises(RuntimeError) as raised:
        get_embedding_provider_from_environment()
    known = str(raised.value).split("; known: ", 1)[1].split(", ")
    assert known == [entry.id for entry in load_catalog().entries]


def test_the_env_entry_wins_over_a_downloaded_entry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_model_dir: Path,
    tiny_installed: CatalogEntry,
    embeddings_vendor: EmbeddingsVendor,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", embeddings_vendor.base_url)
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "vendor")
    provider = get_embedding_provider_from_environment()
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
