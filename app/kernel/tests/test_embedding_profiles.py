"""EmbeddingProfile: the row, the resolution, the licence stamp, the RESTRICT.

The profile is the knowledge base's generation (spec §5.4): resolution serves
the active row — ``onnx`` and ``openai-compatible`` through their adapters,
a stored ``fake`` or unknown kind nothing — and falls back to the
environment builder only when no profile is active. A catalog pin the row
does not carry anymore is a named refusal, never a silent run against
another file; the database itself refuses the delete of a profile that
still embeds documents (RESTRICT), below any service.

The ``user``, ``profile`` and ``document`` fixtures are this module's: the
kernel conftest keeps only the schema and the empty tables.
"""

import json
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.kernel.contracts.knowledge import Document
from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import (
    FakeEmbeddingProvider,
    OnnxEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    require_embedding_provider,
    resolve_embedding_provider,
)
from app.kernel.embeddings.catalog import load_catalog
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import (
    EmbeddingProvisionRefusedError,
    activate,
    active_generation,
    configuration_hash,
    create_profile,
)
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.resolution import AI_DISABLED, AiDisabled
from app.kernel.secrets import save_key

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def session(empty_tables: None, schema: None) -> AsyncIterator[AsyncSession]:
    """One session over empty tables, in a schema built from the models."""
    async with Session() as s:
        yield s


@pytest.fixture
async def user(empty_tables: None, schema: None) -> User:
    """A seeded user row, carried as the model object the tests read ``.id`` from."""
    model = User(id=uuid4())
    await seed_user(model.id)
    return model


def _profile_values() -> dict[str, object]:
    """The onnx profile the shipped catalog's first entry pins: a real snapshot."""
    entry = load_catalog().entries[0]
    revision = next(file.sha256 for file in entry.files if file.path == entry.model_file)
    return {
        "name": "Lokal, int8",
        "kind": "onnx",
        "model": entry.id,
        "model_revision": revision,
        "dimensions": entry.dimensions,
        "normalisation": "l2",
        "prefix_rules": json.dumps(entry.role_rules, sort_keys=True, separators=(",", ":")),
        "language_range": "de,en",
    }


HASH_FIELDS = (
    "kind",
    "model",
    "model_revision",
    "dimensions",
    "normalisation",
    "prefix_rules",
    "language_range",
)
"""The hash's fields, in the amendment's order — the snapshot's identity."""


def _hash_values(values: dict[str, object]) -> dict[str, object]:
    """The values, narrowed to the fields the hash is taken over."""
    return {key: values[key] for key in HASH_FIELDS}


@pytest.fixture
async def profile(session: AsyncSession, user: User) -> EmbeddingProfile:
    """The user's onnx profile, flushed but not committed: the tests flip it."""
    return await create_profile(session, user.id, _profile_values())


@pytest.fixture
async def document(session: AsyncSession, profile: EmbeddingProfile) -> Document:
    """One document of the profile's generation — the row RESTRICT protects."""
    stored = Document(
        user_id=profile.user_id,
        title="Quelle",
        embedding_width=profile.dimensions or 0,
        embedding_profile_id=profile.id,
    )
    session.add(stored)
    await session.flush()
    return stored


async def test_resolution_prefers_the_active_profile(
    session: AsyncSession, user: User, profile: EmbeddingProfile
) -> None:
    profile.is_active = True
    await session.commit()
    provider = await resolve_embedding_provider(session, user.id)
    # The active row serves — the adapter, not the sentinel and not None.
    assert isinstance(provider, OnnxEmbeddingProvider)
    assert provider.describe().startswith("onnx model=")


async def test_an_active_keyed_suffix_named_profile_is_refused_at_resolution(
    session: AsyncSession, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A legacy keyed suffix-named profile refuses by name at resolution
    instead of posting the stored key over cleartext http."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    stored = await create_profile(
        session,
        user.id,
        {
            "name": "Legacy",
            "kind": "openai-compatible",
            "model": "embed-x",
            "base_url": "http://embed.vendor.lan:8080/v1",
        },
    )
    stored.api_key = save_key(stored.id, "sk-test-secret")
    stored.api_key_hint = "cret"
    stored.is_active = True
    await session.commit()
    with pytest.raises(EmbeddingProvisionRefusedError) as refused:
        await resolve_embedding_provider(session, user.id)
    assert refused.value.cleartext_fields == ("base_url",)


async def test_an_active_keyed_private_ip_profile_resolves(
    session: AsyncSession, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The homelab layout that stays: a private IP literal with a key resolves."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    stored = await create_profile(
        session,
        user.id,
        {
            "name": "Homelab",
            "kind": "openai-compatible",
            "model": "embed-x",
            "base_url": "http://192.168.1.42:8080/v1",
        },
    )
    stored.api_key = save_key(stored.id, "sk-test-secret")
    stored.api_key_hint = "cret"
    stored.is_active = True
    await session.commit()
    resolved = await resolve_embedding_provider(session, user.id)
    assert isinstance(resolved, OpenAICompatibleEmbeddingProvider)


async def test_an_endpoint_profile_without_a_base_url_resolves_the_openai_default(
    session: AsyncSession, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.network import endpoint_origin

    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    stored = await create_profile(
        session,
        user.id,
        {"name": "OpenAI", "kind": "openai-compatible", "model": "embed-x", "base_url": None},
    )
    stored.api_key = save_key(stored.id, "sk-openai-default")
    stored.api_key_hint = "ault"
    stored.is_active = True
    await session.commit()
    for _ in range(2):
        resolved = await resolve_embedding_provider(session, user.id)
        assert isinstance(resolved, OpenAICompatibleEmbeddingProvider)
        assert endpoint_origin(resolved.settings.base_url) == "https://api.openai.com"


async def test_a_stored_fake_profile_serves_nothing(
    session: AsyncSession, user: User, profile: EmbeddingProfile
) -> None:
    profile.kind = "fake"
    profile.is_active = True
    await session.commit()
    assert await resolve_embedding_provider(session, user.id) is None


async def _set_ai_disabled(session: AsyncSession, user_id: UUID, *, disabled: bool) -> None:
    """Flip the user's own switch: the fixture's ``user`` row is not this
    session's, so the stored row is fetched and written on it."""
    stored = await session.get(User, user_id)
    assert stored is not None
    stored.ai_disabled = disabled
    await session.commit()


async def test_a_disabled_user_resolves_the_sentinel_not_the_active_profile(
    session: AsyncSession, user: User, profile: EmbeddingProfile
) -> None:
    """The switch outranks the active row: the sentinel is the answer.

    Neither ``None`` (nothing serves) nor a provider — the same shape the
    text cascade answers, so every consumer maps one refusal instead of two.
    """
    profile.is_active = True
    await _set_ai_disabled(session, user.id, disabled=True)
    resolved = await resolve_embedding_provider(session, user.id)
    assert isinstance(resolved, AiDisabled)
    assert resolved is AI_DISABLED


async def test_a_disabled_user_resolves_the_sentinel_not_the_environment(
    session: AsyncSession, user: User
) -> None:
    """No active profile, environment naming the fake: the switch still wins."""
    await _set_ai_disabled(session, user.id, disabled=True)
    resolved = await resolve_embedding_provider(session, user.id)
    assert isinstance(resolved, AiDisabled)
    assert resolved is AI_DISABLED


async def test_the_disabled_sentinel_is_refused_as_ai_disabled(
    session: AsyncSession, user: User
) -> None:
    """``require_embedding_provider`` maps the sentinel to ``ai-disabled``."""
    await _set_ai_disabled(session, user.id, disabled=True)
    resolved = await resolve_embedding_provider(session, user.id)
    with pytest.raises(NotConfiguredError) as refused:
        require_embedding_provider(resolved)
    assert refused.value.code is ErrorCode.AI_DISABLED


async def test_a_missing_boundary_keeps_the_embedding_code() -> None:
    """``None`` still means ``embedding-not-configured``: a missing boundary
    and a switched-off user are two conditions with two remedies."""
    with pytest.raises(NotConfiguredError) as refused:
        require_embedding_provider(None)
    assert refused.value.code is ErrorCode.EMBEDDING_NOT_CONFIGURED


async def test_an_openai_compatible_profile_serves_its_endpoint(
    session: AsyncSession, user: User
) -> None:
    """The endpoint branch: an active openai-compatible row builds its adapter.

    The local base URL keeps the keyless path — no key column, no hint, no
    remote endpoint — so the build reads the row alone and touches no key
    store. Construction loads nothing: no request runs until ``embed``.
    """
    endpoint = await create_profile(
        session,
        user.id,
        {
            "name": "Endpunkt",
            "kind": "openai-compatible",
            "base_url": "http://127.0.0.1:9/v1",
            "model": "test-model",
            "dimensions": 8,
            "normalisation": "",
            "prefix_rules": "",
            "language_range": "",
        },
    )
    endpoint.is_active = True
    await session.commit()
    provider = await resolve_embedding_provider(session, user.id)
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
    assert provider.settings.model == "test-model"


async def test_a_changed_catalog_pin_is_a_named_problem(
    session: AsyncSession, user: User, profile: EmbeddingProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile.model_revision = "0" * 64
    profile.is_active = True
    await session.commit()
    with pytest.raises(NotConfiguredError, match="model_revision"):
        require_embedding_provider(await resolve_embedding_provider(session, user.id))


async def test_the_database_refuses_the_delete_of_a_profile_with_documents(
    session: AsyncSession, user: User, profile: EmbeddingProfile, document: Document
) -> None:
    profile.is_active = True
    await session.commit()
    with pytest.raises(IntegrityError):
        await session.delete(profile)
        await session.flush()


async def test_the_configuration_hash_covers_the_named_fields_and_their_values() -> None:
    """The hash is sha256 over the named fields, in the amendment's order.

    Two rows that differ in one hashed field hash differently — the property
    the activation's reuse lookup leans on — and the same inputs always hash
    the same, so a profile minted twice for one entry is found, not duplicated.
    """
    values = _hash_values(_profile_values())
    first = configuration_hash(**values)  # type: ignore[arg-type]
    again = configuration_hash(**values)  # type: ignore[arg-type]
    assert first == again and len(first) == 64
    other_model = configuration_hash(**{**values, "model": "granite-embedding-278m"})  # type: ignore[arg-type]
    assert other_model != first


async def test_activate_flips_old_false_new_true_and_counts_the_stale(
    session: AsyncSession, user: User, profile: EmbeddingProfile, document: Document
) -> None:
    """The switch is one transaction's shape: old-false, new-true, the count.

    Two documents belong to the user — one to the profile's generation, one
    stamped by nothing (the environment's NULL) — so activating the profile
    answers exactly the one stale document, the NULL's. A second profile
    activated afterwards deactivates the first and counts both documents
    stale, for neither carries its generation.
    """
    other_generation = Document(user_id=user.id, title="Env-Quelle", embedding_width=768)
    session.add(other_generation)
    await session.commit()

    stale = await activate(session, user.id, profile)
    await session.commit()
    assert stale == 1
    rows = (
        await session.execute(
            select(EmbeddingProfile.is_active).where(EmbeddingProfile.user_id == user.id)
        )
    ).all()
    assert [active for (active,) in rows] == [True]

    second = await create_profile(session, user.id, {**_profile_values(), "name": "Zweitens"})
    stale_again = await activate(session, user.id, second)
    await session.commit()
    assert stale_again == 2
    actives = (
        await session.execute(
            select(EmbeddingProfile.name).where(
                EmbeddingProfile.user_id == user.id, EmbeddingProfile.is_active
            )
        )
    ).all()
    assert actives == [("Zweitens",)]


async def test_active_generation_answers_the_profile_or_none(
    session: AsyncSession, user: User, profile: EmbeddingProfile
) -> None:
    """The generation the retrieval will filter by: the active row, else NULL."""
    assert await active_generation(session, user.id) is None
    profile.is_active = True
    await session.commit()
    assert await active_generation(session, user.id) == profile.id


async def test_resolution_falls_back_to_the_environment_without_a_profile(
    session: AsyncSession, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No active row: the environment builder serves — the fake, here."""
    from app.kernel.embeddings import get_embedding_provider_from_environment

    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    provider = await resolve_embedding_provider(session, user.id)
    assert isinstance(provider, FakeEmbeddingProvider)
    assert get_embedding_provider_from_environment() is not None
