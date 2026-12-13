"""Which push regenerates the README's images, proven against real git history.

The decision moved out of the workflow shell so two traps have a test rather
than a comment. GitHub writes an editable pull request title into the merge
commit's body, so footer scanning must ignore merge commits: only a commit the
author wrote can ask for a capture. A changed-path list can outgrow a pipe
buffer; ``grep -q`` closes its producer early, and under ``pipefail`` the
producer's SIGPIPE becomes a false "no UI path" answer. The decision consumes
the complete list instead.

Every repository here is a throwaway fixture built in ``tmp_path``. The one
exception is the workflow test: it runs the decide step's real shell from
``screenshots.yml`` and asserts the run/reason output contract.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of git, bash and this script, no shell
from pathlib import Path
from typing import Any

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

from scripts.screenshot_manifest import SHOTS
from scripts.screenshots_decide import decide, main

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "screenshots.yml"
ZERO_SHA = "0" * 40
ALL_SHOTS = tuple(shot.name for shot in SHOTS)

UI_PATHS = (
    "web/src/App.tsx",
    "web/globals.css",
    "web/index.html",
    "web/vite.config.ts",
    "web/postcss.config.mjs",
    "web/package.json",
    "web/public/fonts/plus-jakarta-sans-latin-400.woff2",
    "app/capabilities/writing/web/i18n/en.json",
    "app/capabilities/writing/web/help/en/workspace.md",
    "i18n/en.json",
    "scripts/screenshots.py",
    "scripts/screenshot_manifest.py",
)

# Paths that live under a UI prefix but cannot change a captured frame:
# non-English catalogs (capture is en-US), test/spec files, test helpers,
# typecheck-only config and generated non-English catalogs.
NON_UI_PATHS = (
    "i18n/de.json",
    "i18n/fr.json",
    "app/capabilities/writing/web/i18n/de.json",
    "app/capabilities/writing/web/i18n/fr.json",
    "i18n/overlays/formality/de.json",
    "i18n/registry/locales.json",
    "web/lib/generated/catalogs/de.ts",
    "web/lib/generated/catalogs/fr.ts",
    "web/lib/generated/overlays.ts",
    "web/components/ChromeFrame.test.tsx",
    "web/lib/i18n.test.ts",
    "app/capabilities/writing/web/SceneEditor.test.tsx",
    "web/lib/test/setup.ts",
    "web/lib/test/api.ts",
    "web/tsconfig.json",
    "web/.gitignore",
    "web/public/fonts/OFL.txt",
)

SKIP_REASON = "no UI path changed and no regenerate override; skipping"


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide git's location variables while a hook or command spawns this suite.

    A leaked ``GIT_DIR`` points every fixture command — and the decision's own
    git reads — at the repository whose hook is running instead of the
    throwaway one in ``tmp_path``.
    """
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    assert executable is not None, "git is required to build the fixture repository"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    return repo


def _commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _repo_with_base(tmp_path: Path) -> tuple[Path, str]:
    repo = _init_repo(tmp_path)
    before = _commit(repo, {"README.md": "base\n"}, "chore: base")
    return repo, before


def _many(prefix: str, count: int, suffix: str) -> dict[str, str]:
    return {
        f"{prefix}/item-{index:04d}-with-a-deliberately-long-name{suffix}": ""
        for index in range(count)
    }


def test_a_docs_only_push_skips(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {"docs/guide.md": "installed\n"}, "docs: add a guide")

    assert decide("push", before, after, repo) == (False, SKIP_REASON, ())


@pytest.mark.parametrize("path", UI_PATHS, ids=lambda path: path)
def test_a_ui_relevant_push_regenerates(tmp_path: Path, path: str) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {path: "changed\n"}, f"chore: touch {path}")

    assert decide("push", before, after, repo) == (True, "UI path changed: regenerate", ALL_SHOTS)


@pytest.mark.parametrize("path", NON_UI_PATHS, ids=lambda path: path)
def test_a_non_ui_push_skips(tmp_path: Path, path: str) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {path: "changed\n"}, f"chore: touch {path}")

    assert decide("push", before, after, repo) == (False, SKIP_REASON, ())


def test_a_regenerate_footer_on_a_normal_commit_wins(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        {"docs/guide.md": "installed\n"},
        "docs: add a guide\n\nscreenshots: REGENERATE",
    )

    assert decide("push", before, after, repo) == (
        True,
        "override: regenerate requested",
        ALL_SHOTS,
    )


def test_a_skip_footer_on_a_normal_commit_suppresses_a_docs_push(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        {"docs/guide.md": "installed\n"},
        "docs: add a guide\n\nScreenshots: skip",
    )

    assert decide("push", before, after, repo) == (
        False,
        "override: skip requested and no UI path changed",
        (),
    )


def test_a_ui_path_still_wins_over_a_skip_footer(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        {"i18n/en.json": "{}\n"},
        "docs: adjust a label\n\nScreenshots: skip",
    )

    assert decide("push", before, after, repo) == (True, "UI path changed: regenerate", ALL_SHOTS)


def test_a_footer_in_a_merge_commit_body_is_ignored(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    _git(repo, "checkout", "-b", "feature")
    _commit(repo, {"docs/feature.md": "feature\n"}, "docs: describe the feature")
    _git(repo, "checkout", "main")
    _git(
        repo,
        "merge",
        "--no-ff",
        "feature",
        "-m",
        "Merge pull request #7 from acme/feature",
        "-m",
        "Screenshots: regenerate",
    )
    merge = _git(repo, "rev-parse", "HEAD").stdout.strip()
    body = _git(repo, "log", "-1", "--format=%B").stdout
    assert "Screenshots: regenerate" in body

    assert decide("push", before, merge, repo) == (False, SKIP_REASON, ())


def test_a_footer_in_a_normal_commit_beside_a_merge_is_still_honored(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    _git(repo, "checkout", "-b", "feature")
    _commit(
        repo,
        {"docs/feature.md": "feature\n"},
        "docs: describe the feature\n\nScreenshots: regenerate",
    )
    _git(repo, "checkout", "main")
    _git(repo, "merge", "--no-ff", "feature", "-m", "Merge pull request #7 from acme/feature")
    merge = _git(repo, "rev-parse", "HEAD").stdout.strip()

    assert decide("push", before, merge, repo) == (
        True,
        "override: regenerate requested",
        ALL_SHOTS,
    )


@pytest.mark.parametrize("before", ["", ZERO_SHA], ids=["empty", "all-zero"])
def test_a_first_push_regenerates(tmp_path: Path, before: str) -> None:
    repo, _ = _repo_with_base(tmp_path)
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()

    assert decide("push", before, after, repo) == (True, "first push: regenerate", ALL_SHOTS)


@pytest.mark.parametrize(
    ("before", "sha"),
    [
        ("-x", "a" * 40),
        ("--output=/tmp/pwned", "a" * 40),
        ("a" * 40 + " --exec=id", "b" * 40),
        ("a" * 40, "--exec=id"),
        ("a" * 40, "b" * 39 + "!"),
        ("a" * 7, "b" * 40),
        ("a" * 39, "b" * 40),
        ("a" * 41, "b" * 40),
    ],
    ids=[
        "before-dash",
        "before-option",
        "before-extra-arg",
        "sha-option",
        "sha-non-hex",
        "before-seven-chars",
        "before-39-chars",
        "before-41-chars",
    ],
)
def test_a_malformed_revision_is_refused_before_git_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    before: str,
    sha: str,
) -> None:
    def _no_git(*args: object, **kwargs: object) -> None:
        raise AssertionError("git must not run for a malformed revision")

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", _no_git)

    with pytest.raises(ValueError, match=r"40-character hex commit id"):
        decide("push", before, sha, tmp_path)


def test_the_cli_reports_a_malformed_revision(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--event", "push", "--before=-x", "--sha", "a" * 40])

    assert exit_info.value.code == 2
    assert "40-character hex commit id" in capsys.readouterr().err


@pytest.mark.parametrize("event", ["workflow_dispatch", "schedule"])
def test_manual_and_schedule_runs_always_regenerate(tmp_path: Path, event: str) -> None:
    assert decide(event, ZERO_SHA, ZERO_SHA, tmp_path) == (
        True,
        f"{event}: always regenerate",
        ALL_SHOTS,
    )


def test_a_large_docs_path_list_stays_quiet(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        _many("docs/generated/notes", 1_100, ".md"),
        "docs: add generated notes",
    )
    names = _git(repo, "diff", "--name-only", before, after).stdout
    assert len(names.encode("utf-8")) > 65_536, "the fixture must outgrow a 64 KiB pipe buffer"

    assert decide("push", before, after, repo) == (False, SKIP_REASON, ())


def test_a_large_ui_path_list_still_regenerates(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        _many("web/generated/screenshots", 1_100, ".txt"),
        "chore: add generated screenshots",
    )
    names = _git(repo, "diff", "--name-only", before, after).stdout
    assert len(names.encode("utf-8")) > 65_536, "the fixture must outgrow a 64 KiB pipe buffer"

    assert decide("push", before, after, repo) == (True, "UI path changed: regenerate", ALL_SHOTS)


def _step_script(job: str, name: str) -> str:
    workflow: Any = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = workflow["jobs"][job]["steps"]
    for step in steps:
        if step.get("name") == name:
            script = step.get("run")
            assert isinstance(script, str), f"step {name!r} has no shell script"
            return script
    raise AssertionError(f"no step {name!r} in job {job!r}")


@pytest.mark.parametrize(
    ("path", "expected"),
    [("docs/guide.md", "run=false"), ("web/src/App.tsx", "run=true")],
    ids=["docs-only", "ui"],
)
def test_the_workflow_decide_step_writes_run_and_reason_through_the_cli(
    tmp_path: Path,
    path: str,
    expected: str,
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {path: "changed\n"}, f"chore: touch {path}")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    # The widen lookup (gh api) answers empty; the pending-PR lookup
    # (gh pr list) answers an empty JSON list, so no PR is pending.
    gh.write_text(
        "#!/bin/sh\nif [ \"$1\" = \"pr\" ]; then printf '[]\\n'; else printf '\\n'; fi\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    env = {
        **os.environ,
        "EVENT": "push",
        "BEFORE": before,
        "SHA": after,
        "REPOSITORY": "owner/repo",
        "GH_TOKEN": "test-token",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "PYTHONPATH": str(ROOT),
    }
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    # The widen step runs first (push only) and hands its resolved before
    # to the decide step through the step output, as the workflow wires it.
    widen_output = tmp_path / "widen-output"
    widen_output.write_text("", encoding="utf-8")
    subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", _step_script("decide", "Widen the push range to the last successful run")],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env={**env, "GITHUB_OUTPUT": str(widen_output)},
    )
    widened = {
        line.split("=", 1)[0]: line.split("=", 1)[1]
        for line in widen_output.read_text(encoding="utf-8").splitlines()
        if "=" in line
    }
    assert widened.get("before") == before

    subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", _step_script("decide", "Decide whether to regenerate")],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env={**env, "BEFORE": widened["before"]},
    )

    lines = output.read_text(encoding="utf-8").splitlines()
    assert expected in lines
    reasons = [line for line in lines if line.startswith("reason=")]
    assert len(reasons) == 1, reasons
    assert reasons[0] != "reason="


def test_the_workflow_decide_step_delegates_history_reads_to_the_cli() -> None:
    widen_script = _step_script("decide", "Widen the push range to the last successful run")
    decide_script = _step_script("decide", "Decide whether to regenerate")
    script = widen_script + decide_script

    assert "python3 -m scripts.screenshots_decide" in decide_script
    assert "python3 -m scripts.regeneration_decide widen" in widen_script
    assert "git log" not in script
    assert "gh api" not in script
    assert "merge-base" not in script


def test_the_workflow_decide_step_needs_no_lookup_for_a_manual_dispatch(
    tmp_path: Path,
) -> None:
    # A dispatch carries no push range: the widen step is skipped by its
    # condition, so the decide step receives an empty before and the decider
    # answers from the event alone, without ever calling gh.
    repo, _before = _repo_with_base(tmp_path)
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "gh-was-called"
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    gh.chmod(0o755)
    env = {
        **os.environ,
        "EVENT": "workflow_dispatch",
        "BEFORE": "",
        "SHA": after,
        "REPOSITORY": "owner/repo",
        "GH_TOKEN": "test-token",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "PYTHONPATH": str(ROOT),
    }
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", _step_script("decide", "Decide whether to regenerate")],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )

    assert not marker.exists(), "gh must not run when the widen step is skipped"
    assert "run=true" in output.read_text(encoding="utf-8").splitlines()


def test_the_workflow_widen_step_fails_loudly_when_the_lookup_fails(tmp_path: Path) -> None:
    # The widened value is assigned on its own line before printf writes
    # it: embedding the command substitution in printf's arguments would
    # discard its exit code under set -e, silently writing an empty
    # before that the decider reads as a first push.
    repo, before = _repo_with_base(tmp_path)
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\necho boom >&2\nexit 3\n", encoding="utf-8")
    gh.chmod(0o755)
    env = {
        **os.environ,
        "BEFORE": before,
        "SHA": after,
        "REPOSITORY": "owner/repo",
        "GH_TOKEN": "test-token",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "PYTHONPATH": str(ROOT),
    }
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", _step_script("decide", "Widen the push range to the last successful run")],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert completed.returncode != 0
    assert "before=" not in output.read_text(encoding="utf-8")


CAUSALITY_PAGE = "app/capabilities/planning/web/CausalityPage.tsx"
CAUSALITY_SHOTS = ("27-causality", "47-causality-dark")


def test_a_specific_ui_path_selects_only_its_shots(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")

    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )


def test_a_pending_update_pr_forces_all_shots_for_a_narrow_change(tmp_path: Path) -> None:
    # While an update PR is open, a subset capture based on the current
    # tree would revert the pending branch's earlier frames to stale main
    # bytes when its branch is updated. Forcing every shot recaptures the
    # whole set on the current tree, superseding the pending captures.
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")

    assert decide("push", before, after, repo, pending_open=True) == (
        True,
        "UI path changed: regenerate all shots (screenshot update PR open)",
        ALL_SHOTS,
    )


def test_without_a_pending_update_pr_a_narrow_change_keeps_its_subset(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")

    assert decide("push", before, after, repo, pending_open=False) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )
    # The default (no pending input) is the closed case.
    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )


def test_a_pending_update_pr_does_not_manufacture_a_run_without_ui_change(
    tmp_path: Path,
) -> None:
    # No frame can change on a docs-only push, so there is nothing to
    # recapture: skipping leaves the pending branch untouched and safe.
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {"docs/guide.md": "installed\n"}, "docs: add a guide")

    assert decide("push", before, after, repo, pending_open=True) == (False, SKIP_REASON, ())


def test_the_cli_forces_all_shots_when_a_pending_pr_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")

    assert (
        main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                after,
                "--root",
                str(repo),
                "--pending",
                "pending=42 branch=chore/screenshots-1234",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        "run=true",
        "reason=UI path changed: regenerate all shots (screenshot update PR open)",
        f"shots={','.join(ALL_SHOTS)}",
        f"shots_json={json.dumps(list(ALL_SHOTS))}",
    ]


def test_the_cli_rejects_a_malformed_pending_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()

    with pytest.raises(SystemExit) as exit_info:
        main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                after,
                "--root",
                str(repo),
                "--pending",
                "pending=soon",
            ]
        )

    assert exit_info.value.code == 2
    assert "--pending" in capsys.readouterr().err


def test_a_widened_before_still_sees_the_displaced_pushes_ui_change(tmp_path: Path) -> None:
    # A queued push displaced by a newer one: the surviving push's own range
    # (displaced..head) holds only a docs change, so the narrow range skips.
    # The widened range from the last successful run (before..head) still
    # contains the displaced push's UI path and must regenerate its shots.
    repo, before = _repo_with_base(tmp_path)
    displaced = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")
    head = _commit(repo, {"docs/guide.md": "installed\n"}, "docs: add a guide")

    assert decide("push", displaced, head, repo) == (False, SKIP_REASON, ())
    assert decide("push", before, head, repo) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )


def test_a_skip_footer_does_not_suppress_a_specific_ui_path(tmp_path: Path) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(
        repo,
        {CAUSALITY_PAGE: "changed\n"},
        "chore: touch the causality page\n\nScreenshots: skip",
    )

    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )


def test_the_cli_reports_the_selected_shots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {CAUSALITY_PAGE: "changed\n"}, "chore: touch the causality page")

    assert (
        main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                after,
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        "run=true",
        "reason=UI path changed: regenerate",
        "shots=27-causality,47-causality-dark",
        'shots_json=["27-causality", "47-causality-dark"]',
    ]


def test_the_cli_reports_all_shots_for_a_global_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {"web/globals.css": "changed\n"}, "style: touch the globals")

    assert (
        main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                after,
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        "run=true",
        "reason=UI path changed: regenerate",
        f"shots={','.join(ALL_SHOTS)}",
        f"shots_json={json.dumps(list(ALL_SHOTS))}",
    ]


def test_the_cli_reports_no_shots_when_the_run_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, before = _repo_with_base(tmp_path)
    after = _commit(repo, {"docs/guide.md": "installed\n"}, "docs: add a guide")

    assert (
        main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                after,
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        "run=false",
        f"reason={SKIP_REASON}",
        "shots=",
        "shots_json=[]",
    ]


def test_the_workflow_passes_the_shot_selection_to_the_capture_step() -> None:
    workflow: Any = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    outputs = workflow["jobs"]["decide"]["outputs"]
    assert {"run", "reason", "shots", "shots_json"} <= set(outputs)

    steps: list[dict[str, Any]] = workflow["jobs"]["screenshots"]["steps"]
    step = next(s for s in steps if s.get("name") == "Regenerate screenshots")
    assert "needs.decide.outputs.shots" in step["env"]["SHOTS"]
    assert "github.event_name" in step["env"]["EVENT"]
    script = _step_script("screenshots", "Regenerate screenshots")
    assert '[ "$EVENT" = "push" ]' in script
    assert '--shots "$SHOTS"' in script
    assert script.count("--shots") == 1
    full_capture = "just screenshots --out assets/screenshots --index docs/screenshots/README.md\n"
    assert full_capture in script
    assert "${{" not in script


def test_the_workflow_widens_the_decide_range_and_pins_push_capture() -> None:
    workflow: Any = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    decide_job = workflow["jobs"]["decide"]
    # The pending lookup lists pull requests, so the decide job also
    # reads them; nothing here can write.
    assert decide_job["permissions"] == {
        "contents": "read",
        "actions": "read",
        "pull-requests": "read",
    }

    widen = next(
        s
        for s in decide_job["steps"]
        if s.get("name") == "Widen the push range to the last successful run"
    )
    # The history lookup serves only the push range; a dispatch or schedule
    # decides from the event alone and must not pay for it.
    assert "github.event_name == 'push'" in str(widen.get("if"))
    assert "github.repository" in widen["env"]["REPOSITORY"]
    assert "secrets.GITHUB_TOKEN" in widen["env"]["GH_TOKEN"]
    widen_script = widen["run"]
    assert "python3 -m scripts.regeneration_decide widen" in widen_script
    assert "--workflow-file screenshots.yml" in widen_script
    assert '"$REPOSITORY"' in widen_script
    assert "gh api" not in widen_script
    assert "merge-base" not in widen_script
    assert "${{" not in widen_script

    step = next(s for s in decide_job["steps"] if s.get("name") == "Decide whether to regenerate")
    assert "steps.widen.outputs.before" in step["env"]["BEFORE"]
    assert "github.repository" in step["env"]["REPOSITORY"]
    assert "secrets.GITHUB_TOKEN" in step["env"]["GH_TOKEN"]
    assert "regeneration_decide widen" not in step["run"]
    # The pending lookup runs on push only (a dispatch already captures
    # every shot) and its raw output reaches the decider, which parses
    # it strictly: a malformed shape fails instead of reading as closed.
    assert "scripts.screenshots_pr" in step["run"]
    assert '[ "$EVENT" = "push" ]' in step["run"]
    assert '--pending "$pending"' in step["run"]
    assert "${{" not in step["run"]

    steps: list[dict[str, Any]] = workflow["jobs"]["screenshots"]["steps"]
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    # A push captures the commit the decide job selected shots against; a
    # newer main must not rename the manifest under that selection. Only a
    # dispatch or schedule captures from main.
    assert checkout["with"]["ref"] == "${{ github.event_name == 'push' && github.sha || 'main' }}"

    hint = next(s for s in steps if s.get("name") == "Note the capture source")
    assert "github.event_name" in hint["env"]["TRIGGER_EVENT"]
    assert "github.ref_name" in hint["env"]["TRIGGER_REF"]
    assert "github.sha" in hint["env"]["TRIGGER_SHA"]
    assert "GITHUB_REF_NAME" not in hint["env"]
    assert "GITHUB_SHA" not in hint["env"]
    assert "git rev-parse HEAD" in hint["run"]
    assert '"$captured_sha"' in hint["run"]
    assert '"$TRIGGER_EVENT"' in hint["run"]
    assert '"$TRIGGER_REF"' in hint["run"]
    assert '"$TRIGGER_SHA"' in hint["run"]
    # The log names the source it actually captured: the pushed commit on
    # a push, main otherwise — never "main at" for a pinned push SHA.
    assert "pushed commit" in hint["run"]
    assert "main at" in hint["run"]
    assert "${{" not in hint["run"]


# --- renamed/deleted mapped path and deleted master history ---


def _delete_committed(repo: Path, relpath: str, message: str) -> str:
    _git(repo, "rm", relpath)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_rename_mapped_page_to_unmapped_path_falls_back_to_all_shots(tmp_path: Path) -> None:
    repo, _base = _repo_with_base(tmp_path)
    before = _commit(repo, {CAUSALITY_PAGE: "page\n"}, "add the causality page")
    _git(repo, "mv", CAUSALITY_PAGE, "app/capabilities/planning/web/CausalityView.tsx")
    _git(repo, "commit", "-m", "rename the causality page")
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()

    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        ALL_SHOTS,
    )


def test_delete_mapped_file_selects_its_shots_without_crashing(tmp_path: Path) -> None:
    repo, _base = _repo_with_base(tmp_path)
    before = _commit(repo, {CAUSALITY_PAGE: "page\n"}, "add the causality page")
    after = _delete_committed(repo, CAUSALITY_PAGE, "remove the causality page")

    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        CAUSALITY_SHOTS,
    )


def test_a_font_renamed_into_an_excluded_test_path_still_regenerates(tmp_path: Path) -> None:
    # Rename detection would report only the destination, an excluded test
    # helper path, and skip; the source side is a frame-changing font, so
    # both sides of the rename must reach the selector.
    repo, _base = _repo_with_base(tmp_path)
    font = "web/public/fonts/plus-jakarta-sans-latin-400.woff2"
    before = _commit(repo, {font: "font\n"}, "add the font")
    (repo / "web" / "lib" / "test").mkdir(parents=True, exist_ok=True)
    _git(repo, "mv", font, "web/lib/test/plus-jakarta-sans-latin-400.woff2")
    _git(repo, "commit", "-m", "move the font into the test helpers")
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()

    assert decide("push", before, after, repo) == (
        True,
        "UI path changed: regenerate",
        ALL_SHOTS,
    )


def test_delete_screenshot_master_skips(tmp_path: Path) -> None:
    repo, _base = _repo_with_base(tmp_path)
    before = _commit(repo, {"assets/screenshots/27-causality.png": "png\n"}, "add a master")
    after = _delete_committed(repo, "assets/screenshots/27-causality.png", "remove a master")

    assert decide("push", before, after, repo) == (False, SKIP_REASON, ())
