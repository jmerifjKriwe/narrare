"""The honest unconfigured instance on the real stack: no AI at all.

The bare stack starts with no fake switch, no LLM provider and no embedding
provider. The driver read says so, the AI rules' diagnose card names the
absence and links to the provider section, and the provider create refuses a
fake with the switch's name — the development tool is not a user-facing kind.
"""

from typing import TYPE_CHECKING

import httpx
import pytest

from app.capabilities.settings.e2e.helpers import (
    DATABASE,
    complete_setup,
    delete_novel,
    goto_ai_rules,
    read_driver,
)
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

# The catalog's own words (de-DE context): the diagnose card's unconfigured
# title.
UNCONFIGURED_TITLE = t("settings.ai.diag.unconfiguredTitle")


def test_the_ai_rules_say_the_instance_is_unconfigured(bare_stack: Stack, page: Page) -> None:
    """The read and the card agree: no driver, and the link to the fix."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))

    assert read_driver() == {"kind": "unconfigured", "fakeAllowed": False}

    goto_ai_rules(page)
    card = page.get_by_test_id("driver-card")
    assert card.get_attribute("data-driver-kind") == "unconfigured"
    assert UNCONFIGURED_TITLE in card.inner_text()
    assert card.get_by_role("link").get_attribute("href") == "#sektion-provider"


def test_a_fake_provider_is_refused_on_a_bare_instance(bare_stack: Stack) -> None:
    """The create names the switch; nothing lands behind the refusal."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))

    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post("/api/settings/providers", json={"name": "Lokal", "kind": "fake"})
    assert response.status_code == 422
    assert "NARRE_ALLOW_FAKE" in response.text

    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        assert client.get("/api/settings/providers").json() == []
