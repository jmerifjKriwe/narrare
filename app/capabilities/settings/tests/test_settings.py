"""The chosen language is user data: it is written once and read from anywhere.

A browser store would pass a single-browser test and lose the choice on the next
device, on a cleared cache, or on a second window. The row is the record; the
browser only decides when nobody chose. The profile's answers (W4) ride the
same row: the author name and the atelier's daily goal are the user's, a
carried ``null`` clears them back to the email label and no goal, and an
absent field keeps the stored answer — the language switchers carry the
locale alone, and their body stays the contract it always was. The atelier's
four wizard defaults (#905) ride the same row under the same rule: absent
keeps, a carried ``null`` clears. The AI switch (PR 3a) rides the row too,
but it is a boolean: absent keeps, carried ``true`` or ``false`` sets, and a
carried ``null`` is refused — a switch has no third state to clear into.
"""

from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.api.main import app
from app.capabilities.settings import settings_schemas
from app.capabilities.settings.schemas import SettingsUpdate
from app.capabilities.settings.service import SettingsService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import (
    AI_ROLES,
    AUTHOR_TYPOLOGIES,
    DRAMATIC_FORM_MAX_LENGTH,
    User,
)
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(30)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

# The unset row every read of an installed instance answers: no choice, no
# label, no goal, no email, no atelier answer — the browser, the email, the
# neutral and the new-book dialog decide from there. The update interval is
# never unset once installed: seven is the product default. An uninstalled
# instance answers ``None`` for it too (FRESH).
UNSET = {
    "locale": None,
    "theme": None,
    "author_name": None,
    "daily_goal_words": None,
    "update_check_interval_days": 7,
    "email": None,
    "author_typology": None,
    "dramatic_form": None,
    "ai_role": None,
    "canon_strictness": None,
    "ai_disabled": False,
}
FRESH = UNSET | {"update_check_interval_days": None, "ai_disabled": None}

# One of each atelier answer (the wizard's own values), written and cleared
# together by the tests below.
ATELIER = {
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _forget_the_user() -> None:
    async with Session() as session:
        await session.execute(delete(User))
        await session.commit()


async def test_a_user_who_never_chose_follows_the_browser() -> None:
    async with _client() as client:
        response = await client.get("/api/settings")

    assert response.status_code == 200
    assert response.json() == UNSET


async def test_a_chosen_locale_is_stored_on_the_user_row() -> None:
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": "de"})
        assert written.status_code == 200
        assert written.json() == UNSET | {"locale": "de"}
        assert (await client.get("/api/settings")).json() == UNSET | {"locale": "de"}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale == "de"


async def test_a_long_registered_locale_is_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    """A registry code wider than eight characters is stored like any other.

    The membership check is untouched — only the width moved — so the catalog
    is patched to carry the long code the column must now hold.
    """
    monkeypatch.setattr(settings_schemas, "LOCALES", ("de", "en", "fr", "zh-Hans-CN"))
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": "zh-Hans-CN"})
        assert written.status_code == 200
        assert written.json()["locale"] == "zh-Hans-CN"
        assert (await client.get("/api/settings")).json()["locale"] == "zh-Hans-CN"

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale == "zh-Hans-CN"


async def test_a_locale_of_exactly_the_column_width_is_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exactly 64 characters is inside the width; only 65 refuses.

    The catalog is patched to carry the code so only the field's width is
    asked. The mutation probe (``max_length=63``) shows this test catches a
    ceiling that became exclusive.
    """
    tag = f"de-{'-'.join(['abcdefgh'] * 6)}-abcdefg"
    assert len(tag) == 64
    monkeypatch.setattr(settings_schemas, "LOCALES", ("de", "en", "fr", tag))
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": tag})
        assert written.status_code == 200
        assert written.json()["locale"] == tag
        assert (await client.get("/api/settings")).json()["locale"] == tag

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale == tag


async def test_an_over_long_locale_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A locale wider than the column is a 422; the stored choice is unchanged.

    The catalog is patched to carry the over-long code, so only the field's
    width can refuse it — the membership check stays out of the way.
    """
    over_long = f"de-{'-'.join(['abcdefgh'] * 7)}"
    assert len(over_long) == 65
    monkeypatch.setattr(settings_schemas, "LOCALES", ("de", "en", "fr", over_long))
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "de"})
        refused = await client.patch("/api/settings", json={"locale": over_long})
        assert refused.status_code == 422
        assert any(entry["loc"] == ["body", "locale"] for entry in refused.json()["detail"])
        assert (await client.get("/api/settings")).json()["locale"] == "de"


async def test_an_unknown_locale_is_refused_and_changes_nothing() -> None:
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "de"})
        refused = await client.patch("/api/settings", json={"locale": "tlh"})
        assert refused.status_code == 422
        assert (await client.get("/api/settings")).json() == UNSET | {"locale": "de"}


async def test_a_flag_only_patch_keeps_the_stored_locale() -> None:
    """A body carrying the AI flag alone leaves the language standing.

    The cross-tab race (#1221): another tab's language write must not be
    reverted by this tab's switch, so the switch carries no locale at all —
    an absent field keeps the stored answer. A stored browser-follow answer
    stays ``None`` too: a flag-only patch never resurrects a choice.
    """
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "de"})
        switched = await client.patch("/api/settings", json={"ai_disabled": True})
        assert switched.status_code == 200
        assert switched.json()["locale"] == "de"
        assert switched.json()["ai_disabled"] is True
        assert (await client.get("/api/settings")).json() == UNSET | {
            "locale": "de",
            "ai_disabled": True,
        }

        await client.patch("/api/settings", json={"locale": None})
        kept = await client.patch("/api/settings", json={"ai_disabled": False})
        assert kept.status_code == 200
        assert kept.json()["locale"] is None
        assert kept.json()["ai_disabled"] is False

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale is None
        assert user.ai_disabled is False


async def test_a_carried_null_locale_and_the_flag_apply_together() -> None:
    """Both ``model_fields_set`` paths fire in one write: the carried null
    hands the language back to the browser while the flag lands."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "de"})
        written = await client.patch("/api/settings", json={"locale": None, "ai_disabled": True})
        assert written.status_code == 200
        assert written.json()["locale"] is None
        assert written.json()["ai_disabled"] is True
        assert (await client.get("/api/settings")).json() == UNSET | {"ai_disabled": True}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale is None
        assert user.ai_disabled is True


async def test_an_empty_patch_is_refused() -> None:
    # {} must not mean "clear" or a silent no-op: a broken client would
    # otherwise reset the choice or claim a write it never asked for.
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "fr"})
        refused = await client.patch("/api/settings", json={})
        assert refused.status_code == 422
        assert (await client.get("/api/settings")).json() == UNSET | {"locale": "fr"}


async def test_null_returns_the_choice_to_the_browser() -> None:
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": "fr"})
        cleared = await client.patch("/api/settings", json={"locale": None})

        assert cleared.status_code == 200
        assert cleared.json() == UNSET
        assert (await client.get("/api/settings")).json() == UNSET

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.locale is None


async def test_the_author_name_round_trips_through_the_user_row() -> None:
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "J. Autorin"}
        )
        assert written.status_code == 200
        assert written.json() == UNSET | {"author_name": "J. Autorin"}
        assert (await client.get("/api/settings")).json() == UNSET | {"author_name": "J. Autorin"}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.author_name == "J. Autorin"


async def test_the_read_carries_the_email_the_user_block_falls_back_to() -> None:
    """The chrome's user block (W4 D9/D22): author_name first, the row's
    email label when no name is stored. The read exposes the email; the
    preference write does not carry it — the email is the row's own, not a
    preference, and a locale-only body leaves it untouched."""
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.email = "h.calder@station7.de"
        await session.commit()

    async with _client() as client:
        assert (await client.get("/api/settings")).json()["email"] == "h.calder@station7.de"
        written = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "H. Calder"}
        )
        assert written.status_code == 200
        assert written.json()["email"] == "h.calder@station7.de"
        assert (await client.get("/api/settings")).json()["email"] == "h.calder@station7.de"


async def test_the_author_name_is_trimmed_and_whitespace_clears() -> None:
    async with _client() as client:
        trimmed = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "  J. Autorin  "}
        )
        assert trimmed.status_code == 200
        assert trimmed.json()["author_name"] == "J. Autorin"

        # Whitespace-only is the honest unset: the email label answers again.
        cleared = await client.patch("/api/settings", json={"locale": None, "author_name": "   "})
        assert cleared.status_code == 200
        assert cleared.json()["author_name"] is None

        await client.patch("/api/settings", json={"locale": None, "author_name": "J. Autorin"})
        nulled = await client.patch("/api/settings", json={"locale": None, "author_name": None})
        assert nulled.status_code == 200
        assert nulled.json()["author_name"] is None

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.author_name is None


async def test_an_over_long_author_name_is_refused_and_changes_nothing() -> None:
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None, "author_name": "J. Autorin"})
        refused = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "x" * 201}
        )
        assert refused.status_code == 422
        assert any(entry["loc"] == ["body", "author_name"] for entry in refused.json()["detail"])
        assert (await client.get("/api/settings")).json() == UNSET | {"author_name": "J. Autorin"}


async def test_the_longest_author_name_the_column_holds_is_accepted() -> None:
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "x" * 200}
        )
        assert written.status_code == 200
        assert written.json()["author_name"] == "x" * 200


async def test_the_daily_goal_round_trips_and_null_clears() -> None:
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "daily_goal_words": 500}
        )
        assert written.status_code == 200
        assert written.json() == UNSET | {"daily_goal_words": 500}
        assert (await client.get("/api/settings")).json() == UNSET | {"daily_goal_words": 500}

        cleared = await client.patch(
            "/api/settings", json={"locale": None, "daily_goal_words": None}
        )
        assert cleared.status_code == 200
        assert cleared.json()["daily_goal_words"] is None

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.daily_goal_words is None


@pytest.mark.parametrize("value", [0, -1, 2_147_483_648])
async def test_a_daily_goal_outside_the_column_is_refused(value: int) -> None:
    """A goal counts from one, and the ceiling is the Integer column's own:
    a 422 at the gate, never an int32 overflow at the write."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None, "daily_goal_words": 500})
        refused = await client.patch(
            "/api/settings", json={"locale": None, "daily_goal_words": value}
        )
        assert refused.status_code == 422
        assert any(
            entry["loc"] == ["body", "daily_goal_words"] for entry in refused.json()["detail"]
        )
        assert (await client.get("/api/settings")).json() == UNSET | {"daily_goal_words": 500}


async def test_the_largest_daily_goal_the_column_holds_is_accepted() -> None:
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "daily_goal_words": 2_147_483_647}
        )
        assert written.status_code == 200
        assert written.json()["daily_goal_words"] == 2_147_483_647


async def test_the_update_check_interval_round_trips_and_null_resets_to_seven() -> None:
    """The interval joins the preference write (design 2026-11-24): it is the
    user's answer on the same row, and a carried null hands it back to the
    product default of seven days."""
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "update_check_interval_days": 3}
        )
        assert written.status_code == 200
        assert written.json() == UNSET | {"update_check_interval_days": 3}
        assert (await client.get("/api/settings")).json() == UNSET | {
            "update_check_interval_days": 3
        }

        reset = await client.patch(
            "/api/settings", json={"locale": None, "update_check_interval_days": None}
        )
        assert reset.status_code == 200
        assert reset.json()["update_check_interval_days"] == 7

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.update_check_interval_days == 7


@pytest.mark.parametrize("value", [0, 366])
async def test_an_update_check_interval_outside_the_bounds_is_refused(value: int) -> None:
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None, "update_check_interval_days": 3})
        refused = await client.patch(
            "/api/settings", json={"locale": None, "update_check_interval_days": value}
        )
        assert refused.status_code == 422
        assert any(
            entry["loc"] == ["body", "update_check_interval_days"]
            for entry in refused.json()["detail"]
        )
        assert (await client.get("/api/settings")).json()["update_check_interval_days"] == 3


async def test_an_absent_update_check_interval_keeps_the_stored_answer() -> None:
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None, "update_check_interval_days": 3})
        switched = await client.patch("/api/settings", json={"locale": "de"})
        assert switched.status_code == 200
        assert switched.json()["update_check_interval_days"] == 3


async def test_the_ai_switch_round_trips_and_a_carried_null_is_refused() -> None:
    """The AI switch (PR 3a) is the row's boolean: carried ``true`` or
    ``false`` sets it, an absent field keeps the stored answer, and a carried
    ``null`` is the schema's refusal — a switch has no third state to clear
    into, and a refusal changes nothing."""
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": None, "ai_disabled": True})
        assert written.status_code == 200
        assert written.json() == UNSET | {"ai_disabled": True}
        assert (await client.get("/api/settings")).json() == UNSET | {"ai_disabled": True}

        kept = await client.patch("/api/settings", json={"locale": None})
        assert kept.status_code == 200
        assert kept.json()["ai_disabled"] is True

        refused = await client.patch("/api/settings", json={"locale": None, "ai_disabled": None})
        assert refused.status_code == 422
        assert any(entry["loc"] == ["body", "ai_disabled"] for entry in refused.json()["detail"])
        assert (await client.get("/api/settings")).json() == UNSET | {"ai_disabled": True}

        off = await client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        assert off.status_code == 200
        assert off.json() == UNSET


async def test_the_read_carries_an_unanswered_atelier_as_null() -> None:
    """An unanswered atelier does not lie: the four fields read ``None``, the
    honest unset the new-book dialog falls back to its own neutral from."""
    async with _client() as client:
        read = await client.get("/api/settings")
        assert read.status_code == 200
        assert {field: read.json()[field] for field in ATELIER} == dict.fromkeys(ATELIER)


async def test_the_atelier_answers_round_trip_through_the_user_row() -> None:
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": None} | ATELIER)
        assert written.status_code == 200
        assert written.json() == UNSET | ATELIER
        assert (await client.get("/api/settings")).json() == UNSET | ATELIER

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert (
            user.author_typology,
            user.dramatic_form,
            user.ai_role,
            user.canon_strictness,
        ) == ("plantser", "three-act", "lektor", 3)


@pytest.mark.parametrize("field", list(ATELIER))
async def test_a_carried_null_clears_one_atelier_answer(field: str) -> None:
    """Null ≠ absent on the atelier fields: the carried null is the honest
    unset, the other three answers stay."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None} | ATELIER)
        cleared = await client.patch("/api/settings", json={"locale": None, field: None})
        assert cleared.status_code == 200
        assert cleared.json() == UNSET | ATELIER | {field: None}
        assert (await client.get("/api/settings")).json() == UNSET | ATELIER | {field: None}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert getattr(user, field) is None


@pytest.mark.parametrize("field", list(ATELIER))
async def test_an_absent_atelier_field_keeps_the_stored_answer(field: str) -> None:
    """The language switchers' locale-only body keeps every atelier answer."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None} | ATELIER)
        switched = await client.patch("/api/settings", json={"locale": "de"})
        assert switched.status_code == 200
        assert switched.json() == UNSET | ATELIER | {"locale": "de"}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert getattr(user, field) == ATELIER[field]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("author_typology", "bogus"),
        ("author_typology", "Plotter"),
        ("dramatic_form", "x" * (DRAMATIC_FORM_MAX_LENGTH + 1)),
        ("ai_role", "bogus"),
        ("canon_strictness", 0),
        ("canon_strictness", 6),
    ],
)
async def test_an_atelier_answer_outside_the_kernel_vocabulary_is_refused(
    field: str, value: object
) -> None:
    """A typo is a 422 naming the field, never a stored non-answer; the
    stored answers are unchanged."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None} | ATELIER)
        refused = await client.patch("/api/settings", json={"locale": None, field: value})
        assert refused.status_code == 422
        assert any(entry["loc"] == ["body", field] for entry in refused.json()["detail"])
        assert (await client.get("/api/settings")).json() == UNSET | ATELIER


@pytest.mark.parametrize(
    ("field", "value"),
    [("author_typology", value) for value in AUTHOR_TYPOLOGIES]
    + [("ai_role", value) for value in AI_ROLES],
)
async def test_every_value_the_kernel_names_is_accepted(field: str, value: str) -> None:
    async with _client() as client:
        written = await client.patch("/api/settings", json={"locale": None, field: value})
        assert written.status_code == 200
        assert written.json()[field] == value


async def test_the_dramatic_form_and_canon_bounds_are_inclusive() -> None:
    async with _client() as client:
        written = await client.patch(
            "/api/settings",
            json={
                "locale": None,
                "dramatic_form": "x" * DRAMATIC_FORM_MAX_LENGTH,
                "canon_strictness": 1,
            },
        )
        assert written.status_code == 200
        assert written.json()["dramatic_form"] == "x" * DRAMATIC_FORM_MAX_LENGTH
        assert written.json()["canon_strictness"] == 1

        written = await client.patch("/api/settings", json={"locale": None, "canon_strictness": 5})
        assert written.status_code == 200
        assert written.json()["canon_strictness"] == 5


@pytest.mark.parametrize("blank", ["", "   "])
async def test_a_blank_dramatic_form_clears_to_the_honest_unset(blank: str) -> None:
    """The column keeps dramatic_form a free string, so a blank body must not
    store a phantom form: empty and whitespace-only fold to the carried null."""
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None} | ATELIER)
        cleared = await client.patch("/api/settings", json={"locale": None, "dramatic_form": blank})
        assert cleared.status_code == 200
        assert cleared.json()["dramatic_form"] is None
        assert (await client.get("/api/settings")).json()["dramatic_form"] is None

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.dramatic_form is None


async def test_an_atelier_only_save_keeps_the_profile_answers() -> None:
    """The two scopes share one row but not one write: a body carrying only
    the atelier's four answers leaves the author name and the goal standing."""
    profile = {"author_name": "J. Autorin", "daily_goal_words": 500}
    async with _client() as client:
        await client.patch("/api/settings", json={"locale": None} | profile)
        written = await client.patch("/api/settings", json={"locale": None} | ATELIER)
        assert written.status_code == 200
        assert written.json() == UNSET | profile | ATELIER
        assert (await client.get("/api/settings")).json() == UNSET | profile | ATELIER

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert (user.author_name, user.daily_goal_words) == ("J. Autorin", 500)
        assert (
            user.author_typology,
            user.dramatic_form,
            user.ai_role,
            user.canon_strictness,
        ) == ("plantser", "three-act", "lektor", 3)


@pytest.mark.parametrize("field", ["author_name", "daily_goal_words"])
async def test_an_absent_profile_field_keeps_the_stored_answer(field: str) -> None:
    """Absent ≠ null on the profile fields: a body that does not carry one
    keeps it — the language switchers' locale-only body is the live proof —
    while a carried null clears it (the tests above)."""
    answers = {"locale": None, "author_name": "J. Autorin", "daily_goal_words": 500}
    async with _client() as client:
        await client.patch("/api/settings", json=answers)
        # The switchers' own body: the locale alone, no profile field.
        switched = await client.patch("/api/settings", json={"locale": "de"})
        assert switched.status_code == 200
        assert switched.json() == UNSET | answers | {"locale": "de"}
        assert (await client.get("/api/settings")).json() == UNSET | answers | {"locale": "de"}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert getattr(user, field) == answers[field]


async def test_the_preference_patch_leaves_the_theme_alone() -> None:
    """The theme keeps its own door: the preference row's write carries the
    fields it owns and reads the theme back untouched."""
    async with _client() as client:
        await client.patch("/api/settings/theme", json={"theme": "dark"})
        written = await client.patch(
            "/api/settings", json={"locale": "de", "author_name": "J. Autorin"}
        )
        assert written.status_code == 200
        assert written.json() == UNSET | {
            "locale": "de",
            "theme": "dark",
            "author_name": "J. Autorin",
        }


async def test_reading_a_fresh_instance_creates_nothing() -> None:
    # The request path writes nothing but the request's own transaction (D14):
    # opening the app must not be what installs it.
    await _forget_the_user()

    async with _client() as client:
        assert (await client.get("/api/settings")).json() == FRESH

    async with Session() as session:
        assert await session.get(User, LOCAL_USER_ID) is None


async def test_choosing_preferences_before_setup_is_refused() -> None:
    await _forget_the_user()

    async with _client() as client:
        response = await client.patch(
            "/api/settings",
            json={"locale": "de", "author_name": "J. Autorin", "daily_goal_words": 500},
        )

    assert response.status_code == 409


async def test_the_settings_write_touches_only_its_own_user_row() -> None:
    """Rule 4 at the service seam: the service writes the row of the user it
    was built for — another user's answers are neither read nor overwritten."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        theirs = SettingsService(session, OTHER_USER)
        await theirs.write(
            SettingsUpdate(
                locale="fr",
                author_name="Eux Autre",
                daily_goal_words=300,
                author_typology="plotter",
            )
        )

    async with _client() as client:
        written = await client.patch(
            "/api/settings",
            json={
                "locale": "de",
                "author_name": "J. Autorin",
                "daily_goal_words": 500,
                "author_typology": "plantser",
            },
        )
        assert written.status_code == 200
        # The local read answers the local row alone.
        assert (await client.get("/api/settings")).json() == UNSET | {
            "locale": "de",
            "author_name": "J. Autorin",
            "daily_goal_words": 500,
            "author_typology": "plantser",
        }

    async with Session() as session:
        other = await session.get(User, OTHER_USER)
        assert other is not None
        assert (other.locale, other.author_name, other.daily_goal_words) == (
            "fr",
            "Eux Autre",
            300,
        )
        assert other.author_typology == "plotter"
        local = await session.get(User, LOCAL_USER_ID)
        assert local is not None
        assert (local.locale, local.author_name, local.daily_goal_words) == (
            "de",
            "J. Autorin",
            500,
        )
        assert local.author_typology == "plantser"
        # The read is scoped the same way: the other user's row, not the local one.
        read = await SettingsService(session, OTHER_USER).read()
        assert read is not None
        assert read.author_name == "Eux Autre"


async def test_a_user_who_never_chose_a_theme_follows_the_system() -> None:
    async with _client() as client:
        assert (await client.get("/api/settings")).json() == UNSET


async def test_a_chosen_theme_is_stored_on_the_user_row() -> None:
    from app.capabilities.settings.e2e import helpers
    from app.kernel.testing import fixtures

    assert helpers.set_theme is fixtures.set_theme
    async with _client() as client:
        written = await client.patch("/api/settings/theme", json={"theme": "dark"})
        assert written.status_code == 200
        assert written.json() == {"theme": "dark"}
        assert (await client.get("/api/settings")).json() == UNSET | {"theme": "dark"}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.theme == "dark"


async def test_an_unknown_theme_is_refused_and_changes_nothing() -> None:
    async with _client() as client:
        await client.patch("/api/settings/theme", json={"theme": "dark"})
        refused = await client.patch("/api/settings/theme", json={"theme": "sepia"})
        assert refused.status_code == 422
        assert (await client.get("/api/settings")).json()["theme"] == "dark"


async def test_an_omitted_theme_is_refused() -> None:
    # {} must not mean "clear": a broken client would silently reset the choice.
    async with _client() as client:
        await client.patch("/api/settings/theme", json={"theme": "dark"})
        refused = await client.patch("/api/settings/theme", json={})
        assert refused.status_code == 422
        assert (await client.get("/api/settings")).json()["theme"] == "dark"


async def test_null_returns_the_theme_to_the_system() -> None:
    async with _client() as client:
        await client.patch("/api/settings/theme", json={"theme": "light"})
        cleared = await client.patch("/api/settings/theme", json={"theme": None})
        assert cleared.status_code == 200
        assert cleared.json() == {"theme": None}

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.theme is None


async def test_a_theme_write_before_setup_is_refused() -> None:
    await _forget_the_user()
    async with _client() as client:
        refused = await client.patch("/api/settings/theme", json={"theme": "dark"})
        assert refused.status_code == 409
        assert (await client.get("/api/settings")).json() == FRESH


async def test_a_null_flag_that_slipped_past_the_schema_is_refused() -> None:
    """The schema refuses a carried ``null`` for the switch at the door. A model
    built without validation can still carry one; the write then refuses by
    name and leaves the switch standing — a null is never stored."""
    await seed_user(LOCAL_USER_ID)
    carried = SettingsUpdate.model_construct(ai_disabled=None)
    async with Session() as session:
        before = await session.get(User, LOCAL_USER_ID)
        assert before is not None
        flag = before.ai_disabled
        with pytest.raises(RuntimeError, match="ai_disabled came as null"):
            await SettingsService(session, LOCAL_USER_ID).write(carried)
    async with Session() as session:
        after = await session.get(User, LOCAL_USER_ID)
        assert after is not None
        assert after.ai_disabled == flag
