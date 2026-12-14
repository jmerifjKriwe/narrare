"""Decide whether the Demo videos workflow should regenerate the films.

The `Demo videos` workflow runs on manual dispatch and on every push to
``main``. Films are expensive and their bytes drift on every render, so
a push regenerates only when a commit asks for it: the footer
``Demo videos: regenerate`` in one of the range's non-merge commits. A
manual dispatch is an explicit request and always regenerates every
recipe. A push without the footer — including one that changes only the
committed films under ``assets/video/`` — renders nothing: merging the
film PR would otherwise re-render forever. The workflow carries no
schedule, and no other event regenerates.

Footer scanning uses ``git log --no-merges``: GitHub writes an editable
pull request title into the merge commit's body, and a title must not
force a multi-minute film render. The scan is shared with
`scripts/screenshots_decide.py` through ``scripts/regeneration_decide.py``,
deliberately, and every externally derived value is validated before it
reaches an argv.

The CLI prints ``run=``, ``reason=``, ``recipes=`` (comma-separated) and
``recipes_json=`` (a JSON list for the workflow matrix). A dispatch or a
regenerate footer selects every shipped recipe.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from scripts.regeneration_decide import (
    commit_messages,
    footer_action,
    validate_range,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_PACKAGE = re.compile(r"[a-z][a-z0-9_]*")

SKIP_REASON = "no regenerate footer in the pushed commits; skipping"
_GIT_REQUIRED = "git is required to decide whether to regenerate demo videos"


@dataclass(frozen=True)
class RecipeRef:
    """One recipe's identity: its id and its capture packages."""

    id: str
    packages: tuple[str, ...]


def load_recipes(root: Path) -> tuple[RecipeRef, ...]:
    """Read every recipe under ``docs/demos/``, in filename order.

    Only the recipe identity fields are read (`id`, `packages`); the
    filename stem must equal the id, because the workflow rebuilds the
    recipe path from the id. A malformed recipe fails here instead of
    silently selecting nothing.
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


def decide(event: str, before: str, sha: str, root: Path) -> tuple[bool, str, tuple[str, ...]]:
    """Whether this event regenerates films, why, and which recipes."""
    recipes = load_recipes(root)
    all_ids = tuple(recipe.id for recipe in recipes)
    if not all_ids:
        return False, "no demo recipes found; skipping", ()
    if event == "workflow_dispatch":
        return True, "workflow_dispatch: always regenerate", all_ids
    if event != "push":
        return False, f"{event}: films regenerate only on request; skipping", ()
    if not before or not before.strip("0"):
        return True, "first push: regenerate", all_ids

    # Validate at the boundary before the values reach argv: a leading dash
    # or option text in a revision would otherwise become a git option.
    validate_range(before, sha)

    # Only commits an author wrote may request the run; a merge commit's
    # body carries GitHub's editable pull request title. The shared core
    # scans with --no-merges.
    commits = commit_messages(before, sha, root, git_required_message=_GIT_REQUIRED)
    if footer_action(commits, "Demo videos") == "regenerate":
        return True, "override: regenerate requested", all_ids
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
