"""The viewport floor's failure faces, pinned one regression at a time.

``assert_page_fits`` grew two faces beyond the document width during the
UI-purge wave: the shell's own ``#main`` scroll box and the document height.
Neither had a test, so a change could delete one and leave every suite green
(#538). These fake a Playwright page with the exact measurement shape the
helper reads and prove each face fails on the dimensions it exists to catch.
"""

from typing import TYPE_CHECKING, Any, cast

import pytest

from app.kernel.testing import viewport

if TYPE_CHECKING:
    from playwright.sync_api import Page

_VIEWPORT = {"width": 360, "height": 720}


def _fits(**overrides: Any) -> dict[str, Any]:
    fits: dict[str, Any] = {
        "documentScrollWidth": 360,
        "main": {"scrollWidth": 360, "clientWidth": 360},
        "documentScrollHeight": 720,
        "viewportHeight": 720,
    }
    fits.update(overrides)
    return fits


class _Page:
    """The one bit of Playwright ``assert_page_fits`` reads."""

    def __init__(self, fits: dict[str, Any]) -> None:
        self._fits = fits
        self.evaluations = 0
        self.url = "http://127.0.0.1:3100/test"
        self.viewport_size = _VIEWPORT

    def evaluate(self, expression: str, arg: object = None) -> object:
        self.evaluations += 1
        return self._fits


def _page(**overrides: Any) -> Page:
    return cast("Page", _Page(_fits(**overrides)))


def test_a_fitting_page_passes() -> None:
    viewport.assert_page_fits(_page())


def test_the_document_width_face_fails_on_a_wide_page() -> None:
    with pytest.raises(pytest.fail.Exception, match=r"scrollWidth 601 > 360px"):
        viewport.assert_page_fits(_page(documentScrollWidth=601))


def test_the_shell_box_face_fails_even_when_the_document_fits() -> None:
    # The P8 shell scrolls inside #main: the document stays 360 px wide while
    # the box itself is 600 px. Only this face sees it.
    page = _page(main={"scrollWidth": 600, "clientWidth": 360})
    with pytest.raises(pytest.fail.Exception, match=r"main scrollWidth 600px > clientWidth 360px"):
        viewport.assert_page_fits(page)


def test_the_height_face_fails_when_chrome_manufactures_a_scrollbar() -> None:
    # The viewport-tall icon rail scrolled every >=1280 page by 53 px while
    # both width faces measured clean.
    with pytest.raises(pytest.fail.Exception, match=r"scrollHeight 773px > viewport 720px"):
        viewport.assert_page_fits(_page(documentScrollHeight=773))


def test_the_height_face_still_fails_when_the_waiver_is_absent() -> None:
    # The document_scrolls waiver (owner ruling, whole-branch fix wave) is
    # opt-in: with the parameter at its default, today's contract stands —
    # an over-tall document still fails the height face.
    with pytest.raises(pytest.fail.Exception, match=r"scrollHeight 773px > viewport 720px"):
        viewport.assert_page_fits(_page(documentScrollHeight=773), document_scrolls=False)


def test_document_scrolls_waives_only_the_height_face() -> None:
    # The waiver's other side: with document_scrolls=True the same over-tall
    # document passes — and the waiver reaches the height face ONLY. Both
    # width faces still fail an overflowing document, so every face keeps
    # its check-can-fail property.
    viewport.assert_page_fits(_page(documentScrollHeight=773), document_scrolls=True)
    with pytest.raises(pytest.fail.Exception, match=r"scrollWidth 601 > 360px"):
        viewport.assert_page_fits(_page(documentScrollWidth=601), document_scrolls=True)
    with pytest.raises(pytest.fail.Exception, match=r"main scrollWidth 600px > clientWidth 360px"):
        viewport.assert_page_fits(
            _page(main={"scrollWidth": 600, "clientWidth": 360}), document_scrolls=True
        )


def test_the_measurement_carries_no_unused_viewport_width() -> None:
    # The viewport comes from ``page.viewport_size``; a second copy in the
    # evaluate result was dead weight and could disagree with the real one.
    assert "viewportWidth" not in viewport._MEASURE_FITS  # pyright: ignore[reportPrivateUsage]


def _main_with_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The measure as ``_MEASURE_FITS`` returns it on an overflowing box: the
    numbers and the evidence rows from the one layout read."""
    return {"scrollWidth": 368, "clientWidth": 360, "rows": rows}


def test_the_shell_face_failure_names_the_widest_descendants() -> None:
    # #1212: an 8 px overflow no log could attribute. The failure now carries
    # the widest rows — element, width, right edge, classes — so the culprit
    # arrives named, not hunted through a screenshot.
    fake = _Page(
        _fits(
            main=_main_with_rows(
                [
                    {
                        "tag": "section",
                        "width": 368.0,
                        "right": 368.0,
                        "cls": "relative rounded-xl",
                        "text": "Der schmale Raum",
                        "hidden": False,
                    },
                    {
                        "tag": "div",
                        "width": 360.0,
                        "right": 360.0,
                        "cls": "wrap",
                        "text": "",
                        "hidden": False,
                    },
                ]
            )
        )
    )
    with pytest.raises(
        pytest.fail.Exception, match=r"widest descendants of main.*<section> right 368"
    ):
        viewport.assert_page_fits(cast("Page", fake))


def test_the_rows_say_so_when_no_descendant_reaches_past_the_box() -> None:
    # A scrollWidth past clientWidth with nothing past the box is itself a
    # finding — gutter or decoration, not content. The line must say so.
    fake = _Page(
        _fits(
            main=_main_with_rows(
                [
                    {
                        "tag": "div",
                        "width": 360.0,
                        "right": 360.0,
                        "cls": "wrap",
                        "text": "",
                        "hidden": False,
                    }
                ]
            )
        )
    )
    with pytest.raises(pytest.fail.Exception, match=r"none of them reaches past main's own box"):
        viewport.assert_page_fits(cast("Page", fake))


def test_unexpected_rows_do_not_mask_the_overflow() -> None:
    # The evidence is decoration on the failure, never a second failure: rows
    # in a shape the helper cannot read degrade to no line, and the overflow
    # itself still fails the face with its own numbers.
    fake = _Page(_fits(main={"scrollWidth": 368, "clientWidth": 360, "rows": "junk"}))
    with pytest.raises(pytest.fail.Exception, match=r"main scrollWidth 368px > clientWidth 360px"):
        viewport.assert_page_fits(cast("Page", fake))


def test_the_fit_check_is_one_layout_read() -> None:
    # One evaluate per check: the evidence rides in the measure (walked only
    # when the box overflows), so a second read — and a second, later layout —
    # can never disagree with the numbers that failed.
    fake = _Page(_fits())
    viewport.assert_page_fits(cast("Page", fake))
    assert fake.evaluations == 1
