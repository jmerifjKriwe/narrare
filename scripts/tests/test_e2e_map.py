"""The measured coverage map pilot: loading, trust envelope, import and ranking.

The map is a derived artifact from a recording run, never a hand-maintained
registry. load_map enforces the local trust chain (schema, age, source commit,
imported-from envelope with matching identity, pilot workflow and dispatch
event); verify_and_import stamps one hosted artifact after validating it
against authoritative run metadata and installs the copy atomically; the CLI
pins both gh calls to this repository. rank_nodes turns recorded hits into an
ordered candidate list — file hits first, same-base old-line evidence as a
boost, deterministic tie-breaks — and never returns a required proof. The diff
parser reads both old and new paths and resets at every file boundary, so a
deleted file keeps its own old lines.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Protocol, cast

import pytest

from scripts import e2e_map, e2e_map_record
from scripts.e2e_map import FileChange

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator, Iterator, Mapping, Sequence

NOW = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
COMMIT = "018de1d53b6bb1b1c3631c5f2a9103be0e46e514"
MERGE_BASE = "018de1d53b6bb1b1c3631c5f2a9103be0e46e514"
HEAD_DIFFERENT = "f" * 40
NODE_A = "app/capabilities/notes/e2e/test_notes_e2e.py::test_a[chromium]"
NODE_B = "app/capabilities/notes/e2e/test_notes_e2e.py::test_b[chromium]"
NODE_C = "app/capabilities/prompts/e2e/test_prompts_e2e.py::test_c[chromium]"
SERVICE = "app/capabilities/notes/service.py"
CATALOG = "web/lib/catalog.ts"
# The remote is jmerifjKriwe/narrare: one f after jmeri (the old constant
# spelled jmerifif and pointed the trust chain at a repository that is not
# ours — everything it trusted would have been somebody else's).
REPO = "jmerifjKriwe/narrare"
PILOT_PATH = ".github/workflows/e2e-map-pilot.yml"
PILOT_NAME = "E2E map pilot"


def _identity(
    head: str = COMMIT,
    *,
    branch: str = "main",
    conclusion: str = "success",
    event: str = "workflow_dispatch",
    workflow_name: str = PILOT_NAME,
    workflow_path: str = PILOT_PATH,
    repository: str = REPO,
    run_id: int = 4242,
) -> dict[str, object]:
    return {
        "repository": repository,
        "workflow_name": workflow_name,
        "workflow_path": workflow_path,
        "run_id": run_id,
        "branch": branch,
        "event": event,
        "conclusion": conclusion,
    }


def _envelope(
    head: str = COMMIT,
    *,
    branch: str = "main",
    conclusion: str = "success",
    event: str = "workflow_dispatch",
    workflow_name: str = PILOT_NAME,
    workflow_path: str = PILOT_PATH,
) -> dict[str, object]:
    identity = _identity(
        head,
        branch=branch,
        conclusion=conclusion,
        event=event,
        workflow_name=workflow_name,
        workflow_path=workflow_path,
    )
    return {
        "schema_version": 1,
        "source_commit": head,
        "collector_version": "e2e-map-record/1",
        "identity": identity,
        "built_at": "2026-12-17T08:00:00+00:00",
        "suites": ["notes", "prompts"],
        "nodes": [NODE_A, NODE_B, NODE_C],
        "complete": True,
        "file_hits": {SERVICE: [NODE_A, NODE_B], CATALOG: [NODE_A, NODE_B, NODE_C]},
        "line_hits": {SERVICE: {NODE_A: [160, 168], NODE_B: [39]}},
        "durations": {NODE_A: 9.0, NODE_B: 4.0, NODE_C: 12.0},
        "verified": {
            **identity,
            "workflow_id": 8642,
            "head_sha": head,
            "verified_at": "2026-12-17T08:05:00+00:00",
        },
    }


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _load(path: Path, *, expected_commit: str = COMMIT) -> e2e_map.MapLoadResult:
    return e2e_map.load_map(path, expected_commit=expected_commit, expected_nodes=(), now=NOW)


def _graph(tmp_path: Path) -> e2e_map.CoverageMap:
    result = _load(_write(tmp_path / "map.json", _envelope()))
    assert result.map is not None and result.reason is None
    return result.map


# --- loading and trust -------------------------------------------------------


def test_map_rejects_stale_incomplete_wrong_source_or_untrusted_run(tmp_path: Path) -> None:
    fresh = _load(_write(tmp_path / "ok.json", _envelope()))
    assert fresh.map is not None and fresh.reason is None

    stale = _envelope()
    stale["built_at"] = (NOW - timedelta(days=8)).isoformat()
    assert _load(_write(tmp_path / "stale.json", stale)).map is None

    incomplete = _envelope()
    incomplete["complete"] = False
    assert _load(_write(tmp_path / "incomplete.json", incomplete)).map is None

    wrong_source = _envelope(head="b" * 40)
    assert _load(_write(tmp_path / "wrong.json", wrong_source)).map is None

    failed_run = _envelope(conclusion="failure")
    assert _load(_write(tmp_path / "failed-run.json", failed_run)).map is None

    pr_branch = _envelope(branch="feat/somewhere")
    assert _load(_write(tmp_path / "pr-run.json", pr_branch)).map is None

    foreign = _envelope()
    foreign["identity"] = {
        **cast("dict[str, object]", foreign["identity"]),
        "repository": "someone/else",
    }
    foreign["verified"] = {
        **cast("dict[str, object]", foreign["verified"]),
        "repository": "someone/else",
    }
    assert _load(_write(tmp_path / "foreign.json", foreign)).map is None

    tampered = _envelope()
    tampered["verified"] = {**cast("dict[str, object]", tampered["verified"]), "head_sha": "c" * 40}
    assert _load(_write(tmp_path / "tampered.json", tampered)).map is None

    unknown_schema = _envelope()
    unknown_schema["schema_version"] = 99
    assert _load(_write(tmp_path / "schema.json", unknown_schema)).map is None

    injected = _envelope()
    injected["nodes"] = [*cast("list[object]", injected["nodes"]), "--numprocesses=9"]
    assert _load(_write(tmp_path / "injected.json", injected)).map is None

    (tmp_path / "garbage.json").write_text("{not json", encoding="utf-8")
    assert _load(tmp_path / "garbage.json").map is None

    big = tmp_path / "big.json"
    big.write_text("x" * (e2e_map.MAX_MAP_BYTES + 1), encoding="utf-8")
    assert _load(big).map is None

    missing = _load(tmp_path / "absent.json")
    assert missing.map is None and missing.reason


def test_trusted_repository_is_this_repo(tmp_path: Path) -> None:
    """The trust constant names the actual remote (jmerifjKriwe, one f)."""
    assert e2e_map.TRUSTED_REPOSITORY == "jmerifjKriwe/narrare"
    foreign = _envelope()
    foreign["identity"] = {
        **cast("dict[str, object]", foreign["identity"]),
        "repository": "jmerififKriwe/narrare",
    }
    foreign["verified"] = {
        **cast("dict[str, object]", foreign["verified"]),
        "repository": "jmerififKriwe/narrare",
    }
    assert _load(_write(tmp_path / "typo.json", foreign)).map is None


def test_map_enforces_the_pilot_workflow_and_dispatch_event(tmp_path: Path) -> None:
    """Only artifacts of this repository's pilot workflow on a dispatch run load."""
    for field, value in (
        ("workflow_name", "CI"),
        ("workflow_path", ".github/workflows/ci.yml"),
        ("event", "push"),
    ):
        identity = {**cast("dict[str, object]", _envelope()["identity"]), field: value}
        shifted = _envelope()
        shifted["identity"] = identity
        shifted["verified"] = {
            **identity,
            "workflow_id": 8642,
            "head_sha": COMMIT,
            "verified_at": "2026-12-17T08:05:00+00:00",
        }
        assert _load(_write(tmp_path / f"w-{field}.json", shifted)).map is None, field
    fresh = _load(_write(tmp_path / "fresh.json", _envelope()))
    assert fresh.map is not None


def test_map_envelope_identity_must_match_content(tmp_path: Path) -> None:
    shifted = _envelope()
    shifted["source_commit"] = "d" * 40
    assert _load(_write(tmp_path / "shifted.json", shifted)).map is None


def test_map_refuses_a_stamp_without_the_workflow_id(tmp_path: Path) -> None:
    stamped = _envelope()
    verified = dict(cast("dict[str, object]", stamped["verified"]))
    del verified["workflow_id"]
    stamped["verified"] = verified
    assert _load(_write(tmp_path / "nostamp.json", stamped)).map is None


def test_map_refuses_a_non_hex_head_sha(tmp_path: Path) -> None:
    stamped = _envelope()
    stamped["verified"] = {**cast("dict[str, object]", stamped["verified"]), "head_sha": "zzzz"}
    assert _load(_write(tmp_path / "hex.json", stamped)).map is None


def test_trusted_main_artifact_loads_against_a_merge_base(tmp_path: Path) -> None:
    """A main artifact (source_commit == merge-base) loads on a diverged branch.

    The caller passes the merge base as expected_commit: on a feature branch
    whose HEAD differs from the recorded commit, the trusted main artifact
    still loads and ranks — that is the branch-compatibility contract.
    """
    feature = _envelope()  # source_commit == MERGE_BASE, HEAD elsewhere
    loaded = _load(_write(tmp_path / "feature.json", feature), expected_commit=MERGE_BASE)
    assert loaded.map is not None and loaded.reason is None
    assert loaded.map.source_commit == MERGE_BASE


def test_wrong_source_reason_is_the_branch_retry_signal(tmp_path: Path) -> None:
    wrong_source = _envelope(head="b" * 40)
    result = _load(_write(tmp_path / "wrong.json", wrong_source), expected_commit=MERGE_BASE)
    assert result.map is None
    assert result.reason == e2e_map.WRONG_SOURCE_REASON


# --- ranking -----------------------------------------------------------------


def test_rank_orders_by_line_evidence_then_duration_and_never_leaves_allowlist(
    tmp_path: Path,
) -> None:
    graph = _graph(tmp_path)
    changes = [
        FileChange(path=SERVICE, old_lines=frozenset({168})),
        FileChange(path=CATALOG, old_lines=frozenset({0})),
    ]
    ranked = e2e_map.rank_nodes(
        changes, graph, eligible={NODE_A, NODE_B, NODE_C}, required=[NODE_A], exact_lines=True
    )
    # NODE_A is a required proof: ranking returns optional candidates only,
    # line-evidence tier first, then file-hit tier by duration.
    assert ranked == [NODE_B, NODE_C]


def test_zero_line_and_inexact_base_cannot_contribute_line_rank(tmp_path: Path) -> None:
    graph = _graph(tmp_path)
    changes = [
        FileChange(path=SERVICE, old_lines=frozenset({0})),
        FileChange(path=CATALOG, old_lines=frozenset({0})),
    ]
    inexact = e2e_map.rank_nodes(
        changes, graph, eligible={NODE_A, NODE_B, NODE_C}, required=[], exact_lines=False
    )
    assert inexact == [NODE_B, NODE_A, NODE_C]
    zero_only = e2e_map.rank_nodes(
        changes, graph, eligible={NODE_A, NODE_B, NODE_C}, required=[], exact_lines=True
    )
    # Line 0 never contributes; only the file-hit tier applies for CATALOG.
    assert zero_only == [NODE_B, NODE_A, NODE_C]


def test_shared_file_top_hits_cannot_displace_explicit_proof(tmp_path: Path) -> None:
    graph = _graph(tmp_path)
    ranked = e2e_map.rank_nodes(
        [FileChange(path=CATALOG, old_lines=frozenset({3}))],
        graph,
        eligible={NODE_A, NODE_B, NODE_C},
        required=[NODE_A, NODE_C],
        exact_lines=True,
    )
    assert NODE_A not in ranked and NODE_C not in ranked
    assert ranked == [NODE_B]


def test_unknown_paths_rank_nothing(tmp_path: Path) -> None:
    graph = _graph(tmp_path)
    ranked = e2e_map.rank_nodes(
        [FileChange(path="app/kernel/never_seen.py", old_lines=frozenset({7}))],
        graph,
        eligible={NODE_A, NODE_B, NODE_C},
        required=[],
        exact_lines=True,
    )
    assert ranked == []


def test_duration_ties_break_by_node_id(tmp_path: Path) -> None:
    graph = _graph(tmp_path)
    flat = e2e_map.CoverageMap(
        schema_version=graph.schema_version,
        source_commit=graph.source_commit,
        collector_version=graph.collector_version,
        identity=graph.identity,
        built_at=graph.built_at,
        suites=graph.suites,
        nodes=graph.nodes,
        complete=graph.complete,
        file_hits=graph.file_hits,
        line_hits={},
        durations={NODE_A: 5.0, NODE_B: 5.0, NODE_C: 5.0},
    )
    ranked = e2e_map.rank_nodes(
        [FileChange(path=CATALOG, old_lines=frozenset({3}))],
        flat,
        eligible={NODE_A, NODE_B, NODE_C},
        required=[],
        exact_lines=True,
    )
    # Equal tiers and durations: the node id decides, deterministically.
    assert ranked == [NODE_A, NODE_B, NODE_C]


# --- changed_files: the diff parser ------------------------------------------


_A_MODIFIED_B_DELETED = (
    "diff --git a/app/a.py b/app/a.py\n"
    "index 111..222 100644\n"
    "--- a/app/a.py\n"
    "+++ b/app/a.py\n"
    "@@ -10,1 +10,3 @@ def head\n"
    " context line\n"
    "-old a line 10\n"
    "+new a line\n"
    "diff --git a/app/b.py b/app/b.py\n"
    "deleted file mode 100644\n"
    "--- a/app/b.py\n"
    "+++ /dev/null\n"
    "@@ -5,2 +4,0 @@\n"
    "-b line 5\n"
    "-b line 6\n"
)


def _diff_runner(output: str, returncode: int = 0) -> object:
    def runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess((), returncode, stdout=output, stderr="")

    return runner


def test_changed_files_parses_both_paths_and_resets_at_file_boundaries() -> None:
    """A deleted file keeps its own old lines (the b.py bug).

    The old parser only matched `+++ b/<path>`, so the /dev/null marker of a
    deletion left the previous file active and b.py's old lines landed on
    a.py — where they made a.py's line evidence look b.py-caused.
    """
    changes = e2e_map.changed_files(
        "main",
        runner=_diff_runner(_A_MODIFIED_B_DELETED),  # type: ignore[arg-type]
    )
    assert changes == [
        FileChange(path="app/a.py", old_lines=frozenset({10})),
        FileChange(path="app/b.py", old_lines=frozenset({5, 6})),
    ]


def test_changed_files_parse_a_pure_addition_and_a_rename_pair() -> None:
    diff = (
        "diff --git a/app/new.py b/app/new.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/app/new.py\n"
        "@@ -0,0 +1,4 @@\n"
        "+fresh lines\n"
        "diff --git a/app/old.py b/app/renamed.py\n"
        "--- a/app/old.py\n"
        "+++ b/app/renamed.py\n"
        "@@ -7 +7 @@\n"
        "-old line 7\n"
        "+new line\n"
    )
    changes = e2e_map.changed_files("main", runner=_diff_runner(diff))  # type: ignore[arg-type]
    assert changes == [
        FileChange(path="app/new.py", old_lines=frozenset()),
        FileChange(path="app/renamed.py", old_lines=frozenset({7})),
    ]


def test_changed_files_survive_a_git_failure() -> None:
    assert e2e_map.changed_files("main", runner=_diff_runner("", returncode=128)) == []  # type: ignore[arg-type]


# --- verify_and_import: the hosted stamp -------------------------------------


def _metadata(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "repository": REPO,
        "workflow_name": PILOT_NAME,
        "workflow_path": PILOT_PATH,
        "workflow_id": 8642,
        "run_id": 4242,
        "branch": "main",
        "event": "workflow_dispatch",
        "conclusion": "success",
        "status": "completed",
        "head_sha": COMMIT,
        "default_branch": "main",
    }
    return {**base, **over}


def _raw_artifact(head: str = COMMIT) -> dict[str, object]:
    envelope = _envelope(head)
    envelope.pop("verified")
    return envelope


def test_import_validates_and_stamps_a_trusted_artifact(tmp_path: Path) -> None:
    artifact = _write(tmp_path / "downloaded.json", _raw_artifact())
    destination = tmp_path / "cache" / "e2e-map.json"
    refusal = e2e_map.verify_and_import(artifact, _metadata(), destination=destination, now=NOW)
    assert refusal is None
    loaded = _load(destination)
    assert loaded.map is not None and loaded.reason is None
    envelope = json.loads(destination.read_text(encoding="utf-8"))
    verified = cast("dict[str, object]", envelope["verified"])
    assert verified["head_sha"] == COMMIT
    assert verified["workflow_id"] == 8642


def test_import_refusal_leaves_the_previous_cache_untouched(tmp_path: Path) -> None:
    """Every refusal keeps the old stamped copy byte-identical (atomic install)."""
    artifact = _write(tmp_path / "downloaded.json", _raw_artifact())
    destination = tmp_path / "cache" / "e2e-map.json"
    destination.parent.mkdir(parents=True)
    previous = _write(destination, _envelope())
    before = destination.read_bytes()
    for metadata in (
        _metadata(repository="someone/else"),
        _metadata(event="push"),
        _metadata(workflow_path=".github/workflows/ci.yml"),
        _metadata(workflow_name="CI"),
        _metadata(conclusion="failure"),
        _metadata(status="in_progress"),
        _metadata(branch="feat/x"),
        _metadata(default_branch="develop"),
        _metadata(head_sha="not-a-sha"),
        _metadata(run_id=999),
    ):
        assert e2e_map.verify_and_import(artifact, metadata, destination=destination, now=NOW)
        assert destination.read_bytes() == before, metadata
    # the artifact content itself must also survive full validation: a stale
    # build, a foreign identity and a mismatched source commit all refuse
    stale = _raw_artifact()
    stale["built_at"] = (NOW - timedelta(days=9)).isoformat()
    stale_artifact = _write(tmp_path / "stale.json", stale)
    foreign = _raw_artifact()
    foreign["identity"] = {
        **cast("dict[str, object]", foreign["identity"]),
        "repository": "someone/else",
    }
    foreign_artifact = _write(tmp_path / "foreign.json", foreign)
    shifted = _raw_artifact(head="b" * 40)
    shifted_artifact = _write(tmp_path / "shifted.json", shifted)
    (tmp_path / "garbage.json").write_text("{not json", encoding="utf-8")
    big = tmp_path / "big.json"
    big.write_text("x" * (e2e_map.MAX_MAP_BYTES + 1), encoding="utf-8")
    for artifact_path in (
        stale_artifact,
        foreign_artifact,
        shifted_artifact,
        tmp_path / "garbage.json",
        big,
    ):
        assert e2e_map.verify_and_import(
            artifact_path, _metadata(), destination=destination, now=NOW
        )
        assert destination.read_bytes() == before, artifact_path
    assert previous.exists()


def test_import_refuses_an_artifact_identity_foreign_to_the_run(tmp_path: Path) -> None:
    artifact = _raw_artifact()
    artifact["identity"] = {
        **cast("dict[str, object]", artifact["identity"]),
        "run_id": 7,
    }
    destination = tmp_path / "cache" / "e2e-map.json"
    assert e2e_map.verify_and_import(
        _write(tmp_path / "a.json", artifact), _metadata(), destination=destination, now=NOW
    )


# --- the import CLI pins the repository on every gh call ---------------------


class _FakeGh:
    """A gh stand-in recording its invocations and answering canned JSON."""

    def __init__(self, run: dict[str, object], artifact_body: str) -> None:
        self.run = run
        self.artifact_body = artifact_body
        self.calls: list[list[str]] = []

    def __call__(self, cmd: Sequence[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(cmd))
        if cmd[1:3] == ["run", "download"] and "download" in cmd:
            target = Path(cmd[cmd.index("-D") + 1])
            target.mkdir(parents=True, exist_ok=True)
            (target / "pilot.json").write_text(self.artifact_body, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        payload = (
            json.dumps(self.run)
            if "actions/runs" in " ".join(cmd)
            else json.dumps({"default_branch": "main"})
        )
        return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")


def test_import_cli_pins_the_repository_and_reads_run_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run: dict[str, object] = {
        "id": 4242,
        "name": PILOT_NAME,
        "path": PILOT_PATH,
        "workflow_id": 8642,
        "head_branch": "main",
        "head_sha": COMMIT,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "repository": {"full_name": REPO},
    }
    fake = _FakeGh(run, json.dumps(_raw_artifact()))
    destination = tmp_path / "cache" / "e2e-map.json"
    monkeypatch.setattr(e2e_map, "DEFAULT_MAP_PATH", destination)
    monkeypatch.setattr(e2e_map, "_utc_now", lambda: NOW)  # no TTL time bomb
    code = e2e_map.main(
        ["import", "--run-id", "4242", "--path", str(destination)],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 0
    assert len(fake.calls) == 3
    for cmd in fake.calls:
        joined = " ".join(cmd)
        assert REPO in joined  # every call is pinned to this repository
        assert "jmerififKriwe" not in joined
    download = fake.calls[0]
    assert "-R" in download and download[download.index("-R") + 1] == REPO
    api = fake.calls[1]
    assert f"repos/{REPO}/actions/runs/4242" in " ".join(api)
    loaded = _load(destination)
    assert loaded.map is not None


def test_import_cli_refuses_when_the_run_id_does_not_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run: dict[str, object] = {
        "id": 999,
        "name": PILOT_NAME,
        "path": PILOT_PATH,
        "workflow_id": 8642,
        "head_branch": "main",
        "head_sha": COMMIT,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "repository": {"full_name": REPO},
    }
    fake = _FakeGh(run, json.dumps(_raw_artifact()))
    destination = tmp_path / "cache" / "e2e-map.json"
    code = e2e_map.main(
        ["import", "--run-id", "4242", "--path", str(destination)],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert not destination.exists()


# --- recording builder (finding 2: completeness) -----------------------------


def _seed_record(record_dir: Path, *, nodes: list[str], browser: list[str]) -> None:
    (record_dir / "inventory.jsonl").write_text(
        json.dumps({"event": "collected", "nodeids": nodes}) + "\n", encoding="utf-8"
    )
    stamps: list[str] = []
    base = 1000.0
    for _index, node in enumerate(nodes):
        stamps.append(
            json.dumps({"nodeid": node, "when": "protocol", "outcome": "started", "ts": base})
        )
        for when, offset in (("setup", 0.5), ("call", 3.0), ("teardown", 3.5)):
            stamps.append(
                json.dumps({"nodeid": node, "when": when, "outcome": "passed", "ts": base + offset})
            )
        base += 6.0
    (record_dir / "timing.jsonl").write_text("\n".join(stamps) + "\n", encoding="utf-8")
    lines: list[str] = []
    for node in browser:
        covered: list[dict[str, object]] = [
            {
                "url": "http://testserver/app/capabilities/notes/web/NotesPage.tsx",
                "functions": [{"functionName": "NotesPage", "ranges": [{"count": 1}]}],
            }
        ]
        entry: dict[str, object] = {"nodeid": node, "scripts": covered}
        lines.append(json.dumps(entry))
    (record_dir / "browser.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _seed_api_coverage(record_dir: Path, root: Path, nodes: list[str]) -> None:
    """A real coverage data file with node-labelled executed lines.

    The hits live on this test module itself: a tracked repository file whose
    line numbers the builder can validate against the source on disk.
    """
    from coverage import CoverageData

    # app/capabilities/notes/service.py is committed and tracked: the builder
    # keeps only tracked files, so the seeded node-labelled lines must live on
    # one. Its delete_note body (lines 165-169) is the counterexample target.
    source = (root / "app" / "capabilities" / "notes" / "service.py").resolve()
    lines = sorted({165, 168})
    for index, node in enumerate(nodes):
        data = CoverageData(basename=str(record_dir / f".coverage.{index}"), suffix="")
        data.set_context(node)
        data.add_lines({str(source): lines})
        data.write()


LOCAL_IDENTITY = {
    "repository": "local-record",
    "workflow_name": "",
    "workflow_path": "",
    "run_id": 1,
    "branch": "",
    "event": "local",
    "conclusion": "success",
}


def _build(record_dir: Path, *, suites: list[str] | None = None, root: Path | None = None):
    return e2e_map_record.build_map(
        record_dir,
        suites=suites if suites is not None else ["notes"],
        source_commit=COMMIT,
        identity=LOCAL_IDENTITY,
        now=NOW,
        root=root,
    )


def test_builder_publishes_a_complete_recording(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    artifact, reason = _build(record_dir)
    assert reason is None and artifact is not None
    published = artifact
    assert published["complete"] is True
    assert published["nodes"] == [NODE_A]
    # The browser module mapping is repo-relative and the page component hit.
    hits = cast("dict[str, list[str]]", published["file_hits"])
    assert "app/capabilities/notes/web/NotesPage.tsx" in hits  # browser evidence
    assert "app/capabilities/notes/service.py" in hits  # node-labelled API evidence
    durations = cast("dict[str, float]", published["durations"])
    # protocol stamp (before setup) through the teardown report: 3.5 - 0.0
    assert durations[NODE_A] == pytest.approx(3.5)


def test_builder_refuses_a_recording_without_node_labelled_api_evidence(
    tmp_path: Path,
) -> None:
    """No API coverage per node, no publication (the old probe's exact hole).

    A failed call plus a browser row used to publish complete=true with zero
    API coverage; the builder now demands node-labelled API evidence.
    """
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    artifact, reason = _build(record_dir)
    assert artifact is None
    assert reason and "incomplete" in reason


def test_builder_refuses_a_failed_or_short_phase(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    timing = (record_dir / "timing.jsonl").read_text(encoding="utf-8").splitlines()
    failed = [
        json.dumps({**json.loads(line), "outcome": "failed"})
        if json.loads(line)["when"] == "call"
        else line
        for line in timing
    ]
    (record_dir / "timing.jsonl").write_text("\n".join(failed) + "\n", encoding="utf-8")
    artifact, reason = _build(record_dir)
    assert artifact is None
    assert reason and "incomplete" in reason


def test_builder_refuses_browser_rows_without_executed_ranges(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    rows = json.loads((record_dir / "browser.jsonl").read_text(encoding="utf-8").splitlines()[0])
    rows["scripts"][0]["functions"][0]["ranges"][0]["count"] = 0
    (record_dir / "browser.jsonl").write_text(json.dumps(rows) + "\n", encoding="utf-8")
    artifact, reason = _build(record_dir)
    assert artifact is None
    assert reason and "incomplete" in reason


def test_builder_drops_line_hits_beyond_the_source_bounds(tmp_path: Path) -> None:
    """Line numbers past end-of-file are never evidence."""
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    from coverage import CoverageData

    source = (Path.cwd() / "app" / "capabilities" / "notes" / "service.py").resolve()
    data = CoverageData(basename=str(record_dir / ".coverage.9"), suffix="")
    data.set_context(NODE_A)
    data.add_lines({str(source): [1, 10_000_000]})
    data.write()
    artifact, reason = _build(record_dir)
    assert reason is None and artifact is not None
    relative = "app/capabilities/notes/service.py"
    line_hits = cast("dict[str, dict[str, list[int]]]", artifact["line_hits"])
    assert 10_000_000 not in line_hits.get(relative, {}).get(NODE_A, [])
    assert 1 in line_hits.get(relative, {}).get(NODE_A, [])


def test_builder_refuses_an_incomplete_recording(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A, NODE_B], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    artifact, reason = _build(record_dir)
    assert artifact is None
    assert reason and "NODE_B" not in reason  # reasons never carry node ids wholesale
    assert "incomplete" in reason


def test_builder_stores_no_absolute_paths(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    artifact, _reason = _build(record_dir)
    assert artifact is not None
    assert str(tmp_path) not in json.dumps(artifact)


# --- review round: the wrapper must never leak into the test process ----------


def test_plugin_import_builds_no_wrapper_and_imports_no_app(tmp_path: Path) -> None:
    """Loading the plugin with the record dir armed stays instrumentation-free.

    The recording pytest child loads this module as a plugin with
    NARRE_E2E_RECORD_DIR armed. Building the ASGI wrapper at import time
    started a Coverage over app/, imported app.api.main into the TEST
    process and traced the whole session - inflating the very durations the
    map publishes. The wrapper lives in its own module that only the
    uvicorn subprocess imports.
    """
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    code = (
        "import os, sys\n"
        f"os.environ['NARRE_E2E_RECORD_DIR'] = {str(record_dir)!r}\n"
        "import scripts.e2e_map_record as plugin\n"
        "print('wrapper-built', hasattr(plugin, 'recorded_app'))\n"
        "print('app-imported', 'app.api.main' in sys.modules)\n"
        "print('tracing', sys.gettrace() is not None)\n"
    )
    proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        [sys.executable, "-c", code],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
    )
    assert proc.returncode == 0, proc.stderr
    assert "wrapper-built False" in proc.stdout, proc.stdout
    assert "app-imported False" in proc.stdout, proc.stdout
    assert "tracing False" in proc.stdout, proc.stdout


def test_the_wrapper_module_builds_for_the_uvicorn_subprocess(tmp_path: Path) -> None:
    """Only the API subprocess's module builds and exposes the wrapper."""
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    code = (
        "import os\n"
        f"os.environ['NARRE_E2E_RECORD_DIR'] = {str(record_dir)!r}\n"
        "import scripts.e2e_map_record_wrapper as wrapper\n"
        "print('callable', callable(wrapper.recorded_app))\n"
    )
    proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        [sys.executable, "-c", code],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
    )
    assert proc.returncode == 0, proc.stderr
    assert "callable True" in proc.stdout, proc.stdout


def test_changed_files_ignores_body_lines_that_look_like_headers() -> None:
    """Body lines that look like headers must not hijack the active path.

    A content line starting '++ ' renders as '+++ ' inside a hunk body;
    header parsing must stop at the file's first @@, or the body invents a
    changed file nobody touched.
    """
    diff = (
        "diff --git a/app/a.py b/app/a.py\n"
        "--- a/app/a.py\n"
        "+++ b/app/a.py\n"
        "@@ -10,2 +10,3 @@ def head\n"
        "-+ bold text\n"
        "+++ app/fake.py\n"
        "+new a line\n"
        "diff --git a/app/b.py b/app/b.py\n"
        "deleted file mode 100644\n"
        "--- a/app/b.py\n"
        "+++ /dev/null\n"
        "@@ -5,2 +4,0 @@\n"
        "-b line 5\n"
        "-b line 6\n"
    )
    changes = e2e_map.changed_files("main", runner=_diff_runner(diff))  # type: ignore[arg-type]
    assert changes == [
        FileChange(path="app/a.py", old_lines=frozenset({10, 11})),
        FileChange(path="app/b.py", old_lines=frozenset({5, 6})),
    ]


def test_load_refuses_a_map_missing_an_expected_node(tmp_path: Path) -> None:
    """The expected_nodes contract: a map that cannot cover the proofs refuses."""
    result = e2e_map.load_map(
        _write(tmp_path / "map.json", _envelope()),
        expected_commit=COMMIT,
        expected_nodes=("app/capabilities/chat/e2e/test_chat_e2e.py::test_x[chromium]",),
        now=NOW,
    )
    assert result.map is None
    assert result.reason == "map does not cover the expected nodes"


def test_changed_files_never_parses_body_lines_as_hunks() -> None:
    """Numeric body text cannot become old-line metadata for the active file."""
    diff = (
        "diff --git a/app/a.py b/app/a.py\n"
        "--- a/app/a.py\n"
        "+++ b/app/a.py\n"
        "@@ -10 +10 @@ def head\n"
        "-old a line\n"
        "--- 5\n"
        "+++ 12\n"
        "+new a line\n"
    )
    changes = e2e_map.changed_files("main", runner=_diff_runner(diff))  # type: ignore[arg-type]
    assert changes == [FileChange(path="app/a.py", old_lines=frozenset({10}))]


# --- S8705: the import CLI validates every argv value before any subprocess ---


def test_import_cli_refuses_a_dash_leading_artifact_without_calling_gh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeGh({}, "{}")
    code = e2e_map.main(
        ["import", "--run-id", "4242", "--artifact=-evil", "--path", str(tmp_path / "m.json")],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert fake.calls == []  # nothing reached a subprocess
    assert "artifact" in capsys.readouterr().err


def test_import_cli_refuses_a_traversal_looking_artifact_without_calling_gh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeGh({}, "{}")
    code = e2e_map.main(
        ["import", "--run-id", "4242", "--artifact", "../evil", "--path", str(tmp_path / "m.json")],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert fake.calls == []
    assert "artifact" in capsys.readouterr().err


def test_import_cli_refuses_an_invalid_run_id_without_calling_gh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeGh({}, "{}")
    code = e2e_map.main(
        ["import", "--run-id", "0", "--path", str(tmp_path / "m.json")],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert fake.calls == []
    assert "run" in capsys.readouterr().err


def test_import_cli_refuses_a_negative_run_id_without_calling_gh(
    tmp_path: Path,
) -> None:
    fake = _FakeGh({}, "{}")
    code = e2e_map.main(
        ["import", "--run-id=-7", "--path", str(tmp_path / "m.json")],
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert fake.calls == []


def test_import_cli_refuses_an_implausible_path_without_calling_gh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeGh({}, "{}")
    code = e2e_map.main(
        ["import", "--run-id", "4242", "--path", str(tmp_path)],  # an existing directory
        gh_runner=fake,  # type: ignore[arg-type]
    )
    assert code == 2
    assert fake.calls == []
    assert "path" in capsys.readouterr().err


# --- Sonar round: the wrapper module, driven in-process with fakes ------------


class _FakeCoverage:
    """Records the wrapper's coverage calls; never traces the test process."""

    instance: _FakeCoverage | None = None
    instances: ClassVar[list[_FakeCoverage]] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.events: list[tuple[str, object]] = []
        self.contexts: list[str] = []
        _FakeCoverage.instance = self
        _FakeCoverage.instances.append(self)

    def start(self) -> None:
        self.events.append(("start", None))

    def stop(self) -> None:
        self.events.append(("stop", None))

    def save(self) -> None:
        self.events.append(("save", None))

    def switch_context(self, context: str) -> None:
        self.events.append(("context", context))
        self.contexts.append(context)


class _WrapperModule(Protocol):
    """The part of the wrapper module the tests drive."""

    recorded_app: Callable[[Mapping[str, object], object, object], Awaitable[object]]


def _load_wrapper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[_WrapperModule, _FakeCoverage, list[str | None]]:
    """Load the wrapper module fresh with a fake coverage and a fake app.

    The fakes are placed in sys.modules only for this load, so the module's
    import-time wiring (Coverage(source=["app"]).start(), the app import)
    is exercised without tracing anything or importing the real app.
    """
    import importlib
    import types

    _FakeCoverage.instances = []  # this test's handles only
    monkeypatch.setenv("NARRE_E2E_RECORD_DIR", str(tmp_path))
    fake_coverage = types.ModuleType("coverage")
    fake_coverage.Coverage = _FakeCoverage  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "coverage", fake_coverage)
    calls: list[str | None] = []

    async def real_app(scope: Mapping[str, object], _receive: object, _send: object) -> object:
        calls.append(cast("str | None", scope.get("type")))
        if scope.get("raise"):
            raise RuntimeError("downstream blew up")
        return None

    fake_app = types.ModuleType("app.api.main")
    fake_app.app = real_app  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.api.main", fake_app)

    # import (and re-import per test) under the module's real name, so the
    # coverage mapping sees the file where production imports it
    if "scripts.e2e_map_record_wrapper" in sys.modules:
        del sys.modules["scripts.e2e_map_record_wrapper"]
    module = cast("_WrapperModule", importlib.import_module("scripts.e2e_map_record_wrapper"))
    monkeypatch.delitem(sys.modules, "scripts.e2e_map_record_wrapper", raising=False)
    assert _FakeCoverage.instance is not None
    return module, _FakeCoverage.instance, calls


def _contexts(coverage: _FakeCoverage) -> list[object]:
    return [value for event, value in coverage.events if event == "context"]


def test_wrapper_starts_nothing_at_import_and_scopes_handles_to_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Import builds no handle; each request's handle is app-scoped."""
    module, _coverage, _calls = _load_wrapper(tmp_path, monkeypatch)
    assert callable(module.recorded_app)
    # the import builds exactly one handle: the lifespan one, under __startup__
    assert len(_FakeCoverage.instances) == 1
    assert _contexts(_FakeCoverage.instances[0]) == ["__startup__"]

    (tmp_path / "current").write_text(NODE_A, encoding="utf-8")

    async def send(_message: object) -> None:
        return None

    import asyncio

    asyncio.run(module.recorded_app({"type": "http"}, object(), send))
    handle = _FakeCoverage.instances[-1]
    assert handle.kwargs["source"] == ["app"]
    assert handle.kwargs["config_file"] is False
    assert str(tmp_path) in str(handle.kwargs["data_file"])
    assert handle.events[0] == ("start", None)
    assert _contexts(handle) == [NODE_A]


def test_wrapper_charges_a_request_to_its_origin_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, _coverage, calls = _load_wrapper(tmp_path, monkeypatch)
    (tmp_path / "current").write_text(NODE_A, encoding="utf-8")

    async def send(_message: object) -> None:
        return None

    import asyncio

    asyncio.run(module.recorded_app({"type": "http"}, object(), send))
    assert calls == ["http"]
    handle = _FakeCoverage.instances[-1]
    assert _contexts(handle) == [NODE_A]
    assert handle.events[-2:] == [("stop", None), ("save", None)]


def test_wrapper_charges_an_empty_or_missing_marker_to_uncorrelated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, _coverage, _calls = _load_wrapper(tmp_path, monkeypatch)
    (tmp_path / "current").write_text("", encoding="utf-8")

    async def send(_message: object) -> None:
        return None

    import asyncio

    asyncio.run(module.recorded_app({"type": "http"}, object(), send))
    (tmp_path / "current").unlink()
    asyncio.run(module.recorded_app({"type": "http"}, object(), send))
    request_handles = _FakeCoverage.instances[1:]  # [0] is the lifespan handle
    contexts = [_contexts(instance) for instance in request_handles]
    assert contexts == [["__uncorrelated__"], ["__uncorrelated__"]]


def test_wrapper_resets_the_context_even_when_the_app_blows_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, _coverage, _calls = _load_wrapper(tmp_path, monkeypatch)
    (tmp_path / "current").write_text(NODE_A, encoding="utf-8")

    async def send(_message: object) -> None:
        return None

    import asyncio

    with pytest.raises(RuntimeError, match="downstream blew up"):
        asyncio.run(module.recorded_app({"type": "http", "raise": True}, object(), send))
    handle = _FakeCoverage.instances[-1]
    assert _contexts(handle) == [NODE_A]
    # the handle is stopped and saved even when the downstream blows up:
    # the node keeps exactly its own lines
    assert handle.events[-2:] == [("stop", None), ("save", None)]


def test_wrapper_stops_and_saves_coverage_on_lifespan_teardown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, coverage, calls = _load_wrapper(tmp_path, monkeypatch)

    async def receive() -> dict[str, str]:
        return {"type": "lifespan.startup"}

    async def send(_message: object) -> None:
        return None

    import asyncio

    asyncio.run(module.recorded_app({"type": "lifespan"}, receive, send))
    assert calls == ["lifespan"]
    assert coverage.events[-2:] == [("stop", None), ("save", None)]
    # the lifespan keeps its own process-wide handle under __startup__
    assert _contexts(coverage) == ["__startup__"]


# --- Sonar round: recorder branches (hooks, parsers, builder, record CLI) -----


def _no_rename_aside(*_args: object, **_kwargs: object) -> None:
    return None


def _fake_head_commit() -> str:
    return "a" * 40


def _fake_hosted_identity(_environ: Mapping[str, str]) -> dict[str, object]:
    return dict(LOCAL_IDENTITY)


class _FakeUvicornPopen:
    """A Popen stand-in recording whether its argv was rewritten."""

    last_argv: list[str] = []  # noqa: RUF012 - the test reads it after the call

    def __init__(self, argv: list[str], *rest: object, **kwargs: object) -> None:
        _ = rest, kwargs
        _FakeUvicornPopen.last_argv = list(argv)

    def poll(self) -> int:  # pragma: no cover - not driven here
        return 0


def test_recording_popen_routes_uvicorn_to_the_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.e2e_map_record as plugin

    monkeypatch.setattr(plugin, "_REAL_POPEN", _FakeUvicornPopen)
    plugin._recording_popen(  # pyright: ignore[reportPrivateUsage]
        [sys.executable, "-m", "uvicorn", "app.api.main:app", "--port", "8000"]
    )
    # argv[:3] survives (uvicorn takes the app import string), the app
    # target is replaced, the rest follows
    assert _FakeUvicornPopen.last_argv == [
        sys.executable,
        "-m",
        "uvicorn",
        e2e_map_record.WRAPPER_TARGET,
        "--port",
        "8000",
    ]
    # a non-uvicorn argv passes through untouched
    plugin._recording_popen(["uv", "run", "-m", "scripts.worker_count"])  # pyright: ignore[reportPrivateUsage]
    assert _FakeUvicornPopen.last_argv == ["uv", "run", "-m", "scripts.worker_count"]


def test_plugin_session_arms_and_restores_popen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import scripts.e2e_map_record as plugin

    monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(tmp_path))
    original = plugin.subprocess.Popen
    session = object()
    plugin.pytest_sessionstart(session)  # pyright: ignore[reportPrivateUsage]
    try:
        assert plugin.subprocess.Popen is plugin._recording_popen  # pyright: ignore[reportPrivateUsage]
    finally:
        plugin.pytest_sessionfinish(session, 0)  # pyright: ignore[reportPrivateUsage]
    assert plugin.subprocess.Popen is original


def test_plugin_session_without_record_dir_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.e2e_map_record as plugin

    monkeypatch.delenv(e2e_map_record.RECORD_ENV, raising=False)
    original = plugin.subprocess.Popen
    plugin.pytest_sessionstart(object())  # pyright: ignore[reportPrivateUsage]
    plugin.pytest_sessionfinish(object(), 0)  # pyright: ignore[reportPrivateUsage]
    assert plugin.subprocess.Popen is original


def test_plugin_hooks_write_inventory_and_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.e2e_map_record as plugin

    monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(tmp_path))
    session = type("S", (), {"items": [type("I", (), {"nodeid": NODE_A})()]})()
    plugin.pytest_collection_finish(session)  # pyright: ignore[reportPrivateUsage]
    events = (tmp_path / "inventory.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(events[0]) == {"event": "collected", "nodeids": [NODE_A]}

    report = type("R", (), {"nodeid": NODE_A, "when": "call", "outcome": "passed"})()
    plugin.pytest_runtest_logreport(report)  # pyright: ignore[reportPrivateUsage]
    event = json.loads((tmp_path / "timing.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert event["nodeid"] == NODE_A and event["when"] == "call"
    # a node-less report is dropped
    plugin.pytest_runtest_logreport(
        type("R", (), {"nodeid": "", "when": "call", "outcome": "passed"})()
    )
    assert len((tmp_path / "timing.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_protocol_hook_stamps_start_and_clears_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.e2e_map_record as plugin

    monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(tmp_path))
    item = type("I", (), {"nodeid": NODE_A})()
    gen = plugin.pytest_runtest_protocol(item, None)  # pyright: ignore[reportPrivateUsage]
    assert gen is not None
    next(gen)
    marker = (tmp_path / "current").read_text(encoding="utf-8")
    assert marker == NODE_A
    stamps = [
        json.loads(line)
        for line in (tmp_path / "timing.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert stamps[0]["when"] == "protocol" and stamps[0]["outcome"] == "started"
    with contextlib.suppress(StopIteration):
        next(gen)
    assert (tmp_path / "current").read_text(encoding="utf-8") == ""


def test_protocol_hook_without_record_dir_passes_through() -> None:
    import scripts.e2e_map_record as plugin

    gen = plugin.pytest_runtest_protocol(object(), None)  # pyright: ignore[reportPrivateUsage]
    assert next(gen) is None  # the plain protocol result comes through


def test_builder_helpers_survive_missing_or_broken_inputs(tmp_path: Path) -> None:
    assert e2e_map_record._read_events(tmp_path / "absent.jsonl") == []  # pyright: ignore[reportPrivateUsage]
    (tmp_path / "broken.jsonl").write_text("{not json\n[]\n", encoding="utf-8")
    assert e2e_map_record._read_events(tmp_path / "broken.jsonl") == []  # pyright: ignore[reportPrivateUsage]
    assert e2e_map_record._tracked_files(tmp_path) == set()  # not a git repo  # pyright: ignore[reportPrivateUsage]
    assert e2e_map_record._source_line_count(tmp_path / "absent.py") is None  # pyright: ignore[reportPrivateUsage]
    assert e2e_map_record._phase_events(tmp_path) == {}  # pyright: ignore[reportPrivateUsage]


def test_node_durations_fall_back_without_a_protocol_stamp() -> None:
    phases = {
        NODE_A: {
            "setup": [(1000.5, "passed")],
            "call": [(1003.0, "passed")],
            "teardown": [(1003.5, "passed")],
        },
        NODE_B: {"setup": [(2000.0, "passed")]},
    }
    durations = e2e_map_record._node_durations(phases)  # pyright: ignore[reportPrivateUsage]
    assert durations[NODE_A] == pytest.approx(3.0)  # first-to-last fallback
    assert durations[NODE_B] == 0.0


def test_browser_files_maps_only_tracked_and_http_sources() -> None:
    root = Path.cwd()
    tracked = e2e_map_record._tracked_files(root)  # pyright: ignore[reportPrivateUsage]
    notes_page = {
        "url": "http://testserver/app/capabilities/notes/web/NotesPage.tsx",
    }
    assert e2e_map_record._browser_files(notes_page, root, tracked) == {  # pyright: ignore[reportPrivateUsage]
        "app/capabilities/notes/web/NotesPage.tsx"
    }
    # vite serves sources as /@fs + the absolute path (a single slash)
    vite = {"url": f"http://testserver/@fs{root}/app/capabilities/notes/service.py"}
    assert e2e_map_record._browser_files(vite, root, tracked) == {  # pyright: ignore[reportPrivateUsage]
        "app/capabilities/notes/service.py"
    }
    assert e2e_map_record._browser_files({"url": "file:///etc/passwd"}, root, tracked) == set()  # pyright: ignore[reportPrivateUsage]
    assert (
        e2e_map_record._browser_files({"url": "http://x/nowhere/unknown.ts"}, root, tracked)  # pyright: ignore[reportPrivateUsage]
        == set()
    )


def test_hosted_identity_reads_the_actions_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "jmerifjKriwe/narrare")
    monkeypatch.setenv("GITHUB_WORKFLOW", "E2E map pilot")
    monkeypatch.setenv(
        "GITHUB_WORKFLOW_REF",
        "jmerifjKriwe/narrare/.github/workflows/e2e-map-pilot.yml@refs/heads/main",
    )
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    identity = e2e_map_record._hosted_identity(dict(os.environ))  # pyright: ignore[reportPrivateUsage]
    assert identity["repository"] == "jmerifjKriwe/narrare"
    assert identity["workflow_path"] == ".github/workflows/e2e-map-pilot.yml"
    assert identity["run_id"] == 4242


def test_suite_paths_and_head_commit_helpers() -> None:
    assert e2e_map_record._suite_paths(["notes", "shell"]) == [  # pyright: ignore[reportPrivateUsage]
        "app/capabilities/notes/e2e",
        "e2e/shell",
    ]
    assert e2e_map_record._head_commit() != ""  # pyright: ignore[reportPrivateUsage]


def test_record_refuses_a_failing_pytest_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @contextmanager
    def fake_guard(
        _workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int]]:
        yield {"NARRE_E2E_RUN_ID": "run-x"}, 7

    monkeypatch.setattr(e2e_map_record.entry, "_run_guard", fake_guard)
    monkeypatch.setattr(e2e_map_record.entry, "rename_aside", _no_rename_aside)
    monkeypatch.setattr(e2e_map_record, "_head_commit", _fake_head_commit)

    real_run = subprocess.run

    def failing_run(
        cmd: Sequence[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        if list(cmd)[:1] == [e2e_map_record.UV]:
            return subprocess.CompletedProcess((), 1)
        return real_run(cmd, *_args, **_kwargs)  # pyright: ignore[reportCallIssue,reportArgumentType,reportUnknownVariableType]

    monkeypatch.setattr(e2e_map_record.subprocess, "run", failing_run)
    code = e2e_map_record.record(
        ["notes"], out=tmp_path / "pilot.json", source_commit="a" * 40, now=NOW
    )
    assert code == 2
    assert not (tmp_path / "pilot.json").exists()


def test_record_refuses_an_incomplete_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @contextmanager
    def fake_guard(
        _workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int]]:
        yield {"NARRE_E2E_RUN_ID": "run-x"}, 7

    monkeypatch.setattr(e2e_map_record.entry, "_run_guard", fake_guard)
    monkeypatch.setattr(e2e_map_record.entry, "rename_aside", _no_rename_aside)
    monkeypatch.setattr(e2e_map_record, "_head_commit", _fake_head_commit)

    real_run = subprocess.run

    def passing_run(
        cmd: Sequence[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        if list(cmd)[:1] == [e2e_map_record.UV]:
            return subprocess.CompletedProcess((), 0)
        return real_run(cmd, *_args, **_kwargs)  # pyright: ignore[reportCallIssue,reportArgumentType,reportUnknownVariableType]

    monkeypatch.setattr(e2e_map_record.subprocess, "run", passing_run)
    code = e2e_map_record.record(
        ["notes"], out=tmp_path / "pilot.json", source_commit="a" * 40, now=NOW
    )
    # the (empty) record dir has no inventory: the builder refuses
    assert code == 2
    assert not (tmp_path / "pilot.json").exists()


def test_record_refuses_an_attached_run_that_holds_no_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Attached runs (NARRE_E2E_ATTACH) join a running machine's stack and hold
    no lock of their own; the record needs one to hand the pytest child, so it
    refuses before a single suite runs."""

    @contextmanager
    def attached_guard(
        _workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], None]]:
        yield {"NARRE_E2E_ATTACH": "1"}, None

    monkeypatch.setattr(e2e_map_record.entry, "_run_guard", attached_guard)
    with pytest.raises(RuntimeError, match="attached runs"):
        e2e_map_record.record(
            ["notes"], out=tmp_path / "pilot.json", source_commit="a" * 40, now=NOW
        )
    assert not (tmp_path / "pilot.json").exists()


def test_record_publishes_when_complete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The full record() path over a seeded record dir: run, build, publish."""
    record_dir = tmp_path / "rec"
    record_dir.mkdir()

    @contextmanager
    def seeding_guard(
        _workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int]]:
        # runs after record() created the record dir: seed a complete one
        monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(record_dir))
        _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
        _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
        yield {"NARRE_E2E_RUN_ID": "run-x"}, 7

    def fake_mkdtemp(prefix: str) -> str:
        _ = prefix
        return str(record_dir)

    monkeypatch.setattr(e2e_map_record.tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(e2e_map_record.entry, "_run_guard", seeding_guard)
    monkeypatch.setattr(e2e_map_record.entry, "rename_aside", _no_rename_aside)
    monkeypatch.setattr(e2e_map_record, "_head_commit", _fake_head_commit)
    monkeypatch.setattr(e2e_map_record, "_hosted_identity", _fake_hosted_identity)
    real_run = subprocess.run

    def passing_run(
        cmd: Sequence[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        if list(cmd)[:1] == [e2e_map_record.UV]:
            return subprocess.CompletedProcess((), 0)
        return real_run(cmd, *_args, **_kwargs)  # pyright: ignore[reportCallIssue,reportArgumentType,reportUnknownVariableType]

    monkeypatch.setattr(e2e_map_record.subprocess, "run", passing_run)
    out = tmp_path / "pilot.json"
    code = e2e_map_record.record(["notes"], out=out, source_commit=COMMIT, now=NOW)
    assert code == 0
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["complete"] is True and artifact["nodes"] == [NODE_A]


def test_record_reports_a_busy_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.kernel.testing.e2e_guard import E2eRunBusyError

    @contextmanager
    def busy_guard(
        _workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int]]:
        raise E2eRunBusyError(holder_pid=os.getpid(), holder_started_at="")
        yield {}, None  # pragma: no cover

    monkeypatch.setattr(e2e_map_record.entry, "_run_guard", busy_guard)
    assert (
        e2e_map_record.record(
            ["notes"], out=tmp_path / "pilot.json", source_commit="a" * 40, now=NOW
        )
        == 3
    )


def test_record_main_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_record(suites: list[str], *, out: Path, source_commit: str, now: datetime) -> int:
        seen["suites"] = suites
        seen["out"] = out
        return 0

    monkeypatch.setattr(e2e_map_record, "record", fake_record)
    code = e2e_map_record.main(["--suite", "notes", "--out", str(tmp_path / "p.json")])
    assert code == 0
    assert seen["suites"] == ["notes"]
    assert cast("Path", seen["out"]).parent == tmp_path


# --- Sonar round: import-CLI failure branches (each exits 2, no install) ------


def _cli_run(tmp_path: Path, fake: _FakeGh, argv: list[str]) -> int:
    return e2e_map.main([*argv, "--path", str(tmp_path / "cache.json")], gh_runner=fake)  # type: ignore[arg-type]


def _ok_run(run_id: str) -> dict[str, object]:
    return {
        "id": int(run_id),
        "name": PILOT_NAME,
        "path": PILOT_PATH,
        "workflow_id": 8642,
        "head_branch": "main",
        "head_sha": COMMIT,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "repository": {"full_name": REPO},
    }


def test_import_cli_survives_a_download_failure(tmp_path: Path) -> None:
    class FailingDownload(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:3] == ["run", "download"]:
                return subprocess.CompletedProcess(cmd, 1, stdout="boom", stderr="")
            payload = (
                json.dumps(_ok_run("4242"))
                if "actions/runs" in " ".join(cmd)
                else json.dumps({"default_branch": "main"})
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")

    fake = FailingDownload({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2
    assert not (tmp_path / "cache.json").exists()


def test_import_cli_survives_a_dead_gh(tmp_path: Path) -> None:
    class DeadGh(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            raise OSError("gh vanished")

    fake = DeadGh({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2


def test_import_cli_survives_a_metadata_api_failure(tmp_path: Path) -> None:
    class BadApi(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:2] == ["api"]:
                return subprocess.CompletedProcess(cmd, 1, stdout="nope", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    fake = BadApi({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2


def test_import_cli_survives_malformed_run_metadata(tmp_path: Path) -> None:
    class JunkApi(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:2] == ["api"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="{not json", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    fake = JunkApi({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2


def test_import_cli_survives_incomplete_run_metadata(tmp_path: Path) -> None:
    class ThinApi(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:2] == ["api"]:
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"id": 4242}), stderr=""
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

    fake = ThinApi({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2


def test_import_cli_survives_a_missing_or_ambiguous_artifact(tmp_path: Path) -> None:
    class NoArtifact(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:3] == ["run", "download"]:
                target = Path(cmd[cmd.index("-D") + 1])
                target.mkdir(parents=True, exist_ok=True)  # nothing lands
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            payload = (
                json.dumps(_ok_run("4242"))
                if "actions/runs" in " ".join(cmd)
                else json.dumps({"default_branch": "main"})
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")

    fake = NoArtifact({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242"]) == 2

    class TwoArtifacts(NoArtifact):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if cmd[1:3] == ["run", "download"]:
                target = Path(cmd[cmd.index("-D") + 1])
                target.mkdir(parents=True, exist_ok=True)
                (target / "a.json").write_text("{}", encoding="utf-8")
                (target / "b.json").write_text("{}", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            payload = (
                json.dumps(_ok_run("4242"))
                if "actions/runs" in " ".join(cmd)
                else json.dumps({"default_branch": "main"})
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")

    fake2 = TwoArtifacts({}, "{}")
    assert _cli_run(tmp_path, fake2, ["import", "--run-id", "4242"]) == 2


def test_import_cli_refuses_a_trailing_separator_path(tmp_path: Path) -> None:
    fake = _FakeGh({}, "{}")
    assert _cli_run(tmp_path, fake, ["import", "--run-id", "4242", "--path", f"{tmp_path}/"]) == 2


def test_wrapper_is_inert_without_a_record_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    """Without NARRE_E2E_RECORD_DIR the module builds nothing at import."""
    import importlib

    monkeypatch.delenv("NARRE_E2E_RECORD_DIR", raising=False)
    monkeypatch.setitem(sys.modules, "coverage", types.ModuleType("coverage"))
    fake_app = types.ModuleType("app.api.main")
    fake_app.app = object()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.api.main", fake_app)
    if "scripts.e2e_map_record_wrapper" in sys.modules:
        del sys.modules["scripts.e2e_map_record_wrapper"]
    module = importlib.import_module("scripts.e2e_map_record_wrapper")
    monkeypatch.delitem(sys.modules, "scripts.e2e_map_record_wrapper", raising=False)
    assert module.recorded_app is None


# --- HeyDeer round 2: entry point, staging collision, wrapper overlap ---------


def _run_module(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        [sys.executable, "-m", "scripts.e2e_map", *argv],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
    )


def test_module_entry_refuses_a_bad_invocation_and_propagates_the_status() -> None:
    """The documented python -m invocation reaches main() and its exit code."""
    proc = _run_module(["import", "--run-id", "0", "--artifact=-evil"])
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "artifact" in proc.stderr


def test_module_entry_help_exits_zero() -> None:
    proc = _run_module(["--help"])
    assert proc.returncode == 0
    assert "import" in proc.stdout


def test_staging_never_is_the_destination_for_a_dot_staging_path(tmp_path: Path) -> None:
    """A .staging cache survives an import rejected AFTER the staged write.

    with_suffix('.staging') on a path already ending in .staging IS the
    destination: the old staged-write-then-validate flow overwrote the
    installed cache and deleted it when validation refused.
    """
    destination = tmp_path / "cache.staging"
    _write(destination, _envelope())
    before = destination.read_bytes()
    stale = _raw_artifact()
    stale["built_at"] = (NOW - timedelta(days=9)).isoformat()
    artifact = _write(tmp_path / "downloaded.json", stale)
    refusal = e2e_map.verify_and_import(artifact, _metadata(), destination=destination, now=NOW)
    assert refusal and "stale" in refusal
    assert destination.read_bytes() == before


def test_accepted_import_installs_into_a_dot_staging_path(tmp_path: Path) -> None:
    destination = tmp_path / "cache.staging"
    artifact = _write(tmp_path / "downloaded.json", _raw_artifact())
    refusal = e2e_map.verify_and_import(artifact, _metadata(), destination=destination, now=NOW)
    assert refusal is None
    loaded = _load(destination)
    assert loaded.map is not None


def test_sequential_same_stem_imports_never_collide(tmp_path: Path) -> None:
    first = tmp_path / "cache.json"
    second = tmp_path / "cache.staging"
    artifact = _write(tmp_path / "downloaded.json", _raw_artifact())
    assert e2e_map.verify_and_import(artifact, _metadata(), destination=first, now=NOW) is None
    first_after = first.read_bytes()
    assert e2e_map.verify_and_import(artifact, _metadata(), destination=second, now=NOW) is None
    assert first.read_bytes() == first_after  # the first install is untouched
    assert second.exists() and second != first


def test_wrapper_overlapping_requests_keep_their_own_attribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two interleaved requests each carry their own coverage handle.

    One shared handle charged the request that finished LAST: a request
    still awaiting database work had its later lines reset to
    __background__ or charged to another node. Task-aware attribution
    gives every request its own handle, so a node's evidence contains only
    its own lines.
    """
    import asyncio
    import types

    _FakeCoverage.instances = []  # this test's handles only
    monkeypatch.setenv("NARRE_E2E_RECORD_DIR", str(tmp_path))
    fake_coverage = types.ModuleType("coverage")
    fake_coverage.Coverage = _FakeCoverage  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "coverage", fake_coverage)

    events: dict[str, list[str]] = {"A": [], "B": []}
    gate = asyncio.Event()

    async def real_app(scope: Mapping[str, object], _receive: object, _send: object) -> object:
        node = cast("str", scope["node"])
        if node == "A":
            events["A"].append("start")
            await gate.wait()  # A stalls while B runs to completion
            events["A"].append("end")
        else:
            events["B"].append("start")
            gate.set()
            events["B"].append("end")
        return None

    fake_app = types.ModuleType("app.api.main")
    fake_app.app = real_app  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.api.main", fake_app)

    if "scripts.e2e_map_record_wrapper" in sys.modules:
        del sys.modules["scripts.e2e_map_record_wrapper"]
    import importlib

    module = importlib.import_module("scripts.e2e_map_record_wrapper")
    monkeypatch.delitem(sys.modules, "scripts.e2e_map_record_wrapper", raising=False)

    (tmp_path / "current").write_text("node-A", encoding="utf-8")

    async def drive() -> None:
        send_a: list[object] = []
        send_b: list[object] = []

        async def send_a_fn(_message: object) -> None:
            return None

        async def send_b_fn(_message: object) -> None:
            return None

        async def swap_to_b() -> None:
            # the test process writes the marker the way the plugin would
            # when node B's protocol starts
            (tmp_path / "current").write_text("node-B", encoding="utf-8")

        await asyncio.gather(
            module.recorded_app({"type": "http", "node": "A"}, object(), send_a_fn),
            swap_to_b(),
            module.recorded_app({"type": "http", "node": "B"}, object(), send_b_fn),
        )
        _ = send_a, send_b

    asyncio.run(drive())

    # the lifespan handle plus one handle per request, each charged only
    # to its own node
    assert len(_FakeCoverage.instances) == 3
    contexts = [instance.contexts for instance in _FakeCoverage.instances]
    assert contexts[0] == ["__startup__"]  # the lifespan handle
    assert ["node-A"] in contexts[1:]
    assert ["node-B"] in contexts[1:]
    for instance in _FakeCoverage.instances[1:]:
        assert instance.events[-2:] == [("stop", None), ("save", None)]


def test_builder_keeps_overlapping_nodes_lines_disjoint(tmp_path: Path) -> None:
    """Each node's artifact lines are exactly the lines its own requests ran.

    Two node-labelled coverage files with disjoint line sets on the same
    tracked source produce per-node evidence that never bleeds across.
    """
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A, NODE_B], browser=[NODE_A, NODE_B])
    from coverage import CoverageData

    source = (Path.cwd() / "app" / "capabilities" / "notes" / "service.py").resolve()
    for index, (node, lines) in enumerate(((NODE_A, {165}), (NODE_B, {168}))):
        data = CoverageData(basename=str(record_dir / f".coverage.{index}"), suffix="")
        data.set_context(node)
        data.add_lines({str(source): lines})
        data.write()
    artifact, reason = e2e_map_record.build_map(
        record_dir,
        suites=["notes"],
        source_commit=COMMIT,
        identity=LOCAL_IDENTITY,
        now=NOW,
        root=Path.cwd(),
    )
    assert reason is None and artifact is not None
    line_hits = cast("dict[str, dict[str, list[int]]]", artifact["line_hits"])
    per_node = line_hits["app/capabilities/notes/service.py"]
    assert per_node[NODE_A] == [165]
    assert per_node[NODE_B] == [168]


# --- HeyDeer round 3: LIFO draining of out-of-order request finishes ----------


def _run_wrapper_script(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    """Run one real-coverage wrapper scenario in a fresh interpreter.

    coverage.py's collector stack is process-global: a real Coverage handle
    started inside the coverage-measured pytest process leaves the session's
    own tracing in an order-dependent state (measured: totals swinging
    54-96% across seeds of identical code). A subprocess isolates the
    scenario completely, so the suite's own measurement is never disturbed.
    """
    preamble = [
        "import asyncio",
        "import importlib",
        "import sys",
        "import types",
        "import warnings",
        "from pathlib import Path",
        "from coverage import Coverage, CoverageData",
        "from coverage.exceptions import CoverageWarning",
        "base = Path(sys.argv[1])",
        'toy = base / "toy"',
        "toy.mkdir(exist_ok=True)",
        '(toy / "toy_a.py").write_text("def a_lines():\\n    x = 1\\n    return x + 1\\n")',
        '(toy / "toy_b.py").write_text("def b_lines():\\n    y = 2\\n    return y + 2\\n")',
        "sys.path.insert(0, str(toy))",
    ]
    script = tmp_path / "scenario.py"
    script.write_text("\n".join(preamble) + "\n" + body, encoding="utf-8")
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        [sys.executable, str(script), str(tmp_path)],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
    )


def test_lifo_registry_saves_out_of_order_finishers_with_real_coverage(
    tmp_path: Path,
) -> None:
    """Real coverage handles: A finishing before B must not crash or lose data.

    coverage's collector stack asserts stop() on a collector that is not
    the top: with per-request handles, a request finishing out of start
    order used to crash the collector and lose its data. The registry
    defers the stop and drains strictly in reverse start order. Runs in a
    subprocess: real handles inside the measured session poison its own
    tracing (see _run_wrapper_script).
    """
    body = chr(10).join(
        [
            "from scripts import e2e_map_record_wrapper",
            "def new_handle(name):",
            "    return Coverage(source=[str(toy)], config_file=False,",
            '                     data_file=str(base / f".cov.{name}"))',
            "collectors = e2e_map_record_wrapper._RequestCollectors(new_handle)",
            'handle_a = collectors.start("node-A")',
            'importlib.import_module("toy_a").a_lines()',
            'handle_b = collectors.start("node-B")',
            'importlib.import_module("toy_b").b_lines()',
            "collectors.finish(handle_a)  # out of start order: deferred",
            "collectors.finish(handle_b)  # drains B, then A",
            'data_a = CoverageData(basename=str(base / ".cov.node-A"))',
            "data_a.read()",
            'data_b = CoverageData(basename=str(base / ".cov.node-B"))',
            "data_b.read()",
            'a_file, b_file = str(toy / "toy_a.py"), str(toy / "toy_b.py")',
            "a_contexts = data_a.contexts_by_lineno(a_file)",
            "assert {1, 2, 3} <= set(a_contexts), a_contexts",
            'assert all(cs == ["node-A"] for cs in a_contexts.values())',
            "b_contexts = data_b.contexts_by_lineno(b_file)",
            "assert {1, 2, 3} <= set(b_contexts), b_contexts",
            'assert all(cs == ["node-B"] for cs in b_contexts.values())',
            'assert all("node-B" not in cs for cs in data_a.contexts_by_lineno(b_file).values())',
            'assert all("node-A" not in cs for cs in data_b.contexts_by_lineno(a_file).values())',
            'print("LIFO-OK")',
        ]
    )
    proc = _run_wrapper_script(tmp_path, body)
    assert proc.returncode == 0, proc.stderr
    assert "LIFO-OK" in proc.stdout


def test_lifespan_shutdown_drains_a_pending_request_with_real_coverage(
    tmp_path: Path,
) -> None:
    """A request still in flight at shutdown: drained first, data saved.

    The lifespan handle started first, so LIFO requires it to stop last:
    the old order stopped it while the request collector was on top, which
    asserts inside the finally and skips both save() and drain_all(), losing
    the pending request's data. Runs in a subprocess (see
    _run_wrapper_script).
    """
    body = chr(10).join(
        [
            "import asyncio, os, types",
            'os.environ["NARRE_E2E_RECORD_DIR"] = str(base)',
            "import coverage as coverage_mod",
            "real_coverage = coverage_mod.Coverage",
            "def factory(*_args, **kwargs):",
            "    return real_coverage(source=[str(toy)], config_file=False,",
            '                          data_file=str(kwargs["data_file"]))',
            "coverage_mod.Coverage = factory",
            "started, release = asyncio.Event(), asyncio.Event()",
            "async def real_app(scope, _receive, _send):",
            '    if scope.get("type") == "http":',
            '        importlib.import_module("toy_a").a_lines()',
            "        started.set()",
            "        await release.wait()",
            "    else:",
            '        importlib.import_module("toy_b").b_lines()',
            "    return None",
            'fake_app = types.ModuleType("app.api.main")',
            "fake_app.app = real_app",
            'sys.modules["app.api.main"] = fake_app',
            "import scripts.e2e_map_record_wrapper as module",
            "async def send(_message):",
            "    return None",
            '(base / "current").write_text("node-A")',
            "async def drive():",
            "    request = asyncio.create_task(",
            '        module.recorded_app({"type": "http"}, object(), send)',
            "    )",
            "    await started.wait()",
            "    with warnings.catch_warnings():",
            '        warnings.simplefilter("ignore", CoverageWarning)',
            '        await module.recorded_app({"type": "lifespan"}, object(), send)',
            "    release.set()",
            "    await request",
            "asyncio.run(drive())  # no collector assertion escapes",
            "saved = {}",
            'for data_file in base.glob(".coverage.*"):',
            "    if not data_file.is_file():",
            "        continue",
            "    data = CoverageData(basename=str(data_file))",
            "    data.read()",
            '    for contexts in data.contexts_by_lineno(str(toy / "toy_a.py")).values():',
            "        for context in contexts:",
            "            saved.setdefault(context, []).extend(contexts)",
            'assert "node-A" in saved, saved',
            'assert any("lifespan" in f.name for f in base.glob(".coverage.*"))',
            'print("LIFESPAN-OK")',
        ]
    )
    proc = _run_wrapper_script(tmp_path, body)
    assert proc.returncode == 0, proc.stderr
    assert "LIFESPAN-OK" in proc.stdout


def test_builder_skips_non_file_coverage_entries(tmp_path: Path) -> None:
    """A directory named like a data file is not coverage data.

    A handle name built from a node id can contain path separators and
    materialize a directory tree under the record dir; reading it as
    SQLite crashes the build. Only regular files are data.
    """
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    bogus = record_dir / ".coverage.999.1.app"
    (bogus / "capabilities" / "notes").mkdir(parents=True)
    artifact, reason = _build(record_dir)
    assert reason is None and artifact is not None


def test_wrapper_handle_names_stay_flat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Node ids with slashes never become directories in the data-file name."""
    module, _coverage, _calls = _load_wrapper(tmp_path, monkeypatch)
    (tmp_path / "current").write_text(NODE_A, encoding="utf-8")

    async def send(_message: object) -> None:
        return None

    import asyncio

    asyncio.run(module.recorded_app({"type": "http"}, object(), send))
    handle = _FakeCoverage.instances[-1]
    data_file = Path(str(handle.kwargs["data_file"]))
    assert data_file.parent == tmp_path  # one flat file beside the record dir
    assert "/" not in data_file.name


# --- coverage round: every load_map refusal path and importer branch ----------


def test_load_refusals_cover_every_chain_step(tmp_path: Path) -> None:
    """Each malformed field refuses with its own reason, never a crash."""
    base = _envelope()

    def refuse(mutate) -> str | None:  # type: ignore[no-untyped-def]
        payload = json.loads(json.dumps(base))
        mutate(payload)
        result = _load(_write(tmp_path / "m.json", payload))
        assert result.map is None
        return result.reason

    def setter(*keys: str, value: object):  # type: ignore[no-untyped-def]
        def mutate(payload: dict[str, object]) -> None:
            target = payload
            for key in keys[:-1]:
                target = cast("dict[str, object]", target[key])
            target[keys[-1]] = value

        return mutate

    assert refuse(setter("built_at", value=123)) == "missing build time"
    assert refuse(setter("built_at", value="not-a-date")) == "missing build time"
    assert refuse(setter("built_at", value="2026-12-17T08:00:00")) == "missing build time"
    assert refuse(setter("built_at", value=(NOW + timedelta(days=1)).isoformat())) == (
        "built in the future"
    )
    assert refuse(setter("schema_version", value="1")) == "unknown schema version"
    assert refuse(setter("complete", value=False)) == "recording incomplete"
    assert refuse(setter("nodes", value="nope")) == "missing inventory"
    assert refuse(setter("nodes", value=[NODE_A, NODE_A])) == "duplicate nodes"
    assert refuse(setter("nodes", value=[NODE_A, "-x"])) == "injected node spelling"
    assert refuse(setter("file_hits", value=[])) == "missing hits"
    assert refuse(setter("durations", value=[])) == "missing durations"
    assert refuse(setter("identity", value={})) == "missing import stamp"
    assert refuse(setter("verified", "head_sha", value="short")) == "missing import stamp"
    assert refuse(setter("verified", "workflow_id", value=0)) == "missing import stamp"
    assert refuse(setter("verified", "workflow_id", value=True)) == "missing import stamp"
    assert refuse(setter("identity", "workflow_name", value="CI")) == "not the pilot workflow"
    assert refuse(setter("identity", "event", value="push")) == "not a dispatch run"
    assert refuse(setter("identity", "branch", value="feature")) == "not a default-branch run"
    assert refuse(setter("identity", "conclusion", value="failure")) == "run did not succeed"
    assert refuse(setter("verified", "event", value="push")) == "untrusted run identity"
    assert refuse(setter("verified", "branch", value="feature")) == "untrusted run identity"
    assert (
        refuse(setter("verified", "run_id", value=99)) == "envelope does not match content identity"
    )
    assert refuse(setter("source_commit", value="not-a-sha")) == "missing source commit"
    assert refuse(setter("file_hits", value={"/abs.py": [NODE_A]})) == "non-relative path in hits"
    assert refuse(setter("file_hits", value={SERVICE: ["ghost"]})) == "unknown node in file hits"
    assert refuse(setter("line_hits", value={SERVICE: []})) == "malformed line hits"
    assert refuse(setter("line_hits", value={"/abs.py": {}})) == "malformed line hits"
    assert (
        refuse(setter("line_hits", value={SERVICE: {"ghost": [1]}})) == "unknown node in line hits"
    )
    assert (
        refuse(setter("line_hits", value={SERVICE: {NODE_A: "1"}})) == "unknown node in line hits"
    )
    assert (
        refuse(setter("line_hits", value={SERVICE: {NODE_A: [0]}}))
        == "invalid line number in line hits"
    )
    assert refuse(setter("line_hits", value={SERVICE: {NODE_A: [True]}})) == (
        "invalid line number in line hits"
    )
    assert refuse(setter("durations", value={"ghost": 1.0})) == "unknown node in durations"
    assert refuse(setter("durations", value={NODE_A: -1.0})) == "invalid duration"
    assert refuse(setter("durations", value={NODE_A: True})) == "invalid duration"
    assert refuse(setter("durations", value={NODE_A: "1"})) == "invalid duration"
    # unreadable: a directory
    assert _load(tmp_path).map is None
    # an expected node the map does not cover
    uncovered = e2e_map.load_map(
        _write(tmp_path / "ok.json", base),
        expected_commit=COMMIT,
        expected_nodes=("app/x/test_x.py::test_x[chromium]",),
        now=NOW,
    )
    assert uncovered.reason == "map does not cover the expected nodes"


def test_changed_files_survives_an_oserror_runner() -> None:
    def runner(*_args: object, **_kwargs: object) -> object:
        raise OSError("git vanished")

    assert e2e_map.changed_files("main", runner=runner) == []  # type: ignore[arg-type]


def test_changed_files_reads_an_unprefixed_path() -> None:
    diff = "--- old/app/a.py\n+++ app/a.py\n@@ -3 +3 @@\n-x\n+y\n"
    changes = e2e_map.changed_files("main", runner=_diff_runner(diff))  # type: ignore[arg-type]
    assert changes == [FileChange(path="app/a.py", old_lines=frozenset({3}))]


def test_import_refuses_each_untrusted_metadata_shape(tmp_path: Path) -> None:
    artifact = _write(tmp_path / "a.json", _raw_artifact())
    destination = tmp_path / "cache" / "e2e-map.json"
    for metadata, reason in (
        (_metadata(workflow_path=".github/workflows/ci.yml"), "not the pilot workflow"),
        (_metadata(workflow_name="CI"), "not the pilot workflow"),
        (_metadata(conclusion="failure"), "run did not succeed"),
        (_metadata(status="queued"), "run did not succeed"),
        (_metadata(head_sha="short"), "missing head sha"),
        (_metadata(run_id=0), "incomplete run identity"),
        (_metadata(workflow_id="not-int"), "incomplete run identity"),
    ):
        assert (
            e2e_map.verify_and_import(artifact, metadata, destination=destination, now=NOW)
            == reason
        ), metadata
    # unreadable artifact (a directory), malformed artifact, mismatched stamp
    assert e2e_map.verify_and_import(tmp_path, _metadata(), destination=destination, now=NOW)
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    assert e2e_map.verify_and_import(bad, _metadata(), destination=destination, now=NOW) == (
        "malformed artifact"
    )
    shifted = _raw_artifact(head="b" * 40)
    shifted_artifact = _write(tmp_path / "shifted.json", shifted)
    assert (
        e2e_map.verify_and_import(shifted_artifact, _metadata(), destination=destination, now=NOW)
        == "stamp does not match source commit"
    )
    # identity mismatch: the artifact claims another run id
    other = _raw_artifact()
    other["identity"] = {**cast("dict[str, object]", other["identity"]), "run_id": 7}
    other_artifact = _write(tmp_path / "other.json", other)
    assert (
        e2e_map.verify_and_import(other_artifact, _metadata(), destination=destination, now=NOW)
        == "artifact identity is not the hosted run"
    )
    assert not destination.exists()


def test_main_answers_every_importer_failure_branch(tmp_path: Path) -> None:
    """Each CLI failure exits 2 without installing anything."""
    destination = tmp_path / "cache.json"

    class AlwaysFailing(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if "download" in cmd:
                return subprocess.CompletedProcess(cmd, 1, stdout="no", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="no", stderr="")

    code = e2e_map.main(
        ["import", "--run-id", "4242", "--path", str(destination)],
        gh_runner=AlwaysFailing({}, "{}"),
    )  # type: ignore[arg-type]
    assert code == 2 and not destination.exists()

    class Raising(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            raise OSError("gh vanished")

    assert (
        e2e_map.main(
            ["import", "--run-id", "4242", "--path", str(destination)], gh_runner=Raising({}, "{}")
        )
        == 2
    )  # type: ignore[arg-type]

    run: dict[str, object] = {
        "id": 4242,
        "name": PILOT_NAME,
        "path": PILOT_PATH,
        "workflow_id": 8642,
        "head_branch": "main",
        "head_sha": COMMIT,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "repository": {"full_name": REPO},
    }

    class MissingField(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if "download" in cmd:
                target = Path(cmd[cmd.index("-D") + 1])
                (target / "pilot.json").write_text("{}", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"id": 4242}), stderr="")

    assert (
        e2e_map.main(
            ["import", "--run-id", "4242", "--path", str(destination)],
            gh_runner=MissingField({}, "{}"),
        )
        == 2
    )  # type: ignore[arg-type]

    class RefusedArtifact(_FakeGh):
        def __call__(
            self, cmd: Sequence[str], **_kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.calls.append(list(cmd))
            if "download" in cmd:
                target = Path(cmd[cmd.index("-D") + 1])
                (target / "pilot.json").write_text("{}", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            payload = (
                json.dumps(run)
                if "actions/runs" in " ".join(cmd)
                else json.dumps({"default_branch": "main"})
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")

    assert (
        e2e_map.main(
            ["import", "--run-id", "4242", "--path", str(destination)],
            gh_runner=RefusedArtifact({}, "{}"),
        )
        == 2
    )  # type: ignore[arg-type]


def test_browser_fixture_records_precise_coverage_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The autouse fixture arms CDP precise coverage and appends one row."""
    import scripts.e2e_map_record as plugin

    monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(tmp_path))
    sends: list[tuple[str, object]] = []

    class _Cdp:
        def send(self, method: str, params: object = None) -> dict[str, object]:
            sends.append((method, params))
            if method == "Profiler.takePreciseCoverage":
                return {"result": [{"url": "http://testserver/x.ts", "functions": []}]}
            return {}

        def detach(self) -> None:
            sends.append(("detach", None))

    class _Context:
        def new_cdp_session(self, _page: object) -> _Cdp:
            return _Cdp()

    class _Page:
        context = _Context()

    class _Request:
        fixturenames = ["page"]  # noqa: RUF012 - read-only test carrier
        node = type("N", (), {"nodeid": NODE_A})()

        def getfixturevalue(self, name: str) -> object:
            assert name == "page"
            return _Page()

    # the fixture body itself, without pytest's fixture machinery
    # the fixture body itself, without pytest's fixture machinery
    fixture_body = cast(
        "Callable[[object], Iterator[object]]",
        getattr(plugin._record_browser_coverage, "__wrapped__"),  # noqa: B009  # pyright: ignore[reportPrivateUsage]
        # (the private hook is the behavior under test)
    )
    gen = fixture_body(_Request())

    next(gen)
    with contextlib.suppress(StopIteration):
        next(gen)
    methods = [method for method, _params in sends]
    assert methods[0] == "Profiler.enable"
    assert "Profiler.startPreciseCoverage" in methods
    assert methods[-2:] == ["Profiler.stopPreciseCoverage", "detach"]
    rows = (tmp_path / "browser.jsonl").read_text(encoding="utf-8").splitlines()
    recorded = json.loads(rows[0])
    assert recorded["nodeid"] == NODE_A and recorded["scripts"]


def test_browser_fixture_swallows_a_broken_cdp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recorder failure is never a red test; no row is written."""
    import scripts.e2e_map_record as plugin

    monkeypatch.setenv(e2e_map_record.RECORD_ENV, str(tmp_path))

    class _BrokenCdp:
        def send(self, method: str, params: object = None) -> dict[str, object]:
            if method == "Profiler.takePreciseCoverage":
                raise RuntimeError("cdp died")
            return {}

        def detach(self) -> None:
            return None

    class _Request:
        fixturenames = ["page"]  # noqa: RUF012 - read-only test carrier
        node = type("N", (), {"nodeid": NODE_A})()

        def getfixturevalue(self, name: str) -> object:
            def new_cdp_session(_self: object, _p: object) -> _BrokenCdp:
                return _BrokenCdp()

            context = type("C", (), {"new_cdp_session": new_cdp_session})()
            return type("P", (), {"context": context})()

    # the fixture body itself, without pytest's fixture machinery (the
    # private hook is the behavior under test)
    fixture_body = cast(
        "Callable[[object], Iterator[object]]",
        getattr(plugin._record_browser_coverage, "__wrapped__"),  # noqa: B009  # pyright: ignore[reportPrivateUsage]
    )
    gen = fixture_body(_Request())

    next(gen)
    with contextlib.suppress(StopIteration):
        next(gen)  # no exception escapes
    assert not (tmp_path / "browser.jsonl").exists()


def test_drain_all_stops_every_pending_handle_from_the_tail() -> None:
    """Shutdown flushes what remains, strictly in reverse start order."""
    from scripts import e2e_map_record_wrapper

    _FakeCoverage.instances = []
    collectors = e2e_map_record_wrapper._RequestCollectors(  # pyright: ignore[reportPrivateUsage]
        lambda _node: _FakeCoverage()
    )
    first = collectors.start("node-A")
    second = collectors.start("node-B")
    collectors.drain_all()
    assert second.events[-2:] == [("stop", None), ("save", None)]  # type: ignore[attr-defined]
    assert first.events[-2:] == [("stop", None), ("save", None)]  # type: ignore[attr-defined]


def test_same_marker_overlaps_drain_by_handle_identity(
    tmp_path: Path,
) -> None:
    """Two overlapping requests sharing a node marker both drain at shutdown.

    Completion keyed by node label let the first finish pop the NEWEST
    handle (a running request), discard the label, and leave the older
    handle on the collector stack - the lifespan stop then asserted.
    Keyed by handle identity, each request drains only itself. Runs in a
    subprocess (see _run_wrapper_script).
    """
    body = chr(10).join(
        [
            "import asyncio, os, types",
            'os.environ["NARRE_E2E_RECORD_DIR"] = str(base)',
            "import coverage as coverage_mod",
            "real_coverage = coverage_mod.Coverage",
            "def factory(*_args, **kwargs):",
            "    return real_coverage(source=[str(toy)], config_file=False,",
            '                          data_file=str(kwargs["data_file"]))',
            "coverage_mod.Coverage = factory",
            "registered = [asyncio.Event(), asyncio.Event()]",
            "release = [asyncio.Event(), asyncio.Event()]",
            'counter = {"n": 0}',
            "async def real_app(scope, _receive, _send):",
            '    if scope.get("type") == "http":',
            '        index = counter["n"]; counter["n"] += 1',
            '        importlib.import_module("toy_a").a_lines()',
            "        registered[index].set()",
            "        await release[index].wait()",
            "    return None",
            'fake_app = types.ModuleType("app.api.main")',
            "fake_app.app = real_app",
            'sys.modules["app.api.main"] = fake_app',
            "import scripts.e2e_map_record_wrapper as module",
            "async def send(_message):",
            "    return None",
            '(base / "current").write_text("node-A")',
            "async def drive():",
            "    first = asyncio.create_task(",
            '        module.recorded_app({"type": "http"}, object(), send)',
            "    )",
            "    await registered[0].wait()",
            "    second = asyncio.create_task(",
            '        module.recorded_app({"type": "http"}, object(), send)',
            "    )",
            "    await registered[1].wait()",
            "    with warnings.catch_warnings():",
            '        warnings.simplefilter("ignore", CoverageWarning)',
            '        await module.recorded_app({"type": "lifespan"}, object(), send)',
            "    release[0].set()",
            "    release[1].set()",
            "    await asyncio.gather(first, second)",
            "asyncio.run(drive())  # no collector assertion escapes",
            "saved = 0",
            'for data_file in base.glob(".coverage.*"):',
            "    if not data_file.is_file():",
            "        continue",
            "    data = CoverageData(basename=str(data_file))",
            "    data.read()",
            '    for contexts in data.contexts_by_lineno(str(toy / "toy_a.py")).values():',
            '        if "node-A" in contexts:',
            "            saved += 1",
            "            break",
            "assert saved >= 2, saved",
            'print("SAME-MARKER-OK")',
        ]
    )
    proc = _run_wrapper_script(tmp_path, body)
    assert proc.returncode == 0, proc.stderr
    assert "SAME-MARKER-OK" in proc.stdout


def test_cross_node_overlap_is_recorded_same_node_is_not(tmp_path: Path) -> None:
    """Only DIFFERENT node labels make attribution ambiguous.

    coverage.py's tracer is process-global: while two requests are active,
    a line of one can be charged to the other's context. Same-node overlap
    is harmless (same context); cross-node overlap must be recorded so the
    builder refuses to publish.
    """
    from scripts import e2e_map_record_wrapper

    _FakeCoverage.instances = []
    overlaps: list[tuple[str, str]] = []
    collectors = e2e_map_record_wrapper._RequestCollectors(  # pyright: ignore[reportPrivateUsage]
        lambda _node: _FakeCoverage(),
        on_overlap=lambda first, second: overlaps.append((first, second)),
    )
    first = collectors.start("node-A")
    second = collectors.start("node-B")  # different node while A is active
    collectors.finish(second)
    collectors.finish(first)
    assert overlaps and set(overlaps[0]) == {"node-A", "node-B"}

    overlaps.clear()
    left = collectors.start("node-A")
    right = collectors.start("node-A")  # same node: same context, no ambiguity
    collectors.finish(right)
    collectors.finish(left)
    assert overlaps == []


def test_builder_refuses_a_recording_with_a_cross_node_overlap(tmp_path: Path) -> None:
    record_dir = tmp_path / "rec"
    record_dir.mkdir()
    _seed_record(record_dir, nodes=[NODE_A], browser=[NODE_A])
    _seed_api_coverage(record_dir, Path.cwd(), [NODE_A])
    (record_dir / "overlap.jsonl").write_text(
        json.dumps({"first": NODE_A, "second": NODE_B}) + "\n", encoding="utf-8"
    )
    artifact, reason = _build(record_dir)
    assert artifact is None
    assert reason and "overlap" in reason


def test_recorded_app_writes_the_overlap_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two overlapping requests with different markers record the overlap."""
    import asyncio
    import importlib
    import types

    _FakeCoverage.instances = []
    monkeypatch.setenv("NARRE_E2E_RECORD_DIR", str(tmp_path))
    fake_coverage = types.ModuleType("coverage")
    fake_coverage.Coverage = _FakeCoverage  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "coverage", fake_coverage)

    started = asyncio.Event()
    release = asyncio.Event()

    async def real_app(scope: Mapping[str, object], _receive: object, _send: object) -> object:
        if scope.get("type") == "http":
            started.set()
            await release.wait()
        return None

    fake_app = types.ModuleType("app.api.main")
    fake_app.app = real_app  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.api.main", fake_app)

    if "scripts.e2e_map_record_wrapper" in sys.modules:
        del sys.modules["scripts.e2e_map_record_wrapper"]
    module = importlib.import_module("scripts.e2e_map_record_wrapper")
    monkeypatch.delitem(sys.modules, "scripts.e2e_map_record_wrapper", raising=False)

    async def send(_message: object) -> None:
        return None

    async def drive() -> None:
        (tmp_path / "current").write_text("node-A", encoding="utf-8")
        first = asyncio.create_task(module.recorded_app({"type": "http"}, object(), send))
        await started.wait()
        (tmp_path / "current").write_text("node-B", encoding="utf-8")
        second = asyncio.create_task(module.recorded_app({"type": "http"}, object(), send))
        await asyncio.sleep(0)  # let B start while A is still active
        release.set()
        await asyncio.gather(first, second)

    asyncio.run(drive())
    marker = (tmp_path / "overlap.jsonl").read_text(encoding="utf-8").splitlines()
    recorded = json.loads(marker[0])
    assert {recorded["first"], recorded["second"]} == {"node-A", "node-B"}
