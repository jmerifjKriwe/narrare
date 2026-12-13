"""Guarded ``check-generated`` gate (P-06): pre-flight, generate, re-check.

Replaces the shebang body the ``check-generated`` recipe used to carry, which
ran ``just generate`` before its ``git status`` comparison: a local run of a
recipe named like a check silently rewrote the generated tree, and dirt —
the developer's own uncommitted regeneration or an interrupted generation's
debris — was afterwards attributed by ``git status`` to the developer rather
than to the check, and a pre-existing dirty tree could produce a false
stale/fresh verdict (F-21). The guarded entry instead:

1. pre-flights the identical scoped ``git status --porcelain
   --untracked-files=all -- <paths>``; when the generated paths are already
   dirty it prints them and exits 1 with ``generated paths are dirty:
   commit or stash them first`` — ``just generate`` never runs, so the
   user's tree is left exactly as found;
2. runs ``just generate`` as a subprocess list with no shell, by recipe
   name (the deliberate P-10 mid-body exclusion: inlining the three
   generation legs here would fork the ``generate`` recipe);
3. re-runs the scoped status: output prints and exits 1 with the recipe's
   message (``committed generated files are stale: ...``), empty exits 0.

Failure propagation preserves the shebang's ``set -e``: a failing git status
or a failing ``just generate`` stops the gate with that command's exit code.
Generation output streams through (the generate call captures nothing), as
the recipe's own output did.

A-02 anchoring: recipes run with cwd at the justfile's directory, and so does
every subprocess here — ``REPO_ROOT`` (this file's grandparent) is passed as
``cwd`` throughout, so ``just`` finds the same justfile the recipe ran from
wherever the entry was launched. No ``--no-cd`` anywhere.

CLI: ``uv run python -m scripts.check_generated`` — the ``check-generated``
recipe. Stdlib only.
"""

from __future__ import annotations

import argparse
import subprocess  # nosec B404 - fixed argv `just`/`git` invocations, no shell
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]

REPO_ROOT = Path(__file__).resolve().parent.parent

# The generated paths, copied verbatim from the recipe body this module
# replaces (justfile:304-306 at audit time). This constant is now the one
# home of the list; the unit tests pin it exactly.
GENERATED_PATHS: tuple[str, ...] = (
    "app/generated",
    "web/lib/generated",
    "web/lib/api/openapi.json",
    "web/lib/api/schema.d.ts",
    "docs/user/INDEX.md",
    "docs/user/help-coverage.md",
)

DIRTY_MESSAGE = "generated paths are dirty: commit or stash them first"
STALE_MESSAGE = (
    "committed generated files are stale: commit the regenerated files, or revert the input change"
)


def build_status_command(paths: Sequence[str] = GENERATED_PATHS) -> list[str]:
    """The scoped status, identical on the pre-flight and the re-check."""
    return ["git", "status", "--porcelain", "--untracked-files=all", "--", *paths]


def build_generate_command(just: str = "just") -> list[str]:
    """``just generate``, by recipe name, as a shell-free argv list."""
    return [just, "generate"]


def _scoped_status(runner: Runner, paths: Sequence[str]) -> tuple[int, str]:
    """Run the scoped status; ``(exit code, stdout)`` — stdout only on success.

    Only stdout is captured — the bash ``$(...)`` shape the HEAD recipe used
    (and ``scripts.e2e_run``'s pattern): git's own stderr streams through
    uncaptured on warnings and failures alike, so a failing status is never
    a silent exit code.
    """
    completed = runner(
        build_status_command(paths),
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    if completed.returncode != 0:
        return completed.returncode, ""
    return 0, completed.stdout or ""


def check_generated(
    *,
    paths: Sequence[str] = GENERATED_PATHS,
    just: str = "just",
    runner: Runner | None = None,
) -> int:
    """Pre-flight, generate, re-check; 0 only when generation changed nothing.

    ``runner`` is the injection seam the unit tests stub for both the git
    status and the generate call; by default the real ``subprocess.run``
    decides. A dirty pre-flight returns 1 without calling ``runner`` for
    generation at all — the tree is left untouched.
    """
    run: Runner = runner if runner is not None else subprocess.run
    code, status = _scoped_status(run, paths)
    if code != 0:
        return code
    if status.strip():
        print(status.rstrip("\n"), file=sys.stderr)
        print(DIRTY_MESSAGE, file=sys.stderr)
        return 1
    generated = run(build_generate_command(just), cwd=REPO_ROOT)
    if generated.returncode != 0:
        return generated.returncode
    code, status = _scoped_status(run, paths)
    if code != 0:
        return code
    if status.strip():
        print(status.rstrip("\n"), file=sys.stderr)
        print(STALE_MESSAGE, file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.check_generated",
        description="Fail when the committed generated files are stale.",
    )
    parser.parse_args(argv)
    return check_generated()


if __name__ == "__main__":
    sys.exit(main())
