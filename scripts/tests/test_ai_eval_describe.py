"""Synthetic runs; comparison reads cases, never cached totals."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING, cast

import pytest

from scripts.ai_eval.contract import CONSISTENCY, LEAF_PATHS, totals
from scripts.ai_eval.describe import (
    MIN_PAIRS_FOR_INTERVAL,
    Aggregate,
    aggregate,
    check_comparable,
    compare,
)

if TYPE_CHECKING:
    from scripts.ai_eval.contract import CaseResult, RunRecord


def _record(
    n: int = 1, *, reps: int = 1, languages: tuple[str, ...] = ("de",), score: float | None = 0
) -> RunRecord:
    cases: list[CaseResult] = [
        {
            "case_id": f"t{i}-{lang}",
            "text_id": f"t{i}",
            "lang": lang,
            "repetition": rep,
            "outcome": "ok",
            "error_code": None,
            "task_success": 1,
            "scores": {"precision": score, "task_success": 1},
            "hints": [],
            "product_latency_ms": None,
            "attempts": 1,
            "calls_complete": True,
            "calls": [],
            "answer_sha256": None,
            "prompt_version": None,
            "schema_version": None,
        }
        for i in range(n)
        for lang in languages
        for rep in range(1, reps + 1)
    ]
    return {
        "schema": 1,
        "created": "2026-12-27T00:00:00Z",
        "dataset": {
            "id": "tiny",
            "version": 1,
            "sha256": "a" * 64,
            "split": "all",
            "languages": list(languages),
            "texts": n,
            "units": n * len(languages),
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
        "repetitions": reps,
        "scorers": {"entities": "1"},
        "compatibility_key": "b" * 64,
        "cases": cases,
        "totals": totals(cases),
        "limitations": [],
        "note": "",
    }


def test_a_lockfile_difference_must_be_named_and_the_database_state_cannot() -> None:
    a, b = _record(), _record()
    b["environment"]["lock_sha256"] = "a" * 64
    assert check_comparable(a, b, allow=()) == ["environment.lock_sha256"]
    assert check_comparable(a, b, allow=("environment.lock_sha256",)) == []
    b["environment"].update(postgres="19", pgvector="0.8", schema_revision="12")
    paths = ["environment.pgvector", "environment.postgres", "environment.schema_revision"]
    assert check_comparable(a, b, allow=(*LEAF_PATHS, *paths)) == paths
    with pytest.raises(ValueError, match=r"environment\.postgres"):
        compare(a, b, allow=(*LEAF_PATHS, *paths))


def test_a_difference_outside_the_named_allowance_is_refused() -> None:
    a, b = _record(), _record()
    b["execution"]["code_version"] = "fffffff"
    with pytest.raises(ValueError, match=r"execution\.code_version"):
        compare(a, b, allow=("execution.path",))
    b["settings"]["seed"] = 0
    b["scorers"]["extra"] = "2"
    assert check_comparable(a, b, allow=LEAF_PATHS) == ["scorers.extra", "settings.seed"]


def test_the_execution_form_can_never_be_allowed() -> None:
    a, b = _record(), _record()
    a["execution"].update(kind="app", form="product")
    b["execution"].update(kind="openai-compatible", form="portable-raw")
    assert check_comparable(a, b, allow=("execution.form", "execution.kind")) == [
        "execution.form",
        "execution.kind",
    ]


def test_public_records_are_refused_on_either_side() -> None:
    local = _record()
    public = cast(
        "RunRecord",
        {k: v for k, v in local.items() if k not in ("compatibility_key", "note")}
        | {"public_key": "a" * 64},
    )
    assert check_comparable(public, local, allow=()) == ["public_record"]
    with pytest.raises(ValueError, match="public_record"):
        compare(local, public, allow=())
    with pytest.raises(ValueError, match="public_record"):
        aggregate(public, "precision")


def test_a_missing_repetition_on_one_side_is_an_error() -> None:
    a = _record(reps=2)
    b = deepcopy(a)
    b["cases"].pop()
    with pytest.raises(ValueError, match="repetition"):
        compare(a, b, allow=())
    b["cases"].append(deepcopy(b["cases"][0]))
    with pytest.raises(ValueError, match="repetition"):
        compare(a, b, allow=())


def test_mismatched_cases_cannot_silently_disappear() -> None:
    a, b = _record(), _record()
    b["cases"][0]["text_id"] = "other"
    with pytest.raises(ValueError, match="cases"):
        compare(a, b, allow=())


def test_repetitions_are_aggregated_once_per_text_and_language() -> None:
    a = _record(reps=3)
    b = deepcopy(a)
    for case, value in zip(b["cases"], [0.5, None, 1.0], strict=True):
        case["scores"]["precision"] = value
    assert aggregate(b, "precision") == {("t0", "de"): Aggregate(0.75, 2, 0, True)}
    row = compare(a, b, allow=()).metrics["precision"]["de"]
    assert row.n_pairs_evaluable == len(row.pairs) == 1
    assert row.pairs[0].difference == 0.75


def test_a_case_with_an_error_repetition_is_blocked_for_rates_and_counted_for_task_success() -> (
    None
):
    a = _record(reps=3)
    b = deepcopy(a)
    for case in b["cases"][:2]:
        case.update(
            outcome="error", error_code="timeout", task_success=0, scores={"task_success": 0}
        )
    metrics = compare(a, b, allow=()).metrics
    rate = metrics["precision"]["de"]
    assert rate.pairs[0].b == Aggregate(0, 1, 2, False)
    assert rate.pairs[0].difference is None
    assert (rate.n_pairs_evaluable, rate.n_pairs_blocked_by_error) == (0, 1)
    assert (rate.errors_a, rate.errors_b) == (0, 2)
    success = metrics["task_success"]["de"]
    assert success.pairs[0].b == Aggregate(1 / 3, 3, 2, True)
    assert success.mean_difference == pytest.approx(-2 / 3)
    assert (success.n_pairs_evaluable, success.n_pairs_blocked_by_error) == (1, 0)


def test_four_equal_gains_give_no_interval_and_the_sign_figure() -> None:
    result = compare(_record(4), _record(4, score=0.1), allow=())
    row = result.metrics["precision"]["de"]
    assert row.mean_difference == row.lowest_difference == row.highest_difference == 0.1
    assert (row.better, row.equal, row.worse, row.sign_probability) == (4, 0, 0, 0.125)
    assert row.interval is None and row.interval_reason == "too_few_independent_pairs"
    assert result.notice == (
        "Descriptive figures on few independent cases; they support no claim "
        "of a difference or of equivalence."
    )
    output = json.dumps(asdict(result), allow_nan=False)
    for key in ("verdict", "tolerance", "equivalence", "equivalent"):
        assert f'"{key}"' not in output


def test_all_zero_differences_are_reported_without_an_equivalence() -> None:
    row = compare(_record(4), _record(4), allow=()).metrics["precision"]["de"]
    assert (row.better, row.equal, row.worse, row.sign_probability) == (0, 4, 0, 1)
    assert row.mean_difference == 0


def test_sign_probability_ignores_ties_and_includes_both_tails() -> None:
    a, b = _record(6, score=0.5), _record(6, score=1)
    b["cases"][0]["scores"]["precision"] = 0
    b["cases"][1]["scores"]["precision"] = 0.5
    row = compare(a, b, allow=()).metrics["precision"]["de"]
    assert (row.better, row.equal, row.worse, row.sign_probability) == (4, 1, 1, 12 / 32)
    assert (row.lowest_difference, row.highest_difference) == (-0.5, 0.5)


def test_a_translation_counts_once_and_languages_are_reported_apart() -> None:
    a = _record(10, reps=3, languages=("de", "en"))
    b = deepcopy(a)
    for case in b["cases"]:
        if case["lang"] == "en":
            case["scores"]["precision"] = 1
    result = compare(a, b, allow=())
    assert result.n_cases == 10
    de, en = (result.metrics["precision"][lang] for lang in ("de", "en"))
    assert de.n_cases == de.equal == en.n_cases == en.better == 10
    assert de.mean_difference == 0 and en.mean_difference == 1


def test_an_interval_from_ten_pairs_is_marked_exploratory_and_reproducible() -> None:
    assert MIN_PAIRS_FOR_INTERVAL == 10
    a, b = _record(11), _record(11)
    for i, case in enumerate(b["cases"]):
        case["scores"]["precision"] = i % 2 if i < 10 else None
    first = compare(a, b, allow=()).metrics["precision"]["de"]
    assert first.interval is not None and first.interval.exploratory
    assert 0 < first.interval.low < 0.5 < first.interval.high < 1
    assert first.interval_reason is None
    b["cases"].reverse()
    assert first == compare(a, b, allow=()).metrics["precision"]["de"]
    b["cases"][1]["scores"]["precision"] = None
    assert compare(a, b, allow=()).metrics["precision"]["de"].interval is None


def test_bootstrap_preserves_the_difference_within_each_pair() -> None:
    a, b = _record(10), _record(10)
    for i, (left, right) in enumerate(zip(a["cases"], b["cases"], strict=True)):
        left["scores"]["precision"] = i / 16
        right["scores"]["precision"] = i / 16 + 0.25
    interval = compare(a, b, allow=()).metrics["precision"]["de"].interval
    assert interval is not None
    assert (interval.low, interval.high) == (0.25, 0.25)


def test_an_undefined_value_stays_undefined_in_its_pair() -> None:
    row = compare(_record(), _record(score=None), allow=()).metrics["precision"]["de"]
    assert row.pairs[0].b == Aggregate(None, 0, 0, False)
    assert row.pairs[0].difference is row.mean_difference is row.sign_probability is None
    assert row.n_pairs_evaluable == row.n_pairs_blocked_by_error == row.equal == 0


def test_json_valid_aggregates_error_repetitions_with_answer_text() -> None:
    a = _record(reps=3)
    b = deepcopy(a)
    for case in a["cases"]:
        case["scores"]["json_valid"] = 1
    for case in b["cases"]:
        case["scores"]["json_valid"] = 1
    b["cases"][0].update(
        outcome="error",
        error_code="invalid_json",
        task_success=0,
        scores={"task_success": 0, "json_valid": 0},
    )
    assert aggregate(b, "json_valid") == {("t0", "de"): Aggregate(2 / 3, 3, 1, True)}
    row = compare(a, b, allow=()).metrics["json_valid"]["de"]
    assert row.n_pairs_evaluable == 1
    assert row.pairs[0].difference == pytest.approx(-1 / 3)


def test_consistency_has_no_task_success() -> None:
    record = _record()
    record["task"] = CONSISTENCY
    record["cases"][0].update(task_success=None, scores={"unmatched_findings": 1})
    metrics = compare(record, record, allow=()).metrics
    assert "task_success" not in metrics and "precision" not in metrics
    assert metrics["unmatched_findings"]["de"].equal == 1


def test_fewer_mismatches_are_better_but_keep_the_raw_difference() -> None:
    a, b = _record(), _record()
    a["cases"][0]["scores"]["type_mismatches"] = 2
    b["cases"][0]["scores"]["type_mismatches"] = 1
    row = compare(a, b, allow=()).metrics["type_mismatches"]["de"]
    assert row.mean_difference == -1
    assert (row.better, row.worse) == (1, 0)


def test_identically_incomplete_runs_are_not_comparable() -> None:
    a = _record(reps=2)
    a["cases"].pop()
    assert check_comparable(a, a, allow=()) == ["cases.repetition"]
    with pytest.raises(ValueError, match="repetition"):
        aggregate(a, "precision")
