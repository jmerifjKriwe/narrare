"""Real-browser proof of the axe settle wait (issue #1412).

A finite animation must finish before axe runs, an infinite animation must
never hold the floor up, and an animation still running past the deadline must
fail before axe is injected.
"""

from typing import TYPE_CHECKING

import pytest

from app.kernel.testing.a11y import assert_accessible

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
      #finite { animation: fade 600ms linear 1; }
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


def test_finite_animation_settles_and_infinite_does_not_block(page: Page) -> None:
    page.set_content(_FINITE_AND_INFINITE, wait_until="load")
    assert_accessible(page)


def test_animation_past_the_deadline_fails_before_axe_runs(page: Page) -> None:
    page.set_content(_TOO_LONG, wait_until="load")
    with pytest.raises(pytest.fail.Exception, match="never settled"):
        assert_accessible(page)
    assert page.evaluate("() => typeof window.axe") == "undefined"
