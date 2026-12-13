"""Guarded ``check-generated`` gate (P-06): pre-flight, generate, re-check.

``scripts.check_generated`` replaces the mutating shebang body the
``check-generated`` recipe used to carry: it ran ``just generate`` first and
only then compared ``git status``, so a developer's own uncommitted
regeneration — or dirt from an interrupted generation — was afterwards
indistinguishable from the check's output (F-21). The guarded entry instead:

1. pre-flights the identical scoped ``git status``; a dirty generated tree
   prints its paths and exits 1 without generating at all;
2. runs ``just generate`` as a shell-free subprocess list, by recipe name
   (the P-10 mid-body exclusion this task owns);
3. re-runs the scoped status and exits 1 with the recipe's stale message
   when regeneration changed committed files, else 0.

These tests pin all three branches plus the scope exactness with injected
fakes — no real ``just generate`` and no real ``git status`` ever runs.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from scripts import check_generated

if TYPE_CHECKING:
    from collections.abc import Sequence

# The generated-path set copied verbatim from the HEAD recipe body
# (justfile:304-306 at audit time). The gate must scope its status to
# exactly these paths — no more, no fewer.
EXPECTED_PATHS: tuple[str, ...] = (
    "app/generated",
    "web/lib/generated",
    "web/lib/api/openapi.json",
    "web/lib/api/schema.d.ts",
    "docs/user/INDEX.md",
    "docs/user/help-coverage.md",
)

EXPECTED_STATUS_COMMAND: list[str] = [
    "git",
    "status",
    "--porcelain",
    "--untracked-files=all",
    "--",
    *EXPECTED_PATHS,
]


class FakeRunner:
    """Stands in for ``subprocess.run`` for both git and ``just generate``.

    Records every argv (and kwargs) call, answers git-status calls from the
    queued status texts in order, and answers the generate call with the
    queued exit code. Real subprocesses never run.
    """

    def __init__(
        self,
        statuses: Sequence[str],
        *,
        generate_code: int = 0,
        status_code: int = 0,
        status_codes: Sequence[int] | None = None,
    ) -> None:
        self._statuses = iter(statuses)
        self._status_codes = iter(status_codes) if status_codes is not None else None
        self.generate_code = generate_code
        self.status_code = status_code
        self.calls: list[list[str]] = []
        self.kwargs: list[dict[str, object]] = []

    def __call__(self, cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        argv = list(cmd)
        self.calls.append(argv)
        self.kwargs.append(dict(kwargs))
        if argv[:2] == ["git", "status"]:
            code = next(self._status_codes) if self._status_codes is not None else self.status_code
            stdout = next(self._statuses) if code == 0 else ""
            return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr="")
        return subprocess.CompletedProcess(argv, self.generate_code, stdout="", stderr="")

    @property
    def generate_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[-1:] == ["generate"]]

    @property
    def status_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[:2] == ["git", "status"]]


# --- scope exactness ----------------------------------------------------------


def test_generated_paths_match_the_head_recipe_exactly() -> None:
    assert check_generated.GENERATED_PATHS == EXPECTED_PATHS


def test_status_command_scopes_to_exactly_the_generated_paths() -> None:
    assert check_generated.build_status_command() == EXPECTED_STATUS_COMMAND


def test_generate_command_is_just_generate_by_name_without_a_shell() -> None:
    assert check_generated.build_generate_command() == ["just", "generate"]


# --- branch 1: clean tree -----------------------------------------------------


def test_clean_tree_generates_and_exits_zero() -> None:
    runner = FakeRunner(["", ""])
    assert check_generated.check_generated(runner=runner) == 0
    assert runner.calls == [
        EXPECTED_STATUS_COMMAND,
        ["just", "generate"],
        EXPECTED_STATUS_COMMAND,
    ]


def test_every_call_is_anchored_at_the_repo_root(capsys: pytest.CaptureFixture[str]) -> None:
    """A-02 cwd anchoring: no ``--no-cd``; every subprocess runs with cwd at
    the justfile directory (the repo root), wherever the entry was launched."""
    runner = FakeRunner(["", ""])
    assert check_generated.check_generated(runner=runner) == 0
    assert [kw.get("cwd") for kw in runner.kwargs] == [check_generated.REPO_ROOT] * 3
    assert (check_generated.REPO_ROOT / "justfile").is_file()
    # Only stdout is captured on status calls (the bash ``$(...)`` shape):
    # git's stderr streams through uncaptured, so a failing status can
    # never exit 128 in silence.
    for call, kw in zip(runner.calls, runner.kwargs, strict=True):
        if call[:2] == ["git", "status"]:
            assert kw.get("stdout") is subprocess.PIPE
            assert "stderr" not in kw
            assert not kw.get("capture_output")
    assert capsys.readouterr().err == ""


def test_no_call_uses_a_shell_and_generate_output_streams() -> None:
    """Every call is a shell-free argv list, and the generate call captures
    nothing — its output and errors reach the developer uncaptured."""
    runner = FakeRunner(["", ""])
    assert check_generated.check_generated(runner=runner) == 0
    assert all(not kw.get("shell") for kw in runner.kwargs)
    generate_kw = runner.kwargs[runner.calls.index(["just", "generate"])]
    assert "stdout" not in generate_kw
    assert not generate_kw.get("capture_output")


# --- branch 2: pre-flight dirty — never regenerate ----------------------------


def test_dirty_tree_exits_one_without_regenerating(
    capsys: pytest.CaptureFixture[str],
) -> None:
    dirty = " M app/generated/views.py\n?? web/lib/api/schema.d.ts\n"
    runner = FakeRunner([dirty])
    assert check_generated.check_generated(runner=runner) == 1
    # The user's own uncommitted regeneration is never overwritten by the
    # check: ``just generate`` is not called at all on the dirty branch.
    assert runner.generate_calls == []
    assert runner.status_calls == [EXPECTED_STATUS_COMMAND]
    err = capsys.readouterr().err
    assert " M app/generated/views.py" in err
    assert "?? web/lib/api/schema.d.ts" in err
    assert "generated paths are dirty: commit or stash them first" in err


# --- branch 3: generation left committed files stale --------------------------


def test_stale_after_generate_exits_one_with_the_head_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale = " M web/lib/generated/client.ts\n"
    runner = FakeRunner(["", stale])
    assert check_generated.check_generated(runner=runner) == 1
    assert runner.generate_calls == [["just", "generate"]]
    assert runner.status_calls == [EXPECTED_STATUS_COMMAND, EXPECTED_STATUS_COMMAND]
    err = capsys.readouterr().err
    assert " M web/lib/generated/client.ts" in err
    assert (
        "committed generated files are stale: "
        "commit the regenerated files, or revert the input change" in err
    )


# --- failure propagation ------------------------------------------------------


def test_generate_failure_propagates_its_code_without_a_second_status() -> None:
    """``set -e`` semantics of the HEAD shebang: a failing generate stops
    the gate with generate's own exit code."""
    runner = FakeRunner([""], generate_code=7)
    assert check_generated.check_generated(runner=runner) == 7
    assert runner.status_calls == [EXPECTED_STATUS_COMMAND]


def test_status_failure_propagates_its_code_without_generating() -> None:
    runner = FakeRunner([], status_code=128)
    assert check_generated.check_generated(runner=runner) == 128
    assert runner.generate_calls == []


def test_post_generate_status_failure_propagates_without_the_stale_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The re-check failing is neither branch's verdict: its code propagates
    and neither the dirty nor the stale message is printed."""
    runner = FakeRunner([""], status_codes=[0, 128])
    assert check_generated.check_generated(runner=runner) == 128
    assert runner.generate_calls == [["just", "generate"]]
    assert runner.status_calls == [EXPECTED_STATUS_COMMAND, EXPECTED_STATUS_COMMAND]
    err = capsys.readouterr().err
    assert check_generated.STALE_MESSAGE not in err
    assert check_generated.DIRTY_MESSAGE not in err


# --- main ---------------------------------------------------------------------


def test_main_returns_check_generateds_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_generated, "check_generated", lambda: 3)
    assert check_generated.main([]) == 3


def test_main_rejects_unknown_arguments() -> None:
    with pytest.raises(SystemExit):
        check_generated.main(["--bogus"])
