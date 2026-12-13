"""Shared camera-focus normalization for reusable demo capture packages."""

from __future__ import annotations

from typing import TYPE_CHECKING

from scripts.demo_video_manifest import CAPTURE_HEIGHT, CAPTURE_WIDTH, Focus

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from playwright.sync_api import FloatRect, Locator

    Box = FloatRect | Mapping[str, float]


def union_focus(boxes: Sequence[Box]) -> Focus | None:
    """Normalize the union of measured boxes, or None when it has no visible area."""
    if not boxes:
        return None
    left = min(box["x"] for box in boxes)
    top = min(box["y"] for box in boxes)
    right = max(box["x"] + box["width"] for box in boxes)
    bottom = max(box["y"] + box["height"] for box in boxes)
    x = max(0.0, min(1.0, left / CAPTURE_WIDTH))
    y = max(0.0, min(1.0, top / CAPTURE_HEIGHT))
    width = max(0.0, min(1.0, right / CAPTURE_WIDTH)) - x
    height = max(0.0, min(1.0, bottom / CAPTURE_HEIGHT)) - y
    if width <= 0 or height <= 0:
        return None
    return Focus(x=x, y=y, width=width, height=height)


def focus_for_locators(locators: Sequence[Locator], *, scroll: bool = True) -> Focus | None:
    """Normalize the union of one or more visible UI regions.

    One locator keeps the single-block behaviour; several name blocks that are
    co-visible in one scroll position, which the caller is responsible for
    (scrolling each in turn would move the page between measurements).
    """
    boxes: list[FloatRect] = []
    for locator in locators:
        if scroll:
            locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None and box["width"] > 0 and box["height"] > 0:
            boxes.append(box)
    return union_focus(boxes)


def focus_for_locator(locator: Locator, *, scroll: bool = True) -> Focus | None:
    """Normalize one visible UI region for the renderer's guided camera."""
    return focus_for_locators((locator,), scroll=scroll)
