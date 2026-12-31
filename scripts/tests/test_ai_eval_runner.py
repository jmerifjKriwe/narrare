"""Offline proof of runner boundaries using synthetic, bilingual fixtures."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import types
from typing import TYPE_CHECKING

import pytest

from scripts.ai_eval import __main__ as cli
from scripts.ai_eval import runner
from scripts.ai_eval.adapters.fake import FakeAdapter
from scripts.ai_eval.contract import (
    CONSISTENCY,
    EXTRACTION,
    INTERVIEW,
    REWRITE,
    compatibility_key,
    schema_problems,
    score_problems,
)
from scripts.ai_eval.dataset import case_facts, load_dataset

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.ai_eval.adapters.base import Adapter, Conditions, UnitOutput
    from scripts.ai_eval.contract import CallRecord, RunRecord
    from scripts.ai_eval.dataset import Dataset, Unit

KNOWLEDGE = (EXTRACTION, CONSISTENCY, INTERVIEW)
ARGS = [
    "run",
    "--dataset",
    "knowledge-v1",
    "--task",
    EXTRACTION,
    "--split",
    "dev",
    "--adapter",
    "fake",
    "--variant",
    "empty",
]


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "fixtures"
    monkeypatch.setattr(cli, "FIXTURES", root)
    payloads: dict[str, object] = {
        EXTRACTION: {"body": "Éda.", "reference": {"entities": [], "expect_abstain": True}},
        CONSISTENCY: {"bodies": ["Éda."], "reference": {"findings": [], "expect_abstain": True}},
        INTERVIEW: {
            "entity_type": "character",
            "text": "Éda.",
            "reference": {
                "name": "Éda",
                "relations": [],
                "aliases": [],
                "tags": [],
                "content_terms": [["Éda"]],
            },
        },
        REWRITE: {"passage": "Éda.", "instruction": "Shorten."},
    }
    for label, tasks, langs in [
        ("knowledge-v1", KNOWLEDGE, ["de", "en"]),
        ("rewrite-v1", (REWRITE,), ["de"]),
    ]:
        folder = root / label
        folder.mkdir(parents=True)
        manifest: dict[str, object] = {
            "id": label,
            "version": 1,
            "languages": langs,
            "tasks": {task: {} for task in tasks},
            "review": "single",
            "rights": {
                "statement": "Synthetic",
                "origin": "original",
                "confirmations": [
                    {"contributor": "Author", "date": "2026-12-27", "statement": "Original"}
                ],
            },
        }
        (folder / "manifest.json").write_text(json.dumps(manifest))
        for task in tasks:
            cases = folder / "cases"
            if task != REWRITE:
                cases /= task
            cases.mkdir(parents=True)
            for tid in ("text-01", "text-02"):
                data: dict[str, object] = {
                    "task": task,
                    "text_id": tid,
                    "title": "Title",
                    "authors": ["Author"],
                    "reviewed_by": "Author",
                    "units": dict.fromkeys(langs, payloads[task]),
                }
                if task != REWRITE:
                    data["split"] = "dev"
                (cases / f"{tid}.json").write_text(json.dumps(data))
    return root


def dataset(tree: Path, task: str = EXTRACTION) -> Dataset:
    if task == REWRITE:
        return load_dataset(tree, "rewrite-v1", task=task, split="all")
    return load_dataset(tree, "knowledge-v1", task=task, split="dev")


async def execute(
    data: Dataset,
    adapter: Adapter,
    *,
    budget: int = 32,
    reps: int = 1,
    raw: Path | None = None,
    declared: dict[str, str] | None = None,
) -> RunRecord:
    return await runner.run(
        data,
        adapter,
        task=data.units[0].task,
        repetitions=reps,
        variant="trial",
        execution={
            "kind": adapter.kind,
            "path": adapter.path,
            "form": adapter.form,
            "code_version": "test",
            "stream": False,
            "repair_retry": False,
        },
        declared=declared or {},
        scorers={"domain": "1"},
        limitations=[],
        keep_raw=raw,
        max_calls=budget,
    )


class Capture(FakeAdapter):
    max_calls_per_unit = 4

    def __init__(self, *, complete: bool = True, attempts: int = 1, fault: Exception | None = None):
        super().__init__("empty")
        self.started: list[tuple[str, int]] = []
        self.complete = complete
        self.attempts = attempts
        self.fault = fault

    async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
        self.started.append((unit.case_id, repetition))
        if self.fault:
            raise self.fault
        call: CallRecord = {
            "seq": 1,
            "role": "primary",
            "outcome": "ok",
            "http_status": 200,
            "latency_ms": 1,
            "input_tokens": 2,
            "output_tokens": 3,
            "cost_usd": 0.0,
            "error_code": None,
        }
        out = await super().run_unit(unit, repetition)
        return out._replace(
            calls=[call], calls_complete=self.complete, attempts=self.attempts, raw="Ü-secret"
        )


@pytest.mark.parametrize("task", KNOWLEDGE)
async def test_a_fake_empty_record_validates_for_every_knowledge_task(tree: Path, task: str):
    data = dataset(tree, task)
    record = await execute(data, FakeAdapter("empty"))
    assert schema_problems(record, "record") == []
    assert record["compatibility_key"] == compatibility_key(record)
    assert record["totals"]["n_abstain"] == 4
    for case, unit in zip(record["cases"], data.units, strict=True):
        assert not score_problems(task, "abstain", case["scores"], case_facts(unit))
    if task == CONSISTENCY:
        assert "contradiction_not_automatically_verified" in record["limitations"]


async def test_every_case_and_repetition_has_an_entry_even_when_the_adapter_errors(tree: Path):
    data = dataset(tree)
    cap = Capture(fault=RuntimeError("secret"))
    record = await execute(data, cap, reps=2)
    assert [(c["case_id"], c["repetition"]) for c in record["cases"]] == [
        (u.case_id, r) for u in data.units for r in (1, 2)
    ]
    assert all(
        c["error_code"] == "harness_error" and not c["calls_complete"] for c in record["cases"]
    )
    assert "secret" not in json.dumps(record)


async def test_a_unit_is_not_started_when_the_remaining_budget_is_below_its_bound(tree: Path):
    cap = Capture()
    record = await execute(dataset(tree), cap, budget=1)
    assert cap.started == []
    assert all(
        c["error_code"] == "limit_reached" and c["calls_complete"] and not c["calls"]
        for c in record["cases"]
    )


@pytest.mark.parametrize("fault", [None, RuntimeError()])
async def test_an_incomplete_capture_keeps_the_whole_reservation_consumed(
    tree: Path, fault: Exception | None
):
    cap = Capture(complete=False, fault=fault)
    await execute(dataset(tree), cap, budget=5)
    assert len(cap.started) == 1


async def test_a_rolled_back_attempt_with_incomplete_capture_stays_incomplete(tree: Path):
    cap = Capture(complete=False, attempts=2)
    record = await execute(dataset(tree), cap, budget=5)
    assert len(cap.started) == 1
    assert "rolled_back_attempt_not_captured" in record["limitations"]
    totals = record["totals"]
    assert totals["input_tokens"] is totals["output_tokens"] is None
    assert not totals["cost_complete"] and not totals["calls_complete"]
    assert totals["calls_listed"] == 1


async def test_the_call_limit_stops_the_run_and_records_limit_reached(tree: Path):
    cap = Capture()
    record = await execute(dataset(tree), cap, budget=5)
    assert len(cap.started) == 2
    assert [c["error_code"] for c in record["cases"]] == [
        None,
        None,
        "limit_reached",
        "limit_reached",
    ]


async def test_cancellation_and_invalid_bounds_stop_before_another_unit(tree: Path):
    class Cancel(Capture):
        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            self.started.append((unit.case_id, repetition))
            raise asyncio.CancelledError

    cap = Cancel()
    with pytest.raises(asyncio.CancelledError):
        await execute(dataset(tree), cap)
    assert len(cap.started) == 1
    cap.max_calls_per_unit = -1
    with pytest.raises(ValueError):
        await execute(dataset(tree), cap)
    assert len(cap.started) == 1
    budget = runner.CallBudget(2)
    assert budget.reserve(1)
    with pytest.raises(ValueError):
        budget.settle(1, 2, True)


async def test_portable_extra_scores_follow_hygiene_and_json_valid_survives_text_errors(
    tree: Path,
):
    class Portable(Capture):
        kind = "openai-compatible"
        form = "portable-raw"

        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            out = await super().run_unit(unit, repetition)
            if repetition == 2:
                return out._replace(
                    prediction=None,
                    outcome="error",
                    error_code="invalid_json",
                    extra_scores={"json_valid": 0},
                )
            return out._replace(raw='{"items":[]}', extra_scores={"json_valid": 1})

    record = await execute(dataset(tree), Portable(), reps=2)
    first, second = record["cases"][:2]
    assert first["scores"]["json_valid"] == 1
    assert first["scores"]["answer_chars"] == 12
    assert first["task_success"] == 1
    assert second["scores"]["json_valid"] == 0
    assert record["totals"]["metrics"]["json_valid"]["n_defined"] == 8


async def test_portable_json_valid_is_undefined_without_answer_text(tree: Path):
    class Refused(Capture):
        kind = "openai-compatible"
        form = "portable-raw"

        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            out = await super().run_unit(unit, repetition)
            return out._replace(
                prediction=None,
                outcome="error",
                error_code="refused",
                raw=None,
                extra_scores={},
            )

    record = await execute(dataset(tree), Refused())
    assert all(case["scores"]["json_valid"] is None for case in record["cases"])
    assert record["totals"]["metrics"].get("json_valid") is None


async def test_observations_win_and_no_conditions_are_inferred(tree: Path):
    class Observed(Capture):
        def conditions(self) -> Conditions:
            groups = super().conditions()
            groups.model["id"] = "actual"
            return groups

    record = await execute(
        dataset(tree), Observed(), declared={"id": "claimed", "revision": "r1", "ram_gb": "8"}
    )
    assert record["model"]["id"] == "actual"
    assert record["model"]["origin"]["id"] == "observed"
    assert record["model"]["revision"] == "r1"
    assert record["model"]["origin"]["revision"] == "declared"
    assert record["model"]["origin"]["runtime"] == "unknown"
    assert record["environment"]["ram_gb"] == 8
    assert record["prompt"]["key"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://private.invalid",
        "http://localhost@private.invalid",
        "http://127.0.0.1.evil",
        "http://private.invalid@localhost",
        "http://localhost:99999",
        "file://localhost",
        "http://[::1]external.invalid",
    ],
)
def test_a_non_loopback_base_url_is_refused_and_no_flag_overrides_it(
    tree: Path, monkeypatch: pytest.MonkeyPatch, url: str, capsys: pytest.CaptureFixture[str]
):
    cap = Capture()

    def factory(_: str) -> FakeAdapter:
        return cap

    monkeypatch.setattr("scripts.ai_eval.adapters.fake.FakeAdapter", factory)
    for extra in ([], ["--allow-external"]):
        assert cli.main([*ARGS, "--base-url", url, *extra]) == 2
    assert not cap.started
    out = capsys.readouterr()
    assert url not in out.out + out.err


@pytest.mark.parametrize(
    "args",
    [
        ["--adapter", "app", "--provider", "environment"],
        ["--adapter", "openai-compatible"],
        ["--repetitions", "0"],
        ["--max-calls", "-1"],
        ["--ram-gb", "nan"],
        ["--variant", "../bad"],
        ["--split", "unknown"],
        ["--adapter", "unknown"],
    ],
)
def test_refusals_do_not_start_a_run(tree: Path, args: list[str], monkeypatch: pytest.MonkeyPatch):
    def fail(*a: object, **kw: object) -> None:
        pytest.fail("unexpected run")

    monkeypatch.setattr(runner, "run", fail)
    assert cli.main([*ARGS, *args]) == 2


def test_the_plan_line_precedes_the_first_call_and_names_the_limit(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    class Check(Capture):
        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            if not self.started:
                line = capsys.readouterr().out
                assert "units=4 repetitions=2 bound=4 planned=32 max_calls=4" in line
            return await super().run_unit(unit, repetition)

    cap = Check()

    def factory(_: str) -> FakeAdapter:
        return cap

    monkeypatch.setattr("scripts.ai_eval.adapters.fake.FakeAdapter", factory)
    assert cli.main([*ARGS, "--out", str(tmp_path), "--repetitions", "2", "--max-calls", "4"]) == 0
    assert len(cap.started) == 1
    record = json.loads(
        next(tmp_path.glob("*-extract-entities-empty.json")).read_text(encoding="utf-8")
    )
    assert record["totals"]["calls_listed"] == 1


async def test_keep_raw_inside_the_repository_or_not_private_is_refused(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    repo = tmp_path / "repo"
    repo.mkdir(mode=0o700)
    monkeypatch.setattr(runner, "repository_root", lambda: repo)
    link = tmp_path / "link"
    link.symlink_to(repo)
    public = tmp_path / "public"
    public.mkdir()
    public.chmod(0o755)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / "knowledge-v1").symlink_to(repo)
    cap = Capture()
    for path in (repo, link, public, private, tmp_path / "absent"):
        with pytest.raises((ValueError, OSError)):
            await execute(dataset(tree), cap, raw=path)
    assert not cap.started and not list(repo.iterdir())


async def test_keep_raw_writes_one_bound_file_per_unit(tree: Path, tmp_path: Path):
    record = await execute(dataset(tree), Capture(), raw=tmp_path, reps=2)
    base = tmp_path / "knowledge-v1" / EXTRACTION
    assert len(list(base.iterdir())) == 8
    for case in record["cases"]:
        expected: dict[str, object] = {
            k: case[k] for k in ("case_id", "text_id", "lang", "repetition", "outcome")
        }
        expected.update(answer="Ü-secret", result_view=None)
        file = base / f"{case['case_id']}-r{case['repetition']}.json"
        assert (
            file.read_bytes()
            == (json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        )
        assert case["answer_sha256"] == hashlib.sha256("Ü-secret".encode()).hexdigest()
    with pytest.raises((ValueError, OSError)):
        await execute(dataset(tree), Capture(), raw=tmp_path)


async def test_result_view_and_unchanged_passage_bind_the_actual_saved_value(
    tree: Path, tmp_path: Path
):
    class Product(Capture):
        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            out = await super().run_unit(unit, repetition)
            return out._replace(raw=None, result_view={"z": 1, "a": "É"})

    record = await execute(dataset(tree), Product(), raw=tmp_path)
    assert (
        record["cases"][0]["answer_sha256"]
        == hashlib.sha256('{"a":"É","z":1}'.encode()).hexdigest()
    )
    assert "É" not in json.dumps(record, ensure_ascii=False)
    rewrite = await execute(dataset(tree, REWRITE), FakeAdapter("empty"), raw=tmp_path)
    assert rewrite["cases"][0]["answer_sha256"] == hashlib.sha256("Éda.".encode()).hexdigest()
    assert rewrite["totals"]["n_unchanged"] == 2


async def test_the_record_carries_no_raw_answer(tree: Path):
    assert "Ü-secret" not in json.dumps(await execute(dataset(tree), Capture()), ensure_ascii=False)


def test_stdout_carries_codes_counts_and_paths_only(
    tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    assert (
        cli.main(
            [
                *ARGS,
                "--note",
                "hidden",
                "--out",
                str(tmp_path),
                "--lang",
                "de",
                "--variant",
                "broken",
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert "hidden" not in output.out + output.err
    assert "units=2" in output.out and "errors=2" in output.out
    assert cli.main([*ARGS, "--api-key", "private-secret"]) == 2
    output = capsys.readouterr()
    assert "private-secret" not in output.out + output.err


def test_local_records_are_ignored_by_git():
    path = "docs/superpowers/reports/ai-eval/runs/test.json"
    assert subprocess.check_output(["git", "check-ignore", path], text=True).strip() == path  # noqa: S603,S607


def _prove_cli(tree: Path, probe: str = "") -> subprocess.CompletedProcess[str]:
    """Run the actual module entry point with a disposable copy of the adapter."""
    package = tree.parent / "scripts" / "ai_eval"
    shutil.copytree(
        runner.repository_root() / "scripts/ai_eval",
        package,
        ignore=shutil.ignore_patterns("__pycache__", "fixtures"),
    )
    (package.parent / "__init__.py").touch()
    shutil.copytree(tree, package / "fixtures")
    if probe:
        with (package / "adapters/fake.py").open("a", encoding="utf-8") as file:
            file.write(f"""
import socket, sys, types
original = FakeAdapter.run_unit
async def instrument(self, unit, repetition):
    print("attempt")
    {probe}
    return await original(self, unit, repetition)
FakeAdapter.run_unit = instrument
""")
    return subprocess.run(
        [sys.executable, "-m", "scripts.ai_eval", "prove", "harness"],
        cwd=tree.parent,
        capture_output=True,
        text=True,
        check=False,
    )


def test_prove_harness_passes_without_app_database_or_network(tree: Path):
    result = _prove_cli(tree)
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("compared") == 3
    assert result.stdout.count("validated") == 6


@pytest.mark.parametrize(
    "probe",
    [
        "with socket.socket(socket.AF_UNIX) as sock: sock.connect('absent.sock')",
        "try: socket.socket().close()\n    except Exception: pass",
        "sys.modules['app'] = types.ModuleType('app')",
        "sys.modules['app.probe'] = types.ModuleType('app.probe')",
    ],
)
def test_prove_cli_fails_on_isolation_breach(tree: Path, probe: str):
    result = _prove_cli(tree, probe)
    assert result.returncode == 1, result.stdout
    assert result.stderr.strip() == "isolation_violation"
    assert "compared" not in result.stdout
    if "sock.connect" in probe:
        assert result.stdout.count("attempt") == 1


def test_prove_harness_allows_preloaded_app(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    original = socket.socket
    monkeypatch.setitem(sys.modules, "app.probe", types.ModuleType("app.probe"))
    assert cli.main(["prove", "harness"]) == 0
    assert "reported proofs=6" in capsys.readouterr().out
    assert socket.socket is original


def test_command_import_is_lazy():
    script = """
import sys
from scripts.ai_eval import __main__
assert 'scripts.ai_eval.adapters.fake' not in sys.modules
assert not any(m=='app' or m.startswith('app.') for m in sys.modules)
"""
    subprocess.check_call([sys.executable, "-c", script])  # noqa: S603


def test_the_core_imports_nothing_from_app():
    for path in (runner.repository_root() / "scripts/ai_eval").rglob("*.py"):
        if path.name == "app_worker.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "app"
            if isinstance(node, ast.Import):
                assert all(a.name.split(".")[0] != "app" for a in node.names)


def test_isolation_error_preserves_code_and_diagnostics_arguments() -> None:
    omitted = runner.IsolationError()
    assert omitted.args == ()
    assert str(omitted) == ""
    assert omitted.diagnostics is None

    plain = runner.IsolationError("worker_exited")
    assert plain.args == ("worker_exited",)
    assert str(plain) == "worker_exited"
    assert plain.diagnostics is None

    coded = runner.IsolationError("worker_failed", diagnostics="worker exit code: 1")
    assert coded.args == ("worker_failed",)
    assert str(coded) == "worker_failed"
    assert coded.diagnostics == "worker exit code: 1"


async def test_filename_uses_the_run_variant_and_never_overwrites(tree: Path, tmp_path: Path):
    record = await execute(dataset(tree), FakeAdapter("empty"))
    path = runner.write_record(record, tmp_path)
    assert path.name.endswith("-extract-entities-trial.json")
    with pytest.raises(FileExistsError):
        runner.write_record(record, tmp_path)


async def test_records_written_in_the_same_second_do_not_collide(
    tree: Path, tmp_path: Path
) -> None:
    record = await execute(dataset(tree), FakeAdapter("empty"))
    record["created"] = "2026-12-29T12:00:00.000001+00:00"
    first = runner.write_record(record, tmp_path)
    record["created"] = "2026-12-29T12:00:00.000002+00:00"
    second = runner.write_record(record, tmp_path)
    assert first != second
    assert first.exists() and second.exists()
    assert first.name.endswith("-extract-entities-trial.json")
    assert second.name.endswith("-extract-entities-trial.json")


async def test_a_run_over_max_cases_is_refused_before_adapter_or_raw_directory(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import validate as validate_module

    data = dataset(tree)
    monkeypatch.setattr(validate_module, "MAX_CASES", len(data.units) - 1)
    raw = tmp_path / "raw"
    raw.mkdir(mode=0o700)
    cap = Capture()
    with pytest.raises(ValueError, match="too_many_cases"):
        await runner.run(
            data,
            cap,
            task=EXTRACTION,
            repetitions=1,
            variant="trial",
            execution={
                "kind": cap.kind,
                "form": cap.form,
                "path": cap.path,
                "code_version": "test",
                "stream": False,
                "repair_retry": False,
            },
            declared={},
            scorers={"domain": "1"},
            limitations=[],
            keep_raw=raw,
            max_calls=16,
        )
    assert cap.started == []
    assert list(raw.iterdir()) == []


def test_cli_refuses_too_many_cases_before_starting_the_app_adapter(
    tree: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.ai_eval import validate as validate_module
    from scripts.ai_eval.adapters.app import AppAdapter

    monkeypatch.setattr(validate_module, "MAX_CASES", 3)
    started: list[bool] = []

    def enter(_self: AppAdapter) -> AppAdapter:
        started.append(True)
        raise RuntimeError("adapter_started")

    monkeypatch.setattr(AppAdapter, "__enter__", enter)
    raw = tmp_path / "raw"
    raw.mkdir(mode=0o700)
    out = tmp_path / "out"
    assert (
        cli.main(
            [
                "run",
                "--dataset",
                "knowledge-v1",
                "--task",
                EXTRACTION,
                "--split",
                "dev",
                "--adapter",
                "app",
                "--provider",
                "fake",
                "--variant",
                "empty",
                "--repetitions",
                "1",
                "--keep-raw",
                str(raw),
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert started == []
    assert capsys.readouterr().err.strip() == "refused"
    assert list(raw.iterdir()) == []
    assert not out.exists()


def test_raw_collision_fails_before_invocation_and_record_write(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    base = tmp_path / "knowledge-v1"
    base.mkdir(mode=0o700)
    folder = base / EXTRACTION
    folder.mkdir(mode=0o700)
    target = tmp_path / "target"
    target.write_text("unchanged")
    (folder / "text-02-en-r1.json").symlink_to(target)
    cap = Capture()

    def factory(_: str) -> FakeAdapter:
        return cap

    monkeypatch.setattr("scripts.ai_eval.adapters.fake.FakeAdapter", factory)
    dest = tmp_path / "records"
    assert cli.main([*ARGS, "--out", str(dest), "--keep-raw", str(tmp_path)]) == 2
    assert target.read_text() == "unchanged"
    assert not dest.exists() and not cap.started


def test_unexpected_fault_is_redacted(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def fail(*a: object, **kw: object) -> None:
        raise RuntimeError("private-secret")

    monkeypatch.setattr(runner, "write_record", fail)
    assert cli.main(ARGS) == 1
    out = capsys.readouterr()
    assert "private-secret" not in out.out + out.err
    assert "harness_error" in out.err


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/v1", "http://[::1]/", "https://localhost"])
def test_loopback_targets_only_exercise_the_fake(tree: Path, tmp_path: Path, url: str):
    assert cli.main([*ARGS, "--base-url", url, "--out", str(tmp_path)]) == 0


async def test_real_scorers_receive_normalized_predictions(tree: Path):
    class Answers(FakeAdapter):
        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            base = await super().run_unit(unit, repetition)
            answers: dict[str, dict[str, object]] = {
                EXTRACTION: {"items": [{"name": "Éda", "type": "character", "relations": []}]},
                CONSISTENCY: {"items": [{"quotes": []}]},
                INTERVIEW: {"name": "Éda", "content": "Éda"},
            }
            return base._replace(outcome="ok", prediction=answers[unit.task])

    for task, metric, want in [
        (EXTRACTION, "precision", 0),
        (CONSISTENCY, "false_alarms_control", 1),
        (INTERVIEW, "name_correct", 1),
    ]:
        record = await execute(dataset(tree, task), Answers("empty"))
        assert record["cases"][0]["scores"][metric] == want


@pytest.mark.parametrize(
    ("flag", "value", "problem"),
    [
        ("--note", "local email: sample@example.invalid", "invalid_content:note"),
        ("--note", "https://example.invalid", "invalid_content:note"),
        ("--note", "x" * 281, "invalid_content:note"),
        ("--model", "ghp_" + "Z" * 36, "secret:model.id"),
        ("--model-revision", "ghp_" + "Z" * 36, "secret:model.revision"),
        ("--hardware-class", "unsupported", "invalid_content:environment.hardware_class"),
    ],
)
def test_cli_refuses_invalid_metadata_before_loading_or_running(
    flag: str,
    value: str,
    problem: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid metadata reached the dataset loader")

    monkeypatch.setattr(cli, "load_dataset", forbidden)
    assert cli.main([*ARGS, flag, value]) == 2
    diagnostic = capsys.readouterr().err
    assert problem in diagnostic
    assert value not in diagnostic


def test_guides_document_the_migration_handover_and_portability() -> None:
    for guide in ("scripts/ai_eval/README.md", "docs/superpowers/reports/ai-eval/README.md"):
        text = (runner.repository_root() / guide).read_text(encoding="utf-8")
        for requirement in (
            "Parts A and B",
            "first pull request",
            "Part C",
            "Owner approval",
            "both tallies",
            "test database",
            "--channel published",
            "--adapter app",
            "--max-calls",
            "PYTHONPATH=.",
        ):
            assert requirement in text, (guide, requirement)


async def test_run_lists_each_hint_code_once(tree: Path) -> None:
    class RepeatedHints(FakeAdapter):
        async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
            base = await super().run_unit(unit, repetition)
            return base._replace(hints=["ambiguous_surface", "ambiguous_surface"])

    record = await execute(dataset(tree), RepeatedHints("empty"))
    assert record["cases"][0]["hints"] == ["ambiguous_surface"]
