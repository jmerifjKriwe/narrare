"""The onnx adapter: a catalog model embeds in-process, by the entry's rules.

The tiny model is a committed test asset (``app/kernel/testing/assets/tiny-embedder``):
an 8-dimensional gather graph and a WordLevel tokenizer, generated once. The env
tier's ``onnx`` map entry is Task 6's; until it lands, the targeted
``onnx_env_entry`` fixture registers the stand-in builder for the tests that ride
the environment — the map registration is the only simulated piece (controller
ruling on this task's NEEDS_CONTEXT, 2026-12-04).
"""

import dataclasses
import json
import math
import shutil
from collections.abc import Iterator  # noqa: TC003
from os import environ
from pathlib import Path

import pytest

from app.kernel.configuration import validate_configuration
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings.catalog import CatalogEntry, catalog_entry, load_catalog, model_dir
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.errors import ErrorCode, NotConfiguredError

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"


def write_manifest(entry_dir: Path, entry: CatalogEntry) -> None:
    """The downloader's manifest, exactly what ``entry_state`` verifies against."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    (entry_dir / "manifest.json").write_text(json.dumps({"sha256": entry.sha256}), encoding="utf-8")


def _install_tiny(entry: CatalogEntry, directory: Path) -> CatalogEntry:
    """The committed tiny assets under ``<directory>/<entry.id>/``, manifest included."""
    entry_dir = directory / entry.id
    entry_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(TINY_ASSETS / entry.file, entry_dir / entry.file)
    shutil.copy(TINY_ASSETS / entry.tokenizer_file, entry_dir / entry.tokenizer_file)
    write_manifest(entry_dir, entry)
    return entry


def _from_catalog() -> OnnxEmbeddingProvider:
    """The env tier's builder, exactly as task-6-brief.md defines ``_from_catalog``.

    Task 6 moves this body into ``app/kernel/embeddings/__init__.py`` unchanged
    (controller ruling of 2026-12-04): read ``NARRE_EMBEDDING_MODEL``, refuse by
    name when it is empty or unknown, else build the provider against the model
    directory. Until that landing this test-side stand-in is the registration
    the env-riding tests use — deliberately targeted, not autouse, so Task 6's
    own tests still meet the real map and its RED ("unknown to the map") survives.
    """
    entry_id = environ.get("NARRE_EMBEDDING_MODEL", "").strip()
    entry = catalog_entry(entry_id) if entry_id else None
    if entry is None:
        known = ", ".join(known.id for known in load_catalog().entries)
        raise RuntimeError(f"NARRE_EMBEDDING_MODEL must name a catalog entry; known: {known}")
    return OnnxEmbeddingProvider(entry, model_dir())


def install_onnx_env_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The env tier's one simulated piece: the map registration.

    Everything downstream — ``_from_catalog``'s shape, the provider, the start
    validation, the request path — is production. The test catalog rides along
    because the shipped one does not carry ``tiny-embedder-test``.
    """
    from app.kernel.embeddings import EMBEDDING_PROVIDERS

    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    monkeypatch.setitem(EMBEDDING_PROVIDERS, "onnx", _from_catalog)


@pytest.fixture
def onnx_env_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The targeted env-tier stand-in, only for the tests that ride the environment."""
    install_onnx_env_entry(monkeypatch)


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


async def test_a_ready_manifest_over_missing_files_is_a_named_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    write_manifest(tmp_path / entry.id, entry)
    provider = OnnxEmbeddingProvider(entry, tmp_path)
    assert any("model.onnx" in problem for problem in provider.configuration_problems())


def test_a_manifest_whose_sha256_differs_from_the_pin_is_a_named_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    _install_tiny(entry, tmp_path)
    write_manifest(tmp_path / entry.id, dataclasses.replace(entry, sha256="0" * 64))
    provider = OnnxEmbeddingProvider(entry, tmp_path)
    assert any("sha256" in problem for problem in provider.configuration_problems())


def test_a_missing_model_file_without_a_manifest_is_a_problem(
    entry: CatalogEntry, tmp_path: Path
) -> None:
    provider = OnnxEmbeddingProvider(entry, tmp_path)  # no manifest, no file
    assert any("model.onnx" in problem for problem in provider.configuration_problems())


def test_a_named_model_without_a_download_refuses_at_start(
    entry: CatalogEntry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, onnx_env_entry: None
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
    (tmp_path / entry.id / entry.file).unlink()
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
    entry: CatalogEntry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, onnx_env_entry: None
) -> None:
    _install_tiny(entry, tmp_path)
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    validate_configuration()
    assert onnx_embeddings._SESSIONS == {}  # pyright: ignore[reportPrivateUsage]  not loading is the pin
