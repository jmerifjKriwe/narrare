"""E2E map recording pilot: per-node backend and browser coverage.

Deliberately serial, and strictly opt-in: the pilot runs the guarded E2E
entry the way test-e2e-file does, but arms two recorders before the stack
spawns when NARRE_E2E_RECORD_DIR names a work directory.

- The API subprocess runs a wrapper ASGI app (recorded_app in
  scripts/e2e_map_record_wrapper.py, a module only that subprocess imports)
  that gives every request its own fresh coverage.py handle over app/,
  started when the request begins and stopped and saved when it ends, with
  the dynamic context charged to the node named at the request's start - so
  the request's whole life, delayed work included, is attributed to its
  origin node, and overlapping requests each keep their own context. Work
  outside any request (or a request without a node marker, which lands in
  __uncorrelated__) is measured by no handle at all and never counts
  towards a node. The lifespan teardown keeps one process-wide handle saved
  to its own file; startup imports never count towards a node.
- Every browser page runs under a Chromium precise-coverage session; the
  per-node script report is appended to a JSONL file.

Data that cannot be attributed to a node - background work, a missing
browser session, a failed phase - is recorded as incomplete for that node
instead of being pasted onto whatever ran last. The builder publishes the
schema-v1 artifact only when every collected node shows a zero runner exit,
a passed setup/call/teardown triple, a browser row with executed ranges and
node-labelled API coverage whose line numbers sit inside the source; a line
past end-of-file is never evidence. The artifact stores repo-relative
paths, node ids, tiers and observed durations only.

CLI: uv run python -m scripts.e2e_map_record --suite notes --suite prompts
[--out PATH]. The GitHub identity fields come from the Actions environment
when present; a local recording is stamped identity-untrusted and can never
pass load_map's trust chain. Stdlib, coverage and the guard module only.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations, no shell
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from app.kernel.testing.e2e_guard import E2eRunBusyError
from scripts import e2e_run as entry
from scripts.e2e_map import MAP_SCHEMA_VERSION

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

RECORD_ENV = "NARRE_E2E_RECORD_DIR"
RECORD_PLUGIN = "scripts.e2e_map_record"
WRAPPER_TARGET = "scripts.e2e_map_record_wrapper:recorded_app"
COLLECTOR_VERSION = "e2e-map-record/1"
ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git") or "git"
UV = shutil.which("uv") or "uv"

import pytest  # noqa: E402

# --- child side: the pytest plugin (loaded via -p scripts.e2e_map_record) -----


_REAL_POPEN = subprocess.Popen


def _recording_popen(
    args: Sequence[str], *rest: object, **kwargs: object
) -> subprocess.Popen[bytes]:
    """Spawn exactly like subprocess.Popen, but route uvicorn to the wrapper."""
    argv = list(args)
    if len(argv) > 3 and argv[1:4] == ["-m", "uvicorn", "app.api.main:app"]:
        argv = [*argv[:3], WRAPPER_TARGET, *argv[4:]]
    return _REAL_POPEN(argv, *rest, **kwargs)  # type: ignore[arg-type]


def pytest_sessionstart(session: object) -> None:
    """Arm the uvicorn rerouting while this recording session runs."""
    _ = session
    if not _record_dir():
        return
    subprocess.Popen = _recording_popen  # type: ignore[assignment,misc]


def pytest_sessionfinish(session: object, exitstatus: object) -> None:
    """Restore the real Popen; the coverage data files are already on disk."""
    _ = session
    _ = exitstatus
    if not _record_dir():
        return
    subprocess.Popen = _REAL_POPEN  # type: ignore[assignment,misc]


def _set_current(directory: str, nodeid: str) -> None:
    """Staged write: the API wrapper reads exactly whole node ids."""
    staged = Path(directory) / "current.new"
    current = Path(directory) / "current"
    staged.write_text(nodeid, encoding="utf-8")
    staged.replace(current)


def pytest_collection_finish(session: object) -> None:
    directory = _record_dir()
    _ = session
    if not directory:
        return
    items = getattr(session, "items", ())
    nodeids = [str(getattr(item, "nodeid", "")) for item in items]
    _append(Path(directory) / "inventory.jsonl", {"event": "collected", "nodeids": nodeids})


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: object, nextitem: object) -> Generator[None, object, object]:
    """Name the running node for the API wrapper, and clear it afterwards.

    The protocol-start stamp lands before the first phase runs, so the
    measured duration of a node covers everything from before setup through
    teardown - fixture cost included.
    """
    directory = _record_dir()
    if not directory:
        result: object = yield
        return result
    nodeid = str(getattr(item, "nodeid", ""))
    _set_current(directory, nodeid)
    _append(
        Path(directory) / "timing.jsonl",
        {"nodeid": nodeid, "when": "protocol", "outcome": "started", "ts": time.time()},
    )
    try:
        result = yield
        return result
    finally:
        _set_current(directory, "")


def pytest_runtest_logreport(report: object) -> None:
    directory = _record_dir()
    if not directory:
        return
    nodeid = getattr(report, "nodeid", "")
    when = getattr(report, "when", "")
    outcome = getattr(report, "outcome", "")
    if not nodeid:
        return
    _append(
        Path(directory) / "timing.jsonl",
        {"nodeid": nodeid, "when": when, "outcome": outcome, "ts": time.time()},
    )


@pytest.fixture(autouse=True)
def _record_browser_coverage(request: pytest.FixtureRequest) -> object:
    """Attach precise coverage to pages the test actually drives."""
    directory = _record_dir()
    if not directory or "page" not in request.fixturenames:
        yield
        return
    page = request.getfixturevalue("page")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Profiler.enable")
    cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
    try:
        yield
    finally:
        # a recorder failure is never a red test; the missing row makes the
        # recording incomplete, which the builder refuses fail-closed
        with contextlib.suppress(Exception):
            payload = cdp.send("Profiler.takePreciseCoverage")
            scripts = cast("list[object]", payload.get("result", []))
            _append(
                Path(directory) / "browser.jsonl",
                {"nodeid": request.node.nodeid, "scripts": scripts},
            )
            cdp.send("Profiler.stopPreciseCoverage")
            cdp.detach()


def _record_dir() -> str:
    return os.environ.get(RECORD_ENV, "")


def _append(path: Path, payload: Mapping[str, object]) -> None:
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(payload)) + "\n")
    except OSError:
        return


# --- parent side: the builder -------------------------------------------------


@dataclass(frozen=True)
class _Recorded:
    inventory: set[str]
    browser_nodes: set[str]
    raw_browser: list[tuple[str, list[dict[str, object]]]]


def _read_events(path: Path) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    if not path.exists():
        return events
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            events.append(cast("dict[str, object]", parsed))
    return events


def _tracked_files(root: Path) -> set[str]:
    try:
        proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
            [GIT, "ls-files", "-z"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except OSError, subprocess.TimeoutExpired:
        return set()
    if proc.returncode != 0:
        return set()
    return {name for name in proc.stdout.decode().split("\0") if name}


def _script_executed(script: Mapping[str, object]) -> bool:
    """Whether precise coverage saw the script actually run.

    A tracked URL alone is not evidence: a script the page merely parsed
    carries ranges with count 0 and must not count as browser coverage.
    """
    functions = script.get("functions")
    if not isinstance(functions, list):
        return False
    for function in cast("list[object]", functions):
        if not isinstance(function, dict):
            continue
        entry = cast("Mapping[str, object]", function)
        ranges = entry.get("ranges")
        if not isinstance(ranges, list):
            continue
        for rng in cast("list[object]", ranges):
            if isinstance(rng, dict):
                span = cast("Mapping[str, object]", rng)
                count = span.get("count", 0)
                if isinstance(count, (int, float)) and not isinstance(count, bool) and count >= 1:
                    return True
    return False


def _browser_files(entry_script: Mapping[str, object], root: Path, tracked: set[str]) -> set[str]:
    """Tracked repo paths one covered browser script maps to, if any."""
    from urllib.parse import unquote, urlsplit

    url = urlsplit(str(entry_script.get("url", "")))
    if url.scheme not in ("http", "https"):
        return set()
    path = unquote(url.path)
    candidates: list[str]
    if path.startswith("/@fs/"):
        absolute = Path(path.removeprefix("/@fs"))
        try:
            candidates = [str(absolute.relative_to(root))]
        except ValueError:
            candidates = []
    else:
        stripped = path.lstrip("/")
        candidates = [f"web/{stripped}", stripped]
    return {candidate for candidate in candidates if candidate in tracked}


def _read_record(record_dir: Path) -> _Recorded:
    inventory: set[str] = set()
    for event in _read_events(record_dir / "inventory.jsonl"):
        if event.get("event") == "collected":
            nodeids = event.get("nodeids")
            if isinstance(nodeids, list):
                for node in cast("list[object]", nodeids):
                    if isinstance(node, str):
                        inventory.add(node)

    browser_nodes: set[str] = set()
    raw_browser: list[tuple[str, list[dict[str, object]]]] = []
    for event in _read_events(record_dir / "browser.jsonl"):
        nodeid = event.get("nodeid")
        scripts = event.get("scripts")
        if isinstance(nodeid, str) and isinstance(scripts, list):
            browser_nodes.add(nodeid)
            raw_browser.append(
                (nodeid, [s for s in cast("list[object]", scripts) if isinstance(s, dict)])
            )
    return _Recorded(
        inventory=inventory,
        browser_nodes=browser_nodes,
        raw_browser=raw_browser,
    )


def _phase_events(record_dir: Path) -> dict[str, dict[str, list[tuple[float, str]]]]:
    """nodeid -> phase -> [(timestamp, outcome), ...], protocol stamp included."""
    phases: dict[str, dict[str, list[tuple[float, str]]]] = {}
    for event in _read_events(record_dir / "timing.jsonl"):
        nodeid = event.get("nodeid")
        when = event.get("when")
        outcome = event.get("outcome")
        stamp = event.get("ts")
        if (
            isinstance(nodeid, str)
            and isinstance(when, str)
            and isinstance(outcome, str)
            and isinstance(stamp, (int, float))
        ):
            phases.setdefault(nodeid, {}).setdefault(when, []).append((float(stamp), outcome))
    return phases


def _node_durations(
    phases: Mapping[str, Mapping[str, list[tuple[float, str]]]],
) -> dict[str, float]:
    """Per node: from the protocol stamp (before setup) through teardown.

    A node without a protocol stamp falls back to its first-to-last phase
    report, which undercharges fixture setup but stays a measured value.
    """
    durations: dict[str, float] = {}
    for nodeid, when_map in phases.items():
        reports = [
            ts for when, stamps in when_map.items() if when != "protocol" for ts, _outcome in stamps
        ]
        protocol = when_map.get("protocol")
        if protocol and reports:
            durations[nodeid] = max(reports) - min(ts for ts, _outcome in protocol)
        elif len(reports) > 1:
            durations[nodeid] = max(reports) - min(reports)
        else:
            durations[nodeid] = 0.0
    return durations


def _api_evidence(
    record_dir: Path, root: Path, tracked: set[str], inventory: set[str]
) -> tuple[dict[str, set[str]], dict[str, dict[str, set[int]]]]:
    """Node-labelled API coverage, with line numbers bounded by the source.

    A line number past end-of-file, or any line hit on a file whose source
    cannot be read, is dropped: coverage rows are data, the source on disk
    is the bound they have to satisfy. The per-node evidence check reads the
    validated hits, so an unboundable file contributes nothing.
    """
    from coverage import CoverageData

    file_hits: dict[str, set[str]] = {}
    line_hits: dict[str, dict[str, set[int]]] = {}
    for data_file in sorted(record_dir.glob(".coverage.*")):
        if not data_file.is_file():
            continue  # a directory shaped like a data file is not data
        data = CoverageData(basename=str(data_file))
        data.read()  # None even on success; the probe below is the check
        for measured in data.measured_files():
            try:
                local = str(Path(measured).relative_to(root))
            except ValueError:
                continue
            if local not in tracked:
                continue
            by_lineno = {
                line_number: contexts
                for line_number, contexts in data.contexts_by_lineno(measured).items()
                if line_number >= 1
            }
            nodes_by_line: dict[int, set[str]] = {}
            for line_number, contexts in by_lineno.items():
                for context in contexts:
                    if context in inventory:
                        nodes_by_line.setdefault(line_number, set()).add(context)
            if not nodes_by_line:
                continue
            file_hits.setdefault(local, set()).update(
                node for nodes in nodes_by_line.values() for node in nodes
            )
            limit = _source_line_count(root / local)
            if limit is None:
                continue  # unboundable source: no valid line evidence here
            for node in inventory:
                numbers = {
                    line_number
                    for line_number, nodes in nodes_by_line.items()
                    if node in nodes and line_number <= limit
                }
                if numbers:
                    line_hits.setdefault(local, {}).setdefault(node, set()).update(numbers)
    return file_hits, line_hits


def _source_line_count(path: Path) -> int | None:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return None


def build_map(
    record_dir: Path,
    *,
    suites: Sequence[str],
    source_commit: str,
    identity: Mapping[str, object],
    now: datetime,
    root: Path | None = None,
) -> tuple[dict[str, object] | None, str | None]:
    """Turn one record directory into the schema-v1 artifact, or refuse.

    Completeness is measured against the exact collected inventory: every
    collected node needs a passed setup/call/teardown triple, a browser row
    whose precise-coverage report shows executed ranges, and node-labelled
    API coverage whose lines sit inside the source. Anything less refuses
    the whole publication - a failed call with empty scripts and no API
    coverage is the shape this check exists to reject.
    """
    root = root or Path.cwd()
    tracked = _tracked_files(root)
    recorded = _read_record(record_dir)
    inventory = recorded.inventory
    if not inventory:
        return None, "no collected inventory in the recording"

    overlap_events = _read_events(record_dir / "overlap.jsonl")
    if overlap_events:
        # the wrapper saw two different active request nodes: coverage's
        # process-global tracer cannot attribute them apart
        return None, (
            "incomplete recording, overlapping requests from different nodes cannot be attributed"
        )

    phases = _phase_events(record_dir)
    api_file_hits, api_line_hits = _api_evidence(record_dir, root, tracked, inventory)

    unattributed: list[str] = []
    for node in inventory:
        node_phases = phases.get(node, {})
        reports = {when: outcomes for when, outcomes in node_phases.items() if when != "protocol"}
        passed_all = all(
            when in reports and outcomes and all(outcome == "passed" for _ts, outcome in outcomes)
            for when, outcomes in (
                ("setup", reports.get("setup")),
                ("call", reports.get("call")),
                ("teardown", reports.get("teardown")),
            )
        ) and all(
            reports.get(when) is not None
            and all(outcome == "passed" for _ts, outcome in reports[when])
            for when in ("setup", "call", "teardown")
        )
        scripts = [
            entry_scripts
            for entry_node, entry_scripts in recorded.raw_browser
            if entry_node == node
        ]
        browser_valid = any(_script_executed(script) for row in scripts for script in row)
        api_valid = any(node in per_node for per_node in api_line_hits.values())
        if not (passed_all and browser_valid and api_valid):
            unattributed.append(node)
    if unattributed:
        # reasons never carry node ids wholesale; the count says how much
        # of the inventory was unattributed
        return None, (
            f"incomplete recording, {len(unattributed)} of {len(inventory)} node(s) "
            "without full attribution"
        )

    file_hits: dict[str, set[str]] = {}
    for nodeid, scripts in recorded.raw_browser:
        for script in scripts:
            if not _script_executed(script):
                continue  # a parsed-but-never-run script is no browser evidence
            for mapped in _browser_files(script, root, tracked):
                file_hits.setdefault(mapped, set()).add(nodeid)
    for path, nodes in api_file_hits.items():
        file_hits.setdefault(path, set()).update(nodes)

    line_hits: dict[str, dict[str, set[int]]] = {}
    for path, per_node in api_line_hits.items():
        for node, numbers in per_node.items():
            line_hits.setdefault(path, {}).setdefault(node, set()).update(numbers)

    durations = _node_durations(phases)
    artifact: dict[str, object] = {
        "schema_version": MAP_SCHEMA_VERSION,
        "source_commit": source_commit,
        "collector_version": COLLECTOR_VERSION,
        "identity": dict(identity),
        "built_at": now.isoformat(),
        "suites": list(suites),
        "nodes": sorted(inventory),
        "complete": True,
        "file_hits": {path: sorted(nodes) for path, nodes in sorted(file_hits.items())},
        "line_hits": {
            path: {node: sorted(numbers) for node, numbers in sorted(per_node.items())}
            for path, per_node in sorted(line_hits.items())
        },
        "durations": {node: round(durations.get(node, 0.0), 3) for node in sorted(inventory)},
    }
    return artifact, None


def _hosted_identity(environ: Mapping[str, str]) -> dict[str, object]:
    """The run identity from the Actions environment, or a local stamp.

    A local stamp is identity-untrusted by construction: load_map's trust
    chain only accepts the repository's own hosted default-branch runs of
    the pilot workflow.
    """
    repository = environ.get("GITHUB_REPOSITORY", "")
    if not repository:
        return {
            "repository": "local-record",
            "workflow_name": "",
            "workflow_path": "",
            "run_id": int(uuid.uuid4().int % 1000000) + 1,
            "branch": "",
            "event": "local",
            "conclusion": "success",
        }
    workflow_ref = environ.get("GITHUB_WORKFLOW_REF", "")
    workflow_path = ""
    if "@" in workflow_ref:
        without_ref = workflow_ref.split("@", 1)[0]  # owner/repo/.github/workflows/file.yml
        parts = without_ref.split("/")
        workflow_path = "/".join(parts[2:]) if len(parts) > 2 else without_ref
    return {
        "repository": repository,
        "workflow_name": environ.get("GITHUB_WORKFLOW", ""),
        "workflow_path": workflow_path,
        "run_id": int(environ.get("GITHUB_RUN_ID") or 0) or 1,
        "branch": environ.get("GITHUB_REF_NAME", ""),
        "event": environ.get("GITHUB_EVENT_NAME", ""),
        "conclusion": environ.get("NARRE_E2E_MAP_CONCLUSION", "success"),
    }


def _suite_paths(suites: Sequence[str]) -> list[str]:
    paths: list[str] = []
    for suite in suites:
        if suite == "shell":
            paths.append("e2e/shell")
        else:
            paths.append(f"app/capabilities/{suite}/e2e")
    return paths


def _head_commit() -> str:
    try:
        proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
            [GIT, "rev-parse", "HEAD"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=30,
        )
    except OSError, subprocess.TimeoutExpired:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def record(
    suites: Sequence[str],
    *,
    out: Path,
    source_commit: str,
    now: datetime,
) -> int:
    """Run the pilot serially under the guard and publish when complete.

    The pytest run must exit zero: a failing suite is an incomplete
    recording by definition, and publishing a map from it would rank
    candidates on evidence a red run produced.
    """
    record_dir = Path(tempfile.mkdtemp(prefix="e2e-map-record-"))
    env = os.environ
    try:
        with entry._run_guard(1, environ=env) as (child_env, lock_fd):  # pyright: ignore[reportPrivateUsage]
            if lock_fd is None:  # the guard's attached branch (NARRE_E2E_ATTACH) holds no lock
                raise RuntimeError(
                    "the map record needs the run lock: attached runs (NARRE_E2E_ATTACH) hold none"
                )
            armed = {
                **child_env,
                RECORD_ENV: str(record_dir),
                "PYTHONPATH": str(ROOT) + os.pathsep + child_env.get("PYTHONPATH", ""),
            }
            command = [  # nosec  # fixed argv, no shell
                UV,
                "run",
                "pytest",
                *_suite_paths(suites),
                "-v",
                "-m",
                "e2e",
                "--timeout=240",
                "-c",
                "pyproject.toml",
                "-p",
                RECORD_PLUGIN,
                "-p",
                "no:randomly",
            ]
            entry.rename_aside(entry.RESULTS_DIR)
            proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
                command,
                cwd=ROOT,
                env=armed,
                pass_fds=(lock_fd,),
            )
            if proc.returncode != 0:
                print(
                    f"e2e-map-record: pytest exited {proc.returncode}: not publishing",
                    file=sys.stderr,
                )
                return 2
        artifact, reason = build_map(
            record_dir,
            suites=suites,
            source_commit=source_commit,
            identity=_hosted_identity(env),
            now=now,
            root=ROOT,
        )
        if artifact is None:
            print(f"e2e-map-record: not published: {reason}", file=sys.stderr)
            return 2
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(artifact), encoding="utf-8")
        print(f"e2e-map-record: artifact written to {out}")
        return 0
    except E2eRunBusyError as exc:
        print(entry._busy_message(exc), file=sys.stderr)  # pyright: ignore[reportPrivateUsage]
        return 3


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.e2e_map_record",
        description="Record the per-node coverage map pilot (serial, guarded).",
    )
    parser.add_argument("--suite", action="append", required=True, help="capability name or shell")
    parser.add_argument(
        "--out", default="", help="artifact path (default: .superpowers/e2e-map/pilot.json)"
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    out = Path(args.out) if args.out else ROOT / ".superpowers" / "e2e-map" / "pilot.json"
    return record(list(args.suite), out=out, source_commit=_head_commit(), now=datetime.now(UTC))


if __name__ == "__main__":
    raise SystemExit(main())
