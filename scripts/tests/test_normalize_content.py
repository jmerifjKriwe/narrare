"""The one-time content normalizer: planning, diff report and write path."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.kernel.contracts.models import Entity, Scene
from scripts import normalize_content
from scripts.normalize_content import (
    Change,
    build_parser,
    entity_change,
    format_change,
    plan_changes,
    scene_change,
)


def _scene(body: str, *, title: str = "") -> Scene:
    return Scene(
        user_id=uuid4(),
        chapter_id=uuid4(),
        position=1,
        title=title,
        body=body,
    )


def _entity(name: str, content: str) -> Entity:
    return Entity(
        user_id=uuid4(),
        novel_id=uuid4(),
        name=name,
        type="character",
        content=content,
        aliases=[],
        tags=[],
    )


def test_a_canonical_scene_is_unchanged() -> None:
    assert scene_change(_scene("Erster Absatz.\n\n**Fett**.\n\n---")) is None


def test_a_scene_change_normalizes_and_reports_structural_headings() -> None:
    change = scene_change(_scene("## Szene 1\n\n**Fett**", title="Ankunft"))
    assert change is not None
    assert change.after == "Szene 1\n\n**Fett**"
    assert change.structural_headings == ("## Szene 1",)


def test_a_scene_change_uses_the_active_profile_and_keeps_lists() -> None:
    assert scene_change(_scene("- eins\n- zwei")) is None
    change = scene_change(_scene("- eins\n    - zwei"))
    assert change is not None
    assert change.after == "- eins\n\n    - zwei"


def test_an_entity_change_drops_the_duplicate_title() -> None:
    change = entity_change(_entity("Mira", "# Mira\n\n![alt](x.png)"))
    assert change is not None
    assert change.after == "alt"


def test_plan_changes_puts_scenes_before_entities() -> None:
    changes = plan_changes(
        [_scene("## Heading")],
        [_entity("Mira", "# Mira\n\nBody.")],
    )
    assert [change.kind for change in changes] == ["scene", "entity"]


def test_the_diff_report_names_both_sides() -> None:
    change = Change(
        kind="scene",
        row_id=uuid4(),
        label="Ankunft",
        before="## Szene 1\n\nText.",
        after="Szene 1\n\nText.",
        structural_headings=("## Szene 1",),
    )
    report = format_change(change)
    assert "still carries structural scene headings" in report
    assert "from-file" not in report
    assert report.startswith("scene ")
    assert "-## Szene 1" in report
    assert "+Szene 1" in report


def test_the_cli_is_a_dry_run_unless_write_is_given() -> None:
    parser = build_parser()
    assert parser.parse_args([]).write is False
    assert parser.parse_args(["--write"]).write is True


class _MemorySession:
    """A session standing in for the database: the two selects answer from the
    rows it was built with, ``get`` answers per model, ``commit`` is counted."""

    def __init__(
        self,
        scenes: list[Scene],
        entities: list[Entity],
        loaded: dict[object, object] | None = None,
    ) -> None:
        self.scenes = scenes
        self.entities = entities
        self.loaded = loaded or {}
        self.commits = 0

    async def __aenter__(self) -> _MemorySession:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def scalars(self, statement: Any) -> Any:
        model = statement.column_descriptions[0]["entity"]
        rows = self.scenes if model is Scene else self.entities
        return SimpleNamespace(all=lambda: list(rows))

    async def get(self, model: object, _row_id: object) -> object:
        return self.loaded.get(model)

    async def commit(self) -> None:
        self.commits += 1


async def test_the_write_lands_every_planned_change_and_commits_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--write`` reloads each changed row, applies the plan's text and commits
    the batch once: scenes keep their body, entities their content."""
    scene = _scene("## Szene 1\n\n**Fett**")
    entity = _entity("Mira", "# Mira\n\nBody.")
    session = _MemorySession([scene], [entity], {Scene: scene, Entity: entity})
    monkeypatch.setattr(normalize_content, "Session", lambda: session)
    changes = await normalize_content.normalize(uuid4(), write=True)
    assert [change.kind for change in changes] == ["scene", "entity"]
    assert scene.body == changes[0].after == "Szene 1\n\n**Fett**"
    assert entity.content == changes[1].after == "Body."
    assert session.commits == 1


async def test_the_write_refuses_a_scene_row_that_is_not_a_scene(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row that did not load as the model its change names is a database out
    of step with the plan: the run refuses by name and commits nothing."""
    scene = _scene("## Szene 1")
    session = _MemorySession([scene], [], {Scene: _entity("Mira", "Body.")})
    monkeypatch.setattr(normalize_content, "Session", lambda: session)
    with pytest.raises(RuntimeError, match="did not load as a Scene"):
        await normalize_content.normalize(uuid4(), write=True)
    assert session.commits == 0


async def test_the_write_refuses_an_entity_row_that_is_not_an_entity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An entity row that is not an entity is refused by name, and nothing is
    committed."""
    entity = _entity("Mira", "# Mira\n\nBody.")
    session = _MemorySession([], [entity], {Entity: _scene("Body.")})
    monkeypatch.setattr(normalize_content, "Session", lambda: session)
    with pytest.raises(RuntimeError, match="did not load as an Entity"):
        await normalize_content.normalize(uuid4(), write=True)
    assert session.commits == 0
