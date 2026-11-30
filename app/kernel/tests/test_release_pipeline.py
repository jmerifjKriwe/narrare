"""The release pipeline: the tag is the only source of the released image.

release-please creates a tag and a draft Release; ``publish.yml`` builds and
gates the image from that tag and publishes the draft only in its final step.
Ordinary pull-request CI owns no approval-triggered artefact path.

The tag resolution, the draft wait and the previous-release lookup are shell
verdicts, so they are executed for real against fake ``gh`` and ``docker``
executables rather than read as text.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of bash, git and fakes, no shell
from pathlib import Path
from typing import Any, cast

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
PUBLISH = WORKFLOWS / "publish.yml"
CI = WORKFLOWS / "ci.yml"
CONFIG = ROOT / "release-please-config.json"

GATE_JOBS = ("container", "container-e2e", "container-upgrade", "container-external")
DRAFT_PUBLISH = 'gh release edit "$TAG" --draft=false --latest="$LATEST"'


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a leaked ``GIT_DIR`` from pointing fixture commits at another repo."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _load_yaml(path: Path) -> dict[str, Any]:
    # BaseLoader keeps `on` a string key: YAML 1.1 reads an unquoted `on` as
    # the boolean true, which hides the trigger from `workflow["on"]`. Every
    # scalar is a string here, so a workflow `true` is asserted as "true";
    # release-please-config.json keeps real JSON booleans.
    data: Any = yaml.load(
        path.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,  # noqa: S506 — scalars, lists and maps only
    )
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return cast("dict[str, Any]", data)


def _load_config() -> dict[str, Any]:
    data: Any = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "release-please-config.json is not an object"
    return cast("dict[str, Any]", data)


def _needs(job: dict[str, Any]) -> list[str]:
    needs: Any = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    assert isinstance(needs, list), "needs is neither a string nor a list"
    return [str(item) for item in cast("list[Any]", needs)]


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps: Any = job.get("steps", [])
    assert isinstance(steps, list), "steps is not a list"
    return cast("list[dict[str, Any]]", steps)


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in _steps(job):
        if step.get("name") == name:
            return step
    raise AssertionError(f"no step {name!r}")


def _outputs(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        values[key] = value
    return values


def test_release_please_keeps_the_release_draft_and_creates_the_tag() -> None:
    config = _load_config()

    assert config["draft"] is True
    assert config["force-tag-creation"] is True


def test_publish_runs_on_release_tags_and_manual_dispatch_only() -> None:
    workflow = _load_yaml(PUBLISH)
    trigger = workflow["on"]

    assert trigger["push"]["tags"] == ["v*"]
    assert "release" not in trigger
    assert trigger["workflow_dispatch"]["inputs"]["tag"]["required"] == "true"


def test_ci_keeps_no_approval_artefact_path() -> None:
    workflow = _load_yaml(CI)

    assert "pull_request_review" not in workflow["on"]
    for job in GATE_JOBS:
        assert job not in workflow["jobs"], f"ci.yml still owns {job!r}"
    assert not any(need in GATE_JOBS for need in _needs(workflow["jobs"]["ci-required"]))

    # The trigger, its concurrency suffix and the review guards are one
    # retirement: no review-event reference may survive anywhere in the file.
    text = CI.read_text(encoding="utf-8")
    assert "pull_request_review" not in text
    assert "github.event.review" not in text


def test_publish_owns_the_four_gates_and_publishes_the_draft_last() -> None:
    workflow = _load_yaml(PUBLISH)
    jobs = workflow["jobs"]

    assert "resolve" in jobs, "publish.yml is missing the resolve job"
    for job in GATE_JOBS:
        assert job in jobs, f"publish.yml is missing the {job!r} gate"
    assert "publish" in jobs
    assert set(_needs(jobs["publish"])) == set(GATE_JOBS) | {"resolve"}
    assert set(_needs(jobs["container"])) == {"resolve"}
    for job in GATE_JOBS[1:]:
        assert {"container", "resolve"} <= set(_needs(jobs[job]))

    publish = jobs["publish"]
    assert "if" not in publish, "publish must keep the default success condition"
    steps = _steps(publish)
    assert "if" not in steps[-1], "the final publish step must not be conditional"
    assert steps[-2].get("if") == "failure()"
    assert steps[-2].get("name") == "Say so when the promotion did not happen"

    runs = [str(step.get("run", "")) for step in steps]
    assert DRAFT_PUBLISH in runs[-1], "the draft is not published by the final step"
    assert all(DRAFT_PUBLISH not in run for run in runs[:-1]), (
        "a step before the final one publishes the draft"
    )


def test_draft_visibility_write_stays_out_of_the_build_job() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]

    # A draft Release is visible only with push access, so the resolve job
    # needs contents: write; the build job only reads the checked-out tag.
    assert jobs["resolve"]["permissions"]["contents"] == "write"
    assert jobs["container"]["permissions"]["contents"] == "read"
    assert jobs["container"]["permissions"]["packages"] == "write"


def test_every_gate_pulls_the_one_candidate_and_the_tag() -> None:
    workflow = _load_yaml(PUBLISH)
    jobs = workflow["jobs"]

    _step(jobs["resolve"], "Resolve the tag and wait for its draft")

    container = jobs["container"]
    build = next(
        step
        for step in _steps(container)
        if str(step.get("uses", "")).startswith("docker/build-push")
    )
    assert build["with"]["build-args"].strip() == "REVISION=${{ needs.resolve.outputs.commit }}"
    push = _step(container, "Push the tested image under its commit")
    assert push["env"]["SOURCE"] == "${{ needs.resolve.outputs.source }}"
    assert container["outputs"]["source"] == "${{ needs.resolve.outputs.source }}"

    for job in GATE_JOBS[1:]:
        steps = _steps(jobs[job])
        checkout = next(
            step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ needs.resolve.outputs.tag }}"
        pull = _step(jobs[job], "Pull the image the smoke passed")
        assert pull["env"]["SOURCE"] == "${{ needs.resolve.outputs.source }}"

    promote = _step(jobs["publish"], "Promote the tested digest to the version tags")
    assert promote["env"]["SOURCE"] == "${{ needs.container.outputs.source }}"

    assert "pull_request" not in PUBLISH.read_text(encoding="utf-8")


def test_release_notes_are_read_before_they_are_edited() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]

    for step in _steps(jobs["publish"]):
        run = str(step.get("run", ""))
        if "--notes-file" not in run:
            continue
        assert "<(" not in run, f"{step.get('name')!r} uses process substitution"
        assert run.index("gh release view") < run.index("gh release edit")


def _fake_tools(
    tmp_path: Path,
    releases: list[str],
    existing: set[str],
    inspect_error: str = "",
    draft: str = "true",
    view_status: int = 0,
) -> tuple[Path, Path, Path]:
    """A PATH holding a ``gh`` that answers releases and a ``docker`` that inspects."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "releases").write_text("".join(f"{tag}\n" for tag in releases), encoding="utf-8")
    (tmp_path / "existing").write_text(
        "".join(f"{image}\n" for image in sorted(existing)), encoding="utf-8"
    )
    gh_log = tmp_path / "gh-log"
    gh_log.write_text("", encoding="utf-8")
    docker_log = tmp_path / "docker-log"
    docker_log.write_text("", encoding="utf-8")

    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_GH_LOG"\n'
        'if [ "${1:-}" = release ] && [ "${2:-}" = view ]; then\n'
        '  if [ "${FAKE_VIEW_STATUS:-0}" != 0 ]; then exit "${FAKE_VIEW_STATUS}"; fi\n'
        '  case " $* " in\n'
        '    *" --json body "*) cat "${FAKE_BODY:?}"; exit 0 ;;\n'
        "  esac\n"
        "  printf '%s\\n' \"${FAKE_DRAFT:-true}\"\n"
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = release ] && [ "${2:-}" = edit ]; then\n'
        '  previous=""\n'
        '  for argument in "$@"; do\n'
        '    if [ "$previous" = --notes-file ]; then\n'
        '      cp "$argument" "${FAKE_NOTES_OUT:?}"; exit 0\n'
        "    fi\n"
        '    previous="$argument"\n'
        "  done\n"
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = release ] && [ "${2:-}" = list ]; then\n'
        '  if [ "${FAKE_LIST_STATUS:-0}" != 0 ]; then exit "${FAKE_LIST_STATUS}"; fi\n'
        '  cat "$FAKE_RELEASES"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)

    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_DOCKER_LOG"\n'
        'if [ "${1:-}" = buildx ] && [ "${2:-}" = imagetools ] && [ "${3:-}" = inspect ]; then\n'
        '  image="${4:-}"\n'
        '  if grep -qxF "$image" "$FAKE_EXISTING"; then exit 0; fi\n'
        '  if [ -n "${FAKE_INSPECT_ERROR:-}" ]; then\n'
        "    printf '%s\\n' \"$FAKE_INSPECT_ERROR\" >&2\n"
        "  else\n"
        "    printf 'ERROR: %s: not found\\n' \"$image\" >&2\n"
        "  fi\n"
        "  exit 1\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    return bin_dir, gh_log, docker_log


def _base_env(bin_dir: Path, tmp_path: Path, output: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "token-123",
        "GH_REPO": "Owner/Repo",
        "GITHUB_OUTPUT": str(output),
        "FAKE_GH_LOG": str(tmp_path / "gh-log"),
        "FAKE_DOCKER_LOG": str(tmp_path / "docker-log"),
        "FAKE_RELEASES": str(tmp_path / "releases"),
        "FAKE_EXISTING": str(tmp_path / "existing"),
        "FAKE_INSPECT_ERROR": "",
        "FAKE_LIST_STATUS": "0",
    }


def _run_previous_lookup(
    tmp_path: Path,
    releases: list[str],
    existing: set[str],
    inspect_error: str = "",
) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
    step = _step(
        _load_yaml(PUBLISH)["jobs"]["container-upgrade"], "Find the previous release's image"
    )
    run = step.get("run")
    assert isinstance(run, str), "the previous-release step has no shell script"

    bin_dir, gh_log, docker_log = _fake_tools(tmp_path, releases, existing, inspect_error)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "IMAGE": "ghcr.io/owner/repo",
        "FAKE_INSPECT_ERROR": inspect_error,
        "FAKE_VIEW_STATUS": "0",
        "FAKE_DRAFT": "true",
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, output, docker_log, gh_log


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
    )


def _resolve_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: fixture")
    return repo, _git(repo, "rev-parse", "HEAD").stdout.strip()


def _run_resolve(
    tmp_path: Path,
    *,
    draft: str = "true",
    view_status: int = 0,
    attempts: int = 2,
    tag_input: str = "",
    ref_name: str = "v1.2.3",
) -> tuple[subprocess.CompletedProcess[str], Path, str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["resolve"], "Resolve the tag and wait for its draft")
    run = step.get("run")
    assert isinstance(run, str), "the resolve step has no shell script"

    repo, sha = _resolve_repo(tmp_path)
    bin_dir, _gh_log, _docker_log = _fake_tools(
        tmp_path, [], set(), draft=draft, view_status=view_status
    )
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "GITHUB_REPOSITORY": "Owner/Repo",
        "TAG_INPUT": tag_input,
        "REF_NAME": ref_name,
        "DRAFT_WAIT_ATTEMPTS": str(attempts),
        "DRAFT_WAIT_INTERVAL_SECONDS": "0",
        "FAKE_VIEW_STATUS": str(view_status),
        "FAKE_DRAFT": draft,
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, output, sha


def test_previous_release_falls_back_to_an_older_existing_image(tmp_path: Path) -> None:
    completed, output, docker_log, gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v0.6.1", "v0.6.0", "v0.3.1"],
        existing={"ghcr.io/owner/repo:0.3.1"},
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {"image": "ghcr.io/owner/repo:0.3.1"}
    calls = docker_log.read_text(encoding="utf-8")
    assert "pull ghcr.io/owner/repo:0.3.1" in calls
    assert "pull ghcr.io/owner/repo:0.6.1" not in calls
    gh_calls = gh_log.read_text(encoding="utf-8")
    assert "--exclude-drafts" in gh_calls
    assert "--limit 100" in gh_calls


def test_no_releases_skips_the_upgrade(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=[], existing=set()
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")
    assert "first container release" in completed.stdout


def test_no_release_with_an_image_skips_the_upgrade(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=["v0.6.1", "v0.6.0"], existing=set()
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")


def test_an_inspect_error_other_than_not_found_fails(tmp_path: Path) -> None:
    completed, output, _docker_log, _gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v0.6.1"],
        existing=set(),
        inspect_error="unauthorized: authentication required",
    )

    assert completed.returncode != 0
    assert _outputs(output) == {}
    assert "unauthorized" in completed.stdout + completed.stderr


def test_resolve_waits_for_the_draft_and_exports_the_tag_identity(tmp_path: Path) -> None:
    completed, output, sha = _run_resolve(tmp_path)

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {
        "tag": "v1.2.3",
        "version": "1.2.3",
        "commit": sha,
        "image": "ghcr.io/owner/repo",
        "major_minor": "1.2",
        "source": f"ghcr.io/owner/repo:sha-{sha}",
    }


def test_resolve_refuses_an_already_published_release(tmp_path: Path) -> None:
    completed, output, _sha = _run_resolve(tmp_path, draft="false")

    assert completed.returncode != 0
    assert "already published" in completed.stdout
    assert _outputs(output) == {}


def test_resolve_fails_when_the_draft_never_appears(tmp_path: Path) -> None:
    completed, output, _sha = _run_resolve(tmp_path, view_status=1, attempts=2)

    assert completed.returncode != 0
    assert "no GitHub Release" in completed.stdout
    assert _outputs(output) == {}


def test_publish_keeps_the_release_security_envelope() -> None:
    workflow = _load_yaml(PUBLISH)
    publish = workflow["jobs"]["publish"]

    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    assert publish["environment"] == "release"
    assert publish["permissions"]["id-token"] == "write"
    assert "attestations" not in publish["permissions"], (
        "publish grants attestations: write without an attestation step"
    )


def test_a_successful_retry_drops_stale_workflow_blocks_first() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    names = [step.get("name") for step in _steps(publish)]

    assert "Remove stale workflow blocks from the draft notes" in names
    assert names.index("Remove stale workflow blocks from the draft notes") < names.index(
        "Record the digest and the size in the draft notes"
    )


def _run_notes_cleanup(tmp_path: Path, body: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    steps = _steps(_load_yaml(PUBLISH)["jobs"]["publish"])
    cleanup = next(
        (
            step
            for step in steps
            if step.get("name") == "Remove stale workflow blocks from the draft notes"
        ),
        None,
    )
    assert cleanup is not None, "publish has no stale-notes cleanup step"
    run = cleanup.get("run")
    assert isinstance(run, str), "the stale-warning cleanup step has no shell script"

    bin_dir, _gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    body_path = tmp_path / "draft-body"
    body_path.write_text(body, encoding="utf-8")
    notes_out = tmp_path / "edited-notes"
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v1.2.3",
        "FAKE_BODY": str(body_path),
        "FAKE_NOTES_OUT": str(notes_out),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, notes_out


def test_warning_cleanup_removes_only_the_workflow_block(tmp_path: Path) -> None:
    body = (
        "## What's Changed\n"
        "\n"
        "* a real change by @someone in #1\n"
        "\n"
        "---\n"
        "**⚠ No image was published.** ghcr.io/owner/repo was not promoted; "
        "the Release stays a draft. See the Publish workflow run for the failing step.\n"
    )

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the successful retry did not rewrite the draft notes"
    assert notes_out.read_text(encoding="utf-8") == (
        "## What's Changed\n\n* a real change by @someone in #1\n"
    )


def test_cleanup_removes_an_old_digest_block(tmp_path: Path) -> None:
    body = (
        "## What's Changed\n"
        "\n"
        "* a real change by @someone in #1\n"
        "\n"
        "---\n"
        "**Image:** `ghcr.io/owner/repo:0.5.0` · digest `sha256:old` · "
        "candidate size 100 bytes · pull by digest for production.\n"
        "The image was built from tag `v0.5.0` and gated by the tag workflow; "
        "every published tag names this digest.\n"
    )

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the successful retry did not rewrite the draft notes"
    assert notes_out.read_text(encoding="utf-8") == (
        "## What's Changed\n\n* a real change by @someone in #1\n"
    )


def test_warning_cleanup_leaves_clean_notes_unedited(tmp_path: Path) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert not notes_out.exists(), "clean notes were rewritten without a stale block"
    assert "no stale workflow block" in completed.stdout


SHARED_TAG_STEP = "Choose the shared tags this release may move"
PROMOTE_STEP = "Promote the tested digest to the version tags"
PUBLISH_STEP = "Publish the draft"


def _publish_steps() -> list[dict[str, Any]]:
    return _steps(_load_yaml(PUBLISH)["jobs"]["publish"])


def _run_shared_tags(
    tmp_path: Path,
    published: list[str],
    *,
    version: str = "0.6.2",
    list_status: int = 0,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str], str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], SHARED_TAG_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the shared-tag step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(tmp_path, published, set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "VERSION": version,
        "FAKE_LIST_STATUS": str(list_status),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, _outputs(output), gh_log.read_text(encoding="utf-8")


def test_the_shared_tags_decision_wiring_is_exact() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    decision = _step(publish, SHARED_TAG_STEP)
    promote = _step(publish, PROMOTE_STEP)
    final = _step(publish, PUBLISH_STEP)

    assert decision["id"] == "shared"
    assert decision["env"]["VERSION"] == "${{ needs.resolve.outputs.version }}"
    assert promote["env"]["PROMOTE_MINOR"] == "${{ steps.shared.outputs.promote_minor }}"
    assert promote["env"]["PROMOTE_LATEST"] == "${{ steps.shared.outputs.promote_latest }}"
    assert final["env"]["LATEST"] == "${{ steps.shared.outputs.promote_latest }}"


@pytest.mark.parametrize(
    ("published", "version", "promote_minor", "promote_latest"),
    [
        # No published release yet: both shared tags may move.
        ([], "0.6.2", "true", "true"),
        # The candidate is newer than its line and overall.
        (["v0.6.1"], "0.6.2", "true", "true"),
        # An older draft finishing after a newer release moves nothing shared.
        (["v0.6.3"], "0.6.2", "false", "false"),
        # A newer line blocks only latest; the candidate tops its own line.
        (["v0.7.0"], "0.6.2", "true", "false"),
        # A newer release in both the line and overall blocks both.
        (["v0.6.3", "v0.7.0"], "0.6.2", "false", "false"),
        # Equality is not backward: a re-run may republish its own version.
        (["v0.6.2"], "0.6.2", "true", "true"),
        # Patch numbers compare as numbers, not strings: 10 is newer than 9.
        (["v0.6.9"], "0.6.10", "true", "true"),
        # Tags that are not strict vMAJOR.MINOR.PATCH are not releases.
        (["nightly", "v0.6.1", "release-0.9.0", "v0.7"], "0.6.2", "true", "true"),
    ],
)
def test_shared_tags_move_only_forward(
    tmp_path: Path,
    published: list[str],
    version: str,
    promote_minor: str,
    promote_latest: str,
) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, published, version=version)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {
        "promote_minor": promote_minor,
        "promote_latest": promote_latest,
    }


def test_the_decision_reads_only_published_release_tags(tmp_path: Path) -> None:
    completed, _outputs, gh_log = _run_shared_tags(tmp_path, ["v0.6.1"])

    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = [line.split() for line in gh_log.splitlines()]
    assert [
        "release",
        "list",
        "--exclude-drafts",
        "--limit",
        "100",
        "--json",
        "tagName",
        "--jq",
        ".[].tagName",
    ] in calls


def test_a_failed_release_list_decides_nothing(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["v0.6.1"], list_status=1)

    assert completed.returncode != 0
    assert outputs == {}, "a failed list must not promote anything"


def test_an_invalid_candidate_version_fails_closed(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["v0.6.1"], version="0.6.2-rc1")

    assert completed.returncode != 0
    assert outputs == {}, "a failed decision must not promote anything"
    assert "MAJOR.MINOR.PATCH" in completed.stdout + completed.stderr


def test_the_shared_tag_decision_runs_before_promotion() -> None:
    names = [step.get("name") for step in _publish_steps()]

    assert names.index(SHARED_TAG_STEP) < names.index(PROMOTE_STEP)
    assert names.index(SHARED_TAG_STEP) < names.index(PUBLISH_STEP)


def test_the_final_publish_job_serializes_every_tag_globally() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    concurrency = publish["concurrency"]

    group = str(concurrency["group"])
    assert group.strip(), "the promotion lane needs a name"
    assert "${{" not in group, "the promotion lane must be a constant shared by every tag"
    assert concurrency["cancel-in-progress"] == "false"


def _run_promotion(
    tmp_path: Path, promote_minor: str, promote_latest: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PROMOTE_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the promotion step has no shell script"

    bin_dir, _gh_log, docker_log = _fake_tools(tmp_path, [], set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "IMAGE": "ghcr.io/owner/repo",
        "SOURCE": "ghcr.io/owner/repo:sha-abc123",
        "VERSION": "0.6.2",
        "MAJOR_MINOR": "0.6",
        "PROMOTE_MINOR": promote_minor,
        "PROMOTE_LATEST": promote_latest,
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, docker_log.read_text(encoding="utf-8").split()


@pytest.mark.parametrize(
    ("promote_minor", "promote_latest", "expected"),
    [
        (
            "false",
            "false",
            ["ghcr.io/owner/repo:0.6.2"],
        ),
        (
            "true",
            "false",
            ["ghcr.io/owner/repo:0.6.2", "ghcr.io/owner/repo:0.6"],
        ),
        (
            "false",
            "true",
            ["ghcr.io/owner/repo:0.6.2", "ghcr.io/owner/repo:latest"],
        ),
        (
            "true",
            "true",
            [
                "ghcr.io/owner/repo:0.6.2",
                "ghcr.io/owner/repo:0.6",
                "ghcr.io/owner/repo:latest",
            ],
        ),
    ],
)
def test_promotion_moves_the_version_tag_always_and_the_shared_tags_conditionally(
    tmp_path: Path,
    promote_minor: str,
    promote_latest: str,
    expected: list[str],
) -> None:
    completed, tokens = _run_promotion(tmp_path, promote_minor, promote_latest)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert tokens[:3] == ["buildx", "imagetools", "create"]
    expected_arguments = [value for tag in expected for value in ("--tag", tag)]
    assert tokens[3:] == [*expected_arguments, "ghcr.io/owner/repo:sha-abc123"], (
        "the promotion must name exactly the tags the decision allowed"
    )


def _run_publish(tmp_path: Path, latest: str) -> tuple[subprocess.CompletedProcess[str], str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PUBLISH_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the publish step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v0.6.2",
        "LATEST": latest,
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, gh_log.read_text(encoding="utf-8")


@pytest.mark.parametrize("latest", ["true", "false"])
def test_publish_uses_the_computed_latest_flag(tmp_path: Path, latest: str) -> None:
    completed, gh_log = _run_publish(tmp_path, latest)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert f"release edit v0.6.2 --draft=false --latest={latest}" in gh_log


def test_publish_refuses_an_undecided_latest_flag(tmp_path: Path) -> None:
    completed, gh_log = _run_publish(tmp_path, "")

    assert completed.returncode != 0
    assert "did not decide" in completed.stdout + completed.stderr
    assert "release edit" not in gh_log, "an undecided release must never publish"
