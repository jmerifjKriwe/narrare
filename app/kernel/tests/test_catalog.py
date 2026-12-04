"""The app-owned embedding catalog and the model directory it fills.

The catalog is read on every call so a per-test ``NARRE_EMBEDDING_CATALOG``
override is honoured, a broken catalog refuses by the field that is wrong, and
the image declares the directory the downloader fills — the listing and the
downloader can only be as honest as the file they read.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.kernel.embeddings.catalog import (
    CatalogEntry,
    catalog_entry,
    entry_state,
    load_catalog,
    model_dir,
)

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"


def write_catalog(tmp_path: Path, duplicate: bool = False, **overrides: Any) -> Path:
    """A one-entry catalog shaped like the test catalog; the overrides break it."""
    entry: dict[str, object] = {
        "id": "tiny-embedder-test",
        "repo": "test/tiny-embedder",
        "file": "model.onnx",
        "tokenizer_file": "tokenizer.json",
        "tokenizer_sha256": "",
        "tokenizer_bytes": 0,
        "sha256": "",
        "bytes": 0,
        "dimensions": 8,
        "pooling": "mean",
        "normalize": True,
        "role_rules": {},
        "max_tokens": 16,
        "batch_size": 4,
        "license_id": "test",
        "license_requires_acceptance": False,
        "languages": ["de"],
    }
    entry.update(overrides)
    entries: list[dict[str, object]] = [entry]
    if duplicate:
        entries.append(dict(entry))
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"catalog_version": 1, "entries": entries}), encoding="utf-8")
    return path


def test_the_shipped_catalog_names_exactly_three_entries_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    catalog = load_catalog()
    assert catalog.version == 1
    assert [entry.id for entry in catalog.entries] == [
        "granite-embedding-278m",
        "embeddinggemma-300m",
        "qwen3-embedding-0.6b",
    ]


def test_the_gemma_role_rules_are_the_model_cards_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The card's retrieval prefixes, character for character.

    A wrong prefix silently degrades retrieval. The brief's quoted forms were
    approximations; the EmbeddingGemma model card pins the exact strings — its
    Prompt Instructions section and both its code examples prepend
    ``task: search result | query: `` to queries and ``title: none | text: ``
    to documents (cited with URL and access date in the task report).
    """
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    gemma = catalog_entry("embeddinggemma-300m", load_catalog().entries)
    assert gemma is not None
    assert gemma.role_rules == {
        "passage": "title: none | text: ",
        "query": "task: search result | query: ",
    }


def test_the_test_catalog_loads_by_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    catalog = load_catalog()
    entry = catalog_entry("tiny-embedder-test", catalog.entries)
    assert entry is not None
    assert entry.dimensions == 8 and entry.pooling == "mean" and entry.batch_size == 4


@pytest.mark.parametrize(
    ("field", "value"),
    [("batch_size", 0), ("dimensions", 0), ("id", ""), ("pooling", "max")],
)
def test_a_broken_catalog_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    write_catalog(tmp_path, **{field: value})
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=field):
        load_catalog()


def test_a_catalog_without_entries_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "catalog.json").write_text('{"catalog_version": 1}', encoding="utf-8")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="entries"):
        load_catalog()


def test_a_duplicate_id_refuses_by_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_catalog(tmp_path, duplicate=True)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="duplicate"):
        load_catalog()


def test_the_model_directory_defaults_to_the_user_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NARRE_MODEL_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert model_dir() == tmp_path / "narrare" / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path / "models"))
    assert model_dir() == tmp_path / "models"


def entry_for_state(**overrides: Any) -> CatalogEntry:
    """The test entry with a pinned checksum, for state checks."""
    base: dict[str, object] = {
        "id": "tiny-embedder-test",
        "repo": "test/tiny-embedder",
        "file": "model.onnx",
        "tokenizer_file": "tokenizer.json",
        "tokenizer_sha256": "",
        "tokenizer_bytes": 0,
        "sha256": "aa11",
        "bytes": 2,
        "dimensions": 8,
        "pooling": "mean",
        "normalize": True,
        "role_rules": {},
        "max_tokens": 16,
        "batch_size": 4,
        "license_id": "test",
        "license_requires_acceptance": False,
        "languages": ["de"],
    }
    base.update(overrides)
    return CatalogEntry.from_mapping(base)


def test_an_entry_without_a_download_is_absent(tmp_path: Path) -> None:
    assert entry_state(entry_for_state(), tmp_path) == "absent"


def test_a_download_in_progress_is_partial(tmp_path: Path) -> None:
    partial = tmp_path / "tiny-embedder-test" / ".partial"
    partial.mkdir(parents=True)
    (partial / "model.onnx").write_bytes(b"")
    assert entry_state(entry_for_state(), tmp_path) == "partial"


def test_file_and_manifest_matching_the_pin_are_ready(tmp_path: Path) -> None:
    entry = entry_for_state(file="onnx/model.onnx")
    entry_dir = tmp_path / "tiny-embedder-test"
    (entry_dir / "onnx").mkdir(parents=True)
    (entry_dir / "onnx" / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(
        json.dumps({"sha256": "aa11", "tokenizer_sha256": "bb22"}), encoding="utf-8"
    )
    assert entry_state(entry, tmp_path) == "ready"


def test_a_manifest_that_disagrees_with_the_pin_is_not_ready(tmp_path: Path) -> None:
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(json.dumps({"sha256": "other"}), encoding="utf-8")
    assert entry_state(entry_for_state(), tmp_path) == "absent"


def test_the_image_declares_the_model_directory() -> None:
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "NARRE_MODEL_DIR=/var/lib/narrare/models" in dockerfile
    assert "install -d -o 99 -g 100 /var/lib/narrare/models" in dockerfile
    assert "VOLUME /var/lib/narrare/models" in dockerfile


def test_the_test_assets_stay_out_of_the_image() -> None:
    ignored = [
        line.strip().rstrip("/")
        for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines()
    ]
    assert "app/kernel/testing" in ignored
    assert [
        path for path in Path("app").rglob("*.onnx") if "kernel/testing" not in path.as_posix()
    ] == []
