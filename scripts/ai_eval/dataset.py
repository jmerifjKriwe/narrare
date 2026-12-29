"""Load and fingerprint versioned, redistributable evaluation fixtures."""

from __future__ import annotations

import hashlib
import json
import re
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from .contract import CONSISTENCY, EXTRACTION, INTERVIEW, REWRITE, SPLITS, TASK_KEYS, CaseFacts

# Keep the portable tool independent of the app. A test checks domain parity.
ENTITY_TYPES = (
    "character",
    "location",
    "faction",
    "object",
    "system",
    "timeline",
    "event",
    "generic",
)
LANGUAGE_PATTERN = r"[a-z]{2,3}(?:-[A-Za-z0-9]+)*"
_LOCALES_PATH = Path(__file__).resolve().parents[2] / "i18n/registry/locales.json"
_TEXT_ID = re.compile(r"[a-z]+-[0-9]{2}")
_KNOWLEDGE_SPLITS = ("dev", "heldout")


class DatasetError(ValueError):
    """A fixture has an invalid or unreadable field."""


@dataclass(frozen=True)
class Text:
    text_id: str
    task: str
    split: str | None
    title: str


@dataclass(frozen=True)
class Unit:
    case_id: str
    text_id: str
    lang: str
    task: str
    payload: dict[str, object]


@dataclass(frozen=True)
class Dataset:
    id: str
    version: int
    sha256: str
    split: str
    languages: tuple[str, ...]
    texts: tuple[Text, ...]
    units: tuple[Unit, ...]


def norm(text: str) -> str:
    """Fold Unicode and whitespace for reference comparisons, leaving inner punctuation alone."""
    folded = " ".join(unicodedata.normalize("NFC", text).casefold().split())
    start, end = 0, len(folded)
    while start < end and (
        folded[start].isspace() or unicodedata.category(folded[start])[0] == "P"
    ):
        start += 1
    while end > start and (
        folded[end - 1].isspace() or unicodedata.category(folded[end - 1])[0] == "P"
    ):
        end -= 1
    return folded[start:end]


def _error(file: Path, field: str, message: str) -> DatasetError:
    return DatasetError(f"{file}: {field}: {message}")


def is_language(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(LANGUAGE_PATTERN, value) is not None


def registry_languages() -> tuple[str, ...] | None:
    """Read the app locale registry when present; the standalone copy falls back to manifests."""
    try:
        raw = _LOCALES_PATH.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise DatasetError("locales: cannot read the locale registry") from None
    try:
        parsed: object = json.loads(raw)
    except ValueError:
        raise DatasetError("locales: invalid locale registry") from None
    if not isinstance(parsed, dict):
        raise DatasetError("locales: invalid locale registry")
    locales = cast("dict[str, object]", parsed).get("locales")
    if not isinstance(locales, list):
        raise DatasetError("locales: invalid locale registry")
    values = cast("list[object]", locales)
    if not values or not all(is_language(locale) for locale in values):
        raise DatasetError("locales: invalid locale registry")
    ordered = cast("list[str]", values)
    if len(set(ordered)) != len(ordered):
        raise DatasetError("locales: invalid locale registry")
    return tuple(ordered)


def _dataset_folder(root: Path, dataset_id: str) -> Path:
    folder = root / dataset_id
    if (
        folder.name != dataset_id
        or not dataset_id
        or dataset_id in (".", "..")
        or folder.parent != root
        or folder.is_symlink()
    ):
        raise _error(root / "manifest.json", "id", "expected a dataset folder name")
    return folder


def _read(file: Path) -> bytes:
    try:
        if not file.is_file() or file.is_symlink():
            raise _error(file, "$", "expected a regular fixture file")
        return file.read_bytes()
    except OSError:
        raise _error(file, "$", "cannot read fixture") from None


def _case_files(directory: Path, files: dict[Path, bytes]) -> None:
    # Recursive globbing can suppress scan errors, producing a partial fingerprint.
    try:
        children = sorted(directory.iterdir())
    except OSError:
        raise _error(directory, "cases", "cannot enumerate case directory") from None
    for path in children:
        try:
            mode = path.lstat().st_mode
        except OSError:
            raise _error(path, "cases", "cannot inspect case entry") from None
        if stat.S_ISLNK(mode):
            raise _error(path, "cases", "symbolic links are not fixture files")
        if stat.S_ISDIR(mode):
            _case_files(path, files)
        elif path.suffix == ".json":
            files[path] = _read(path)


def _contents(folder: Path) -> tuple[_Manifest, dict[Path, bytes]]:
    manifest = folder / "manifest.json"
    files = {manifest: _read(manifest)}
    # Validate rights before even enumerating cases. Hash exactly the bytes checked.
    checked = _manifest(manifest, _json(files[manifest], manifest), folder.name)
    cases = folder / "cases"
    if cases.is_symlink() or not cases.is_dir():
        raise _error(cases, "cases", "expected a case directory")
    _case_files(cases, files)
    return checked, files


def _hash_files(folder: Path, files: dict[Path, bytes]) -> str:
    h = hashlib.sha256()
    for path, content in files.items():
        name = path.relative_to(folder).as_posix().encode("utf-8")
        # Length framing keeps names and exact bytes unambiguous in the stream.
        for part in (name, content):
            h.update(len(part).to_bytes(8, "big"))
            h.update(part)
    return h.hexdigest()


def fingerprint(root: Path, dataset_id: str) -> str:
    folder = _dataset_folder(root, dataset_id)
    _, files = _contents(folder)
    return _hash_files(folder, files)


def _object(value: object, file: Path, field: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise _error(file, field, "expected an object")
    return cast("dict[str, object]", value)


def _array(value: object, file: Path, field: str) -> list[object]:
    if not isinstance(value, list):
        raise _error(file, field, "expected a list")
    return cast("list[object]", value)


def _string(value: object, file: Path, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _error(file, field, "expected a non-empty string")
    return value


def _strings(value: object, file: Path, field: str) -> tuple[str, ...]:
    return tuple(
        _string(item, file, f"{field}[{index}]")
        for index, item in enumerate(_array(value, file, field))
    )


def _objects(value: object, file: Path, field: str) -> list[dict[str, object]]:
    return [
        _object(item, file, f"{field}[{index}]")
        for index, item in enumerate(_array(value, file, field))
    ]


def _json(content: bytes, file: Path) -> dict[str, object]:
    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise _error(file, "$", "duplicate JSON field")
        return fields

    try:
        parsed: object = json.loads(content, object_pairs_hook=unique_fields)
    except DatasetError:
        raise
    except ValueError, RecursionError:
        raise _error(file, "$", "invalid JSON") from None
    return _object(parsed, file, "$")


@dataclass(frozen=True)
class _Manifest:
    version: int
    languages: tuple[str, ...]
    tasks: tuple[str, ...]
    review: str
    contributors: frozenset[str]


def _manifest(file: Path, data: dict[str, object], dataset_id: str) -> _Manifest:
    if data.get("id") != dataset_id:
        raise _error(file, "id", "must equal the dataset folder name")
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise _error(file, "version", "expected an integer of at least one")
    languages = _strings(data.get("languages"), file, "languages")
    if not languages or len(set(languages)) != len(languages):
        raise _error(file, "languages", "expected distinct supported languages")
    registry = registry_languages()
    if registry is not None:
        if set(languages) - set(registry):
            raise _error(file, "languages", "expected languages from the locale registry")
        if languages != tuple(language for language in registry if language in languages):
            raise _error(file, "languages", "expected languages in registry order")
    elif any(not is_language(language) for language in languages):
        raise _error(file, "languages", "expected distinct supported languages")
    tasks = tuple(_object(data.get("tasks"), file, "tasks"))
    if not tasks or any(task not in TASK_KEYS for task in tasks):
        raise _error(file, "tasks", "expected declared evaluation tasks")
    review = _string(data.get("review"), file, "review")
    if review not in ("single", "double"):
        raise _error(file, "review", "expected single or double")
    rights = _object(data.get("rights"), file, "rights")
    for field in ("statement", "origin"):
        _string(rights.get(field), file, f"rights.{field}")
    confirmations = _objects(rights.get("confirmations"), file, "rights.confirmations")
    if not confirmations:
        raise _error(file, "rights.confirmations", "expected at least one confirmation")
    contributors: set[str] = set()
    for index, confirmation in enumerate(confirmations):
        path = f"rights.confirmations[{index}]"
        contributors.add(_string(confirmation.get("contributor"), file, f"{path}.contributor"))
        for field in ("date", "statement"):
            _string(confirmation.get(field), file, f"{path}.{field}")
    return _Manifest(version, languages, tasks, review, frozenset(contributors))


def _review(file: Path, data: dict[str, object], manifest: _Manifest) -> None:
    authors = _strings(data.get("authors"), file, "authors")
    if not authors or any(author not in manifest.contributors for author in authors):
        raise _error(file, "authors", "expected authors with rights confirmations")
    reviewer = data.get("reviewed_by")
    reviewers = (
        (reviewer,) if isinstance(reviewer, str) else _strings(reviewer, file, "reviewed_by")
    )
    if manifest.review == "single" and (len(reviewers) != 1 or reviewers[0] not in authors):
        raise _error(file, "reviewed_by", "single review must name one of the case's authors")
    if manifest.review == "double" and (
        len(reviewers) != 2 or len(set(reviewers)) != 2 or not (set(reviewers) - set(authors))
    ):
        raise _error(
            file,
            "reviewed_by",
            "double review must name two distinct reviewers including an independent reviewer",
        )


def content_groups(value: object) -> list[list[str]]:
    """Validate the coverage denominator and every alternative, preserving source spelling."""
    if not isinstance(value, list) or not value:
        raise DatasetError("content_terms: expected a non-empty list of groups")
    for index, group in enumerate(cast("list[object]", value)):
        if not isinstance(group, list) or not group:
            raise DatasetError(f"content_terms[{index}]: expected a non-empty list of terms")
        for offset, term in enumerate(cast("list[object]", group)):
            if not isinstance(term, str) or not norm(term):
                raise DatasetError(f"content_terms[{index}][{offset}]: expected a non-empty term")
    return cast("list[list[str]]", value)


def _unit(file: Path, path: str, unit: Unit) -> None:
    payload = unit.payload
    if unit.task == REWRITE:
        for field in ("passage", "instruction"):
            _string(payload.get(field), file, f"{path}.{field}")
        return
    ref_path = f"{path}.reference"
    reference = _object(payload.get("reference"), file, ref_path)
    if "expect_abstain" in reference and not isinstance(reference["expect_abstain"], bool):
        raise _error(file, f"{ref_path}.expect_abstain", "expected a boolean")

    if unit.task == INTERVIEW:
        if payload.get("entity_type") not in ENTITY_TYPES:
            raise _error(file, f"{path}.entity_type", "unknown entity type")
        _objects(reference.get("relations"), file, f"{ref_path}.relations")
        try:
            content_groups(reference.get("content_terms"))
        except DatasetError as error:
            raise DatasetError(f"{file}: {ref_path}.{error}") from error
        return

    if unit.task == EXTRACTION:
        entities = _objects(reference.get("entities"), file, f"{ref_path}.entities")
        for index, entity in enumerate(entities):
            entity_path = f"{ref_path}.entities[{index}]"
            _string(entity.get("name"), file, f"{entity_path}.name")
            if entity.get("type") not in ENTITY_TYPES:
                raise _error(file, f"{entity_path}.type", "unknown entity type")
            if not isinstance(entity.get("required"), bool):
                raise _error(file, f"{entity_path}.required", "expected a boolean")
            _objects(entity.get("relations"), file, f"{entity_path}.relations")
    else:
        bodies = _strings(payload.get("bodies"), file, f"{path}.bodies")
        if not bodies or sum(map(len, bodies)) > 12_000:
            raise _error(
                file, f"{path}.bodies", "expected a chapter group of at most 12,000 characters"
            )
        normalized = [norm(body) for body in bodies]
        findings = _objects(reference.get("findings"), file, f"{ref_path}.findings")
        for index, finding in enumerate(findings):
            quote_path = f"{ref_path}.findings[{index}].quotes"
            quotes = _strings(finding.get("quotes"), file, quote_path)
            if len(quotes) != 2:
                raise _error(file, quote_path, "expected two reference quotes")
            for quote_index, quote in enumerate(quotes):
                needle = norm(quote)
                if not needle or not any(needle in body for body in normalized):
                    raise _error(
                        file, f"{quote_path}[{quote_index}]", "quote is absent from the chapters"
                    )

    facts = case_facts(unit)
    if facts.expect_abstain and (facts.has_entities or facts.has_findings):
        raise _error(file, f"{ref_path}.expect_abstain", "an abstention reference must be empty")


def case_facts(unit: Unit) -> CaseFacts:
    """Read only the reference features applicable to this unit's task."""
    reference = cast("dict[str, object]", unit.payload.get("reference", {}))
    if unit.task == EXTRACTION:
        entities = cast("list[dict[str, object]]", reference.get("entities", []))
        return CaseFacts(
            expect_abstain=reference.get("expect_abstain") is True,
            has_entities=any(entity.get("required") is True for entity in entities),
            has_relations=any(entity.get("relations") for entity in entities),
        )
    if unit.task == CONSISTENCY:
        return CaseFacts(
            expect_abstain=reference.get("expect_abstain") is True,
            has_findings=bool(reference.get("findings")),
        )
    if unit.task == INTERVIEW:
        return CaseFacts(has_relations=bool(reference.get("relations")))
    return CaseFacts()


def _case(
    file: Path,
    relative: Path,
    data: dict[str, object],
    manifest: _Manifest,
) -> tuple[Text, dict[str, Unit]]:
    task = _string(data.get("task"), file, "task")
    if task not in TASK_KEYS or task not in manifest.tasks:
        raise _error(file, "task", "expected a task declared in the manifest")
    directories = relative.parts[:-1]
    if directories != (task,) and not (task == REWRITE and not directories):
        raise _error(file, "task", "does not match the case directory")
    text_id = _string(data.get("text_id"), file, "text_id")
    if not _TEXT_ID.fullmatch(text_id) or file.stem != text_id:
        raise _error(file, "text_id", "expected an identifier matching the file name")
    if task == REWRITE:
        if "split" in data:
            raise _error(file, "split", "rewrite cases do not have a split")
        split = None
    else:
        split = _string(data.get("split"), file, "split")
        if split not in _KNOWLEDGE_SPLITS:
            raise _error(file, "split", "expected dev or heldout")
    _review(file, data, manifest)
    title = _string(data.get("title"), file, "title")
    raw_units = _object(data.get("units"), file, "units")
    if not raw_units or any(lang not in manifest.languages for lang in raw_units):
        raise _error(file, "units", "expected units in declared languages")
    units: dict[str, Unit] = {}
    for lang, payload in raw_units.items():
        path = f"units.{lang}"
        unit = Unit(f"{text_id}-{lang}", text_id, lang, task, _object(payload, file, path))
        _unit(file, path, unit)
        units[lang] = unit
    return Text(text_id, task, split, title), units


def load_dataset(
    root: Path,
    dataset_id: str,
    *,
    task: str,
    split: str,
    langs: tuple[str, ...] | None = None,
) -> Dataset:
    """Load a checked slice of a fixture tree rooted at the fixtures directory."""
    folder = _dataset_folder(root, dataset_id)
    manifest_file = folder / "manifest.json"
    if split not in SPLITS or (task == REWRITE and split != "all"):
        raise _error(manifest_file, "split", "expected an admitted split for the task")
    manifest, files = _contents(folder)
    if task not in manifest.tasks:
        raise _error(manifest_file, "tasks", "requested task is not declared")
    if langs is not None and (not langs or set(langs) - set(manifest.languages)):
        raise _error(manifest_file, "languages", "expected requested languages in the manifest")

    cases_dir = folder / "cases"
    seen: set[tuple[str, str]] = set()
    languages_by_task: dict[str, set[str]] = {}
    selected: list[tuple[Text, dict[str, Unit]]] = []
    for file, content in files.items():
        if file == manifest_file:
            continue
        text, units = _case(file, file.relative_to(cases_dir), _json(content, file), manifest)
        identity = (text.task, text.text_id)
        if identity in seen:
            raise _error(file, "text_id", "duplicate text identifier for the task")
        seen.add(identity)
        languages = set(units)
        if languages_by_task.setdefault(text.task, languages) != languages:
            raise _error(file, "units", "every case of the task must carry the same languages")
        if text.task == task and (split == "all" or text.split == split):
            selected.append((text, units))

    available = languages_by_task.get(task)
    if available is None:
        raise _error(manifest_file, "tasks", "no case files for the requested task")
    if langs is not None and set(langs) - available:
        raise _error(manifest_file, "languages", "requested languages have no units for the task")
    languages = tuple(
        lang for lang in manifest.languages if lang in (available if langs is None else langs)
    )
    selected.sort(key=lambda pair: pair[0].text_id)
    return Dataset(
        dataset_id,
        manifest.version,
        _hash_files(folder, files),
        split,
        languages,
        tuple(text for text, _units in selected),
        tuple(units[lang] for _text, units in selected for lang in languages),
    )
