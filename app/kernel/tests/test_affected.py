"""The resolver's contract: one answer per set of changed paths, and every
fallback says why. Mapping tests pin the path tables against a fixed
capability set; one test guards the real checkout's suite discovery (the
eight capability suites plus the shell suite). The git-backed tests and
every CLI mode run against a miniature repository built in tmp_path, so the
fixture, not Narrare, is what changes.
"""

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of git and this script, no shell
import sys
from pathlib import Path

import pytest

from scripts import affected
from scripts.affected import (
    changed,
    default_base,
    docs_only,
    known_capabilities,
    resolve,
    suite_capabilities,
)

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
def _no_ambient_git_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide git's location variables from the test process itself.

    Git exports GIT_DIR (and, in some versions, GIT_INDEX_FILE) while it
    runs hooks, and that environment reaches any Python process a hook or a
    local command spawns — no configured hook runs pytest today, so the
    protection is about the inherited variables, not an imagined suite: with
    a leaked GIT_DIR, git resolves every call — the fixtures', and the
    resolver's in-process ones — to the repository whose hook is running
    instead of the miniature one in tmp_path.

    The ceiling keeps discovery inside tmp_path as well: a TMPDIR that sits
    under any checkout would otherwise let `_toplevel()` climb out of the
    fixture and resolve the outer repository's capabilities. Git does not
    apply a ceiling to the working directory itself, so the guard is the
    parent: ascending into it is what discovery refuses.
    """
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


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


def run_status(
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the script without check=True: the exit status is the subject."""
    return subprocess.run(  # noqa: S603
        [sys.executable, str(Path(affected.__file__)), *args],
        check=False,
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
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


def _make_shell_suite(tmp_path: Path) -> None:
    """The shell-level suite's directory in the fixture tree — the autouse
    fixture builds capability suites only, so a shell pin creates its own."""
    (tmp_path / "e2e" / "shell").mkdir(parents=True)


def test_help_content_owes_its_capability_and_the_shell_suite(tmp_path: Path) -> None:
    _make_shell_suite(tmp_path)
    assert resolve(["app/capabilities/writing/web/help/en/workspace.md"]).capabilities == [
        "shell",
        "writing",
    ]


def test_the_bare_help_directory_owes_its_capability_and_the_shell_suite(tmp_path: Path) -> None:
    """The bare ``.../web/help`` directory — no trailing segment — still owes
    the shell suite beside its capability, like a topic file under it."""
    _make_shell_suite(tmp_path)
    assert resolve(["app/capabilities/writing/web/help"]).capabilities == [
        "shell",
        "writing",
    ]
    assert resolve(["app/capabilities/notes/web/help"]).capabilities == [
        "settings",
        "shell",
    ]


def test_the_help_dialog_owes_every_suite(tmp_path: Path) -> None:
    """The dialog component is a shared web surface: it still owes every
    suite (the shell trigger is an addition beside SHARED, never instead)."""
    _make_shell_suite(tmp_path)
    assert resolve(["web/components/HelpCentreDialog.tsx"]).capabilities is None


def test_the_shell_legs_own_files_owe_the_shell_suite(tmp_path: Path) -> None:
    """The leg's own tree — its files, its package marker, and the bare
    directory a direct caller may pass — owes the shell suite."""
    _make_shell_suite(tmp_path)
    for path in (
        "e2e/shell/test_help_centre_e2e.py",
        "e2e/shell/conftest.py",
        "e2e/__init__.py",
        "e2e/shell",
    ):
        assert resolve([path]).capabilities == ["shell"], path


def test_the_shell_legs_own_files_owe_everything_without_a_shell_suite() -> None:
    """No ``e2e/shell/`` directory in this checkout (the fixture builds none
    here): the leg's own path is unrecognized, so it owes every suite —
    the honest fallback, never a silent skip."""
    result = resolve(["e2e/shell/test_help_centre_e2e.py"])
    assert result.capabilities is None
    assert "e2e/shell/test_help_centre_e2e.py is not recognized" in result.reason


def test_suite_dirs_name_the_shell_leg(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The shell suite's directory is the leg's own tree, not a capability
    path — the ``--paths shell`` answer, in-process."""
    _make_shell_suite(tmp_path)
    assert affected.main(["--paths", "shell"]) == 0
    captured = capsys.readouterr()
    assert captured.out.split() == ["e2e/shell/"]
    assert "scope shell: e2e/shell/" in captured.err
    assert affected.main(["--paths", "writing"]) == 0
    captured = capsys.readouterr()
    assert captured.out.split() == ["app/capabilities/writing/e2e/"]


def test_suite_less_help_content_owes_the_smoke_and_the_shell(tmp_path: Path) -> None:
    """`notes` has no suite of its own: its help content still owes the
    smoke (shared startup) beside the shell suite the dialog renders it in."""
    _make_shell_suite(tmp_path)
    assert resolve(["app/capabilities/notes/web/help/en/x.md"]).capabilities == [
        "settings",
        "shell",
    ]


def test_paths_shell_prints_the_shell_suite_dir(tmp_path: Path) -> None:
    _make_shell_suite(tmp_path)
    assert run(["--paths", "shell"]).split() == ["e2e/shell/"]
    assert "scope shell: e2e/shell/" in run(["--paths", "shell"], stderr=True)


def test_the_real_checkout_discovers_all_nine_suites(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    expected = {
        "chat",
        "knowledge",
        "notes",
        "planning",
        "prompts",
        "settings",
        "setup",
        "shell",
        "writing",
    }
    # More suite-less capabilities may legitimately exist; only the suite set
    # is exact. The synthetic notes test pins the known-without-suite branch.
    # `shell` is no capability — it has no capability.yaml to be known by.
    assert expected - {"shell"} <= known_capabilities()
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


def test_a_unit_test_file_owes_no_suite():
    """Unit test files run in the unit jobs and are executed by no browser
    leg, so they owe no suite — even under a shared surface (kernel, api,
    the web shell) that would otherwise owe every suite."""
    for path in (
        "app/kernel/tests/test_catalog.py",
        "app/api/test_main.py",
        "web/components/ChromeFrame.test.tsx",
    ):
        assert resolve([path]).capabilities == [], path


def test_a_unit_test_file_beside_a_harness_change_owes_only_the_smoke_suite():
    """The inert unit test file does not win beside a harness path: the
    harness answer — the smoke suite — decides, as with inert beside
    harness above."""
    resolution = resolve(
        [
            "app/kernel/tests/test_screenshot_decide.py",
            ".github/workflows/screenshots.yml",
        ]
    )
    assert resolution.capabilities == ["settings"]
    assert resolution.reason == "harness change: smoke suite only"


def test_a_unit_test_file_beside_a_shared_surface_owes_every_suite():
    """Fail toward more suites: beside a shared surface, the shared answer
    decides — an inert unit test file never turns an all-suites answer
    into a lesser one."""
    assert (
        resolve(["app/kernel/tests/test_catalog.py", "app/kernel/testing/stack.py"]).capabilities
        is None
    )


def test_a_non_test_named_file_under_tests_owes_every_suite():
    """Files under tests/ that are not test-named — conftest, fakes — stay
    deliberately fail-open SHARED: the resolver is a pure path function and
    does not inspect imports, so it cannot know what they feed."""
    for path in (
        "app/kernel/tests/conftest.py",
        "app/kernel/tests/demo_video_fakes.py",
    ):
        assert resolve([path]).capabilities is None, path


def test_a_capability_test_file_still_owes_its_capability_suite():
    """The capability prefix guards the exemption: a capability's own test
    files — unit tests and e2e specs alike — still owe its suite."""
    for path, owed in (
        ("app/capabilities/chat/tests/test_chat.py", "chat"),
        ("app/capabilities/chat/e2e/test_chat_e2e.py", "chat"),
        ("app/capabilities/writing/web/EditorColumn.test.tsx", "writing"),
    ):
        assert resolve([path]).capabilities == [owed], path


def test_a_shell_leg_test_file_still_owes_the_shell_suite(tmp_path: Path) -> None:
    """The shell leg's own test file owes the shell suite, as in the shell
    pins above — the shell-path guard keeps it out of the unit-test
    exemption (the e2e-segment guard is pinned by its own cases)."""
    _make_shell_suite(tmp_path)
    assert resolve(["e2e/shell/test_help_centre_e2e.py"]).capabilities == ["shell"]


def test_an_e2e_segment_is_never_a_unit_test_file():
    """An e2e segment means a browser leg's own file, never a unit test
    file — even outside a capability or the shell leg, where the segment
    guard alone keeps the path from being inert (shared surfaces then
    answer every suite, an unknown e2e tree fails open)."""
    for path in (
        "app/kernel/e2e/test_stack.py",
        "web/e2e/smoke.test.ts",
        "web/e2e/smoke.spec.ts",
        "e2e/other/test_other.py",
    ):
        assert resolve([path]).capabilities is None, path


def test_a_test_lookalike_is_not_a_unit_test_file():
    """Only test_*.py and the Vitest suffixes (.test.* / .spec.* with a
    non-empty stem) are unit test files. Lookalikes that merely contain
    .test. or .spec. stay fail-open SHARED."""
    for path in (
        "app/kernel/foo.test.py",
        "app/kernel/config.test.yaml",
        "web/lib/foo.test.d.ts",
        "web/lib/foo.spec.yaml",
        "web/.test.ts",
    ):
        assert resolve([path]).capabilities is None, path


def test_a_vitest_suffixed_unit_test_file_owes_no_suite():
    """A Vitest suffix (.test.* or .spec.*) on a shared surface owes
    nothing, and an e2e-looking filename is not an e2e segment:
    test_e2e_guard.py is a unit test file under a shared surface, so it
    owes nothing either."""
    for path in (
        "web/lib/catalog.test.ts",
        "web/lib/foo.spec.ts",
        "app/kernel/tests/test_e2e_guard.py",
    ):
        assert resolve([path]).capabilities == [], path


def test_a_test_named_file_under_an_unknown_root_owes_every_suite():
    """The exemption only holds inside SHARED surfaces: a test-named file
    under an unknown root is unrecognized and fails open to every suite,
    exactly like any other unknown path."""
    for path in (
        "video/src/camera.test.ts",
        "newdir/test_something.py",
        "test_top_level.py",
    ):
        resolution = resolve([path])
        assert resolution.capabilities is None, path
        assert "is not recognized" in resolution.reason, path


def test_a_python_test_name_outside_the_pytest_root_owes_every_suite():
    """pytest collects test_*.py under app/ (and scripts/tests, already
    inert as scripts/) — a Python test name under web/ is outside the
    exemption's runner root, so the shared web surface still owes
    every suite."""
    resolution = resolve(["web/test_example.py"])
    assert resolution.capabilities is None
    assert "web/test_example.py is a shared surface" in resolution.reason


def test_a_vitest_suffix_outside_the_web_root_owes_every_suite():
    """Vitest collects under web/ — a Vitest-suffixed file under i18n/
    is outside the exemption's runner root, so the shared i18n surface
    still owes every suite."""
    for path in ("i18n/catalog.test.ts", "i18n/catalog.spec.ts"):
        resolution = resolve([path])
        assert resolution.capabilities is None, path
        assert f"{path} is a shared surface" in resolution.reason, path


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


def test_docs_only_paths_owe_nothing():
    assert (
        resolve(
            [
                "docs/x.md",
                "README.md",
                "CHANGELOG.md",
                "LICENSE",
                "AGENTS.md",
                "CONTRIBUTING.md",
                "TESTING.md",
                "SECURITY.md",
                "ROADMAP.md",
                "REVIEW.md",
                "THIRD-PARTY-NOTICES.md",
                ".github/PULL_REQUEST_TEMPLATE.md",
                ".github/ISSUE_TEMPLATE/bug_report.md",
            ]
        ).capabilities
        == []
    )


def test_demo_and_fuzz_markdown_are_not_docs():
    assert docs_only(["docs/demos/keep-the-plot-honest.json"]) is False
    assert (
        docs_only(
            [
                "app/kernel/interchange/demos/echoes-of-the-thornwall/"
                "chapters/01-the-compass-points.md"
            ]
        )
        is False
    )
    assert docs_only(["fuzz/corpus/plain.md"]) is False
    assert (
        resolve(
            [
                "app/kernel/interchange/demos/echoes-of-the-thornwall/"
                "chapters/01-the-compass-points.md"
            ]
        ).capabilities
        is None
    )
    assert resolve(["fuzz/corpus/plain.md"]).capabilities is None
    # The demo JSON is not docs (docs_only answers false), but INERT's docs/
    # prefix still covers it, so the resolver owes nothing rather than
    # failing open.
    assert resolve(["docs/demos/keep-the-plot-honest.json"]).capabilities == []


def test_docs_only_requires_every_path():
    assert docs_only(["docs/x.md"]) is True
    assert docs_only(["docs/x.md", "app/kernel/x.py"]) is False
    assert docs_only([]) is False


@pytest.mark.parametrize("path", ["README-runner/main.py", "LICENSES/app.py", "AGENTS.md.bak"])
def test_a_top_level_lookalike_is_not_docs(path: str):
    """A path prefix matched a directory and a backup file; neither is prose."""
    assert docs_only([path]) is False


@pytest.mark.parametrize("path", ["README.md", "LICENSE"])
def test_a_top_level_document_is_docs(path: str):
    assert docs_only([path]) is True


def test_agents_markdown_is_docs_but_its_scripts_are_not():
    """The skill tree carries prose next to real scripts: only *.md is documentation."""
    assert docs_only([".agents/skills/secure-issue-work/SKILL.md"]) is True
    assert docs_only([".agents/checks/capability-isolation.md"]) is True
    assert docs_only([".agents/skills/extract-static-html/scripts/snapshot.ts"]) is False
    assert docs_only([".agents/skills/react-native/package.json"]) is False


def test_docs_only_cli_true(repo_clean: Path):
    (repo_clean / "docs").mkdir(exist_ok=True)
    (repo_clean / "docs" / "x.md").write_text("x\n", encoding="utf-8")
    _git(repo_clean, "add", "-A")
    _git(repo_clean, "commit", "-m", "docs: add x")
    assert run(["--base", "narrare/main", "--docs-only"]).strip() == "true"


def test_docs_only_cli_false(repo: Path):
    assert run(["--base", "narrare/main", "--docs-only"]).strip() == "false"


def test_docs_only_cli_fails_closed_on_unreadable_base(repo_without_remote: Path):
    assert run(["--base", "no-such-ref", "--docs-only"]).strip() == "false"
    assert "base no-such-ref is unreadable: not docs-only" in run(
        ["--base", "no-such-ref", "--docs-only"], stderr=True
    )


def test_docs_only_cli_fails_closed_without_a_base(repo_without_remote: Path):
    assert run(["--docs-only"]).strip() == "false"


def test_docs_only_cli_false_for_an_empty_change(repo_clean: Path):
    assert run(["--base", "narrare/main", "--docs-only"]).strip() == "false"


def test_main_docs_only_true(repo_clean: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """In-process pass: subprocess runs are invisible to coverage."""
    (repo_clean / "docs").mkdir(exist_ok=True)
    (repo_clean / "docs" / "x.md").write_text("x\n", encoding="utf-8")
    _git(repo_clean, "add", "-A")
    _git(repo_clean, "commit", "-m", "docs: add x")
    assert affected.main(["--base", "narrare/main", "--docs-only"]) == 0
    assert capsys.readouterr().out.strip() == "true"


def test_main_docs_only_false(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert affected.main(["--base", "narrare/main", "--docs-only"]) == 0
    assert capsys.readouterr().out.strip() == "false"


def test_main_docs_only_all_and_none_are_false(capsys: pytest.CaptureFixture[str]) -> None:
    assert affected.main(["--all", "--docs-only"]) == 0
    assert capsys.readouterr().out.strip() == "false"
    assert affected.main(["--none", "--docs-only"]) == 0
    assert capsys.readouterr().out.strip() == "false"


def test_main_docs_only_unreadable_base_names_the_reason(
    repo_without_remote: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert affected.main(["--base", "no-such-ref", "--docs-only"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "false"
    assert "base no-such-ref is unreadable: not docs-only" in captured.err


def test_an_unknown_path_owes_every_suite():
    assert resolve(["newdir/thing.txt"]).capabilities is None


def test_a_release_pr_owes_nothing_even_for_a_lockfile():
    files = ["pyproject.toml", "uv.lock", "CHANGELOG.md"]
    assert resolve(files, release=True).capabilities == []
    assert resolve(files).capabilities is None  # without the flag: shared surface


def test_the_root_lockfile_is_not_docs_and_owes_every_suite():
    """The local push hook only checks lock consistency and Python types; on an
    ordinary change the root lockfile is not documentation and owes every suite
    in CI as a shared surface (a release-only PR is exempt in resolve(release=True))."""
    assert docs_only(["uv.lock"]) is False
    assert docs_only(["docs/x.md", "uv.lock"]) is False
    resolution = resolve(["uv.lock"])
    assert resolution.capabilities is None
    assert "uv.lock is a shared surface" in resolution.reason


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


def test_default_base_follows_the_remote_head_when_no_fallback_name_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The remote-HEAD loop is the only path to this answer.

    The remote's default branch is ``trunk``, so neither hardcoded fallback
    name (``narrare/main``, ``origin/main``) exists: deleting the loop turns
    this test red instead of leaving the hardcoded fallback list to answer.
    """
    made = _make_repo(tmp_path, remote=False, ahead=False)
    _git(made, "update-ref", "refs/remotes/origin/trunk", "HEAD")
    _git(made, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    _git(made, "remote", "add", "origin", str(tmp_path / "upstream"))
    monkeypatch.chdir(made)
    assert default_base() == "origin/trunk"


def test_an_ambient_repository_above_tmp_path_does_not_redirect_discovery(
    tmp_path: Path,
) -> None:
    """A TMPDIR inside a repository must not answer for the fixture tree.

    Git walks up from the tests' cwd; the autouse ceiling stops that walk at
    tmp_path, so only the miniature capabilities created there answer. The
    probe repository sits at tmp_path's parent — the shape a TMPDIR under a
    checkout has — and is removed again so no other test inherits it.
    """
    outer = tmp_path.parent
    if (outer / ".git").exists():
        pytest.skip("the pytest base directory is already a repository")
    _git(outer, "init", "-b", "main")
    try:
        assert known_capabilities() == {*FIXTURE_CAPABILITIES, "notes"}
        assert suite_capabilities() == set(FIXTURE_CAPABILITIES)
    finally:
        shutil.rmtree(outer / ".git", ignore_errors=True)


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


def _plain_tree_with_one_suite(root: Path) -> Path:
    """A capability tree without a repository: discovery still finds a suite."""
    capability = root / "app" / "capabilities" / "writing"
    (capability / "e2e").mkdir(parents=True)
    (capability / "capability.yaml").write_text("", encoding="utf-8")
    return root


def test_outside_a_repository_names_the_repository_not_the_base(tmp_path: Path) -> None:
    """A resolvable ref is no use outside a repository: the reason must name
    that cause, not blame the base ref as unreadable."""
    plain = _plain_tree_with_one_suite(tmp_path / "plain")
    completed = run_status(["--base", "origin/main", "--json"], cwd=plain)
    assert completed.returncode == 0
    assert "not a git repository" in completed.stderr
    assert "unreadable" not in completed.stderr


def test_outside_a_repository_without_a_base_names_the_repository(tmp_path: Path) -> None:
    """The default-base route outside a repository must not answer with the
    inside-a-repository cause either."""
    plain = _plain_tree_with_one_suite(tmp_path / "plain")
    completed = run_status(["--json"], cwd=plain)
    assert completed.returncode == 0
    assert "not a git repository" in completed.stderr
    assert "no base could be resolved" not in completed.stderr


def test_a_missing_git_names_git_not_the_base(tmp_path: Path) -> None:
    """Without git on PATH the base cannot be read for a different reason."""
    plain = _plain_tree_with_one_suite(tmp_path / "plain")
    env = {**os.environ, "PATH": ""}
    completed = run_status(["--base", "origin/main", "--json"], cwd=plain, env=env)
    assert completed.returncode == 0
    assert "git is not installed" in completed.stderr
    assert "unreadable" not in completed.stderr


def test_a_repository_without_a_default_base_says_so(repo_without_remote: Path) -> None:
    """The repository is readable, but no default base exists: this is the
    ``no base`` branch, not the unreadable one and not the outside-a-repository
    one."""
    completed = run_status(["--json"])
    assert completed.returncode == 0
    assert completed.stderr.strip() == "no base could be resolved: all suites"


def test_an_unreadable_base_names_the_base_ref(repo: Path) -> None:
    """The repository and the base name are readable; only the ref is broken."""
    completed = run_status(["--base", "no-such-ref", "--json"])
    assert completed.returncode == 0
    assert completed.stderr.strip() == "base no-such-ref is unreadable: all suites"


def _main_stderr(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().err


def test_main_names_a_missing_default_base(
    repo_without_remote: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In-process pass over the helper: the subprocess tests show the text,
    this keeps the branch in the coverage report."""
    assert affected.main(["--json"]) == 0
    assert "no base could be resolved: all suites" in _main_stderr(capsys)


def test_main_names_an_unreadable_ref(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert affected.main(["--base", "no-such-ref", "--json"]) == 0
    assert "base no-such-ref is unreadable: all suites" in _main_stderr(capsys)


def test_main_names_a_missing_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(_plain_tree_with_one_suite(tmp_path / "plain"))
    assert affected.main(["--base", "origin/main", "--json"]) == 0
    assert "not a git repository: all suites" in _main_stderr(capsys)


def test_main_names_a_missing_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(_plain_tree_with_one_suite(tmp_path / "plain"))
    monkeypatch.setenv("PATH", "")
    assert affected.main(["--base", "origin/main", "--json"]) == 0
    assert "git is not installed: all suites" in _main_stderr(capsys)


def test_the_ci_invocation_uses_python3_and_a_relative_script_path(repo: Path) -> None:
    """CI runs ``python3 scripts/affected.py`` from the repository root before
    ``uv sync``. Every other CLI test uses ``sys.executable`` on an absolute
    path, so this is the only one that pins the literal CI form; ``-S`` drops
    the venv's site-packages so the pre-``uv sync`` stdlib-only property is
    covered too."""
    python3 = shutil.which("python3")
    if python3 is None:
        pytest.skip("python3 is not on PATH")
    scripts = repo / "scripts"
    scripts.mkdir(exist_ok=True)
    shutil.copy2(Path(affected.__file__), scripts / "affected.py")
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [python3, "-S", "scripts/affected.py", "--base", "narrare/main", "--json"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(completed.stdout) == ["writing"]


def test_the_scrubbed_environment_resolves_the_fixture_tree() -> None:
    """Inner half of the hook-env pin below: under the scrub, the miniature
    tree in tmp_path is the only capability source. `notes` is known but
    suite-less, so it belongs to the identity set, not the suite set."""
    assert known_capabilities() == {*FIXTURE_CAPABILITIES, "notes"}


def test_a_hook_exported_git_dir_cannot_redirect_the_fixture(tmp_path: Path) -> None:
    """Git exports GIT_DIR (and a work-tree location) into hook processes.

    The configured pre-push hook runs only the lockfile check and the full
    pyright; Python suites run in CI and via `just test`/`just test-file`.
    The scrub still matters whenever this suite is started from a shell that
    inherited a hook's environment: without it the decoy wins and the inner
    assertion sees the decoy's empty capabilities; with it, the fixture tree
    answers."""
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    _git(decoy, "init", "-b", "main")
    env = {
        **os.environ,
        "GIT_DIR": str(decoy / ".git"),
        "GIT_WORK_TREE": str(decoy),
    }
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            sys.executable,
            "-m",
            "pytest",
            f"{Path(__file__).resolve()}::test_the_scrubbed_environment_resolves_the_fixture_tree",
            "-q",
            "-p",
            "no:cacheprovider",
            "--no-header",
        ],
        cwd=REPO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
