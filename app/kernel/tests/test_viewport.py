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
        self.url = "http://127.0.0.1:3100/test"
        self.viewport_size = _VIEWPORT

    def evaluate(self, expression: str, arg: object = None) -> object:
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


def test_the_measurement_carries_no_unused_viewport_width() -> None:
    # The viewport comes from ``page.viewport_size``; a second copy in the
    # evaluate result was dead weight and could disagree with the real one.
    assert "viewportWidth" not in viewport._MEASURE_FITS  # pyright: ignore[reportPrivateUsage]
