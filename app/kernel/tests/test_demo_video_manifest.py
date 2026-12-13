"""Contracts for reusable demo-video recipes and their rendered timelines."""

import itertools
import json
from pathlib import Path
from typing import cast

import pytest

from scripts.demo_video_manifest import (
    CaptureError,
    Chapter,
    Clip,
    EntityIdentity,
    EntityRow,
    EntitySuggestion,
    Focus,
    OutroCopy,
    PaintMarker,
    Recipe,
    RecipeError,
    RelationRow,
    TimelineError,
    band_marker,
    build_video_props,
    entity_suggestion,
    hold_frames,
    load_recipe,
    reading_frames,
    write_promotion_suggestions,
    write_video_props,
)


def test_entity_suggestion_carries_the_full_created_record() -> None:
    target = EntityIdentity(id="maya", name="Dr. Maya Chen")
    created = EntityRow(
        id="relay",
        name="Resonanz-Transponder LC-89",
        type="object",
        content="Ein Relais, das auf den Druckverlauf der Station reagiert.",
        aliases=["LC-89"],
        tags=["Relais"],
    )
    relation = RelationRow(
        from_entity_id="relay",
        to_entity_id="maya",
        relation_type="verbunden mit",
    )

    suggestion = entity_suggestion(created, target, relation)

    assert suggestion == EntitySuggestion(
        name="Resonanz-Transponder LC-89",
        entity_type="object",
        content="Ein Relais, das auf den Druckverlauf der Station reagiert.",
        aliases=("LC-89",),
        tags=("Relais",),
        relation_target="Dr. Maya Chen",
        relation_type="verbunden mit",
    )


def test_entity_suggestion_rejects_a_relation_that_connects_the_wrong_entities() -> None:
    created = EntityRow(
        id="relay",
        name="Resonance Transponder LC-89",
        type="object",
        content="A relay that responds to the station's pressure curve.",
        aliases=[],
        tags=[],
    )
    target = EntityIdentity(id="maya", name="Dr. Maya Chen")
    relation = RelationRow(
        from_entity_id="someone-else",
        to_entity_id="maya",
        relation_type="connected to",
    )

    # A mismatched relation is a capture failure with attribution, not a plain
    # ValueError a maintainer has to trace back to its origin.
    with pytest.raises(CaptureError, match="does not connect"):
        entity_suggestion(created, target, relation)


def test_write_promotion_suggestions_is_review_only_json(tmp_path: Path) -> None:
    suggestion = EntitySuggestion(
        name="Resonanz-Transponder LC-89",
        entity_type="object",
        content="Ein Relais, das auf den Druckverlauf der Station reagiert.",
        aliases=("LC-89",),
        tags=("Relais",),
        relation_target="Dr. Maya Chen",
        relation_type="verbunden mit",
    )
    path = tmp_path / "entity-interview.suggestions.json"

    write_promotion_suggestions(path, "dead-signal", (suggestion,))

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written == {
        "schema": 2,
        "demo": "dead-signal",
        "status": "review-required",
        "entities": [
            {
                "name": "Resonanz-Transponder LC-89",
                "type": "object",
                "content": "Ein Relais, das auf den Druckverlauf der Station reagiert.",
                "aliases": ["LC-89"],
                "tags": ["Relais"],
                "relationTarget": "Dr. Maya Chen",
                "relationType": "verbunden mit",
            }
        ],
    }


def recipe_data() -> dict[str, object]:
    return {
        "id": "entity-interview",
        "title": "Build an entity with AI",
        "demo": "dead-signal",
        "locale": "de",
        "packages": ["entity_interview"],
        "output": "assets/video/entity-interview.mp4",
    }


def write_recipe(tmp_path: Path, **overrides: object) -> Path:
    path = tmp_path / "recipe.json"
    path.write_text(json.dumps(recipe_data() | overrides), encoding="utf-8")
    return path


def _recipe() -> Recipe:
    return Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )


def _clip(*chapters: Chapter) -> Clip:
    return Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=chapters[-1].end,
        chapters=chapters,
    )


def test_load_recipe_preserves_package_order_and_output(tmp_path: Path) -> None:
    path = tmp_path / "demo-recipe.json"
    path.write_text(json.dumps(recipe_data()), encoding="utf-8")

    loaded = load_recipe(path)

    assert loaded == Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )


def test_recipe_defaults_to_seeded_mode(tmp_path: Path) -> None:
    assert load_recipe(write_recipe(tmp_path)).setup is False


def test_recipe_accepts_explicit_setup_mode(tmp_path: Path) -> None:
    assert load_recipe(write_recipe(tmp_path, setup=True)).setup is True


def test_recipe_rejects_a_non_boolean_setup_mode(tmp_path: Path) -> None:
    with pytest.raises(RecipeError, match="setup must be a boolean"):
        load_recipe(write_recipe(tmp_path, setup="true"))


def test_recipe_rejects_an_unknown_setup_field(tmp_path: Path) -> None:
    with pytest.raises(RecipeError, match="unknown recipe fields"):
        load_recipe(write_recipe(tmp_path, setup_mode=True))


def test_recipe_rejects_duplicate_packages(tmp_path: Path) -> None:
    data = recipe_data()
    data["packages"] = ["entity_interview", "entity_interview"]
    path = tmp_path / "demo-recipe-duplicate.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RecipeError, match="duplicate package"):
        load_recipe(path)


def test_recipe_rejects_output_outside_the_repository(tmp_path: Path) -> None:
    data = recipe_data()
    data["output"] = "../outside.mp4"
    path = tmp_path / "demo-recipe-escape.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RecipeError, match="relative path"):
        load_recipe(path)


def test_recipe_rejects_unknown_package_names(tmp_path: Path) -> None:
    data = recipe_data()
    data["packages"] = ["../entity_interview"]
    path = tmp_path / "demo-recipe-module.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RecipeError, match="package"):
        load_recipe(path)


def test_build_video_props_carries_locale_and_source_trim() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="en",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=6.0,
        chapters=(Chapter("graph", "Open the graph", "The canon is ready.", 0.0, 6.0, None),),
        trim_before=1.25,
    )

    props = build_video_props(recipe, (clip,), fps=30, intro_frames=60, outro_frames=30)

    assert props.locale == "en"
    assert props.clips[0].trim_before_frames == 38


def test_build_video_props_gives_the_outro_four_seconds_to_read() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="en",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=1.0,
        chapters=(Chapter("graph", "T", "C", 0.0, 1.0, None),),
    )

    props = build_video_props(recipe, (clip,), fps=30)

    assert props.outro_frames == 120
    assert props.total_frames == 120 + 30 + 120


def test_reading_frames_follow_the_rule() -> None:
    assert (
        reading_frames("You decide", "Tab accepts the ghost: now it is a manuscript", 30) == 134
    )  # 55 characters
    assert reading_frames("T", "", 30) == 26  # 1 character: 2 frames + 24


def test_a_short_recording_is_held_and_a_long_one_is_not_cut() -> None:
    assert hold_frames(90, 134) == 44
    assert hold_frames(200, 134) == 0


def test_hold_beyond_three_seconds_or_the_live_part_is_refused() -> None:
    clip = _clip(
        Chapter(
            "a",
            "You decide",
            "Tab accepts the ghost: now it is a manuscript",
            0.0,
            1.0,
            None,
            freeze_from=1.0,
        )
    )

    with pytest.raises(TimelineError, match="shorten the caption or let the moment last longer"):
        build_video_props(_recipe(), (clip,))


@pytest.mark.parametrize(
    ("title", "caption"),
    [
        ("T" * 33, "C"),
        ("T", "C" * 91),
    ],
)
def test_caption_limits_are_enforced(title: str, caption: str) -> None:
    clip = _clip(Chapter("a", title, caption, 0.0, 4.0, None, freeze_from=4.0))

    with pytest.raises(TimelineError, match="chapter 'a'"):
        build_video_props(_recipe(), (clip,))


def test_chapter_closed_within_a_frame_is_refused() -> None:
    clip = _clip(
        Chapter("a", "T", "C", 0.0, 1.0, None, freeze_from=1.0),
        Chapter("b", "T", "C", 1.0, 2.0, None, freeze_from=1.0),
    )

    with pytest.raises(TimelineError, match="shorter than one frame"):
        build_video_props(_recipe(), (clip,))


def test_clip_length_is_the_sum_of_output_lengths() -> None:
    clip = _clip(
        Chapter(
            "a",
            "You decide",
            "Tab accepts the ghost: now it is a manuscript",
            0.0,
            6.0,
            None,
            freeze_from=80 / 30,
        ),
        Chapter(
            "saved",
            "Saved",
            "Your accepted scene is saved in canon.",
            6.0,
            9.0,
            None,
            freeze_from=9.0,
        ),
    )

    props = build_video_props(_recipe(), (clip,), fps=30, intro_frames=60, outro_frames=90)

    assert [chapter.duration_frames for chapter in props.clips[0].chapters] == [134, 110]
    assert props.clips[0].duration_frames == 244
    assert props.total_frames == 60 + 244 + 90


def test_placed_chapters_never_overlap_in_source_time() -> None:
    # The renderer's source mapping (trim + localStart + offset) is only sound
    # while every chapter's live span ends before the next chapter's source
    # start — invoked by the first-start form chapter, whose live span ends
    # well inside the following chapter's gap.
    clip = _clip(
        Chapter(
            "a",
            "You decide",
            "Tab accepts the ghost: now it is a manuscript",
            0.0,
            7.5,
            None,
            freeze_from=80 / 30,
        ),
        Chapter(
            "b", "Saved", "Your accepted scene is saved in canon.", 7.5, 10.4, None, freeze_from=9.9
        ),
        Chapter(
            "c",
            "Done",
            "The scene waits in your chapter, saved.",
            10.4,
            13.0,
            None,
            freeze_from=12.6,
        ),
    )

    props = build_video_props(_recipe(), (clip,), fps=30)

    placed = props.clips[0].chapters
    for chapter, following in itertools.pairwise(placed):
        assert chapter.local_start_frame + chapter.live_frames <= following.local_start_frame
    last = placed[-1]
    assert last.local_start_frame + last.live_frames <= round(clip.duration * 30)


def test_gap_frames_are_the_raw_tail_after_the_close(tmp_path: Path) -> None:
    clip = _clip(Chapter("a", "T", "C", 0.0, 2.0, None, freeze_from=1.6))

    props = build_video_props(_recipe(), (clip,))
    chapter = props.clips[0].chapters[0]

    assert chapter.live_frames == 48
    assert chapter.gap_frames == 12
    assert chapter.duration_frames == 48

    closed_at_the_end = (
        build_video_props(
            _recipe(), (_clip(Chapter("a", "T", "C", 0.0, 2.0, None, freeze_from=2.0)),)
        )
        .clips[0]
        .chapters[0]
    )
    assert closed_at_the_end.gap_frames == 0

    path = tmp_path / "props.json"
    write_video_props(path, props)
    written = json.loads(path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert written["gapFrames"] == 12


def test_build_video_props_places_intro_clips_chapters_and_outro() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=6.0,
        chapters=(
            Chapter("graph", "Open the graph", "The canon is ready.", 0.0, 2.0, None),
            Chapter(
                "interview",
                "Answer the interview",
                "The proposal follows the answers.",
                2.0,
                6.0,
                Focus(0.72, 0.1, 0.24, 0.8),
            ),
        ),
    )

    props = build_video_props(recipe, (clip,), fps=30, intro_frames=60, outro_frames=30)

    assert props.total_frames == 60 + 90 + 130 + 30
    assert props.clips[0].from_frame == 60
    assert props.clips[0].duration_frames == 220
    assert props.clips[0].chapters[0].local_start_frame == 0
    assert props.clips[0].chapters[0].live_frames == 60
    assert props.clips[0].chapters[0].hold_frames == 30
    assert props.clips[0].chapters[0].duration_frames == 90
    assert props.clips[0].chapters[1].local_start_frame == 60
    assert props.clips[0].chapters[1].live_frames == 120
    assert props.clips[0].chapters[1].hold_frames == 10
    assert props.clips[0].chapters[1].duration_frames == 130


def test_build_video_props_places_multiple_packages_in_recipe_order() -> None:
    recipe = Recipe(
        id="two-packages",
        title="Two features",
        demo="dead-signal",
        locale="de",
        packages=("first", "second"),
        output=Path("assets/video/two-packages.mp4"),
    )
    first = Clip(
        id="first",
        src="captures/first.webm",
        duration=2.0,
        chapters=(Chapter("graph", "First", "First package.", 0.0, 2.0, None),),
    )
    second = Clip(
        id="second",
        src="captures/second.webm",
        duration=3.0,
        chapters=(Chapter("saved", "Second", "Second package.", 0.0, 3.0, None),),
        trim_before=0.5,
    )

    props = build_video_props(recipe, (first, second), fps=30, intro_frames=60, outro_frames=30)

    assert props.total_frames == 60 + 62 + 90 + 30
    assert props.clips[0].from_frame == 60
    assert props.clips[0].duration_frames == 62
    assert props.clips[1].from_frame == 122
    assert props.clips[1].duration_frames == 90
    assert props.clips[1].trim_before_frames == 15


def test_build_video_props_rejects_out_of_order_packages() -> None:
    recipe = Recipe(
        id="two-packages",
        title="Two features",
        demo="dead-signal",
        locale="de",
        packages=("first", "second"),
        output=Path("assets/video/two-packages.mp4"),
    )
    first = Clip(
        id="first",
        src="captures/first.webm",
        duration=2.0,
        chapters=(Chapter("graph", "First", "First package.", 0.0, 2.0, None),),
    )
    second = Clip(
        id="second",
        src="captures/second.webm",
        duration=3.0,
        chapters=(Chapter("saved", "Second", "Second package.", 0.0, 3.0, None),),
    )

    with pytest.raises(TimelineError, match="package order"):
        build_video_props(recipe, (second, first))


def test_bundled_recipe_loads_and_names_a_real_package() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/entity-interview.json")

    assert recipe.demo == "dead-signal"
    assert recipe.locale == "en"
    assert recipe.packages == ("entity_interview",)
    assert recipe.output == Path("assets/video/entity-interview.mp4")


def test_first_start_recipe_loads_in_setup_mode() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/first-start.json")

    assert recipe.id == "first-start"
    assert recipe.demo == "dead-signal"
    assert recipe.locale == "en"
    assert recipe.packages == ("first_start",)
    assert recipe.setup is True
    assert recipe.output == Path("assets/video/first-start.mp4")
    assert recipe.outro == OutroCopy(title="Begin with Dead Signal.")
    assert recipe.intro_subtitle == "No account, no key — the real setup wizard."


def test_build_video_props_rejects_a_clip_source_outside_its_package_capture() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/other.webm",
        duration=2.0,
        chapters=(Chapter("graph", "Open the graph", "The canon is ready.", 0.0, 2.0, None),),
    )

    with pytest.raises(TimelineError, match="src"):
        build_video_props(recipe, (clip,))


def test_build_video_props_rejects_gaps_between_chapters() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=6.0,
        chapters=(
            Chapter("graph", "Open the graph", "The canon is ready.", 0.0, 2.0, None),
            Chapter("interview", "Answer", "The proposal follows.", 2.5, 6.0, None),
        ),
    )

    with pytest.raises(TimelineError, match="contiguous"):
        build_video_props(recipe, (clip,))


def test_build_video_props_rejects_focus_below_the_frame() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=2.0,
        chapters=(
            Chapter(
                "interview",
                "Answer",
                "The proposal follows.",
                0.0,
                2.0,
                Focus(0.1, 0.9, 0.5, 0.2),
            ),
        ),
    )

    with pytest.raises(TimelineError, match="focus"):
        build_video_props(recipe, (clip,))


def test_build_video_props_rejects_focus_outside_the_frame() -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=2.0,
        chapters=(
            Chapter(
                "interview",
                "Answer",
                "The proposal follows.",
                0.0,
                2.0,
                Focus(0.9, 0.1, 0.2, 0.5),
            ),
        ),
    )

    with pytest.raises(TimelineError, match="focus"):
        build_video_props(recipe, (clip,))


def test_write_video_props_emits_json_for_remotion(tmp_path: Path) -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Build an entity with AI",
        demo="dead-signal",
        locale="de",
        packages=("entity_interview",),
        output=Path("assets/video/entity-interview.mp4"),
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=2.0,
        chapters=(Chapter("graph", "Open the graph", "The canon is ready.", 0.0, 2.0, None),),
    )
    props = build_video_props(recipe, (clip,), fps=30, intro_frames=60, outro_frames=30)
    path = tmp_path / "props.json"

    write_video_props(path, props)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["title"] == "Build an entity with AI"
    assert written["totalFrames"] == 60 + 90 + 30
    assert written["clips"][0]["chapters"][0]["title"] == "Open the graph"
    assert written["clips"][0]["chapters"][0]["gapFrames"] == 0
    assert written["outro"] is None


def test_recipe_outro_is_carried_into_the_rendered_props(tmp_path: Path) -> None:
    recipe = Recipe(
        id="writing-continuation",
        title="Keep the good line",
        demo="dead-signal",
        locale="en",
        packages=("writing_continuation",),
        output=Path("assets/video/writing-continuation.mp4"),
        outro=OutroCopy(
            title="You keep the final say.",
        ),
    )
    clip = Clip(
        id="writing_continuation",
        src="captures/writing_continuation.webm",
        duration=1.0,
        chapters=(Chapter("open", "T", "C", 0.0, 1.0, None),),
    )
    props = build_video_props(recipe, (clip,))
    path = tmp_path / "props.json"

    write_video_props(path, props)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["outro"] == {
        "title": "You keep the final say.",
    }


def test_props_carry_close_keep_clear_and_camera() -> None:
    props = build_video_props(
        _recipe(),
        (
            _clip(
                Chapter(
                    id="a",
                    title="T",
                    caption="C",
                    start=0.0,
                    end=2.0,
                    focus=None,
                    freeze_from=1.5,
                    keep_clear=Focus(0.1, 0.1, 0.2, 0.2),
                    camera="cut",
                )
            ),
        ),
    )

    chapter = props.clips[0].chapters[0]
    assert chapter.live_frames == 45  # round(1.5 s * 30 fps)
    assert chapter.keep_clear == Focus(0.1, 0.1, 0.2, 0.2)
    assert chapter.camera == "cut"
    assert chapter.duration_frames == 45
    assert chapter.gap_frames == 15


def test_chapter_rejects_a_close_outside_its_time() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            freeze_from=2.5,
        )
    )

    with pytest.raises(TimelineError, match="freeze_from"):
        build_video_props(_recipe(), (clip,))


def test_chapter_rejects_an_unknown_camera_mode() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            camera="pan",
        )
    )

    with pytest.raises(TimelineError, match="camera"):
        build_video_props(_recipe(), (clip,))


def test_chapter_rejects_a_close_at_its_start() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            freeze_from=0.0,
        )
    )

    with pytest.raises(TimelineError, match="freeze_from"):
        build_video_props(_recipe(), (clip,))


def test_chapter_accepts_a_close_at_its_end() -> None:
    props = build_video_props(
        _recipe(),
        (
            _clip(
                Chapter(
                    id="a",
                    title="T",
                    caption="C",
                    start=0.0,
                    end=2.0,
                    focus=None,
                    freeze_from=2.0,
                )
            ),
        ),
    )

    chapter = props.clips[0].chapters[0]
    assert chapter.live_frames == chapter.duration_frames == 60


def test_chapter_rejects_a_keep_clear_outside_the_recorded_frame() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            keep_clear=Focus(0.9, 0.1, 0.3, 0.2),
        )
    )

    with pytest.raises(TimelineError, match="recorded frame"):
        build_video_props(_recipe(), (clip,))


def test_chapter_rejects_a_zero_width_keep_clear() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            keep_clear=Focus(0.1, 0.1, 0.0, 0.2),
        )
    )

    with pytest.raises(TimelineError, match="positive"):
        build_video_props(_recipe(), (clip,))


def test_write_video_props_defaults_a_chapter_without_a_close(tmp_path: Path) -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
        )
    )
    props = build_video_props(_recipe(), (clip,))
    path = tmp_path / "props.json"

    write_video_props(path, props)

    chapter = json.loads(path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert chapter["liveFrames"] == chapter["durationFrames"] == 60
    assert chapter["keepClear"] is None
    assert chapter["camera"] == "ease"


def test_write_video_props_emits_close_keep_clear_and_camera(tmp_path: Path) -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            freeze_from=1.5,
            keep_clear=Focus(0.1, 0.1, 0.2, 0.2),
            camera="cut",
        )
    )
    props = build_video_props(_recipe(), (clip,))
    path = tmp_path / "props.json"

    write_video_props(path, props)

    chapter = json.loads(path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert chapter["liveFrames"] == 45
    assert chapter["gapFrames"] == 15
    assert chapter["keepClear"] == {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}
    assert chapter["camera"] == "cut"


def test_band_marker_crops_a_fixed_header_band_in_device_pixels() -> None:
    # The structure step's outgoing reference: full width, from the frame's top to a
    # CSS-defined bottom. 96 CSS px is the sticky app header plus the strip of stable
    # surface beneath it: 96 * CAPTURE_SCALE device rows.
    marker = band_marker(
        b"screenshot",
        "structure",
        bottom_css=96.0,
        edge="outgoing",
        min_live=2.8,
    )

    assert marker.chapter_id == "structure"
    assert marker.edge == "outgoing"
    assert marker.min_live == 2.8
    assert marker.png == b"screenshot"
    assert marker.crop == (0, 0, 1920, 144)


def test_band_marker_refuses_a_band_without_height() -> None:
    with pytest.raises(CaptureError, match="band for 'structure' has no height"):
        band_marker(b"screenshot", "structure", bottom_css=0.0, edge="outgoing")


def test_band_marker_refuses_a_band_past_the_frame() -> None:
    with pytest.raises(CaptureError, match="outside the 720 css px frame"):
        band_marker(b"screenshot", "structure", bottom_css=800.0, edge="outgoing")


def _serialized_keys(value: object) -> object:
    """The JSON shape of a serialized object: every mapping key, no values."""
    if isinstance(value, dict):
        mapping = cast("dict[str, object]", value)
        return {key: _serialized_keys(item) for key, item in mapping.items()}
    if isinstance(value, list):
        items = cast("list[object]", value)
        return [_serialized_keys(item) for item in items]
    return None


def test_writer_never_serializes_paint_markers(tmp_path: Path) -> None:
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=2.0,
        # A title may legitimately contain either word; only the marker data is absent.
        chapters=(Chapter("graph", "Paint the marker", "C", 0.0, 2.0, None),),
        paint_markers=(
            PaintMarker(
                "graph",
                b"screenshot",
                (0, 0, 10, 10),
                edge="outgoing",
                min_live=5.0,
            ),
        ),
    )
    props = build_video_props(_recipe(), (clip,))
    path = tmp_path / "props.json"

    write_video_props(path, props)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["clips"][0]["chapters"][0]["title"] == "Paint the marker"
    assert _serialized_keys(written) == {
        "title": None,
        "locale": None,
        "fps": None,
        "width": None,
        "height": None,
        "introFrames": None,
        "outroFrames": None,
        "totalFrames": None,
        "outro": None,
        "clips": [
            {
                "id": None,
                "src": None,
                "fromFrame": None,
                "durationFrames": None,
                "trimBeforeFrames": None,
                "chapters": [
                    {
                        "id": None,
                        "title": None,
                        "caption": None,
                        "localStartFrame": None,
                        "liveFrames": None,
                        "holdFrames": None,
                        "gapFrames": None,
                        "durationFrames": None,
                        "focus": None,
                        "keepClear": None,
                        "camera": None,
                        "zoom": None,
                    }
                ],
            }
        ],
    }


def test_intro_subtitle_is_opt_in_and_extends_only_its_films_card(tmp_path: Path) -> None:
    subtitle = "No account, no key — the real setup wizard."
    recipe = Recipe(
        id="first-start",
        title="From first open to ready",
        demo="dead-signal",
        locale="en",
        packages=("entity_interview",),
        output=Path("assets/video/first-start.mp4"),
        intro_subtitle=subtitle,
    )
    clip = _clip(Chapter("open", "T", "C", 0.0, 1.0, None))

    props = build_video_props(recipe, (clip,))

    assert props.intro_frames == reading_frames("From first open to ready", subtitle, 30)
    assert props.intro_frames == 158
    assert props.intro_subtitle == subtitle
    assert props.intro_fade_frames == 12
    assert props.total_frames == 158 + 30 + 120

    path = tmp_path / "with-subtitle.json"
    write_video_props(path, props)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["introFrames"] == 158
    assert written["introSubtitle"] == subtitle
    assert written["introFadeFrames"] == 12

    plain = build_video_props(load_recipe(write_recipe(tmp_path)), (clip,))
    assert plain.intro_frames == 120
    assert plain.intro_subtitle is None
    assert plain.intro_fade_frames == 0
    plain_path = tmp_path / "plain.json"
    write_video_props(plain_path, plain)
    plain_written = json.loads(plain_path.read_text(encoding="utf-8"))
    assert "introSubtitle" not in plain_written
    assert "introFadeFrames" not in plain_written


def test_recipe_rejects_an_overlong_or_empty_intro_subtitle(tmp_path: Path) -> None:
    with pytest.raises(RecipeError, match="introSubtitle must be at most 90 characters"):
        load_recipe(write_recipe(tmp_path, introSubtitle="x" * 91))
    with pytest.raises(RecipeError, match="introSubtitle must be non-empty"):
        load_recipe(write_recipe(tmp_path, introSubtitle="   "))


def test_chapter_ease_delay_is_opt_in_and_serialized(tmp_path: Path) -> None:
    delayed = _clip(Chapter("a", "T", "C", 0.0, 2.0, None, freeze_from=2.0, ease_delay=1.5))
    props = build_video_props(_recipe(), (delayed,))
    assert props.clips[0].chapters[0].ease_delay_frames == 45

    path = tmp_path / "delayed.json"
    write_video_props(path, props)
    chapter = json.loads(path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert chapter["easeDelayFrames"] == 45

    plain = build_video_props(
        _recipe(), (_clip(Chapter("b", "T", "C", 0.0, 2.0, None, freeze_from=2.0)),)
    )
    plain_path = tmp_path / "plain.json"
    write_video_props(plain_path, plain)
    plain_chapter = json.loads(plain_path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert "easeDelayFrames" not in plain_chapter


@pytest.mark.parametrize("ease_delay", [-0.1, float("nan")])
def test_chapter_rejects_an_invalid_ease_delay(ease_delay: float) -> None:
    clip = _clip(Chapter("a", "T", "C", 0.0, 2.0, None, freeze_from=2.0, ease_delay=ease_delay))

    with pytest.raises(TimelineError, match="ease_delay"):
        build_video_props(_recipe(), (clip,))


def test_chapter_rejects_an_ease_delay_that_outlasts_the_live_part() -> None:
    clip = _clip(Chapter("a", "T", "C", 0.0, 1.0, None, freeze_from=1.0, ease_delay=1.0))

    with pytest.raises(TimelineError, match="live for only"):
        build_video_props(_recipe(), (clip,))


def test_recipe_rejects_subtitle_and_outro_body(tmp_path: Path) -> None:
    with pytest.raises(RecipeError, match="unknown recipe fields: subtitle"):
        load_recipe(write_recipe(tmp_path, subtitle="A demo."))

    with_body = tmp_path / "outro-body.json"
    with_body.write_text(
        json.dumps(
            recipe_data()
            | {
                "outro": {
                    "title": "You keep the final say.",
                    "body": "Nothing is saved until you review and approve it.",
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RecipeError, match="unknown outro fields: body"):
        load_recipe(with_body)


def test_recipe_rejects_titles_over_thirty_characters(tmp_path: Path) -> None:
    with pytest.raises(RecipeError, match="title must be at most 30 characters"):
        load_recipe(write_recipe(tmp_path, title="x" * 31))

    long_outro = tmp_path / "long-outro.json"
    long_outro.write_text(
        json.dumps(recipe_data() | {"outro": {"title": "x" * 31}}),
        encoding="utf-8",
    )
    with pytest.raises(RecipeError, match="outro title must be at most 30 characters"):
        load_recipe(long_outro)


def test_cards_last_120_frames_by_default() -> None:
    props = build_video_props(
        _recipe(),
        (_clip(Chapter("open", "T", "C", 0.0, 1.0, None)),),
    )

    assert props.intro_frames == 120
    assert props.outro_frames == 120


def test_bundled_writing_recipe_keeps_only_the_final_say_title() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/writing-continuation.json")

    assert recipe.outro == OutroCopy(title="You keep the final say.")


def test_props_carry_a_package_local_zoom(tmp_path: Path) -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=Focus(0.075, 0.1598, 0.9, 0.3054),
            freeze_from=2.0,
            zoom=1.23,
        )
    )
    props = build_video_props(_recipe(), (clip,))
    path = tmp_path / "props.json"

    write_video_props(path, props)

    assert props.clips[0].chapters[0].zoom == 1.23
    chapter = json.loads(path.read_text(encoding="utf-8"))["clips"][0]["chapters"][0]
    assert chapter["zoom"] == 1.23


def test_chapter_rejects_a_zoom_without_a_focus() -> None:
    clip = _clip(
        Chapter(
            id="a",
            title="T",
            caption="C",
            start=0.0,
            end=2.0,
            focus=None,
            freeze_from=2.0,
            zoom=1.23,
        )
    )
    with pytest.raises(TimelineError, match="without a focus"):
        build_video_props(_recipe(), (clip,))


def test_chapter_rejects_a_zoom_outside_the_camera_limits() -> None:
    for zoom in (0.9, 1.8, float("nan")):
        clip = _clip(
            Chapter(
                id="a",
                title="T",
                caption="C",
                start=0.0,
                end=2.0,
                focus=Focus(0.075, 0.1598, 0.9, 0.3054),
                freeze_from=2.0,
                zoom=zoom,
            )
        )
        with pytest.raises(TimelineError, match="zoom"):
            build_video_props(_recipe(), (clip,))
