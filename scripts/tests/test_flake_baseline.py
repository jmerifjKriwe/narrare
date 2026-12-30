"""Tests for the flake-baseline scanner, comparison and baseline format.

Synthetic trees live under pytest's tmp_path so no real repository file is
ever touched; the committed baseline is only read and checked for determinism.
"""

from __future__ import annotations

import json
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
    assert flake_baseline.check_baseline(tmp_path, baseline) == 0
    capsys.readouterr()

    # Pay waits down: still green, count decrease and removal reported as info.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline) == 0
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
    capsys.readouterr()

    # A new tuple fails.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\ntime.sleep(0.2)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline) == 1
    output = capsys.readouterr()
    assert "NEW" in output.err
    assert "0.2" in output.err

    # An increased count fails.
    _write(tmp_path, rel, "import time\n\ntime.sleep(0.1)\ntime.sleep(0.1)\n")
    assert flake_baseline.check_baseline(tmp_path, baseline) == 1
    output = capsys.readouterr()
    assert "INCREASED" in output.err
    assert "1 -> 2" in output.err


def test_check_fails_when_baseline_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert flake_baseline.check_baseline(tmp_path, tmp_path / "missing.json") == 1
    assert "unreadable" in capsys.readouterr().err
