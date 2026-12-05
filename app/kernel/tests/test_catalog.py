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


def write_catalog(
    tmp_path: Path,
    duplicate: bool = False,
    omit: frozenset[str] = frozenset(),
    **overrides: Any,
) -> Path:
    """A one-entry catalog shaped like the test catalog; the overrides break it
    and the ``omit`` set drops optional fields to exercise their defaults."""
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
        "sentence_output": "",
        "role_rules": {},
        "max_tokens": 16,
        "batch_size": 4,
        "license_id": "test",
        "license_requires_acceptance": False,
        "languages": ["de"],
    }
    for key in omit:
        del entry[key]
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


def test_the_shipped_catalog_pins_every_field_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each entry whole, not only its id: a silent edit fails this pin.

    The dimensions, pooling, context window, licence and acceptance flag are
    what the settings screen offers and the adapters obey; the checksums and
    byte counts are the provisional pins (blank and 0 — nothing is verifiable
    until a download pins them). The Gemma role rules have their own test;
    they ride here too, so the entry is pinned as one value. The declared
    sentence output rides here as well: Gemma names ``sentence_embedding``
    (the graph's own masked mean, dense head and L2), Granite and Qwen3 leave
    the field unset and stay on the token path.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    granite, gemma, qwen3 = load_catalog().entries
    assert granite == CatalogEntry(
        id="granite-embedding-278m",
        repo="ibm-granite/granite-embedding-278m-multilingual",
        file="model.onnx",
        tokenizer_file="tokenizer.json",
        tokenizer_sha256="",
        tokenizer_bytes=0,
        sha256="",
        bytes=0,
        dimensions=768,
        pooling="cls",
        normalize=True,
        role_rules={},
        max_tokens=512,
        batch_size=8,
        license_id="Apache-2.0",
        license_requires_acceptance=False,
        languages=("de", "en", "es", "fr", "it", "ja", "ko", "nl", "pt", "zh", "ar", "cs"),
    )
    assert gemma == CatalogEntry(
        id="embeddinggemma-300m",
        repo="onnx-community/embeddinggemma-300m-ONNX",
        file="onnx/model.onnx",
        tokenizer_file="tokenizer.json",
        tokenizer_sha256="",
        tokenizer_bytes=0,
        sha256="",
        bytes=0,
        dimensions=768,
        pooling="mean",
        normalize=True,
        sentence_output="sentence_embedding",
        role_rules={
            "passage": "title: none | text: ",
            "query": "task: search result | query: ",
        },
        max_tokens=2048,
        batch_size=8,
        license_id="Gemma Terms of Use",
        license_requires_acceptance=True,
        languages=(),
    )
    assert qwen3 == CatalogEntry(
        id="qwen3-embedding-0.6b",
        repo="onnx-community/Qwen3-Embedding-0.6B-ONNX",
        file="onnx/model.onnx",
        tokenizer_file="tokenizer.json",
        tokenizer_sha256="",
        tokenizer_bytes=0,
        sha256="",
        bytes=0,
        dimensions=1024,
        pooling="last",
        normalize=True,
        role_rules={"query": "Instruct: Retrieve passages that answer the query\nQuery: "},
        max_tokens=8192,
        batch_size=8,
        license_id="Apache-2.0",
        license_requires_acceptance=False,
        languages=(),
    )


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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sha256", 5),
        ("tokenizer_sha256", None),
        ("normalize", "yes"),
        ("role_rules", []),
        ("role_rules", {"query": 3}),
        ("languages", "de"),
        ("languages", [1]),
        ("sentence_output", 3),
        ("batch_size", "4"),
        ("max_tokens", 1.5),
        ("dimensions", True),
    ],
)
def test_a_wrong_typed_field_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    """No silent coercion: a wrong-typed value refuses by field and entry id.

    Only wrong types refuse — a blank checksum string stays the unpinned
    entry it declares, and a missing optional field keeps its default.
    """
    write_catalog(tmp_path, **{field: value})
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=f"entry 'tiny-embedder-test': {field}"):
        load_catalog()


def test_an_entry_omitting_the_optional_fields_keeps_their_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The no-false-positive side of the wrong-typed refusals: absent is default.

    Only a WRONG-TYPED value refuses; an entry mapping that omits
    ``normalize``, ``role_rules``, ``languages`` or ``sentence_output`` loads
    with the default it declares — ``True``, an empty rules object, no
    languages, no declared sentence output.
    """
    write_catalog(
        tmp_path, omit=frozenset({"normalize", "role_rules", "languages", "sentence_output"})
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    loaded = catalog_entry("tiny-embedder-test", load_catalog().entries)
    assert loaded is not None
    assert loaded.normalize is True
    assert loaded.role_rules == {}
    assert loaded.languages == ()
    assert loaded.sentence_output is None


def test_an_empty_sentence_output_declares_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty ``sentence_output`` is the unset field: the token path.

    A row that carries the key but no name declares nothing — the same
    reading as the field's absence, so both spellings stay token-level.
    """
    write_catalog(tmp_path, sentence_output="")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    loaded = catalog_entry("tiny-embedder-test", load_catalog().entries)
    assert loaded is not None
    assert loaded.sentence_output is None


def test_a_catalog_that_is_not_an_object_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "catalog.json").write_text("[]", encoding="utf-8")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="JSON object"):
        load_catalog()


def test_an_entries_field_that_is_not_a_list_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``entries`` that is present but not a list is named as what it is.

    A JSON object there is not a missing list of entries: the refusal names
    the field and the shape, so whoever broke the file knows which line.
    """
    (tmp_path / "catalog.json").write_text(
        '{"catalog_version": 1, "entries": {"granite": {}}}', encoding="utf-8"
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="entries must be"):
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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("file", "../model.onnx"),
        ("file", "/etc/model.onnx"),
        ("file", ".."),
        ("file", "a/../b"),
        ("file", "onnx/../../model.onnx"),
        ("tokenizer_file", "../tokenizer.json"),
        ("tokenizer_file", "/etc/tokenizer.json"),
    ],
)
def test_a_path_that_leaves_the_entry_directory_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    """An absolute path or a ``..`` segment would write outside the entry.

    The downloader joins ``file`` and ``tokenizer_file`` onto
    ``<model_dir>/<entry_id>/``; a row that escapes it must refuse at load,
    by field and entry id, before any download can be pointed elsewhere.
    """
    write_catalog(tmp_path, **{field: value})
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=f"entry 'tiny-embedder-test': {field}"):
        load_catalog()


def test_a_plain_subfolder_path_stays_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The nested paths the onnx-community repos serve keep loading.

    ``onnx/model.onnx`` is a subfolder, not an escape: the guard refuses only
    absolute paths and ``..`` segments, never the layout the catalog ships.
    """
    write_catalog(tmp_path, file="onnx/model.onnx", tokenizer_file="onnx/tokenizer.json")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    entry = catalog_entry("tiny-embedder-test", load_catalog().entries)
    assert entry is not None
    assert entry.file == "onnx/model.onnx"
    assert entry.tokenizer_file == "onnx/tokenizer.json"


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


def test_a_nested_download_in_progress_is_partial(tmp_path: Path) -> None:
    """The nested partial layout reads ``partial`` like the flat one.

    A nested file's partial sits in ``.partial/<id>.<dir>/``; the state
    machine answers on the ``.partial`` subtree, so a download of
    ``onnx/model.onnx`` reads in-progress, never ``absent``.
    """
    entry = entry_for_state(file="onnx/model.onnx")
    nested = tmp_path / "tiny-embedder-test" / ".partial" / "tiny-embedder-test.onnx"
    nested.mkdir(parents=True)
    (nested / "model.onnx").write_bytes(b"")
    assert entry_state(entry, tmp_path) == "partial"


def test_a_corrupt_manifest_besides_a_partial_download_is_partial(tmp_path: Path) -> None:
    """A download in progress wins over any manifest: the partial check comes first.

    A stale or half-written manifest must not downgrade an ongoing download
    to ``absent`` — while anything sits under ``.partial/``, the downloader
    will either move it into place or clean it up, whatever a manifest says.
    """
    entry_dir = tmp_path / "tiny-embedder-test"
    partial = entry_dir / ".partial"
    partial.mkdir(parents=True)
    (partial / "model.onnx").write_bytes(b"")
    (entry_dir / "manifest.json").write_text("{not json", encoding="utf-8")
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


def test_a_leftover_partial_beside_a_completed_install_is_ready(tmp_path: Path) -> None:
    """The ready marker wins: matching manifest + model file, leftover or not.

    A stale ``.partial/`` beside a finished install must not read as an
    in-progress download — the answer for this directory is ``ready``, as it
    was before the partial check moved ahead of the manifest's.
    """
    entry = entry_for_state(file="onnx/model.onnx")
    entry_dir = tmp_path / "tiny-embedder-test"
    (entry_dir / "onnx").mkdir(parents=True)
    (entry_dir / "onnx" / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(json.dumps({"sha256": "aa11"}), encoding="utf-8")
    partial = entry_dir / ".partial"
    partial.mkdir()
    (partial / "model.onnx").write_bytes(b"")
    assert entry_state(entry, tmp_path) == "ready"


def test_a_manifest_that_disagrees_with_the_pin_is_not_ready(tmp_path: Path) -> None:
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(json.dumps({"sha256": "other"}), encoding="utf-8")
    assert entry_state(entry_for_state(), tmp_path) == "absent"


def test_a_manifest_that_is_not_an_object_refuses_by_name(tmp_path: Path) -> None:
    """A manifest whose JSON is not an object is a named fault, not a crash.

    ``[]`` would crash the ``get`` for the manifest's ``sha256``; the module's
    contract refuses by the file's name instead of raising through.
    """
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"manifest\.json"):
        entry_state(entry_for_state(), tmp_path)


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
