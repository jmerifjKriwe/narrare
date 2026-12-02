"""The committed gold set: scenes, queries, and a fingerprint of both."""

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from pathlib import Path

LANGS = ("de", "en", "fr")
KINDS = ("lexical", "semantic", "crosslingual")


class CorpusError(ValueError):
    """Raised when a cases file does not describe a usable corpus."""


@dataclass(frozen=True)
class Scene:
    id: str
    lang: str
    text: str
    source: str


@dataclass(frozen=True)
class Query:
    id: str
    lang: str
    kind: str
    text: str
    expected: tuple[str, ...]


@dataclass(frozen=True)
class Corpus:
    scenes: tuple[Scene, ...]
    queries: tuple[Query, ...]


def _as_mapping(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CorpusError(f"{where} must be an object")
    return cast("dict[str, Any]", value)


def _as_list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise CorpusError(f"{where} must be a list")
    return cast("list[object]", value)


def _as_text(entry: dict[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CorpusError(f"{where}: {key} must be a non-empty string")
    return value


def _load_scenes(raw: object) -> tuple[Scene, ...]:
    scenes: list[Scene] = []
    seen: set[str] = set()
    for item in _as_list(raw, "scenes"):
        entry = _as_mapping(item, "scene")
        scene_id = _as_text(entry, "id", "scene")
        if scene_id in seen:
            raise CorpusError(f"duplicate scene id {scene_id}")
        seen.add(scene_id)
        where = f"scene {scene_id}"
        lang = _as_text(entry, "lang", where)
        if lang not in LANGS:
            raise CorpusError(f"{where}: unknown lang {lang}")
        scenes.append(
            Scene(
                id=scene_id,
                lang=lang,
                text=_as_text(entry, "text", where),
                source=_as_text(entry, "source", where),
            )
        )
    if not scenes:
        raise CorpusError("scenes must not be empty")
    return tuple(scenes)


def _load_queries(raw: object, scene_ids: set[str]) -> tuple[Query, ...]:
    queries: list[Query] = []
    seen: set[str] = set()
    for item in _as_list(raw, "queries"):
        entry = _as_mapping(item, "query")
        query_id = _as_text(entry, "id", "query")
        if query_id in seen:
            raise CorpusError(f"duplicate query id {query_id}")
        seen.add(query_id)
        where = f"query {query_id}"
        lang = _as_text(entry, "lang", where)
        if lang not in LANGS:
            raise CorpusError(f"{where}: unknown lang {lang}")
        kind = _as_text(entry, "kind", where)
        if kind not in KINDS:
            raise CorpusError(f"{where}: unknown kind {kind}")
        expected = tuple(
            _as_id(value, where) for value in _as_list(entry.get("expected"), "expected")
        )
        if not expected:
            raise CorpusError(f"{where}: expected must name at least one scene")
        for scene_id in expected:
            if scene_id not in scene_ids:
                raise CorpusError(f"{where}: expected names unknown scene {scene_id}")
        queries.append(
            Query(
                id=query_id,
                lang=lang,
                kind=kind,
                text=_as_text(entry, "text", where),
                expected=expected,
            )
        )
    if not queries:
        raise CorpusError("queries must not be empty")
    return tuple(queries)


def _as_id(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CorpusError(f"{where}: expected entries must be non-empty strings")
    return value


def load_corpus(path: Path) -> Corpus:
    """Read a cases file, validating it before any embedding happens."""
    payload: object = json.loads(path.read_text(encoding="utf-8"))
    root = _as_mapping(payload, str(path))
    scenes = _load_scenes(root.get("scenes"))
    queries = _load_queries(root.get("queries"), {scene.id for scene in scenes})
    return Corpus(scenes=scenes, queries=queries)


def fingerprint(corpus: Corpus, chunk_size: int, limit: int) -> str:
    """Hash what makes two runs comparable: the content, the chunk size, the limit."""
    payload = {
        "scenes": [
            {"id": scene.id, "lang": scene.lang, "text": scene.text, "source": scene.source}
            for scene in corpus.scenes
        ],
        "queries": [
            {
                "id": query.id,
                "lang": query.lang,
                "kind": query.kind,
                "text": query.text,
                "expected": list(query.expected),
            }
            for query in corpus.queries
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{canonical}|{chunk_size}|{limit}".encode()).hexdigest()
