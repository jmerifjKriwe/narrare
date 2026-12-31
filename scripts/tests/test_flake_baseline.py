"""Tests for the flake-baseline scanner, comparison and baseline format.

Synthetic trees live under pytest's tmp_path so no real repository file is
ever touched; the committed baseline is only read and checked for determinism.
"""

from __future__ import annotations

import json
import subprocess
import tomllib
from typing import TYPE_CHECKING

import pytest

from scripts import flake_baseline
from scripts.flake_baseline import (
    EXPR,
    EntryKey,
    compare_counts,
    parse_baseline,
    render_baseline,
    scan_tree,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _key(file: str, kind: str, value: str) -> EntryKey:
    return (file, kind, value)


# --- rooted set ---------------------------------------------------------------


def test_rooted_set_follows_pytest_and_vitest_conventions(tmp_path: Path) -> None:
    included = [
        "app/capabilities/writing/e2e/helpers.py",
        "app/capabilities/writing/tests/conftest.py",
        "app/kernel/db/tests/test_migrations.py",
        "app/api/test_main.py",
        "e2e/shell/helpers.py",
        "scripts/tests/test_other.py",
        "app/capabilities/setup/web/Wizard.test.tsx",
        "app/capabilities/setup/web/Wizard.test.mts",
        "app/capabilities/setup/web/Wizard.test.mjs",
        "app/capabilities/setup/web/Wizard.test.cts",
        "app/capabilities/setup/web/Wizard.test.cjs",
        "app/capabilities/setup/web/Wizard.spec.mtsx",
        "web/components/Widget.test.tsx",
        "web/components/Widget.spec.cjsx",
        "web/ui/helper.spec.ts",
        "video/src/camera.test.ts",
        "video/src/camera.test.mjs",
    ]
    excluded = [
        "app/kernel/testing/stack.py",
        "app/capabilities/writing/service.py",
        "app/capabilities/setup/web/Wizard.tsx",
        "scripts/flake_baseline.py",
        "docs/notes.md",
    ]
    for rel in [*included, *excluded]:
        _write(tmp_path, rel, "")

    assert flake_baseline.discover_sources(tmp_path) == sorted(included)


# --- Python scanner -----------------------------------------------------------


def test_literal_detection_counts_wait_sleep_and_timeout_markers(tmp_path: Path) -> None:
    rel = "app/capabilities/writing/e2e/test_x_e2e.py"
    _write(
        tmp_path,
        rel,
        """
import asyncio
import time

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]


async def test_a(page):
    page.wait_for_timeout(300)
    page.wait_for_timeout(300)
    time.sleep(0.1)
    await asyncio.sleep(0.01)
    await asyncio.sleep(0)


@pytest.mark.timeout(60)
def test_b():
    pass
""",
    )
    # Non-test files and non-rooted paths are not scanned.
    _write(tmp_path, "app/capabilities/writing/service.py", "time.sleep(5)\n")
    _write(
        tmp_path,
        "app/capabilities/writing/web/Component.tsx",
        "configure({ asyncUtilTimeout: 5000 });\n",
    )

    assert scan_tree(tmp_path) == {
        _key(rel, "wait_for_timeout", "300"): 2,
        _key(rel, "time.sleep", "0.1"): 1,
        _key(rel, "asyncio.sleep", "0.01"): 1,
        _key(rel, "asyncio.sleep", "0"): 1,
        _key(rel, "pytest.mark.timeout", "240"): 1,
        _key(rel, "pytest.mark.timeout", "60"): 1,
    }


def test_variable_arguments_land_in_the_expr_bucket(tmp_path: Path) -> None:
    py_rel = "app/kernel/tests/test_expr.py"
    _write(
        tmp_path,
        py_rel,
        """
import asyncio
import time

import pytest

pytestmark = pytest.mark.timeout(TIMEOUT_S)


async def test_a(page, timeout):
    page.wait_for_timeout(timeout)
    time.sleep(DELAY)
    await asyncio.sleep(self.delay)
""",
    )
    ts_rel = "app/capabilities/setup/web/Wizard.test.tsx"
    _write(
        tmp_path,
        ts_rel,
        """
configure({ asyncUtilTimeout: LIMIT });
vi.setConfig({ testTimeout: TIMEOUT });
""",
    )

    assert scan_tree(tmp_path) == {
        _key(py_rel, "wait_for_timeout", EXPR): 1,
        _key(py_rel, "time.sleep", EXPR): 1,
        _key(py_rel, "asyncio.sleep", EXPR): 1,
        _key(py_rel, "pytest.mark.timeout", EXPR): 1,
        _key(ts_rel, "asyncUtilTimeout", EXPR): 1,
        _key(ts_rel, "testTimeout", EXPR): 1,
    }


def test_import_aliases_and_getattr_forms_are_resolved(tmp_path: Path) -> None:
    rel = "app/api/test_aliases.py"
    _write(
        tmp_path,
        rel,
        """
import asyncio as aio
import time as t

import pytest

from asyncio import sleep
from asyncio import sleep as nap
from time import sleep as pause

pytestmark = pytest.mark.timeout(TIMEOUT_S)


async def test_a(page, other):
    await sleep(POLL_INTERVAL_S)
    await nap(0.3)
    pause(0.2)
    await aio.sleep(0.4)
    t.sleep(0.1)
    getattr(page, "wait_for_timeout")(250)
    getattr(aio, "sleep")(0.6)
    getattr(other, "sleep")(5)  # residual: not a time/asyncio module alias
""",
    )
    star_rel = "app/api/test_star.py"
    _write(tmp_path, star_rel, "from time import *\n\nsleep(0.5)\n")

    assert scan_tree(tmp_path) == {
        _key(rel, "asyncio.sleep", EXPR): 1,
        _key(rel, "asyncio.sleep", "0.3"): 1,
        _key(rel, "time.sleep", "0.2"): 1,
        _key(rel, "asyncio.sleep", "0.4"): 1,
        _key(rel, "time.sleep", "0.1"): 1,
        _key(rel, "wait_for_timeout", "250"): 1,
        _key(rel, "asyncio.sleep", "0.6"): 1,
        _key(rel, "pytest.mark.timeout", EXPR): 1,
        _key(star_rel, "time.sleep", "0.5"): 1,
    }


def test_pytest_marker_aliases_are_resolved(tmp_path: Path) -> None:
    rel = "app/x/tests/test_pytest_aliases.py"
    _write(
        tmp_path,
        rel,
        """
import pytest as pt
from pytest import mark
from pytest import mark as m

pytestmark = mark.timeout(30)


@pt.mark.timeout(90)
def test_a():
    pass


@m.timeout(15)
def test_b():
    pass


def test_c():
    assert mark.timeout(45) is not None
""",
    )
    star_rel = "app/x/tests/test_pytest_star.py"
    _write(tmp_path, star_rel, "from pytest import *\n\npytestmark = mark.timeout(20)\n")

    assert scan_tree(tmp_path) == {
        _key(rel, "pytest.mark.timeout", "30"): 1,
        _key(rel, "pytest.mark.timeout", "90"): 1,
        _key(rel, "pytest.mark.timeout", "15"): 1,
        _key(rel, "pytest.mark.timeout", "45"): 1,
        _key(star_rel, "pytest.mark.timeout", "20"): 1,
    }


def test_keyword_waits_record_the_actual_value(tmp_path: Path) -> None:
    rel = "app/x/tests/test_keywords.py"
    _write(
        tmp_path,
        rel,
        """
import asyncio
import time


async def test_a(page, DELAY):
    await asyncio.sleep(delay=99)
    time.sleep(secs=0.5)
    page.wait_for_timeout(timeout=9000)
    getattr(page, "wait_for_timeout")(timeout=8000)
    await asyncio.sleep(delay=DELAY)
""",
    )

    assert scan_tree(tmp_path) == {
        _key(rel, "asyncio.sleep", "99"): 1,
        _key(rel, "time.sleep", "0.5"): 1,
        _key(rel, "wait_for_timeout", "9000"): 1,
        _key(rel, "wait_for_timeout", "8000"): 1,
        _key(rel, "asyncio.sleep", EXPR): 1,
    }


# --- frontend scanner ---------------------------------------------------------


def test_frontend_configure_and_test_timeout_values(tmp_path: Path) -> None:
    rel = "app/capabilities/setup/web/Wizard.test.tsx"
    _write(
        tmp_path,
        rel,
        """
import { configure } from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
configure({ asyncUtilTimeout: 15_000 });
vi.setConfig({ testTimeout: 25_000, hookTimeout: 20000 });
// configure({ asyncUtilTimeout: 9999 });
/* vi.setConfig({ testTimeout: 99_999 }); */
""",
    )
    web_rel = "web/components/Widget.test.tsx"
    _write(
        tmp_path,
        web_rel,
        """
configure({ asyncUtilTimeout: 4000 });
""",
    )

    assert scan_tree(tmp_path) == {
        _key(rel, "asyncUtilTimeout", "5000"): 1,
        _key(rel, "asyncUtilTimeout", "15000"): 1,
        _key(rel, "testTimeout", "25000"): 1,
        _key(web_rel, "asyncUtilTimeout", "4000"): 1,
    }


def test_frontend_nested_objects_and_quoted_properties(tmp_path: Path) -> None:
    rel = "app/capabilities/setup/web/Nested.test.tsx"
    _write(
        tmp_path,
        rel,
        """
configure({ asyncUtilTimeout: 10000, other: { asyncUtilTimeout: 9999 } });
configure({ "asyncUtilTimeout": 7000, label: "}", nested: { testTimeout: 123 } });
vi.setConfig({ testTimeout: 25000, hookTimeout: 20000, other: { testTimeout: 111 } });
vi.setConfig({ 'testTimeout': 30000 });
""",
    )

    assert scan_tree(tmp_path) == {
        _key(rel, "asyncUtilTimeout", "10000"): 1,
        _key(rel, "asyncUtilTimeout", "7000"): 1,
        _key(rel, "testTimeout", "25000"): 1,
        _key(rel, "testTimeout", "30000"): 1,
    }


def test_frontend_string_contents_are_not_counted(tmp_path: Path) -> None:
    rel = "app/capabilities/setup/web/Strings.test.tsx"
    _write(
        tmp_path,
        rel,
        """
const example = "configure({ asyncUtilTimeout: 5000 })";
const other = 'vi.setConfig({ testTimeout: 25000 })';
const template = `configure({ asyncUtilTimeout: 7000 })`;
const real = configure({ label: "configure({ asyncUtilTimeout: 9999 })", asyncUtilTimeout: 12000 });
// configure({ asyncUtilTimeout: 8888 });
/* vi.setConfig({ testTimeout: 33333 }); */
""",
    )

    assert scan_tree(tmp_path) == {
        _key(rel, "asyncUtilTimeout", "12000"): 1,
    }


# --- comparison ---------------------------------------------------------------


def test_unchanged_counts_pass() -> None:
    counts = {_key("app/x/tests/test_a.py", "wait_for_timeout", "300"): 1}
    result = compare_counts(counts, dict(counts))
    assert result.ok
    assert result.violations == ()
    assert result.decreases == ()


def test_increase_fails() -> None:
    key = _key("app/x/tests/test_a.py", "wait_for_timeout", "300")
    result = compare_counts({key: 1}, {key: 2})
    assert not result.ok
    assert len(result.violations) == 1
    assert result.violations[0].startswith("INCREASED")
    assert "1 -> 2" in result.violations[0]


def test_new_tuple_fails() -> None:
    key = _key("app/x/tests/test_a.py", "time.sleep", "0.5")
    result = compare_counts({}, {key: 1})
    assert not result.ok
    assert len(result.violations) == 1
    assert result.violations[0].startswith("NEW")


def test_decrease_passes_as_information() -> None:
    key = _key("app/x/tests/test_a.py", "time.sleep", "0.5")
    result = compare_counts({key: 2}, {key: 1})
    assert result.ok
    assert result.violations == ()
    assert len(result.decreases) == 1
    assert result.decreases[0].startswith("DECREASED")


def test_removed_tuple_passes_as_information() -> None:
    key = _key("app/x/tests/test_a.py", "time.sleep", "0.5")
    result = compare_counts({key: 1}, {})
    assert result.ok
    assert result.violations == ()
    assert len(result.decreases) == 1
    assert result.decreases[0].startswith("REMOVED")


def test_value_change_is_a_decrease_plus_a_new_entry_and_fails() -> None:
    file = "app/x/tests/test_a.py"
    old = _key(file, "wait_for_timeout", "300")
    new = _key(file, "wait_for_timeout", "500")
    result = compare_counts({old: 1}, {new: 1})
    assert not result.ok
    assert len(result.violations) == 1
    assert "NEW" in result.violations[0]
    assert "500" in result.violations[0]
    assert len(result.decreases) == 1
    assert "REMOVED" in result.decreases[0]
    assert "300" in result.decreases[0]


# --- central defaults ---------------------------------------------------------


def test_pytest_default_timeout_pins_are_unchanged() -> None:
    config = tomllib.loads(
        (flake_baseline.REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    ini_options = config["tool"]["pytest"]["ini_options"]
    assert ini_options["timeout"] == 30
    assert ini_options["timeout_method"] == "thread"


# --- baseline format ----------------------------------------------------------


def test_render_baseline_is_sorted_and_deterministic() -> None:
    counts: flake_baseline.Counts = {
        _key("z/tests/test_z.py", "time.sleep", "1"): 1,
        _key("a/tests/test_a.py", "wait_for_timeout", "500"): 2,
        _key("a/tests/test_a.py", "wait_for_timeout", "100"): 1,
    }
    text = render_baseline(counts)
    assert text == render_baseline(counts)
    assert text.endswith("\n")

    payload = json.loads(text)
    assert payload["version"] == flake_baseline.BASELINE_VERSION
    entries = payload["entries"]
    assert [entry["file"] for entry in entries] == [
        "a/tests/test_a.py",
        "a/tests/test_a.py",
        "z/tests/test_z.py",
    ]
    assert [entry["value"] for entry in entries] == ["100", "500", "1"]
    assert entries[0] == {
        "file": "a/tests/test_a.py",
        "kind": "wait_for_timeout",
        "value": "100",
        "count": 1,
    }


def test_baseline_round_trip_is_stable() -> None:
    counts: flake_baseline.Counts = {
        _key("app/x/tests/test_a.py", "pytest.mark.timeout", "60"): 1,
        _key("web/components/Widget.test.tsx", "asyncUtilTimeout", "5000"): 2,
    }
    text = render_baseline(counts)
    assert parse_baseline(text) == counts
    assert render_baseline(parse_baseline(text)) == text


def test_committed_baseline_parses_and_is_canonically_sorted() -> None:
    text = flake_baseline.BASELINE_PATH.read_text(encoding="utf-8")
    counts = parse_baseline(text)
    assert text == render_baseline(counts)


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        json.dumps({"version": 999, "entries": []}),
        json.dumps({"version": 1, "entries": "nope"}),
        json.dumps({"version": 1, "entries": [{"file": "a", "kind": "b", "value": "c"}]}),
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {"file": "a", "kind": "b", "value": "c", "count": 1},
                    {"file": "a", "kind": "b", "value": "c", "count": 1},
                ],
            }
        ),
    ],
)
def test_parse_baseline_rejects_malformed_documents(text: str) -> None:
    with pytest.raises(flake_baseline.BaselineError):
        parse_baseline(text)


# --- write / check integration on synthetic trees -----------------------------


def test_write_then_check_passes_and_reports_decreases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rel = "app/x/tests/test_a.py"
    baseline = tmp_path / "flake_baseline.json"
    _write(
        tmp_path,
        rel,
        "import time\n\ntime.sleep(0.1)\ntime.sleep(0.1)\ntime.sleep(0.2)\n",
    )
    assert flake_baseline.write_baseline(tmp_path, baseline) == 0
    base = flake_baseline.load_baseline(baseline)
    assert flake_baseline.check_baseline(tmp_path, baseline, base_baseline=base) == 0
    capsys.readouterr()

    # Pay waits down: still green, count decrease and removal reported as info.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline, base_baseline=base) == 0
    output = capsys.readouterr()
    assert "DECREASED" in output.out
    assert "REMOVED" in output.out
    assert output.err == ""


def test_check_fails_on_new_or_increased_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rel = "app/x/tests/test_a.py"
    baseline = tmp_path / "flake_baseline.json"
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\n")
    assert flake_baseline.write_baseline(tmp_path, baseline) == 0
    base = flake_baseline.load_baseline(baseline)
    capsys.readouterr()

    # A new tuple fails.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline, base_baseline=base) == 1
    output = capsys.readouterr()
    assert "NEW" in output.err
    assert "0.2" in output.err

    # An increased count fails.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\ntime.sleep(0.1)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline, base_baseline=base) == 1
    output = capsys.readouterr()
    assert "INCREASED" in output.err
    assert "1 -> 2" in output.err


def test_check_fails_when_baseline_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert flake_baseline.check_baseline(tmp_path, tmp_path / "missing.json") == 1
    assert "unreadable" in capsys.readouterr().err


# --- trusted base-ref comparison in temporary git repositories ----------------


TEST_REL = "app/x/tests/test_a.py"
BASE_REL = "scripts/flake_baseline.json"


def _git(root: Path, *args: str) -> str:
    completed = subprocess.run(  # noqa: S603  # nosec B603 - fixed argv, no shell
        ["git", *args],  # noqa: S607  # git from PATH
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def _init_git_repo(root: Path, files: dict[str, str]) -> str:
    _git(root, "init", "--quiet")
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "commit.gpgsign", "false")
    for rel, text in files.items():
        _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "-m", "base")
    return _git(root, "rev-parse", "HEAD").strip()


def _commit_git_files(root: Path, files: dict[str, str], message: str = "change") -> str:
    for rel, text in files.items():
        _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "-m", message)
    return _git(root, "rev-parse", "HEAD").strip()


def test_new_work_with_raised_pr_baseline_fails_against_base_ref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    raised = {**base_counts, _key(TEST_REL, "time.sleep", "0.2"): 1}
    _commit_git_files(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n",
            BASE_REL: render_baseline(raised),
        },
    )
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 1
    err = capsys.readouterr().err
    assert "scan-vs-trusted-base" in err
    assert "worktree-baseline-vs-trusted-base" in err
    assert "time.sleep=0.2" in err


def test_prefilled_future_baseline_entry_fails_against_base_ref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    prefilled = {**base_counts, _key(TEST_REL, "time.sleep", "1.5"): 1}
    _commit_git_files(tmp_path, {BASE_REL: render_baseline(prefilled)})
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 1
    err = capsys.readouterr().err
    assert "worktree-baseline-vs-trusted-base" in err
    assert "time.sleep=1.5" in err
    assert "scan-vs-trusted-base" not in err


def test_pure_decrease_and_removal_against_base_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {
        _key(TEST_REL, "time.sleep", "0.1"): 2,
        _key(TEST_REL, "time.sleep", "0.2"): 1,
    }
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.1)\ntime.sleep(0.2)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    reduced = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _commit_git_files(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(reduced),
        },
    )
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 0
    captured = capsys.readouterr()
    assert "DECREASED" in captured.out
    assert "REMOVED" in captured.out
    assert captured.err == ""


def test_scan_violation_without_baseline_change_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    _commit_git_files(tmp_path, {TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.3)\n"})
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 1
    err = capsys.readouterr().err
    assert "worktree-baseline-vs-scan" in err
    assert "scan-vs-trusted-base" in err
    assert "time.sleep=0.3" in err
    assert "worktree-baseline-vs-trusted-base" not in err


def test_cli_remote_ref_and_explicit_base_ref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    base_sha = _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    _commit_git_files(
        tmp_path,
        {
            TEST_REL: "import time\n\n",
            BASE_REL: render_baseline({}),
        },
    )
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", base_sha)
    _git(tmp_path, "branch", "-D", "main")
    baseline = tmp_path / BASE_REL

    # No local main: origin/main is the resolvable remote candidate.
    assert flake_baseline.main([], root=tmp_path, path=baseline, env={}) == 0
    captured = capsys.readouterr()
    assert "REMOVED" in captured.out
    assert captured.err == ""

    # Explicit --base-ref works by commit sha, including in CI.
    assert (
        flake_baseline.main(
            ["--base-ref", base_sha],
            root=tmp_path,
            path=baseline,
            env={"CI": "true"},
        )
        == 0
    )

    # GITHUB_BASE_REF maps to origin/<ref> in CI.
    _git(tmp_path, "update-ref", "refs/remotes/origin/release", base_sha)
    _git(tmp_path, "update-ref", "-d", "refs/remotes/origin/main")
    assert (
        flake_baseline.main(
            [],
            root=tmp_path,
            path=baseline,
            env={"CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_BASE_REF": "release"},
        )
        == 0
    )

    # An explicit broken ref fails with a clear message.
    assert (
        flake_baseline.main(["--base-ref", "does-not-exist"], root=tmp_path, path=baseline, env={})
        == 1
    )
    assert "does not resolve" in capsys.readouterr().err


def test_base_ref_candidates_order() -> None:
    sha = "a" * 40
    assert flake_baseline.base_ref_candidates(
        {"GITHUB_BASE_REF": "main", "GITHUB_BASE_SHA": sha}
    ) == ["origin/main", "main", sha, "narrare/main"]
    assert flake_baseline.base_ref_candidates({}) == ["origin/main", "narrare/main", "main"]
    assert flake_baseline.base_ref_candidates(
        {"GITHUB_BASE_REF": "-evil", "GITHUB_BASE_SHA": "abc123"}
    ) == ["origin/main", "narrare/main", "main"]


def test_unchanged_baseline_matches_scan_and_trusted_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(counts),
        },
    )
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    # Local auto-resolution also finds the local main branch.
    assert flake_baseline.main([], root=tmp_path, path=baseline, env={}) == 0


def test_ci_without_resolvable_base_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _write(tmp_path, TEST_REL, "import time\n\ntime.sleep(0.1)\n")
    baseline = tmp_path / BASE_REL
    _write(tmp_path, BASE_REL, render_baseline(counts))

    assert flake_baseline.check_baseline(tmp_path, baseline, env={"CI": "true"}) == 1
    assert "failing closed" in capsys.readouterr().err

    # GITHUB_ACTIONS alone is enough to fail closed.
    assert flake_baseline.check_baseline(tmp_path, baseline, env={"GITHUB_ACTIONS": "true"}) == 1
    assert "failing closed" in capsys.readouterr().err

    # Locally without a git ref the check warns and still checks the worktree baseline.
    assert flake_baseline.check_baseline(tmp_path, baseline, env={}) == 0
    assert "warning: cannot resolve a trusted base ref" in capsys.readouterr().err


def test_unusable_base_baseline_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "missing-base-file"
    root.mkdir()
    _init_git_repo(root, {TEST_REL: "import time\n\n"})
    _git(root, "checkout", "--quiet", "-b", "feature")
    counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _commit_git_files(
        root,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(counts),
        },
    )
    baseline = root / BASE_REL
    assert flake_baseline.check_baseline(root, baseline, base_ref="main", env={}) == 1
    assert "trusted base baseline unavailable" in capsys.readouterr().err

    malformed = tmp_path / "malformed-base"
    malformed.mkdir()
    _init_git_repo(malformed, {TEST_REL: "import time\n\n", BASE_REL: "not json"})
    _git(malformed, "checkout", "--quiet", "-b", "feature")
    _commit_git_files(
        malformed,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(counts),
        },
    )
    assert flake_baseline.check_baseline(malformed, baseline, base_ref="main", env={}) == 1
    err = capsys.readouterr().err
    assert "is invalid" in err


def test_write_still_regenerates_but_warns_above_trusted_base_and_check_blocks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    _commit_git_files(tmp_path, {TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n"})
    baseline = tmp_path / BASE_REL

    assert flake_baseline.main(["--write"], root=tmp_path, path=baseline, env={}) == 0
    captured = capsys.readouterr()
    assert "wrote" in captured.out
    assert "exceeds trusted base" in captured.err
    assert "time.sleep=0.2" in captured.err
    assert _key(TEST_REL, "time.sleep", "0.2") in flake_baseline.load_baseline(baseline)

    # Writing regenerated the file, but check mode against the base still blocks it.
    assert flake_baseline.main([], root=tmp_path, path=baseline, env={}) == 1
    assert "scan-vs-trusted-base" in capsys.readouterr().err


def test_github_base_sha_is_resolved_as_the_trusted_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    base_sha = _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    raised = {**base_counts, _key(TEST_REL, "time.sleep", "0.2"): 1}
    _commit_git_files(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n",
            BASE_REL: render_baseline(raised),
        },
    )
    # Remove the only branch ref so resolution can only succeed via the sha.
    _git(tmp_path, "branch", "-D", "main")
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, env={"GITHUB_BASE_SHA": base_sha}) == 1
    err = capsys.readouterr().err
    assert "scan-vs-trusted-base" in err
    assert base_sha[:12] in err


def test_explicit_base_ref_takes_precedence_over_github_base_ref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    base_sha = _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(old_counts),
        },
    )
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", base_sha)
    _git(tmp_path, "checkout", "--quiet", "-b", "newer")
    newer_counts = {**old_counts, _key(TEST_REL, "time.sleep", "0.2"): 1}
    _commit_git_files(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n",
            BASE_REL: render_baseline(newer_counts),
        },
    )
    baseline = tmp_path / BASE_REL

    # GITHUB_BASE_REF points at the older origin/main, so the newer wait fails.
    assert flake_baseline.check_baseline(tmp_path, baseline, env={"GITHUB_BASE_REF": "main"}) == 1
    assert "scan-vs-trusted-base" in capsys.readouterr().err

    # An explicit --base-ref overrides the environment hint.
    assert (
        flake_baseline.main(
            ["--base-ref", "newer"],
            root=tmp_path,
            path=baseline,
            env={"GITHUB_BASE_REF": "main"},
        )
        == 0
    )
    assert capsys.readouterr().err == ""


def test_shrunk_worktree_baseline_with_remaining_wait_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 2}
    _init_git_repo(
        tmp_path,
        {
            TEST_REL: "import time\n\ntime.sleep(0.1)\ntime.sleep(0.1)\n",
            BASE_REL: render_baseline(base_counts),
        },
    )
    _git(tmp_path, "checkout", "--quiet", "-b", "feature")
    _commit_git_files(
        tmp_path,
        {BASE_REL: render_baseline({_key(TEST_REL, "time.sleep", "0.1"): 1})},
    )
    baseline = tmp_path / BASE_REL

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref="main", env={}) == 1
    err = capsys.readouterr().err
    assert "worktree-baseline-vs-scan" in err
    assert "INCREASED" in err
    assert "scan-vs-trusted-base" not in err
    assert "worktree-baseline-vs-trusted-base" not in err


def test_empty_base_ref_is_rejected(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _write(tmp_path, TEST_REL, "import time\n\ntime.sleep(0.1)\n")
    baseline = tmp_path / BASE_REL
    _write(tmp_path, BASE_REL, render_baseline(counts))

    with pytest.raises(flake_baseline.BaseRefError, match="must not be empty"):
        flake_baseline.resolve_base_baseline(tmp_path, base_ref="", env={})

    assert flake_baseline.main(["--base-ref", ""], root=tmp_path, path=baseline, env={}) == 1
    assert "must not be empty" in capsys.readouterr().err


# --- S8705: CLI/env values are validated before any git subprocess ------------


@pytest.mark.parametrize(
    "bad_ref",
    [
        "-evil",
        "--upload-pack=evil",
        "main;rm -rf /",
        "main extra",
        "main\n",
        "../evil",
        "main@{0}",
    ],
)
def test_malicious_explicit_base_ref_is_rejected_before_git(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    bad_ref: str,
) -> None:
    calls: list[list[str]] = []

    def record_git(root: Path, args: Sequence[str]) -> None:
        calls.append(list(args))

    monkeypatch.setattr(flake_baseline, "_git_command", record_git)
    counts: flake_baseline.Counts = {_key(TEST_REL, "time.sleep", "0.1"): 1}
    _write(tmp_path, TEST_REL, "import time\n\ntime.sleep(0.1)\n")
    baseline = tmp_path / BASE_REL
    _write(tmp_path, BASE_REL, render_baseline(counts))

    assert flake_baseline.check_baseline(tmp_path, baseline, base_ref=bad_ref, env={}) == 1
    assert calls == []
    assert "invalid form" in capsys.readouterr().err

    # The CLI path rejects the same value without reaching git.
    assert flake_baseline.main([f"--base-ref={bad_ref}"], root=tmp_path, path=baseline, env={}) == 1
    assert calls == []
    assert "invalid form" in capsys.readouterr().err


@pytest.mark.parametrize(
    "env",
    [
        {"GITHUB_BASE_REF": "-evil"},
        {"GITHUB_BASE_REF": "main;rm -rf /"},
        {"GITHUB_BASE_REF": "main extra"},
        {"GITHUB_BASE_SHA": "abc123"},
        {"GITHUB_BASE_SHA": "a" * 39 + "z"},
        {"GITHUB_BASE_SHA": "--upload-pack=evil"},
    ],
)
def test_malicious_env_candidates_are_skipped_before_git(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
) -> None:
    calls: list[list[str]] = []

    def fake_git(root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        return subprocess.CompletedProcess(["git", *args], 0, "", "")

    monkeypatch.setattr(flake_baseline, "_git_command", fake_git)

    assert flake_baseline.resolve_base_baseline(tmp_path, env=env) is None
    # Only the fixed default candidates reached git; the malformed env hint did not.
    assert [args[-1] for args in calls] == [
        "origin/main^{commit}",
        "narrare/main^{commit}",
        "main^{commit}",
    ]


def test_non_hex_rev_parse_output_never_reaches_git_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_git(root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(["git", *args], 0, "z" * 40 + "\n", "")
        return subprocess.CompletedProcess(["git", *args], 0, render_baseline({}), "")

    monkeypatch.setattr(flake_baseline, "_git_command", fake_git)
    with pytest.raises(flake_baseline.BaseRefError, match="does not resolve"):
        flake_baseline.resolve_base_baseline(tmp_path, base_ref="main", env={})
    assert [args[0] for args in calls] == ["rev-parse"]


def test_unsupported_baseline_rel_and_bad_sha_are_rejected_before_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def record_git(root: Path, args: Sequence[str]) -> None:
        calls.append(list(args))

    monkeypatch.setattr(flake_baseline, "_git_command", record_git)

    with pytest.raises(flake_baseline.BaseRefError, match="unsupported baseline path"):
        flake_baseline.resolve_base_baseline(tmp_path, env={}, rel="../evil.json")
    assert calls == []

    def bad_resolve(root: Path, ref: str) -> str:
        return "not-a-sha"

    monkeypatch.setattr(flake_baseline, "_resolve_commit", bad_resolve)
    with pytest.raises(flake_baseline.BaseRefError, match="40-hex"):
        flake_baseline.resolve_base_baseline(tmp_path, base_ref="main", env={})
    assert calls == []
