"""Portable, closed contracts for evaluation evidence."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Literal, TypedDict, cast, get_args, get_origin, get_type_hints

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

SCHEMA = 1
PUBLIC_SCHEMA = 1
OUTCOMES = ("ok", "error", "abstain", "unchanged")
ERROR_CODES = (
    "task_failed",
    "invalid_json",
    "wrong_shape",
    "timeout",
    "refused",
    "harness_error",
    "limit_reached",
)
SPLITS = ("dev", "heldout", "all")
EXTRACTION = "knowledge.extract-entities"
CONSISTENCY = "knowledge.check-consistency"
INTERVIEW = "knowledge.entity-interview"
REWRITE = "writing.rewrite"
TASK_KEYS = (EXTRACTION, CONSISTENCY, INTERVIEW, REWRITE)
EXECUTION_KINDS = ("fake", "app", "openai-compatible")
EXECUTION_FORMS = ("harness", "product-fake", "product-stand-in", "product", "portable-raw")
PROOF_FORMS = ("harness", "product-fake", "product-stand-in")
FIELD_ORIGINS = ("observed", "declared", "unknown")
HINTS = (
    "ambiguous_surface",
    "ambiguous_relation_target",
    "quote_pair_without_claim",
    "claim_term_hit",
    "lexical_content_coverage",
    "incomplete_stream",
    "editorial_reply_and_suggestion",
    "no_proposal",
)
LIMITATIONS = (
    "request_settings_not_exposed",
    "model_revision_unknown",
    "rolled_back_attempt_not_captured",
    "calls_not_persisted",
    "truncation_not_signalled",
    "raw_generation_not_accessible",
    "versions_not_recorded_for_unchanged",
    "contradiction_not_automatically_verified",
    "heldout_is_public",
    "single_review",
    "single_rater",
    "portable_without_repair_or_retry",
    "provider_revision_unknown",
)
LEAF_PATHS = (
    "execution.path",
    "execution.code_version",
    "environment.lock_sha256",
    "model.provider_kind",
    "model.id",
    "model.revision",
    "model.quantization",
    "model.tokenizer",
    "model.runtime",
)


class DatasetRef(TypedDict):
    id: str
    version: int
    sha256: str
    split: str
    languages: list[str]
    texts: int
    units: int


class PromptRef(TypedDict):
    key: str | None
    fingerprint: str | None


class SchemaRef(TypedDict):
    fingerprint: str | None


class ExecutionRef(TypedDict):
    kind: str
    form: str
    path: str
    code_version: str
    stream: bool
    repair_retry: bool


class ModelRef(TypedDict):
    provider_kind: str
    id: str
    revision: str | None
    quantization: str | None
    tokenizer: str | None
    runtime: str | None
    origin: dict[str, str]


class Settings(TypedDict):
    temperature: float | None
    max_output_tokens: int | None
    seed: float | None
    json_schema_mode: str | None
    origin: dict[str, str]


class Environment(TypedDict):
    python: str
    postgres: str | None
    pgvector: str | None
    schema_revision: str | None
    lock_sha256: str | None
    hardware_class: str
    ram_gb: float | None
    origin: dict[str, str]


class CallRecord(TypedDict):
    seq: int
    role: Literal["primary", "retry", "attempt"]
    outcome: Literal["ok", "error"]
    http_status: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    error_code: str | None


class CaseResult(TypedDict):
    case_id: str
    text_id: str
    lang: str
    repetition: int
    outcome: str
    error_code: str | None
    task_success: int | None
    scores: dict[str, float | int | None]
    hints: list[str]
    product_latency_ms: int | None
    attempts: int
    calls_complete: bool
    calls: list[CallRecord]
    answer_sha256: str | None
    prompt_version: str | None
    schema_version: str | None


class MetricTotal(TypedDict):
    n_defined: int
    mean: float | None
    total: float | None
    minimum: float | None
    maximum: float | None


class Totals(TypedDict):
    n_total: int
    n_ok: int
    n_error: int
    n_abstain: int
    n_unchanged: int
    n_task_success: int
    error_rate: float | None
    calls_listed: int
    calls_complete: bool
    calls_failed: int
    metrics: dict[str, MetricTotal]
    input_tokens: int | None
    output_tokens: int | None
    unknown_token_cases: int
    cost_known_sum: float
    cost_complete: bool


class RunRecord(TypedDict):
    schema: int
    created: str
    dataset: DatasetRef
    task: str
    execution: ExecutionRef
    prompt: PromptRef
    output_schema: SchemaRef
    model: ModelRef
    settings: Settings
    environment: Environment
    repetitions: int
    scorers: dict[str, str]
    compatibility_key: str
    cases: list[CaseResult]
    totals: Totals
    limitations: list[str]
    note: str


# Object names index the allowed fields; container types retain their element annotations.
RECORD_SCHEMA: dict[str, dict[str, object]] = {
    obj.__name__: get_type_hints(obj)
    for obj in (
        RunRecord,
        DatasetRef,
        PromptRef,
        SchemaRef,
        ExecutionRef,
        ModelRef,
        Settings,
        Environment,
        CallRecord,
        CaseResult,
        MetricTotal,
        Totals,
    )
}
MODEL_FACTS = ("provider_kind", "id", "revision", "quantization", "tokenizer", "runtime")
_PUBLIC_MODEL_LABELS = frozenset(("revision", "quantization", "tokenizer", "runtime"))
PUBLIC_RECORD_SCHEMA = {
    name: {field: kind for field, kind in fields.items() if field != "origin"}
    for name, fields in RECORD_SCHEMA.items()
}
del PUBLIC_RECORD_SCHEMA["RunRecord"]["note"]
del PUBLIC_RECORD_SCHEMA["RunRecord"]["compatibility_key"]
PUBLIC_RECORD_SCHEMA["RunRecord"]["public_key"] = str
PUBLIC_RECORD_SCHEMA["ModelRef"]["facts_sha256"] = str
PUBLIC_RECORD_SCHEMA["ModelRef"].update(dict.fromkeys(_PUBLIC_MODEL_LABELS, str))


def _number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # JSON integers can exceed the range of the floating-point mean.
        return False


def _matches(value: object, kind: object) -> bool:
    if kind is float:
        return _number(value)
    if kind is int:
        return isinstance(value, int) and _number(value)
    if isinstance(kind, type):
        return isinstance(value, kind)
    return False


def _valid_outcome(task: object, outcome: str) -> bool:
    if task == REWRITE:
        return outcome in ("ok", "unchanged", "error")
    return task in TASK_KEYS and outcome in OUTCOMES and outcome != "unchanged"


def _metric_path(name: str) -> str:
    return name if name in METRICS else "<field>"


def schema_problems(
    value: object,
    schema: str | Mapping[str, Mapping[str, object]],
) -> list[str]:
    """Validate a local or public shape without echoing submitted values."""
    match schema:
        case "record":
            objects = RECORD_SCHEMA
        case "public":
            objects = PUBLIC_RECORD_SCHEMA
        case str():
            raise ValueError("unknown record schema")
        case _:
            objects = schema
    public = "public_key" in objects["RunRecord"]
    root = value
    task: object = cast("dict[str, object]", value).get("task") if isinstance(value, dict) else None
    problems: list[str] = []

    def object_fields(item: object, name: str, path: str) -> None:
        if not isinstance(item, dict):
            problems.append(f"wrong_type:{path or '$'}")
            return
        fields = objects[name]
        data = cast("dict[object, object]", item)
        for key in data:
            if not isinstance(key, str):
                problems.append(f"wrong_key_type:{path or '$'}")
            elif key not in fields:
                problems.append(f"unknown_field:{path}<field>")
        for key, kind in fields.items():
            field_path = f"{path}{key}"
            if key in data:
                visit(data[key], kind, field_path)
            elif not (public and name == "ModelRef" and key in _PUBLIC_MODEL_LABELS):
                problems.append(f"missing_field:{field_path}")
        if name == "RunRecord" and isinstance(task, str) and task not in TASK_KEYS:
            problems.append("invalid_task:task")
        if (
            name == "DatasetRef"
            and isinstance(split := data.get("split"), str)
            and (split not in SPLITS or (task == REWRITE and split != "all"))
        ):
            problems.append("invalid_split:dataset.split")
        if (
            name == "CaseResult"
            and isinstance(outcome := data.get("outcome"), str)
            and not _valid_outcome(task, outcome)
        ):
            problems.append(f"invalid_outcome:{path}outcome")

    def visit(item: object, kind: object, path: str) -> None:
        origin = get_origin(kind)
        args = cast("tuple[object, ...]", get_args(kind))
        if origin is list and isinstance(item, list):
            for index, child in enumerate(cast("list[object]", item)):
                visit(child, args[0], f"{path}[{index}]")
        elif origin is dict and isinstance(item, dict):
            for key, child in cast("dict[object, object]", item).items():
                if not isinstance(key, str):
                    problems.append(f"wrong_key_type:{path}")
                else:
                    label = (
                        _metric_path(key) if path.endswith((".scores", ".metrics")) else "<field>"
                    )
                    visit(child, args[1], f"{path}.{label}")
        elif origin is Literal:
            if item not in args:
                problems.append(f"invalid_value:{path}")
        elif args and origin not in (dict, list):
            if not any(_matches(item, option) for option in args):
                problems.append(f"wrong_type:{path}")
        elif isinstance(kind, type) and kind.__name__ in objects:
            object_fields(item, kind.__name__, f"{path}.")
        elif not _matches(item, kind):
            problems.append(f"wrong_type:{path}")

    object_fields(root, "RunRecord", "")
    if not problems:
        for index, case in enumerate(cast("RunRecord", root)["cases"]):
            if case["task_success"] != case["scores"].get("task_success"):
                problems.append(f"inconsistent_metric:cases[{index}].task_success")
        # Individually finite inputs can still overflow when added.
        try:
            totals(cast("RunRecord", root)["cases"])
        except ValueError as exc:
            problems.append(str(exc))
    return problems


@dataclass(frozen=True)
class CaseFacts:
    expect_abstain: bool = False
    has_entities: bool = False
    has_relations: bool = False
    has_findings: bool = False


class MetricValue(Enum):
    """A computed value is required; a conditional value needs answer-side evidence."""

    COMPUTED = auto()
    CONDITIONAL = auto()
    CONFLICT = auto()


@dataclass(frozen=True)
class Requires:
    """Answer-side evidence unavailable from the fixture alone."""

    fact: str
    implied_by: tuple[str, ...] = ()
    positive: tuple[str, ...] = ()

    def implied(self, scores: Mapping[str, object]) -> bool:
        return any(scores.get(key) is not None for key in self.implied_by) or any(
            _positive(scores, key) for key in self.positive
        )


type OutcomeValue = (
    int
    | MetricValue
    | Requires
    | Callable[[str, CaseFacts, Mapping[str, object]], float | MetricValue | None]
    | None
)


@dataclass(frozen=True)
class MetricSpec:
    tasks: tuple[str, ...]
    kind: Literal["success", "rate", "count", "characters"]
    unit: Literal["binary", "ratio", "items", "characters"]
    minimum: int
    maximum: int | None
    defined_when: str
    ok: OutcomeValue
    error: OutcomeValue
    abstain: OutcomeValue
    unchanged: OutcomeValue = None
    consistent: Callable[[float, Mapping[str, object]], bool] | None = None

    def value_for(
        self,
        task: str,
        outcome: str,
        facts: CaseFacts,
        scores: Mapping[str, object],
        *,
        evidence: Mapping[str, bool] | None = None,
    ) -> float | MetricValue | None:
        value = {
            "ok": self.ok,
            "error": self.error,
            "abstain": self.abstain,
            "unchanged": self.unchanged,
        }[outcome]
        if isinstance(value, Requires):
            observed = evidence.get(value.fact) if evidence is not None else None
            if value.implied(scores):
                if observed is False:
                    return MetricValue.CONFLICT
                observed = True
            if observed is None:
                return CONDITIONAL
            return COMPUTED if observed else None
        return value(task, facts, scores) if callable(value) else value


def _success(tasks: tuple[str, ...], when: str, **values: OutcomeValue) -> MetricSpec:
    return MetricSpec(
        tasks,
        "success",
        "binary",
        0,
        1,
        when,
        values.get("ok"),
        values.get("error"),
        values.get("abstain"),
        values.get("unchanged"),
    )


def _rate(
    tasks: tuple[str, ...],
    when: str,
    ok: OutcomeValue,
    abstain: OutcomeValue = None,
    *,
    consistent: Callable[[float, Mapping[str, object]], bool] | None = None,
) -> MetricSpec:
    return MetricSpec(tasks, "rate", "ratio", 0, 1, when, ok, None, abstain, consistent=consistent)


def _count(task: str) -> MetricSpec:
    return MetricSpec(
        (task,), "count", "items", 0, None, "ok or abstain", MetricValue.COMPUTED, None, 0
    )


def _when_fact(field: str, value: int | MetricValue) -> OutcomeValue:
    def evaluate(
        _task: str, facts: CaseFacts, _scores: Mapping[str, object]
    ) -> int | MetricValue | None:
        return value if getattr(facts, field) else None

    return evaluate


def _positive(scores: Mapping[str, object], key: str) -> bool:
    value = scores.get(key)
    return isinstance(value, (float, int)) and _number(value) and value > 0


_FALSE_POSITIVES = ("type_mismatches", "duplicate_suggestions")
_PREDICTIONS = Requires("scored_predictions", positive=("recall", *_FALSE_POSITIVES))
_RELATIONS = Requires("scored_relations", positive=("relation_recall",))


def _ok_success(task: str, facts: CaseFacts, scores: Mapping[str, object]) -> int | MetricValue:
    if task == INTERVIEW:
        if scores.get("name_correct") == 0:
            return 0
        if facts.has_relations:
            return int(scores.get("relation_recall") == scores.get("relation_precision") == 1)
        # Without a reference, a scored relation is necessarily a false positive.
        return 0 if scores.get("relation_precision") is not None else COMPUTED
    if facts.expect_abstain or any(_positive(scores, key) for key in _FALSE_POSITIVES):
        return 0
    if facts.has_entities:
        return int(scores.get("recall") == scores.get("precision") == 1)
    return 0 if scores.get("precision") is not None else COMPUTED


def _precision_consistent(value: float, scores: Mapping[str, object]) -> bool:
    if value == 1 and any(_positive(scores, key) for key in _FALSE_POSITIVES):
        return False
    return (value > 0) == _positive(scores, "recall")


def _f1(_task: str, facts: CaseFacts, scores: Mapping[str, object]) -> float | MetricValue | None:
    precision, recall = scores.get("precision"), scores.get("recall")
    if not facts.has_entities:
        return None
    if not isinstance(precision, (int, float)):
        return COMPUTED if _PREDICTIONS.implied(scores) else None
    if not isinstance(recall, (int, float)) or not (0 <= precision <= 1 and 0 <= recall <= 1):
        return COMPUTED
    return 2 * precision * recall / (precision + recall) if precision + recall else 0


COMPUTED = MetricValue.COMPUTED
CONDITIONAL = MetricValue.CONDITIONAL
_PRODUCT_RESULT = Requires("product_result", ("canonical_stable", "canonical_delta_chars"))
_ANSWER_TEXT = Requires("answer_text", ("json_valid",))
_PORTABLE_ANSWER = Requires("portable_answer")
METRICS: dict[str, MetricSpec] = {
    "task_success": _success(
        (EXTRACTION, INTERVIEW),
        "every case",
        ok=_ok_success,
        error=0,
        abstain=lambda task, facts, _: int(task == EXTRACTION and facts.expect_abstain),
    ),
    "precision": _rate(
        (EXTRACTION,), "ok with a scored prediction", _PREDICTIONS, consistent=_precision_consistent
    ),
    "recall": _rate(
        (EXTRACTION,),
        "reference entities and no error",
        _when_fact("has_entities", COMPUTED),
        _when_fact("has_entities", 0),
    ),
    "f1": _rate((EXTRACTION,), "precision and recall are both defined", _f1),
    "type_mismatches": _count(EXTRACTION),
    "duplicate_suggestions": _count(EXTRACTION),
    "relation_precision": _rate(
        (EXTRACTION, INTERVIEW),
        "ok with a scored relation",
        _RELATIONS,
        consistent=lambda value, scores: (value > 0) == _positive(scores, "relation_recall"),
    ),
    "relation_recall": _rate(
        (EXTRACTION, INTERVIEW),
        "reference relations and no error",
        _when_fact("has_relations", COMPUTED),
        _when_fact("has_relations", 0),
    ),
    "passages_located_rate": _rate(
        (CONSISTENCY,),
        "reference findings and no error",
        _when_fact("has_findings", COMPUTED),
        _when_fact("has_findings", 0),
    ),
    "false_alarms_control": _count(CONSISTENCY),
    "unmatched_findings": _count(CONSISTENCY),
    "duplicate_findings": _count(CONSISTENCY),
    "quote_pairs_without_claim": _count(CONSISTENCY),
    "claim_term_hits": _count(CONSISTENCY),
    "evidence_valid_rate": _rate((CONSISTENCY,), "ok with a quote", Requires("quotes")),
    "correct_abstention": _success(
        (EXTRACTION, CONSISTENCY),
        "expects abstention and no error",
        ok=_when_fact("expect_abstain", 0),
        abstain=_when_fact("expect_abstain", 1),
    ),
    "name_correct": _success((INTERVIEW,), "ok", ok=COMPUTED),
    "aliases_f1": _rate(
        (INTERVIEW,), "ok with reference or predicted aliases", Requires("aliases")
    ),
    "tags_f1": _rate((INTERVIEW,), "ok with reference or predicted tags", Requires("tags")),
    "content_term_coverage": _rate((INTERVIEW,), "ok; lexical hint", COMPUTED),
    "json_valid": _success(
        TASK_KEYS,
        "portable answer text, including parse failures",
        ok=_PORTABLE_ANSWER,
        error=_PORTABLE_ANSWER,
        abstain=_PORTABLE_ANSWER,
    ),
    "answer_chars": MetricSpec(
        TASK_KEYS,
        "characters",
        "characters",
        0,
        None,
        "answer text",
        _ANSWER_TEXT,
        None,
        _ANSWER_TEXT,
        _ANSWER_TEXT,
    ),
    "canonical_stable": _success(
        (REWRITE,),
        "ok or unchanged product result",
        ok=_PRODUCT_RESULT,
        unchanged=_PRODUCT_RESULT,
    ),
    "canonical_delta_chars": MetricSpec(
        (REWRITE,),
        "characters",
        "characters",
        0,
        None,
        "ok or unchanged product result",
        _PRODUCT_RESULT,
        None,
        None,
        _PRODUCT_RESULT,
    ),
}


def score_problems(
    task: str,
    outcome: str,
    scores: Mapping[str, object],
    facts: CaseFacts,
    *,
    evidence: Mapping[str, bool] | None = None,
    error_code: str | None = None,
) -> list[str]:
    """Check all decidable rules. Omitted answer facts are unknown, not false."""
    if not _valid_outcome(task, outcome):
        return ["invalid_outcome:outcome"]

    problems = [
        f"unknown_metric:scores.{_metric_path(name)}"
        for name in scores
        if name not in METRICS or task not in METRICS[name].tasks
    ]
    for name, spec in METRICS.items():
        if task not in spec.tasks:
            continue
        value = scores.get(name)
        expected = spec.value_for(task, outcome, facts, scores, evidence=evidence)
        path = f"scores.{name}"
        if expected is MetricValue.CONFLICT:
            problems.append(f"undefined_metric:{path}")
        elif value is None:
            if expected not in (None, CONDITIONAL):
                problems.append(f"missing_metric:{path}")
        elif expected is None:
            problems.append(f"undefined_metric:{path}")
        elif not _valid_metric(value, spec):
            problems.append(f"out_of_range:{path}")
        elif (
            isinstance(expected, (int, float))
            and not math.isclose(cast("float", value), expected, rel_tol=1e-9)
        ) or (
            outcome == "ok"
            and spec.consistent
            and not spec.consistent(cast("float", value), scores)
        ):
            problems.append(f"wrong_outcome_value:{path}")
    json_value = scores.get("json_valid")
    if json_value is not None and _valid_metric(json_value, METRICS["json_valid"]):
        required: int | None = None
        if outcome in ("ok", "abstain"):
            required = 1
        elif outcome == "error" and error_code == "invalid_json":
            required = 0
        elif outcome == "error" and error_code == "wrong_shape":
            required = 1
        if required is not None and json_value != required:
            problems.append("wrong_outcome_value:scores.json_valid")
    return problems


def _valid_metric(value: object, spec: MetricSpec) -> bool:
    if not isinstance(value, (int, float)) or not _number(value):
        return False
    if spec.kind != "rate" and isinstance(value, float) and not value.is_integer():
        return False
    return value >= spec.minimum and (spec.maximum is None or value <= spec.maximum)


def _checked_sum(values: Sequence[float], path: str) -> float:
    if all(_number(value) for value in values):
        try:
            result = sum(values)
            if _number(result):
                return result
        except OverflowError:
            pass
    raise ValueError(f"unrepresentable_sum:{path}")


def _token_total(
    calls: Sequence[CallRecord], field: Literal["input_tokens", "output_tokens"]
) -> int | None:
    tokens = [call[field] for call in calls]
    if None in tokens:
        return None
    total = sum(value for value in tokens if value is not None)
    if not _number(total):
        raise ValueError(f"unrepresentable_sum:totals.{field}")
    return total


def totals(cases: Sequence[CaseResult]) -> Totals:
    counts = Counter(case["outcome"] for case in cases)
    scores: dict[str, list[float | int]] = defaultdict(list)
    for case in cases:
        for name, value in case["scores"].items():
            if value is not None:
                scores[name].append(value)
    metrics: dict[str, MetricTotal] = {}
    for name, values in sorted(scores.items()):
        total = _checked_sum(values, f"totals.metrics.{_metric_path(name)}.total")
        metrics[name] = {
            "n_defined": len(values),
            "mean": total / len(values),
            "total": total,
            "minimum": min(values),
            "maximum": max(values),
        }

    calls = [call for case in cases for call in case["calls"]]
    costs = [call["cost_usd"] for call in calls]
    complete = all(case["calls_complete"] for case in cases)
    return {
        "n_total": len(cases),
        "n_ok": counts["ok"],
        "n_error": counts["error"],
        "n_abstain": counts["abstain"],
        "n_unchanged": counts["unchanged"],
        "n_task_success": sum(case["task_success"] == 1 for case in cases),
        "error_rate": counts["error"] / len(cases) if cases else None,
        "calls_listed": len(calls),
        "calls_complete": complete,
        "calls_failed": sum(call["outcome"] == "error" for call in calls),
        "metrics": metrics,
        "input_tokens": _token_total(calls, "input_tokens") if complete else None,
        "output_tokens": _token_total(calls, "output_tokens") if complete else None,
        "unknown_token_cases": sum(
            not case["calls_complete"]
            or any(
                call["input_tokens"] is None or call["output_tokens"] is None
                for call in case["calls"]
            )
            for case in cases
        ),
        "cost_known_sum": _checked_sum(
            [value for value in costs if value is not None], "totals.cost_known_sum"
        ),
        "cost_complete": complete and None not in costs and all(case["calls"] for case in cases),
    }


DATABASE_STATE_FIELDS = ("postgres", "pgvector", "schema_revision")
_ENVIRONMENT_CONDITIONS = (*DATABASE_STATE_FIELDS, "lock_sha256")
_DIRECT_CONDITIONS = (
    "dataset",
    "task",
    "execution",
    "prompt",
    "output_schema",
    "repetitions",
    "scorers",
)


def _group(record: Mapping[str, object], name: str) -> Mapping[str, object]:
    return cast("Mapping[str, object]", record[name])


def condition_fields(record: Mapping[str, object]) -> dict[str, object]:
    environment = _group(record, "environment")
    return {
        **{name: record[name] for name in _DIRECT_CONDITIONS},
        "model": {key: value for key, value in _group(record, "model").items() if key != "origin"},
        "settings": {
            key: value for key, value in _group(record, "settings").items() if key != "origin"
        },
        "environment": {key: environment[key] for key in _ENVIRONMENT_CONDITIONS},
    }


def canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def compatibility_key(record: Mapping[str, object]) -> str:
    return _digest(condition_fields(record))


def model_facts_sha256(model: ModelRef) -> str:
    return _digest({key: value for key, value in model.items() if key in MODEL_FACTS})


def public_key(record: Mapping[str, object]) -> str:
    conditions = condition_fields(record)
    # Display labels and descriptive environment metadata are not conditions.
    conditions["model"] = {"facts_sha256": _group(record, "model")["facts_sha256"]}
    return _digest(conditions)
