"""The one-time content normalizer's planning and diff report."""

from __future__ import annotations

from uuid import uuid4

from app.kernel.contracts.models import Entity, Scene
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
