# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The causality strip on the real stack (W6 Task 6): the wave's proof face.

The chain renders the novel's two sources — the written scenes with their
plans, then the planned-only plans — chapter-grouped, the „Erzwingt"
connectors between an entry and its successor, the „Kapitel-Übergang" only
where the immediately preceding rendered group carries entries (an empty
chapter between two populated ones breaks the chain, no arrow crosses it).
A missing conflict or resolution renders the honest „—" and names the gap
count, a gapless chain reads as closed, a written scene without a plan stays
visible as unplanned and is never a gap, and an empty novel walks to the
storyboard where scenes are planned. The sibling doors stand on every face.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.planning.e2e.helpers import (
    create_chapter,
    create_novel,
    goto_causality,
    save_scenes,
    scene,
    set_theme,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]


def _keyboard_scrolls_track(page: Page) -> None:
    """The causality track is on the keyboard and really moves: focus it,
    prove it overflows horizontally, then two ArrowRight presses each advance
    its own scrollLeft while the page's scrollY stays put. Chromium applies
    the keyboard scroll on a later task, so each press waits for the offset
    to pass its prior value, then settles two equal animation frames before
    sampling — a smooth scroll's tail can never satisfy the next wait."""
    track = page.get_by_test_id("causality-track")
    track.focus()
    expect(track).to_be_focused()

    measured = track.evaluate(
        """(element) => ({
            scrollWidth: element.scrollWidth,
            clientWidth: element.clientWidth,
        })"""
    )
    assert measured["scrollWidth"] > measured["clientWidth"], (
        f"the causality track is not scrollable before the keyboard proof: {measured}"
    )

    def scroll_left() -> int:
        return track.evaluate("element => element.scrollLeft")

    def settle() -> None:
        result = track.evaluate(
            """(element) => new Promise((resolve) => {
                let previous = element.scrollLeft;
                let stable = 0;
                let frames = 0;
                const tick = () => {
                    const current = element.scrollLeft;
                    stable = current === previous ? stable + 1 : 0;
                    previous = current;
                    frames += 1;
                    if (stable >= 2) {
                        resolve({ settled: true, value: current });
                        return;
                    }
                    if (frames >= 120) {
                        resolve({ settled: false, value: current });
                        return;
                    }
                    requestAnimationFrame(tick);
                };
                requestAnimationFrame(tick);
            })"""
        )
        assert result["settled"], (
            "the causality track's scrollLeft never settled after 120 frames "
            f"(two equal samples required): {result}"
        )

    def wait_past(previous: int) -> None:
        page.wait_for_function(
            "([element, previousLeft]) => element.scrollLeft > previousLeft",
            arg=[track.element_handle(), previous],
        )

    window_before = page.evaluate("() => window.scrollY")
    settle()
    start = scroll_left()
    for _ in range(2):
        track.press("ArrowRight")
        wait_past(start)
        settle()
        moved = scroll_left()
        assert moved > start, f"ArrowRight left the causality track at {moved}px"
        start = moved
    window_after = page.evaluate("() => window.scrollY")
    assert window_after == window_before, (
        f"the causality track scrolled the page: {window_before}px -> {window_after}px"
    )


def _seed_chain(novel_id: str) -> list[str]:
    """Four chapters: a full scene, a gapped one, an answered one, a
    chapter the fan answers with nothing — the label card stands alone —
    and one scene-bearing chapter AFTER the empty one, so the fixture
    covers the break: no transition crosses an empty chapter into the
    scenes that follow it."""
    first = create_chapter(novel_id, "Ankunft")
    second = create_chapter(novel_id, "Notfall-Code")
    third = create_chapter(novel_id, "Der Nebel")
    fourth = create_chapter(novel_id, "Der Aufbruch")
    save_scenes(
        novel_id,
        str(first["id"]),
        [
            scene(
                "Kalibrierung der Messsonde",
                conflict="Die Sonde schlägt bei 14.2 Hz aus.",
                resolution="Der Außenposten wird evakuiert.",
                status="complete",
            ),
            scene("Der Ausfall", conflict="Der Strom fällt aus.", status="planned"),
        ],
    )
    save_scenes(
        novel_id,
        str(second["id"]),
        [
            scene(
                "Die Evakuierung",
                conflict="Zu wenige Kapseln für alle.",
                resolution="Die Crew teilt sich auf.",
                status="complete",
            )
        ],
    )
    save_scenes(
        novel_id,
        str(fourth["id"]),
        [
            scene(
                "Der Marsch",
                conflict="Der Weg führt durch den Nebel.",
                resolution="Die Crew folgt den Markierungen.",
                status="complete",
            )
        ],
    )
    return [
        str(first["id"]),
        str(second["id"]),
        str(third["id"]),
        str(fourth["id"]),
    ]


def test_the_chain_renders_the_seeded_scenes(page: Page, installed: Stack) -> None:
    """The real fan-out's answer, chained: the counts and the gap chip on
    the fields' own math, the connectors exactly where the fields support
    them, the missing answer the honest „—", and the empty chapter's label
    card without an arrow into emptiness."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    _seed_chain(novel_id)
    goto_causality(page, novel_id)

    # The seed writes plans without written scenes: the written total is
    # honestly zero and the four plans are named separately as planned-only.
    counts = page.get_by_test_id("causality-counts")
    expect(counts).to_contain_text("4 Kapitel")
    expect(counts).to_contain_text("0 Szenen gesamt")
    expect(counts).to_contain_text("4 Pläne ohne Szene")
    expect(page.get_by_test_id("causality-chain")).to_contain_text("Kausaler Faden: 1 offene Lücke")

    chapters = page.get_by_test_id("causality-chapter")
    expect(chapters).to_have_count(4)
    expect(chapters.filter(has_text="Ankunft")).to_contain_text(
        "Szene 1.1: Kalibrierung der Messsonde"
    )
    expect(chapters.filter(has_text="Ankunft")).to_contain_text("Szene 1.2: Der Ausfall")

    # The fields: the answered scene carries its words, the gapped one the
    # honest dash on its resolution — and the status badges say Verfasst /
    # Geplant from the lifecycle.
    kalibrierung = page.get_by_test_id("causality-scene").filter(
        has_text="Kalibrierung der Messsonde"
    )
    expect(kalibrierung).to_contain_text("Die Sonde schlägt bei 14.2 Hz aus.")
    expect(kalibrierung).to_contain_text("Der Außenposten wird evakuiert.")
    expect(kalibrierung).to_contain_text(t("planning.sceneStatus.complete"))
    ausfall = page.get_by_test_id("causality-scene").filter(has_text="Der Ausfall")
    expect(ausfall).to_contain_text("Der Strom fällt aus.")
    expect(ausfall).to_contain_text(t("planning.sceneStatus.planned"))
    expect(ausfall.get_by_text("—", exact=True)).to_have_count(1)

    # The connectors: „Erzwingt" between the two scenes of one chapter,
    # „Kapitel-Übergang" only where the IMMEDIATELY preceding rendered
    # group bears scenes — the empty „Der Nebel" stands with its label
    # card alone and NO arrow crosses it into „Der Aufbruch": the chain
    # is broken, and the next chapter's scenes claim no forcing through
    # the void.
    expect(page.get_by_test_id("causality-link")).to_have_count(1)
    expect(
        page.get_by_test_id("causality-link").get_by_text(t("planning.causality.forces"))
    ).to_be_visible()
    expect(page.get_by_test_id("causality-transition")).to_have_count(1)
    expect(
        page.get_by_test_id("causality-transition").get_by_text(
            t("planning.causality.chapterTransition")
        )
    ).to_be_visible()
    expect(chapters.filter(has_text="Der Nebel")).to_contain_text("0 Einträge")
    expect(chapters.filter(has_text="Der Aufbruch")).to_contain_text("Szene 4.1: Der Marsch")

    # The methodology row counts the same truth.
    expect(page.get_by_test_id("causality-bento")).to_contain_text("Status: 1 offene Lücke")

    # Task 8 (#1386/D2): the filled chain stands under the page h1, the
    # track header as its h2.
    h1 = page.get_by_role("heading", level=1)
    expect(h1).to_have_count(1)
    expect(h1).to_contain_text(t("planning.sub.causality"))
    expect(
        page.get_by_role("heading", name=t("planning.causality.trackLabel"), level=2)
    ).to_be_visible()

    # The light-theme axe floor clears on the populated causality face
    # itself — scanned while this page stands, before the doors walk to
    # the siblings (a scan after the walk would grade the storyboard, not
    # this surface).
    assert_accessible(page)

    # The track is keyboard-reachable and scrolls for real on a screen where
    # the chain cannot fit — the small viewport is the reason the region
    # exists. The wide face's axe scan above stays the graded surface.
    wide = page.viewport_size
    assert wide is not None
    page.set_viewport_size({"width": 390, "height": 844})
    _keyboard_scrolls_track(page)
    page.set_viewport_size(wide)

    # The sibling doors walk on the populated face.
    page.get_by_test_id("causality-timeline-door").click()
    expect(page.get_by_test_id("timeline-page")).to_be_visible()
    page.go_back()
    expect(page.get_by_test_id("causality-page")).to_be_visible()
    page.get_by_test_id("causality-storyboard-door").click()
    expect(page.get_by_test_id("storyboard-page")).to_be_visible()


def test_the_gapless_chain_reads_as_closed(page: Page, installed: Stack) -> None:
    """Every scene answered: the chain chip names the chain closed — the
    real zero, not a dressed-up gap count."""
    novel = create_novel("Das Winterhaus")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    save_scenes(
        novel_id,
        str(chapter["id"]),
        [
            scene(
                "Der Ausfall",
                conflict="Der Strom fällt aus.",
                resolution="Notstrom übernimmt.",
                status="complete",
            ),
            scene(
                "Der Marsch",
                conflict="Der Weg ist vereist.",
                resolution="Die Crew seilt sich ab.",
                status="in_progress",
            ),
        ],
    )
    goto_causality(page, novel_id)
    expect(page.get_by_test_id("causality-chain")).to_contain_text(
        t("planning.causality.chainWhole")
    )
    expect(page.get_by_test_id("causality-bento")).to_contain_text("Status: 0 offene Lücken")
    expect(page.get_by_test_id("causality-scene")).to_have_count(2)
    expect(page.get_by_test_id("causality-link")).to_have_count(1)


def test_the_empty_novel_doors_to_the_storyboard(page: Page, installed: Stack) -> None:
    """The unbesetzt banner walks to the storyboard, where scenes are
    planned — planning owns no scene-create seam — and the doors back keep
    the round trip honest."""
    novel = create_novel("Das leere Buch")
    novel_id = str(novel["id"])
    goto_causality(page, novel_id)

    empty = page.get_by_test_id("causality-empty")
    expect(empty).to_contain_text(t("planning.causality.empty"))
    # Task 8 (D2): the empty face still carries the one visible h1.
    expect(page.get_by_role("heading", level=1)).to_have_count(1)
    manuscript = page.get_by_test_id("causality-manuscript-door")
    expect(manuscript).to_have_attribute("href", f"/novels/{novel_id}")

    # The verketten door and the banner's own door both walk to the
    # storyboard's guidance face.
    page.get_by_test_id("causality-verketten-door").click()
    expect(page.get_by_test_id("storyboard-page")).to_be_visible()
    expect(page.get_by_test_id("storyboard-empty")).to_be_visible()
    expect(page.get_by_role("link", name=t("planning.storyboard.emptyDoor"))).to_have_attribute(
        "href", f"/novels/{novel_id}"
    )

    # Back to the strip: its empty face keeps its own doors.
    page.get_by_test_id("storyboard-causality-door").click()
    expect(page.get_by_test_id("causality-empty")).to_be_visible()
    page.get_by_role("button", name=t("planning.causality.emptyDoor")).click()
    expect(page.get_by_test_id("storyboard-empty")).to_be_visible()


def test_the_chain_marks_an_unplanned_scene_without_a_gap(page: Page, installed: Stack) -> None:
    """A written scene without a plan stands in the chain — marked unplanned,
    its honest note instead of conflict/resolution, and the chain reads
    gapless because an unplanned scene is never a causality finding."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")
    goto_causality(page, novel_id)

    card = page.get_by_test_id("causality-scene").filter(has_text="Ankunft im Schnee")
    expect(card).to_be_visible()
    expect(card).to_contain_text(t("planning.causality.unplanned"))
    expect(card).to_contain_text(t("planning.causality.unplannedNote"))
    # No plan, no invented conflict/resolution slot.
    expect(card.get_by_text(t("planning.storyboard.conflict"), exact=False)).to_have_count(0)
    expect(card.get_by_text(t("planning.storyboard.resolutionField"), exact=False)).to_have_count(0)
    expect(page.get_by_test_id("causality-chain")).to_contain_text(
        t("planning.causality.chainWhole")
    )
    expect(page.get_by_test_id("causality-counts")).to_contain_text("1 Szene gesamt")
    assert_accessible(page)


def test_the_dark_chain_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The populated chain on the tokens' dark halves — the same WCAG A/AA
    floor the light face clears."""
    set_theme("dark")
    novel = create_novel("Das dunkle Buch")
    novel_id = str(novel["id"])
    _seed_chain(novel_id)
    goto_causality(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(
        page.get_by_test_id("causality-scene").filter(has_text="Kalibrierung der Messsonde")
    ).to_be_visible()
    assert_accessible(page)
