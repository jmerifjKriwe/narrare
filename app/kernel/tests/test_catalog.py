"""The app-owned embedding catalog and the model directory it fills.

The catalog is read on every call so a per-test ``NARRE_EMBEDDING_CATALOG``
override is honoured, a broken catalog refuses by the field that is wrong, and
the image declares the directory the downloader fills — the listing and the
downloader can only be as honest as the file they read.
"""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.kernel.embeddings.catalog import (
    CatalogEntry,
    CatalogFile,
    catalog_entry,
    entry_state,
    load_catalog,
    model_dir,
)

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
MULTIFILE_ASSETS = (
    Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-multifile-embedder"
)


def tiny_multifile_entry() -> CatalogEntry:
    """The test catalog's three-file entry: the external-data graph."""
    entries = load_catalog(TEST_CATALOG).entries
    return next(candidate for candidate in entries if candidate.id == "tiny-multifile-test")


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
        "model_file": "model.onnx",
        "tokenizer_file": "tokenizer.json",
        "files": [
            {"path": "tokenizer.json", "sha256": "", "bytes": 0},
            {"path": "model.onnx", "sha256": "", "bytes": 0},
        ],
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
    path.write_text(json.dumps({"catalog_version": 2, "entries": entries}), encoding="utf-8")
    return path


def test_the_shipped_catalog_names_exactly_three_entries_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The measurement's stand, pinned: EmbeddingGemma leads, Granite follows, Qwen3 third.

    D4 Act 3b accepted EmbeddingGemma int8 and Granite fp32 and put
    EmbeddingGemma first — the higher R@5 is the preselection, and the first
    row is what the wizard screen preselects. Qwen3 returned on 2026-12-10
    (#1208) as the third row: the generic KV/`position_ids` adapter feeds its
    export and the fp16 variant passed O4 at batch 4 (R@5 0.926) — the
    smallest accepted file of fp32/fp16/int8 measured in the final-review
    fix wave — which does not beat EmbeddingGemma's 1.000, so the
    preselection stays and Qwen3 stands third.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    catalog = load_catalog()
    assert catalog.version == 2
    assert [entry.id for entry in catalog.entries] == [
        "embeddinggemma-300m",
        "granite-embedding-278m",
        "qwen3-embedding-0.6b",
    ]


def test_the_shipped_catalog_pins_every_field_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each entry whole, not only its id: a silent edit fails this pin.

    The dimensions, pooling, context window, licence and acceptance flag are
    what the settings screen offers and the adapters obey; the per-file pins
    are the ones D4 Act 3b's downloads verified (2026-12-05) — EmbeddingGemma
    in its int8 variant, the smallest accepted file. The Gemma role rules
    have their own test; they ride here too, so the entry is pinned as one
    value. The declared sentence output rides here as well: Gemma names
    ``sentence_embedding`` (the graph's own masked mean, dense head and L2),
    Granite leaves the field unset and stays on the token path. Each row's
    ``bytes`` is its files' sum, and ``model_file``/``tokenizer_file`` name
    members of ``files`` — Gemma's int8 graph carries its weights in the
    external ``onnx/model_quantized.onnx_data`` file. Qwen3's pins are the
    fp16 files the 2026-12-10 O4 measurement accepted (#1208; smallest
    accepted of fp32/fp16/int8 measured), its weights in
    ``onnx/model_fp16.onnx_data`` beside the graph.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    gemma, granite, qwen3 = load_catalog().entries
    assert gemma == CatalogEntry(
        id="embeddinggemma-300m",
        repo="onnx-community/embeddinggemma-300m-ONNX",
        model_file="onnx/model_quantized.onnx",
        tokenizer_file="tokenizer.json",
        files=(
            CatalogFile(
                path="onnx/model_quantized.onnx",
                sha256="172efde319fe1542dc41f31be6154910b05b78f7a861c265c4600eec906bd6d8",
                bytes=567874,
            ),
            CatalogFile(
                path="onnx/model_quantized.onnx_data",
                sha256="705626e28e4c23c82ade34566b4197d97f534c12275fa406dfb71e9937d388c0",
                bytes=308890624,
            ),
            CatalogFile(
                path="tokenizer.json",
                sha256="4dda02faaf32bc91031dc8c88457ac272b00c1016cc679757d1c441b248b9c47",
                bytes=20323312,
            ),
        ),
        dimensions=768,
        pooling="mean",
        normalize=True,
        sentence_output="sentence_embedding",
        role_rules={
            "passage": "title: none | text: ",
            "query": "task: search result | query: ",
        },
        max_tokens=2048,
        batch_size=4,
        license_id="Gemma Terms of Use",
        license_requires_acceptance=True,
        languages=(),
        label_key="settings.ai.embedding.catalog.embeddinggemma.name",
        languages_key="settings.ai.embedding.catalog.embeddinggemma.languages",
        variant="int8",
        license_key="settings.ai.embedding.license.gemma",
        license_url="https://ai.google.dev/gemma/terms",
        min_ram_mb=2304,
        min_disk_mb=571,
    )
    assert granite == CatalogEntry(
        id="granite-embedding-278m",
        repo="ibm-granite/granite-embedding-278m-multilingual",
        model_file="model.onnx",
        tokenizer_file="tokenizer.json",
        files=(
            CatalogFile(
                path="model.onnx",
                sha256="aefac97b384f92932a61a19900d41c870679d5b8e6ceb682768eb153d0e31c7d",
                bytes=1112413925,
            ),
            CatalogFile(
                path="tokenizer.json",
                sha256="2a0d7366dd7780ea36cc42431dd74cd79289b783ab01acd33013fcc96865a8e9",
                bytes=9081351,
            ),
        ),
        dimensions=768,
        pooling="cls",
        normalize=True,
        role_rules={},
        max_tokens=512,
        batch_size=4,
        license_id="Apache-2.0",
        license_requires_acceptance=False,
        languages=("de", "en", "es", "fr", "it", "ja", "ko", "nl", "pt", "zh", "ar", "cs"),
        label_key="settings.ai.embedding.catalog.granite.name",
        languages_key="settings.ai.embedding.catalog.granite.languages",
        variant="fp32",
        license_key="settings.ai.embedding.license.apache",
        license_url="https://www.apache.org/licenses/LICENSE-2.0",
        min_ram_mb=2560,
        min_disk_mb=1326,
    )
    assert qwen3 == CatalogEntry(
        id="qwen3-embedding-0.6b",
        repo="onnx-community/Qwen3-Embedding-0.6B-ONNX",
        model_file="onnx/model_fp16.onnx",
        tokenizer_file="tokenizer.json",
        files=(
            CatalogFile(
                path="onnx/model_fp16.onnx",
                sha256="f376cf065d912675dd559270e19361367ebc28c938b9811dd61d5834c78d0834",
                bytes=583522,
            ),
            CatalogFile(
                path="onnx/model_fp16.onnx_data",
                sha256="06fbfded30166e3a33fe5252d7002ed1c370a4ec1bf45aba778cdf6cf7d31439",
                bytes=1199927296,
            ),
            CatalogFile(
                path="tokenizer.json",
                sha256="def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
                bytes=11423705,
            ),
        ),
        dimensions=1024,
        pooling="last",
        normalize=True,
        role_rules={
            "query": "Instruct: Retrieve passages that answer the query\nQuery: ",
        },
        max_tokens=8192,
        batch_size=4,
        license_id="Apache-2.0",
        license_requires_acceptance=False,
        languages=(),
        label_key="settings.ai.embedding.catalog.qwen3.name",
        languages_key="settings.ai.embedding.catalog.qwen3.languages",
        variant="fp16",
        license_key="settings.ai.embedding.license.apache",
        license_url="https://www.apache.org/licenses/LICENSE-2.0",
        min_ram_mb=3072,
        min_disk_mb=1412,
    )
    for entry in (gemma, granite, qwen3):
        assert entry.bytes == sum(file.bytes for file in entry.files)
        assert entry.model_file in {file.path for file in entry.files}
        assert entry.tokenizer_file in {file.path for file in entry.files}


def test_the_shipped_entries_name_their_keys_and_minimums(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rows carry their display keys and measured minimums (PR 2b Task 0).

    The card renders the name and the languages from i18n keys and the
    licence from its key and terms URL; the minimums come from D4 Act 3b's
    peak-RSS records at the pinned batch size, rounded per the derivation in
    ``docs/superpowers/reports/embedding-eval/minimums.md`` — Qwen3's come
    from the 2026-12-10 record, derived the same way there. ``bytes`` stays
    the files' sum — the number the download, the disk check and progress use.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_CATALOG", raising=False)
    entries = load_catalog().entries
    assert [entry.id for entry in entries] == [
        "embeddinggemma-300m",
        "granite-embedding-278m",
        "qwen3-embedding-0.6b",
    ]
    gemma, granite, qwen3 = entries
    assert gemma.label_key == "settings.ai.embedding.catalog.embeddinggemma.name"
    assert granite.label_key == "settings.ai.embedding.catalog.granite.name"
    assert qwen3.label_key == "settings.ai.embedding.catalog.qwen3.name"
    assert gemma.languages_key == "settings.ai.embedding.catalog.embeddinggemma.languages"
    assert granite.languages_key == "settings.ai.embedding.catalog.granite.languages"
    assert qwen3.languages_key == "settings.ai.embedding.catalog.qwen3.languages"
    assert gemma.license_key == "settings.ai.embedding.license.gemma"
    assert granite.license_key == "settings.ai.embedding.license.apache"
    assert qwen3.license_key == "settings.ai.embedding.license.apache"
    assert gemma.license_url == "https://ai.google.dev/gemma/terms"
    assert granite.license_url == "https://www.apache.org/licenses/LICENSE-2.0"
    assert qwen3.license_url == "https://www.apache.org/licenses/LICENSE-2.0"
    assert gemma.variant == "int8" and granite.variant == "fp32" and qwen3.variant == "fp16"
    assert gemma.min_ram_mb == 2304 and gemma.min_disk_mb == 571
    assert granite.min_ram_mb == 2560 and granite.min_disk_mb == 1326
    assert qwen3.min_ram_mb == 3072 and qwen3.min_disk_mb == 1412
    assert gemma.bytes == 329_781_810 and granite.bytes == 1_121_495_276
    assert qwen3.bytes == 1_211_934_523


@pytest.mark.parametrize("entry", load_catalog().entries, ids=lambda e: e.id)
def test_every_file_of_every_entry_is_pinned(entry: CatalogEntry) -> None:
    """A shipped row downloads only what it can verify: every file pinned.

    A blank sha256 or a zero byte count is the provisional row the
    measurement has not accepted yet — the listing would offer a download
    that verifies nothing. D4's accepted variants carry the pins its
    downloads verified, 64 hex digits and a positive byte count each.
    """
    assert entry.files, entry.id
    for file in entry.files:
        assert re.fullmatch(r"[0-9a-f]{64}", file.sha256), (entry.id, file.path)
        assert file.bytes > 0, (entry.id, file.path)


def test_a_row_pins_every_file_and_sums_its_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The multi-file row names every file it installs, pins included.

    The external-data graph is the shape the real onnx-community rows serve:
    ``model.onnx`` carries the graph, ``model.onnx_data`` the weights, and a
    row that pinned only the graph would install a model that cannot load.
    ``bytes`` is the sum of the pins — the number the listing, the disk check
    and the progress all answer.
    """
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    entry = catalog_entry("tiny-multifile-test")
    assert entry is not None
    assert [file.path for file in entry.files] == [
        "model.onnx",
        "model.onnx_data",
        "tokenizer.json",
    ]
    assert entry.bytes == sum(file.bytes for file in entry.files) > 0
    assert all(file.sha256 and file.bytes > 0 for file in entry.files)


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
        ("files", [{"path": "model.onnx", "sha256": 5, "bytes": 1}]),
        ("files", [{"path": "model.onnx", "sha256": "ab", "bytes": "2"}]),
        ("files", [{"path": "model.onnx", "sha256": "ab", "bytes": -1}]),
        ("files", "model.onnx"),
        ("files", [{"path": "model.onnx", "sha256": "ab", "bytes": 1}, "not-an-object"]),
        ("normalize", "yes"),
        ("role_rules", []),
        ("role_rules", {"query": 3}),
        ("languages", "de"),
        ("languages", [1]),
        ("sentence_output", 3),
        ("batch_size", "4"),
        ("max_tokens", 1.5),
        ("dimensions", True),
        ("label_key", 3),
        ("languages_key", []),
        ("variant", True),
        ("license_key", 7),
        ("license_url", 7),
        ("min_ram_mb", "2304"),
        ("min_ram_mb", True),
        ("min_disk_mb", 1.5),
    ],
)
def test_a_wrong_typed_field_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    """No silent coercion: a wrong-typed value refuses by field and entry id.

    Only wrong types refuse — a blank checksum string stays the unpinned
    entry it declares, and a missing optional field keeps its default. The
    per-file pins refuse under their ``files[<index>]`` names, so the
    refusal points into the list.
    """
    write_catalog(tmp_path, **{field: value})
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=f"entry 'tiny-embedder-test': {field}"):
        load_catalog()


def test_a_repeated_file_path_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path named twice would be verified twice and moved twice: refused."""
    write_catalog(
        tmp_path,
        files=[
            {"path": "model.onnx", "sha256": "ab", "bytes": 2},
            {"path": "model.onnx", "sha256": "cd", "bytes": 3},
        ],
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=r"model\.onnx"):
        load_catalog()


def test_model_file_and_tokenizer_must_be_pinned_in_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row whose graph or tokenizer is not among its files refuses by name.

    ``model_file`` and ``tokenizer_file`` are indexes into ``files``, not
    independent pins: a name outside the list would download files the
    adapter never looks at and look for files no download fetched.
    """
    pinned = [{"path": "other.onnx", "sha256": "ab", "bytes": 2}]
    write_catalog(tmp_path, model_file="model.onnx", files=pinned)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="model_file"):
        load_catalog()
    model_pinned = [{"path": "model.onnx", "sha256": "ab", "bytes": 2}]
    write_catalog(tmp_path, tokenizer_file="tokenizer.json", files=model_pinned)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="tokenizer_file"):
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


def test_a_row_without_the_display_fields_still_loads() -> None:
    """The test catalogue names no display field and no minimum: absent stays None.

    Every new field is optional — the rows of ``test-catalog.json`` carry
    none of them and load unchanged, each reading ``None`` rather than a
    guessed value, so the test rows stay valid without an edit.
    """
    for entry in load_catalog(TEST_CATALOG).entries:
        assert entry.label_key is None
        assert entry.languages_key is None
        assert entry.variant is None
        assert entry.license_key is None
        assert entry.license_url is None
        assert entry.min_ram_mb is None
        assert entry.min_disk_mb is None


def test_a_blank_label_key_refuses_by_field_and_entry() -> None:
    """A present-but-blank display key is a typo, not an absence: refused."""
    raw = _entry(label_key="  ")
    with pytest.raises(RuntimeError, match="entry 'tiny-embedder-test': label_key"):
        CatalogEntry.from_mapping(raw)


def test_a_blank_license_url_refuses_by_field_and_entry() -> None:
    """A present-but-blank licence URL refuses like every blank string field."""
    raw = _entry(license_url="  ")
    with pytest.raises(RuntimeError, match="entry 'tiny-embedder-test': license_url"):
        CatalogEntry.from_mapping(raw)


def test_a_zero_min_ram_mb_refuses_by_field_and_entry() -> None:
    """A minimum of 0 MiB is no minimum: the field refuses by field and entry."""
    raw = _entry(min_ram_mb=0)
    with pytest.raises(RuntimeError, match="entry 'tiny-embedder-test': min_ram_mb"):
        CatalogEntry.from_mapping(raw)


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
        '{"catalog_version": 2, "entries": {"granite": {}}}', encoding="utf-8"
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="entries must be"):
        load_catalog()


def test_a_catalog_without_entries_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "catalog.json").write_text('{"catalog_version": 2}', encoding="utf-8")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="entries"):
        load_catalog()


def test_a_catalog_at_another_version_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loader reads one shape: a catalog at another version is not half-read.

    A version-1 file (no ``files`` on any row) would fail the rows anyway;
    refusing by version names the real fault — the file's shape, not one
    row's field.
    """
    (tmp_path / "catalog.json").write_text(
        '{"catalog_version": 1, "entries": []}', encoding="utf-8"
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="catalog_version"):
        load_catalog()


def test_a_duplicate_id_refuses_by_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_catalog(tmp_path, duplicate=True)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="duplicate"):
        load_catalog()


def _escape_into(field: str, value: str) -> dict[str, Any]:
    """The overrides that carry ``value`` as the named field's path.

    For the scalar fields the escape rides the field **and** ``files`` — the
    scalar path refuses first, so the fault is named by the field a reader
    fixes; for ``files`` it rides the list's own entry.
    """
    if field == "files":
        return {"files": [{"path": value, "sha256": "", "bytes": 0}]}
    return {
        field: value,
        "files": [{"path": value, "sha256": "", "bytes": 0}],
    }


@pytest.mark.parametrize("field", ["model_file", "tokenizer_file", "files"])
def test_a_path_that_escapes_the_entry_dir_refuses_by_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    write_catalog(tmp_path, **_escape_into(field, "../escape"))
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=field):
        load_catalog()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model_file", "/etc/model.onnx"),
        ("model_file", ".."),
        ("model_file", "a/../b"),
        ("model_file", "onnx/../../model.onnx"),
        ("tokenizer_file", "../tokenizer.json"),
        ("tokenizer_file", "/etc/tokenizer.json"),
    ],
)
def test_a_path_that_leaves_the_entry_directory_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    """An absolute path or a ``..`` segment would write outside the entry.

    The downloader joins ``model_file``, ``tokenizer_file`` and every
    ``files`` path onto ``<model_dir>/<entry_id>/``; a row that escapes it
    must refuse at load, by field and entry id, before any download can be
    pointed elsewhere.
    """
    write_catalog(tmp_path, **_escape_into(field, value))
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=f"entry 'tiny-embedder-test': {field}"):
        load_catalog()


def test_a_plain_subfolder_path_stays_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The nested paths the onnx-community repos serve keep loading.

    ``onnx/model.onnx`` is a subfolder, not an escape: the guard refuses only
    absolute paths and ``..`` segments, never the layout the catalog ships —
    and the external-data row names its weight file in ``files`` beside it.
    """
    write_catalog(
        tmp_path,
        model_file="onnx/model.onnx",
        tokenizer_file="onnx/tokenizer.json",
        files=[
            {"path": "onnx/model.onnx", "sha256": "ab", "bytes": 2},
            {"path": "onnx/model.onnx_data", "sha256": "cd", "bytes": 4},
            {"path": "onnx/tokenizer.json", "sha256": "ef", "bytes": 1},
        ],
    )
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    entry = catalog_entry("tiny-embedder-test", load_catalog().entries)
    assert entry is not None
    assert entry.model_file == "onnx/model.onnx"
    assert entry.tokenizer_file == "onnx/tokenizer.json"
    assert [file.path for file in entry.files] == [
        "onnx/model.onnx",
        "onnx/model.onnx_data",
        "onnx/tokenizer.json",
    ]


def test_the_model_directory_defaults_to_the_user_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NARRE_MODEL_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert model_dir() == tmp_path / "narrare" / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path / "models"))
    assert model_dir() == tmp_path / "models"


def _entry(**overrides: Any) -> dict[str, object]:
    """The minimal valid row as the raw mapping, before ``from_mapping``.

    :func:`entry_for_state` hands this to ``from_mapping`` for a loaded
    entry; the field refusals need the mapping itself, so a bad value is
    named by field and entry id rather than stopped at the builder.
    """
    base: dict[str, object] = {
        "id": "tiny-embedder-test",
        "repo": "test/tiny-embedder",
        "model_file": "model.onnx",
        "tokenizer_file": "tokenizer.json",
        "files": [
            {"path": "tokenizer.json", "sha256": "bb22", "bytes": 1},
            {"path": "model.onnx", "sha256": "aa11", "bytes": 2},
        ],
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
    return base


def entry_for_state(**overrides: Any) -> CatalogEntry:
    """The test entry with pinned per-file checksums, for state checks.

    The tokenizer's pin rides first in ``files`` — the catalog's own order,
    which is also the download's order and so the partial tree's.
    """
    return CatalogEntry.from_mapping(_entry(**overrides))


def state_manifest(files: list[CatalogFile]) -> str:
    """The manifest the downloader writes: one record per pinned file."""
    return json.dumps(
        {
            "files": [
                {"path": file.path, "sha256": file.sha256, "bytes": file.bytes} for file in files
            ]
        }
    )


def test_an_entry_without_a_download_is_absent(tmp_path: Path) -> None:
    assert entry_state(entry_for_state(), tmp_path) == "absent"


def test_a_download_in_progress_is_partial(tmp_path: Path) -> None:
    partial = tmp_path / "tiny-embedder-test" / ".partial"
    partial.mkdir(parents=True)
    (partial / "model.onnx").write_bytes(b"")
    assert entry_state(entry_for_state(), tmp_path) == "partial"


def test_a_nested_download_in_progress_is_partial(tmp_path: Path) -> None:
    """The nested partial layout reads ``partial`` like the flat one.

    A nested file's partial sits at its own relative path under
    ``.partial/``; the state machine answers on the ``.partial`` subtree, so
    a download of ``onnx/model.onnx`` reads in-progress, never ``absent``.
    """
    entry = entry_for_state(
        model_file="onnx/model.onnx",
        files=[
            {"path": "tokenizer.json", "sha256": "bb22", "bytes": 1},
            {"path": "onnx/model.onnx", "sha256": "aa11", "bytes": 2},
        ],
    )
    nested = tmp_path / "tiny-embedder-test" / ".partial" / "onnx"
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


def test_file_and_manifest_matching_the_pins_are_ready(tmp_path: Path) -> None:
    entry = entry_for_state(
        model_file="onnx/model.onnx",
        files=[
            {"path": "tokenizer.json", "sha256": "bb22", "bytes": 1},
            {"path": "onnx/model.onnx", "sha256": "aa11", "bytes": 2},
        ],
    )
    entry_dir = tmp_path / "tiny-embedder-test"
    (entry_dir / "onnx").mkdir(parents=True)
    (entry_dir / "tokenizer.json").write_bytes(b"t")
    (entry_dir / "onnx" / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(state_manifest(list(entry.files)), encoding="utf-8")
    assert entry_state(entry, tmp_path) == "ready"


def test_a_leftover_partial_beside_a_completed_install_is_ready(tmp_path: Path) -> None:
    """The ready marker wins: matching manifest + every file, leftover or not.

    A stale ``.partial/`` beside a finished install must not read as an
    in-progress download — the answer for this directory is ``ready``, as it
    was before the partial check moved ahead of the manifest's.
    """
    entry = entry_for_state(
        model_file="onnx/model.onnx",
        files=[
            {"path": "tokenizer.json", "sha256": "bb22", "bytes": 1},
            {"path": "onnx/model.onnx", "sha256": "aa11", "bytes": 2},
        ],
    )
    entry_dir = tmp_path / "tiny-embedder-test"
    (entry_dir / "onnx").mkdir(parents=True)
    (entry_dir / "tokenizer.json").write_bytes(b"t")
    (entry_dir / "onnx" / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(state_manifest(list(entry.files)), encoding="utf-8")
    partial = entry_dir / ".partial"
    partial.mkdir()
    (partial / "model.onnx").write_bytes(b"")
    assert entry_state(entry, tmp_path) == "ready"


def test_a_manifest_that_disagrees_with_the_pin_is_not_ready(tmp_path: Path) -> None:
    """Files on disk, manifest on disk, pins disagreeing: ``partial``.

    The install exists but does not verify — exactly the state a hand-placed
    or damaged set is in until a download run adopts or replaces it.
    """
    entry = entry_for_state()
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "tokenizer.json").write_bytes(b"t")
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(
        state_manifest(
            [
                CatalogFile(path="tokenizer.json", sha256="bb22", bytes=1),
                CatalogFile(path="model.onnx", sha256="other", bytes=2),
            ]
        ),
        encoding="utf-8",
    )
    assert entry_state(entry, tmp_path) == "partial"


def test_a_manifest_that_is_not_an_object_is_partial(tmp_path: Path) -> None:
    """A manifest whose JSON is not an object does not verify: ``partial``.

    ``[]`` cannot carry the pin records ``ready`` is answered from; the
    install it sits beside exists, so the answer is the one an unverified
    install earns — never a crash, never ``ready``.
    """
    entry = entry_for_state()
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "tokenizer.json").write_bytes(b"t")
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text("[]", encoding="utf-8")
    assert entry_state(entry, tmp_path) == "partial"
    # The manifest's mere presence keeps the state out of ``absent`` even with
    # no file beside it: something is there, and it is not proven to be the
    # install the pins describe.
    empty = tmp_path / "tiny-embedder-test-2"
    empty.mkdir()
    (empty / "manifest.json").write_text("[]", encoding="utf-8")
    assert entry_state(entry_for_state(id="tiny-embedder-test-2"), tmp_path) == "partial"


def test_a_manifest_that_names_a_path_twice_is_partial(tmp_path: Path) -> None:
    """One record per file is what ``ready`` means: a repeated path never verifies.

    A hand-forged manifest listing the same file twice (with correct pins)
    would collapse in the pin dict and read ``ready`` without carrying the
    whole set — the duplicate makes the manifest disagreeing, and the
    install stays ``partial``.
    """
    entry = entry_for_state()
    entry_dir = tmp_path / "tiny-embedder-test"
    entry_dir.mkdir()
    (entry_dir / "tokenizer.json").write_bytes(b"t")
    (entry_dir / "model.onnx").write_bytes(b"ab")
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"path": "model.onnx", "sha256": "aa11", "bytes": 2},
                    {"path": "model.onnx", "sha256": "aa11", "bytes": 2},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert entry_state(entry, tmp_path) == "partial"


def test_ready_requires_every_manifest_pin(tmp_path: Path) -> None:
    """A manifest listing fewer than the row's files never reads ``ready``.

    All three files are present, but the manifest records only the model —
    the exact pin set is what ``ready`` means, so the answer is ``partial``:
    a manifest the downloader did not write is not one to trust.
    """
    entry = tiny_multifile_entry()
    entry_dir = tmp_path / entry.id
    entry_dir.mkdir()
    for file in entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    model = next(file for file in entry.files if file.path == entry.model_file)
    (entry_dir / "manifest.json").write_text(state_manifest([model]), encoding="utf-8")
    assert entry_state(entry, tmp_path) == "partial"


def test_a_complete_file_set_without_a_manifest_is_partial(tmp_path: Path) -> None:
    """The listing never hashes: a hand-placed, manifestless set stays ``partial``.

    The state answers from what is physically there — every file present but
    nothing that proves them against the pins. A download run is what adopts
    the set; until then the listing shows the work, never a claim.
    """
    entry = tiny_multifile_entry()
    entry_dir = tmp_path / entry.id
    entry_dir.mkdir()
    for file in entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    assert entry_state(entry, tmp_path) == "partial"


def test_the_image_declares_the_model_directory() -> None:
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "NARRE_MODEL_DIR=/var/lib/narrare/models" in dockerfile
    assert "install -d -o 99 -g 100 /var/lib/narrare/models" in dockerfile
    assert "VOLUME /var/lib/narrare/models" in dockerfile


def test_the_image_declares_the_interchange_archives_root() -> None:
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "NARRE_INTERCHANGE_ROOT=/archives" in dockerfile
    assert "install -d -o 99 -g 100 /archives" in dockerfile
    assert "VOLUME /archives" in dockerfile


def test_the_image_declares_the_backup_directory() -> None:
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "NARRE_BACKUP_DIR=/backups" in dockerfile
    assert "install -d -o 99 -g 100 /backups" in dockerfile
    assert "VOLUME /backups" in dockerfile


def _dockerignored(path: str, patterns: list[str]) -> bool:
    """Evaluate ``path`` against .dockerignore patterns the way Docker matches.

    Patterns are relative to the context root, ``**`` spans directories
    (including none), and a directory pattern also excludes everything below
    it. This is deliberately a small matcher, not a pattern-substring check:
    a broad exclusion such as ``**/*.json`` or ``app/capabilities`` must
    show up as ignoring the Dockerfile's inputs.
    """

    def matches(pattern: str, candidate: str) -> bool:
        regex: list[str] = []
        index = 0
        while index < len(pattern):
            if pattern.startswith("**/", index):
                regex.append("(?:.*/)?")
                index += 3
            elif pattern.startswith("**", index):
                regex.append(".*")
                index += 2
            elif pattern[index] == "*":
                regex.append("[^/]*")
                index += 1
            elif pattern[index] == "?":
                regex.append("[^/]")
                index += 1
            else:
                regex.append(re.escape(pattern[index]))
                index += 1
        return re.fullmatch("".join(regex), candidate) is not None

    segments = path.split("/")
    prefixes = ["/".join(segments[:end]) for end in range(1, len(segments) + 1)]
    return any(matches(pattern, prefix) for pattern in patterns for prefix in prefixes)


def test_the_build_context_keeps_secrets_and_local_data_out() -> None:
    ignored = [
        line.strip().rstrip("/")
        for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    for pattern in (
        # Every exclusion added for .gitignore's secrets and local state.
        "**/.env",
        "**/.env.local",
        "**/.env.*.local",
        "**/*.pem",
        "**/*.key",
        "**/*.cert",
        "docker-compose.override.yml",
        "**/.narrare",
        "**/*.narrare",
        "**/*.dump",
        "**/*.sql",
        "**/*.log",
        "**/logs",
        "**/.mcp.json",
        "**/.opencode",
        "**/opencode.json",
        "**/.tmp",
        "**/test-results",
        "**/test-results.prev-*",
        "**/test-results-attached-*",
        "**/.coverage",
        "**/.coverage.*",
        "**/coverage.*.xml",
        "**/junit.xml",
        "**/htmlcov",
        "**/.hypothesis",
        "**/*.tsbuildinfo",
        "**/.vscode/settings.json",
        "**/.idea",
        "**/*.swp",
        "**/*.swo",
        "**/.DS_Store",
    ):
        assert pattern in ignored
    # Every build-context input the Dockerfile copies (and the image metadata
    # it reads) stays in the context under Docker's own matching rules; the
    # root-level data exclusion is deliberately not recursive, so the model
    # catalog under app/kernel/llm/data ships.
    for required in (
        "Dockerfile",
        "alembic.ini",
        "pyproject.toml",
        "uv.lock",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "package.json",
        "web/package.json",
        "app",
        "app/api/main.py",
        "app/capabilities",
        "app/kernel/llm/data",
        "app/kernel/llm/data/models.json",
        "i18n",
        "web",
    ):
        assert Path(required).exists()
        assert not _dockerignored(required, ignored), f".dockerignore drops {required}"
    # Every existing capability route file stays in the context as a nested
    # capability input; discover them instead of pinning one capability's
    # internal file list, since a capability may omit routes.tsx.
    route_files = sorted(Path("app/capabilities").glob("*/web/routes.tsx"))
    assert route_files
    for route_file in route_files:
        relative = route_file.as_posix()
        assert not _dockerignored(relative, ignored), f".dockerignore drops {relative}"
    # The two writable paths the image declares must stay pinned beside it.
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    for line in (
        "NARRE_BACKUP_DIR=/backups",
        "NARRE_MODEL_DIR=/var/lib/narrare/models",
        "install -d -o 99 -g 100 /backups",
        "install -d -o 99 -g 100 /var/lib/narrare/models",
        "VOLUME /backups",
        "VOLUME /var/lib/narrare/models",
    ):
        assert line in dockerfile


def test_the_test_assets_stay_out_of_the_image() -> None:
    ignored = [
        line.strip().rstrip("/")
        for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines()
    ]
    assert "app/kernel/testing" in ignored
    assert [
        path for path in Path("app").rglob("*.onnx") if "kernel/testing" not in path.as_posix()
    ] == []
