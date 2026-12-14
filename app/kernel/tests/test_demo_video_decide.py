"""When the demo films regenerate, proven against real git history.

The film workflow runs on manual dispatch and on every push to `main`;
it carries no schedule and no path trigger. Films are expensive and
their bytes drift on every render, so a push regenerates only when a
commit asks for it: the `Demo videos: regenerate` footer. Merge-commit
bodies are ignored when scanning footers: GitHub writes an editable PR
title into the merge commit, and a title must not force a multi-minute
film render — the same trap the screenshot decision already guards.

Every repository here is a throwaway fixture built in `tmp_path`. The
workflow test parses the real `demo-videos.yml` and pins its contract:
the decide outputs feed a matrix render, and the publish job needs the
render.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of git, no shell
from pathlib import Path
from typing import Any

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

from scripts.demo_video_decide import SKIP_REASON, decide, load_recipes
from scripts.demo_video_decide import main as decide_main

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "demo-videos.yml"
ZERO_SHA = "0" * 40
ALL_RECIPES = ("entity-interview", "first-start", "keep-the-plot-honest", "writing-continuation")


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide git's location variables while a hook or command spawns this suite."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _git(repo: Path, *args: str) -> str:
    executable = shutil.which("git")
    assert executable is not None, "git is required to build the fixture repository"
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    return completed.stdout


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "seed")
    return repo


def _commit_change(repo: Path, relpath: str, message: str = "change") -> str:
    """Commit one file change on the current branch; return the new commit id."""
    path = repo / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("changed\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


# --- recipe loading (the real recipes in docs/demos/) ---


def test_load_recipes_reads_the_four_shipped_recipes() -> None:
    recipes = load_recipes(ROOT)
    assert tuple(recipe.id for recipe in recipes) == ALL_RECIPES
    by_id = {recipe.id: recipe.packages for recipe in recipes}
    assert by_id["entity-interview"] == ("entity_interview",)
    assert by_id["first-start"] == ("first_start",)
    assert by_id["keep-the-plot-honest"] == ("plot_planning",)
    assert by_id["writing-continuation"] == ("writing_continuation",)


# --- decide() against real git history ---


def test_dispatch_event_regenerates_all(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    run, reason, recipes = decide("workflow_dispatch", ZERO_SHA, _head(repo), repo)
    assert run is True
    assert reason == "workflow_dispatch: always regenerate"
    assert recipes == ("entity-interview", "first-start")


def test_schedule_event_skips(tmp_path: Path) -> None:
    # The workflow declares no schedule; should one reappear, the
    # decider still refuses it — films regenerate only on request.
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    run, reason, recipes = decide("schedule", ZERO_SHA, _head(repo), repo)
    assert run is False
    assert reason == "schedule: films regenerate only on request; skipping"
    assert recipes == ()


def test_push_without_a_footer_skips(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert reason == SKIP_REASON
    assert recipes == ()


def test_push_with_a_film_path_without_a_footer_skips(tmp_path: Path) -> None:
    # A frame-changing web source does not render on its own any more:
    # without the footer, a push renders nothing.
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "web/src/App.tsx")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert recipes == ()


def test_push_that_changes_only_the_committed_films_skips(tmp_path: Path) -> None:
    # Merging the film PR must not re-render the films.
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "assets/video/entity-interview.mp4")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert recipes == ()


def test_regenerate_footer_forces_all_recipes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md", "docs\n\nDemo videos: regenerate")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert reason == "override: regenerate requested"
    assert recipes == ("entity-interview", "first-start")


def test_push_with_a_film_path_and_a_footer_regenerates_all(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "web/src/App.tsx", "ui change\n\nDemo videos: regenerate")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


def test_skip_footer_is_harmless_but_still_skips(tmp_path: Path) -> None:
    # With no path trigger left, the skip footer cannot suppress anything
    # the regenerate footer would not; a push carrying it still skips.
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md", "docs\n\nDemo videos: skip")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert reason == SKIP_REASON
    assert recipes == ()


def test_first_push_regenerates_all_seeded_recipes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    run, _reason, recipes = decide("push", ZERO_SHA, _head(repo), repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


def test_merge_commit_footer_does_not_force_a_run(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    _git(repo, "checkout", "-b", "feature")
    _commit_change(repo, "docs/notes.md", "docs change")
    _git(repo, "checkout", "main")
    _git(
        repo,
        "merge",
        "--no-ff",
        "-m",
        "Merge branch feature\n\nDemo videos: regenerate",
        "feature",
    )
    run, reason, recipes = decide("push", before, _head(repo), repo)
    assert run is False
    assert reason == SKIP_REASON
    assert recipes == ()


def test_malformed_push_revisions_are_rejected_before_git(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    head = _head(repo)
    for before, sha in (
        ("--help", head),
        ("1" * 39, head),
        (head, "not-a-sha"),
        (head, "0" * 39),
    ):
        with pytest.raises(ValueError, match="40-character hex"):
            decide("push", before, sha, repo)


def test_decide_requires_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)

    def _missing_git(name: str) -> None:
        return None

    monkeypatch.setattr("scripts.regeneration_decide.shutil.which", _missing_git)
    with pytest.raises(RuntimeError, match="git is required"):
        decide("push", "1" * 40, "2" * 40, repo)


def test_decide_surfaces_a_failed_git_query(tmp_path: Path) -> None:
    demos = tmp_path / "docs" / "demos"
    demos.mkdir(parents=True)
    (demos / "first-start.json").write_text(
        json.dumps({"id": "first-start", "packages": ["first_start"]}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match=r"git log .* failed"):
        decide("push", "1" * 40, "2" * 40, tmp_path)


# --- deleted recipes and packages still decide cleanly ---


def _delete_committed(repo: Path, relpath: str, message: str = "delete") -> str:
    _git(repo, "rm", relpath)
    _git(repo, "commit", "-m", message)
    return _head(repo)


def test_delete_recipe_json_skips_cleanly(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _delete_committed(repo, "docs/demos/first-start.json", "remove first-start recipe")

    run, reason, recipes = decide("push", before, sha, repo)

    assert run is False
    assert reason == SKIP_REASON
    assert recipes == ()


def test_delete_unused_capture_package_skips_cleanly(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    _commit_change(repo, "scripts/demo_video/packages/unused_package.py")
    before = _head(repo)
    sha = _delete_committed(
        repo, "scripts/demo_video/packages/unused_package.py", "remove unused package"
    )

    run, reason, recipes = decide("push", before, sha, repo)

    assert run is False
    assert reason == SKIP_REASON
    assert recipes == ()


# --- pending-PR lookup ---


def test_pending_pr_lookup_filters_to_same_repo_demo_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.demo_video_pr as pr_module
    import scripts.screenshots_pr as shared_pr_module

    payload = json.dumps(
        [
            {"number": 9, "headRefName": "chore/demo-videos-1", "isCrossRepository": False},
            {"number": 4, "headRefName": "chore/demo-videos-2", "isCrossRepository": False},
            {"number": 2, "headRefName": "chore/demo-videos-3", "isCrossRepository": True},
            {"number": 1, "headRefName": "chore/screenshots-9", "isCrossRepository": False},
        ]
    )

    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=payload, stderr="")

    monkeypatch.setattr(shared_pr_module, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(shared_pr_module.subprocess, "run", fake_run)
    assert pr_module.pending_demo_video_pr("owner/repo", "token") == 4


def test_pending_pr_lookup_ignores_non_numeric_demo_branch_suffixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.demo_video_pr as pr_module
    import scripts.screenshots_pr as shared_pr_module

    def fake_run_for(payload: list[dict[str, object]]):
        encoded = json.dumps(payload)

        def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args=[], returncode=0, stdout=encoded, stderr="")

        return fake_run

    monkeypatch.setattr(shared_pr_module, "_gh_binary", lambda: "gh")
    monkeypatch.setattr(
        shared_pr_module.subprocess,
        "run",
        fake_run_for(
            [{"number": 1, "headRefName": "chore/demo-videos-docs", "isCrossRepository": False}]
        ),
    )
    assert pr_module.pending_demo_video_pr("owner/repo", "token") is None

    monkeypatch.setattr(
        shared_pr_module.subprocess,
        "run",
        fake_run_for(
            [
                {"number": 1, "headRefName": "chore/demo-videos-docs", "isCrossRepository": False},
                {"number": 4, "headRefName": "chore/demo-videos-2", "isCrossRepository": False},
            ]
        ),
    )
    assert pr_module.pending_demo_video_pr("owner/repo", "token") == 4


def test_pending_pr_lookup_rejects_non_repository_values() -> None:
    import scripts.demo_video_pr as pr_module

    with pytest.raises(pr_module.InvalidRepositoryError):
        pr_module.pending_demo_video_pr("--help", "token")


# --- recipe shapes ---


def test_load_recipes_rejects_stem_mismatch_and_duplicate_packages(
    tmp_path: Path,
) -> None:
    demos = tmp_path / "docs" / "demos"
    demos.mkdir(parents=True)
    (demos / "other-name.json").write_text(
        json.dumps({"id": "first-start", "packages": ["first_start"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="filename stem"):
        load_recipes(tmp_path)

    (demos / "other-name.json").unlink()
    (demos / "first-start.json").write_text(
        json.dumps({"id": "first-start", "packages": ["first_start", "first_start"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate capture package"):
        load_recipes(tmp_path)


def test_load_recipes_rejects_invalid_shapes(tmp_path: Path) -> None:
    cases = [
        ("[1, 2]", "file.json", "recipe must be a JSON object"),
        (
            json.dumps({"id": "Bad Id", "packages": ["x"]}),
            "x.json",
            "recipe id must be a slug",
        ),
        (
            json.dumps({"id": "x", "packages": "y"}),
            "x.json",
            "packages must be a non-empty list",
        ),
        (json.dumps({"id": "x", "packages": []}), "x.json", "non-empty list"),
        (
            json.dumps({"id": "x", "packages": ["Bad-Pkg"]}),
            "x.json",
            "invalid capture package",
        ),
    ]
    for index, (content, filename, message) in enumerate(cases):
        root = tmp_path / f"case{index}"
        demos = root / "docs" / "demos"
        demos.mkdir(parents=True)
        (demos / filename).write_text(content, encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_recipes(root)


def test_load_recipes_rejects_a_duplicate_id(tmp_path: Path) -> None:
    demos = tmp_path / "docs" / "demos"
    demos.mkdir(parents=True)
    (demos / "same.json").write_text(
        json.dumps({"id": "same", "packages": ["x"]}), encoding="utf-8"
    )
    (demos / "z-other.json").write_text(
        json.dumps({"id": "same", "packages": ["x"]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="duplicate recipe id"):
        load_recipes(tmp_path)


# --- decide CLI ---


def test_main_prints_run_reason_and_recipes_for_both_shapes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md")

    assert (
        decide_main(
            [
                "--event",
                "push",
                "--before",
                before,
                "--sha",
                sha,
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "run=false" in out
    assert "recipes=" in out
    assert "recipes_json=[]" in out

    assert (
        decide_main(
            [
                "--event",
                "workflow_dispatch",
                "--before",
                ZERO_SHA,
                "--sha",
                sha,
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "run=true" in out
    assert "recipes=entity-interview,first-start" in out
    assert 'recipes_json=["entity-interview", "first-start"]' in out


def test_main_rejects_a_malformed_sha_with_usage_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    with pytest.raises(SystemExit) as excinfo:
        decide_main(
            [
                "--event",
                "push",
                "--before",
                _head(repo),
                "--sha",
                "not-a-sha",
                "--root",
                str(repo),
            ]
        )
    assert excinfo.value.code == 2
    assert "40-character hex" in capsys.readouterr().err


# --- PR CLI ---


def test_pr_main_prints_both_pending_shapes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import scripts.demo_video_pr as pr_module

    def fake_none(repository: str, token: str) -> None:
        return None

    def fake_seven(repository: str, token: str) -> int:
        return 7

    monkeypatch.setattr(pr_module, "pending_demo_video_pr", fake_none)
    assert pr_module.main(["--repository", "owner/repo", "--token", "t"]) == 0
    assert capsys.readouterr().out.strip() == "pending=none"

    monkeypatch.setattr(pr_module, "pending_demo_video_pr", fake_seven)
    assert pr_module.main(["--repository", "owner/repo", "--token", "t"]) == 0
    assert capsys.readouterr().out.strip() == "pending=7"


def test_pr_main_requires_a_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import scripts.demo_video_pr as pr_module

    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        pr_module.main(["--repository", "owner/repo"])
    assert excinfo.value.code == 2
    assert "token" in capsys.readouterr().err.lower()


def test_pr_main_rejects_an_invalid_repository(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import scripts.demo_video_pr as pr_module

    with pytest.raises(SystemExit) as excinfo:
        pr_module.main(["--repository", "no-slash", "--token", "t"])
    assert excinfo.value.code == 2
    assert "owner/name" in capsys.readouterr().err


# --- workflow contract ---


def test_demo_videos_workflow_keeps_the_advisory_contract() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow: dict[Any, Any] = yaml.safe_load(text)
    assert text.find("not a required check") != -1

    triggers: dict[Any, Any] = workflow.get(True) or workflow.get("on") or {}
    assert "workflow_dispatch" in triggers
    # Films regenerate only on request: no schedule, and the push carries
    # the decision itself through the footer scan.
    assert "schedule" not in triggers
    assert triggers["push"]["branches"] == ["main"]

    assert workflow["permissions"] == {}

    jobs = workflow["jobs"]
    decide_outputs = jobs["decide"]["outputs"]
    assert {"run", "reason", "recipes", "recipes_json"} <= set(decide_outputs)
    assert jobs["render"]["needs"] == "decide" or jobs["render"]["needs"] == ["decide"]
    matrix = jobs["render"]["strategy"]["matrix"]
    assert "fromJSON(needs.decide.outputs.recipes_json)" in str(matrix)
    publish_needs = jobs["publish"]["needs"]
    assert "render" in publish_needs
    steps_text = json.dumps(jobs["notify-failure"]["steps"])
    assert "failure-issue" in steps_text

    # The render job must install the standalone renderer and keep the
    # review sheets out of hidden paths the artifact globber skips.
    render_text = json.dumps(jobs["render"]["steps"])
    assert "pnpm --dir video install --frozen-lockfile" in render_text
    assert "demo-sheets-tmp/narrare-demo-video-" in text
    assert ".demo-sheets-tmp" not in text
    assert jobs["render"]["permissions"] == {"contents": "read"}
    assert jobs["publish"]["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
    }
    assert "needs.decide.outputs.run == 'true'" in str(jobs["render"]["if"])
    assert "needs.render.result == 'success'" in str(jobs["publish"]["if"])


def test_demo_videos_publish_adopts_an_open_film_pr() -> None:
    # An explicit render request must not die on an already-open film PR:
    # the rendered assets are pushed onto that PR's branch instead, and
    # a failed checkout or push fails the job.
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = workflow["jobs"]["publish"]["steps"]
    publish = next(s for s in steps if "demo_video_pr" in str(s.get("run")))
    script = publish["run"]
    assert "set -euo pipefail" in script
    assert "gh pr view" in script
    assert "git fetch" in script
    assert "git checkout" in script
    assert "git push" in script
    assert "continue-on-error" not in json.dumps(steps)
    # The adopt push carries the fetched tip as an explicit lease. The push
    # travels by token URL, which no configured remote maps, so an implicit
    # lease reads "ref missing" and would reject every push onto an existing
    # branch - the films would never land on the open PR. A foreign move of
    # the branch between fetch and push still stays rejected: the expected
    # tip is the fetched one, not "any".
    assert "expected_sha=$(git rev-parse" in script
    assert "--force-with-lease=refs/heads/${branch}:${expected_sha}" in script
    # The push consumes the lease variable, exactly as the workflow spells it.
    assert 'git push "$lease"' in script
    # The run comment is one guarded function, not an inline call: a retry
    # whose push landed on the adopted branch but whose comment failed
    # reaches the empty-diff exit and must still restore the link, and a
    # repeated post must never duplicate it. Idempotent by run URL, read
    # paginated so a long comment history cannot hide the answer.
    fn_at = script.index("post_run_comment() {")
    first_call = script.index("gh pr comment", fn_at)
    body = script[fn_at:first_call]
    assert "--paginate" in body
    assert "RUN_URL" in body
    push_at = script.index('git push "$lease"')
    assert script.rindex("post_run_comment") > push_at  # the adopt call follows the push
    empty_at = script.index("if git diff --cached --quiet")
    exit_at = script.index("exit 0", empty_at)
    guarded_call = script.rindex("post_run_comment", empty_at, exit_at)
    assert empty_at < guarded_call < exit_at  # the empty-diff exit restores the link first


def test_demo_videos_decide_step_uses_the_shared_widening_core() -> None:
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert jobs["decide"]["permissions"] == {"contents": "read", "actions": "read"}

    widen = next(
        s
        for s in jobs["decide"]["steps"]
        if s.get("name") == "Widen the push range to the last successful run"
    )
    # The history lookup serves only the push range; a dispatch decides
    # from the event alone and must not pay for it.
    assert "github.event_name == 'push'" in str(widen.get("if"))
    assert "github.repository" in widen["env"]["REPOSITORY"]
    assert "secrets.GITHUB_TOKEN" in widen["env"]["GH_TOKEN"]
    widen_script = widen["run"]
    assert "python3 -m scripts.regeneration_decide widen" in widen_script
    assert "--workflow-file demo-videos.yml" in widen_script
    assert '"$REPOSITORY"' in widen_script
    assert "gh api" not in widen_script
    assert "merge-base" not in widen_script
    assert "${{" not in widen_script

    step = next(
        s for s in jobs["decide"]["steps"] if s.get("name") == "Decide which films to regenerate"
    )
    assert "steps.widen.outputs.before" in step["env"]["BEFORE"]
    assert "regeneration_decide widen" not in step["run"]
    assert "${{" not in step["run"]

    publish_steps: list[dict[str, Any]] = jobs["publish"]["steps"]
    checkout = next(
        s for s in publish_steps if str(s.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["ref"] == "main"


def test_demo_videos_widen_step_fails_loudly_when_the_lookup_fails(tmp_path: Path) -> None:
    # Mirror of the screenshots guard: the widened value is assigned on
    # its own line before printf writes it, so a failing gh/widen lookup
    # exits the step non-zero instead of writing an empty before that
    # the decider would read as a first push.
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    widen = next(
        s
        for s in workflow["jobs"]["decide"]["steps"]
        if s.get("name") == "Widen the push range to the last successful run"
    )
    script = widen["run"]
    assert "widened=$(python3 -m scripts.regeneration_decide widen" in script
    assert "printf 'before=%s\\n' \"$widened\"" in script

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\necho boom >&2\nexit 3\n", encoding="utf-8")
    gh.chmod(0o755)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "BEFORE": "1" * 40,
        "SHA": "2" * 40,
        "REPOSITORY": "owner/repo",
        "GH_TOKEN": "test-token",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "PYTHONPATH": str(ROOT),
    }
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", script],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert completed.returncode != 0
    assert "before=" not in output.read_text(encoding="utf-8")


def test_render_job_installs_ffmpeg_before_the_version_gate() -> None:
    """The image ships no ffmpeg, so the render job installs it before the gate.

    Run 49099344533 reddened all four films with `ffmpeg: command not found`
    on the ubuntu-26.04 image: the version gate only verifies, it cannot
    install. The alignment and review sheets need system ffmpeg, so the
    capture step needs it too — the install belongs ahead of both. The steps
    are found by what they run, not by display name, so renaming one changes
    nothing.
    """
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = workflow["jobs"]["render"]["steps"]

    def only_step_running(marker: str) -> tuple[int, dict[str, Any]]:
        matches = [
            (index, step) for index, step in enumerate(steps) if marker in str(step.get("run"))
        ]
        assert len(matches) == 1, (
            f"expected exactly one render step running {marker!r}, found {len(matches)}"
        )
        return matches[0]

    install_at, install = only_step_running(
        "sudo apt-get install -y --no-install-recommends ffmpeg"
    )
    gate_at, _gate = only_step_running("ffmpeg -version")
    capture_at, _capture = only_step_running("scripts.demo_video_cli")
    assert install_at < gate_at < capture_at

    assert "sudo apt-get update" in install["run"]


def _seed_two_recipes(repo: Path) -> None:
    demos = repo / "docs" / "demos"
    demos.mkdir(parents=True, exist_ok=True)
    (demos / "entity-interview.json").write_text(
        json.dumps(
            {
                "id": "entity-interview",
                "packages": ["entity_interview"],
                "output": "assets/video/entity-interview.mp4",
            }
        ),
        encoding="utf-8",
    )
    (demos / "first-start.json").write_text(
        json.dumps(
            {
                "id": "first-start",
                "packages": ["first_start"],
                "output": "assets/video/first-start.mp4",
            }
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "seed recipes")
