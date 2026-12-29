from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, cast

import pytest

from scripts.ai_eval.contract import (
    LEAF_PATHS,
    METRICS,
    PUBLIC_RECORD_SCHEMA,
    RECORD_SCHEMA,
    CaseFacts,
    compatibility_key,
    public_key,
    schema_problems,
    score_problems,
    totals,
)
from scripts.ai_eval.dataset import Unit, case_facts

if TYPE_CHECKING:
    from scripts.ai_eval.contract import CallRecord, CaseResult


def _call(
    *,
    cost: float | None = 0.25,
    input_tokens: int | None = 4,
    outcome: str = "ok",
) -> CallRecord:
    return {
        "seq": 1,
        "role": "primary",
        "outcome": "ok" if outcome == "ok" else "error",
        "http_status": None,
        "latency_ms": 8,
        "input_tokens": input_tokens,
        "output_tokens": 2,
        "cost_usd": cost,
        "error_code": None,
    }


def _case(
    outcome: str = "ok",
    *,
    calls: list[CallRecord] | None = None,
    calls_complete: bool = True,
    scores: dict[str, float | int | None] | None = None,
    success: int | None = None,
) -> CaseResult:
    return {
        "case_id": "ext-01-de",
        "text_id": "ext-01",
        "lang": "de",
        "repetition": 1,
        "outcome": outcome,
        "error_code": "task_failed" if outcome == "error" else None,
        "task_success": success,
        "scores": scores or {},
        "hints": [],
        "product_latency_ms": None,
        "attempts": 1,
        "calls_complete": calls_complete,
        "calls": calls or [],
        "answer_sha256": None,
        "prompt_version": None,
        "schema_version": None,
    }


def _record(case: CaseResult | None = None) -> dict[str, object]:
    cases = [case] if case is not None else []
    return {
        "schema": 1,
        "created": "2026-12-27T00:00:00Z",
        "dataset": {
            "id": "tiny",
            "version": 1,
            "sha256": "a" * 64,
            "split": "all",
            "languages": ["de"],
            "texts": 1,
            "units": 1,
        },
        "task": "knowledge.extract-entities",
        "execution": {
            "kind": "fake",
            "form": "harness",
            "path": "empty",
            "code_version": "abcdef1",
            "stream": False,
            "repair_retry": False,
        },
        "prompt": {"key": None, "fingerprint": None},
        "output_schema": {"fingerprint": None},
        "model": {
            "provider_kind": "fake",
            "id": "fake",
            "revision": None,
            "quantization": None,
            "tokenizer": None,
            "runtime": None,
            "origin": {"id": "observed"},
        },
        "settings": {
            "temperature": None,
            "max_output_tokens": None,
            "seed": None,
            "json_schema_mode": None,
            "origin": {},
        },
        "environment": {
            "python": "3.14",
            "postgres": None,
            "pgvector": None,
            "schema_revision": None,
            "lock_sha256": None,
            "hardware_class": "unknown",
            "ram_gb": None,
            "origin": {},
        },
        "repetitions": 1,
        "scorers": {"entities": "1"},
        "compatibility_key": "b" * 64,
        "cases": cases,
        "totals": totals(cases),
        "limitations": [],
        "note": "",
    }


def _change(record: dict[str, object], path: str, value: object) -> None:
    group, separator, field = path.partition(".")
    if not separator:
        record[group] = value
        return
    obj = record[group]
    assert isinstance(obj, dict)
    obj[field] = value


@pytest.mark.parametrize("target", ["model", "cases[0]"])
def test_an_unknown_key_at_any_depth_is_rejected(target: str) -> None:
    case = _case()
    record = _record(case)
    if target == "model":
        _change(record, "model.answer", "private fixture text")
    else:
        record["cases"] = [{**case, "answer": "private fixture text"}]
    problems = schema_problems(record, RECORD_SCHEMA)
    assert problems and all(f"{target}.<field>" in problem for problem in problems)
    assert "private fixture text" not in repr(problems)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_number_is_rejected(value: float) -> None:
    record = _record()
    _change(record, "settings.temperature", value)
    assert any(
        "settings.temperature" in problem for problem in schema_problems(record, RECORD_SCHEMA)
    )


def test_a_boolean_is_not_an_integer() -> None:
    record = _record()
    _change(record, "dataset.version", True)
    assert any("dataset.version" in problem for problem in schema_problems(record, RECORD_SCHEMA))


def test_unchanged_is_valid_for_rewrite_only() -> None:
    record = _record(_case("unchanged"))
    assert any("cases[0].outcome" in problem for problem in schema_problems(record, RECORD_SCHEMA))
    record["task"] = "writing.rewrite"
    assert schema_problems(record, RECORD_SCHEMA) == []


def test_totals_never_turn_an_error_into_a_count_metric() -> None:
    result = totals(
        [_case("error", scores={"type_mismatches": None}), _case(scores={"type_mismatches": 3})]
    )
    assert result["metrics"]["type_mismatches"] == {
        "n_defined": 1,
        "mean": 3,
        "total": 3,
        "minimum": 3,
        "maximum": 3,
    }


def test_case_facts_are_kept_apart_for_entities_relations_and_findings() -> None:
    consistency = Unit(
        "con-01-de",
        "con-01",
        "de",
        "knowledge.check-consistency",
        {
            "bodies": ["Ada met Bea."],
            "reference": {"findings": [{"quotes": ["Ada", "Bea"]}]},
        },
    )
    extraction = Unit(
        "ext-01-de",
        "ext-01",
        "de",
        "knowledge.extract-entities",
        {
            "reference": {
                "entities": [
                    {
                        "name": "Ada",
                        "required": True,
                        "relations": [{"target": "Bea", "type": "met"}],
                    }
                ]
            },
        },
    )
    assert case_facts(consistency) == CaseFacts(False, False, False, True)
    assert case_facts(extraction) == CaseFacts(False, True, True, False)


def test_task_success_counts_an_error_as_not_successful() -> None:
    cases = [
        _case(success=1, scores={"task_success": 1}),
        _case("error", success=0, scores={"task_success": 0}),
    ]
    result = totals(cases)
    assert result["n_task_success"] == 1
    assert result["metrics"]["task_success"]["mean"] == 0.5


def test_totals_of_an_all_failed_run_an_all_empty_run_and_a_mixed_run() -> None:
    failed = _case("error", calls=[_call(outcome="error")])
    empty = _case("abstain")
    unchanged = _case("unchanged", calls=[_call()])
    good = _case(calls=[_call()], success=1)
    result = totals([failed])
    assert (result["n_total"], result["n_error"], result["error_rate"], result["calls_failed"]) == (
        1,
        1,
        1,
        1,
    )
    result = totals([empty, empty])
    assert (result["n_abstain"], result["error_rate"], result["cost_complete"]) == (2, 0, False)
    assert totals([])["error_rate"] is None
    result = totals([failed, empty, unchanged, good])
    assert [result[k] for k in ("n_ok", "n_error", "n_abstain", "n_unchanged")] == [1, 1, 1, 1]
    assert result["error_rate"] == 0.25
    assert result["calls_listed"] == 3
    assert result["input_tokens"] == 12
    assert result["output_tokens"] == 6


def test_a_failed_case_without_a_listed_call_is_never_cost_complete() -> None:
    result = totals([_case("error")])
    assert result["cost_known_sum"] == 0
    assert result["cost_complete"] is False


def test_incomplete_call_capture_forces_unknown_tokens_and_incomplete_cost() -> None:
    result = totals([_case(calls=[_call()], calls_complete=False), _case(calls=[_call()])])
    assert result["input_tokens"] is result["output_tokens"] is None
    assert result["calls_complete"] is result["cost_complete"] is False
    assert result["unknown_token_cases"] == 1
    assert result["cost_known_sum"] == 0.5


def test_partial_costs_are_never_shown_as_a_complete_total() -> None:
    result = totals([_case(calls=[_call(), _call(cost=None, input_tokens=None)])])
    assert result["cost_known_sum"] == 0.25
    assert result["cost_complete"] is False
    assert result["input_tokens"] is None
    assert result["output_tokens"] == 4
    assert result["unknown_token_cases"] == 1
    assert totals([_case(calls=[_call()])])["cost_complete"] is True


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("dataset.id", "other"),
        ("dataset.version", 2),
        ("dataset.sha256", "d" * 64),
        ("dataset.split", "dev"),
        ("dataset.languages", ["en"]),
        ("dataset.texts", 2),
        ("dataset.units", 2),
        ("task", "writing.rewrite"),
        ("execution.kind", "app"),
        ("execution.form", "product"),
        ("execution.path", "broken"),
        ("execution.code_version", "abcdef2"),
        ("execution.stream", True),
        ("execution.repair_retry", True),
        ("prompt.key", "knowledge.extract-entities"),
        ("prompt.fingerprint", "f" * 64),
        ("output_schema.fingerprint", "f" * 64),
        ("model.provider_kind", "openai-compatible"),
        ("model.id", "changed"),
        ("model.revision", "rev"),
        ("model.quantization", "q4"),
        ("model.tokenizer", "tok"),
        ("model.runtime", "runtime"),
        ("settings.temperature", 0.5),
        ("settings.max_output_tokens", 64),
        ("settings.seed", 7),
        ("settings.json_schema_mode", "none"),
        ("environment.postgres", "17.7"),
        ("environment.pgvector", "0.8"),
        ("environment.schema_revision", "123"),
        ("environment.lock_sha256", "e" * 64),
        ("repetitions", 2),
        ("scorers", {"entities": "2"}),
    ],
)
def test_the_compatibility_key_changes_with_every_condition(path: str, value: object) -> None:
    record = _record()
    changed = deepcopy(record)
    _change(changed, path, value)
    assert compatibility_key(record) != compatibility_key(changed)


def test_the_database_state_is_not_a_leaf_path() -> None:
    assert LEAF_PATHS == (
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


def test_the_public_schema_drops_private_fields_and_allows_redacted_model_facts() -> None:
    record = _record()
    for name in ("model", "settings", "environment"):
        group = cast("dict[str, object]", record[name])
        group.pop("origin")
    record["model"] = {"provider_kind": "fake", "id": "published", "facts_sha256": "a" * 64}
    record.pop("note")
    record.pop("compatibility_key")
    record["public_key"] = "b" * 64
    assert schema_problems(record, PUBLIC_RECORD_SCHEMA) == []
    changed = deepcopy(record)
    _change(changed, "model.facts_sha256", "b" * 64)
    assert public_key(record) != public_key(changed)
    _change(changed, "model.facts_sha256", "a" * 64)
    _change(changed, "model.id", "another-label")
    _change(changed, "environment.python", "3.15")
    assert public_key(record) == public_key(changed)
    _change(changed, "model.origin", {"id": "observed"})
    assert any(
        "model.<field>" in problem for problem in schema_problems(changed, PUBLIC_RECORD_SCHEMA)
    )


def test_the_metric_registry_names_every_metric_the_scorers_emit() -> None:
    assert set(METRICS) == {
        "task_success",
        "precision",
        "recall",
        "f1",
        "type_mismatches",
        "duplicate_suggestions",
        "relation_precision",
        "relation_recall",
        "passages_located_rate",
        "false_alarms_control",
        "unmatched_findings",
        "duplicate_findings",
        "quote_pairs_without_claim",
        "claim_term_hits",
        "evidence_valid_rate",
        "correct_abstention",
        "name_correct",
        "aliases_f1",
        "tags_f1",
        "content_term_coverage",
        "json_valid",
        "answer_chars",
        "canonical_stable",
        "canonical_delta_chars",
    }


@pytest.mark.parametrize(
    ("task", "outcome", "scores", "facts", "metric"),
    [
        ("extract-entities", "ok", {"precision": 12}, CaseFacts(), "precision"),
        ("entity-interview", "abstain", {"recall": 0}, CaseFacts(), "recall"),
        ("extract-entities", "error", {"type_mismatches": 0}, CaseFacts(), "type_mismatches"),
        ("entity-interview", "error", {}, CaseFacts(), "task_success"),
        ("extract-entities", "ok", {}, CaseFacts(has_entities=True), "recall"),
        ("extract-entities", "abstain", {"relation_recall": 0}, CaseFacts(), "relation_recall"),
        (
            "extract-entities",
            "abstain",
            {"correct_abstention": 1},
            CaseFacts(),
            "correct_abstention",
        ),
        (
            "extract-entities",
            "abstain",
            {"correct_abstention": 0},
            CaseFacts(expect_abstain=True, has_entities=True),
            "correct_abstention",
        ),
        ("extract-entities", "abstain", {"recall": 0.5}, CaseFacts(has_entities=True), "recall"),
        ("extract-entities", "abstain", {"precision": 0}, CaseFacts(), "precision"),
        (
            "extract-entities",
            "ok",
            {"precision": 1, "recall": 1},
            CaseFacts(has_entities=True),
            "f1",
        ),
        (
            "check-consistency",
            "ok",
            {"false_alarms_control": 1.5},
            CaseFacts(),
            "false_alarms_control",
        ),
    ],
)
def test_score_problems_reject_range_task_and_outcome_violations(
    task: str,
    outcome: str,
    scores: dict[str, object],
    facts: CaseFacts,
    metric: str,
) -> None:
    assert any(
        metric in problem for problem in score_problems(f"knowledge.{task}", outcome, scores, facts)
    )


def test_the_registry_accepts_defined_abstention_scores_and_unobserved_rates() -> None:
    assert (
        score_problems(
            "knowledge.extract-entities",
            "abstain",
            {
                "task_success": 0,
                "recall": 0,
                "type_mismatches": 0,
                "duplicate_suggestions": 0,
                "precision": None,
            },
            CaseFacts(has_entities=True),
        )
        == []
    )
    assert (
        score_problems(
            "knowledge.extract-entities",
            "ok",
            {
                "task_success": 0,
                "recall": 0,
                "type_mismatches": 0,
                "duplicate_suggestions": 0,
            },
            CaseFacts(has_entities=True),
        )
        == []
    )


def test_an_answer_on_an_extraction_control_cannot_be_a_success() -> None:
    scores = {
        "task_success": 1,
        "type_mismatches": 0,
        "duplicate_suggestions": 0,
        "correct_abstention": 0,
    }
    problems = score_problems(
        "knowledge.extract-entities", "ok", scores, CaseFacts(expect_abstain=True)
    )
    assert problems == ["wrong_outcome_value:scores.task_success"]


def test_rewrite_never_abstains() -> None:
    record = _record(_case("abstain"))
    record["task"] = "writing.rewrite"
    assert "invalid_outcome:cases[0].outcome" in schema_problems(record, "record")
    assert score_problems("writing.rewrite", "abstain", {}, CaseFacts())


def test_canonical_rewrite_metrics_describe_the_same_product_result() -> None:
    assert score_problems("writing.rewrite", "unchanged", {"canonical_stable": 1}, CaseFacts()) == [
        "missing_metric:scores.canonical_delta_chars"
    ]


def test_public_identity_binds_every_local_model_fact_but_not_its_origin() -> None:
    from scripts.ai_eval.contract import ModelRef, model_facts_sha256

    model = ModelRef(
        provider_kind="fake",
        id="synthetic",
        revision=None,
        quantization=None,
        tokenizer=None,
        runtime=None,
        origin={},
    )
    digest = model_facts_sha256(model)
    model["origin"]["id"] = "declared"
    assert model_facts_sha256(model) == digest
    for field in ("provider_kind", "id", "revision", "quantization", "tokenizer", "runtime"):
        changed = model.copy()
        changed[field] = "different"
        assert model_facts_sha256(changed) != digest


@pytest.mark.parametrize(
    ("task", "evidence", "metric", "value"),
    [
        ("knowledge.extract-entities", "scored_predictions", "precision", 0),
        ("knowledge.extract-entities", "scored_relations", "relation_precision", 0),
        ("knowledge.check-consistency", "quotes", "evidence_valid_rate", 0),
        ("knowledge.entity-interview", "aliases", "aliases_f1", 1),
        ("knowledge.entity-interview", "tags", "tags_f1", 0),
        ("knowledge.entity-interview", "answer_text", "answer_chars", 10),
        ("knowledge.entity-interview", "portable_answer", "json_valid", 1),
        ("writing.rewrite", "product_result", "canonical_stable", 1),
        ("writing.rewrite", "product_result", "canonical_delta_chars", 0),
    ],
)
def test_answer_evidence_controls_conditional_metrics(
    task: str,
    evidence: str,
    metric: str,
    value: int,
) -> None:
    def issues(scores: dict[str, object], observed: bool) -> list[str]:
        return score_problems(task, "ok", scores, CaseFacts(), evidence={evidence: observed})

    assert f"missing_metric:scores.{metric}" in issues({}, True)
    assert f"undefined_metric:scores.{metric}" in issues({metric: value}, False)
    assert not any(problem.endswith(f".{metric}") for problem in issues({metric: value}, True))


@pytest.mark.parametrize("value", [0, 1])
def test_json_valid_is_defined_for_text_bearing_portable_errors(value: int) -> None:
    task = "knowledge.extract-entities"
    scores = {"task_success": 0, "json_valid": value}
    assert (
        score_problems(
            task,
            "error",
            scores,
            CaseFacts(),
            evidence={"portable_answer": True},
            error_code="invalid_json" if value == 0 else "wrong_shape",
        )
        == []
    )
    assert "undefined_metric:scores.json_valid" in score_problems(
        task, "error", scores, CaseFacts(), evidence={"portable_answer": False}
    )
    assert "missing_metric:scores.json_valid" in score_problems(
        task, "error", {"task_success": 0}, CaseFacts(), evidence={"portable_answer": True}
    )


@pytest.mark.parametrize(
    ("error_code", "value", "valid"),
    [
        ("invalid_json", 0, True),
        ("invalid_json", 1, False),
        ("wrong_shape", 1, True),
        ("wrong_shape", 0, False),
        ("refused", 0, True),
        ("refused", 1, True),
    ],
)
def test_json_valid_must_match_the_portable_error_kind(
    error_code: str, value: int, valid: bool
) -> None:
    problems = score_problems(
        "knowledge.extract-entities",
        "error",
        {"task_success": 0, "json_valid": value},
        CaseFacts(),
        evidence={"portable_answer": True},
        error_code=error_code,
    )
    if valid:
        assert problems == []
    else:
        assert "wrong_outcome_value:scores.json_valid" in problems


@pytest.mark.parametrize(
    ("task", "split", "path"),
    [
        ("writing.rewrite", "heldout", "dataset.split"),
        ("unknown", "dev", "task"),
        ("knowledge.entity-interview", "test", "dataset.split"),
    ],
)
def test_record_task_and_split_are_checked_even_without_cases(
    task: str, split: str, path: str
) -> None:
    record = _record()
    record["task"] = task
    _change(record, "dataset.split", split)
    assert any(problem.endswith(f":{path}") for problem in schema_problems(record, "record"))


def test_diagnostics_do_not_echo_free_text_disguised_as_a_field_name() -> None:
    secret = "unpublished fixture text\nsecond line"
    record = _record()
    record["cases"] = [_case(scores={secret: float("inf")})]
    _change(record, f"model.{secret}", "more text")
    problems = schema_problems(record, "record")
    assert any("model." in issue for issue in problems)
    assert any("cases[0].scores." in issue for issue in problems)
    assert secret not in " ".join(problems)
    assert secret not in " ".join(score_problems("writing.rewrite", "ok", {secret: 0}, CaseFacts()))


@pytest.mark.parametrize("name", ["private_manuscript_2026", "answer", "origin"])
def test_keys_unknown_at_this_path_are_never_diagnostic_text(name: str) -> None:
    record = _record()
    record["cases"] = [_case(scores={name: float("inf")})]
    _change(record, f"execution.{name}", True)
    _change(record, f"scorers.{name}", False)
    problems = schema_problems(record, "record")
    assert "unknown_field:execution.<field>" in problems
    assert "wrong_type:scorers.<field>" in problems
    assert all(name not in message for message in problems)
    assert score_problems("writing.rewrite", "ok", {name: 0}, CaseFacts()) == [
        "unknown_metric:scores.<field>"
    ]


def test_a_nonrepresentable_integer_is_rejected_before_recomputation() -> None:
    huge = 10**400
    scores = {
        "task_success": 0,
        "type_mismatches": huge,
        "duplicate_suggestions": 0,
        "precision": 0,
    }
    assert "out_of_range:scores.type_mismatches" in score_problems(
        "knowledge.extract-entities", "ok", scores, CaseFacts()
    )
    record = _record()
    record["cases"] = [_case(scores={"type_mismatches": huge})]
    assert "wrong_type:cases[0].scores.type_mismatches" in schema_problems(record, "record")


@pytest.mark.parametrize(
    ("field", "amount"),
    [
        ("type_mismatches", 10**400),
        ("type_mismatches", 10**308),
        ("type_mismatches", 1e308),
        ("cost_usd", 1e308),
        ("input_tokens", 10**308),
    ],
)
def test_unrepresentable_totals_are_reported_by_path(field: str, amount: int | float) -> None:
    if field == "cost_usd":
        case = _case(calls=[_call(cost=amount)])
        path = "totals.cost_known_sum"
    elif field == "input_tokens":
        assert isinstance(amount, int)
        case = _case(calls=[_call(input_tokens=amount)])
        path = "totals.input_tokens"
    else:
        case = _case(scores={field: amount})
        path = "totals.metrics.type_mismatches.total"
    with pytest.raises(ValueError, match=path):
        totals([case, case])
    record = _record()
    record["cases"] = [case, case]
    assert schema_problems(record, "record")


@pytest.mark.parametrize(
    ("scores", "bad"),
    [
        ({"recall": 1, "task_success": 1}, {"precision", "f1"}),
        (
            {"recall": 0, "precision": 0, "f1": 1, "type_mismatches": 1, "task_success": 1},
            {"f1", "task_success"},
        ),
        ({"recall": 0, "type_mismatches": 1}, {"precision"}),
        ({"recall": 0, "duplicate_suggestions": 1}, {"precision"}),
        ({"recall": 0.5, "precision": 1, "f1": 0.5}, {"f1"}),
        ({"recall": 1, "precision": 1, "f1": 1, "task_success": 0}, {"task_success"}),
        ({"recall": 1, "precision": 0, "f1": 0}, {"precision"}),
        ({"recall": 0, "precision": 1, "f1": 0}, {"precision"}),
        ({"recall": 1, "precision": 1, "f1": 1, "type_mismatches": 1}, {"precision"}),
    ],
)
def test_extract_scores_cannot_contradict_each_other(
    scores: dict[str, object], bad: set[str]
) -> None:
    values = {"type_mismatches": 0, "duplicate_suggestions": 0, "task_success": 0, **scores}
    problems = score_problems(
        "knowledge.extract-entities", "ok", values, CaseFacts(has_entities=True)
    )
    assert bad <= {problem.split(".")[-1] for problem in problems}


@pytest.mark.parametrize(
    ("precision", "recall", "f1", "success"),
    [
        (1, 1, 1, 1),
        (0, 0, 0, 0),
        (0.5, 1, 2 / 3, 0),
        (None, 0, None, 0),
    ],
)
def test_extract_accepts_consistent_rates_and_ambiguous_only_answers(
    precision: float | None, recall: float, f1: float | None, success: int
) -> None:
    scores = {
        "type_mismatches": 0,
        "duplicate_suggestions": 0,
        "task_success": success,
        "recall": recall,
        "precision": precision,
        "f1": f1,
    }
    assert not score_problems(
        "knowledge.extract-entities", "ok", scores, CaseFacts(has_entities=True)
    )


def test_interview_relations_and_name_constrain_success() -> None:
    scores = {
        "name_correct": 0,
        "relation_recall": 1,
        "task_success": 1,
        "content_term_coverage": 0,
    }
    problems = score_problems(
        "knowledge.entity-interview", "ok", scores, CaseFacts(has_relations=True)
    )
    assert "missing_metric:scores.relation_precision" in problems
    assert "wrong_outcome_value:scores.task_success" in problems


@pytest.mark.parametrize("field", ["postgres", "pgvector", "schema_revision", "lock_sha256"])
def test_public_identity_binds_effective_environment_only(field: str) -> None:
    record = _record()
    _change(record, "model.facts_sha256", "a" * 64)
    changed = deepcopy(record)
    for label in ("id", "revision", "quantization", "tokenizer", "runtime"):
        _change(changed, f"model.{label}", "display")
    _change(changed, "environment.hardware_class", "gpu")
    _change(changed, "environment.ram_gb", 64)
    _change(changed, "environment.python", "3.15")
    assert public_key(record) == public_key(changed)
    assert cast("dict[str,object]", changed["model"])["revision"] == "display"
    _change(changed, f"environment.{field}", "b" * 64)
    assert public_key(record) != public_key(changed)


def test_case_success_must_agree_with_the_metric_before_counting() -> None:
    record = _record(_case("error", success=1, scores={"task_success": 0}))
    assert "inconsistent_metric:cases[0].task_success" in schema_problems(record, "record")


def test_positive_recall_cannot_be_overridden_by_negative_evidence() -> None:
    scores = {"task_success": 1, "type_mismatches": 0, "duplicate_suggestions": 0, "recall": 1}
    problems = score_problems(
        "knowledge.extract-entities",
        "ok",
        scores,
        CaseFacts(has_entities=True),
        evidence={"scored_predictions": False},
    )
    assert any(problem.endswith(".precision") for problem in problems)


def test_abstention_zero_is_exact_even_for_tiny_rates() -> None:
    scores = {"task_success": 0, "type_mismatches": 0, "duplicate_suggestions": 0, "recall": 1e-12}
    assert "wrong_outcome_value:scores.recall" in score_problems(
        "knowledge.extract-entities", "abstain", scores, CaseFacts(has_entities=True)
    )


def test_declared_absence_of_predictions_cannot_hide_a_contradiction() -> None:
    scores = {
        "task_success": 1,
        "type_mismatches": 0,
        "duplicate_suggestions": 0,
        "recall": 1,
        "precision": 1,
        "f1": 1,
    }
    problems = score_problems(
        "knowledge.extract-entities",
        "ok",
        scores,
        CaseFacts(has_entities=True),
        evidence={"scored_predictions": False},
    )
    assert any(problem.endswith(".precision") for problem in problems)
