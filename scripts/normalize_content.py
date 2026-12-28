"""One-time normalizer for canonical scene and entity content.

Backfills rows written before the content profiles landed: scene bodies are
normalized to the active scene profile (``scene-prose/2``, lists included) and
entity bodies to ``entity-dossier/1`` (including dropping a leading H1 that
repeats the entity's name). It is a maintainer tool, not a read-path rewrite.

The default is a dry run: every row that would change prints a unified diff
and nothing is written. ``--write`` applies the changes in one transaction.
A scene that still carries structural ``## `` lines is reported, never split
— scene boundaries are an import decision, not a normalizer side effect.

    python -m scripts.normalize_content            # dry run, diff report
    python -m scripts.normalize_content --write    # apply
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from app.kernel.content import canonicalize
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Entity, Scene
from app.kernel.db.session import Session

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.kernel.content.ast import ProfileId

ENTITY_PROFILE: ProfileId = "entity-dossier/1"


@dataclass(frozen=True)
class Change:
    """One row the normalizer would rewrite, with the reason it is listed."""

    kind: str  # "scene" | "entity"
    row_id: UUID
    label: str
    before: str
    after: str
    structural_headings: tuple[str, ...] = field(default=())

    @property
    def changed(self) -> bool:
        return self.before != self.after


def scene_change(scene: Scene) -> Change | None:
    """The scene's canonical body, or None when it is already canonical."""
    result = canonicalize(scene.body, SCENE_PROFILE_ID)
    headings = tuple(line.strip() for line in scene.body.splitlines() if line.startswith("## "))
    if result.text == scene.body:
        return None
    return Change(
        kind="scene",
        row_id=scene.id,
        label=scene.title or "(untitled scene)",
        before=scene.body,
        after=result.text,
        structural_headings=headings,
    )


def entity_change(entity: Entity) -> Change | None:
    """The entity's canonical body, or None when it is already canonical."""
    result = canonicalize(entity.content, ENTITY_PROFILE, entity.name)
    if result.text == entity.content:
        return None
    return Change(
        kind="entity",
        row_id=entity.id,
        label=entity.name,
        before=entity.content,
        after=result.text,
    )


def plan_changes(scenes: Sequence[Scene], entities: Sequence[Entity]) -> list[Change]:
    """Every row the normalizer would rewrite, scenes first."""
    changes = [change for change in (scene_change(scene) for scene in scenes) if change]
    changes.extend(change for change in (entity_change(entity) for entity in entities) if change)
    return changes


def format_change(change: Change) -> str:
    """A unified diff plus the structural-heading warning, when there is one."""
    lines: list[str] = []
    if change.structural_headings:
        lines.append(
            f"scene {change.row_id} ({change.label}) still carries structural "
            f"scene headings: {', '.join(change.structural_headings)} — "
            "not split; re-import the chapter archive to rebuild its scenes."
        )
    diff = difflib.unified_diff(
        change.before.splitlines(keepends=True),
        change.after.splitlines(keepends=True),
        fromfile=f"{change.kind}/{change.row_id} (before)",
        tofile=f"{change.kind}/{change.row_id} (after)",
    )
    lines.extend(line.rstrip("\n") for line in diff)
    return "\n".join(lines)


async def _load(novel_id: UUID | None) -> tuple[list[Scene], list[Entity]]:
    async with Session() as session:
        scene_statement = select(Scene)
        entity_statement = select(Entity)
        if novel_id is not None:
            chapter_ids = select(Chapter.id).where(Chapter.novel_id == novel_id)
            scene_statement = scene_statement.where(Scene.chapter_id.in_(chapter_ids))
            entity_statement = entity_statement.where(Entity.novel_id == novel_id)
        scenes = list((await session.scalars(scene_statement)).all())
        entities = list((await session.scalars(entity_statement)).all())
    return scenes, entities


async def normalize(novel_id: UUID | None, *, write: bool) -> list[Change]:
    """Plan the changes; write them when asked. Returns what changed (or would)."""
    scenes, entities = await _load(novel_id)
    changes = plan_changes(scenes, entities)
    if write and changes:
        async with Session() as session:
            for change in changes:
                row = await session.get(Scene if change.kind == "scene" else Entity, change.row_id)
                if row is None:
                    continue
                if change.kind == "scene":
                    if not isinstance(row, Scene):
                        raise RuntimeError(f"{change.row_id} did not load as a Scene")
                    row.body = change.after
                else:
                    if not isinstance(row, Entity):
                        raise RuntimeError(f"{change.row_id} did not load as an Entity")
                    row.content = change.after
            await session.commit()
    return changes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="normalize_content.py",
        description=(
            "Backfill scene and entity bodies to their canonical content profiles. "
            "Dry run by default."
        ),
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="apply the changes (without it, only the diff report is printed)",
    )
    parser.add_argument(
        "--novel",
        type=UUID,
        default=None,
        help="limit the run to one novel's scenes and entities",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    changes = asyncio.run(normalize(args.novel, write=args.write))
    if not changes:
        print("content is already canonical")
    else:
        for change in changes:
            print(format_change(change))
            print()
        verb = "rewrote" if args.write else "would rewrite"
        print(
            f"{verb} {len(changes)} row(s); "
            + ("dry run, nothing written" if not args.write else "committed")
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
