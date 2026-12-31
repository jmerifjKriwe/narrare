"""Budgeted, ordered evaluation and local-only persistence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from contextlib import ExitStack, contextmanager, suppress
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from . import contract as c
from . import validate
from .adapters.base import UnitOutput
from .dataset import case_facts
from .scoring import Score, entities, findings, hygiene, interview

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from .adapters.base import Adapter, Conditions
    from .dataset import Dataset, Unit
    from .scoring import Row


def _items(out: UnitOutput) -> list[Row] | None:
    return cast("list[Row] | None", (out.prediction or {}).get("items"))


def _rewrite_score(_unit: Unit, _out: UnitOutput, _ref: Row) -> Score:
    return Score({}, [])


SCORE_BY_TASK: dict[str, Callable[[Unit, UnitOutput, Row], Score]] = {
    c.EXTRACTION: lambda _, out, ref: entities.score(_items(out), ref, outcome=out.outcome),
    c.CONSISTENCY: lambda unit, out, ref: findings.score(
        _items(out), ref, cast("list[str]", unit.payload["bodies"]), outcome=out.outcome
    ),
    c.INTERVIEW: lambda _, out, ref: interview.score(out.prediction, ref, outcome=out.outcome),
    c.REWRITE: _rewrite_score,
}


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def code_version() -> str:
    """Identify the suite's checkout; never label local edits as a clean commit."""
    root = repository_root()

    def git(*args: str) -> bytes:
        return subprocess.check_output(  # noqa: S603
            ["git", "--no-lazy-fetch", "--no-replace-objects", *args],  # noqa: S607
            cwd=root,
            stderr=subprocess.DEVNULL,
        ).strip()

    try:
        if Path(os.fsdecode(git("rev-parse", "--show-toplevel"))) != root:
            return "unknown"
        revision = git("rev-parse", "--verify", "HEAD").decode("ascii")
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            return "unknown"
        dirty = git("status", "--porcelain=v1", "--untracked-files=normal")
        return revision + "-dirty" if dirty else revision
    except OSError, subprocess.CalledProcessError:
        return "unknown"


def _count(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid_count")
    return value


class IsolationError(RuntimeError):
    """The offline proof crossed a forbidden runtime boundary."""

    def __init__(self, code: str | None = None, *, diagnostics: str | None = None) -> None:
        if code is None:
            super().__init__()
            self.diagnostics: str | None = None
        else:
            super().__init__(code)
            self.diagnostics = diagnostics


class CallBudget:
    """One outstanding reservation at a time; missing evidence never earns a refund."""

    def __init__(self, max_calls: int):
        self.remaining = _count(max_calls)
        self._reserved: int | None = None

    def reserve(self, bound: int) -> bool:
        if self._reserved is not None:
            raise ValueError("unsettled_unit")
        if _count(bound) > self.remaining:
            return False
        self.remaining -= bound
        self._reserved = bound
        return True

    def settle(self, bound: int, calls: int, complete: bool) -> None:
        if self._reserved != _count(bound) or _count(calls) > bound or type(complete) is not bool:
            raise ValueError("invalid_capture")
        if complete:
            self.remaining += bound - calls
        self._reserved = None


def planned_calls(dataset: Dataset, task: str, repetitions: int, adapter: Adapter) -> int:
    if task not in c.TASK_KEYS or not _count(repetitions):
        raise ValueError("invalid_plan")
    return (
        sum(u.task == task for u in dataset.units)
        * repetitions
        * _count(adapter.max_calls_per_unit)
    )


def check_case_limit(dataset: Dataset, task: str, repetitions: int) -> None:
    if sum(u.task == task for u in dataset.units) * repetitions > validate.MAX_CASES:
        raise ValueError("too_many_cases")


def _conditions(adapter: Adapter, declared: dict[str, str]) -> Conditions:
    groups = deepcopy(adapter.conditions())
    for group in (groups.model, groups.settings, groups.environment):
        fields = cast("dict[str, object]", group)
        origin = group["origin"]
        for key, value in fields.items():
            if key == "origin":
                continue
            if value not in (None, "unknown", ""):
                origin[key] = "observed"
            elif key in declared:
                fields[key] = float(declared[key]) if key == "ram_gb" else declared[key]
                origin[key] = "declared"
            else:
                origin[key] = "unknown"
    return groups


def _segment(name: str) -> str:
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError("invalid_segment")
    return name


@contextmanager
def _raw_directory(root: Path | None, dataset_id: str, task: str) -> Generator[int | None]:
    if root is None:
        yield None
        return
    resolved = root.resolve(strict=True)
    if resolved.is_relative_to(repository_root()):
        raise ValueError("unsafe_directory")
    # Keep directory handles across awaits. Never follow a substituted child or file.
    with ExitStack() as stack:
        parent = None
        for part in (str(resolved), _segment(dataset_id), _segment(task)):
            if parent is not None:
                with suppress(FileExistsError):
                    os.mkdir(part, 0o700, dir_fd=parent)
            fd = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError("unsafe_directory")
            parent = fd
        yield parent


def _write(path: Path | str, data: object, *, directory: int | None = None) -> None:
    content = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(content)


def write_record(record: c.RunRecord, runs_dir: Path) -> Path:
    if c.schema_problems(record, "record"):
        raise ValueError("invalid_record")
    stamp = datetime.fromisoformat(record["created"]).strftime("%Y%m%d-%H%M%S-%f")
    task = record["task"].split(".")[-1]
    path = runs_dir / f"{stamp}-{task}-{_variant(record['execution']['path'])}.json"
    runs_dir.mkdir(parents=True, exist_ok=True)
    _write(path, record)
    return path


def _variant(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", value):
        raise ValueError("invalid_variant")
    return value


def _score(unit: Unit, out: UnitOutput) -> Score:
    reference = cast("Row", unit.payload.get("reference", {}))
    domain = SCORE_BY_TASK[unit.task](unit, out, reference)
    clean = hygiene.score(out.raw, outcome=out.outcome)
    scores = {**domain.scores, **clean.scores, **out.extra_scores}
    if c.score_problems(
        unit.task, out.outcome, scores, case_facts(unit), error_code=out.error_code
    ):
        raise ValueError("invalid_scores")
    return Score(scores, [*out.hints, *domain.hints, *clean.hints])


def _case(unit: Unit, rep: int, out: UnitOutput, directory: int | None) -> c.CaseResult:
    if unit.task == c.REWRITE and out.outcome == "unchanged":
        out = out._replace(raw=cast("str", unit.payload["passage"]))
    scores, hints = _score(unit, out)
    digest = out.answer_sha256
    if out.raw is not None:
        digest = hashlib.sha256(out.raw.encode()).hexdigest()
    elif out.result_view is not None:
        digest = hashlib.sha256(c.canonical_json(out.result_view)).hexdigest()
    if directory is not None:
        _write(
            f"{_segment(unit.case_id)}-r{rep}.json",
            {
                "case_id": unit.case_id,
                "text_id": unit.text_id,
                "lang": unit.lang,
                "repetition": rep,
                "outcome": out.outcome,
                "answer": out.raw,
                "result_view": out.result_view,
            },
            directory=directory,
        )
    calls: list[c.CallRecord] = [
        {**call, "error_code": code.replace("_", "-") if (code := call["error_code"]) else code}
        for call in out.calls
    ]
    return {
        "case_id": unit.case_id,
        "text_id": unit.text_id,
        "lang": unit.lang,
        "repetition": rep,
        "outcome": out.outcome,
        "error_code": out.error_code,
        "task_success": cast("int | None", scores.get("task_success")),
        "scores": scores,
        "hints": list(dict.fromkeys(hints)),
        "product_latency_ms": out.product_latency_ms,
        "attempts": out.attempts,
        "calls_complete": out.calls_complete,
        "calls": calls,
        "answer_sha256": digest,
        "prompt_version": out.prompt_version,
        "schema_version": out.schema_version,
    }


def _failure(code: str) -> UnitOutput:
    return UnitOutput(
        None,
        None,
        "error",
        code,
        [],
        None,
        1,
        code == "limit_reached",
        [],
        {},
        None,
        None,
        None,
        None,
    )


async def run(
    dataset: Dataset,
    adapter: Adapter,
    *,
    task: str,
    repetitions: int,
    variant: str,
    execution: c.ExecutionRef,
    declared: dict[str, str],
    scorers: dict[str, str],
    limitations: list[str],
    note: str = "",
    keep_raw: Path | None = None,
    max_calls: int,
) -> c.RunRecord:
    _variant(variant)
    budget = CallBudget(max_calls)
    planned = planned_calls(dataset, task, repetitions, adapter)
    bound = adapter.max_calls_per_unit
    units = [u for u in dataset.units if u.task == task]
    if not units:
        raise ValueError("empty_selection")
    check_case_limit(dataset, task, repetitions)
    print(
        f"plan units={len(units)} repetitions={repetitions} bound={bound} "
        f"planned={planned} max_calls={max_calls}",
        flush=True,
    )
    groups = _conditions(adapter, declared)
    limits = list(limitations)
    if task == c.CONSISTENCY:
        limits.append("contradiction_not_automatically_verified")
    cases: list[c.CaseResult] = []
    with _raw_directory(keep_raw, dataset.id, task) as directory:
        if directory is not None:
            existing = set(os.listdir(directory))
            if any(
                f"{_segment(u.case_id)}-r{r}.json" in existing
                for u in units
                for r in range(1, repetitions + 1)
            ):
                raise FileExistsError("raw_collision")
        for unit in units:
            for rep in range(1, repetitions + 1):
                if not budget.reserve(bound):
                    out = _failure("limit_reached")
                else:
                    try:
                        out = await adapter.run_unit(unit, rep)
                    except IsolationError:
                        raise
                    except Exception:
                        out = _failure("harness_error")
                    budget.settle(bound, len(out.calls), out.calls_complete)
                if out.attempts > 1 and not out.calls_complete:
                    limits.append("rolled_back_attempt_not_captured")
                cases.append(_case(unit, rep, out, directory))
    record: c.RunRecord = {
        "schema": c.SCHEMA,
        "created": datetime.now(UTC).isoformat(),
        "dataset": {
            "id": dataset.id,
            "version": dataset.version,
            "sha256": dataset.sha256,
            "split": dataset.split,
            "languages": list(dataset.languages),
            "texts": len({u.text_id for u in units}),
            "units": len(units),
        },
        "task": task,
        "execution": {**execution, "path": variant},
        "prompt": groups.prompt,
        "output_schema": groups.output_schema,
        "model": groups.model,
        "settings": groups.settings,
        "environment": groups.environment,
        "repetitions": repetitions,
        "scorers": scorers,
        "compatibility_key": "",
        "cases": cases,
        "totals": c.totals(cases),
        "limitations": list(dict.fromkeys(limits)),
        "note": note,
    }
    if c.schema_problems(record, "record"):
        raise ValueError("invalid_record")
    record["compatibility_key"] = c.compatibility_key(record)
    return record
