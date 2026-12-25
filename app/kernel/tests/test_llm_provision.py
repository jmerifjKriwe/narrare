"""The LLM provision kernel: the endpoint gate, the creation pair, the probe.

The gate refuses an endpoint that could never answer, naming the fields — the
one refusal shape the settings router translates into its 422 detail list.
Creation flushes the rows the caller commits, with the key stored before the
row is visible (a commit that fails after the store erases it, the caller's
move). The probe is the wizard's "Verbindung prüfen": one short completion
built straight from the values — no rows, no audit row — and a carried key
with no place to be stored is a probe problem naming the remedy, not a
refusal and not a 503: that stays provisioning's race guard.
"""

from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import keyring
import pytest
from cryptography.fernet import Fernet
from keyring.backend import KeyringBackend
from keyring.compat import properties
from keyring.errors import KeyringError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import CLEARTEXT_REFUSAL_TYPE
from app.kernel.llm.contract import UnknownProviderKindError
from app.kernel.llm.models import LlmAttemptKey, LLMProvider, LlmUsageDaily, ProviderProfile
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.provision import (
    REMOTE_KINDS,
    ProviderProvisionRefusedError,
    adapter_for,
    create_default_profile,
    create_provider,
    erase_provisioned_key,
    gate_endpoint,
    probe_provider,
)
from app.kernel.llm.resolution import from_profile
from app.kernel.secrets import NoKeyStoreError, load_key
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(30)

SECRET = "sk-test-secret"
REMOTE = "https://api.vendor.example/v1"
LOCAL = "http://127.0.0.1:9/v1"
PUBLIC_HTTP = "http://api.vendor.example/v1"

OWNER = uuid4()


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: every test stores keys as ciphertext, never a keychain."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture
async def session(empty_tables: None, schema: None) -> AsyncIterator[AsyncSession]:
    """One session over empty tables, in a schema built from the models."""
    async with Session() as s:
        yield s


@pytest.fixture
async def user(empty_tables: None, schema: None) -> User:
    """A seeded user row, carried as the model object the tests read ``.id`` from."""
    model = User(id=OWNER)
    await seed_user(OWNER)
    return model


async def _count(session: AsyncSession, model: type) -> int:
    """The table's row count, fresh from the database."""
    count = await session.scalar(select(func.count()).select_from(model))
    return count or 0


# The gate: the half-configuration refusals, verbatim in behaviour from the
# settings service's own gate — the same fields, the same sentences, the same
# cleartext marking.


def test_the_gate_knows_the_remote_kinds() -> None:
    """The moved constant keeps its two members: the gate vets them as one family."""
    assert REMOTE_KINDS == ("openai-chat", "anthropic")


def test_the_gate_refuses_a_remote_endpoint_without_a_base_url() -> None:
    """The row is the endpoint: a remote kind without one is refused, naming the field."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        gate_endpoint(kind="openai-chat", base_url=None, has_key=True)
    assert refused.value.fields == ("base_url",)
    assert refused.value.message_for("base_url") == (
        "a half-configured openai-chat provider is refused; missing or unusable: base_url"
    )


def test_the_gate_refuses_a_remote_endpoint_without_a_key() -> None:
    """A remote endpoint needs a key; a local one may answer without."""
    with pytest.raises(ProviderProvisionRefusedError) as remote:
        gate_endpoint(kind="anthropic", base_url=REMOTE, has_key=False)
    assert remote.value.fields == ("api_key",)

    gate_endpoint(kind="anthropic", base_url=LOCAL, has_key=False)  # local: no key needed


def test_the_gate_marks_public_cleartext_as_the_scheme_refusal() -> None:
    """A public http endpoint with a key is the cleartext rule, with its own type."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        gate_endpoint(kind="openai-chat", base_url=PUBLIC_HTTP, has_key=True)
    assert refused.value.fields == ("base_url",)
    assert refused.value.cleartext_fields == ("base_url",)
    assert refused.value.type_for("base_url") == CLEARTEXT_REFUSAL_TYPE
    assert "cleartext" in refused.value.message_for("base_url")
    assert "API key" in refused.value.message_for("base_url")


def test_the_gate_spares_a_private_target_and_a_fake() -> None:
    """A homelab http endpoint with a key passes; a fake has no endpoint and needs nothing."""
    gate_endpoint(kind="openai-chat", base_url=LOCAL, has_key=True)
    gate_endpoint(kind="fake", base_url=None, has_key=False)


def test_the_gate_refuses_a_keyed_suffix_named_cleartext_endpoint() -> None:
    """A ``.lan`` name is no private proof once a key would ride cleartext."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        gate_endpoint(kind="openai-chat", base_url="http://ollama.lan:11434/v1", has_key=True)
    assert refused.value.fields == ("base_url",)
    assert refused.value.cleartext_fields == ("base_url",)
    assert "cleartext" in refused.value.message_for("base_url")


def test_the_gate_refuses_a_keyed_suffix_named_cleartext_models_url() -> None:
    """``models_url`` answers to the same scheme rule, on its own field."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        gate_endpoint(
            kind="openai-chat",
            base_url=REMOTE,
            has_key=True,
            models_url="http://lists.vendor.lan/v1/models",
        )
    assert refused.value.cleartext_fields == ("models_url",)


def test_the_gate_keeps_refusing_a_keyless_suffix_named_endpoint_for_the_missing_key() -> None:
    """Unchanged today-behaviour: a suffix-remote endpoint without a key is the
    missing-key refusal, never the cleartext one (``vendor.py`` untouched)."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        gate_endpoint(kind="anthropic", base_url="http://ollama.lan:11434/v1", has_key=False)
    assert refused.value.fields == ("api_key",)
    assert refused.value.cleartext_fields == ()


# The creation pair: flushed rows for the caller's commit, the key stored
# before the row is visible.


async def test_create_provider_flushes_and_never_commits(user: User, session: AsyncSession) -> None:
    """The row is flushed (its id exists) but invisible until the caller commits."""
    provider = await create_provider(
        session,
        OWNER,
        name="Vendor",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor="vendor",
        api_key=SECRET,
    )
    assert provider.id is not None
    async with Session() as fresh:
        assert await fresh.get(LLMProvider, provider.id) is None  # not committed

    await session.commit()
    async with Session() as fresh:
        row = await fresh.get(LLMProvider, provider.id)
        assert row is not None
        assert row.name == "Vendor"
        assert row.base_url == REMOTE
        assert load_key(row.id, row.api_key) == SECRET  # the tier's own read
        assert row.api_key_hint == "cret"


async def test_create_provider_normalizes_the_base_url(user: User, session: AsyncSession) -> None:
    """The gate computes a stripped endpoint; the row stores that spelling."""
    provider = await create_provider(
        session,
        OWNER,
        name="Schrägstrich",
        kind="openai-chat",
        base_url="http://127.0.0.1:9/v1///",
        models_url=None,
        vendor=None,
        api_key="",
    )
    assert provider.base_url == "http://127.0.0.1:9/v1"


async def test_create_provider_refuses_a_half_configured_endpoint(
    user: User, session: AsyncSession
) -> None:
    """The gate runs before any row exists: the refusal leaves nothing behind."""
    with pytest.raises(ProviderProvisionRefusedError):
        await create_provider(
            session,
            OWNER,
            name="Klar",
            kind="openai-chat",
            base_url=PUBLIC_HTTP,
            models_url=None,
            vendor=None,
            api_key=SECRET,
        )
    await session.commit()  # nothing to commit
    async with Session() as fresh:
        assert await _count(fresh, LLMProvider) == 0


async def test_create_provider_refuses_when_no_key_store_exists(
    user: User, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key tier that refuses aborts the create: the caller's rollback leaves no row.

    The refusal propagates after the flush, so the row exists only inside the
    caller's transaction — the caller rolls back (or abandons the session),
    never commits, and nothing a reader could see ever landed.
    """
    import app.kernel.llm.provision as provision

    def dead_store(provider_id: UUID, plaintext: str) -> str:
        raise NoKeyStoreError("no OS keychain is available and NARRE_SECRET_KEY is not set")

    monkeypatch.setattr(provision, "save_key", dead_store)
    with pytest.raises(NoKeyStoreError):
        await create_provider(
            session,
            OWNER,
            name="Kaputt",
            kind="openai-chat",
            base_url=REMOTE,
            models_url=None,
            vendor=None,
            api_key=SECRET,
        )
    await session.rollback()  # the caller's move on any failure after the flush
    async with Session() as fresh:
        assert await _count(fresh, LLMProvider) == 0


async def test_the_key_is_stored_before_the_row_is_visible(
    user: User, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """save_key runs on the flushed row while no reader outside can see the row yet.

    The spy proves the order: by the time save_key ran the row was flushed
    (the keychain entry names its id) and still invisible to a second
    connection — the reverse order would let a visible row point at a key
    that was never written.
    """
    import app.kernel.llm.provision as provision

    calls: list[UUID] = []
    real_save = provision.save_key

    def spy(provider_id: UUID, plaintext: str) -> str:
        calls.append(provider_id)
        return real_save(provider_id, plaintext)

    monkeypatch.setattr(provision, "save_key", spy)
    provider = await create_provider(
        session,
        OWNER,
        name="Vendor",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    assert calls == [provider.id]  # save_key ran, on the flushed row's id
    async with Session() as fresh:
        assert await fresh.get(LLMProvider, provider.id) is None  # still invisible

    await session.commit()
    async with Session() as fresh:
        assert await fresh.get(LLMProvider, provider.id) is not None


async def test_create_default_profile_marks_the_one_default(
    user: User, session: AsyncSession
) -> None:
    """The profile rides the provider, carries the model string, and is the default."""
    provider = await create_provider(
        session,
        OWNER,
        name="Vendor",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    profile = await create_default_profile(
        session, OWNER, provider, name="Verbindung", model="vendor-max"
    )
    assert profile.is_default is True
    assert profile.provider_id == provider.id
    assert profile.model == "vendor-max"

    await session.commit()
    async with Session() as fresh:
        row = await fresh.get(ProviderProfile, profile.id)
        assert row is not None
        assert row.is_default is True
        assert row.provider_id == provider.id


async def test_a_second_default_refuses_at_the_partial_unique_index(
    user: User, session: AsyncSession
) -> None:
    """The database is the race guard: two defaults cannot both flush."""
    provider = await create_provider(
        session,
        OWNER,
        name="Erster",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    await create_default_profile(session, OWNER, provider, name="Erste", model="m")
    other = await create_provider(
        session,
        OWNER,
        name="Zweiter",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    with pytest.raises(IntegrityError):
        await create_default_profile(session, OWNER, other, name="Zweite", model="m")
    await session.rollback()


async def test_erase_provisioned_key_erases_the_rollback_secret(
    user: User, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The erase is the one non-transactional side effect; the kernel names it."""
    import app.kernel.llm.provision as provision

    erased: list[UUID] = []

    def spy_erase(provider_id: UUID) -> None:
        erased.append(provider_id)

    monkeypatch.setattr(provision, "erase_key", spy_erase)
    provider = await create_provider(
        session,
        OWNER,
        name="Vendor",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    erase_provisioned_key(provider.id)
    assert erased == [provider.id]


async def test_erase_provisioned_key_is_quiet_in_the_fernet_tier(
    user: User, session: AsyncSession
) -> None:
    """No keychain entry exists behind a Fernet column: the erase stays quiet."""
    provider = await create_provider(
        session,
        OWNER,
        name="Vendor",
        kind="openai-chat",
        base_url=REMOTE,
        models_url=None,
        vendor=None,
        api_key=SECRET,
    )
    await session.commit()
    erase_provisioned_key(provider.id)  # must not raise
    async with Session() as fresh:
        row = await fresh.get(LLMProvider, provider.id)
        assert row is not None
        assert load_key(row.id, row.api_key) == SECRET  # the column is untouched


# The by-value probe: one short completion from the values, nothing stored.


async def test_a_probe_answers_green_against_a_serving_endpoint() -> None:
    """The values build the adapter, one completion runs, the outcome is green."""
    with chat_vendor() as vendor:
        outcome = await probe_provider(
            kind="openai-chat", base_url=vendor.base_url, api_key=SECRET, model="vendor-max"
        )
    assert outcome.ok is True
    assert outcome.error is None
    assert outcome.latency_ms >= 0
    [request] = vendor.received
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["authorization"] == f"Bearer {SECRET}"
    assert request["body"]["model"] == "vendor-max"
    assert request["body"].get("max_tokens") == 4_096


async def test_a_probe_against_a_dead_endpoint_answers_red() -> None:
    """A probe that cannot reach the endpoint is a failed outcome, not an exception."""
    outcome = await probe_provider(
        kind="openai-chat", base_url=LOCAL, api_key=None, model="vendor-max"
    )
    assert outcome.ok is False
    assert outcome.error
    assert outcome.latency_ms >= 0


async def test_a_probe_of_a_refusing_endpoint_answers_red_by_name() -> None:
    """A 401 from the endpoint maps to the contract's credential refusal."""
    with chat_vendor() as vendor:
        vendor.refuse_requests()
        outcome = await probe_provider(
            kind="openai-chat", base_url=vendor.base_url, api_key="wrong", model="vendor-max"
        )
    assert outcome.ok is False
    assert outcome.error


async def test_a_probe_with_a_key_and_no_key_store_names_the_remedy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A carried key with nowhere to store it is a probe problem, not a refusal.

    The wizard says it at the probe (keychain or ``NARRE_SECRET_KEY``), so the
    user fixes the environment before provisioning — whose 503 stays the race
    guard for a store that vanishes between probe and commit.
    """
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)  # NARRE_KEYRING=off from the fixture
    outcome = await probe_provider(kind="openai-chat", base_url=LOCAL, api_key=SECRET, model="m")
    assert outcome.ok is False
    assert outcome.error is not None
    assert "NARRE_SECRET_KEY" in outcome.error
    assert "keychain" in outcome.error


async def test_a_probe_without_a_key_is_unaffected_by_the_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A local endpoint and no key store nothing, so no store is needed."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
    with chat_vendor() as vendor:
        outcome = await probe_provider(
            kind="openai-chat", base_url=vendor.base_url, api_key=None, model="vendor-max"
        )
    assert outcome.ok is True


async def test_the_probe_refuses_a_half_configured_endpoint_by_name() -> None:
    """The gate runs first: the 422 shape the settings router translates."""
    with pytest.raises(ProviderProvisionRefusedError) as refused:
        await probe_provider(kind="openai-chat", base_url=PUBLIC_HTTP, api_key=SECRET, model="m")
    assert refused.value.fields == ("base_url",)
    assert refused.value.cleartext_fields == ("base_url",)


async def test_a_probe_stores_no_rows(user: User, session: AsyncSession) -> None:
    """Green probe, empty tables: no provider, no profile, no audit row."""
    with chat_vendor() as vendor:
        outcome = await probe_provider(
            kind="openai-chat", base_url=vendor.base_url, api_key=SECRET, model="vendor-max"
        )
    assert outcome.ok is True
    async with Session() as fresh:
        assert await _count(fresh, LLMProvider) == 0
        assert await _count(fresh, ProviderProfile) == 0
        assert await _count(fresh, LlmUsageDaily) == 0
        assert await _count(fresh, LlmAttemptKey) == 0


async def test_value_built_and_profile_built_adapters_are_one_construction(
    user: User, session: AsyncSession
) -> None:
    """The probe's adapter and from_profile's are the same construction, field for field."""
    with chat_vendor() as vendor:
        provider = await create_provider(
            session,
            OWNER,
            name="Vendor",
            kind="openai-chat",
            base_url=vendor.base_url,
            models_url=None,
            vendor="vendor",
            api_key=SECRET,
        )
        profile = await create_default_profile(
            session, OWNER, provider, name="Verbindung", model="vendor-max"
        )
        resolved = from_profile(profile, provider)
        value_built = adapter_for(
            kind="openai-chat", base_url=vendor.base_url, api_key=SECRET, model="vendor-max"
        )
    assert isinstance(resolved.provider, OpenAIChatProvider)
    assert isinstance(value_built, OpenAIChatProvider)
    assert resolved.provider.base_url == value_built.base_url == vendor.base_url
    assert resolved.provider.model == value_built.model == "vendor-max"
    assert resolved.provider.api_key == value_built.api_key == SECRET


async def test_adapter_for_refuses_an_unknown_kind() -> None:
    """An unknown kind has no adapter: the construction refuses by name."""
    with pytest.raises(UnknownProviderKindError, match="unknown kind"):
        adapter_for(kind="mistral", base_url=REMOTE, api_key=SECRET, model="m")


# The orphaned-key window: a failure between save_key and the return erases.


class _MemoryKeyring(KeyringBackend):
    """The keychain stand-in: entries in a dict, so the erase is observable."""

    @properties.classproperty
    def priority(cls) -> float:  # noqa: N805  keyring's class-property idiom
        return 1.0

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self.entries[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self.entries.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.entries:
            raise KeyringError(f"no entry for {username}")
        del self.entries[(service, username)]


@pytest.fixture
def memory_keyring(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_MemoryKeyring]:
    """The keychain tier for one test, then the real backend back."""
    monkeypatch.setenv("NARRE_KEYRING", "on")  # the autouse fixture turned it off
    original = keyring.get_keyring()
    backend = _MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(original)


async def test_a_failure_after_save_key_erases_the_orphaned_key(
    user: User,
    session: AsyncSession,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure between save_key and the return cannot orphan the entry.

    The caller learns the provider id only when create_provider returns, so
    the function itself owns the window: the store and the row update are
    one pair, and the update's failure erases the stored key before
    re-raising.
    """
    from app.kernel.llm.repositories import ProviderRepository

    def dead_update(
        self: ProviderRepository, provider: LLMProvider, **fields: object
    ) -> LLMProvider:
        raise RuntimeError("the row update died after the store")

    monkeypatch.setattr(ProviderRepository, "update", dead_update)
    with pytest.raises(RuntimeError, match="the row update died"):
        await create_provider(
            session,
            OWNER,
            name="Orphan",
            kind="openai-chat",
            base_url=REMOTE,
            models_url=None,
            vendor=None,
            api_key=SECRET,
        )
    await session.rollback()
    assert memory_keyring.entries == {}  # nothing orphaned behind the failure
    async with Session() as fresh:
        assert await _count(fresh, LLMProvider) == 0
