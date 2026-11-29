"""The resolver's contract: one answer per set of changed paths, and every
fallback says why. Mapping tests pin the path tables against a fixed
capability set; one test guards the real checkout's seven-suite discovery.
The git-backed tests and every CLI mode run against a miniature repository
built in tmp_path, so the fixture, not Narrare, is what changes.
"""

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of git and this script, no shell
import sys
from pathlib import Path

import pytest

from scripts import affected
from scripts.affected import changed, default_base, known_capabilities, resolve, suite_capabilities

# The checkout's own root — scripts/ sits directly under it — for the one
# test where the real directories, not the fixture's, are the subject.
REPO_ROOT = Path(affected.__file__).resolve().parent.parent

# The fixture's capability set: the suites the resolver's mapping tests run
# against. `settings` is here because it is the harness smoke suite — the
# workflow tests below resolve a harness change to it.
FIXTURE_CAPABILITIES = ("chat", "settings", "writing")


@pytest.fixture(autouse=True)
def _capability_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the capability set to the fixture's three suites.

    The tests stand in tmp_path, where a miniature app/capabilities tree
    holds exactly chat, settings and writing as suites, plus notes — a known
    capability with tests but no e2e/, so suite discovery skips it while
    capability identity keeps it known. The mapping tests pass whether or
    not Narrare itself is present; the git-backed fixtures chdir further,
    into their repo.
    """
    for name in FIXTURE_CAPABILITIES:
        capability = tmp_path / "app" / "capabilities" / name
        (capability / "e2e").mkdir(parents=True)
        (capability / "capability.yaml").write_text("", encoding="utf-8")
    notes = tmp_path / "app" / "capabilities" / "notes"
    (notes / "tests").mkdir(parents=True)
    (notes / "capability.yaml").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide git's location variables from the test process itself.

    Git exports GIT_DIR (and, in some versions, GIT_INDEX_FILE) while it
    runs hooks, and that environment reaches any Python process a hook or a
    local command spawns — no configured hook runs pytest today, so the
    protection is about the inherited variables, not an imagined suite: with
    a leaked GIT_DIR, git resolves every call — the fixtures', and the
    resolver's in-process ones — to the repository whose hook is running
    instead of the miniature one in tmp_path.
    """
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _git(repo: Path, *args: str) -> None:
    executable = shutil.which("git")
    assert executable is not None, "git is required to build the fixture repository"
    subprocess.run([executable, *args], cwd=repo, check=True, capture_output=True)  # noqa: S603


def _make_repo(tmp_path: Path, *, remote: bool, ahead: bool) -> Path:
    """A miniature Narrare: three capability suites, one commit past the base."""
    repo = tmp_path / "narrare"
    for directory in (
        "app/capabilities/chat/e2e",
        "app/capabilities/settings/e2e",
        "app/capabilities/writing/e2e",
        "app/kernel",
        "i18n",
        "web",
    ):
        (repo / directory).mkdir(parents=True)
    (repo / "app/capabilities/chat/e2e/test_chat.py").write_text("", encoding="utf-8")
    (repo / "app/capabilities/settings/e2e/test_settings.py").write_text("", encoding="utf-8")
    (repo / "app/capabilities/writing/e2e/test_writing.py").write_text("", encoding="utf-8")
    for name in FIXTURE_CAPABILITIES:
        (repo / "app" / "capabilities" / name / "capability.yaml").write_text("", encoding="utf-8")
    (repo / "justfile").write_text("check:\n    echo ok\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    if remote:
        _git(repo, "update-ref", "refs/remotes/narrare/main", "HEAD")
        _git(repo, "symbolic-ref", "refs/remotes/narrare/HEAD", "refs/remotes/narrare/main")
        _git(repo, "remote", "add", "narrare", str(tmp_path / "upstream"))
    if ahead:
        (repo / "app/capabilities/writing/x.py").write_text("", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "writing change")
    return repo


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """One committed change past narrare/main; the worktree is clean."""
    made = _make_repo(tmp_path, remote=True, ahead=True)
    monkeypatch.chdir(made)
    return made


@pytest.fixture
def repo_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """HEAD sits exactly on narrare/main; nothing is touched."""
    made = _make_repo(tmp_path, remote=True, ahead=False)
    monkeypatch.chdir(made)
    return made


@pytest.fixture
def repo_without_remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No remote and no remote refs: no base can be resolved."""
    made = _make_repo(tmp_path, remote=False, ahead=False)
    monkeypatch.chdir(made)
    return made


def _make_suiteless_repo(tmp_path: Path, *, touched: list[str]) -> Path:
    """A miniature Narrare with no e2e suite anywhere: the rebuild interim.

    The same shape `_make_repo` builds — base commit, remote refs, then one
    commit touching `touched` — minus every suite, so the interim tests
    resolve a real diff through the same git path CI uses.
    """
    repo = tmp_path / "narrare"
    for directory in (
        "app/capabilities/notes/tests",
        "app/kernel",
        "web",
        ".github/workflows",
    ):
        (repo / directory).mkdir(parents=True)
    (repo / "app/capabilities/notes/capability.yaml").write_text("", encoding="utf-8")
    (repo / "justfile").write_text("check:\n    echo ok\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/narrare/main", "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/narrare/HEAD", "refs/remotes/narrare/main")
    _git(repo, "remote", "add", "narrare", str(tmp_path / "upstream"))
    for path in touched:
        (repo / path).write_text("", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "interim change")
    return repo


def run(args: list[str], *, stderr: bool = False, cwd: Path | None = None) -> str:
    """Run the checkout's script as CI does, from a chosen working directory."""
    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(Path(affected.__file__)), *args],
        check=True,
        capture_output=True,
        text=True,
        cwd=cwd if cwd is not None else Path.cwd(),
    )
    output = completed.stderr if stderr else completed.stdout
    assert output is not None
    return output


def run_status(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the script without check=True: the exit status is the subject."""
    return subprocess.run(  # noqa: S603
        [sys.executable, str(Path(affected.__file__)), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_a_capability_path_owes_that_suite():
    assert resolve(["app/capabilities/writing/web/editor.tsx"]).capabilities == ["writing"]


def test_two_capabilities_are_sorted_and_deduplicated():
    r = resolve(
        ["app/capabilities/writing/a", "app/capabilities/chat/b", "app/capabilities/writing/c"]
    )
    assert r.capabilities == ["chat", "writing"]


def test_a_shared_surface_owes_every_suite():
    for path in (
        "web/vite.config.ts",
        "app/kernel/testing/stack.py",
        "i18n/de.json",
        "justfile",
        "uv.lock",
        "app/api/router.py",
        "app/generated/client.ts",
        "pyproject.toml",
        "pnpm-lock.yaml",
    ):
        assert resolve([path]).capabilities is None, path


def test_a_workflow_change_owes_only_the_smoke_suite():
    """A harness change proves the CI itself works — one fast real suite is
    the smoke, not every suite. The workflows take the place `ci.yml` held
    in SHARED; the actions one composite action can break too. The bare
    directory paths count too — a direct caller may pass the directory
    itself, and the inert `.github/` entry would swallow it into owing
    nothing (`changed()` decides CI's inputs, and always lists files).
    The reason line is pinned too: it is how the stderr trace names the
    harness class, and what separates this None-adjacent answer from the
    fail-open one below."""
    for path in (
        ".github/workflows/ci.yml",
        ".github/workflows/nightly.yml",
        ".github/workflows/_e2e.yml",
        ".github/actions/setup/action.yml",
        ".github/workflows",
        ".github/actions",
    ):
        resolution = resolve([path])
        assert resolution.capabilities == ["settings"], path
        assert resolution.reason == "harness change: smoke suite only", path


def test_a_harness_change_without_a_known_smoke_suite_fails_open():
    """Both halves are pinned, so this went red against the old SHARED
    table too: there the workflow path returned None under the
    `is a shared surface` reason, not the harness one."""
    resolution = resolve([".github/workflows/ci.yml"], known={"chat"})
    assert resolution.capabilities is None
    assert resolution.reason == "harness change: smoke suite not found — all suites"


def test_an_inert_path_beside_a_harness_change_does_not_win():
    """Inert paths owe nothing and say nothing — they do not turn a harness
    change into the no-suites answer. The reason names the harness class
    the smoke comes from."""
    resolution = resolve([".github/workflows/ci.yml", "docs/x.md"])
    assert resolution.capabilities == ["settings"]
    assert "harness" in resolution.reason


def test_a_harness_change_beside_anything_else_lets_the_product_win():
    """Regression pin of the mixing rule — fail toward more suites, never
    fewer. It went green on its first run; this test exists so a later
    reordering in resolve cannot quietly reverse it (recorded as a pin,
    not RED evidence). A shared path, a capability path, an unknown path —
    each decides beside a harness path:"""
    assert resolve([".github/workflows/nightly.yml", "app/kernel/stack.py"]).capabilities is None
    assert resolve(
        [".github/actions/setup/action.yml", "app/capabilities/chat/x.py"]
    ).capabilities == ["chat"]
    assert resolve([".github/workflows/ci.yml", "newdir/thing.txt"]).capabilities is None


def test_the_root_conftest_owes_every_suite():
    assert resolve(["app/conftest.py"]).capabilities is None


def test_the_capabilities_conftest_owes_every_suite():
    assert resolve(["app/capabilities/conftest.py"]).capabilities is None


def test_an_unknown_capability_dir_owes_every_suite():
    assert resolve(["app/capabilities/nope/e2e/test_x.py"]).capabilities is None


def test_a_known_capability_without_e2e_owes_the_smoke_suite():
    """`notes` is known but suite-less, so shared startup still gets a smoke run."""
    assert "notes" in known_capabilities()
    assert "notes" not in suite_capabilities()
    resolution = resolve(["app/capabilities/notes/x.py"])
    assert resolution.capabilities == ["settings"]
    assert "known capability without an e2e suite: smoke suite only" in resolution.reason


def test_a_suite_less_capability_without_a_smoke_suite_fails_open():
    resolution = resolve(
        ["app/capabilities/notes/x.py"], known={"notes", "writing"}, suites={"writing"}
    )
    assert resolution.capabilities is None
    assert "smoke suite not found" in resolution.reason


def test_a_known_capability_without_an_e2e_suite_is_not_expanded_by_all():
    assert json.loads(run(["--all", "--json"])) == sorted(FIXTURE_CAPABILITIES)
    assert "notes" not in suite_capabilities()


def test_the_real_checkout_discovers_all_seven_suites(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    expected = {
        "chat",
        "knowledge",
        "planning",
        "prompts",
        "settings",
        "setup",
        "writing",
    }
    # More suite-less capabilities may legitimately exist; only the suite set
    # is exact. The synthetic notes test pins the known-without-suite branch.
    assert expected <= known_capabilities()
    assert suite_capabilities() == expected


def test_web_tooling_paths_owe_nothing():
    for path in (
        "web/scripts/generate-notices.mjs",
        "web/scripts/generate-notices.test.ts",
        "web/lib/test/setup.ts",
        "web/lib/test/catalogs.ts",
    ):
        assert resolve([path]).capabilities == [], path


def test_web_tooling_beside_a_shared_web_path_owes_every_suite():
    assert resolve(["web/scripts/generate-notices.mjs", "web/vite.config.ts"]).capabilities is None


def test_an_explicit_unknown_scope_is_a_usage_error():
    completed = run_status(["--paths", "chatt"])
    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "not a known capability" in completed.stderr


def test_paths_a_known_capability_without_a_suite_prints_the_smoke_suite():
    assert run(["--paths", "notes"]).split() == ["app/capabilities/settings/e2e/"]
    assert "known capability without an e2e suite: smoke suite only" in run(
        ["--paths", "notes"], stderr=True
    )


def test_a_known_capability_without_a_suite_keeps_its_sibling_suite():
    assert resolve(["app/capabilities/notes/x", "app/capabilities/writing/y"]).capabilities == [
        "settings",
        "writing",
    ]


def test_a_shared_surface_change_in_the_interim_owes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A shared surface still answers every suite in the mapping — but with
    no suite in the repo nothing can be owed, so the script prints the
    interim reason and exits 0. A green gate over an empty set is honest
    here, not the anti-goal the old exit 3 guarded: nothing is owed, so
    nothing is being waved through."""
    repo = _make_suiteless_repo(tmp_path, touched=["web/vite.config.ts"])
    monkeypatch.chdir(repo)
    completed = run_status(["--json"])
    assert completed.returncode == 0
    assert json.loads(completed.stdout) == []
    assert "rebuild interim" in completed.stderr


def test_a_harness_change_in_the_interim_owes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A CI-definition change resolves to the smoke suite — but the smoke
    (settings today) was demolished with the UIs, so with no suite anywhere
    the harness answer is the interim empty set at exit 0, not the old
    smoke-not-found answer that reddened the gate."""
    repo = _make_suiteless_repo(tmp_path, touched=[".github/workflows/ci.yml"])
    monkeypatch.chdir(repo)
    completed = run_status(["--json"])
    assert completed.returncode == 0
    assert json.loads(completed.stdout) == []
    assert "rebuild interim" in completed.stderr


def test_paths_all_in_the_interim_prints_nothing_and_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """`--paths all` — the nightly's scope — owes every suite by
    definition; with none in the repo it prints nothing, says why on
    stderr and exits 0."""
    broken = tmp_path / "broken"
    (broken / "app/capabilities/notes/tests").mkdir(parents=True)
    monkeypatch.chdir(broken)
    completed = run_status(["--paths", "all"])
    assert completed.returncode == 0
    assert completed.stdout.strip() == ""
    assert "rebuild interim" in completed.stderr


@pytest.mark.parametrize(
    ("args", "json_mode"),
    [
        (["--all", "--json"], True),
    ],
    ids=["all"],
)
def test_the_interim_answers_every_suite_route_with_the_empty_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], json_mode: bool
):
    """The old gate's remaining routes, re-pinned for the interim: empty
    discovery no longer reddens the gate, because with no suite in the
    repo nothing is owed and the empty set with the interim reason is the
    honest answer (`--paths all`, the shared-surface and the harness routes
    are pinned separately). Exit 3 stays reserved for suites owed but
    unnameable — a state the interim cannot produce."""
    broken = tmp_path / "broken"
    (broken / "app/capabilities/notes/tests").mkdir(parents=True)
    monkeypatch.chdir(broken)
    completed = run_status(args)
    assert completed.returncode == 0
    assert "rebuild interim" in completed.stderr
    if json_mode:
        assert json.loads(completed.stdout) == []


def test_a_suite_less_capability_in_the_interim_owes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    repo = _make_suiteless_repo(tmp_path, touched=["app/capabilities/notes/x.py"])
    monkeypatch.chdir(repo)
    completed = run_status(["--json"])
    assert completed.returncode == 0
    assert json.loads(completed.stdout) == []
    assert "rebuild interim" in completed.stderr


def test_docs_and_tooling_owe_nothing():
    r = resolve(
        [
            ".bestpractices.json",
            "docs/x.md",
            "README.md",
            "scripts/affected.py",
            "assets/screenshots/01.png",
            "docker-compose.dev.yml",
            ".pre-commit-config.yaml",
            "CHANGELOG.md",
            "LICENSE",
            "AGENTS.md",
            "CONTRIBUTING.md",
            "TESTING.md",
            ".release-please-manifest.json",
            ".github/dependabot.yml",
        ]
    )
    assert r.capabilities == []


def test_an_unknown_path_owes_every_suite():
    assert resolve(["newdir/thing.txt"]).capabilities is None


def test_a_release_pr_owes_nothing_even_for_a_lockfile():
    files = ["pyproject.toml", "uv.lock", "CHANGELOG.md"]
    assert resolve(files, release=True).capabilities == []
    assert resolve(files).capabilities is None  # without the flag: shared surface


def test_changed_lists_the_diff_against_the_base(repo: Path):
    assert changed("narrare/main", worktree=False) == ["app/capabilities/writing/x.py"]


def test_an_unreadable_base_is_not_an_empty_change(repo: Path):
    assert changed("no-such-ref", worktree=False) is None


def test_worktree_adds_uncommitted_and_untracked_paths(repo: Path):
    # commit one writing file; leave an untracked chat file uncommitted
    (repo / "app/capabilities/chat/y.py").write_text("", encoding="utf-8")
    assert changed("narrare/main", worktree=True) == [
        "app/capabilities/chat/y.py",
        "app/capabilities/writing/x.py",
    ]


def _advance_base(repo: Path) -> None:
    """Commit a kernel file and make it the base: the move under test then
    leaves a tracked shared-surface path behind."""
    (repo / "app/kernel/moved.py").write_text("", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "kernel file")
    _git(repo, "update-ref", "refs/remotes/narrare/main", "HEAD")


def test_a_moved_file_counts_under_both_its_paths(repo: Path):
    """Rename detection lists a pure move under the new path only, so a move
    OUT of app/kernel/ would owe only the destination's suite — the shared
    surface it left would never reach the resolver. A move is a delete plus
    an add, and both paths count."""
    _advance_base(repo)
    _git(repo, "mv", "app/kernel/moved.py", "app/capabilities/chat/moved.py")
    _git(repo, "commit", "-m", "move out of kernel")
    paths = changed("narrare/main", worktree=False)
    assert paths is not None and "app/kernel/moved.py" in paths
    assert resolve(paths).capabilities is None
    assert json.loads(run(["--base", "narrare/main", "--json"])) == sorted(FIXTURE_CAPABILITIES)


def test_an_uncommitted_move_counts_under_both_its_paths(repo: Path):
    _advance_base(repo)
    _git(repo, "mv", "app/kernel/moved.py", "app/capabilities/chat/moved.py")
    paths = changed("narrare/main", worktree=True)
    assert paths is not None and "app/kernel/moved.py" in paths
    assert resolve(paths).capabilities is None


def test_default_base_is_the_remote_default_branch(repo: Path):
    assert default_base() == "narrare/main"


def test_no_remote_means_no_base(repo_without_remote: Path):
    assert default_base() is None


def test_json_mode_prints_an_array_for_the_matrix(repo: Path):
    out = run(["--base", "narrare/main", "--json"])
    assert json.loads(out) == ["writing"]


def test_json_all_expands_to_every_capability(repo: Path):
    assert json.loads(run(["--all", "--json"])) == sorted(suite_capabilities())


def test_json_none_prints_an_empty_array(repo: Path):
    assert json.loads(run(["--none", "--json"])) == []


def test_paths_mode_prints_suite_dirs(repo: Path):
    assert run(["--paths", "writing"]).split() == ["app/capabilities/writing/e2e/"]


def test_paths_all_prints_every_suite_and_says_so(repo: Path):
    expected = [f"app/capabilities/{name}/e2e/" for name in sorted(FIXTURE_CAPABILITIES)]
    assert run(["--paths", "all"]).split() == expected
    assert "scope all: every suite" in run(["--paths", "all"], stderr=True)


def test_a_subdirectory_still_sees_every_suite(repo: Path):
    """The every-suite fallback expands from the repo root, not from the cwd."""
    (repo / "app/kernel/stack.py").write_text("", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "shared change")
    here = repo / "app/kernel"
    assert json.loads(run(["--base", "narrare/main", "--json"], cwd=here)) == sorted(
        FIXTURE_CAPABILITIES
    )
    assert "all suites" in run(["--base", "narrare/main", "--json"], stderr=True, cwd=here)


def test_paths_affected_with_nothing_touched_prints_nothing(repo_clean: Path):
    assert run(["--paths", "affected"]).strip() == ""


def test_a_fallback_says_why_on_stderr(repo: Path):
    assert "all suites" in run(["--base", "no-such-ref", "--json"], stderr=True)
