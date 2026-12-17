"""The Usage surface on the real stack (contract 2.8): the settings
capability's third page, proven over browser, API and Postgres.

The page opens empty on a fresh instance (the empty-state text, the hub
door current, the document title naming the page). A fake-kind provider's
model test lands a real audit row (``settings.test``, the fake answers
locally — no network ever leaves), and the page then shows the row with
its fake-zero cost as a real figure, in the by-task table and in the
by-model table under the fake profile's model id. The period switch to
7 days refetches and the rows remain. The whole trip runs in one
document: the model test is reached through the hub's KI-Regeln link and
the page is re-entered through the hub's Nutzung link — no reload — so
the return proves the remount re-reads the summary instead of serving
the cache from the first opening. No prompt or response text ever
appears: the probe
prompt the test call audits is absent from the page.
"""

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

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


def test_the_usage_page_shows_the_empty_state_then_the_model_test_call(
    page: Page, installed: Stack
) -> None:
    """Empty first, then populated by a real model test, reached and left
    through the hub's links in one document — no reload: the settings.test
    row shows calls >= 1 with the fake's real-zero cost and zero unpriced
    calls, and the 7-day period keeps it."""
    goto_usage(page)
    expect(page.get_by_text(EMPTY)).to_be_visible()
    nav = page.get_by_role("navigation", name=HUB_LABEL)
    expect(nav.get_by_role("link", name=t("shell.hub.usage"))).to_have_attribute(
        "aria-current", "page"
    )
    assert USAGE in page.title()

    provider_id = create_fake_provider()
    create_model(provider_id, name="Lokal-Schreiber", model_id="llama3:8b")
    nav.get_by_role("link", name=t("shell.hub.aiRules")).click()
    expect_ai_rules(page)
    card = page.locator('[data-testid="model-card"]', has_text="Lokal-Schreiber")
    card.get_by_role("button", name=TEST_BUTTON).click()
    expect(card.get_by_text(TEST_OK)).to_be_visible()

    nav.get_by_role("link", name=t("shell.hub.usage")).click()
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

    with page.expect_response(
        lambda answer: (
            answer.request.method == "GET"
            and "/api/llm-calls/summary" in answer.url
            and "days=7" in answer.url
        )
    ) as answered:
        page.get_by_role("button", name=LAST7).click()
    assert answered.value.status == 200
    expect(page.get_by_test_id("usage-period-7")).to_have_attribute("aria-pressed", "true")
    expect(_task_row(page, "settings.test")).to_be_visible()
    expect(_model_row(page, "llama3:8b")).to_be_visible()
    assert_accessible(page)
