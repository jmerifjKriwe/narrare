"""Offline submission boundary: real runner, synthetic fixture tree and structural calls."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from copy import deepcopy
from typing import TYPE_CHECKING, Any, cast, get_args, get_origin

import pytest

from scripts.ai_eval import contract as c
from scripts.ai_eval import runner
from scripts.ai_eval.adapters.fake import FakeAdapter
from scripts.ai_eval.export import export
from scripts.ai_eval.validate import (
    EXPORT_PATTERNS,
    MAX_EXPORT_BYTES,
    check_bytes,
    validate,
    validate_file,
)
from scripts.tests.test_ai_eval_runner import dataset
from scripts.tests.test_ai_eval_runner import tree as tree

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def record(tree: Path) -> c.RunRecord:
    return asyncio.run(
        runner.run(
            dataset(tree),
            FakeAdapter("empty"),
            task=c.EXTRACTION,
            repetitions=1,
            variant="empty",
            execution={
                "kind": "fake",
                "form": "harness",
                "path": "empty",
                "code_version": "unknown",
                "stream": False,
                "repair_retry": False,
            },
            declared={"python": "3.14", "id": "daten/privat/manuskript", "revision": "private"},
            scorers={"domain": "1", "hygiene": "1.0.2"},
            limitations=[],
            note="local only",
            max_calls=0,
        )
    )


def _quality(record: c.RunRecord) -> None:
    record["execution"].update(kind="app", form="product")
    record["prompt"] = {"key": c.EXTRACTION, "fingerprint": "a" * 64}
    for case in record["cases"]:
        case["calls"] = [
            {
                "seq": 1,
                "role": "primary",
                "outcome": "ok",
                "http_status": 200,
                "error_code": None,
                "latency_ms": 2,
                "input_tokens": None,
                "output_tokens": 5,
                "cost_usd": None,
            }
        ]
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)


def _project(
    record: c.RunRecord, tree: Path, label: str | None = None, facts: dict[str, str] | None = None
) -> dict[str, Any]:
    path = tree.parent / "local.json"
    path.write_bytes(c.canonical_json(record))
    result = export(
        path,
        datasets_root=tree,
        out_dir=tree.parent / "published",
        publish_model=label,
        publish_facts=facts,
    )
    return json.loads(result.read_bytes())


def test_a_quality_record_is_exported_and_validated_as_a_submission(
    record: c.RunRecord, tree: Path
) -> None:
    _quality(record)
    local = runner.write_record(record, tree.parent / "runs")
    path = export(local, datasets_root=tree, out_dir=tree.parent / "published")
    assert path.name == local.stem + ".public.json"
    submissions = tree.parent / "submissions"
    submissions.mkdir()
    target = path.rename(submissions / path.name)
    assert validate_file(target, datasets_root=tree, channel="submissions") == ("consistent", ())
    assert json.loads(target.read_bytes())["totals"]["input_tokens"] is None


def test_a_fake_projection_stays_a_technical_proof_in_the_submissions_directory(
    record: c.RunRecord, tree: Path
) -> None:
    path = export(
        runner.write_record(record, tree.parent / "runs"),
        datasets_root=tree,
        out_dir=tree.parent / "submissions",
    )
    assert validate_file(path, datasets_root=tree, channel="submissions").verdict == "consistent"
    execution = json.loads(path.read_bytes())["execution"]
    assert (execution["kind"], execution["form"]) == ("fake", "harness")


def test_the_projection_drops_the_local_key_and_carries_a_public_key(
    record: c.RunRecord, tree: Path
) -> None:
    p = _project(record, tree)
    assert "compatibility_key" not in p and p["public_key"] == c.public_key(p)
    assert p["model"] == {
        "id": "sha256:" + hashlib.sha256(b"daten/privat/manuskript").hexdigest()[:12],
        "provider_kind": "unknown",
        "facts_sha256": c.model_facts_sha256(record["model"]),
    }
    assert all(word not in json.dumps(p) for word in ("origin", "note", "local only", "private"))
    record["environment"].update(hardware_class="gpu", ram_gb=32, python="3.15")
    labels = {"revision": "Rev_1", "tokenizer": "Tok", "quantization": "Q4", "runtime": "A+B"}
    other = _project(record, tree, "Label", labels)
    assert other["public_key"] == p["public_key"]
    assert other["environment"]["ram_gb"] == 32
    assert other["model"] == {**p["model"], **labels, "id": "Label"}
    other["public_key"] = "0" * 64
    assert (
        "key_mismatch:public_key"
        in validate(other, datasets_root=tree, channel="published").problems
    )


@pytest.mark.parametrize("fact", c.MODEL_FACTS)
def test_two_runs_that_differ_in_a_model_fact_never_share_a_public_key(
    record: c.RunRecord, tree: Path, fact: str
) -> None:
    first = _project(record, tree, "same")
    cast("dict[str,object]", record["model"])[fact] = "changed"
    record["compatibility_key"] = c.compatibility_key(record)
    assert first["public_key"] != _project(record, tree, "same")["public_key"]


@pytest.mark.parametrize(
    "label",
    [
        "Meine private Geschichte",
        "daten/privat/manuskript",
        "server.intern",
        "abc:123",
        "sha256:" + "a" * 12,
        "_abc",
        "",
        "A" * 42,
        "sk-secret",
        "SK-SECRET",
    ],
)
def test_a_private_looking_identifier_is_hashed_or_refused(
    record: c.RunRecord, tree: Path, label: str
) -> None:
    for name, facts in [(label, None), (None, {"runtime": label})]:
        with pytest.raises(ValueError, match="model"):
            _project(record, tree, name, facts)
    assert not (tree.parent / "published").exists()


def test_publish_facts_cannot_replace_the_digest(record: c.RunRecord, tree: Path) -> None:
    with pytest.raises(ValueError, match=r"model.<field>"):
        _project(record, tree, None, {"facts_sha256": "a" * 64})


def test_every_public_field_has_a_rule(record: c.RunRecord, tree: Path) -> None:
    """Walk even optional fields and map values; exercise rejection at each real path."""
    _quality(record)
    p = _project(
        record,
        tree,
        "Name",
        dict.fromkeys(("revision", "tokenizer", "quantization", "runtime"), "A"),
    )
    bad: dict[str, object] = {
        "schema": 2,
        "scorers": {"domain": "1.2.3.4"},
        "cases[].scores": {"task_success": 1, "private": 1},
        "totals.metrics.*.n_defined": -1,
        **{
            f"totals.{key}": -1
            for key in (
                "n_total",
                "n_ok",
                "n_abstain",
                "n_error",
                "n_unchanged",
                "n_task_success",
                "calls_listed",
                "calls_failed",
                "input_tokens",
                "output_tokens",
                "unknown_token_cases",
            )
        },
        "created": "2025-02-31T12:00:00Z",
        "dataset.version": 0,
        "dataset.languages": [],
        "dataset.texts": -1,
        "dataset.units": -1,
        "repetitions": 0,
        "cases[].repetition": 0,
        "cases[].attempts": -1,
        "cases[].calls[].seq": 0,
        "cases[].calls[].cost_usd": -1,
        "cases[].task_success": 2,
        "cases[].hints": ["no_proposal"] * 2,
        "limitations": ["single_review"] * 2,
    }
    paths: set[str] = set()

    def walk(name: str, data: dict[str, Any], prefix: str = "", actual: str = "") -> None:
        for key, kind in c.PUBLIC_RECORD_SCHEMA[name].items():
            path = prefix + key
            field = actual + key
            value = data[key]
            if get_origin(kind) is list and key in ("cases", "calls"):
                walk(get_args(kind)[0].__name__, value[0], path + "[].", field + "[0].")
            elif key == "metrics":
                walk(
                    get_args(kind)[1].__name__,
                    value["task_success"],
                    path + ".*.",
                    field + ".task_success.",
                )
            elif isinstance(kind, type) and kind.__name__ in c.PUBLIC_RECORD_SCHEMA:
                walk(kind.__name__, value, path + ".", field + ".")
            else:
                paths.add(path)
                data[key] = bad.get(path, "private/path")
                # A fixture/key/totals mismatch alone cannot prove the export rule.
                # Exercise the predicate directly on all schema-admissible counterexamples.
                if not c.schema_problems(p, "public") or path == "cases[].task_success":
                    assert not EXPORT_PATTERNS[path](data[key]), path
                result = validate(p, datasets_root=tree, channel="published")
                assert any(x.split(":", 1)[1].startswith(field) for x in result.problems), (
                    field,
                    result,
                )
                data[key] = value

    walk("RunRecord", p)
    assert paths == set(EXPORT_PATTERNS)
    assert validate(p, datasets_root=tree, channel="published").verdict == "consistent"


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("created", "2026-01-01T10:00:00+01:00"),
        ("created", "2026-01-01secret10:00:00Z"),
        ("model.id", "sk-test"),
        ("model.provider_kind", "sk-test"),
        ("execution.path", "sk-test"),
        ("execution.code_version", "abc123"),
        ("environment.python", "unknown"),
        ("environment.schema_revision", "host.local"),
        ("dataset.languages", ["it"]),
        ("scorers", {"private/path": "1"}),
        ("limitations", ["unknown"]),
        ("cases.0.hints", ["unknown"]),
        ("cases.0.calls.0.error_code", "sk-test"),
        ("cases.0.calls.0.error_code", "a" * 65),
        ("cases.0.answer_sha256", "a" * 63),
        ("totals.input_tokens", -1),
        ("totals.metrics.task_success.n_defined", -1),
    ],
)
def test_public_content_is_checked_even_with_matching_key(
    record: c.RunRecord, tree: Path, field: str, bad: object
) -> None:
    _quality(record)
    p = _project(record, tree)
    *parents, key = field.split(".")
    obj: Any = p
    for part in parents:
        obj = obj[0] if part == "0" else obj[part]
    obj[key] = bad
    p["public_key"] = c.public_key(p)
    assert any(
        x.startswith("invalid_content:")
        for x in validate(p, datasets_root=tree, channel="published").problems
    )


@pytest.mark.parametrize(
    "note", ["://", "Bearer ", "sk-", "/home/", "/Users/", "@", "bEaReR ", "a" * 281]
)
def test_note_checked_before_redaction(record: c.RunRecord, tree: Path, note: str) -> None:
    record["note"] = "a" * 280
    assert validate(record, datasets_root=tree).verdict == "consistent"
    record["note"] = note
    with pytest.raises(ValueError, match="invalid_content:note"):
        _project(record, tree)
    assert not (tree.parent / "published").exists()


def _two_call_quality(
    record: c.RunRecord,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    _quality(record)
    case = cast("dict[str, Any]", record["cases"][0])
    first = cast("dict[str, Any]", case["calls"][0])
    second: dict[str, Any] = {**first, "seq": 2, "role": "retry"}
    case["calls"] = [first, second]
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    return case, first, second


@pytest.mark.parametrize(
    ("field", "first_value", "second_value"),
    [("input_tokens", -10, 20), ("output_tokens", -10, 20), ("latency_ms", -1, 2)],
)
def test_negative_call_counts_and_latencies_are_refused(
    record: c.RunRecord,
    tree: Path,
    field: str,
    first_value: int,
    second_value: int,
) -> None:
    _case, first, second = _two_call_quality(record)
    projection = _project(record, tree)
    first[field] = first_value
    second[field] = second_value
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    path = f"invalid_content:cases[0].calls[0].{field}"
    assert path in validate(record, datasets_root=tree).problems
    projection["cases"][0]["calls"][0][field] = first_value
    projection["cases"][0]["calls"][1][field] = second_value
    projection["totals"] = c.totals(projection["cases"])
    projection["public_key"] = c.public_key(projection)
    assert path in validate(projection, datasets_root=tree, channel="submissions").problems


def test_negative_product_latency_is_refused(record: c.RunRecord, tree: Path) -> None:
    _quality(record)
    projection = _project(record, tree)
    record["cases"][0]["product_latency_ms"] = -1
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert (
        "invalid_content:cases[0].product_latency_ms"
        in validate(record, datasets_root=tree).problems
    )
    projection["cases"][0]["product_latency_ms"] = -1
    projection["public_key"] = c.public_key(projection)
    assert (
        "invalid_content:cases[0].product_latency_ms"
        in validate(projection, datasets_root=tree, channel="published").problems
    )


@pytest.mark.parametrize("field", ["input_tokens", "output_tokens"])
def test_negative_token_totals_are_refused(record: c.RunRecord, tree: Path, field: str) -> None:
    _quality(record)
    projection = _project(record, tree)
    record["totals"][field] = -1
    record["compatibility_key"] = c.compatibility_key(record)
    assert f"invalid_content:totals.{field}" in validate(record, datasets_root=tree).problems
    projection["totals"][field] = -1
    projection["public_key"] = c.public_key(projection)
    assert (
        f"invalid_content:totals.{field}"
        in validate(projection, datasets_root=tree, channel="submissions").problems
    )


def test_negative_counts_are_refused_with_incomplete_capture(
    record: c.RunRecord, tree: Path
) -> None:
    _quality(record)
    case = record["cases"][0]
    call = case["calls"][0]
    call.update(input_tokens=-10, output_tokens=-20)
    case["calls_complete"] = False
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    problems = validate(record, datasets_root=tree).problems
    assert "invalid_content:cases[0].calls[0].input_tokens" in problems
    assert "invalid_content:cases[0].calls[0].output_tokens" in problems


def test_zero_counts_and_latencies_are_accepted(record: c.RunRecord, tree: Path) -> None:
    _quality(record)
    case = record["cases"][0]
    call = case["calls"][0]
    call.update(input_tokens=0, output_tokens=0, latency_ms=0)
    case["product_latency_ms"] = 0
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert validate(record, datasets_root=tree).problems == ()
    projection = _project(record, tree)
    assert validate(projection, datasets_root=tree, channel="published").problems == ()


def test_an_answer_like_key_at_depth_is_rejected_naming_the_path(
    record: c.RunRecord, tree: Path
) -> None:
    _quality(record)
    p = _project(record, tree)
    p["cases"][0]["calls"][0]["private_answer"] = "private text"
    assert validate(p, datasets_root=tree, channel="submissions").problems == (
        "unknown_field:cases[0].calls[0].<field>",
    )


@pytest.mark.parametrize(
    ("metric", "value", "code"),
    [
        ("name_correct", 1, "unknown_metric"),
        ("recall", 1, "undefined_metric"),
        ("precision", 12, "out_of_range"),
    ],
)
def test_registry_with_matching_totals(
    record: c.RunRecord, tree: Path, metric: str, value: int, code: str
) -> None:
    case = record["cases"][0]
    if metric == "precision":
        case["outcome"] = "ok"
    case["scores"][metric] = value
    record["totals"] = c.totals(record["cases"])
    assert f"{code}:cases[0].scores.{metric}" in validate(record, datasets_root=tree).problems


def test_order_coverage_totals_key_content_and_registry(record: c.RunRecord, tree: Path) -> None:
    cases = record["cases"]
    cases[0]["lang"] = "fr"
    cases[0]["text_id"] = "text-99"
    cases[0]["scores"]["name_correct"] = 1
    cases[1] = deepcopy(cases[0])
    cases[2]["repetition"] = 2
    record["note"] = "@"
    record["compatibility_key"] = "a" * 64
    result = validate(record, datasets_root=tree)
    codes = list(dict.fromkeys(x.split(":")[0] for x in result.problems))
    assert set(codes[:-4]) == {
        "wrong_language",
        "wrong_text",
        "repeated_pair",
        "extra_case",
        "missing_case",
    }
    assert codes[-4:] == ["totals_mismatch", "key_mismatch", "invalid_content", "unknown_metric"]


def test_a_fabricated_total_is_inconsistent(record: c.RunRecord, tree: Path) -> None:
    record["totals"]["cost_known_sum"] = 1e-9
    assert validate(record, datasets_root=tree).verdict == "consistent"
    record["totals"]["metrics"]["task_success"]["mean"] = 1.01
    assert validate(record, datasets_root=tree).problems == (
        "totals_mismatch:totals.metrics.task_success.mean",
    )


def test_a_record_from_an_older_fixture_version_still_validates(
    record: c.RunRecord, tree: Path
) -> None:
    new = shutil.copytree(tree / "knowledge-v1", tree / "knowledge-v2")
    manifest = new / "manifest.json"
    manifest.write_text(
        json.dumps({**json.loads(manifest.read_text()), "version": 2, "id": "knowledge-v2"})
    )
    assert validate(record, datasets_root=tree).verdict == "consistent"
    record["dataset"]["version"] = 2
    record["dataset"]["sha256"] = "0" * 64
    assert validate(record, datasets_root=tree).problems[:2] == (
        "fixture_version:dataset.version",
        "fixture_digest:dataset.sha256",
    )


@pytest.mark.parametrize("channel", ["submissions", "published"])
def test_channels_are_disjoint(record: c.RunRecord, tree: Path, channel: str) -> None:
    assert "wrong_channel:$" in validate(record, datasets_root=tree, channel=channel).problems
    assert "wrong_channel:$" in validate(_project(record, tree), datasets_root=tree).problems
    assert validate(record, datasets_root=tree, channel="private").verdict == "inconsistent"


def _refresh_keys(record: c.RunRecord) -> None:
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)


def _portable_record(tree: Path) -> c.RunRecord:
    record = asyncio.run(
        runner.run(
            dataset(tree),
            FakeAdapter("empty"),
            task=c.EXTRACTION,
            repetitions=1,
            variant="empty",
            execution={
                "kind": "openai-compatible",
                "form": "portable-raw",
                "path": "empty",
                "code_version": "unknown",
                "stream": True,
                "repair_retry": False,
            },
            declared={},
            scorers={"domain": "1", "hygiene": "1"},
            limitations=[],
            max_calls=0,
        )
    )
    record["environment"]["python"] = "3.14"
    for case in record["cases"]:
        case["scores"]["json_valid"] = 1
    _refresh_keys(record)
    return record


def _portable_error_record(tree: Path, error_code: str, value: int) -> c.RunRecord:
    record = _portable_record(tree)
    record["cases"][0].update(outcome="error", error_code=error_code, task_success=0)
    record["cases"][0]["scores"] = {"task_success": 0, "json_valid": value}
    _refresh_keys(record)
    return record


@pytest.mark.parametrize(("error_code", "value"), [("invalid_json", 1), ("wrong_shape", 0)])
def test_portable_error_code_and_json_valid_cannot_contradict(
    tree: Path, error_code: str, value: int
) -> None:
    record = _portable_error_record(tree, error_code, value)
    problems = validate(record, datasets_root=tree).problems
    assert "wrong_outcome_value:cases[0].scores.json_valid" in problems
    assert not any(
        problem.startswith(("totals_mismatch:", "key_mismatch:")) for problem in problems
    )
    with pytest.raises(ValueError, match=r"wrong_outcome_value:cases\[0\]\.scores\.json_valid"):
        _project(record, tree)


@pytest.mark.parametrize(
    ("error_code", "value"),
    [("invalid_json", 0), ("wrong_shape", 1), ("refused", 0), ("refused", 1)],
)
def test_portable_error_code_and_json_valid_valid_combinations(
    tree: Path, error_code: str, value: int
) -> None:
    record = _portable_error_record(tree, error_code, value)
    assert validate(record, datasets_root=tree).problems == ()
    projection = _project(record, tree)
    assert validate(projection, datasets_root=tree, channel="published").problems == ()


def test_portable_successful_case_requires_json_valid_one(tree: Path) -> None:
    record = _portable_record(tree)
    assert validate(record, datasets_root=tree).problems == ()
    case = record["cases"][0]
    case.update(outcome="ok", error_code=None, task_success=0)
    case["scores"] = {
        "task_success": 0,
        "type_mismatches": 0,
        "duplicate_suggestions": 0,
        "correct_abstention": 0,
        "answer_chars": 12,
        "json_valid": 1,
    }
    _refresh_keys(record)
    assert validate(record, datasets_root=tree).problems == ()
    case["scores"]["json_valid"] = 0
    _refresh_keys(record)
    assert (
        "wrong_outcome_value:cases[0].scores.json_valid"
        in validate(record, datasets_root=tree).problems
    )


def test_validate_accepts_languages_declared_by_the_fixture_manifest(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import dataset as dataset_module
    from scripts.ai_eval.dataset import load_dataset

    registry = tmp_path / "locales.json"
    registry.write_text(json.dumps({"locales": ["es", "de", "en"]}), encoding="utf-8")
    monkeypatch.setattr(dataset_module, "_LOCALES_PATH", registry, raising=False)
    root = tmp_path / "copied-fixtures"
    shutil.copytree(tree, root)
    manifest_path = root / "knowledge-v1/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["languages"] = ["es", "de", "en"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    for case_path in (root / "knowledge-v1/cases" / c.EXTRACTION).glob("*.json"):
        data = json.loads(case_path.read_text(encoding="utf-8"))
        data["units"]["es"] = data["units"]["de"]
        case_path.write_text(json.dumps(data), encoding="utf-8")
    data = load_dataset(root, "knowledge-v1", task=c.EXTRACTION, split="dev", langs=("es",))
    record = asyncio.run(
        runner.run(
            data,
            FakeAdapter("empty"),
            task=c.EXTRACTION,
            repetitions=1,
            variant="empty",
            execution={
                "kind": "fake",
                "form": "harness",
                "path": "empty",
                "code_version": "unknown",
                "stream": False,
                "repair_retry": False,
            },
            declared={},
            scorers={"domain": "1"},
            limitations=[],
            max_calls=0,
        )
    )
    assert record["dataset"]["languages"] == ["es"]
    assert validate(record, datasets_root=root).problems == ()


def test_validate_requires_json_valid_for_text_bearing_portable_cases(tree: Path) -> None:
    record = asyncio.run(
        runner.run(
            dataset(tree),
            FakeAdapter("empty"),
            task=c.EXTRACTION,
            repetitions=1,
            variant="empty",
            execution={
                "kind": "openai-compatible",
                "form": "portable-raw",
                "path": "empty",
                "code_version": "unknown",
                "stream": True,
                "repair_retry": False,
            },
            declared={},
            scorers={"domain": "1", "hygiene": "1"},
            limitations=[],
            max_calls=0,
        )
    )
    assert all(case["answer_sha256"] is not None for case in record["cases"])
    problems = validate(record, datasets_root=tree).problems
    assert sum(
        problem.startswith("missing_metric:cases[") and problem.endswith(".scores.json_valid")
        for problem in problems
    ) == len(record["cases"])
    for case in record["cases"]:
        case["scores"]["json_valid"] = 1
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert validate(record, datasets_root=tree).problems == ()
    record["cases"][0]["answer_sha256"] = None
    record["cases"][0]["scores"]["json_valid"] = 0
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert any(
        problem.startswith("undefined_metric:") and problem.endswith(".scores.json_valid")
        for problem in validate(record, datasets_root=tree).problems
    )


def test_an_oversized_export_is_refused(record: c.RunRecord, tree: Path) -> None:
    p = _project(record, tree)
    path = tree.parent / "size.json"
    path.write_bytes(c.canonical_json(p).ljust(262144))
    assert validate_file(path, datasets_root=tree, channel="published").verdict == "consistent"
    path.write_bytes(path.read_bytes() + b" ")
    assert validate_file(path, datasets_root=tree, channel="published").problems == ("too_large:$",)
    record["repetitions"] = 500
    record["cases"] = [
        {**case, "repetition": rep} for case in record["cases"] for rep in range(1, 501)
    ]
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert validate(record, datasets_root=tree).verdict == "consistent"
    with pytest.raises(ValueError, match="too_large"):
        export(
            runner.write_record(record, tree.parent / "runs"),
            datasets_root=tree,
            out_dir=tree.parent / "oversize",
        )
    assert not (tree.parent / "oversize").exists()
    record["cases"].append(record["cases"][0])
    assert "too_many:cases" in validate(record, datasets_root=tree).problems


def test_validate_writes_nothing_and_rejections_are_private(
    record: c.RunRecord, tree: Path
) -> None:
    path = runner.write_record(record, tree.parent / "runs")
    before = {f: f.read_bytes() for f in tree.parent.rglob("*") if f.is_file()}
    assert validate_file(path, datasets_root=tree, channel="local").verdict == "consistent"
    assert before == {f: f.read_bytes() for f in tree.parent.rglob("*") if f.is_file()}
    for payload in [b"private", b'{"private":1,"private":2}', b"\xff", b"[" * 2000]:
        path.write_bytes(payload)
        assert validate_file(path, datasets_root=tree, channel="local").problems == (
            "invalid_json:$",
        )
        with pytest.raises(ValueError) as err:
            export(path, datasets_root=tree)
        assert path.name in str(err.value) and "private" not in str(err.value)


def test_wrong_task_case_is_named(record: c.RunRecord, tree: Path) -> None:
    folder = tree / "knowledge-v1" / "cases" / c.INTERVIEW
    source = folder / "text-01.json"
    target = folder / "person-01.json"
    target.write_text(json.dumps({**json.loads(source.read_text()), "text_id": "person-01"}))
    record["dataset"]["sha256"] = dataset(tree).sha256
    record["cases"][0].update(case_id="person-01-de", text_id="person-01")
    record["compatibility_key"] = c.compatibility_key(record)
    problems = validate(record, datasets_root=tree).problems
    assert "wrong_task:cases[0].case_id" in problems
    assert "extra_case:cases[0]" in problems and "missing_case:cases" in problems


def test_overflow_stops_before_fixture_lookup(record: c.RunRecord, tree: Path) -> None:
    _quality(record)
    for case in record["cases"]:
        case["calls"][0]["cost_usd"] = 1e308
    assert validate(record, datasets_root=tree / "missing").problems == (
        "unrepresentable_sum:totals.cost_known_sum",
    )


def test_an_unknown_metric_and_its_totals_never_echo_content(
    record: c.RunRecord, tree: Path
) -> None:
    p = _project(record, tree)
    p["cases"][0]["scores"]["private_text"] = 1
    p["totals"] = c.totals(p["cases"])
    result = validate(p, datasets_root=tree, channel="submissions")
    assert "unknown_metric:cases[0].scores.<field>" in result.problems
    assert "invalid_content:totals.metrics.<field>" in result.problems
    assert "private_text" not in repr(result)


def test_export_never_overwrites_a_local_run_through_a_link(
    record: c.RunRecord, tree: Path
) -> None:
    local = runner.write_record(record, tree.parent / "runs")
    original = local.read_bytes()
    target = tree.parent / (local.stem + ".public.json")
    target.symlink_to(local)
    with pytest.raises(ValueError, match="unsafe_output"):
        export(local, datasets_root=tree, out_dir=tree.parent)
    assert local.read_bytes() == original


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("postgres", "19"),
        ("pgvector", "0.8.1"),
        ("schema_revision", "2_alpha-4"),
        ("lock_sha256", "b" * 64),
    ],
)
def test_effective_environment_changes_public_identity(
    record: c.RunRecord, tree: Path, key: str, value: str
) -> None:
    original = _project(record, tree)
    cast("dict[str,object]", record["environment"])[key] = value
    record["compatibility_key"] = c.compatibility_key(record)
    assert _project(record, tree)["public_key"] != original["public_key"]


def test_a_language_subset_is_checked_against_the_selected_units(
    record: c.RunRecord, tree: Path
) -> None:
    record["dataset"].update(languages=["en"], units=2)
    record["cases"] = [case for case in record["cases"] if case["lang"] == "en"]
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    assert validate(record, datasets_root=tree).verdict == "consistent"
    record["cases"].pop()
    record["totals"] = c.totals(record["cases"])
    assert validate(record, datasets_root=tree).problems == ("missing_case:cases",)


@pytest.mark.parametrize(
    ("kind", "form"),
    [
        ("fake", "product"),
        ("fake", "portable-raw"),
        ("fake", "product-fake"),
        ("app", "harness"),
        ("app", "portable-raw"),
        ("openai-compatible", "product"),
    ],
)
def test_rekeying_cannot_promote_a_fake_or_mislabel_an_adapter(
    record: c.RunRecord, tree: Path, kind: str, form: str
) -> None:
    projection = _project(record, tree)
    projection["execution"].update(kind=kind, form=form)
    projection["public_key"] = c.public_key(projection)
    assert (
        "wrong_form:execution.form"
        in validate(projection, datasets_root=tree, channel="submissions").problems
    )
    record["execution"].update(kind=kind, form=form)
    record["compatibility_key"] = c.compatibility_key(record)
    with pytest.raises(ValueError, match=r"wrong_form:execution\.form"):
        _project(record, tree)


@pytest.mark.parametrize(
    ("kind", "form"),
    [
        ("app", "product-fake"),
        ("app", "product-stand-in"),
        ("openai-compatible", "portable-raw"),
    ],
)
def test_valid_adapter_pairs_preserve_incomplete_capture(
    record: c.RunRecord, tree: Path, kind: str, form: str
) -> None:
    _quality(record)
    record["execution"].update(kind=kind, form=form)
    if kind == "openai-compatible":
        for item in record["cases"]:
            item["scores"]["json_valid"] = 1
    case = record["cases"][0]
    case["calls_complete"] = False
    case["calls"][0].update(input_tokens=42, cost_usd=1.5)
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    p = _project(record, tree)
    assert p["cases"][0]["calls_complete"] is False
    assert p["totals"]["calls_complete"] is False
    assert p["totals"]["output_tokens"] is None
    assert p["totals"]["cost_complete"] is False
    assert p["totals"]["cost_known_sum"] == 1.5


@pytest.mark.parametrize(
    "secret",
    [
        *["gh" + kind + "_" + "a" * 36 for kind in "pousr"],
        "github_pat_" + "a" * 24,
        "sk-" + "a" * 24,
        "AKIA" + "A" * 16,
        "ASIA" + "Z" * 16,
        *["xox" + kind + "-" + "a" * 22 for kind in "baprs"],
        "AIza" + "a" * 35,
        "glpat-" + "a" * 20,
        "eyJabcdef.eyJabcdef.signature",
        "Bearer " + "a" * 20,
    ],
)
def test_automatic_scorer_names_cannot_carry_recognizable_secrets(
    record: c.RunRecord, tree: Path, secret: str
) -> None:
    record["scorers"] = {secret: "1"}
    record["compatibility_key"] = c.compatibility_key(record)
    with pytest.raises(ValueError, match="secret:scorers") as exc:
        _project(record, tree)
    assert secret not in str(exc.value)
    assert not (tree.parent / "published").exists()


def test_jwt_in_version_field_is_blocked_even_when_its_syntax_matches(
    record: c.RunRecord, tree: Path
) -> None:
    record["environment"]["postgres"] = "1.eyJabc.eyJdef.abcdef"
    record["compatibility_key"] = c.compatibility_key(record)
    with pytest.raises(ValueError, match=r"secret:environment\.postgres"):
        _project(record, tree)


def test_normal_scorer_and_explicit_label_survive(record: c.RunRecord, tree: Path) -> None:
    record["scorers"] = {"domain_hygiene-v1": "1.0"}
    record["compatibility_key"] = c.compatibility_key(record)
    label = "Public_Model-v1"
    projection = _project(record, tree, label)
    assert projection["scorers"] == record["scorers"]
    assert projection["model"]["id"] == label


@pytest.mark.parametrize("field", ["id", "revision", "quantization", "tokenizer", "runtime"])
def test_known_credentials_in_explicit_labels_are_refused(
    record: c.RunRecord, tree: Path, field: str
) -> None:
    label = "ghp_" + "Z" * 36
    with pytest.raises(ValueError, match=rf"secret:model\.{field}") as denied:
        if field == "id":
            _project(record, tree, label)
        else:
            _project(record, tree, facts={field: label})
    assert label not in str(denied.value)
    projection = _project(record, tree)
    projection["model"][field] = label
    projection["public_key"] = c.public_key(projection)
    checked = validate(projection, datasets_root=tree, channel="submissions")
    assert checked.problems == (f"secret:model.{field}",)


def test_local_metadata_codes_and_origin_are_closed(record: c.RunRecord, tree: Path) -> None:
    record["cases"][0]["hints"] = ["synthetic prose"]
    record["limitations"] = ["synthetic prose"]
    record["model"]["origin"]["id"] = "synthetic prose"
    record["model"]["origin"]["foreign"] = "declared"
    problems = validate(record, datasets_root=tree).problems
    assert set(problems) == {
        "invalid_content:cases[0].hints",
        "invalid_content:limitations",
        "invalid_content:model.origin.id",
        "invalid_content:model.origin.<field>",
    }


@pytest.mark.parametrize(
    "value",
    [
        "17.12 (This is private manuscript text)",
        "17.12 (Debian 17.12-1.pgdg12+1 extra text)",
        "17.12 (Debian 17.13-1.pgdg12+1)",
    ],
)
def test_export_rejects_unrecognized_postgres_suffixes(
    record: c.RunRecord, tree: Path, value: str
) -> None:
    record["environment"]["postgres"] = value
    record["compatibility_key"] = c.compatibility_key(record)
    with pytest.raises(ValueError) as denied:
        _project(record, tree)
    assert str(denied.value) == "invalid_content:environment.postgres"
    assert not (tree.parent / "published").exists()


@pytest.mark.parametrize(
    "value",
    [
        "17.12 (This is private manuscript text)",
        "17.12 (Debian 17.12-1.pgdg12+1 extra text)",
        "17.12 (Debian 17.13-1.pgdg12+1)",
    ],
)
def test_submission_rejects_unrecognized_postgres_suffixes(
    record: c.RunRecord, tree: Path, value: str
) -> None:
    projection = _project(record, tree)
    projection["environment"]["postgres"] = value
    projection["public_key"] = c.public_key(projection)
    candidate = tree.parent / "candidate.public.json"
    candidate.write_bytes(c.canonical_json(projection))
    assert validate_file(candidate, datasets_root=tree, channel="submissions") == (
        "inconsistent",
        ("invalid_content:environment.postgres",),
    )


@pytest.mark.parametrize(
    "version",
    ["17.12", "17.12 (Debian 17.12-1.pgdg12+1)", "19.0 (Debian 19.0-2.pgdg13+1)"],
)
def test_public_postgres_versions_are_preserved_verbatim(
    record: c.RunRecord, tree: Path, version: str
) -> None:
    record["environment"]["postgres"] = version
    record["compatibility_key"] = c.compatibility_key(record)
    projection = _project(record, tree)
    assert projection["environment"]["postgres"] == version
    assert validate(projection, datasets_root=tree, channel="submissions").problems == ()


def test_real_version_formats_preserve_exact_database_identity(
    record: c.RunRecord, tree: Path
) -> None:
    environment = record["environment"]
    environment["python"] = "3.14.6"
    environment["postgres"] = "17.12 (Debian 17.12-1.pgdg12+1)"
    environment["schema_revision"] = "a3f7c2d19e64"
    record["compatibility_key"] = c.compatibility_key(record)
    before = _project(record, tree)
    assert before["environment"]["postgres"] == environment["postgres"]
    environment["postgres"] = "17.12 (Debian 17.12-2.pgdg12+1)"
    record["compatibility_key"] = c.compatibility_key(record)
    after = _project(record, tree)
    assert before["public_key"] != after["public_key"]


@pytest.mark.parametrize("stage", ["mkdir", "replace"])
def test_export_write_errors_are_path_free(record: c.RunRecord, tree: Path, stage: str) -> None:
    local = runner.write_record(record, tree.parent / "runs")
    target = tree.parent / "private-location"
    if stage == "mkdir":
        target.touch()
    else:
        (target / (local.stem + ".public.json")).mkdir(parents=True)
    with pytest.raises(ValueError) as err:
        export(local, datasets_root=tree, out_dir=target)
    assert str(err.value) == "export_write_failed"
    assert getattr(err.value, "exit_code", None) == 3
    assert err.value.__suppress_context__


def test_check_bytes_matches_read_checked_and_enforces_public_cap(
    record: c.RunRecord, tree: Path
) -> None:
    _quality(record)
    projection = _project(record, tree)
    validation, parsed = check_bytes(
        json.dumps(projection).encode(), datasets_root=tree, channel="submissions"
    )
    assert validation.verdict == "consistent"
    assert parsed == projection
    oversized, raw = check_bytes(
        b" " * (MAX_EXPORT_BYTES + 1), datasets_root=tree, channel="submissions"
    )
    assert (oversized.verdict, oversized.problems, raw) == (
        "inconsistent",
        ("too_large:$",),
        None,
    )
    duplicate, raw = check_bytes(b'{"a":1,"a":2}', datasets_root=tree, channel="submissions")
    assert (duplicate.problems, raw) == (("invalid_json:$",), None)


def test_check_bytes_rejects_local_record_on_a_public_channel(
    record: c.RunRecord, tree: Path
) -> None:
    raw = c.canonical_json(record)
    validation, parsed = check_bytes(raw, datasets_root=tree, channel="submissions")
    assert validation.verdict == "inconsistent"
    assert "wrong_channel:$" in validation.problems
    assert parsed == json.loads(raw)
