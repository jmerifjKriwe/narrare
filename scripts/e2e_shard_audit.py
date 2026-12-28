"""Audit E2E shard balance and split policy against recent Nightly runs.

The every-other-week `E2E shard audit` workflow runs this script. It reads the
latest completed scheduled Nightly runs through `gh api`, keeps successful
E2E leg jobs whose matrix name carries a shard tuple, and reports:

- a sharded capability whose slowest leg median is more than `BALANCE_RATIO`
  times the fastest, with a meaningful spread,
- a sharded capability whose slowest leg median exceeds
  `SHARDED_SLOW_SECONDS`,
- an unsharded suite whose median exceeds `UNSHARDED_SPLIT_SECONDS`,
- a capability whose latest observed shard total differs from
  `scripts.e2e_matrix.SHARD_COUNTS`.

Legs from an older shard total are ignored once a newer run uses a different
total, so a policy change does not look like drift. The report goes to the run
log, the step summary and the `ci/e2e-shards` issue body.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess  # nosec B404 - fixed argv invocation of gh, no shell
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.e2e_matrix import SHARD_COUNTS  # noqa: E402  # run by path: sys.path[0] is scripts/

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

WORKFLOW_FILE = "nightly.yml"
RUN_LIMIT = 20
BALANCE_RATIO = 1.25
MIN_IMBALANCE_SECONDS = 30
SHARDED_SLOW_SECONDS = 300
UNSHARDED_SPLIT_SECONDS = 210

_LEG_NAME = re.compile(
    r"^e2e-suites \((?P<capability>[^,()]+), (?P<shard>\d+), (?P<total>\d+)\) / e2e$"
)


class AuditError(Exception):
    """The audit could not read or interpret the CI data."""


@dataclass(frozen=True)
class Leg:
    capability: str
    shard: int
    total: int
    duration_seconds: int
    run_id: int


@dataclass(frozen=True)
class LegStats:
    capability: str
    shard: int
    total: int
    durations: tuple[int, ...]

    @property
    def runs(self) -> int:
        return len(self.durations)

    @property
    def median(self) -> float:
        return float(statistics.median(self.durations))

    @property
    def maximum(self) -> int:
        return max(self.durations)


@dataclass(frozen=True)
class Audit:
    stats: tuple[LegStats, ...]
    findings: tuple[str, ...]


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds + 0.5))
    minutes, remainder = divmod(total, 60)
    return f"{minutes}:{remainder:02d}"


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise AuditError(f"job timestamp is missing: {value!r}")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_job(job: Mapping[str, object], run_id: int) -> Leg | None:
    """Parse one successful sharded E2E job; ignore every other job."""
    if job.get("conclusion") != "success":
        return None
    name = job.get("name")
    if not isinstance(name, str):
        return None
    match = _LEG_NAME.match(name)
    if match is None:
        return None
    shard = int(match.group("shard"))
    total = int(match.group("total"))
    if total < 1 or shard < 1 or shard > total:
        raise AuditError(f"invalid shard tuple in job name: {name}")
    started = _timestamp(job.get("started_at"))
    completed = _timestamp(job.get("completed_at"))
    return Leg(
        capability=match.group("capability"),
        shard=shard,
        total=total,
        duration_seconds=max(0, round((completed - started).total_seconds())),
        run_id=run_id,
    )


def _gh_api(endpoint: str) -> object:
    executable = shutil.which("gh")
    if executable is None:
        raise AuditError("gh is not on PATH")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, "api", endpoint],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        reason = completed.stderr.strip() or "no error output"
        raise AuditError(f"gh api {endpoint} failed: {reason}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise AuditError(f"gh api {endpoint} returned invalid JSON: {error}") from error


def fetch_legs(
    repo: str,
    *,
    api: Callable[[str], object] | None = None,
    run_limit: int = RUN_LIMIT,
) -> list[Leg]:
    call = api if api is not None else _gh_api
    payload = call(
        f"repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
        f"?event=schedule&status=completed&per_page={run_limit}"
    )
    if not isinstance(payload, dict):
        raise AuditError("workflow runs answer is not an object")
    runs = cast("dict[str, object]", payload).get("workflow_runs")
    if not isinstance(runs, list):
        raise AuditError("workflow runs answer has no workflow_runs list")

    legs: list[Leg] = []
    for raw_run in cast("list[object]", runs):
        if not isinstance(raw_run, dict):
            raise AuditError("workflow run entry is not an object")
        run_id = cast("dict[str, object]", raw_run).get("id")
        if not isinstance(run_id, int):
            raise AuditError("workflow run has no integer id")
        page = 1
        while True:
            jobs_payload = call(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100&page={page}")
            if not isinstance(jobs_payload, dict):
                raise AuditError("jobs answer is not an object")
            jobs = cast("dict[str, object]", jobs_payload).get("jobs")
            if not isinstance(jobs, list):
                raise AuditError("jobs answer has no jobs list")
            job_items = cast("list[object]", jobs)
            for raw_job in job_items:
                if not isinstance(raw_job, dict):
                    raise AuditError("job entry is not an object")
                leg = parse_job(cast("Mapping[str, object]", raw_job), run_id)
                if leg is not None:
                    legs.append(leg)
            if len(job_items) < 100:
                break
            page += 1

    if not legs:
        raise AuditError("no successful sharded E2E legs found in recent scheduled Nightly runs")
    return legs


def summarize(legs: Sequence[Leg]) -> tuple[LegStats, ...]:
    """Group successful legs by capability/shard using each capability's latest total."""
    latest: dict[str, tuple[int, int]] = {}
    for leg in legs:
        current = latest.get(leg.capability)
        if current is None or leg.run_id > current[0]:
            latest[leg.capability] = (leg.run_id, leg.total)

    grouped: dict[tuple[str, int, int], list[int]] = {}
    for leg in legs:
        if leg.total != latest[leg.capability][1]:
            continue
        grouped.setdefault((leg.capability, leg.shard, leg.total), []).append(leg.duration_seconds)
    return tuple(
        LegStats(
            capability=capability,
            shard=shard,
            total=total,
            durations=tuple(sorted(durations)),
        )
        for (capability, shard, total), durations in sorted(grouped.items())
    )


def audit(legs: Sequence[Leg], expected: Mapping[str, int] | None = None) -> Audit:
    policy = SHARD_COUNTS if expected is None else expected
    stats = summarize(legs)
    by_capability: dict[str, list[LegStats]] = {}
    for item in stats:
        by_capability.setdefault(item.capability, []).append(item)

    findings: list[str] = []
    for capability in sorted(policy):
        want = int(policy[capability])
        if want > 1 and capability not in by_capability:
            findings.append(
                f"`{capability}` has no successful recent leg for any of its {want} "
                "configured shards."
            )
    for capability in sorted(by_capability):
        rows = by_capability[capability]
        total = rows[0].total
        want = int(policy.get(capability, 1))
        if total != want:
            findings.append(
                f"`{capability}` runs {total} shard(s), but SHARD_COUNTS expects {want}; "
                "update the policy or the matrix."
            )
            continue
        if total == 1:
            median = rows[0].median
            if median > UNSHARDED_SPLIT_SECONDS:
                findings.append(
                    f"`{capability}` median {format_duration(median)} exceeds the "
                    f"{format_duration(UNSHARDED_SPLIT_SECONDS)} unsharded split threshold; "
                    "consider adding it to SHARD_COUNTS."
                )
            continue

        observed = {row.shard for row in rows}
        missing = sorted(set(range(1, total + 1)) - observed)
        if missing:
            findings.append(
                f"`{capability}` has no successful recent leg for shard(s) "
                f"{', '.join(str(shard) for shard in missing)}."
            )
        slowest = max(rows, key=lambda row: row.median)
        fastest = min(rows, key=lambda row: row.median)
        if (
            fastest.median > 0
            and slowest.median > fastest.median * BALANCE_RATIO
            and slowest.median - fastest.median > MIN_IMBALANCE_SECONDS
        ):
            findings.append(
                f"`{capability}` shards are imbalanced: shard {slowest.shard}/{total} median "
                f"{format_duration(slowest.median)} vs shard {fastest.shard}/{total} median "
                f"{format_duration(fastest.median)} "
                f"({slowest.median / fastest.median:.2f}x; threshold {BALANCE_RATIO:.2f}x)."
            )
        if slowest.median > SHARDED_SLOW_SECONDS:
            findings.append(
                f"`{capability}` slowest leg median {format_duration(slowest.median)} exceeds "
                f"the {format_duration(SHARDED_SLOW_SECONDS)} sharded ceiling; consider another "
                "shard or trimming the leg."
            )
    return Audit(stats=stats, findings=tuple(findings))


def format_report(result: Audit) -> str:
    lines = [
        "Recent scheduled Nightly E2E legs (successful jobs only):",
        "",
        "| Suite | Leg | Runs | Median | Max |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for item in result.stats:
        lines.append(
            f"| {item.capability} | {item.shard}/{item.total} | {item.runs} | "
            f"{format_duration(item.median)} | {format_duration(item.maximum)} |"
        )
    parts = ["\n".join(lines)]
    if result.findings:
        parts.append("### Findings\n" + "\n".join(f"- {finding}" for finding in result.findings))
    else:
        parts.append("No findings.")
    parts.append(
        f"Thresholds: imbalanced when max/min median exceeds {BALANCE_RATIO:.2f}x with more "
        f"than {format_duration(MIN_IMBALANCE_SECONDS)} spread; sharded legs at most "
        f"{format_duration(SHARDED_SLOW_SECONDS)} median; unsharded suites at most "
        f"{format_duration(UNSHARDED_SPLIT_SECONDS)} median."
    )
    return "\n\n".join(parts)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="e2e_shard_audit.py",
        description="Audit recent Nightly E2E leg durations against the shard policy.",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print findings[] and the report")
    output.add_argument("--markdown", action="store_true", help="print the report table")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GH_REPO", ""),
        help="owner/name; defaults to GH_REPO",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=RUN_LIMIT,
        help=f"latest completed scheduled Nightly runs to sample (default: {RUN_LIMIT})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.runs < 1:
            raise AuditError("--runs must be at least 1")
        repo = args.repo.strip()
        if not repo:
            raise AuditError("GH_REPO is not set; pass --repo owner/name")
        result = audit(fetch_legs(repo, run_limit=args.runs))
        report = format_report(result)
        if args.json:
            print(json.dumps({"findings": list(result.findings), "report": report}))
        else:
            print(report)
    except AuditError as error:
        print(f"e2e_shard_audit: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
