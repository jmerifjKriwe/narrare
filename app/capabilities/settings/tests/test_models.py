"""The model surface: CRUD, the provider gate, defaults, assignments, the probe.

A model belongs to a provider of the same user, and that is what these tests
pin first: a ``provider_id`` that is nobody's or another user's is refused
with the field — never silently linked. What follows from the provider
carrying the key: the model's reads carry no key material at all, the
connection test authenticates with the provider's key and audits under
``settings.test`` naming the model, and a key its tier can no longer produce
fails the test by naming the provider. The default guard, the cascade, the
window gate and the assignments round out the surface.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select, text
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

import app.kernel.llm.catalog as catalog
from app.api.main import app
from app.capabilities.settings.models_service import (
    DefaultProfileRaceError,
    ModelService,
)
from app.capabilities.settings.schemas import ModelCreate, ModelUpdate
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.audit import record_call
from app.kernel.llm.catalog import ModelInfo
from app.kernel.llm.models import ERROR, ProviderProfile
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.timeout(30)

SECRET = "sk-test-secret"

OTHER = uuid4()


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: every test stores keys as ciphertext, never a keychain."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture
def make_client() -> Callable[[], AsyncClient]:
    """A client factory over the real application, the one home of the transport.

    The race tests need two requests that do not share one connection, so
    they build their own clients here instead of inlining the construction —
    a transport change has exactly one place to land.
    """

    def make() -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")

    return make


@pytest.fixture
async def client(make_client: Callable[[], AsyncClient]) -> AsyncIterator[AsyncClient]:
    """An HTTP client that drives the real application through ASGI."""
    async with make_client() as client:
        yield client


async def test_models_live_at_their_own_path(client: AsyncClient) -> None:
    """The model resource is named for what it holds; the old path is gone."""
    assert (await client.get("/api/settings/models")).status_code == 200
    assert (await client.get("/api/settings/profiles")).status_code == 404


async def _create_provider(
    client: AsyncClient, name: str = "Vendor", **overrides: object
) -> dict[str, object]:
    """Create one local openai-chat provider through the API, requiring the 201."""
    payload: dict[str, object] = {
        "name": name,
        "kind": "openai-chat",
        "base_url": "http://127.0.0.1:9/v1",
        "api_key": SECRET,
    }
    payload.update(overrides)
    response = await client.post("/api/settings/providers", json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _create(
    client: AsyncClient,
    provider_id: str,
    name: str = "Lokal",
    **overrides: object,
) -> dict[str, object]:
    """Create one model under a provider through the API, requiring the 201."""
    payload: dict[str, object] = {
        "name": name,
        "provider_id": provider_id,
        "model": "vendor-mini",
    }
    payload.update(overrides)
    response = await client.post("/api/settings/models", json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _stored(model_id: UUID, *columns: str) -> tuple[object, ...]:
    """The model's stored columns, fresh from the table."""
    async with Session() as session:
        profile = await session.get(ProviderProfile, model_id)
    assert profile is not None
    return tuple(getattr(profile, column) for column in columns)


async def test_a_model_names_a_provider_of_the_same_user(client: AsyncClient) -> None:
    """A provider_id nobody carries is refused with the field, never linked."""
    nobody = await client.post(
        "/api/settings/models",
        json={
            "name": "Ohne Anbieter",
            "provider_id": "00000000-0000-0000-0000-000000000099",
            "model": "vendor-mini",
        },
    )
    assert nobody.status_code == 422
    assert "provider_id" in nobody.text

    empty_model = await client.post(
        "/api/settings/models",
        json={"name": "Ohne Modell", "provider_id": str(uuid4()), "model": ""},
    )
    assert empty_model.status_code == 422
    assert "model" in empty_model.text

    # Nothing unusable was stored.
    assert (await client.get("/api/settings/models")).json() == []


async def test_a_model_cannot_point_at_another_users_provider(client: AsyncClient) -> None:
    """The gate is user-scoped: the FK alone would not refuse a cross-user pointer."""
    await seed_user(OTHER)
    async with Session() as session:
        theirs = await ProviderRepository(session, OTHER).create(
            name="Their vendor", kind="openai-chat", base_url="http://127.0.0.1:9/v1"
        )
        await session.commit()

    response = await client.post(
        "/api/settings/models",
        json={"name": "Fremd", "provider_id": str(theirs.id), "model": "vendor-mini"},
    )
    assert response.status_code == 422
    assert "provider_id" in response.text
    assert (await client.get("/api/settings/models")).json() == []

    # The same id is invisible on the provider surface too: another
    # user's provider is neither listed nor reachable here.
    listed = (await client.get("/api/settings/providers")).json()
    assert all(provider["id"] != str(theirs.id) for provider in listed)


async def test_a_model_read_carries_no_key_at_all(client: AsyncClient) -> None:
    """The key and its mask live on the provider; no model read shows either."""
    provider = await _create_provider(client)
    created = await _create(client, str(provider["id"]))
    assert created["provider_id"] == provider["id"]
    assert created["provider_name"] == "Vendor"
    assert "api_key" not in created
    assert "api_key_mask" not in created
    assert "kind" not in created

    listed = (await client.get("/api/settings/models")).json()
    assert listed[0]["provider_name"] == "Vendor"
    assert "api_key" not in listed[0]
    assert "api_key_mask" not in listed[0]

    renamed = await client.patch(f"/api/settings/models/{created['id']}", json={"name": "Renamed"})
    assert renamed.status_code == 200
    assert "api_key" not in renamed.json()


async def test_the_first_model_is_the_default_and_the_second_is_not(client: AsyncClient) -> None:
    """Only the first model becomes the default automatically."""
    provider = await _create_provider(client)
    first = await _create(client, str(provider["id"]), "First")
    assert first["is_default"] is True
    second = await _create(client, str(provider["id"]), "Second")
    assert second["is_default"] is False


async def test_a_patch_cannot_clear_the_name_the_provider_or_the_model(client: AsyncClient) -> None:
    """A present null on the identity fields is refused with the field, not a 500."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]), "Bleibt")

    for field in ("name", "provider_id", "model"):
        response = await client.patch(f"/api/settings/models/{model['id']}", json={field: None})
        assert response.status_code == 422, (field, response.text)
        assert field in response.text

    listed = (await client.get("/api/settings/models")).json()[0]
    assert listed["name"] == "Bleibt"
    assert listed["model"] == "vendor-mini"


async def test_setting_a_new_default_flips_the_old_one(client: AsyncClient) -> None:
    """Patching ``is_default: true`` unsets the old default in the same transaction."""
    provider = await _create_provider(client)
    first = await _create(client, str(provider["id"]), "First")
    second = await _create(client, str(provider["id"]), "Second")
    response = await client.patch(f"/api/settings/models/{second['id']}", json={"is_default": True})
    assert response.status_code == 200
    assert response.json()["is_default"] is True

    listed = (await client.get("/api/settings/models")).json()
    by_default = {str(model["id"]): model["is_default"] for model in listed}
    assert by_default[str(first["id"])] is False
    assert by_default[str(second["id"])] is True


async def test_two_concurrent_creates_keep_one_default_and_a_named_loser(
    client: AsyncClient,
    make_client: Callable[[], AsyncClient],
) -> None:
    """Two first-models at once: one default survives, never a 500.

    Both requests can read an empty table and both raise their model to the
    default; the partial unique index then refuses the later insert and the
    service maps it to ``DefaultProfileRaceError`` — the router's 409, whose
    row is rolled back with its insert. When the transport serializes the two
    requests instead, the second reads the first's default and creates a
    non-default model: both 201. Either outcome is legal — two defaults are
    not. The frozen-window test below pins the 409 deterministically; this one
    must not insist on an interleaving it cannot force (it flaked at ~1 in 20
    under CI load before the split).
    """
    provider = await _create_provider(client)
    payload: dict[str, object] = {
        "name": "Race",
        "provider_id": provider["id"],
        "model": "vendor-mini",
    }
    # The race needs two requests that do not share one connection: two
    # clients of their own, from the module's one factory.
    async with make_client() as first, make_client() as second:
        responses = await asyncio.gather(
            first.post("/api/settings/models", json=payload),
            second.post("/api/settings/models", json=payload | {"name": "Race two"}),
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses in ([201, 201], [201, 409]), [response.text for response in responses]
    refused = [response for response in responses if response.status_code == 409]
    if refused:
        detail = refused[0].json()["detail"]
        assert detail["code"] == "default-profile"
        assert "default" in detail["detail"].lower()

    created = [response for response in responses if response.status_code == 201]
    async with Session() as session:
        rows = await session.scalar(text("SELECT count(*) FROM provider_profiles"))
        defaults = await session.scalar(
            text("SELECT count(*) FROM provider_profiles WHERE is_default")
        )
    assert defaults == 1
    assert rows == len(created)


async def test_a_stale_first_model_read_loses_the_create_as_a_named_race(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The create guard: a create that read an empty table before a sibling's
    commit collides on the partial index and is the named race, not a 500.

    Real ASGI requests serialize too narrowly to hit this window on demand, so
    the read is held: the left session keeps the empty list it read, the right
    session completes its create, then the left flush of ``is_default = true``
    meets the new holder. Its row is rolled back with the insert.
    """
    left_snapshot = asyncio.Event()
    sibling_done = asyncio.Event()
    left_sessions: list[AsyncSession] = []
    original_ordered = ProfileRepository.ordered

    async def held_ordered(self: ProfileRepository) -> Sequence[ProviderProfile]:
        if left_sessions and self.session is left_sessions[0]:
            left_snapshot.set()
            await sibling_done.wait()
            return ()
        await left_snapshot.wait()
        return await original_ordered(self)

    monkeypatch.setattr(ProfileRepository, "ordered", held_ordered)

    async with Session() as session:
        provider = await ProviderRepository(session, LOCAL_USER_ID).create(
            name="Vendor", kind="openai-chat", base_url="http://127.0.0.1:9/v1"
        )
        await session.commit()
    payload = ModelCreate(name="Race", provider_id=provider.id, model="vendor-mini")

    async with Session() as left, Session() as right:
        left_sessions.append(left)
        left_service = ModelService(left, LOCAL_USER_ID)
        right_service = ModelService(right, LOCAL_USER_ID)

        async def lose() -> None:
            with pytest.raises(DefaultProfileRaceError):
                await left_service.create(payload)

        async def win() -> None:
            await right_service.create(payload)
            sibling_done.set()

        await asyncio.gather(lose(), win())

    async with Session() as session:
        rows = await session.scalar(text("SELECT count(*) FROM provider_profiles"))
        defaults = await session.scalar(
            text("SELECT count(*) FROM provider_profiles WHERE is_default")
        )
    assert (rows, defaults) == (1, 1)


async def test_two_concurrent_default_swaps_keep_one_default_and_a_named_loser(
    client: AsyncClient,
    make_client: Callable[[], AsyncClient],
) -> None:
    """Two sessions swap the default at once: one default survives, never a 500.

    Both requests unset the old holder before raising their own model. Under
    READ COMMITTED the second unset can still act on the pre-swap row, so both
    flush ``is_default = true`` and the partial unique index refuses the later
    one; the service rolls that transaction back and raises the same
    ``DefaultProfileRaceError`` the create race maps, so the loser is a named
    409. When the transactions serialize instead, both are 200 and the later
    committer is the single holder. Either outcome is legal — two defaults are
    not. Through ASGI's transport the two requests here serialize, so this test
    pins the retry-success branch; the frozen-window test below pins the 409.
    """
    provider = await _create_provider(client)
    await _create(client, str(provider["id"]), "First")
    second = await _create(client, str(provider["id"]), "Second")
    third = await _create(client, str(provider["id"]), "Third")

    # The race needs two requests that do not share one connection: two
    # clients of their own, from the module's one factory.
    async with make_client() as left, make_client() as right:
        responses = await asyncio.gather(
            left.patch(f"/api/settings/models/{second['id']}", json={"is_default": True}),
            right.patch(f"/api/settings/models/{third['id']}", json={"is_default": True}),
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses in ([200, 200], [200, 409]), [response.text for response in responses]
    refused = [response for response in responses if response.status_code == 409]
    if refused:
        detail = refused[0].json()["detail"]
        assert detail["code"] == "default-profile"
        assert "default" in detail["detail"].lower()

    async with Session() as session:
        defaults = await session.scalar(
            text("SELECT count(*) FROM provider_profiles WHERE is_default")
        )
        holder = await session.scalar(text("SELECT name FROM provider_profiles WHERE is_default"))
    assert defaults == 1
    assert holder in ("Second", "Third")


async def test_a_stale_default_read_loses_the_swap_as_a_named_race(
    monkeypatch: pytest.MonkeyPatch, client: AsyncClient
) -> None:
    """The update guard: a swap that read the old holder before a sibling's
    commit collides on the partial index and is the named race, not a 500.

    The window is frozen at the read: the left session keeps the holder list
    it read, the right session completes its swap, then the left flush of
    ``is_default = true`` meets the new holder. Real ASGI requests serialize
    too narrowly to hit this window on demand, so the test holds the read.
    """
    provider = await _create_provider(client)
    await _create(client, str(provider["id"]), "First")
    second = await _create(client, str(provider["id"]), "Second")
    third = await _create(client, str(provider["id"]), "Third")

    left_snapshot = asyncio.Event()
    sibling_done = asyncio.Event()
    left_sessions: list[AsyncSession] = []
    original_ordered = ProfileRepository.ordered

    async def held_ordered(self: ProfileRepository) -> Sequence[ProviderProfile]:
        snapshot = await original_ordered(self)
        if left_sessions and self.session is left_sessions[0]:
            left_snapshot.set()
            await sibling_done.wait()
        else:
            await left_snapshot.wait()
        return snapshot

    monkeypatch.setattr(ProfileRepository, "ordered", held_ordered)

    async with Session() as left, Session() as right:
        left_sessions.append(left)
        left_service = ModelService(left, LOCAL_USER_ID)
        right_service = ModelService(right, LOCAL_USER_ID)

        async def lose() -> None:
            with pytest.raises(DefaultProfileRaceError):
                await left_service.update(UUID(str(second["id"])), ModelUpdate(is_default=True))

        async def win() -> None:
            await right_service.update(UUID(str(third["id"])), ModelUpdate(is_default=True))
            sibling_done.set()

        await asyncio.gather(lose(), win())

    async with Session() as session:
        defaults = await session.scalar(
            text("SELECT count(*) FROM provider_profiles WHERE is_default")
        )
        holder = await session.scalar(text("SELECT name FROM provider_profiles WHERE is_default"))
    assert (defaults, holder) == (1, "Third")


async def test_a_lost_swap_on_patch_is_a_named_409(
    monkeypatch: pytest.MonkeyPatch, client: AsyncClient
) -> None:
    """The update route maps the service's race to 409, never a bare 500."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))

    async def lost(
        self: ModelService, model_id: UUID, payload: ModelUpdate
    ) -> tuple[object, object]:
        raise DefaultProfileRaceError("another swap made its model the default first")

    monkeypatch.setattr(ModelService, "update", lost)
    response = await client.patch(f"/api/settings/models/{model['id']}", json={"is_default": True})

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "default-profile"
    assert "default" in detail["detail"]


async def test_set_default_flips_the_old_default_out_before_raising_the_new(
    client: AsyncClient,
) -> None:
    """The swap keeps a single default through both flushes, index in force."""
    provider = await _create_provider(client)
    await _create(client, str(provider["id"]), "First")
    second = await _create(client, str(provider["id"]), "Second")

    async with Session() as session:
        await ModelService(session, LOCAL_USER_ID).set_default(UUID(str(second["id"])))

    async with Session() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT name, is_default FROM provider_profiles ORDER BY is_default DESC, name"
                )
            )
        ).all()
    assert [(row.name, row.is_default) for row in rows] == [("Second", True), ("First", False)]
    defaults = sum(1 for row in rows if row.is_default)
    assert defaults == 1


async def test_a_model_cannot_be_patched_out_of_being_the_default(client: AsyncClient) -> None:
    """``is_default: false`` would leave the user without one; it is refused."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    response = await client.patch(f"/api/settings/models/{model['id']}", json={"is_default": False})
    assert response.status_code == 422
    assert "is_default" in response.text


async def test_the_default_model_cannot_be_deleted_and_the_error_names_the_way_out(
    client: AsyncClient,
) -> None:
    """The only-default model's DELETE is a 409 that says how to proceed."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    response = await client.delete(f"/api/settings/models/{model['id']}")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "default-profile"
    assert "second" in detail["detail"]
    listed = (await client.get("/api/settings/models")).json()
    assert [str(m["id"]) for m in listed] == [str(model["id"])]


async def test_deleting_a_model_cascades_its_assignments(client: AsyncClient) -> None:
    """A deleted non-default model takes its assignments with it."""
    provider = await _create_provider(client)
    await _create(client, str(provider["id"]), "Default")
    doomed = await _create(client, str(provider["id"]), "Doomed")
    assigned = await client.put(
        "/api/settings/assignments/chat.ask", json={"profile_id": doomed["id"]}
    )
    assert assigned.status_code == 200

    deleted = await client.delete(f"/api/settings/models/{doomed['id']}")
    assert deleted.status_code == 204

    assert (await client.get("/api/settings/assignments")).json() == []


async def test_moving_a_model_to_another_provider_stores_the_new_pointer(
    client: AsyncClient,
) -> None:
    """A provider move repoints the row; the provider owns every endpoint fact."""
    vendor = await _create_provider(client)
    geist = await client.post("/api/settings/providers", json={"name": "Geist", "kind": "fake"})
    assert geist.status_code == 201
    model = await _create(client, str(vendor["id"]))

    moved = await client.patch(
        f"/api/settings/models/{model['id']}",
        json={"provider_id": geist.json()["id"]},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["provider_name"] == "Geist"

    (stored_provider,) = await _stored(UUID(str(model["id"])), "provider_id")
    assert str(stored_provider) == geist.json()["id"]


async def test_a_patch_sets_every_column_the_schema_can_patch(client: AsyncClient) -> None:
    """Every column ``ModelUpdate`` can patch survives one full patch.

    The update's copy list is hand-written, so a column added to the schema
    and missed there is silently not patched — this exact class bit twice in
    one wave. The patch below names every schema field, so the first assert
    fails when a field joins the schema without joining this table — and the
    stored row at the end fails when it joins this table without joining the
    service's copy list.
    """
    first = await _create_provider(client, "Erster")
    second = await _create_provider(client, "Zweiter")
    holder = await _create(client, str(first["id"]), "Träger")  # the first model is the default
    model = await _create(client, str(first["id"]), "Vorher")
    patch = {
        "name": "Nachher",
        "provider_id": second["id"],
        "model": "vendor-max",
        "context_window": 8192,
        "max_output_tokens": 2048,
        "temperature": 1.5,
        "request_timeout": 120.0,
        "is_default": True,
    }
    assert set(patch) == set(ModelUpdate.model_fields)

    patched = await client.patch(f"/api/settings/models/{model['id']}", json=patch)
    assert patched.status_code == 200, patched.text

    # The stored row carries every patched column, fresh from the table.
    stored = dict(
        zip(sorted(patch), await _stored(UUID(str(model["id"])), *sorted(patch)), strict=True)
    )
    assert stored == {
        "context_window": 8192,
        "is_default": True,
        "max_output_tokens": 2048,
        "model": "vendor-max",
        "name": "Nachher",
        "provider_id": UUID(str(second["id"])),
        "request_timeout": 120.0,
        "temperature": 1.5,
    }
    # And the default moved with the flag: the old holder stands down.
    listed = (await client.get("/api/settings/models")).json()
    holder_row = next(entry for entry in listed if entry["id"] == holder["id"])
    assert holder_row["is_default"] is False


async def test_a_model_cannot_be_patched_onto_another_users_provider(
    client: AsyncClient,
) -> None:
    """The update path runs the same user-scoped gate the create does."""
    await seed_user(OTHER)
    async with Session() as session:
        theirs = await ProviderRepository(session, OTHER).create(
            name="Their vendor", kind="openai-chat", base_url="http://127.0.0.1:9/v1"
        )
        await session.commit()

    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))

    patched = await client.patch(
        f"/api/settings/models/{model['id']}",
        json={"provider_id": str(theirs.id)},
    )
    assert patched.status_code == 422
    assert "provider_id" in patched.text

    # The refusal stored nothing: the model still points at its own provider.
    listed = (await client.get("/api/settings/models")).json()
    assert [str(entry["provider_id"]) for entry in listed] == [str(provider["id"])]


async def test_a_model_whose_provider_is_not_the_users_is_skipped_by_the_list(
    client: AsyncClient,
) -> None:
    """A pointer the user's provider set cannot resolve is skipped, never a 500.

    Unreachable through the writers (the gate refuses a cross-user pointer),
    reachable by repair SQL: the FK has no user scope, so a stored row can
    name a provider that exists but is not the user's. The list skips the
    dangling row and stays readable — the single-row reads are the ones that
    refuse by name (the service's ``_paired``).
    """
    await seed_user(OTHER)
    async with Session() as session:
        theirs = await ProviderRepository(session, OTHER).create(
            name="Their vendor", kind="openai-chat", base_url="http://127.0.0.1:9/v1"
        )
        await session.commit()

    provider = await _create_provider(client)
    doomed = await _create(client, str(provider["id"]), "Dangling")
    async with Session() as session:
        await session.execute(
            text("UPDATE provider_profiles SET provider_id = :theirs WHERE id = :id"),
            {"theirs": str(theirs.id), "id": str(doomed["id"])},
        )
        await session.commit()

    listed = await client.get("/api/settings/models")
    assert listed.status_code == 200
    assert [entry["name"] for entry in listed.json()] == []


async def test_an_output_reservation_that_leaves_no_input_room_is_refused(
    client: AsyncClient,
) -> None:
    """``max_output_tokens`` must stay below ``context_window`` when both are set.

    Equality leaves a zero input budget and greater-than a negative one; the gate
    refuses both where the pair is known, so the allocator only ever sees ordered
    pairs (a catalog-merged degenerate pair is refused there, never clamped, D8).
    The gate runs on the answering kinds only: a fake never allocates, so its
    reversed pair is none of the gate's business — while the second answering
    kind (anthropic) is gated exactly like openai-chat.
    """
    provider = await _create_provider(client)
    fake = await client.post("/api/settings/providers", json={"name": "Geist", "kind": "fake"})
    anthropic = await client.post(
        "/api/settings/providers",
        json={
            "name": "Anthropic",
            "kind": "anthropic",
            "base_url": "https://api.anthropic.com/v1",
            "api_key": SECRET,
        },
    )
    assert anthropic.status_code == 201, anthropic.text
    reversed_on_fake = await client.post(
        "/api/settings/models",
        json={
            "name": "Umgekehrt",
            "provider_id": fake.json()["id"],
            "model": "fake",
            "context_window": 1000,
            "max_output_tokens": 2000,
        },
    )
    assert reversed_on_fake.status_code == 201, reversed_on_fake.text

    reversed_on_anthropic = await client.post(
        "/api/settings/models",
        json={
            "name": "Umgekehrt",
            "provider_id": anthropic.json()["id"],
            "model": "claude-sonnet-4-5",
            "context_window": 1000,
            "max_output_tokens": 2000,
        },
    )
    assert reversed_on_anthropic.status_code == 422
    assert "max_output_tokens" in reversed_on_anthropic.text

    equal = await client.post(
        "/api/settings/models",
        json={
            "name": "Grenze",
            "provider_id": provider["id"],
            "model": "vendor-mini",
            "context_window": 1000,
            "max_output_tokens": 1000,
        },
    )
    assert equal.status_code == 422
    assert "max_output_tokens" in equal.text

    greater = await client.post(
        "/api/settings/models",
        json={
            "name": "Über",
            "provider_id": provider["id"],
            "model": "vendor-mini",
            "context_window": 1000,
            "max_output_tokens": 2000,
        },
    )
    assert greater.status_code == 422
    assert "max_output_tokens" in greater.text

    ordered = await _create(
        client,
        str(provider["id"]),
        "Geordnet",
        context_window=1000,
        max_output_tokens=200,
    )
    assert ordered["context_window"] == 1000

    # Shrinking the window under the stored reservation is the same refusal.
    patched = await client.patch(
        f"/api/settings/models/{ordered['id']}", json={"context_window": 150}
    )
    assert patched.status_code == 422
    assert "max_output_tokens" in patched.text


async def test_the_connection_test_hits_the_provider_and_audits_settings_test(
    client: AsyncClient,
) -> None:
    """One cheap completion through the provider, one ``settings.test`` audit row.

    The request asks for the model's string and authenticates with the
    provider's key — the split the whole cut is about.
    """
    with chat_vendor() as vendor:
        provider = await _create_provider(client, base_url=vendor.base_url)
        model = await _create(client, str(provider["id"]))
        result = await client.post(f"/api/settings/models/{model['id']}/test")

    assert result.status_code == 200
    body = result.json()
    assert body["ok"] is True
    assert body["error"] is None
    assert body["latency_ms"] >= 0

    [request] = vendor.received
    assert request["path"] == "/v1/chat/completions"
    assert request["body"]["model"] == "vendor-mini"
    assert request["body"].get("max_tokens") == 4_096
    assert request["headers"]["authorization"] == f"Bearer {SECRET}"

    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT task_key, provider_kind, model, profile_id, status, cost_usd"
                    " FROM llm_calls"
                )
            )
        ).one()
    assert row.task_key == "settings.test"
    assert (row.provider_kind, row.model, row.status) == ("openai-chat", "vendor-mini", "ok")
    assert str(row.profile_id) == str(model["id"])
    assert row.cost_usd == 0.0  # the vendor is local: free, not unknown


async def test_a_failing_connection_test_reports_the_failure_and_audits_it(
    client: AsyncClient,
) -> None:
    """A vendor refusal is a failed test result, not a failed HTTP request."""
    with chat_vendor() as vendor:
        vendor.refuse_requests()
        provider = await _create_provider(client, base_url=vendor.base_url)
        model = await _create(client, str(provider["id"]))
        result = await client.post(f"/api/settings/models/{model['id']}/test")

    assert result.status_code == 200
    body = result.json()
    assert body["ok"] is False
    assert body["error"] is not None

    async with Session() as session:
        row = (await session.execute(text("SELECT status, error FROM llm_calls"))).one()
    assert row.status == "error"
    assert row.error is not None


async def test_a_model_whose_provider_key_is_lost_fails_the_test_by_name(
    client: AsyncClient,
) -> None:
    """Undecryptable ciphertext on the provider is a failed test naming it."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    async with Session() as session:
        await session.execute(
            text("UPDATE llm_providers SET api_key = 'gAAAAA-not-ciphertext' WHERE id = :id"),
            {"id": provider["id"]},
        )
        await session.commit()

    result = await client.post(f"/api/settings/models/{model['id']}/test")

    assert result.status_code == 200
    body = result.json()
    assert body["ok"] is False
    assert str(provider["id"]) in body["error"]


async def test_a_stored_fake_model_refuses_the_probe_without_the_switch(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy fake row the cascade skips must not report a green probe."""
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    provider = await client.post("/api/settings/providers", json={"name": "Alt", "kind": "fake"})
    assert provider.status_code == 201, provider.text
    model = await client.post(
        "/api/settings/models",
        json={"name": "Alt", "provider_id": provider.json()["id"], "model": "fake"},
    )
    assert model.status_code == 201, model.text

    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    result = await client.post(f"/api/settings/models/{model.json()['id']}/test")

    assert result.status_code == 200
    body = result.json()
    assert body["ok"] is False
    assert "NARRE_ALLOW_FAKE" in body["error"]

    async with Session() as session:
        calls = await session.scalar(text("SELECT count(*) FROM llm_calls"))
    assert calls == 0


async def test_assignments_accept_unknown_forward_compatible_task_keys(client: AsyncClient) -> None:
    """Any non-empty task key can be assigned and cleared, listed or not."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    assigned = await client.put(
        "/api/settings/assignments/brandnew.task", json={"profile_id": model["id"]}
    )
    assert assigned.status_code == 200
    assert assigned.json() == {
        "task_key": "brandnew.task",
        "profile_id": model["id"],
        "output_profile": "balanced",
        "output_profile_custom": None,
    }

    listed = (await client.get("/api/settings/assignments")).json()
    assert listed == [
        {
            "task_key": "brandnew.task",
            "profile_id": model["id"],
            "output_profile": "balanced",
            "output_profile_custom": None,
        }
    ]

    cleared = await client.put("/api/settings/assignments/brandnew.task", json={"profile_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["profile_id"] is None
    assert (await client.get("/api/settings/assignments")).json() == []


async def test_an_assignment_stores_the_output_profile_it_names(client: AsyncClient) -> None:
    """The profile rides the PUT and every later read of the assignment."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    put = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": "long_texts"},
    )
    assert put.status_code == 200
    assert put.json() == {
        "task_key": "chat.ask",
        "profile_id": model["id"],
        "output_profile": "long_texts",
        "output_profile_custom": None,
    }
    listed = (await client.get("/api/settings/assignments")).json()
    assert listed == [put.json()]


async def test_an_absent_or_null_profile_saves_balanced(client: AsyncClient) -> None:
    """The profile column has no two-state semantics: absent and null both
    mean balanced — a save that carries no profile resets the task to it."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    balanced = {
        "task_key": "chat.ask",
        "profile_id": model["id"],
        "output_profile": "balanced",
        "output_profile_custom": None,
    }

    absent = await client.put(
        "/api/settings/assignments/chat.ask", json={"profile_id": model["id"]}
    )
    assert absent.status_code == 200
    assert absent.json() == balanced

    named = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": "quick"},
    )
    assert named.status_code == 200
    assert named.json()["output_profile"] == "quick"

    nulled = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": None},
    )
    assert nulled.status_code == 200
    assert nulled.json() == balanced


async def test_a_custom_profile_is_bounded_to_the_models_stored_ceiling(
    client: AsyncClient,
) -> None:
    """A custom number above a stored ceiling is refused with the field; at or
    under it stores; without a stored ceiling nothing bounds it — it stands."""
    provider = await _create_provider(client)
    capped = await _create(client, str(provider["id"]), "Capped", max_output_tokens=8_192)

    fit = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": capped["id"], "output_profile": 6_000},
    )
    assert fit.status_code == 200
    assert fit.json() == {
        "task_key": "chat.ask",
        "profile_id": capped["id"],
        "output_profile": "custom",
        "output_profile_custom": 6_000,
    }

    above = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": capped["id"], "output_profile": 9_001},
    )
    assert above.status_code == 422
    assert "output_profile" in above.text
    # The refusal changed nothing: the last stored choice still answers.
    listed = (await client.get("/api/settings/assignments")).json()
    assert listed[0]["output_profile_custom"] == 6_000

    # No stored ceiling: no known bound exists, the save passes.
    free = await _create(client, str(provider["id"]), "Free")
    unbounded = await client.put(
        "/api/settings/assignments/knowledge.extract-entities",
        json={"profile_id": free["id"], "output_profile": 50_000},
    )
    assert unbounded.status_code == 200
    assert unbounded.json()["output_profile"] == "custom"
    assert unbounded.json()["output_profile_custom"] == 50_000


async def test_a_custom_profile_above_the_catalogs_known_limit_is_refused(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A raw PUT cannot store a custom target above the catalog's known limit.

    The editor refuses the same number; the kernel gate is the surface a raw
    API client (or any writer outside the editor) meets. With no stored
    ceiling the catalog is the only known limit, so the refusal names it.
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    model = await _create(client, str(acme["id"]), "Known", model="mini")

    above = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": 5_000},
    )
    assert above.status_code == 422
    assert "output_profile" in above.text
    assert "4096" in above.text
    assert "max_output_tokens" in above.text
    # Refused, never clamped: nothing was stored.
    assert (await client.get("/api/settings/assignments")).json() == []

    at = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": 4_096},
    )
    assert at.status_code == 200
    assert at.json()["output_profile_custom"] == 4_096


async def test_a_named_profile_above_the_catalogs_known_limit_is_refused(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A named constant above a smaller catalog limit is refused, not stored.

    The editor shows no limit conflict for named profiles; the kernel gate
    closes that window for comprehensive (32 768) and long_texts (12 288) on
    a 4 096-limit model, and keeps the profile that fits.
    """
    monkeypatch.setattr(
        catalog,
        "load_catalog",
        lambda: {"acme/mini": ACME, "acme/small": replace(ACME, max_output_tokens=2_048)},
    )
    acme = await _create_provider(client, vendor="acme")
    model = await _create(client, str(acme["id"]), "Known", model="mini")
    small = await _create(client, str(acme["id"]), "Small", model="small")

    for name in ("comprehensive", "long_texts"):
        refused = await client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": model["id"], "output_profile": name},
        )
        assert refused.status_code == 422, name
        assert "output_profile" in refused.text, name
        assert "4096" in refused.text, name
        assert "max_output_tokens" in refused.text, name

    # The most common client form carries no profile: the default balanced
    # (4 096) is above a smaller catalog limit and is refused too.
    default = await client.put(
        "/api/settings/assignments/chat.ask", json={"profile_id": small["id"]}
    )
    assert default.status_code == 422
    assert "2048" in default.text

    assert (await client.get("/api/settings/assignments")).json() == []
    fit = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": "balanced"},
    )
    assert fit.status_code == 200
    assert fit.json()["output_profile"] == "balanced"


async def test_the_output_profile_refusal_carries_the_limit_it_missed(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The task editor cannot act on a sentence alone: the 422 names the
    refused field and the known ceiling the choice exceeded, as a coded
    detail its face localizes. The catalog's number answers when the row
    stores none; a stored ceiling answers when it does."""
    monkeypatch.setattr(
        catalog,
        "load_catalog",
        lambda: {"acme/mini": ACME},
    )
    acme = await _create_provider(client, vendor="acme")
    known = await _create(client, str(acme["id"]), "Known", model="mini")

    above = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": known["id"], "output_profile": "comprehensive"},
    )
    assert above.status_code == 422
    detail = above.json()["detail"]
    assert detail["code"] == "output-profile"
    assert detail["field"] == "output_profile"
    assert detail["limit"] == 4_096
    assert "4096" in detail["detail"]

    capped = await _create(client, str(acme["id"]), "Capped", model="mini", max_output_tokens=2_048)
    custom = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": capped["id"], "output_profile": 3_000},
    )
    assert custom.status_code == 422
    stored = custom.json()["detail"]
    assert stored["code"] == "output-profile"
    assert stored["limit"] == 2_048
    assert "2048" in stored["detail"]


async def test_a_stored_ceiling_stays_the_models_limit_beside_the_catalog(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored ``max_output_tokens`` is the row's own ceiling.

    It overrides the catalog's number in the merged facts, and the editor's
    cap is the larger of the two — so the API keeps accepting what that rule
    accepts: a stored 64 000 above a 4 096 catalog entry carries a 30 000
    custom and the comprehensive constant, while a stored 2 048 below the
    catalog keeps the named constant savable and resolution caps the call
    (W8 ruling 5: the catalog prices the call and is no ceiling).
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    raised = await _create(
        client, str(acme["id"]), "Raised", model="mini", max_output_tokens=64_000
    )

    custom = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": raised["id"], "output_profile": 30_000},
    )
    assert custom.status_code == 200
    assert custom.json()["output_profile_custom"] == 30_000

    named = await client.put(
        "/api/settings/assignments/knowledge.extract-entities",
        json={"profile_id": raised["id"], "output_profile": "comprehensive"},
    )
    assert named.status_code == 200

    capped = await _create(client, str(acme["id"]), "Capped", model="mini", max_output_tokens=2_048)
    under = await client.put(
        "/api/settings/assignments/knowledge.check-consistency",
        json={"profile_id": capped["id"], "output_profile": "comprehensive"},
    )
    assert under.status_code == 200
    tasks = {row["task_key"]: row for row in (await client.get("/api/settings/tasks")).json()}
    assert tasks["knowledge.check-consistency"]["output_profile"] == "comprehensive"
    assert tasks["knowledge.check-consistency"]["resolved_output_tokens"] == 2_048


async def test_clearing_a_models_ceiling_is_refused_when_an_assignment_needs_it(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model edit may not leave a stored task above the resulting limit.

    ``comprehensive`` (32 768) is accepted against a stored 64 000 override
    over a 4 096 catalog entry. Clearing the override would resolve the same
    assignment at 32 768 and send it to the provider, so the patch is refused
    — and the old ceiling and assignment stand.
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    model = await _create(client, str(acme["id"]), "Raised", model="mini", max_output_tokens=64_000)
    assigned = await client.put(
        "/api/settings/assignments/writing.continuation",
        json={"profile_id": model["id"], "output_profile": "comprehensive"},
    )
    assert assigned.status_code == 200

    refused = await client.patch(
        f"/api/settings/models/{model['id']}", json={"max_output_tokens": None}
    )
    assert refused.status_code == 422
    assert "max_output_tokens" in refused.text
    assert "writing.continuation" in refused.text
    assert "4096" in refused.text
    # Refused, not clamped: the ceiling and the assignment are untouched.
    assert await _stored(UUID(str(model["id"])), "max_output_tokens") == (64_000,)
    listed = (await client.get("/api/settings/assignments")).json()
    assert [row["output_profile"] for row in listed] == ["comprehensive"]


async def test_a_model_update_keeps_a_ceiling_that_covers_its_assignments(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sufficient ceiling saves, a lower one refuses, an unassigned model clears."""
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    model = await _create(client, str(acme["id"]), "Raised", model="mini", max_output_tokens=64_000)
    assigned = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": 30_000},
    )
    assert assigned.status_code == 200

    too_low = await client.patch(
        f"/api/settings/models/{model['id']}", json={"max_output_tokens": 20_000}
    )
    assert too_low.status_code == 422
    assert "max_output_tokens" in too_low.text
    assert "chat.ask" in too_low.text
    assert await _stored(UUID(str(model["id"])), "max_output_tokens") == (64_000,)

    fits = await client.patch(
        f"/api/settings/models/{model['id']}", json={"max_output_tokens": 32_000}
    )
    assert fits.status_code == 200
    assert await _stored(UUID(str(model["id"])), "max_output_tokens") == (32_000,)

    free = await _create(client, str(acme["id"]), "Free", model="mini")
    cleared = await client.patch(
        f"/api/settings/models/{free['id']}", json={"max_output_tokens": None}
    )
    assert cleared.status_code == 200
    assert await _stored(UUID(str(free["id"])), "max_output_tokens") == (None,)


async def test_changing_a_models_string_is_refused_when_an_assignment_no_longer_fits(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edit's resulting catalog limit is what the assignments are checked against."""
    monkeypatch.setattr(
        catalog,
        "load_catalog",
        lambda: {"acme/mini": ACME, "acme/tiny": replace(ACME, max_output_tokens=2_048)},
    )
    acme = await _create_provider(client, vendor="acme")
    model = await _create(client, str(acme["id"]), "Known", model="mini")
    assigned = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": model["id"], "output_profile": "balanced"},
    )
    assert assigned.status_code == 200

    refused = await client.patch(f"/api/settings/models/{model['id']}", json={"model": "tiny"})
    assert refused.status_code == 422
    assert "max_output_tokens" in refused.text
    assert "chat.ask" in refused.text
    assert "2048" in refused.text
    assert await _stored(UUID(str(model["id"])), "model") == ("mini",)


async def test_a_catalog_limit_at_or_below_one_token_names_the_stored_override(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A catalog limit of 0 or 1 cannot carry a usable output; the refusal names
    the supported override instead of claiming the model can never serve.

    The catalog understates here: a verified stored ``max_output_tokens`` lifts
    the refusal exactly as the message says.
    """
    monkeypatch.setattr(
        catalog,
        "load_catalog",
        lambda: {
            "acme/zero": replace(ACME, max_output_tokens=0),
            "acme/one": replace(ACME, max_output_tokens=1),
        },
    )
    acme = await _create_provider(client, vendor="acme")
    models: dict[str, dict[str, object]] = {}
    for model_id in ("zero", "one"):
        model = await _create(client, str(acme["id"]), model_id.title(), model=model_id)
        models[model_id] = model
        default = await client.put(
            "/api/settings/assignments/chat.ask", json={"profile_id": model["id"]}
        )
        assert default.status_code == 422, model_id
        assert "set the model's max_output_tokens" in default.text, model_id
        assert (await client.get("/api/settings/assignments")).json() == []

        smallest = await client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": model["id"], "output_profile": 1},
        )
        assert smallest.status_code == 422, model_id
        assert "set the model's max_output_tokens" in smallest.text, model_id

    lifted = await client.patch(
        f"/api/settings/models/{models['zero']['id']}",
        json={"max_output_tokens": 4_096},
    )
    assert lifted.status_code == 200
    assigned = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": models["zero"]["id"], "output_profile": "balanced"},
    )
    assert assigned.status_code == 200


async def test_an_output_profile_outside_the_vocabulary_is_refused(client: AsyncClient) -> None:
    """A name the vocabulary does not carry is a 422 naming the field — and
    ``custom`` itself is not a name: the number is its carrier."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    for carried in ("huge", "custom", True):
        put = await client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": model["id"], "output_profile": carried},
        )
        assert put.status_code == 422, carried
        assert "output_profile" in put.text, carried
    # Nothing unusable was stored.
    assert (await client.get("/api/settings/assignments")).json() == []


async def test_an_assignment_for_a_missing_model_is_refused(client: AsyncClient) -> None:
    """Assigning a task to a model that is not the user's is a 404."""
    response = await client.put(
        "/api/settings/assignments/chat.ask",
        json={"profile_id": "00000000-0000-0000-0000-000000000099"},
    )
    assert response.status_code == 404


async def test_a_missing_model_is_a_404_on_every_named_route(client: AsyncClient) -> None:
    """Patch, delete and test all name the missing model the same way."""
    missing = "00000000-0000-0000-0000-000000000099"
    for method, path in (
        ("PATCH", f"/api/settings/models/{missing}"),
        ("DELETE", f"/api/settings/models/{missing}"),
        ("POST", f"/api/settings/models/{missing}/test"),
    ):
        response = await client.request(method, path, json={} if method == "PATCH" else None)
        assert response.status_code == 404, (method, response.text)


ACME = ModelInfo(
    context_window=100_000,
    max_output_tokens=4_096,
    input_price_per_mtok=3.0,
    output_price_per_mtok=15.0,
    supports_json_schema=True,
    supports_tools=True,
    supports_vision=False,
)
"""One synthetic catalog entry, the resolution tests' fixture shape."""


async def _audit_call(
    session: AsyncSession,
    *,
    profile_id: str | UUID,
    error_code: str | None,
    status: str | None = None,
    error: str | None = None,
) -> None:
    """One audit row for the model, landed the way the audit's own writer does.

    ``error_code=None`` with ``status="ok"`` is the clean call; a code always
    rides an ``error`` row. An explicit ``status``/``error`` overrides the
    mapping — the consumer-interrupted stream writes an error row with no
    code and a walk-away sentence, and this is how its shape is planted.
    The write commits here, the way a finished stream's finalizer would.
    """
    await record_call(
        session,
        user_id=LOCAL_USER_ID,
        task_key="writing.continuation",
        provider_kind="fake",
        model="vendor-mini",
        latency_ms=5,
        status=status or ("ok" if error_code is None else ERROR),
        prompt_text="p",
        response_text="",
        error=error if error is not None else (None if error_code is None else "boom"),
        error_code=error_code,
        profile_id=UUID(str(profile_id)),
    )
    await session.commit()


async def test_a_model_reports_its_last_failure(client: AsyncClient) -> None:
    """The newest failed call names its code and its date on the list row."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    async with Session() as session:
        await _audit_call(session, profile_id=str(model["id"]), error_code="model-not-found")

    row = next(
        entry
        for entry in (await client.get("/api/settings/models")).json()
        if entry["id"] == model["id"]
    )
    assert row["last_error_code"] == "model-not-found"
    assert row["last_error_at"] is not None


async def test_a_clean_call_after_a_failure_clears_the_mark(client: AsyncClient) -> None:
    """The newest call decides: a success after a failure means no failure mark."""
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    async with Session() as session:
        await _audit_call(session, profile_id=str(model["id"]), error_code="provider-auth")
        await _audit_call(session, profile_id=str(model["id"]), error_code=None)

    row = next(
        entry
        for entry in (await client.get("/api/settings/models")).json()
        if entry["id"] == model["id"]
    )
    assert row["last_error_code"] is None
    assert row["last_error_at"] is None


async def test_an_interrupted_stream_leaves_the_model_unmarked(client: AsyncClient) -> None:
    """A code-less error row is the consumer's walk-away, not the model's failure.

    The consumer-interrupted stream writes an error row without an error
    code — the reader closed the editor mid-answer, nothing about the model
    broke — so it leaves the failure mark off: no code, no date. A *coded*
    failure still marks, which the two neighbours here pin.
    """
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    async with Session() as session:
        await _audit_call(
            session,
            profile_id=str(model["id"]),
            error_code=None,
            status=ERROR,
            error="stream interrupted",
        )

    row = next(
        entry
        for entry in (await client.get("/api/settings/models")).json()
        if entry["id"] == model["id"]
    )
    assert row["last_error_code"] is None
    assert row["last_error_at"] is None

    # A coded failure after the walk-away is a real refusal: it marks.
    async with Session() as session:
        await _audit_call(session, profile_id=str(model["id"]), error_code="provider-auth")
    row = next(
        entry
        for entry in (await client.get("/api/settings/models")).json()
        if entry["id"] == model["id"]
    )
    assert row["last_error_code"] == "provider-auth"
    assert row["last_error_at"] is not None


async def test_the_failure_mark_reads_three_columns_never_the_whole_row(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure query is a projection: ``status``, ``error_code``, ``created_at``.

    One newest-first query runs per listed model on every settings load, and
    a revert to a whole-entity ``select(LlmCall)`` would drag ``prompt`` and
    ``response`` — up to 64 KB each of text no mark reads — across the wire
    times every model, while staying green. The pin is the statement's own
    column list, captured where the service runs it.
    """
    provider = await _create_provider(client)
    model = await _create(client, str(provider["id"]))
    async with Session() as session:
        await _audit_call(session, profile_id=str(model["id"]), error_code="provider-auth")

    async with Session() as session:
        service = ModelService(session, LOCAL_USER_ID)
        pairs = await service.list()
        captured: list[Select[Any]] = []
        original_execute = session.execute

        async def spy(statement: Select[Any]) -> object:
            captured.append(statement)
            return await original_execute(statement)

        monkeypatch.setattr(session, "execute", spy)
        states = await service.states(pairs)

    [statement] = captured  # one newest-first query per listed model
    assert set(statement.selected_columns.keys()) == {"status", "error_code", "created_at"}
    # And the projection still answers: the planted failure marks the row.
    assert states[UUID(str(model["id"]))].last_error_code == "provider-auth"


async def test_the_model_read_names_whether_the_catalog_prices_it(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``in_catalog`` is the resolution lookup's own answer, on every read.

    The same ``effective_info`` tiers decide — never a second lookup path —
    and the list read writes nothing: the audit table it queries keeps its
    row count exactly.
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    known = await _create(client, str(acme["id"]), "Known", model="mini")
    stranger = await _create_provider(client, name="Stranger", vendor="other")
    # No tier reaches "mini-xl": not this vendor's, not the bare, not folded.
    unknown = await _create(client, str(stranger["id"]), "Unknown", model="mini-xl")
    # The one row with stored overrides: presence never depended on them —
    # the lookup applies them to the numbers after the tiers decide.
    await _create(client, str(acme["id"]), "Capped", model="mini", max_output_tokens=2_048)

    assert known["in_catalog"] is True
    assert unknown["in_catalog"] is False

    async with Session() as session:
        before = await session.scalar(text("SELECT count(*) FROM llm_calls"))
    listed = (await client.get("/api/settings/models")).json()
    async with Session() as session:
        after = await session.scalar(text("SELECT count(*) FROM llm_calls"))
    assert before == after == 0
    flags = {entry["name"]: entry["in_catalog"] for entry in listed}
    assert flags == {"Known": True, "Unknown": False, "Capped": True}
    # The stored-override row's own answer, stated beside the dict pin.
    by_name = {entry["name"]: entry for entry in listed}
    assert by_name["Capped"]["in_catalog"] is True


async def test_the_model_read_carries_the_catalogs_known_output_limit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``catalog_max_output_tokens`` is the catalog's own ceiling, beside the stored one.

    The assignment gate bounds a custom choice by the model's STORED
    ``max_output_tokens`` alone — the catalog prices the call and is no
    ceiling (W8 ruling 5) — and the UI's create form stores no tunables,
    so from the surface a catalogued model never carries a stored
    ceiling. The read must still answer the catalog's known output limit,
    or the Aufgaben editor cannot name (and refuse above) the one limit
    the provider is known to enforce before a call dies on it.
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/mini": ACME})
    acme = await _create_provider(client, vendor="acme")
    await _create(client, str(acme["id"]), "Known", model="mini")
    stranger = await _create_provider(client, name="Stranger", vendor="other")
    await _create(client, str(stranger["id"]), "Unknown", model="mini-xl")
    await _create(client, str(acme["id"]), "Capped", model="mini", max_output_tokens=2_048)

    listed = {entry["name"]: entry for entry in (await client.get("/api/settings/models")).json()}
    # No stored ceiling: the honest unset column stands, and the catalog's
    # known limit answers beside it.
    assert listed["Known"]["max_output_tokens"] is None
    assert listed["Known"]["catalog_max_output_tokens"] == 4_096
    # No catalog tier reaches the model: no known limit is invented.
    assert listed["Unknown"]["max_output_tokens"] is None
    assert listed["Unknown"]["catalog_max_output_tokens"] is None
    # A stored ceiling keeps its own column; the catalog's answer sits
    # beside it, never merged into it.
    assert listed["Capped"]["max_output_tokens"] == 2_048
    assert listed["Capped"]["catalog_max_output_tokens"] == 4_096
