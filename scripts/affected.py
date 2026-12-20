"""Decide which E2E suites a set of changed paths owes.

A capability is known by its ``capability.yaml`` and owes a browser suite only
when it also carries ``e2e/``. A known capability without a suite owes the
``settings`` smoke suite so shared startup stays covered. The shell-level
suite (``e2e/shell/``) is no capability: it joins the suite set when its
directory exists, and the help centre's own surfaces — the dialog component
and every capability's ``web/help/`` content — owe it beside whatever else
they owe.
Shared surfaces owe every suite; ``SHARED`` below is the one list — kernel,
api, the generated views, the web shell, i18n, both conftests, the justfile,
``pyproject.toml`` and the locks. CI definitions owe the ``settings`` harness
smoke. The narrow ``web/scripts/`` and ``web/lib/test/`` tooling paths are
checked before the shared web surface and owe nothing. Unit test files
inside a ``SHARED`` surface and under their runner's collection root —
``test_*.py`` under ``app/`` (pytest collects ``app`` in ``pyproject.toml``;
its second root, ``scripts/tests``, is already inert), or a basename under
``web/`` ending in a Vitest suffix (``.test.*`` or ``.spec.*``) with a
non-empty stem (Vitest collects under ``web/`` in ``web/vite.config.ts``)
— likewise owe nothing: they run in the unit jobs and no browser leg
executes them. The resolver grants that exception only on a recognized
``SHARED`` surface under the collection root of the runner its name
belongs to. Outside that eligibility — a test name outside its runner's
root, or under an unknown root — it grants no exception and fails open
like any other shared or unknown path, whether or not another package
(for example ``video/``, with its own Vitest config) runs the file in
its own unit job. Files under ``tests/`` that are not test-named
(conftest, fakes) stay deliberately fail-open ``SHARED`` — the resolver
is a pure path function and does not inspect imports. Docs, other
tooling and release bookkeeping owe nothing.
``--docs-only`` reports whether a change is documentation alone, and fails
closed to ``false`` when the range cannot be read. Unknown changed paths
fail open to every suite; an explicitly unknown ``--paths`` scope is bad
usage and exits 2.

Every resolution prints its reason to stderr. A checkout with no capability
E2E suite answers with the empty set and the interim reason. Stdlib only: CI
resolves affected suites before ``uv sync``.
"""

import argparse
import fnmatch
import json
import shutil
import subprocess  # nosec B404 - fixed argv git queries, no shell
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

CAPABILITIES: Path = Path("app/capabilities")
CAPABILITY_MARKER = "capability.yaml"

# Build- and test-tooling under the web root cannot break a capability suite.
# These narrow exceptions are checked before the shared web/ surface.
TOOLING: tuple[str, ...] = ("web/scripts/", "web/lib/test/")

# Unit test files inside a SHARED surface and under their runner's
# collection root (``test_*.py`` under ``app/`` — pytest's root in
# pyproject.toml, its ``scripts/tests`` root being already inert; a
# basename under ``web/`` with a Vitest suffix, see
# WEB_UNIT_TEST_SUFFIXES) are the other narrow exception checked before
# SHARED: they run in the unit jobs and are executed by no browser leg,
# so they owe nothing. The guard in resolve() keeps a capability's own
# tests and the shell leg's files in their classes, the SHARED match
# keeps test-named files under unknown roots fail-open, and the root
# binding in _is_unit_test_file keeps a test name outside its runner's
# root (web/test_example.py, i18n/catalog.test.ts) ineligible and
# fail-open, whether or not some other package runs it in a unit job of
# its own; files under tests/ that are not test-named (conftest, fakes)
# stay deliberately fail-open SHARED.

# A change here can break any suite, so it owes all of them.
SHARED: tuple[str, ...] = (
    "app/kernel/",
    "app/api/",
    "app/generated/",
    "web/",
    "i18n/",
    "app/conftest.py",
    "app/capabilities/conftest.py",
    "justfile",
    "pyproject.toml",
    "uv.lock",
    "pnpm-lock.yaml",
)

# The shell-level suite: the TopBar's help centre belongs to the shell, not
# to any capability, so its browser leg lives outside ``app/capabilities/``
# at ``e2e/shell/`` and is named ``shell`` wherever a suite name is owed
# (the JSON list, ``--paths shell``, the CI matrix). It joins the suite set
# when its directory exists, like a capability's ``e2e/``.
SHELL: str = "shell"
SHELL_DIR: str = "e2e/shell/"

# The help centre's own surfaces: the dialog component and every
# capability's help content — the registry the dialog renders. A change
# there owes the shell suite *beside* whatever the normal classes already
# owe (the dialog file is a shared web surface; a help file still owes its
# own capability's suite) — an addition, never a replacement.
SHELL_TRIGGERS: tuple[str, ...] = ("web/components/HelpCentreDialog.tsx",)
HELP_CONTENT_SEGMENT: str = "/web/help/"

# CI definition files: the workflows and the composite actions. A change
# here cannot break a capability's code, only the harness that runs it, so
# it owes one fast real suite — the smoke — as proof the harness still
# works same day, not next nightly.
SMOKE: str = "settings"
# Settings was fastest in the pre-rebuild PR #594 measurement. The tree now
# carries eight capability suites plus the shell suite; those old per-suite
# timings are history, not a table.
HARNESS: tuple[str, ...] = (".github/workflows/", ".github/actions/")

# A change here cannot break a suite, so it owes none of them. The prose
# entries (README, CHANGELOG, LICENSE, AGENTS, CONTRIBUTING, TESTING) belong
# to the docs-first check; docs/ remains because it covers the DOCS_EXCLUDE
# paths such as docs/demos/.
INERT: tuple[str, ...] = (
    ".bestpractices.json",
    "docs/",
    "scripts/",
    "assets/",
    "docker-compose*.yml",
    ".pre-commit-config.yaml",
    ".release-please-manifest.json",
    ".github/",
)

# Paths whose only job is documentation: a change touching nothing else
# cannot break a suite, so CI may skip the browser leg entirely. Separate
# from INERT because the CLI answers "is this change docs-only?" from it.
# The exclusions are real content that happens to live under docs/ or carry
# a Markdown name.
#
# Top-level prose is checked by name, not by a path prefix: `README*` was a
# path glob and `LICENSE`/`AGENTS.md` were prefixes, so `README-runner/main.py`,
# `LICENSES/app.py` and `AGENTS.md.bak` all read as documentation. A path with
# no `/` is a top-level file, and only these exact names (or README's variants)
# are prose.
DOCS: tuple[str, ...] = (
    "docs/",
    ".github/*.md",
    ".github/ISSUE_TEMPLATE/*.md",
    # The .agents tree holds prose (skills, checks) beside real scripts, so
    # only its markdown is documentation.
    ".agents/*.md",
)
DOCS_TOP_LEVEL: frozenset[str] = frozenset(
    {
        "CHANGELOG.md",
        "LICENSE",
        "AGENTS.md",
        "CONTRIBUTING.md",
        "TESTING.md",
        "SECURITY.md",
        "ROADMAP.md",
        "REVIEW.md",
        "THIRD-PARTY-NOTICES.md",
    }
)
DOCS_EXCLUDE: tuple[str, ...] = ("docs/demos/",)

# What a release PR touches and nothing else, so it owes no suite at all —
# checked before the shared surfaces, which two of these entries also are.
RELEASE: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "CHANGELOG.md",
        ".release-please-manifest.json",
        "package.json",
        "web/package.json",
        "app/kernel/version.py",
        "web/lib/api/openapi.json",
    }
)


class Resolution(NamedTuple):
    """What a set of changed paths owes, and why.

    `capabilities` is None for every suite, [] for none, otherwise the
    sorted capability names; `reason` is one stderr line in every mode.
    """

    capabilities: list[str] | None
    reason: str


def _matches(path: str, entry: str) -> bool:
    """A table entry is a path prefix; entries with a glob match by fnmatch."""
    if "*" in entry:
        return fnmatch.fnmatchcase(path, entry)
    return path.startswith(entry)


def _is_harness(path: str) -> bool:
    """A harness entry matches its children and the bare directory itself.

    The bare-directory half is for direct callers, not for `changed()`:
    git's `--name-only` diffs list files, never directories, so CI never
    passes one here — but a scripted caller may ask `resolve()` about
    the directory itself, and the harness class should still answer the
    smoke suite rather than let `.github/` — inert — swallow the path
    into owing nothing.
    """
    return any(path == entry.rstrip("/") or path.startswith(entry) for entry in HARNESS)


def _owes_shell(path: str, prefix: str) -> bool:
    """The help centre's own surface: the dialog component, or a capability's
    help content (``app/capabilities/<id>/web/help/...``) — the bare
    ``.../web/help`` directory itself included, for a direct caller."""
    return path in SHELL_TRIGGERS or (
        path.startswith(prefix) and (HELP_CONTENT_SEGMENT in path or path.endswith("/web/help"))
    )


def _is_shell_path(path: str) -> bool:
    """The shell leg's own tree: ``e2e/shell/`` and its children, the bare
    ``e2e/shell`` directory itself (a direct caller may pass the directory,
    as with the harness class — git lists files, never directories), and
    ``e2e/__init__.py``, the package marker the tree's imports stand on."""
    return path == SHELL_DIR.rstrip("/") or path.startswith(SHELL_DIR) or path == "e2e/__init__.py"


# The .test.* and .spec.* suffixes Vitest runs as web unit tests under
# web/ (its include in web/vite.config.ts). A lookalike that merely
# contains ".test." or ".spec." (foo.test.py, config.test.yaml,
# foo.test.d.ts, foo.spec.yaml) is none of them and stays fail-open.
WEB_UNIT_TEST_SUFFIXES: tuple[str, ...] = (
    ".test.ts",
    ".spec.ts",
    ".test.tsx",
    ".spec.tsx",
    ".test.js",
    ".spec.js",
    ".test.jsx",
    ".spec.jsx",
    ".test.mts",
    ".spec.mts",
    ".test.cts",
    ".spec.cts",
    ".test.mjs",
    ".spec.mjs",
    ".test.cjs",
    ".spec.cjs",
)


def _is_unit_test_file(path: str) -> bool:
    """A unit test file under its runner's collection root: a ``test_*.py``
    basename under ``app/`` — pytest collects ``app`` (pyproject.toml) and
    ``scripts/tests``, the latter already inert as ``scripts/``, so the
    ``app/`` root alone decides here — or a basename under ``web/`` ending
    in a Vitest suffix (see WEB_UNIT_TEST_SUFFIXES) with a non-empty stem.

    A test name outside its runner's root is not eligible for the
    exemption here: the resolver grants no exception for it and leaves
    the path to its other classes, whether or not another package runs
    it in a unit job of its own. A path with an ``e2e`` segment is
    never a unit test file — it belongs to a browser leg. The resolver
    stays a pure path function: it reads the name only, never the file
    or its imports."""
    if "e2e" in path.split("/"):
        return False
    basename = path.rsplit("/", 1)[-1]
    if basename.startswith("test_") and basename.endswith(".py"):
        return path.startswith("app/")
    return path.startswith("web/") and any(
        len(basename) > len(suffix) and basename.endswith(suffix)
        for suffix in WEB_UNIT_TEST_SUFFIXES
    )


def _is_docs(path: str) -> bool:
    """A documentation path, unless an exclusion names it as real content."""
    if any(path.startswith(prefix) for prefix in DOCS_EXCLUDE):
        return False
    if "/" not in path:
        # Top-level prose is an exact name; a glob here matched a directory
        # whose name merely starts with README.
        return path.startswith("README") or path in DOCS_TOP_LEVEL
    return any(_matches(path, entry) for entry in DOCS)


def docs_only(paths: Sequence[str]) -> bool:
    """True only for a non-empty change whose every path is documentation."""
    return bool(paths) and all(_is_docs(path.removeprefix("./")) for path in paths)


def resolve(
    paths: Sequence[str],
    *,
    known: set[str] | None = None,
    suites: set[str] | None = None,
    release: bool = False,
) -> Resolution:
    """Map changed paths to the suites they owe: None is every suite, [] is none.

    The release check runs first: a release PR touches only release-please
    files and owes nothing, even though two of them are shared surfaces.
    The docs check runs before the harness and every other class: a
    Markdown file under `.github/` is documentation, not a workflow, and a
    docs path beside code still lets the code decide — docs only add an
    inert entry, never a suite.
    A harness path beside any other kind of path loses to it — the other
    path's answer (shared: all suites, capability: its suite, unknown: all
    suites) never runs fewer than the harness's smoke.
    """
    names = known_capabilities() if known is None else set(known)
    if suites is not None:
        suite_names = set(suites)
    elif known is not None:
        # Mapping callers historically passed the suite set as `known`.
        suite_names = set(names)
    else:
        suite_names = suite_capabilities(names)
    if release and paths and all(path in RELEASE for path in paths):
        return Resolution([], "release PR: only release-please files changed")
    owed_suites: set[str] = set()
    owed_everywhere: list[str] = []
    inert: list[str] = []
    harness: list[str] = []
    suite_less: list[str] = []
    prefix = f"{CAPABILITIES.as_posix()}/"
    for raw in paths:
        path = raw.removeprefix("./")
        # The shell suite is owed beside the path's own class below, which
        # still decides the rest (shared: every suite; capability: its own).
        if SHELL in suite_names and _owes_shell(path, prefix):
            owed_suites.add(SHELL)
        if _is_docs(path):
            inert.append(path)
        elif _is_harness(path):
            harness.append(path)
        elif any(_matches(path, entry) for entry in TOOLING):  # noqa: SIM114 - separate classes, both inert
            inert.append(path)
        elif (
            _is_unit_test_file(path)
            and any(_matches(path, entry) for entry in SHARED)
            and not path.startswith(prefix)
            and not _is_shell_path(path)
        ):
            inert.append(path)
        elif any(_matches(path, entry) for entry in SHARED):
            owed_everywhere.append(f"{path} is a shared surface")
        elif path.startswith(prefix):
            name = path.removeprefix(prefix).split("/", 1)[0]
            if name in names and name in suite_names:
                owed_suites.add(name)
            elif name in names:
                suite_less.append(f"{path} is a known capability without an e2e suite")
            else:
                owed_everywhere.append(f"app/capabilities/{name}/ is not a known capability")
        elif _is_shell_path(path):
            # The shell leg's own files owe the shell leg.
            if SHELL in suite_names:
                owed_suites.add(SHELL)
            else:
                owed_everywhere.append(f"{path} is not recognized")
        elif any(_matches(path, entry) for entry in INERT):
            inert.append(path)
        else:
            owed_everywhere.append(f"{path} is not recognized")
    if owed_everywhere:
        return Resolution(None, "all suites — " + "; ".join(owed_everywhere))
    if suite_less:
        if SMOKE not in suite_names:
            return Resolution(
                None, "known capability without an e2e suite: smoke suite not found — all suites"
            )
        if not owed_suites:
            return Resolution([SMOKE], "known capability without an e2e suite: smoke suite only")
        owed_suites.add(SMOKE)
    if harness and not owed_suites:
        if SMOKE in suite_names:
            return Resolution([SMOKE], "harness change: smoke suite only")
        return Resolution(None, "harness change: smoke suite not found — all suites")
    if owed_suites:
        return Resolution(
            sorted(owed_suites), "changed capabilities: " + ", ".join(sorted(owed_suites))
        )
    detail = "; ".join(f"{path} owes nothing" for path in inert) or "nothing changed"
    return Resolution([], f"no suites — {detail}")


def _capabilities_root() -> Path:
    """Anchor capability discovery at the repository root when one exists."""
    root = _toplevel()
    return Path(root) / CAPABILITIES if root else CAPABILITIES


def known_capabilities() -> set[str]:
    """Capability directory names identified by their capability.yaml."""
    capabilities = _capabilities_root()
    if not capabilities.is_dir():
        return set()
    return {entry.name for entry in capabilities.iterdir() if (entry / CAPABILITY_MARKER).is_file()}


def suite_capabilities(known: set[str] | None = None) -> set[str]:
    """Known capability names that own an e2e/ directory, plus ``shell``
    when the shell-level suite's directory exists."""
    names = known_capabilities() if known is None else set(known)
    capabilities = _capabilities_root()
    found = {name for name in names if (capabilities / name / "e2e").is_dir()}
    root = _toplevel()
    shell_dir = Path(root) / SHELL_DIR if root else Path(SHELL_DIR)
    if shell_dir.is_dir():
        found.add(SHELL)
    return found


def _toplevel() -> str | None:
    """The repository root, from wherever the caller stands; None outside a repository."""
    top = _git("rev-parse", "--show-toplevel")
    return top[0] if top else None


def _git(*args: str) -> list[str] | None:
    """One git query from wherever the caller stands; None when git fails."""
    executable = shutil.which("git")
    if executable is None:
        return None
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.splitlines()


def default_base() -> str | None:
    """The remote's default branch, else narrare/main, else origin/main, else None."""
    for remote in _git("remote") or []:
        head = _git("symbolic-ref", "--quiet", f"refs/remotes/{remote}/HEAD")
        if head:
            candidate = head[0].removeprefix("refs/remotes/")
            if _git("rev-parse", "--verify", "--quiet", f"refs/remotes/{candidate}"):
                return candidate
    for candidate in ("narrare/main", "origin/main"):
        if _git("rev-parse", "--verify", "--quiet", f"refs/remotes/{candidate}"):
            return candidate
    return None


def changed(base: str | None, *, worktree: bool) -> list[str] | None:
    """Paths changed against base, plus the working tree's when worktree.

    None when the range cannot be read — no base, a repository git cannot
    see — so the caller falls open to every suite instead of to none.
    """
    root = _toplevel()
    if base is None or root is None:
        return None
    # --no-renames on every diff: rename detection lists a pure move under
    # the new path only, so a move out of a shared surface would owe only
    # the destination's suite. A move is a delete plus an add, and both
    # paths count — fail toward more suites, never fewer.
    files = _git("-C", root, "diff", "--name-only", "--no-renames", f"{base}...HEAD")
    if files is None:
        return None
    if worktree:
        tracked = _git("-C", root, "diff", "--name-only", "--no-renames", "HEAD")
        untracked = _git("-C", root, "ls-files", "--others", "--exclude-standard")
        if tracked is None or untracked is None:
            return None
        files.extend(tracked)
        files.extend(untracked)
    return sorted(set(files))


def _base_failure_reason(base: str | None) -> str:
    """Name why the change set cannot be read, not just the base ref.

    `changed()` returns None for a missing base, a directory git cannot see
    and a git that is not installed; blaming the base ref for all three
    sends the reader to the wrong cause.
    """
    if shutil.which("git") is None:
        return "git is not installed"
    if _toplevel() is None:
        return "not a git repository"
    if base is None:
        return "no base could be resolved"
    return f"base {base} is unreadable"


def suite_dir(name: str) -> str:
    if name == SHELL:
        return SHELL_DIR
    return f"{CAPABILITIES.as_posix()}/{name}/e2e/"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="affected.py",
        description="Decide which E2E suites a change owes.",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print a JSON array of names")
    output.add_argument(
        "--paths",
        nargs="?",
        const="affected",
        default=None,
        metavar="SCOPE",
        help="print suite dirs for SCOPE: affected (default), all, or a capability name",
    )
    output.add_argument(
        "--docs-only",
        action="store_true",
        help="print true when every changed path is documentation, else false",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", metavar="REF", help="diff against REF, not the default base")
    source.add_argument("--all", action="store_true", help="every capability with an e2e suite")
    source.add_argument("--none", action="store_true", help="no suites at all")
    parser.add_argument(
        "--release-pr", action="store_true", help="only release-please files changed"
    )
    parser.add_argument(
        "--worktree", action="store_true", help="also count staged, unstaged, untracked paths"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Resolve and print; exit 0 on every resolution, 3 only when every suite
    is owed but none can be named, 2 only on bad usage."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.docs_only:
        # Fail closed: a change set git cannot read is not a docs-only
        # change, and neither is an explicit all/none scope. `--release-pr`
        # is deliberately irrelevant here: a release PR is not a docs-only
        # change, and its heavy gates skip through the `release_pr` branch
        # in `ci-required`.
        if args.all or args.none:
            print("false")
            return 0
        base = args.base or default_base()
        paths = changed(base, worktree=bool(args.worktree))
        if paths is None:
            print(f"{_base_failure_reason(base)}: not docs-only", file=sys.stderr)
        print("true" if paths is not None and docs_only(paths) else "false")
        return 0
    known = known_capabilities()
    suites = suite_capabilities(known)
    json_mode: bool = args.json
    scope: str = args.paths if args.paths is not None else "affected"
    if (
        args.paths is not None
        and scope not in {"affected", "all"}
        and scope not in known
        and not (scope == SHELL and SHELL in suites)
    ):
        parser.error(f"scope {scope!r} is not a known capability")
    if not suites:
        # A checkout with no capability e2e suite owes no browser suite,
        # including when known suite-less capabilities exist.
        resolution = Resolution(
            [],
            "rebuild interim: no capability carries an e2e suite — nothing owes a suite",
        )
    elif args.none:
        resolution = Resolution([], "--none: no suites owed")
    elif args.all:
        resolution = Resolution(sorted(suites), "--all: every suite")
    elif json_mode or scope == "affected":
        base: str | None = args.base or default_base()
        paths = changed(base, worktree=bool(args.worktree))
        resolution = (
            Resolution(None, f"{_base_failure_reason(base)}: all suites")
            if paths is None
            else resolve(paths, known=known, suites=suites, release=bool(args.release_pr))
        )
    elif scope == "all":
        resolution = Resolution(sorted(suites), "scope all: every suite")
    elif scope in suites:
        resolution = Resolution([scope], f"scope {scope}: {suite_dir(scope)}")
    elif SMOKE in suites:
        resolution = Resolution(
            [SMOKE], f"scope {scope}: known capability without an e2e suite: smoke suite only"
        )
    else:
        resolution = Resolution(
            None,
            f"scope {scope}: known capability without an e2e suite: "
            "smoke suite not found — all suites",
        )
    names = resolution.capabilities if resolution.capabilities is not None else sorted(suites)
    if json_mode:
        print(json.dumps(names))
    else:
        print(" ".join(suite_dir(name) for name in names))
    print(resolution.reason, file=sys.stderr)
    if resolution.capabilities is None and not names:
        print(
            "warning: every suite is owed (--all or an unrecognized change), "
            "but no capability carries an e2e/ suite",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
