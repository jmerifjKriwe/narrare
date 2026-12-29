"""Offline record checks. Diagnostics contain codes and registered paths only."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from . import contract as c
from .dataset import LANGUAGE_PATTERN, DatasetError, case_facts, fingerprint, load_dataset

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .dataset import Unit

CHANNELS = ("local", "published", "submissions")
# D4/D7: the fake adapter's only form is the technical harness.
_ADAPTER_FORMS = {
    "fake": ("harness",),
    "app": ("product", "product-fake", "product-stand-in"),
    "openai-compatible": ("portable-raw",),
}
MAX_NOTE = 280
MAX_EXPORT_BYTES = 262_144
MAX_CASES = 2_000
NOTE_FRAGMENTS = ("://", "Bearer ", "sk-", "/home/", "/Users/", "@")

# Recognizable credentials in automatically copied fields, including map keys.
# Match credential signatures, never entropy.
SECRET_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9]{36}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?:AKIA|ASIA)[A-Z0-9]{16}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{35}"),
    re.compile(r"glpat-[A-Za-z0-9_-]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
)


def has_secret(value: object) -> bool:
    if isinstance(value, str):
        return any(pattern.search(value) for pattern in SECRET_PATTERNS)
    if isinstance(value, dict):
        return any(
            has_secret(k) or has_secret(v) for k, v in cast("dict[str,object]", value).items()
        )
    if isinstance(value, list):
        return any(has_secret(item) for item in cast("list[object]", value))
    return False


class InvalidRecordError(ValueError):
    """Validation failure with diagnostics consisting only of codes and field paths."""


class Validation(NamedTuple):
    verdict: str
    problems: tuple[str, ...]


def _safe(value: str) -> bool:
    return not any(fragment.casefold() in value.casefold() for fragment in NOTE_FRAGMENTS)


def _utc(value: str) -> bool:
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|\+00:00)", value
    ):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


# Shape, type and finiteness are checked first by schema_problems. The rules
# below only run on matching leaves, including optional model facts if present.
type Rule = Callable[[Any], bool]


def _pattern(regex: str) -> Rule:
    return lambda value: (
        isinstance(value, str) and _safe(value) and re.fullmatch(regex, value) is not None
    )


def _optional(rule: Rule) -> Rule:
    return lambda value: value is None or rule(value)


def _unique(values: tuple[str, ...]) -> Rule:
    return lambda items: len(set(items)) == len(items) and all(x in values for x in items)


def _integer(value: object) -> bool:
    return type(value) is int and value >= 0


def _count(value: int) -> bool:
    return value >= 0


def _positive(value: int) -> bool:
    return value >= 1


def _boolean(value: object) -> bool:
    return type(value) is bool


def valid_scorer_versions(value: object) -> bool:
    return isinstance(value, dict) and all(
        publish_label(name)
        and isinstance(version, str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", version)
        for name, version in cast("dict[object, object]", value).items()
    )


publish_label = _pattern(r"[A-Za-z0-9][A-Za-z0-9_+-]{0,40}")
_hex = _pattern("[a-fA-F0-9]{64}")
_slug = _pattern("[a-z][a-z0-9-]{0,31}")
_version = _optional(_pattern("[0-9][0-9A-Za-z._-]{0,31}"))
# SHOW server_version: bare releases or the Debian PGDG package label.
# Spaces and parentheses are fixed delimiters; the package version is one token.
_server_version = _optional(
    _pattern(
        r"(?P<release>[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}(?:devel|(?:alpha|beta|rc)[0-9]{1,2})?)"
        r"(?: \(Debian (?P=release)-[0-9]{1,4}\.pgdg[0-9]{1,3}\+[0-9]{1,4}\))?"
    )
)
_schema_revision = _optional(_pattern(r"[0-9][0-9A-Za-z._-]{0,31}|[a-fA-F0-9]{1,32}"))
_hardware_class = ("cpu", "gpu", "unknown").__contains__
_number = _optional(math.isfinite)
_language = _pattern(LANGUAGE_PATTERN)
_CASE_ID = re.compile(rf"(?P<text>[a-z]+-[0-9]{{2}})-(?P<lang>{LANGUAGE_PATTERN})")


def _languages(value: object, allowed: frozenset[str] | None = None) -> bool:
    if not isinstance(value, list):
        return False
    items = cast("list[object]", value)
    return bool(items) and all(
        _language(item) and (allowed is None or item in allowed) for item in items
    )


def _case_id(value: object, allowed: frozenset[str] | None = None) -> bool:
    if not isinstance(value, str) or not _safe(value):
        return False
    match = _CASE_ID.fullmatch(value)
    return match is not None and (allowed is None or match.group("lang") in allowed)


def _language_rule(allowed: frozenset[str], rule: str) -> Rule:
    def check(item: object) -> bool:
        if rule == "dataset.languages":
            return _languages(item, allowed)
        if rule == "cases[].lang":
            return _language(item) and isinstance(item, str) and item in allowed
        return _case_id(item, allowed)

    return check


EXPORT_PATTERNS: dict[str, Rule] = {
    "schema": lambda n: n == c.PUBLIC_SCHEMA,
    "created": _utc,
    "dataset.id": _slug,
    "dataset.version": _positive,
    "dataset.sha256": _hex,
    "dataset.split": c.SPLITS.__contains__,
    "dataset.languages": _languages,
    "dataset.texts": _count,
    "dataset.units": _count,
    "task": c.TASK_KEYS.__contains__,
    "prompt.key": _optional(c.TASK_KEYS.__contains__),
    "prompt.fingerprint": _optional(_hex),
    "output_schema.fingerprint": _optional(_hex),
    "execution.kind": c.EXECUTION_KINDS.__contains__,
    "execution.form": c.EXECUTION_FORMS.__contains__,
    "execution.stream": _boolean,
    "execution.repair_retry": _boolean,
    "execution.path": _pattern("[a-z0-9][a-z0-9-]{0,31}"),
    "execution.code_version": _pattern("unknown|[a-fA-F0-9]{7,40}(?:-dirty)?"),
    "model.provider_kind": _slug,
    "model.id": lambda s: publish_label(s) or bool(re.fullmatch("sha256:[a-fA-F0-9]{12}", s)),
    "model.facts_sha256": _hex,
    **dict.fromkeys(
        ("model.revision", "model.quantization", "model.tokenizer", "model.runtime"), publish_label
    ),
    "settings.temperature": _number,
    "settings.seed": _number,
    "settings.max_output_tokens": _optional(_integer),
    "settings.json_schema_mode": lambda s: s in (None, "none", "json_schema"),
    "environment.python": _pattern(r"3\.[0-9]+(?:\.[0-9]+)?"),
    "environment.postgres": _server_version,
    "environment.pgvector": _version,
    "environment.schema_revision": _schema_revision,
    "environment.lock_sha256": _optional(_hex),
    "environment.hardware_class": _hardware_class,
    "environment.ram_gb": _number,
    "repetitions": _positive,
    "scorers": valid_scorer_versions,
    "public_key": _hex,
    "cases[].case_id": _case_id,
    "cases[].text_id": _pattern("[a-z]+-[0-9]{2}"),
    "cases[].lang": _language,
    "cases[].repetition": _positive,
    "cases[].outcome": c.OUTCOMES.__contains__,
    "cases[].error_code": _optional(c.ERROR_CODES.__contains__),
    "cases[].task_success": lambda n: n in (0, 1, None),
    "cases[].scores": lambda scores: all(
        name in c.METRICS and _number(value) for name, value in scores.items()
    ),
    "cases[].hints": _unique(c.HINTS),
    "limitations": _unique(c.LIMITATIONS),
    "cases[].product_latency_ms": _optional(_integer),
    "cases[].attempts": _count,
    "cases[].calls_complete": _boolean,
    "cases[].calls[].seq": _positive,
    "cases[].calls[].role": lambda s: s in ("primary", "retry", "attempt"),
    "cases[].calls[].outcome": lambda s: s in ("ok", "error"),
    **{
        f"cases[].calls[].{name}": _optional(_integer)
        for name in ("http_status", "latency_ms", "input_tokens", "output_tokens")
    },
    "cases[].calls[].cost_usd": _optional(_count),
    "cases[].calls[].error_code": _optional(_pattern("[a-z0-9][a-z0-9-]{0,63}")),
    **{
        f"cases[].{name}": _optional(_hex)
        for name in ("answer_sha256", "prompt_version", "schema_version")
    },
    **{
        f"totals.{name}": _count
        for name in (
            "n_total",
            "n_ok",
            "n_error",
            "n_abstain",
            "n_unchanged",
            "n_task_success",
            "calls_listed",
            "calls_failed",
            "unknown_token_cases",
        )
    },
    "totals.input_tokens": _optional(_count),
    "totals.output_tokens": _optional(_count),
    "totals.calls_complete": _boolean,
    "totals.cost_complete": _boolean,
    "totals.error_rate": _number,
    "totals.cost_known_sum": _number,
    "totals.metrics.*.n_defined": _count,
    **{f"totals.metrics.*.{name}": _number for name in ("mean", "total", "minimum", "maximum")},
}


def _metric(name: str) -> str:
    return name if name in c.METRICS else "<field>"


def _note(value: str) -> bool:
    return len(value) <= MAX_NOTE and _safe(value)


def _model_text(value: str | None) -> bool:
    return value is None or (
        bool(value.strip()) and all(ord(char) >= 32 and ord(char) != 127 for char in value)
    )


def _ram(value: float | str | None) -> bool:
    if value is None:
        return True
    try:
        n = float(value)
    except ValueError:
        return False
    return math.isfinite(n) and n > 0


_LOCAL_CONTENT: dict[str, Rule] = {
    "note": _note,
    "cases[].hints": EXPORT_PATTERNS["cases[].hints"],
    "limitations": EXPORT_PATTERNS["limitations"],
    **{f"model.{key}": _model_text for key in c.MODEL_FACTS},
    "settings.max_output_tokens": EXPORT_PATTERNS["settings.max_output_tokens"],
    "environment.hardware_class": _hardware_class,
    "environment.ram_gb": _ram,
    **{
        f"totals.{name}": EXPORT_PATTERNS[f"totals.{name}"]
        for name in ("input_tokens", "output_tokens")
    },
    **{
        f"cases[].calls[].{name}": EXPORT_PATTERNS[f"cases[].calls[].{name}"]
        for name in ("http_status", "latency_ms", "input_tokens", "output_tokens")
    },
    "cases[].product_latency_ms": EXPORT_PATTERNS["cases[].product_latency_ms"],
}


def _value_problems(path: str, value: object, rule: Rule | None) -> list[str]:
    problems: list[str] = []
    if has_secret(value):
        problems.append(f"secret:{path}")
    if rule is not None and not rule(value):
        problems.append(f"invalid_content:{path}")
    return problems


def check_run_metadata(note: str, declared: dict[str, str]) -> None:
    """Refuse invalid CLI metadata before loading data or starting an adapter."""
    problems = _value_problems("note", note, _note)
    for name in c.MODEL_FACTS:
        if name in declared:
            problems.extend(_value_problems(f"model.{name}", declared[name], _model_text))
    for name in ("hardware_class", "ram_gb"):
        if name in declared:
            path = f"environment.{name}"
            problems.extend(_value_problems(path, declared[name], _LOCAL_CONTENT[path]))
    if problems:
        raise InvalidRecordError(", ".join(problems))


def _content(
    data: dict[str, Any],
    *,
    public: bool,
    prefix: str = "",
    path: str = "",
    allowed_languages: frozenset[str] | None = None,
) -> list[str]:
    problems: list[str] = []
    rules = EXPORT_PATTERNS if public else _LOCAL_CONTENT
    for key, value in data.items():
        field = path + key
        rule = prefix + key
        if rule == "totals.metrics":
            for metric, stats in value.items():
                if has_secret(metric):
                    problems.append("secret:totals.metrics.<field>")
                if public and metric not in c.METRICS:
                    problems.append("invalid_content:totals.metrics.<field>")
                problems.extend(
                    _content(
                        stats,
                        public=public,
                        prefix=rule + ".*.",
                        path=f"{field}.{_metric(metric)}.",
                        allowed_languages=allowed_languages,
                    )
                )
        elif rule in ("cases", "cases[].calls"):
            for i, item in enumerate(value):
                problems.extend(
                    _content(
                        item,
                        public=public,
                        prefix=rule + "[].",
                        path=f"{field}[{i}].",
                        allowed_languages=allowed_languages,
                    )
                )
        elif key == "origin":
            for name, origin in value.items():
                if name == "origin" or name not in data:
                    problems.append(f"invalid_content:{field}.<field>")
                else:
                    problems.extend(
                        _value_problems(f"{field}.{name}", origin, c.FIELD_ORIGINS.__contains__)
                    )
        elif isinstance(value, dict) and rule not in EXPORT_PATTERNS:
            problems.extend(
                _content(
                    cast("dict[str, Any]", value),
                    public=public,
                    prefix=rule + ".",
                    path=field + ".",
                    allowed_languages=allowed_languages,
                )
            )
        else:
            leaf = rules.get(rule)
            if (
                public
                and allowed_languages is not None
                and rule
                in (
                    "dataset.languages",
                    "cases[].lang",
                    "cases[].case_id",
                )
            ):
                leaf = _language_rule(allowed_languages, rule)
            problems.extend(_value_problems(field, cast("object", value), leaf))
    return problems


def _foreign_cases(root: Path, record: c.RunRecord) -> set[str]:
    """Only on a coverage miss, distinguish another task from an unknown case.

    IDs can be shared across tasks, so first exclude all IDs of this task,
    including units outside the selected split or languages.
    """
    dataset_id = record["dataset"]["id"]
    own = load_dataset(root, dataset_id, task=record["task"], split="all")
    others: set[str] = set()
    for task in c.TASK_KEYS:
        if task == record["task"]:
            continue
        try:
            other = load_dataset(root, dataset_id, task=task, split="all")
        except DatasetError:
            continue  # This fixture need not contain all four tasks.
        others.update(u.case_id for u in other.units)
    return others.difference(u.case_id for u in own.units)


def _coverage(root: Path, record: c.RunRecord, units: dict[str, Unit]) -> list[str]:
    problems: list[str] = []
    reps = record["repetitions"]
    if reps < 1:
        problems.append("invalid_count:repetitions")
    if len(units) != record["dataset"]["units"]:
        problems.append("wrong_count:dataset.units")
    if len({u.text_id for u in units.values()}) != record["dataset"]["texts"]:
        problems.append("wrong_count:dataset.texts")
    seen: set[tuple[str, int]] = set()
    foreign: set[str] | None = None
    covered = 0
    for i, case in enumerate(record["cases"]):
        path = f"cases[{i}]"
        pair = case["case_id"], case["repetition"]
        unit = units.get(pair[0])
        if pair in seen:
            problems.append(f"repeated_pair:{path}")
        elif unit is None or not 1 <= pair[1] <= reps:
            problems.append(f"extra_case:{path}")
        else:
            covered += 1
        seen.add(pair)
        if unit is None:
            if foreign is None:
                foreign = _foreign_cases(root, record)
            if pair[0] in foreign:
                problems.append(f"wrong_task:{path}.case_id")
        else:
            if unit.lang != case["lang"]:
                problems.append(f"wrong_language:{path}.lang")
            if unit.text_id != case["text_id"]:
                problems.append(f"wrong_text:{path}.text_id")
    # Never expand an untrusted repetition count into a Cartesian product.
    if covered < len(units) * reps:
        problems.append("missing_case:cases")
    return problems


def _compare(actual: Any, expected: Any, path: str = "totals") -> list[str]:
    if isinstance(expected, dict):
        problems: list[str] = []
        for key in sorted(cast("set[str]", actual.keys() | expected.keys())):
            child = f"{path}.{_metric(key) if path == 'totals.metrics' else key}"
            if key not in actual or key not in expected:
                problems.append(f"totals_mismatch:{child}")
            else:
                problems.extend(_compare(actual[key], expected[key], child))
        return problems
    if actual == expected or (
        actual is not None and expected is not None and abs(actual - expected) <= 1e-9
    ):
        return []
    return [f"totals_mismatch:{path}"]


def _checks(record: c.RunRecord, root: Path, public: bool) -> list[str]:
    ref = record["dataset"]
    task = record["task"]
    problems: list[str] = []
    try:
        data = load_dataset(root, ref["id"], task=task, split=ref["split"])
        if data.version != ref["version"]:
            problems.append("fixture_version:dataset.version")
        if data.sha256 != ref["sha256"] or fingerprint(root, ref["id"]) != ref["sha256"]:
            problems.append("fixture_digest:dataset.sha256")
    except OSError, ValueError:
        return ["unknown_fixture:dataset.id"]
    if problems:
        return problems
    languages = ref["languages"]
    if (
        not languages
        or set(languages) - set(data.languages)
        or len(set(languages)) != len(languages)
    ):
        problems.append("wrong_language:dataset.languages")
    units = {u.case_id: u for u in data.units if u.lang in languages}
    if not units:
        problems.append("empty_selection:cases")
    problems.extend(_coverage(root, record, units))
    problems.extend(_compare(record["totals"], c.totals(record["cases"])))
    key = "public_key" if public else "compatibility_key"
    if record.get(key) != (c.public_key if public else c.compatibility_key)(record):
        problems.append(f"key_mismatch:{key}")
    execution = record["execution"]
    if execution["form"] not in _ADAPTER_FORMS.get(execution["kind"], ()):
        problems.append("wrong_form:execution.form")
    problems.extend(
        _content(
            cast("dict[str, Any]", record),
            public=public,
            allowed_languages=frozenset(data.languages),
        )
    )
    if len(record["cases"]) > MAX_CASES:
        problems.append("too_many:cases")
    if public and len(c.canonical_json(record)) > MAX_EXPORT_BYTES:
        problems.append("too_large:$")
    portable = execution["kind"] == "openai-compatible" and execution["form"] == "portable-raw"
    for i, case in enumerate(record["cases"]):
        if unit := units.get(case["case_id"]):
            evidence = {
                "portable_answer": portable and case["answer_sha256"] is not None,
            }
            for issue in c.score_problems(
                task,
                case["outcome"],
                case["scores"],
                case_facts(unit),
                evidence=evidence,
                error_code=case["error_code"],
            ):
                code, path = issue.split(":", 1)
                problems.append(f"{code}:cases[{i}].{path}")
    return problems


def validate(record: object, *, datasets_root: Path, channel: str = "local") -> Validation:
    if channel not in CHANNELS:
        return Validation("inconsistent", ("wrong_channel:$",))
    public = channel != "local"
    problems = c.schema_problems(record, "public" if public else "record")
    if isinstance(record, dict) and ("compatibility_key" if public else "public_key") in record:
        problems.append("wrong_channel:$")
    if not problems:
        try:
            local = cast("c.RunRecord", record)
            if local["schema"] != c.SCHEMA:
                problems.append("invalid_schema:schema")
            else:
                problems = _checks(local, datasets_root, public)
        except ValueError, OverflowError:
            problems.append("invalid_value:$")
    return Validation("inconsistent" if problems else "consistent", tuple(problems))


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


def check_bytes(
    raw: bytes, *, datasets_root: Path, channel: str = "local"
) -> tuple[Validation, object | None]:
    if channel != "local" and len(raw) > MAX_EXPORT_BYTES:
        return Validation("inconsistent", ("too_large:$",)), None
    try:
        record: object = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except ValueError, RecursionError:
        return Validation("inconsistent", ("invalid_json:$",)), None
    return validate(record, datasets_root=datasets_root, channel=channel), record


def read_checked(
    path: Path, *, datasets_root: Path, channel: str
) -> tuple[Validation, object | None]:
    try:
        with path.open("rb") as stream:
            raw = stream.read(-1 if channel == "local" else MAX_EXPORT_BYTES + 1)
    except OSError:
        return Validation("inconsistent", ("invalid_json:$",)), None
    return check_bytes(raw, datasets_root=datasets_root, channel=channel)


def validate_file(path: Path, *, datasets_root: Path, channel: str = "local") -> Validation:
    return read_checked(path, datasets_root=datasets_root, channel=channel)[0]
