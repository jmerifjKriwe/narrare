"""Decide which demo films a Screenshots-style push should regenerate.

The `Demo videos` workflow asks one question on every push to ``main``: did
a film-relevant path change, or did a commit ask for a run explicitly? This
module answers it from git history so the decision is testable without
GitHub, and it names the affected recipes so a package-only change renders
one film instead of four.

The mapping is the contract the workflow documents in CONTRIBUTING.md and
`docs/demos/README.md`: a web or capability-web production change, or the
English catalog, can alter any recorded frame and selects every recipe;
the shared capture/render core (`demo_video_cli`, the manifest, the
capture modules beside them, the `video/` renderer), the scripted demo
replies (`app/kernel/llm/fake.py`) and the bundled novel every recipe
captures (`app/kernel/interchange/demos/dead-signal/`) likewise select
all; a capture package or a recipe file selects only the recipes that use
it. Files that cannot change a film never trigger a run: test and spec
files, test helpers, typecheck-only config, non-English catalogs, the
renderer's tests, docs and tooling-only config, the review-sheet and
shutdown-watchdog helpers, the other bundled novels, documentation and
the committed films themselves.

Two details are shared with `scripts/screenshots_decide.py` through
`scripts/regeneration_decide.py`, deliberately. Footer scanning uses
``git log --no-merges``: GitHub writes an editable pull
request title into the merge commit's body, and a title must not force a
multi-minute film render. Changed paths are copied out whole and matched
in process, so a long path list cannot die of SIGPIPE under ``pipefail``.

The CLI prints ``run=``, ``reason=``, ``recipes=`` (comma-separated) and
``recipes_json=`` (a JSON list for the workflow matrix). Manual dispatch
and the schedule always regenerate every recipe; the explicit footers keep
their precedence: ``Demo videos: regenerate`` wins over everything,
``skip`` suppresses only when no film path changed.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from scripts.regeneration_decide import (
    changed_files,
    commit_messages,
    footer_action,
    validate_range,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_PACKAGE = re.compile(r"[a-z][a-z0-9_]*")

# A path whose change can alter any film: the app surface the capture walks,
# the shared capture/render core and the renderer itself. The negative
# lookaheads drop the paths under those prefixes that provably cannot
# change a frame: test/spec files and test helpers, typecheck-only config,
# non-English catalogs (every capture runs en-US), the renderer's tests,
# docs and tooling-only config, and the demo_video helpers that feed only
# the review sheets or process teardown. `vite.config.ts`, `package.json`
# and the lockfile stay triggering: they shape the served bundle.
GLOBAL_PATH = re.compile(
    r"^(?:web/(?!.*\.(?:test|spec)\.[^/]+$|lib/test/"
    r"|lib/generated/catalogs/(?!en\.ts$)[^/]+\.ts$"
    r"|lib/generated/overlays\.ts$"
    r"|tsconfig(?:\.json|\.tsbuildinfo)$|\.gitignore$"
    r"|public/fonts/[^/]+\.txt$)"
    r"|app/capabilities/[^/]+/web/(?!.*\.(?:test|spec)\.[^/]+$"
    r"|i18n/(?!en\.json$)[^/]+\.json$)"
    r"|i18n/en\.json$"
    r"|video/(?!.*\.(?:test|spec)\.[^/]+$|.*\.md$"
    r"|vitest\.config\.[^/]+$|biome\.video\.json$|tsconfig\.json$"
    r"|\.gitignore$)"
    r"|app/kernel/llm/fake\.py$|app/kernel/interchange/demos/dead-signal/"
    r"|scripts/demo_video_cli\.py$|scripts/demo_video_manifest\.py$"
    r"|scripts/demo_video/(?!review\.py$|shutdown\.py$)[^/]+\.py$)"
)
PACKAGE_PATH = re.compile(r"^scripts/demo_video/packages/([^/]+)\.py$")
RECIPE_PATH = re.compile(r"^docs/demos/([^/]+)\.json$")

SKIP_REASON = "no film path changed and no regenerate override; skipping"
_GIT_REQUIRED = "git is required to decide whether to regenerate demo videos"


@dataclass(frozen=True)
class RecipeRef:
    """One recipe's identity for selection: its id and capture packages."""

    id: str
    packages: tuple[str, ...]


def load_recipes(root: Path) -> tuple[RecipeRef, ...]:
    """Read every recipe under ``docs/demos/``, in filename order.

    Only the fields the selection mapping needs are read (`id`,
    `packages`); the filename stem must equal the id, because the workflow
    rebuilds the recipe path from the id. A malformed recipe fails here
    instead of silently selecting nothing.
    """
    demos = root / "docs" / "demos"
    recipes: list[RecipeRef] = []
    seen: set[str] = set()
    for path in sorted(demos.glob("*.json")):
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{path}: recipe must be a JSON object")
        data = cast("dict[str, object]", loaded)
        recipe_id = data.get("id")
        if not isinstance(recipe_id, str) or not _SLUG.fullmatch(recipe_id):
            raise ValueError(f"{path}: recipe id must be a slug, got {recipe_id!r}")
        if recipe_id in seen:
            raise ValueError(f"{path}: duplicate recipe id {recipe_id!r}")
        seen.add(recipe_id)
        if path.stem != recipe_id:
            raise ValueError(f"{path}: filename stem must equal the recipe id {recipe_id!r}")
        raw_packages = data.get("packages")
        if not isinstance(raw_packages, list) or not raw_packages:
            raise ValueError(f"{path}: packages must be a non-empty list")
        packages: list[str] = []
        for raw in cast("list[object]", raw_packages):
            if not isinstance(raw, str) or not _PACKAGE.fullmatch(raw):
                raise ValueError(f"{path}: invalid capture package {raw!r}")
            if raw in packages:
                raise ValueError(f"{path}: duplicate capture package {raw!r}")
            packages.append(raw)
        recipes.append(RecipeRef(id=recipe_id, packages=tuple(packages)))
    return tuple(recipes)


def recipes_for_paths(paths: Iterable[str], recipes: tuple[RecipeRef, ...]) -> tuple[str, ...]:
    """The recipes whose films a change to ``paths`` can alter, in recipe order."""
    wanted_ids: set[str] = set()
    wanted_packages: set[str] = set()
    for path in paths:
        if GLOBAL_PATH.match(path):
            return tuple(recipe.id for recipe in recipes)
        package = PACKAGE_PATH.match(path)
        if package:
            wanted_packages.add(package.group(1))
            continue
        recipe_file = RECIPE_PATH.match(path)
        if recipe_file:
            wanted_ids.add(recipe_file.group(1))
    return tuple(
        recipe.id
        for recipe in recipes
        if recipe.id in wanted_ids or wanted_packages.intersection(recipe.packages)
    )


def decide(event: str, before: str, sha: str, root: Path) -> tuple[bool, str, tuple[str, ...]]:
    """Whether this event regenerates films, why, and which recipes."""
    recipes = load_recipes(root)
    all_ids = tuple(recipe.id for recipe in recipes)
    if not all_ids:
        return False, "no demo recipes found; skipping", ()
    if event != "push":
        return True, f"{event}: always regenerate", all_ids
    if not before or not before.strip("0"):
        return True, "first push: regenerate", all_ids

    # Validate at the boundary before the values reach argv: a leading dash
    # or option text in a revision would otherwise become a git option.
    validate_range(before, sha)

    # Only commits an author wrote may override the path decision; a merge
    # commit's body carries GitHub's editable pull request title. The shared
    # core scans with --no-merges and reads the changed paths whole.
    commits = commit_messages(before, sha, root, git_required_message=_GIT_REQUIRED)
    action = footer_action(commits, "Demo videos")
    if action == "regenerate":
        return True, "override: regenerate requested", all_ids

    changed = changed_files(before, sha, root, git_required_message=_GIT_REQUIRED)
    selected = recipes_for_paths(changed, recipes)
    if selected:
        return True, f"film path changed: regenerate {', '.join(selected)}", selected

    if action == "skip":
        return False, "override: skip requested and no film path changed", ()
    return False, SKIP_REASON, ()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decide whether the Demo videos workflow should regenerate."
    )
    parser.add_argument("--event", required=True, help="the GitHub event name")
    parser.add_argument("--before", required=True, help="the push's previous commit")
    parser.add_argument("--sha", required=True, help="the pushed commit")
    parser.add_argument("--root", type=Path, default=Path(), help="the repository root")
    args = parser.parse_args(argv)
    try:
        run, reason, recipes = decide(args.event, args.before, args.sha, args.root)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"run={'true' if run else 'false'}")
    print(f"reason={reason}")
    print(f"recipes={','.join(recipes)}")
    print(f"recipes_json={json.dumps(list(recipes))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
