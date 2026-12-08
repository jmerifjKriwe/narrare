"""The app-owned catalog of local embedding models and the directory they fill.

``catalog.json`` is the single list of what the settings screen offers for
download: repository, the files each entry installs with their pinned
checksums, dimensions, pooling, and the licence a download must be accepted
under. It is app-owned — no vendor SDK reads or writes it — and ships with
the app, so an install knows what it may download before anything is
downloaded. A per-test override names another file through
``NARRE_EMBEDDING_CATALOG``; the shipped one is read when no override does.

A row pins **every file it installs** — for each file its path inside the
entry's directory, its sha256 and its bytes — and names which file is the
graph (``model_file``) and which is the tokenizer (``tokenizer_file``). The
graph's external weight file is one of those files, not a second thought:
``onnx/model.onnx`` carries EmbeddingGemma's graph and ``onnx/model.onnx_data``
its weights. The entry's ``bytes`` is the sum of its files' pins, and the
download, the disk check and progress all use that sum.

A row also names how the settings card presents it: the i18n keys for its
name, its languages and its licence (``label_key``, ``languages_key``,
``license_key``), the licence text's ``license_url`` and the technical
``variant`` label (``int8`` / ``fp32`` — never translated), plus, where the
2026-12-05 measurement derived them (see ``docs/superpowers/reports/
embedding-eval/minimums.md``), the ``min_ram_mb`` and ``min_disk_mb``
minimums in MiB. Each of these is optional: a row that names none still
loads, and a present one must be a non-empty string or — for the minimums —
a whole number of at least one.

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

An entry with a blank ``sha256`` or ``bytes == 0`` on any one of its files
still loads: it exists in the listing, but nothing can be verified against it
yet, so it is ``unavailable`` — a state the settings service derives when it
lists the entries, not one this module returns. :func:`entry_state` answers
only what is physically under the model directory.

The directory holds one subdirectory per entry id: the files the entry pins,
plus a ``manifest.json`` the downloader writes last with one record per file
— path, sha256 and bytes — the job's record of what it verified. A download
in progress lives under ``.partial/`` inside that subdirectory, at the same
relative path the file will land at, and is moved into place when it
completes; the directory itself is ``NARRE_MODEL_DIR``, defaulting to
``~/.cache/narrare/models`` (honouring ``XDG_CACHE_HOME``) — in the shipped
image it is ``/var/lib/narrare/models``.
"""

import json
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from datetime import datetime
from os import environ
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

DEFAULT_CATALOG_PATH = Path(__file__).parent / "catalog.json"
"""The shipped catalog, read when neither an argument nor the environment names one."""

POOLINGS = ("cls", "mean", "last")
"""How a model reduces its token states to the one vector a text embeds into."""

CATALOG_VERSION = 2
"""The one catalog shape this module reads: every row carries ``files``."""


def _entry_text(raw: dict[str, Any], field: str, entry_id: str) -> str:
    """``raw[field]`` as text, or the refusal that it is blank."""
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"entry {entry_id!r}: {field} must be a non-empty string")
    return value


def _relative_path(value: Any, label: str, entry_id: str) -> str:
    """``value`` as a path that stays inside the entry's own directory.

    The downloader joins the value onto ``<model_dir>/<entry_id>/`` — an
    absolute path or a ``..`` segment would write outside it, so the row
    refuses by field (``label``) and entry id before any download sees it. A
    plain subfolder (``onnx/model.onnx``, the onnx-community layout) is valid.
    """
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"entry {entry_id!r}: {label} must be a non-empty string")
    # POSIX containment only: the image is linux/amd64-only, so a Windows-style
    # drive prefix is a legal POSIX filename and stays inside the entry directory.
    if PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts:
        raise RuntimeError(
            f"entry {entry_id!r}: {label} must stay inside the entry's directory, not {value!r}"
        )
    return value


def _entry_relative_path(raw: dict[str, Any], field: str, entry_id: str) -> str:
    """``raw[field]`` through :func:`_relative_path`, named by the field itself."""
    return _relative_path(raw.get(field), field, entry_id)


def _entry_sentence_output(raw: dict[str, Any], entry_id: str) -> str | None:
    """The declared sentence output's name, or ``None`` for the token path.

    Absent or empty declares nothing — the row is token-level; a non-string
    value refuses by field, like every other wrong-typed value.
    """
    value = raw.get("sentence_output", "")
    if not isinstance(value, str):
        raise RuntimeError(f"entry {entry_id!r}: sentence_output must be a string")
    return value or None


def _optional_text(raw: dict[str, Any], field: str, entry_id: str) -> str | None:
    """``raw[field]`` as text when present, ``None`` when the row omits it.

    The display fields are optional: a row may name none of them yet. A
    present value must be a non-empty string — a blank one is a typo, not an
    absence — and refuses by field and entry id like every wrong-typed value.
    """
    value = raw.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"entry {entry_id!r}: {field} must be a non-empty string")
    return value


def _optional_minimum(raw: dict[str, Any], field: str, entry_id: str) -> int | None:
    """``raw[field]`` as a whole number of at least one, or ``None``.

    The measured minimums are optional like the display fields; a present
    value goes through :func:`_whole_number`, so a zero, a fraction or a
    boolean refuses by field and entry id.
    """
    value = raw.get(field)
    if value is None:
        return None
    return _whole_number(value, field, entry_id, minimum=1)


@dataclass(frozen=True)
class CatalogFile:
    """One file a row installs, exactly as the catalog file pins it.

    A blank ``sha256`` or ``bytes == 0`` is a provisional pin: the row loads,
    but nothing can be verified against it and the entry reads ``unavailable``
    until the pins land.
    """

    path: str
    """The file's path inside the entry's own directory (``onnx/model.onnx``)."""

    sha256: str
    """The digest a download or an adoption verifies this file against."""

    bytes: int
    """The byte count the file must have for its digest to count as verified."""


@dataclass(frozen=True)
class CatalogEntry:
    """One downloadable model, exactly as the catalog file carries it."""

    id: str
    repo: str
    model_file: str
    """Which pinned file is the graph the adapter runs."""
    tokenizer_file: str
    """Which pinned file is the tokenizer the adapter parses."""
    files: tuple[CatalogFile, ...]
    """Every file the entry installs, in catalog order — the download's order."""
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
    label_key: str | None = None
    """The i18n key the card renders the entry's name from; ``None`` for a row
    the settings surface does not localise yet."""
    languages_key: str | None = None
    """The i18n key the card renders the language list from; ``None`` leaves
    the raw ``languages`` codes to the reader."""
    variant: str | None = None
    """The technical quantisation label (``int8`` / ``fp32``) — never translated."""
    license_key: str | None = None
    """The i18n key the card renders the licence name from; ``None`` shows
    ``license_id`` raw."""
    license_url: str | None = None
    """The licence text's URL the acceptance links to; ``None`` for no link."""
    min_ram_mb: int | None = None
    """The measured RAM minimum in MiB (the derivation lives in the eval
    report's ``minimums.md``); ``None`` for not yet measured."""
    min_disk_mb: int | None = None
    """The measured disk minimum in MiB — the entry's ``bytes`` plus the
    downloader's headroom; ``None`` for not yet measured."""

    @property
    def bytes(self) -> int:
        """The total the download, the disk check and progress all use: the sum."""
        return sum(file.bytes for file in self.files)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> CatalogEntry:
        """The entry that mapping carries, or the refusal naming what is wrong.

        Every fault is refused by the field's own name and the entry's id: a
        catalog that cannot be trusted must not be half-read, and whoever
        broke it should not have to guess which line it was. Only wrong-typed
        values refuse; a missing optional field keeps its default, and a
        blank checksum string stays the unpinned entry it declares.
        ``model_file`` and ``tokenizer_file`` must name members of ``files``,
        and no path may name a file twice.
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
        # The scalar paths refuse before ``files`` parses: a bad ``model_file``
        # is named as the model_file fault even when ``files`` carries an
        # escape too, so the field a reader fixes is the field that is named.
        model_file = _entry_relative_path(raw, "model_file", entry_id)
        tokenizer_file = _entry_relative_path(raw, "tokenizer_file", entry_id)
        files = _entry_files(raw, entry_id)
        paths = {file.path for file in files}
        if model_file not in paths:
            raise RuntimeError(
                f"entry {entry_id!r}: model_file must name a file in files, not {model_file!r}"
            )
        if tokenizer_file not in paths:
            raise RuntimeError(
                f"entry {entry_id!r}: tokenizer_file must name a file in files,"
                f" not {tokenizer_file!r}"
            )
        return cls(
            id=entry_id,
            repo=_entry_text(raw, "repo", entry_id),
            model_file=model_file,
            tokenizer_file=tokenizer_file,
            files=files,
            dimensions=_whole_number(raw.get("dimensions"), "dimensions", entry_id, minimum=1),
            pooling=pooling,
            normalize=normalize,
            role_rules=cast("dict[str, str]", rules_value),
            max_tokens=_whole_number(raw.get("max_tokens"), "max_tokens", entry_id, minimum=1),
            batch_size=_whole_number(raw.get("batch_size"), "batch_size", entry_id, minimum=1),
            license_id=_entry_text(raw, "license_id", entry_id),
            license_requires_acceptance=bool(raw.get("license_requires_acceptance", False)),
            languages=tuple(cast("list[str]", languages_value)),
            sentence_output=_entry_sentence_output(raw, entry_id),
            label_key=_optional_text(raw, "label_key", entry_id),
            languages_key=_optional_text(raw, "languages_key", entry_id),
            variant=_optional_text(raw, "variant", entry_id),
            license_key=_optional_text(raw, "license_key", entry_id),
            license_url=_optional_text(raw, "license_url", entry_id),
            min_ram_mb=_optional_minimum(raw, "min_ram_mb", entry_id),
            min_disk_mb=_optional_minimum(raw, "min_disk_mb", entry_id),
        )


def _whole_number(value: Any, label: str, entry_id: str, minimum: int) -> int:
    """``value`` as a whole number of at least ``minimum``, named by ``label``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"entry {entry_id!r}: {label} must be a whole number")
    if value < minimum:
        raise RuntimeError(f"entry {entry_id!r}: {label} must be at least {minimum}, not {value}")
    return value


def _entry_files(raw: dict[str, Any], entry_id: str) -> tuple[CatalogFile, ...]:
    """The row's ``files`` list as pinned records, or the refusal naming the fault.

    Every path runs through the same containment rule the scalar fields use,
    named ``files[<index>].path`` so the refusal points into the list; a
    repeated path refuses by name, and each pin keeps the blank-is-provisional
    reading of the scalar fields it replaces.
    """
    files_value = raw.get("files")
    if not isinstance(files_value, list) or not files_value:
        raise RuntimeError(f"entry {entry_id!r}: files must be a non-empty JSON list")
    files: list[CatalogFile] = []
    seen: set[str] = set()
    for index, item in enumerate(cast("list[Any]", files_value)):
        label = f"files[{index}]"
        if not isinstance(item, dict):
            raise RuntimeError(f"entry {entry_id!r}: {label} must be an object")
        file_map = cast("dict[Any, Any]", item)
        path = _relative_path(file_map.get("path"), f"{label}.path", entry_id)
        sha256 = file_map.get("sha256", "")
        if not isinstance(sha256, str):
            raise RuntimeError(f"entry {entry_id!r}: {label}.sha256 must be a string")
        size = _whole_number(file_map.get("bytes"), f"{label}.bytes", entry_id, minimum=0)
        if path in seen:
            raise RuntimeError(f"entry {entry_id!r}: files names {path!r} twice")
        seen.add(path)
        files.append(CatalogFile(path=path, sha256=sha256, bytes=size))
    return tuple(files)


def entry_is_unpinned(entry: CatalogEntry) -> bool:
    """Whether any one of the entry's files carries a blank or zero pin.

    One rule for every caller: the listing's ``unavailable``, the enqueue
    refusal and the download's own refusal all read this predicate — a row a
    download may not fetch is exactly a row the listing cannot offer.
    """
    return any(not file.sha256 or file.bytes <= 0 for file in entry.files)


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
    if version != CATALOG_VERSION:
        raise RuntimeError(f"{path}: catalog_version must be {CATALOG_VERSION}, not {version}")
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


def manifest_pins(path: Path) -> dict[str, tuple[str, int]] | None:
    """The manifest's per-file records as ``path -> (sha256, bytes)``, or ``None``.

    ``None`` covers everything a manifest can be wrong about as a document:
    unreadable JSON, a non-object, a missing or non-list ``files``, a record
    that is not an object or lacks a text path, a text sha256 or a whole
    byte count. The readers — :func:`entry_state` and the provider's
    configuration check — treat ``None`` as "does not verify", never as
    "absent": the file exists, so the install it cannot prove is ``partial``.
    """
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(manifest, dict):
        return None
    files = cast("dict[Any, Any]", manifest).get("files")
    if not isinstance(files, list):
        return None
    pins: dict[str, tuple[str, int]] = {}
    for record in cast("list[Any]", files):
        if not isinstance(record, dict):
            return None
        record_map = cast("dict[Any, Any]", record)
        entry_path, sha256, size = (
            record_map.get("path"),
            record_map.get("sha256"),
            record_map.get("bytes"),
        )
        if (
            not isinstance(entry_path, str)
            or not isinstance(sha256, str)
            or isinstance(size, bool)
            or not isinstance(size, int)
        ):
            return None
        pins[entry_path] = (sha256, size)
    if len(cast("list[Any]", files)) != len(pins):
        # One record per file is what ``ready`` means: a repeated path would
        # collapse in the dict and a hand-forged manifest could read ``ready``
        # without carrying the whole set — treat it as disagreeing instead.
        return None
    return pins


def entry_state(entry: CatalogEntry, model_dir: Path) -> Literal["absent", "partial", "ready"]:
    """Whether the entry's install is on disk: absent, mid-download, or verified.

    ``ready`` is answered first, and only from the catalog's pins: every
    pinned file exists **and** ``manifest.json`` is a readable object whose
    ``files`` list carries exactly the entry's path set, each with the pinned
    sha256 and bytes. ``partial`` — the install exists but does not verify:
    a missing pinned file beside present ones, anything under ``.partial/``
    (a download the downloader will either move into place or clean up), a
    manifest missing beside present files, or a manifest that disagrees with
    the pins or cannot be read. The listing never hashes; a hand-placed,
    manifestless set reads ``partial`` until a download run adopts it by
    hashing it against the pins. ``absent`` — neither a pinned file nor a
    manifest is there.
    """
    entry_dir = model_dir / entry.id
    partial = entry_dir / ".partial"
    manifest_path = entry_dir / "manifest.json"
    verified = manifest_pins(manifest_path) if manifest_path.is_file() else None
    paths = {file.path for file in entry.files}
    ready = (
        verified is not None
        and set(verified) == paths
        and all(
            (entry_dir / file.path).is_file() and verified[file.path] == (file.sha256, file.bytes)
            for file in entry.files
        )
    )
    if ready:
        return "ready"
    exists = manifest_path.is_file() or any(
        (entry_dir / file.path).is_file() for file in entry.files
    )
    if exists:
        return "partial"
    if partial.is_dir() and any(partial.iterdir()):
        return "partial"
    return "absent"


def manifest_license_accepted_at(entry: CatalogEntry, directory: Path) -> datetime | None:
    """The entry manifest's ``license_accepted_at``, or ``None``.

    The acceptance must survive the job (spec §5.7, 2026-12-06 amendment):
    the download wrote it as a top-level key beside ``downloaded_at``, and
    this is the read both consumers share — the listing's licence mark and
    the activation's copy onto the profile. Everything a manifest can be
    wrong about (missing, unreadable, not an object, a missing or
    non-ISO value) is ``None``, never a guess: :func:`manifest_pins` reads
    the file records only, so the top-level key belongs to this reader alone.
    """
    path = directory / entry.id / "manifest.json"
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(manifest, dict):
        return None
    value = cast("dict[Any, Any]", manifest).get("license_accepted_at")
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def downloaded_bytes(entry: CatalogEntry, directory: Path) -> int | None:
    """The bytes on disk over the entry's files: landed or partial, summed.

    Each file counts once — the moved file's size once it landed, the
    partial's while the download still runs. ``None`` when nothing of this
    entry is there at all; the listing never hashes, so a hand-placed set
    counts by size alone until a run verifies it.
    """
    total = 0
    present = False
    for file in entry.files:
        landed = directory / entry.id / file.path
        if landed.is_file():
            total += landed.stat().st_size
            present = True
            continue
        partial = directory / entry.id / ".partial" / file.path
        if partial.is_file():
            total += partial.stat().st_size
            present = True
    return total if present else None
