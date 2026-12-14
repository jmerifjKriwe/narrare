"""The provider's model discovery on the real stack: the register form's door.

The settings seam's E2E leg: a provider whose base URL points at the chat
stand-in (a real HTTP server in the test process — the stack's API process
reaches it on the loopback, the same way the update check reaches its release
stand-in), the AI-Regeln page in a real browser, and the register form's
„Vom Provider abrufen" click. The discovery then runs for real: browser to
the served API, the API through the kernel adapter to the stand-in's socket,
and the stand-in's model ids land in the form's datalist. The stand-in's
own record pins the wire side — exactly one list request, the credential on
its own origin.
"""

from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.settings.e2e.helpers import api_client, goto_ai_rules
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.texts import t
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

KEY = "sk-e2e-model-list"
REGISTER = t("settings.ai.models.register")
DISCOVER = t("settings.ai.models.discover")
DISCOVER_NOTE = t("settings.ai.models.discoverNote")


def _create_provider_at(base_url: str, name: str = "Listen-Quelle") -> str:
    """One provider endpoint pointed at the stand-in, through the create door.

    The suite's helpers seed through the same HTTP surface the browser uses;
    this door only differs in the base URL the row names.
    """
    payload: dict[str, Any] = {
        "name": name,
        "kind": "openai-chat",
        "base_url": base_url,
        "api_key": KEY,
    }
    with api_client() as client:
        response = client.post("/api/settings/providers", json=payload)
    assert response.status_code == 201, response.text
    provider: dict[str, Any] = response.json()
    return str(provider["id"])


def test_the_register_form_lists_the_standins_model_ids(page: Page, installed: Stack) -> None:
    """Fetch-models in the register form offers the stand-in's ids.

    The form's provider select rests on the shown first row — the one
    provider this test seeds — so the click asks exactly that endpoint. The
    answer is the sorted, deduplicated id list in the datalist beside the
    model field, with the note that says the ids came from the endpoint.
    """
    with chat_vendor() as vendor:
        _create_provider_at(vendor.base_url)
        goto_ai_rules(page)

        page.get_by_role("button", name=REGISTER).click()
        page.get_by_role("button", name=DISCOVER).click()

        expect(page.get_by_text(DISCOVER_NOTE)).to_be_visible()
        options = page.locator("#ai-rules-model-ids option")
        expect(options).to_have_count(2)
        values = options.evaluate_all("elements => elements.map(e => e.value)")
        assert values == ["vendor-max", "vendor-mini"]
        assert_accessible(page)

    # The wire side: the real API process asked the stand-in exactly once,
    # on the conventional path, with the credential riding its own origin.
    [request] = vendor.received
    assert request["path"] == "/v1/models"
    assert request["headers"]["authorization"] == f"Bearer {KEY}"
