from __future__ import annotations

import re
from typing import Any

import pytest

from scripts.screenshot_manifest import (
    _SHOT_PATHS,  # pyright: ignore[reportPrivateUsage]  the table is pinned by the sweep test
    README_SHOTS,
    README_STAND_IN_DISCLOSURE,
    SHOTS,
    STAND_IN_DISCLOSURE,
    STAND_INS,
    Shot,
    files_for_shots,
    main,
    render_index,
    shots_for_paths,
    validate_shots,
)


def _shot(**overrides: Any) -> Shot:
    fields: dict[str, Any] = {
        "name": "99-test",
        "title": "Title",
        "caption": "Caption",
        "group": "Writing",
        "theme": "light",
    }
    fields.update(overrides)
    return Shot(**fields)


def test_shot_names_are_unique_and_safe() -> None:
    validate_shots(SHOTS)
    names = [shot.name for shot in SHOTS]
    assert len(names) == len(set(names))
    assert all(re.fullmatch(r"\d{2}-[a-z0-9-]+", name) for name in names)


def test_required_surfaces_and_readme_selection_exist() -> None:
    required = {
        "20-workspace-rebuilt",
        "21-workspace-rebuilt-dark",
        "22-zen",
        "23-zen-dark",
        "24-welcome-setup",
        "25-dossiers",
        "26-sources",
        "27-causality",
        "28-settings-hub",
        "29-ai-rules",
        "30-prompts",
        "31-entity-create",
        "32-entity-create-dark",
        "33-entity-interview",
        "34-entity-interview-dark",
    }
    assert required <= {shot.name for shot in SHOTS}
    assert tuple(shot.name for shot in README_SHOTS) == (
        "20-workspace-rebuilt",
        "21-workspace-rebuilt-dark",
        "22-zen",
        "25-dossiers",
        "27-causality",
        "28-settings-hub",
        "30-prompts",
        "33-entity-interview",
    )
    assert not any(shot.name.startswith("update-") for shot in SHOTS)


def test_index_discloses_the_model_stand_ins() -> None:
    rendered = render_index(SHOTS)
    assert STAND_IN_DISCLOSURE in rendered
    for entry in STAND_INS:
        subject = f"both {entry.surface} frames" if entry.both else f"the {entry.surface} frame"
        assert subject in rendered, entry.surface
        if entry.frames:
            assert f"{subject} ({' and '.join(entry.frames)})" in rendered, entry.surface


def test_both_disclosures_carry_every_stand_in_surface() -> None:
    for entry in STAND_INS:
        subject = f"both {entry.surface} frames" if entry.both else f"the {entry.surface} frame"
        assert subject in README_STAND_IN_DISCLOSURE, entry.surface
        assert subject in STAND_IN_DISCLOSURE, entry.surface
        if entry.frames:
            cited = f"({' and '.join(entry.frames)})"
            assert cited in STAND_IN_DISCLOSURE, entry.surface
            assert cited not in README_STAND_IN_DISCLOSURE, entry.surface


def test_every_extraction_frame_names_extraction() -> None:
    """Frames 25, 36, 39 and 40 carry extraction or the cast it produced."""
    entries = {entry.surface: entry for entry in STAND_INS}
    frames = {"25": "dossiers", "36": "knowledge-dock", "39": "graph", "40": "graph"}
    for frame, surface in frames.items():
        assert "extract" in entries[surface].clause, f"frame {frame} hides its extraction"
        if frame != "25":
            assert frame in entries[surface].frames, f"{surface} does not cite frame {frame}"


def test_index_links_every_master_once() -> None:
    rendered = render_index(SHOTS)
    for shot in SHOTS:
        assert rendered.count(f"../../assets/screenshots/{shot.name}.png") == 1
    assert "/home/" not in rendered
    assert "assets/screenshots/" in rendered


def test_validate_rejects_duplicate_and_unsafe_names() -> None:
    with pytest.raises(ValueError, match="duplicate shot name"):
        validate_shots((_shot(), _shot(title="Another")))
    with pytest.raises(ValueError, match="must match"):
        validate_shots((_shot(name="99 Test"),))


def test_validate_rejects_unknown_theme() -> None:
    with pytest.raises(ValueError, match="unknown theme"):
        validate_shots((_shot(theme="sepia"),))


def test_validate_rejects_unknown_group() -> None:
    with pytest.raises(ValueError, match="unknown group"):
        validate_shots((_shot(group="Setup"),))


def test_validate_rejects_empty_title_and_caption() -> None:
    for field in ("title", "caption"):
        with pytest.raises(ValueError, match="title and a caption"):
            validate_shots((_shot(**{field: "   "}),))


def test_validate_rejects_control_characters_in_text() -> None:
    for field in ("title", "caption"):
        with pytest.raises(ValueError, match="control characters"):
            validate_shots((_shot(**{field: "Two\nlines"}),))


def test_index_renders_captions_as_visible_prose() -> None:
    rendered = render_index((_shot(caption="A caption beside the frame"),))
    assert rendered.count("A caption beside the frame") == 2


def test_index_escapes_markdown_in_titles_and_captions() -> None:
    rendered = render_index((_shot(title="A [title] # here", caption="One ] two # three"),))
    assert "### A \\[title\\] \\# here" in rendered
    assert "![One \\] two \\# three](../../assets/screenshots/99-test.png)" in rendered
    assert "One \\] two \\# three" in rendered.splitlines()[-1]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "app/capabilities/planning/web/CausalityPage.tsx",
            ["27-causality", "47-causality-dark"],
        ),
        (
            "app/capabilities/knowledge/web/DossiersPage.tsx",
            ["25-dossiers", "46-dossiers-dark"],
        ),
        ("app/capabilities/knowledge/web/SourcesPage.tsx", ["26-sources"]),
        ("app/capabilities/knowledge/web/sources.ts", ["26-sources"]),
        (
            "app/capabilities/knowledge/web/LoreGraphPage.tsx",
            [
                "31-entity-create",
                "32-entity-create-dark",
                "33-entity-interview",
                "34-entity-interview-dark",
                "39-graph",
                "40-graph-dark",
            ],
        ),
        (
            "app/capabilities/knowledge/web/graphLayout.ts",
            [
                "31-entity-create",
                "32-entity-create-dark",
                "33-entity-interview",
                "34-entity-interview-dark",
                "39-graph",
                "40-graph-dark",
            ],
        ),
        (
            "app/capabilities/knowledge/web/DossierBody.tsx",
            [
                "25-dossiers",
                "46-dossiers-dark",
                "31-entity-create",
                "32-entity-create-dark",
                "33-entity-interview",
                "34-entity-interview-dark",
                "39-graph",
                "40-graph-dark",
            ],
        ),
        (
            "app/capabilities/planning/web/TimelinePage.tsx",
            ["41-timeline", "42-timeline-dark"],
        ),
        (
            "app/capabilities/planning/web/storyboardDialogs.tsx",
            ["43-storyboard", "44-storyboard-dark"],
        ),
        (
            "app/capabilities/prompts/web/PromptsPage.tsx",
            ["30-prompts", "49-prompts-dark"],
        ),
        (
            "app/capabilities/prompts/web/routes.tsx",
            ["30-prompts", "49-prompts-dark"],
        ),
        ("app/capabilities/settings/web/ai-rules/AiRulesPage.tsx", ["29-ai-rules"]),
        (
            "app/capabilities/settings/web/SettingsPage.tsx",
            ["28-settings-hub", "48-settings-hub-dark"],
        ),
        (
            "app/capabilities/setup/web/WelcomePage.tsx",
            ["24-welcome-setup"],
        ),
        ("app/capabilities/setup/web/steps/BasisStep.tsx", ["45-setup-basis"]),
        (
            "app/capabilities/writing/web/ShelfPage.tsx",
            ["37-shelf", "38-shelf-dark"],
        ),
        (
            "app/capabilities/writing/web/ZenMode.tsx",
            ["22-zen", "23-zen-dark"],
        ),
        (
            "app/capabilities/knowledge/web/interview/EntityInterview.tsx",
            [
                "31-entity-create",
                "32-entity-create-dark",
                "33-entity-interview",
                "34-entity-interview-dark",
                "39-graph",
                "40-graph-dark",
            ],
        ),
        (
            "app/capabilities/knowledge/web/entityCreate/EntityCreateDialog.tsx",
            [
                "25-dossiers",
                "46-dossiers-dark",
                "31-entity-create",
                "32-entity-create-dark",
                "33-entity-interview",
                "34-entity-interview-dark",
                "39-graph",
                "40-graph-dark",
            ],
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else "shots",
)
def test_a_surface_component_path_selects_only_its_shots(path: str, expected: list[str]) -> None:
    assert shots_for_paths([path]) == expected


@pytest.mark.parametrize(
    "path",
    [
        "web/globals.css",
        "web/components/TopBar.tsx",
        "web/index.html",
        "i18n/en.json",
        "scripts/screenshots.py",
        "scripts/screenshot_manifest.py",
        "app/capabilities/writing/web/i18n/en.json",
        "app/capabilities/writing/web/routes.tsx",
        "web/lib/theme.ts",
        "app/capabilities/planning/web/CausalityView.tsx",
        "app/capabilities/writing/web/SceneEditor.tsx",
    ],
    ids=lambda path: path,
)
def test_a_shared_or_unmapped_ui_path_selects_all_shots(path: str) -> None:
    assert shots_for_paths([path]) is None


def test_a_global_path_dominates_a_specific_one() -> None:
    changed = [
        "app/capabilities/planning/web/CausalityPage.tsx",
        "web/globals.css",
    ]
    assert shots_for_paths(changed) is None


@pytest.mark.parametrize(
    "path",
    [
        "docs/guide.md",
        "i18n/de.json",
        "app/capabilities/planning/web/CausalityPage.test.tsx",
        "app/capabilities/knowledge/web/interview/EntityInterview.test.tsx",
        "web/lib/generated/overlays.ts",
        "web/lib/test/setup.ts",
    ],
    ids=lambda path: path,
)
def test_a_non_triggering_path_selects_no_shots(path: str) -> None:
    assert shots_for_paths([path]) == []


def test_no_changed_paths_select_no_shots() -> None:
    assert shots_for_paths([]) == []


def test_selection_follows_manifest_order_not_input_order() -> None:
    changed = [
        "app/capabilities/planning/web/TimelinePage.tsx",
        "app/capabilities/planning/web/CausalityPage.tsx",
    ]
    assert shots_for_paths(changed) == [
        "27-causality",
        "47-causality-dark",
        "41-timeline",
        "42-timeline-dark",
    ]


def test_the_capture_clock_script_selects_only_the_transcript_shots() -> None:
    # A clock-label change moves only the transcript stamp's pixels: the two
    # interview frames. The zen pomodoro is paused before it mounts, and
    # every other time on screen is relative.
    assert shots_for_paths(["scripts/capture_clock.py"]) == [
        "33-entity-interview",
        "34-entity-interview-dark",
    ]


# --- the publish step's files-for-shots mode -------------------------------


def test_files_for_shots_lists_the_selected_frames_paths_sorted() -> None:
    # Duplicates collapse; the order follows the paths, not the input.
    assert files_for_shots("27-causality,25-dossiers,27-causality") == [
        "assets/screenshots/25-dossiers.png",
        "assets/screenshots/27-causality.png",
    ]


def test_files_for_shots_names_the_dark_twin_frames_too() -> None:
    paths = files_for_shots("41-timeline,42-timeline-dark")
    assert paths == [
        "assets/screenshots/41-timeline.png",
        "assets/screenshots/42-timeline-dark.png",
    ]


def test_files_for_shots_rejects_an_unknown_shot_name() -> None:
    # The selection comes from the decide job against the same manifest;
    # an unknown name is a bug and must not pass silently.
    with pytest.raises(ValueError, match="unknown shot"):
        files_for_shots("27-causality,00-nope")


def test_cli_files_for_shots_prints_one_path_per_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--files-for-shots", "22-zen,37-shelf"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "assets/screenshots/22-zen.png",
        "assets/screenshots/37-shelf.png",
    ]


def test_cli_files_for_shots_refuses_an_unknown_shot_with_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--files-for-shots", "00-nope"])
    assert excinfo.value.code == 2
    assert "unknown shot" in capsys.readouterr().err


def test_cli_without_a_mode_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == 2
    assert "--files-for-shots" in capsys.readouterr().err


def test_every_mapped_shot_name_exists_in_the_manifest() -> None:
    known = {shot.name for shot in SHOTS}
    for _pattern, names in _SHOT_PATHS:
        assert set(names) <= known, names
        assert names, _pattern
