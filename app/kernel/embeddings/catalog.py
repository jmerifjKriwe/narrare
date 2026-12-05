"""The app-owned catalog of local embedding models and the directory they fill.

``catalog.json`` is the single list of what the settings screen offers for
download: repository, files, checksums once they are pinned, dimensions,
pooling, and the licence a download must be accepted under. It is app-owned —
no vendor SDK reads or writes it — and ships with the app, so an install knows
what it may download before anything is downloaded. A per-test override names
another file through ``NARRE_EMBEDDING_CATALOG``; the shipped one is read when
no override does.

``role_rules`` is keyed by the contract's role literals ``"passage"`` and
``"query"`` — the two roles :class:`app.kernel.embeddings.contract.EmbeddingProvider`
takes — and carries the prefix an adapter prepends to that role's texts. The
EmbeddingGemma prefixes are provenance-pinned: the model card at
https://huggingface.co/onnx-community/embeddinggemma-300m-ONNX (accessed
2026-12-04) prepends ``task: search result | query: `` to queries and
``title: none | text: `` to documents — the shipped ``role_rules``, read at
implementation and confirmed by D4's cosine.

``sentence_output`` is the row's declaration of a graph output that already is
the one vector a text embeds into (§5.7): the adapter checks its shape against
the entry's ``dimensions`` and returns it unchanged. A row without a
declaration — the field absent, empty, or naming nothing — stays token-level:
pooling and normalisation per the row's own rule.

An entry with a blank ``sha256`` or ``bytes`` still loads: it exists in the
listing, but nothing can be verified against it yet, so it is ``unavailable``
— a state the settings service derives when it lists the entries, not one
this module returns. :func:`entry_state` answers only what is physically
under the model directory.

The directory holds one subdirectory per entry id: the model file and the
tokenizer the entry names, plus a ``manifest.json`` the downloader writes with
the assets' checksums (at least ``{"sha256": ...}`` for the model file). A
download in progress lives under ``.partial/`` inside that subdirectory and is
moved into place when it completes; the directory itself is
``NARRE_MODEL_DIR``, defaulting to ``~/.cache/narrare/models`` (honouring
``XDG_CACHE_HOME``) — in the shipped image it is ``/var/lib/narrare/models``.
"""

import json
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from os import environ
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

DEFAULT_CATALOG_PATH = Path(__file__).parent / "catalog.json"
"""The shipped catalog, read when neither an argument nor the environment names one."""

POOLINGS = ("cls", "mean", "last")
"""How a model reduces its token states to the one vector a text embeds into."""


def _entry_text(raw: dict[str, Any], field: str, entry_id: str) -> str:
    """``raw[field]`` as text, or the refusal that it is blank."""
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"entry {entry_id!r}: {field} must be a non-empty string")
    return value


def _entry_checksum(raw: dict[str, Any], field: str, entry_id: str) -> str:
    """``raw[field]`` as text; blank is allowed, the entry is then unpinned."""
    value = raw.get(field, "")
    if not isinstance(value, str):
        raise RuntimeError(f"entry {entry_id!r}: {field} must be a string")
    return value


def _entry_int(raw: dict[str, Any], field: str, entry_id: str, minimum: int) -> int:
    """``raw[field]`` as a whole number of at least ``minimum``, by name."""
    value = raw.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"entry {entry_id!r}: {field} must be a whole number")
    if value < minimum:
        raise RuntimeError(f"entry {entry_id!r}: {field} must be at least {minimum}, not {value}")
    return value


def _entry_relative_path(raw: dict[str, Any], field: str, entry_id: str) -> str:
    """``raw[field]`` as a path that stays inside the entry's own directory.

    The downloader joins the value onto ``<model_dir>/<entry_id>/`` — an
    absolute path or a ``..`` segment would write outside it, so the row
    refuses by field and entry id before any download sees it. A plain
    subfolder (``onnx/model.onnx``, the onnx-community layout) is valid.
    """
    value = _entry_text(raw, field, entry_id)
    relative = PurePosixPath(value)
    # POSIX containment only: the image is linux/amd64-only, so a Windows-style
    # drive prefix is a legal POSIX filename and stays inside the entry directory.
    if relative.is_absolute() or ".." in relative.parts:
        raise RuntimeError(
            f"entry {entry_id!r}: {field} must stay inside the entry's directory, not {value!r}"
        )
    return value


def _entry_sentence_output(raw: dict[str, Any], entry_id: str) -> str | None:
    """The declared sentence output's name, or ``None`` for the token path.

    Absent or empty declares nothing — the row is token-level; a non-string
    value refuses by field, like every other wrong-typed value.
    """
    value = raw.get("sentence_output", "")
    if not isinstance(value, str):
        raise RuntimeError(f"entry {entry_id!r}: sentence_output must be a string")
    return value or None


@dataclass(frozen=True)
class CatalogEntry:
    """One downloadable model, exactly as the catalog file carries it."""

    id: str
    repo: str
    file: str
    tokenizer_file: str
    tokenizer_sha256: str
    tokenizer_bytes: int
    sha256: str
    bytes: int
    dimensions: int
    pooling: Literal["cls", "mean", "last"]
    normalize: bool
    role_rules: dict[str, str]
    max_tokens: int
    batch_size: int
    license_id: str
    license_requires_acceptance: bool
    languages: tuple[str, ...]
    sentence_output: str | None = None
    """The graph output that already is the sentence vector, checked by shape
    and returned unchanged; ``None`` keeps the token path (§5.7)."""

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> CatalogEntry:
        """The entry that mapping carries, or the refusal naming what is wrong.

        Every fault is refused by the field's own name and the entry's id: a
        catalog that cannot be trusted must not be half-read, and whoever
        broke it should not have to guess which line it was. Only wrong-typed
        values refuse; a missing optional field keeps its default, and a
        blank checksum string stays the unpinned entry it declares.
        """
        raw_id = raw.get("id")
        entry_id = raw_id if isinstance(raw_id, str) else ""
        if not entry_id.strip():
            raise RuntimeError(f"entry {entry_id!r}: id must be a non-empty string")
        pooling = raw.get("pooling")
        if pooling not in POOLINGS:
            raise RuntimeError(
                f"entry {entry_id!r}: pooling must be one of {', '.join(POOLINGS)}, not {pooling!r}"
            )
        normalize = raw.get("normalize", True)
        if not isinstance(normalize, bool):
            raise RuntimeError(f"entry {entry_id!r}: normalize must be true or false")
        rules_value = raw.get("role_rules", {})
        if not isinstance(rules_value, dict) or not all(
            isinstance(role, str) and isinstance(prefix, str)
            for role, prefix in cast("dict[Any, Any]", rules_value).items()
        ):
            raise RuntimeError(f"entry {entry_id!r}: role_rules must be an object of strings")
        languages_value = raw.get("languages", [])
        if not isinstance(languages_value, list) or not all(
            isinstance(code, str) for code in cast("list[Any]", languages_value)
        ):
            raise RuntimeError(f"entry {entry_id!r}: languages must be a list of strings")
        return cls(
            id=entry_id,
            repo=_entry_text(raw, "repo", entry_id),
            file=_entry_relative_path(raw, "file", entry_id),
            tokenizer_file=_entry_relative_path(raw, "tokenizer_file", entry_id),
            tokenizer_sha256=_entry_checksum(raw, "tokenizer_sha256", entry_id),
            tokenizer_bytes=_entry_int(raw, "tokenizer_bytes", entry_id, minimum=0),
            sha256=_entry_checksum(raw, "sha256", entry_id),
            bytes=_entry_int(raw, "bytes", entry_id, minimum=0),
            dimensions=_entry_int(raw, "dimensions", entry_id, minimum=1),
            pooling=pooling,
            normalize=normalize,
            role_rules=cast("dict[str, str]", rules_value),
            max_tokens=_entry_int(raw, "max_tokens", entry_id, minimum=1),
            batch_size=_entry_int(raw, "batch_size", entry_id, minimum=1),
            license_id=_entry_text(raw, "license_id", entry_id),
            license_requires_acceptance=bool(raw.get("license_requires_acceptance", False)),
            languages=tuple(cast("list[str]", languages_value)),
            sentence_output=_entry_sentence_output(raw, entry_id),
        )


@dataclass(frozen=True)
class Catalog:
    """The catalog file's content: a version and the entries in file order."""

    version: int
    entries: tuple[CatalogEntry, ...]


def load_catalog(path: Path | None = None) -> Catalog:
    """The catalog from an explicit path, ``NARRE_EMBEDDING_CATALOG`` or the shipped file.

    The file is read on every call: a per-test override of the environment
    variable must be honoured on the very next call, and a cache would hide
    it. A file that cannot be trusted — not a JSON object, wrong version
    shape, no entries or a wrong-typed ``entries``, a duplicate or malformed
    entry — refuses by name instead of listing less.
    """
    if path is None:
        configured = environ.get("NARRE_EMBEDDING_CATALOG", "").strip()
        path = Path(configured) if configured else DEFAULT_CATALOG_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: the catalog must be a JSON object")
    catalog_map = cast("dict[Any, Any]", data)
    version = catalog_map.get("catalog_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise RuntimeError(f"{path}: catalog_version must be a positive whole number")
    raw_entries = catalog_map.get("entries")
    if not isinstance(raw_entries, list):
        raise RuntimeError(f"{path}: entries must be a JSON list")
    if not raw_entries:
        raise RuntimeError(f"{path}: the catalog carries no entries")
    entries: list[CatalogEntry] = []
    seen: set[str] = set()
    for raw_entry in cast("list[Any]", raw_entries):
        entry = CatalogEntry.from_mapping(raw_entry)
        if entry.id in seen:
            raise RuntimeError(f"{path}: duplicate entry id {entry.id!r}")
        seen.add(entry.id)
        entries.append(entry)
    return Catalog(version=version, entries=tuple(entries))


def catalog_entry(
    entry_id: str, catalog: Sequence[CatalogEntry] | None = None
) -> CatalogEntry | None:
    """The entry with that id, or ``None`` when the catalog does not carry it.

    Without an explicit catalog the shipped one is read (through
    :func:`load_catalog`, so ``NARRE_EMBEDDING_CATALOG`` is honoured there).
    """
    entries = catalog if catalog is not None else load_catalog().entries
    return next((entry for entry in entries if entry.id == entry_id), None)


def model_dir() -> Path:
    """The directory the downloader fills: ``NARRE_MODEL_DIR``, else the user cache.

    The default is ``~/.cache/narrare/models``, under ``$XDG_CACHE_HOME`` when
    that is set; the shipped image bakes ``/var/lib/narrare/models`` in as the
    environment value, which lands here unchanged.
    """
    configured = environ.get("NARRE_MODEL_DIR", "").strip()
    if configured:
        return Path(configured)
    cache_root = environ.get("XDG_CACHE_HOME", "").strip() or Path.home() / ".cache"
    return Path(cache_root) / "narrare" / "models"


def entry_state(entry: CatalogEntry, model_dir: Path) -> Literal["absent", "partial", "ready"]:
    """Whether the entry's model is on disk: absent, mid-download, or verified.

    ``ready`` is answered first: the model file the entry names plus a
    ``manifest.json`` whose ``sha256`` equals the entry's pin is a completed
    install, whatever a leftover ``.partial/`` says. ``partial`` — anything
    under ``.partial/`` for this id, a download the downloader will either
    move into place or clean up — is answered next, and a manifest that
    cannot be read as a JSON object rides that answer while a download is in
    progress and is the named fault of the file once it is not. Anything else
    is ``absent``.
    """
    entry_dir = model_dir / entry.id
    partial = entry_dir / ".partial"
    manifest_path = entry_dir / "manifest.json"
    ready = False
    refused = False
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            refused = True
        else:
            if not isinstance(manifest, dict):
                refused = True
            else:
                manifest_map = cast("dict[Any, Any]", manifest)
                ready = (
                    manifest_map.get("sha256") == entry.sha256
                    and (entry_dir / entry.file).is_file()
                )
    if ready:
        return "ready"
    if partial.is_dir() and any(partial.iterdir()):
        return "partial"
    if refused:
        raise RuntimeError(f"{manifest_path}: manifest.json must be a JSON object")
    return "absent"
