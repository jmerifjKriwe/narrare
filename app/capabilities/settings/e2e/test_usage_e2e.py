"""The Usage surface on the real stack (contract 2.8): the settings
capability's third page, proven over browser, API and Postgres.

The page opens empty on a fresh instance (the empty-state text, the hub
door current, the document title naming the page). A fake-kind provider's
model test lands an anonymous usage booking (``settings.test``, the fake answers
locally — no network ever leaves), and the page then shows the bucket with
its fake-zero cost as a real figure, in the by-task table and in the
by-model table under the fake profile's model id. Switching back to the
previously viewed 7-day period fetches the new row too. The whole trip runs in one
document: the model test is reached through the hub's KI-Regeln link and
the page is re-entered through the hub's Nutzung link — no reload — so
the return proves the remount re-reads the summary instead of serving
the cache from the first opening. The probe prompt the test call audits
is absent from the page.
"""

import re
from time import monotonic
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, Response, expect

from app.capabilities.settings.e2e.helpers import (
    create_fake_provider,
    create_model,
    expect_ai_rules,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
HUB_LABEL = t("shell.hub.label")
USAGE = t("settings.usage")
EMPTY = t("settings.usage.empty")
TEST_BUTTON = t("settings.ai.models.test")
TEST_OK = re.compile(r"Test bestanden · \d[\d.]* ms")
LAST7 = t("settings.usage.last7")
BY_MODEL = t("settings.usage.byModel")
PROBE_PROMPT = "Reply with a single word: ok."


def goto_usage(page: Page) -> Page:
    """Open the Usage surface. The page testid stands on mount, before the
    strict read answers — callers assert the read's own face (the
    empty-state text or the by-task table) after this returns."""
    page.goto(f"{BASE}/settings/usage")
    expect(page.get_by_test_id("usage-page")).to_be_visible()
    return page


def _task_row(page: Page, task_key: str):
    return page.locator(f'[data-testid="usage-task-row"][data-task-key="{task_key}"]')


def _model_row(page: Page, model: str):
    return page.locator(f'[data-testid="usage-model-row"][data-model="{model}"]')


def _is_summary_for(answer: Response, days: int) -> bool:
    return answer.request.method == "GET" and answer.url.endswith(
        f"/api/llm-calls/summary?days={days}"
    )


def test_the_usage_page_shows_the_empty_state_then_the_model_test_call(
    page: Page, installed: Stack
) -> None:
    """Empty first, then populated by a real model test, reached and left
    through the hub's links in one document — no reload: the settings.test
    row shows calls >= 1 with the fake's real-zero cost and zero unpriced
    calls, and the cached 7-day period refreshes to show it too."""
    provider_id = create_fake_provider()
    create_model(provider_id, name="Lokal-Schreiber", model_id="llama3:8b")

    goto_usage(page)
    expect(page.get_by_text(EMPTY)).to_be_visible()
    nav = page.get_by_role("navigation", name=HUB_LABEL)
    expect(nav.get_by_role("link", name=t("shell.hub.usage"))).to_have_attribute(
        "aria-current", "page"
    )
    assert USAGE in page.title()

    document_start = page.evaluate("performance.timeOrigin")
    priming_started = monotonic()
    with page.expect_response(lambda answer: _is_summary_for(answer, 7)) as first_seven_days:
        page.get_by_role("button", name=LAST7).click()
    assert first_seven_days.value.ok
    assert first_seven_days.value.json()["totals"]["calls"] == 0
    expect(page.get_by_text(EMPTY)).to_be_visible()

    nav.get_by_role("link", name=t("shell.hub.aiRules")).click()
    expect_ai_rules(page)
    card = page.locator('[data-testid="model-card"]', has_text="Lokal-Schreiber")
    card.get_by_role("button", name=TEST_BUTTON).click()
    expect(card.get_by_text(TEST_OK)).to_be_visible()

    with page.expect_response(lambda answer: _is_summary_for(answer, 30)) as default_period:
        nav.get_by_role("link", name=t("shell.hub.usage")).click()
    assert default_period.value.ok
    expect(page.get_by_test_id("usage-period-30")).to_have_attribute("aria-pressed", "true")
    row = _task_row(page, "settings.test")
    expect(row).to_be_visible()
    expect(page.get_by_test_id("usage-total-row")).to_be_visible()
    # The by-model table shows the fake profile's own model (the id the
    # test call audited) under its fake provider kind.
    expect(page.get_by_role("heading", name=BY_MODEL)).to_be_visible()
    model_row = _model_row(page, "llama3:8b")
    expect(model_row).to_be_visible()
    expect(model_row).to_have_attribute("data-provider-kind", "fake")
    expect(model_row).to_contain_text("fake")
    cells = row.locator("td")
    calls_text = cells.nth(0).inner_text().replace(".", "").replace(",", "")
    assert int(calls_text) >= 1
    # The fake's priced-at-zero cost renders as a real figure — no empty
    # mark anywhere in the row, and the probe's prompt text never shows.
    expect(cells.nth(4)).to_have_text("0,00")
    expect(cells.nth(5)).to_have_text("0")
    assert "—" not in (row.text_content() or "")
    assert PROBE_PROMPT not in page.content()

    assert page.evaluate("performance.timeOrigin") == document_start
    assert monotonic() - priming_started < 30, "the 7-day cache must still be fresh on the old code"
    with page.expect_response(lambda answer: _is_summary_for(answer, 7)) as refreshed_seven_days:
        page.get_by_role("button", name=LAST7).click()
    assert refreshed_seven_days.value.ok
    assert refreshed_seven_days.value.json()["totals"]["calls"] >= 1
    expect(page.get_by_test_id("usage-period-7")).to_have_attribute("aria-pressed", "true")
    expect(_task_row(page, "settings.test")).to_be_visible()
    expect(_model_row(page, "llama3:8b")).to_be_visible()
    assert_accessible(page)
