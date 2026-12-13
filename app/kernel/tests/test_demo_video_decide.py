"""Which push regenerates the demo films, proven against real git history.

The film workflow mirrors the Screenshots workflow: an advisory run, never a
required check. The decision lives in `scripts/demo_video_decide.py` so the
path-to-recipe mapping is testable without GitHub, and merge-commit bodies
are ignored when scanning footers: GitHub writes an editable PR title into
the merge commit, and a title must not force a multi-minute film render —
the same trap the screenshot decision already guards.

Every repository here is a throwaway fixture built in `tmp_path`. The
workflow test parses the real `demo-videos.yml` and pins its contract: the
decide outputs feed a matrix render, and the publish job needs the render.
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

from scripts.demo_video_decide import decide, load_recipes, recipes_for_paths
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


# --- recipe loading and path mapping (the real recipes in docs/demos/) ---


def test_load_recipes_reads_the_four_shipped_recipes() -> None:
    recipes = load_recipes(ROOT)
    assert tuple(recipe.id for recipe in recipes) == ALL_RECIPES
    by_id = {recipe.id: recipe.packages for recipe in recipes}
    assert by_id["entity-interview"] == ("entity_interview",)
    assert by_id["first-start"] == ("first_start",)
    assert by_id["keep-the-plot-honest"] == ("plot_planning",)
    assert by_id["writing-continuation"] == ("writing_continuation",)


def test_web_change_regenerates_all_recipes() -> None:
    recipes = load_recipes(ROOT)
    selected = recipes_for_paths(["web/src/App.tsx"], recipes)
    assert selected == ALL_RECIPES


def test_package_change_regenerates_only_its_recipe() -> None:
    recipes = load_recipes(ROOT)
    selected = recipes_for_paths(["scripts/demo_video/packages/plot_planning.py"], recipes)
    assert selected == ("keep-the-plot-honest",)


def test_recipe_json_change_regenerates_only_that_recipe() -> None:
    recipes = load_recipes(ROOT)
    selected = recipes_for_paths(["docs/demos/first-start.json"], recipes)
    assert selected == ("first-start",)


def test_core_and_renderer_changes_regenerate_all_recipes() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "scripts/demo_video_cli.py",
        "scripts/demo_video_manifest.py",
        "scripts/demo_video/recorder.py",
        "video/src/DemoVideo.tsx",
        "i18n/en.json",
        "app/capabilities/writing/web/i18n/en.json",
        "app/kernel/llm/fake.py",
        "app/kernel/interchange/demos/dead-signal/index.json",
    ):
        assert recipes_for_paths([path], recipes) == ALL_RECIPES, path


def test_docs_and_asset_changes_regenerate_nothing() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "docs/demos/README.md",
        "CONTRIBUTING.md",
        "assets/video/entity-interview.mp4",
        "README.md",
    ):
        assert recipes_for_paths([path], recipes) == (), path


def test_non_en_catalog_changes_regenerate_nothing() -> None:
    # Capture is en-US for every recipe, so a de/fr-only catalog change
    # (shared, per-capability, overlay, or the generated lazy catalog
    # module) cannot alter a film frame.
    recipes = load_recipes(ROOT)
    for path in (
        "i18n/de.json",
        "i18n/fr.json",
        "app/capabilities/writing/web/i18n/de.json",
        "app/capabilities/writing/web/i18n/fr.json",
        "i18n/overlays/formality/de.json",
        "i18n/overlays/formality/fr.json",
        "i18n/registry/locales.json",
        "web/lib/generated/catalogs/de.ts",
        "web/lib/generated/catalogs/fr.ts",
        "web/lib/generated/overlays.ts",
    ):
        assert recipes_for_paths([path], recipes) == (), path


def test_web_test_and_non_pixel_changes_regenerate_nothing() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "web/components/ChromeFrame.test.tsx",
        "web/lib/i18n.test.ts",
        "app/capabilities/writing/web/SceneEditor.test.tsx",
        "web/lib/test/setup.ts",
        "web/lib/test/api.ts",
        "web/lib/test/workers.ts",
        "web/tsconfig.json",
        "web/tsconfig.tsbuildinfo",
        "web/.gitignore",
        "web/public/fonts/OFL.txt",
    ):
        assert recipes_for_paths([path], recipes) == (), path


def test_web_production_sources_still_regenerate_all() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "web/globals.css",
        "web/index.html",
        "web/vite.config.ts",
        "web/postcss.config.mjs",
        "web/package.json",
        "web/public/fonts/plus-jakarta-sans-latin-400.woff2",
        "web/lib/generated/catalogs.ts",
        "app/capabilities/writing/web/help/en/workspace.md",
    ):
        assert recipes_for_paths([path], recipes) == ALL_RECIPES, path


def test_video_test_doc_and_tooling_changes_regenerate_nothing() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "video/src/camera.test.ts",
        "video/src/copy.test.ts",
        "video/vitest.config.ts",
        "video/biome.video.json",
        "video/tsconfig.json",
        "video/.gitignore",
        "video/README.md",
    ):
        assert recipes_for_paths([path], recipes) == (), path


def test_video_renderer_sources_still_regenerate_all() -> None:
    recipes = load_recipes(ROOT)
    for path in (
        "video/src/DemoVideo.tsx",
        "video/remotion.config.ts",
        "video/package.json",
        "video/pnpm-lock.yaml",
        "video/public/fonts/plus-jakarta-sans-latin-400.woff2",
    ):
        assert recipes_for_paths([path], recipes) == ALL_RECIPES, path


def test_review_and_shutdown_helpers_regenerate_nothing() -> None:
    # review.py feeds only the contact sheets and timing table, and
    # shutdown.py only bounds process teardown; neither reaches the MP4.
    # The capture modules beside them still select every recipe.
    recipes = load_recipes(ROOT)
    for path in (
        "scripts/demo_video/review.py",
        "scripts/demo_video/shutdown.py",
    ):
        assert recipes_for_paths([path], recipes) == (), path
    for path in (
        "scripts/demo_video/alignment.py",
        "scripts/demo_video/focus.py",
        "scripts/demo_video/overlay.py",
        "scripts/demo_video/recorder.py",
    ):
        assert recipes_for_paths([path], recipes) == ALL_RECIPES, path


def test_unused_demo_archives_regenerate_nothing() -> None:
    # Every shipped recipe names dead-signal; the other bundled novels
    # are not captured into a film.
    recipes = load_recipes(ROOT)
    for path in (
        "app/kernel/interchange/demos/echoes-of-the-thornwall/metadata.json",
        "app/kernel/interchange/demos/im-stillen-wald/metadata.json",
    ):
        assert recipes_for_paths([path], recipes) == (), path
    assert (
        recipes_for_paths(
            ["app/kernel/interchange/demos/dead-signal/chapters/01-ghost-in-the-machine.md"],
            recipes,
        )
        == ALL_RECIPES
    )


# --- decide() against real git history ---


def test_push_without_a_trigger_path_skips(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert reason == "no film path changed and no regenerate override; skipping"
    assert recipes == ()


def test_push_with_de_catalog_change_skips(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "i18n/de.json")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert reason == "no film path changed and no regenerate override; skipping"
    assert recipes == ()


def test_push_with_en_catalog_change_selects_all(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "i18n/en.json")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


def test_push_with_package_change_selects_that_recipe(tmp_path: Path) -> None:
    # The fixture repo has no docs/demos recipes of its own, so seed the
    # minimal recipe set the mapping needs.
    repo = _init_repo(tmp_path)
    demos = repo / "docs" / "demos"
    demos.mkdir(parents=True)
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
    before = _head(repo)
    sha = _commit_change(repo, "scripts/demo_video/packages/first_start.py")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert recipes == ("first-start",)


def test_regenerate_footer_forces_all_recipes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    demos = repo / "docs" / "demos"
    demos.mkdir(parents=True)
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
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md", "docs\n\nDemo videos: regenerate")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


def test_skip_footer_suppresses_run_without_trigger_path(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "docs/notes.md", "docs\n\nDemo videos: skip")
    run, reason, recipes = decide("push", before, sha, repo)
    assert run is False
    assert reason == "override: skip requested and no film path changed"
    assert recipes == ()


def test_non_push_event_always_regenerates_all(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    demos = repo / "docs" / "demos"
    demos.mkdir(parents=True)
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
    _git(repo, "commit", "-m", "seed recipe")
    run, _reason, recipes = decide("schedule", ZERO_SHA, _head(repo), repo)
    assert run is True
    assert recipes == ("first-start",)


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
    assert reason == "no film path changed and no regenerate override; skipping"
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


# --- workflow contract ---


def test_demo_videos_workflow_keeps_the_advisory_contract() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow: dict[Any, Any] = yaml.safe_load(text)
    assert text.find("not a required check") != -1

    triggers: dict[Any, Any] = workflow.get(True) or workflow.get("on") or {}
    assert "workflow_dispatch" in triggers
    assert "schedule" in triggers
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


def test_demo_videos_decide_step_uses_the_shared_widening_core() -> None:
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert jobs["decide"]["permissions"] == {"contents": "read", "actions": "read"}

    widen = next(
        s
        for s in jobs["decide"]["steps"]
        if s.get("name") == "Widen the push range to the last successful run"
    )
    # The history lookup serves only the push range; a dispatch or schedule
    # decides from the event alone and must not pay for it.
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


def test_skip_footer_does_not_suppress_a_film_path_change(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    sha = _commit_change(repo, "web/src/App.tsx", "ui change\n\nDemo videos: skip")
    run, _reason, recipes = decide("push", before, sha, repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


def test_first_push_regenerates_all_seeded_recipes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    run, _reason, recipes = decide("push", ZERO_SHA, _head(repo), repo)
    assert run is True
    assert recipes == ("entity-interview", "first-start")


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


# --- decide CLI, recipe-shape and git-failure coverage ---


def test_main_prints_run_reason_and_recipes_for_both_shapes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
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
                "schedule",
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
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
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


# --- renamed/deleted recipe and package history ---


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
    assert reason == "no film path changed and no regenerate override; skipping"
    assert recipes == ()


def test_rename_recipe_json_selects_the_new_id(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _seed_two_recipes(repo)
    before = _head(repo)
    _git(repo, "mv", "docs/demos/first-start.json", "docs/demos/first-start-renamed.json")
    renamed = repo / "docs" / "demos" / "first-start-renamed.json"
    data = json.loads(renamed.read_text(encoding="utf-8"))
    data["id"] = "first-start-renamed"
    renamed.write_text(json.dumps(data), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "rename first-start recipe")
    sha = _head(repo)

    run, _reason, recipes = decide("push", before, sha, repo)

    assert run is True
    assert recipes == ("first-start-renamed",)


def test_recipes_for_paths_ignores_a_deleted_recipe_id() -> None:
    # The deleted side of a rename names a recipe the current tree no
    # longer loads: it must select nothing, never crash the selector.
    recipes = load_recipes(ROOT)

    assert recipes_for_paths(["docs/demos/first-start-renamed-away.json"], recipes) == ()
    assert recipes_for_paths(["scripts/demo_video/packages/gone_package.py"], recipes) == ()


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
    assert reason == "no film path changed and no regenerate override; skipping"
    assert recipes == ()
