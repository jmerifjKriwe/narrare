"""Real-browser proof of the axe settle wait (issue #1412).

A finite animation must finish before axe runs, an infinite animation must
never hold the floor up, an animation still running past the deadline must fail
before axe is injected, and the deadline must fire even when frames are withheld.
"""

from typing import TYPE_CHECKING, cast

import pytest

# White-box probe of the real browser script, not a production import.
from app.kernel.testing.a11y import (
    _SETTLE_RUN,  # pyright: ignore[reportPrivateUsage]  # the real browser script
    assert_accessible,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

_FINITE_AND_INFINITE = """<!doctype html>
<html lang="de">
  <head>
    <title>Settle</title>
    <style>
      body { color: #111; background: #fff; }
      @keyframes fade { from { opacity: 0.2; } to { opacity: 1; } }
      @keyframes spin { to { transform: rotate(360deg); } }
      #finite { animation: fade 600ms linear 1 forwards; }
      #infinite { animation: spin 1s linear infinite; }
    </style>
  </head>
  <body>
    <p id="finite">Fertig</p>
    <p id="infinite">Dreht</p>
  </body>
</html>
"""

_TOO_LONG = """<!doctype html>
<html lang="de">
  <head>
    <title>Settle</title>
    <style>
      body { color: #111; background: #fff; }
      @keyframes fade { from { opacity: 0.2; } to { opacity: 1; } }
      #long { animation: fade 30s linear 1; }
    </style>
  </head>
  <body>
    <p id="long">Lange</p>
  </body>
</html>
"""


_ANIMATION_STATES = """\
() => document.getAnimations().map((animation) => {
  const target = animation.effect && animation.effect.target;
  return {
    id: target instanceof Element ? target.id : "",
    playState: animation.playState,
    iterations: animation.effect && animation.effect.getTiming().iterations,
  };
})
"""


def test_finite_animation_settles_and_infinite_does_not_block(page: Page) -> None:
    page.set_content(_FINITE_AND_INFINITE, wait_until="load")
    result = cast("dict[str, object]", page.evaluate(_SETTLE_RUN))
    assert result.get("settled") is True
    animations = cast("list[dict[str, object]]", page.evaluate(_ANIMATION_STATES))
    by_id = {row["id"]: row for row in animations}
    assert by_id["finite"]["playState"] == "finished"
    assert by_id["infinite"]["playState"] == "running"
    assert_accessible(page)


def test_animation_past_the_deadline_fails_before_axe_runs(page: Page) -> None:
    page.set_content(_TOO_LONG, wait_until="load")
    with pytest.raises(pytest.fail.Exception, match="never settled"):
        assert_accessible(page)
    assert page.evaluate("() => typeof window.axe") == "undefined"


def test_deadline_fires_when_frames_are_withheld(page: Page) -> None:
    page.set_content(_TOO_LONG, wait_until="load")
    page.evaluate("() => { window.requestAnimationFrame = () => 0; }")
    with pytest.raises(pytest.fail.Exception, match=r"never settled.*1 still running"):
        assert_accessible(page)
    assert page.evaluate("() => typeof window.axe") == "undefined"
