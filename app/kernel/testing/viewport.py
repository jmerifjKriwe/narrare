"""The mechanical viewport floor under every E2E flow: the page fits, panels cover.

``assert_page_fits`` measures the layout itself, not a screenshot: the
document's ``scrollWidth`` against the viewport's width; the shell's ``#main``
box against its own client width (since P8 the shell scrolls *inside* main, so
the document can stay narrow while that box overflows); and the document's
``scrollHeight`` against the viewport's height (chrome must not manufacture a
scrollbar). Where an editor is on screen, the prose column's **content box**
(its bounding rect minus its own computed horizontal paddings) must also clear
the 320 px a sentence needs. ``assert_overlay`` is the narrow-window panel
contract: a panel floating over the editor must lie at least half onto it, and
the editor's width must not move by so much as a pixel when the panel arrives
— a panel that squeezes instead of covers or merely clips an edge fails here,
at the delta, not by eye.

Like the a11y floor beside it, the helper is deliberately unable to pass
without having measured: a missing viewport, a selector that matches nothing
and an invisible editor are all failures — a check that cannot fail protects
nothing.
"""

from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Page

# The prose floor: the narrowest column long-form text stays readable in.
# The workbench's own padding (px-4, twice) is what yields it on a 360 px
# phone — the page spends 32 px on margins, and the editor card cancels them
# again (its 1 px edge and 15 px pad leave 330 px for the words).
MIN_PROSE_WIDTH = 320

# Both halves of the content-box definition, read in the browser at the same
# moment: the border-box rect and the computed horizontal paddings. One
# evaluate instead of two so the two numbers cannot disagree about layout.
_MEASURE_CONTENT_BOX = r"""
(selector) => {
  const element = document.querySelector(selector);
  if (element === null) return null;
  const rect = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  return {
    width: rect.width,
    padding: parseFloat(style.paddingLeft) + parseFloat(style.paddingRight),
  };
}
"""

# Every fit number in one layout read: the document's two scroll faces, the
# shell's own main box, and the viewport height — one evaluate so the numbers
# cannot disagree about a layout that changed between two reads. The viewport
# width comes from ``page.viewport_size``; a second copy here would be dead
# weight that could disagree with the size the page was actually given.
# When the main box actually overflows, the same read walks its descendants
# and returns the widest rows — element, width, right edge, classes — so a
# failing face carries its own evidence, and the evidence cannot be a later,
# different layout (#1212: an 8 px overflow no log could attribute). A page
# that fits pays nothing but the compare. Rows past the box are marked with
# ``>``; a scrollWidth past clientWidth with no row past the box is itself a
# finding (gutter or decoration, not content).
_MEASURE_FITS = r"""
() => {
  const main = document.getElementById("main");
  const fits = {
    documentScrollWidth: document.documentElement.scrollWidth,
    main: main === null ? null : { scrollWidth: main.scrollWidth, clientWidth: main.clientWidth },
    documentScrollHeight: document.documentElement.scrollHeight,
    viewportHeight: window.innerHeight,
  };
  if (main !== null && main.scrollWidth > main.clientWidth + 1) {
    const mainRect = main.getBoundingClientRect();
    const rows = [];
    for (const element of main.getElementsByTagName("*")) {
      const rect = element.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) continue;
      const style = getComputedStyle(element);
      if (style.display === "none") continue;
      const text = (element.textContent || "").trim();
      rows.push({
        tag: element.tagName.toLowerCase(),
        width: Math.round(rect.width * 10) / 10,
        right: Math.round((rect.right - mainRect.left) * 10) / 10,
        cls: (element.getAttribute("class") || "").slice(0, 140),
        text: text.length > 50 ? text.slice(0, 50) + "…" : text,
        hidden: style.visibility === "hidden",
      });
    }
    rows.sort((a, b) => b.right - a.right);
    fits.main.rows = rows.slice(0, 6);
  }
  return fits;
}
"""


def _widest_main_descendants(fits: dict[str, object]) -> str:
    """The main-face failure's evidence line, built from the measure itself.

    The rows rode in the same layout read as the numbers that failed, so the
    line cannot name a layout the measure never saw. Anything unexpected in
    their shape degrades to no line at all — the overflow failure itself must
    never be masked by its own instrumentation.
    """
    main = fits.get("main")
    if not isinstance(main, dict):
        return ""
    box = cast("dict[str, object]", main)
    rows, client = box.get("rows"), box.get("clientWidth")
    if not isinstance(rows, list) or not rows:
        return ""
    typed_rows = cast("list[object]", rows)
    threshold = float(client) + 1 if isinstance(client, (int, float)) else None
    parts: list[str] = []
    any_past = False
    for row in typed_rows:
        if not isinstance(row, dict):
            continue
        entry = cast("dict[str, object]", row)
        right = entry.get("right")
        past = (
            threshold is not None and isinstance(right, (int, float)) and float(right) > threshold
        )
        any_past = any_past or past
        parts.append(
            (">" if past else " ")
            + f"<{entry.get('tag')}> right {right}px, width {entry.get('width')}px, "
            f'class "{entry.get("cls")}"'
            + (f', text "{entry.get("text")}"' if entry.get("text") else "")
            + (" [hidden]" if entry.get("hidden") else "")
        )
    if not parts:
        return ""
    line = " the widest descendants of main: " + "; ".join(parts)
    if threshold is not None and not any_past:
        line += f" — none of them reaches past main's own box (client width {client} px)"
    return line


def assert_page_fits(
    page: Page, *, document_scrolls: bool = False, prose_selector: str | None = None
) -> None:
    """Fail unless ``page`` fits its viewport on both scroll faces, its prose column readable.

    Two width faces and one height face, each named for the regression that
    proves it can fail — a check that cannot fail protects nothing:

    * ``documentElement.scrollWidth`` against the viewport's width — the
      whole-page measure, everything laid out, overlays included;
    * the shell's own main box (``#main``, the skip link's target) against
      itself: ``scrollWidth <= clientWidth + 1``. Since the shell scroll
      moved into ``main`` (P8), a too-wide page no longer widens the
      document — it scrolls *inside* ``main``, and only this face sees it
      (a 600 px block at a 360 px viewport: document 360, main 600). When
      the face fails, the message carries #main's widest descendants —
      element, width, right edge, classes — so the culprit arrives named
      (#1212), not hunted through a screenshot;
    * ``documentElement.scrollHeight`` against ``window.innerHeight + 1`` —
      chrome must not manufacture scrollbars. The viewport-tall icon rail
      under the bar (P8 round 1) scrolled every >=1280 page by 53 px while
      both width faces measured clean.

    ``document_scrolls`` waives the scrollHeight face only — for a
    chrome-less standalone page that scrolls at document level by design;
    the caller owns the reason. Default is today's contract: all three faces.

    The ``+1`` tolerances are sub-pixel rounding, nothing more. With a
    ``prose_selector`` the content box (bounding rect minus computed
    horizontal paddings) must also clear :data:`MIN_PROSE_WIDTH`; the
    editor's own padding is what a narrow window spends on margins before
    the words lose their floor.
    """
    viewport = page.viewport_size
    if viewport is None:
        pytest.fail(f"the page has no viewport to fit: {page.url}")
    measured: object = page.evaluate(_MEASURE_FITS)
    if not isinstance(measured, dict):
        pytest.fail(f"the fit measurement came back malformed on {page.url}: {measured!r}")
    fits = cast("dict[str, object]", measured)

    document_scroll_width = fits.get("documentScrollWidth")
    if not isinstance(document_scroll_width, (int, float)):
        pytest.fail(f"the fit measurement came back malformed on {page.url}: {measured!r}")
    if float(document_scroll_width) > viewport["width"]:
        pytest.fail(
            f"the page overflows its viewport on {page.url}: "
            f"scrollWidth {document_scroll_width} > {viewport['width']}px"
        )
    main = fits.get("main")
    if not isinstance(main, dict):
        pytest.fail(f"the shell's main box is missing on {page.url}: #main matched nothing")
    box = cast("dict[str, object]", main)
    main_scroll, main_client = box.get("scrollWidth"), box.get("clientWidth")
    if not isinstance(main_scroll, (int, float)) or not isinstance(main_client, (int, float)):
        pytest.fail(f"the main box measurement came back malformed on {page.url}: {main!r}")
    if float(main_scroll) > float(main_client) + 1:
        pytest.fail(
            f"the page overflows inside main on {page.url}: "
            f"main scrollWidth {main_scroll}px > clientWidth {main_client}px — "
            f"the shell's own box scrolls sideways though the document does not."
            f"{_widest_main_descendants(fits)}"
        )
    if not document_scrolls:
        document_scroll_height = fits.get("documentScrollHeight")
        viewport_height = fits.get("viewportHeight")
        if not isinstance(document_scroll_height, (int, float)) or not isinstance(
            viewport_height, (int, float)
        ):
            pytest.fail(f"the fit measurement came back malformed on {page.url}: {measured!r}")
        if float(document_scroll_height) > float(viewport_height) + 1:
            pytest.fail(
                f"chrome manufactures a scrollbar on {page.url}: document "
                f"scrollHeight {document_scroll_height}px > viewport "
                f"{viewport_height}px"
            )
    if prose_selector is None:
        return
    measured: object = page.evaluate(_MEASURE_CONTENT_BOX, prose_selector)
    if not isinstance(measured, dict):
        pytest.fail(f"the prose selector matched nothing on {page.url}: {prose_selector}")
    verdict = cast("dict[str, object]", measured)
    box, padding = verdict.get("width"), verdict.get("padding")
    if not isinstance(box, (int, float)) or not isinstance(padding, (int, float)):
        pytest.fail(f"the prose measurement came back malformed on {page.url}: {measured!r}")
    content_box = float(box) - float(padding)
    if content_box < MIN_PROSE_WIDTH:
        pytest.fail(
            f"the prose column is starved on {page.url}: content box "
            f"{content_box}px < {MIN_PROSE_WIDTH}px (box {box}px, "
            f"padding {padding}px)"
        )


def assert_overlay(page: Page, *, editor_selector: str, panel_selector: str) -> None:
    """Fail unless ``panel_selector`` lies onto ``editor_selector`` without moving it.

    The width comparison is the honest one: the panel is lifted out of the
    layout in place (``display: none``, then restored — no navigation, no
    state), the editor measured closed and open, and the delta must be 0.
    A panel in the flow fails here by exactly the pixels it took. The
    covering half wants the panel's horizontal span to overlap at least half
    the narrower of the two spans — half the editor's where the editor is
    smaller, half the panel's where a drawer anchored at the opposite edge
    spans less than half of a wide editor. A panel beside the editor, or
    meeting it by a single pixel, fails here.
    """
    if page.locator(panel_selector).count() == 0:
        pytest.fail(f"the panel selector matched nothing on {page.url}: {panel_selector}")
    if page.locator(editor_selector).count() == 0:
        pytest.fail(f"the editor selector matched nothing on {page.url}: {editor_selector}")
    panel = page.locator(panel_selector)
    editor = page.locator(editor_selector)
    # Closed first: hide, measure, restore, measure. The restore is the panel
    # the test goes on asserting about, so it happens before any failure.
    panel.evaluate("element => { element.style.display = 'none' }")
    closed = editor.bounding_box()
    panel.evaluate("element => { element.style.display = '' }")
    opened = editor.bounding_box()
    cover = panel.bounding_box()
    if closed is None or opened is None:
        pytest.fail(f"the editor is not visible on {page.url}: {editor_selector}")
    if cover is None:
        pytest.fail(f"the panel is not visible on {page.url}: {panel_selector}")
    delta = abs(opened["width"] - closed["width"])
    if delta != 0:
        pytest.fail(
            f"the panel squeezes the editor on {page.url}: width moves by "
            f"{delta}px ({closed['width']}px closed, {opened['width']}px open)"
        )
    overlap = min(cover["x"] + cover["width"], opened["x"] + opened["width"]) - max(
        cover["x"], opened["x"]
    )
    floor = min(cover["width"], opened["width"]) / 2
    vertical = (
        cover["y"] < opened["y"] + opened["height"] and opened["y"] < cover["y"] + cover["height"]
    )
    if overlap < floor or not vertical:
        pytest.fail(
            f"the panel does not lie onto the editor on {page.url}: overlaps "
            f"{overlap}px < {floor}px (panel at [{cover['x']}, {cover['width']}] "
            f"against editor at [{opened['x']}, {opened['width']}])"
        )
