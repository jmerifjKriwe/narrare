"""The resolution cascade: which provider serves one task for one user.

Five tiers, first hit wins: the task's own assignment, an assignment standing
in for the task's capability segment, the user's default model, the
environment (``NARRE_LLM_PROVIDER``), the fake. The fake serves only under the
development switch ``NARRE_ALLOW_FAKE=1`` — whether it comes from the
environment floor or from a stored row; without the switch and with no other
tier, resolution returns ``None``. A model resolves through its provider: the
model row names the provider and the model string, the provider row carries
kind, endpoint, key and vendor. The resolved structure is also the audit's fact
sheet — kind, model, profile id, and the numeric tunables the model stored or
the catalog knows under the provider's vendor — so the per-call row names the
configuration that served it, and a provider whose key its tier can no longer
produce refuses by name before any call runs.
"""

from collections.abc import AsyncIterator  # noqa: TC003
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm import catalog
from app.kernel.llm.anthropic_messages import AnthropicMessagesProvider
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.catalog import ModelInfo
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    UnknownProviderKindError,
    Usage,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.models import (
    CUSTOM_OUTPUT_PROFILE,
    DEFAULT_OUTPUT_PROFILE,
    OUTPUT_PROFILES,
    ProviderProfile,
)
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.provision import ProviderProvisionRefusedError
from app.kernel.llm.repositories import AssignmentRepository, ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import (
    AI_DISABLED,
    ANTHROPIC_DEFAULT_BASE_URL,
    KNOWN_TASK_KEYS,
    AiDisabled,
    ResolvedProvider,
    environment_provider,
    from_profile,
    require_provider,
    resolve_provider,
)
from app.kernel.secrets import KeyUnavailableError, save_key

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

OWNER = uuid4()
OTHER = uuid4()
REMOTE = "https://api.vendor.example/v1"
LOCAL = "http://127.0.0.1:9/v1"

ACME = ModelInfo(
    context_window=100_000,
    max_output_tokens=4_096,
    input_price_per_mtok=3.0,
    output_price_per_mtok=15.0,
    supports_json_schema=True,
    supports_tools=True,
    supports_vision=False,
)


@pytest.fixture
async def two_users(empty_tables: None, schema: None) -> None:
    """Two seeded users: one owns the rows, the other proves the isolation."""
    await seed_user(OWNER)
    await seed_user(OTHER)


async def _fake_profile(
    session: AsyncSession,
    user_id: UUID,
    *,
    name: str,
    model: str | None = None,
    is_default: bool = False,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    temperature: float | None = None,
    request_timeout: float | None = None,
    vendor: str | None = None,
) -> ProviderProfile:
    """One fake model of the user's, with its own fake provider, uncommitted.

    A model never travels without its provider row: the write gate refuses a
    model whose provider is not the user's, so the tests seed the pair the
    way the surface stores it.
    """
    provider = await ProviderRepository(session, user_id).create(
        name=name, kind="fake", vendor=vendor
    )
    return await ProfileRepository(session, user_id).create(
        name=name,
        provider_id=provider.id,
        model=model,
        is_default=is_default,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
        request_timeout=request_timeout,
    )


async def _real_profile(
    session: AsyncSession,
    user_id: UUID,
    *,
    name: str,
    model: str = "acme/turbo-3",
    is_default: bool = False,
) -> ProviderProfile:
    """One keyless local openai-chat model: a kind that serves without the switch.

    The local endpoint needs no key, so building the adapter never touches the
    secret store — the test only needs a candidate the cascade may honestly
    choose after a skipped fake.
    """
    provider = await ProviderRepository(session, user_id).create(
        name=name, kind="openai-chat", base_url=LOCAL
    )
    return await ProfileRepository(session, user_id).create(
        name=name, provider_id=provider.id, model=model, is_default=is_default
    )


async def _resolve(user_id: UUID, task_key: str) -> ResolvedProvider:
    """Resolve on a session of the test's own, the way every caller does.

    The suite's switch makes a provider available everywhere these tests ask
    for one; the honest ``None`` outcome is asserted where it belongs, through
    :func:`resolve_provider` itself.
    """
    async with Session() as session:
        resolved = await resolve_provider(session, user_id, task_key)
    assert isinstance(resolved, ResolvedProvider)
    return resolved


def test_the_known_task_keys_are_the_six_capability_tasks() -> None:
    """Verify the constant Task 4 validates assignments against."""
    assert KNOWN_TASK_KEYS == (
        "writing.continuation",
        "writing.rewrite",
        "chat.ask",
        "knowledge.extract-entities",
        "knowledge.check-consistency",
        "settings.test",
    )


@pytest.mark.usefixtures("two_users")
async def test_exact_beats_prefix_beats_default() -> None:
    """The task's own assignment wins, then the segment's, then the default."""
    async with Session() as session:
        default = await _fake_profile(
            session, OWNER, name="Default", model="default-model", is_default=True
        )
        prefix = await _fake_profile(session, OWNER, name="Prefix", model="prefix-model")
        exact = await _fake_profile(session, OWNER, name="Exact", model="exact-model")
        assignments = AssignmentRepository(session, OWNER)
        # A sibling task's assignment stands in for the whole writing segment.
        await assignments.set("writing.revision", prefix.id)
        await assignments.set("writing.continuation", exact.id)
        await session.commit()

    resolved = await _resolve(OWNER, "writing.continuation")
    assert (resolved.profile_id, resolved.model) == (exact.id, "exact-model")

    async with Session() as session:
        await AssignmentRepository(session, OWNER).clear("writing.continuation")
        await session.commit()
    resolved = await _resolve(OWNER, "writing.continuation")
    assert (resolved.profile_id, resolved.model) == (prefix.id, "prefix-model")

    async with Session() as session:
        await AssignmentRepository(session, OWNER).clear("writing.revision")
        await session.commit()
    resolved = await _resolve(OWNER, "writing.continuation")
    assert (resolved.profile_id, resolved.model) == (default.id, "default-model")


@pytest.mark.usefixtures("two_users")
async def test_the_bare_key_and_other_segments_never_stand_in() -> None:
    """An assignment on ``writing`` itself or on ``chat.ask`` serves no writing task."""
    async with Session() as session:
        default = await _fake_profile(
            session, OWNER, name="Default", model="default-model", is_default=True
        )
        elsewhere = await _fake_profile(session, OWNER, name="Elsewhere", model="other-model")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("writing", elsewhere.id)  # the bare key: for_task's own
        await assignments.set("chat.ask", elsewhere.id)  # another capability's segment
        await session.commit()

    resolved = await _resolve(OWNER, "writing.continuation")
    assert (resolved.profile_id, resolved.model) == (default.id, "default-model")


@pytest.mark.usefixtures("two_users")
async def test_a_deleted_models_assignment_falls_back_to_the_default() -> None:
    """Deleting an assigned non-default model drops its tasks down the cascade."""
    async with Session() as session:
        default = await _fake_profile(
            session, OWNER, name="Default", model="default-model", is_default=True
        )
        doomed = await _fake_profile(session, OWNER, name="Doomed", model="doomed-model")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", doomed.id)
        await session.commit()
        # The database cascades the assignment with the model (Task 1's pin);
        # the resolver must then fall through without a sound.
        await ProfileRepository(session, OWNER).delete(doomed)
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.model) == (default.id, "default-model")


@pytest.mark.usefixtures("two_users")
async def test_a_delete_models_point_at_is_refused_and_the_assignment_survives() -> None:
    """The RESTRICT backstop keeps the assigned pair intact.

    The old cascade took a provider's models — and with them the task's
    assignment — off the table in one delete; the delete is refused now,
    and what the task pointed at keeps serving. The fall-through for a
    model that is really gone is the deleted-assignment test above.
    """
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        kept_provider = await providers.create(name="Kept provider", kind="fake")
        serving = await ProfileRepository(session, OWNER).create(
            name="Serving", provider_id=kept_provider.id, model="serving-model"
        )
        await _fake_profile(session, OWNER, name="Default", model="default-model", is_default=True)
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", serving.id)
        await session.commit()

        # The id rides the assert below; the rollback expires the row.
        serving_id = serving.id
        # The delete flushes the DELETE: that is where RESTRICT refuses.
        with pytest.raises(IntegrityError):
            await providers.delete(kept_provider)
        await session.rollback()

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.model) == (serving_id, "serving-model")


@pytest.mark.usefixtures("empty_tables")
async def test_without_models_the_environment_tier_serves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``openai-compatible`` resolves as the alias it is: kind openai-chat, env facts."""
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_MODEL", "acme/turbo-3")
    monkeypatch.setenv("NARRE_LLM_BASE_URL", REMOTE)
    monkeypatch.setenv("NARRE_LLM_API_KEY", "sk-env")

    resolved = await _resolve(OWNER, "chat.ask")

    assert resolved.profile_id is None
    # The alias names the adapter; the audit's kind column records the kind.
    assert resolved.kind == "openai-chat"
    assert resolved.model == "acme/turbo-3"
    assert resolved.base_url == REMOTE
    assert resolved.api_key == "sk-env"
    assert isinstance(resolved.provider, OpenAIChatProvider)
    from app.kernel.network import endpoint_origin

    def origin(value: str | None) -> str:
        if value is None:
            monkeypatch.delenv("NARRE_LLM_BASE_URL", raising=False)
        else:
            monkeypatch.setenv("NARRE_LLM_BASE_URL", value)
        env = environment_provider()
        assert env is not None
        return endpoint_origin(env.base_url or "")

    assert origin(None) == origin("") == "https://api.openai.com"
    assert origin("https://gateway.example/v1/") == "https://gateway.example"


@pytest.mark.usefixtures("empty_tables")
@pytest.mark.parametrize("name", [None, ""])
async def test_without_models_and_environment_nothing_serves(
    monkeypatch: pytest.MonkeyPatch, name: str | None
) -> None:
    """No models, no environment name and no switch: no tier serves.

    An unset and a blank name are one state — a cleared Unraid field arrives as
    ``""`` — and neither is a request for the fake. The switch must be off for
    this honest state; with it set the fake is the development floor.
    """
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    if name is None:
        monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("NARRE_LLM_PROVIDER", name)
    async with Session() as session:
        assert await resolve_provider(session, OWNER, "writing.continuation") is None
    assert environment_provider() is None


async def _set_ai_disabled(user_id: UUID, *, disabled: bool) -> None:
    """Flip the user's own switch on a session of the test's own."""
    async with Session() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.ai_disabled = disabled
        await session.commit()


@pytest.mark.usefixtures("two_users")
async def test_a_disabled_user_resolves_the_sentinel_before_any_tier() -> None:
    """The switch outranks every tier: a stored default model changes nothing.

    The sentinel is neither ``None`` (nothing serves — the missing-model
    answer) nor a provider, so a call site that consumes it as one or
    dismisses it as the other fails loudly instead of calling out.
    """
    async with Session() as session:
        await _fake_profile(session, OWNER, name="Default", model="m", is_default=True)
        await session.commit()
    await _set_ai_disabled(OWNER, disabled=True)

    async with Session() as session:
        resolved = await resolve_provider(session, OWNER, "writing.continuation")

    assert isinstance(resolved, AiDisabled)
    assert resolved is AI_DISABLED


@pytest.mark.usefixtures("two_users")
async def test_a_disabled_user_is_refused_by_the_new_code() -> None:
    """``require_provider`` maps the sentinel to ``ai-disabled``, by name."""
    async with Session() as session:
        await _fake_profile(session, OWNER, name="Default", model="m", is_default=True)
        await session.commit()
    await _set_ai_disabled(OWNER, disabled=True)

    async with Session() as session:
        with pytest.raises(NotConfiguredError) as refused:
            await require_provider(session, OWNER, "writing.continuation")

    assert refused.value.code is ErrorCode.AI_DISABLED
    # The exception text is the code when no detail rides: the sentence the
    # job lanes and logs read is the wire's own name.
    assert str(refused.value) == "ai-disabled"


@pytest.mark.usefixtures("two_users")
async def test_nothing_serving_keeps_the_missing_model_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two refusals stay distinct: no tier at all is still the old code.

    The switch is off (the suite's own floor would serve the fake), no model
    is stored and no environment name stands: the cascade answers ``None``,
    and ``require_provider`` refuses with ``llm-not-configured`` — not the
    new code, which names a choice, not an absence.
    """
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)

    async with Session() as session:
        with pytest.raises(NotConfiguredError) as refused:
            await require_provider(session, OWNER, "writing.continuation")

    assert refused.value.code is ErrorCode.LLM_NOT_CONFIGURED


@pytest.mark.usefixtures("two_users")
async def test_a_user_who_never_answered_resolves_the_cascade() -> None:
    """The column's default: a seeded user without an answer has AI on."""
    async with Session() as session:
        user = await session.get(User, OWNER)
        assert user is not None
        assert user.ai_disabled is False


@pytest.mark.usefixtures("two_users")
async def test_a_stored_fake_row_serves_only_under_the_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored fake row is never grandfathered: without the switch it serves nothing."""
    async with Session() as session:
        profile = await _fake_profile(session, OWNER, name="Stored fake", is_default=True)
        await session.commit()

    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with Session() as session:
        assert await resolve_provider(session, OWNER, "writing.continuation") is None

    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    resolved = await _resolve(OWNER, "writing.continuation")
    assert resolved is not None
    assert isinstance(resolved.provider, FakeProvider) and resolved.kind == "fake"
    # The stored row itself served, not merely the environment floor.
    assert resolved.profile_id == profile.id


@pytest.mark.usefixtures("two_users")
async def test_a_stale_fake_exact_assignment_falls_through_to_the_real_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fake exact tier the switch refuses is skipped, not the cascade's end."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with Session() as session:
        real = await _real_profile(session, OWNER, name="Real", is_default=True)
        fake = await _fake_profile(session, OWNER, name="Stale", model="stale-model")
        await AssignmentRepository(session, OWNER).set("chat.ask", fake.id)
        await session.commit()
        real_id = real.id

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.kind) == (real_id, "openai-chat")


@pytest.mark.usefixtures("two_users")
async def test_a_stale_fake_segment_assignment_falls_through_to_the_real_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fake segment stand-in is skipped too: the real default still serves."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with Session() as session:
        real = await _real_profile(session, OWNER, name="Real", is_default=True)
        fake = await _fake_profile(session, OWNER, name="Stale", model="stale-model")
        await AssignmentRepository(session, OWNER).set("chat.revision", fake.id)
        await session.commit()
        real_id = real.id

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.kind) == (real_id, "openai-chat")


@pytest.mark.usefixtures("two_users")
async def test_a_stale_fake_exact_falls_through_to_a_real_segment_assignment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exact fake is skipped, and the real segment assignment serves before
    the default is consulted."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with Session() as session:
        await _real_profile(session, OWNER, name="Fallback", is_default=True)
        segment = await _real_profile(session, OWNER, name="Segment")
        fake = await _fake_profile(session, OWNER, name="Stale", model="stale-model")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", fake.id)
        await assignments.set("chat.revision", segment.id)
        await session.commit()
        segment_id = segment.id

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.kind) == (segment_id, "openai-chat")


@pytest.mark.usefixtures("two_users")
async def test_a_stale_fake_default_falls_through_to_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fake default the switch refuses does not shadow a real env tier."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_MODEL", "acme/turbo-3")
    monkeypatch.setenv("NARRE_LLM_BASE_URL", REMOTE)
    monkeypatch.setenv("NARRE_LLM_API_KEY", "sk-env")
    async with Session() as session:
        await _fake_profile(session, OWNER, name="Stale default", is_default=True)
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.profile_id, resolved.kind, resolved.model) == (
        None,
        "openai-chat",
        "acme/turbo-3",
    )


@pytest.mark.usefixtures("two_users")
async def test_fake_everywhere_and_no_environment_serves_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every fake tier is skipped, and with no env name the honest answer is None."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with Session() as session:
        await _fake_profile(session, OWNER, name="Stale default", is_default=True)
        segment = await _fake_profile(session, OWNER, name="Stale segment", model="segment-model")
        exact = await _fake_profile(session, OWNER, name="Stale exact", model="exact-model")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.revision", segment.id)
        await assignments.set("chat.ask", exact.id)
        await session.commit()

    async with Session() as session:
        assert await resolve_provider(session, OWNER, "chat.ask") is None


def test_the_switch_restores_the_fake_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the switch set, no language-model choice still answers with the fake."""
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    resolved = environment_provider()
    assert resolved is not None
    assert isinstance(resolved.provider, FakeProvider) and (resolved.kind, resolved.model) == (
        "fake",
        "fake",
    )


@pytest.mark.usefixtures("empty_tables")
def test_an_unknown_environment_name_refuses_loudly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mistyped NARRE_LLM_PROVIDER refuses by name, as the process-wide choice did."""
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "nonsense")
    with pytest.raises(RuntimeError, match="unknown LLM provider"):
        environment_provider()


@pytest.mark.usefixtures("two_users")
async def test_two_users_with_different_defaults_resolve_to_their_own() -> None:
    """Per-user isolation: each user's default serves their tasks, never the other's."""
    async with Session() as session:
        mine = await _fake_profile(
            session, OWNER, name="Owner's", model="owner-model", is_default=True
        )
        theirs = await _fake_profile(
            session, OTHER, name="Other's", model="other-model", is_default=True
        )
        await session.commit()

    owner_resolved = await _resolve(OWNER, "chat.ask")
    other_resolved = await _resolve(OTHER, "chat.ask")
    assert (owner_resolved.profile_id, owner_resolved.model) == (mine.id, "owner-model")
    assert (other_resolved.profile_id, other_resolved.model) == (theirs.id, "other-model")


@pytest.mark.usefixtures("two_users")
async def test_a_fake_profile_carries_its_model_through() -> None:
    """A fake model's string is free text: ignored for answering, carried to the facts."""
    async with Session() as session:
        profile = await _fake_profile(
            session, OWNER, name="Ghost", model="ghost-writer", is_default=True
        )
        await session.commit()

    resolved = await _resolve(OWNER, "writing.continuation")
    assert isinstance(resolved.provider, FakeProvider)
    assert resolved.kind == "fake"
    assert resolved.model == "ghost-writer"
    assert resolved.profile_id == profile.id


@pytest.mark.usefixtures("two_users")
async def test_a_model_resolves_through_its_provider() -> None:
    """The model's provider carries kind, endpoint and vendor — the model only names it.

    The model row says which provider serves and what to ask it for; the
    provider row says how. The catalog prices the model under the provider's
    vendor (``opencode-go/glm-5.3-flash``), so the resolved fact sheet is the
    vendored one, not a guess from the bare model string.
    """
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(
            name="P", kind="openai-chat", base_url=LOCAL, vendor="opencode-go"
        )
        await ProfileRepository(session, OWNER).create(
            name="M", provider_id=provider.id, model="glm-5.3-flash"
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.kind == "openai-chat"
    assert resolved.base_url == LOCAL
    assert isinstance(resolved.provider, OpenAIChatProvider)
    assert resolved.info is not None
    assert resolved.info.context_window == 1_000_000


@pytest.mark.usefixtures("two_users")
async def test_the_same_model_is_priced_per_provider() -> None:
    """Two providers serving one model price it under their own vendor tier.

    The catalog keys its fact sheets by ``vendor/model``, and the vendor tier
    is the first lookup — so the identical model string carries different
    windows per provider. OpenRouter spells this model with its own path
    segment (``openrouter/z-ai/glm-5.3-flash``), which is the id its users
    type; opencode's flat id needs no segment.
    """
    async with Session() as session:
        opencode_model = await _fake_profile(
            session, OWNER, name="Opencode", model="glm-5.3-flash", vendor="opencode"
        )
        openrouter_model = await _fake_profile(
            session, OWNER, name="Openrouter", model="z-ai/glm-5.3-flash", vendor="openrouter"
        )
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", opencode_model.id)
        await assignments.set("knowledge.extract-entities", openrouter_model.id)
        await session.commit()

    opencode_resolved = await _resolve(OWNER, "chat.ask")
    openrouter_resolved = await _resolve(OWNER, "knowledge.extract-entities")
    assert opencode_resolved.info is not None
    assert openrouter_resolved.info is not None
    assert opencode_resolved.info.context_window == 1_000_000
    assert openrouter_resolved.info.context_window == 1_048_576


@pytest.mark.usefixtures("two_users")
async def test_an_openai_chat_model_resolves_its_endpoint_and_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The provider's endpoint serves, and its key loads from the tier that stored it."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(name="Hosted", kind="openai-chat", base_url=REMOTE)
        await providers.update(provider, api_key=save_key(provider.id, "sk-provider"))
        profile = await ProfileRepository(session, OWNER).create(
            name="Hosted model",
            provider_id=provider.id,
            model="acme/turbo-3",
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.profile_id == profile.id
    assert (resolved.kind, resolved.model, resolved.base_url) == (
        "openai-chat",
        "acme/turbo-3",
        REMOTE,
    )
    assert resolved.api_key == "sk-provider"
    assert isinstance(resolved.provider, OpenAIChatProvider)


@pytest.mark.usefixtures("two_users")
async def test_an_anthropic_model_resolves_its_endpoint_and_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The anthropic branch builds its adapter from the same rows openai-chat uses."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(name="Anthropic", kind="anthropic", base_url=REMOTE)
        await providers.update(provider, api_key=save_key(provider.id, "sk-ant-provider"))
        profile = await ProfileRepository(session, OWNER).create(
            name="Claude", provider_id=provider.id, model="claude-sonnet-4-5"
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.profile_id == profile.id
    assert (resolved.kind, resolved.model, resolved.base_url) == (
        "anthropic",
        "claude-sonnet-4-5",
        REMOTE,
    )
    assert resolved.api_key == "sk-ant-provider"
    assert isinstance(resolved.provider, AnthropicMessagesProvider)


@pytest.mark.usefixtures("two_users")
async def test_an_anthropic_row_without_an_endpoint_names_the_vendor_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A base-url-less anthropic row still resolves — to the Messages wire's home.

    The settings gate refuses the endpoint-less write, so the row is reachable
    only by repair SQL; resolution answers with the vendor default the same
    way an endpoint-less openai-chat row would answer with OpenAI's.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(name="Anthropic", kind="anthropic")
        await providers.update(provider, api_key=save_key(provider.id, "sk-ant-default"))
        await ProfileRepository(session, OWNER).create(
            name="Claude", provider_id=provider.id, model="claude-sonnet-4-5"
        )
        await session.commit()

    from app.kernel.network import endpoint_origin

    resolved = await _resolve(OWNER, "chat.ask")
    assert isinstance(resolved.provider, AnthropicMessagesProvider)
    assert resolved.base_url == ANTHROPIC_DEFAULT_BASE_URL
    assert endpoint_origin(resolved.base_url or "") == "https://api.anthropic.com"
    assert resolved.api_key == "sk-ant-default"


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("HTTPS://API.Example.COM:443/v1", "https://api.example.com"),
        ("https://api.example.com./v1", "https://api.example.com"),
        ("http://[::1]:8080/v1", "http://[::1]:8080"),
        ("https://bücher.example/v1", "https://bücher.example"),
        ("https://xn--bcher-kva.example/v1", "https://bücher.example"),
        ("", None),
        ("https:///v1", None),
    ],
)
def test_endpoint_origin(url: str, origin: str | None) -> None:
    from app.kernel.network import endpoint_origin

    if origin is None:
        with pytest.raises(ValueError):
            endpoint_origin(url)
    else:
        assert endpoint_origin(url) == origin


@pytest.mark.usefixtures("two_users")
async def test_the_resolved_repr_never_carries_the_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dataclass repr drops the key even when one is loaded.

    The generated repr is what a debug log, a failed assertion, or a debugger
    would print; the key is the one field that must never land in any of
    them, so the field itself is excluded — while the facts a caller debugs
    for (kind, model, profile, endpoint) still render.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(name="Hosted", kind="openai-chat", base_url=REMOTE)
        await providers.update(provider, api_key=save_key(provider.id, "sk-never-repr"))
        await ProfileRepository(session, OWNER).create(
            name="Hosted model",
            provider_id=provider.id,
            model="acme/turbo-3",
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.api_key == "sk-never-repr"  # the carrier holds it; the repr must not
    text = repr(resolved)
    assert "api_key" not in text
    assert "sk-never-repr" not in text
    assert resolved.kind in text
    assert resolved.model in text
    assert str(resolved.profile_id) in text
    assert REMOTE in text


@pytest.mark.usefixtures("two_users")
async def test_a_local_openai_chat_model_without_a_key_resolves_keyless() -> None:
    """The settings gate allows a local endpoint without a key; none is loaded.

    An empty ``api_key`` column normally names the keyring tier; without a
    hint there was never a key at all, and a local endpoint does not need
    one — the adapter sends no Authorization header without a key.
    """
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(
            name="Lokal", kind="openai-chat", base_url="http://127.0.0.1:11434/v1"
        )
        await ProfileRepository(session, OWNER).create(
            name="Lokal model", provider_id=provider.id, model="llama3"
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert isinstance(resolved.provider, OpenAIChatProvider)
    # No key was ever stored: the resolved carrier says "no key" (None), the
    # same absence the fake tier reports, and the adapter sends no header.
    assert (resolved.base_url, resolved.api_key) == ("http://127.0.0.1:11434/v1", None)


@pytest.mark.usefixtures("two_users")
async def test_a_provider_whose_key_is_lost_refuses_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """KeyUnavailableError propagates out of resolution, naming the provider id."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        provider = await ProviderRepository(session, OWNER).create(
            name="Broken",
            kind="openai-chat",
            base_url=REMOTE,
            # Ciphertext another NARRE_SECRET_KEY made: undecryptable on purpose.
            api_key="gAAAAABlindtext-not-what-this-key-encrypted",
        )
        await ProfileRepository(session, OWNER).create(
            name="Broken model",
            provider_id=provider.id,
            model="acme/turbo-3",
        )
        await session.commit()

    with pytest.raises(KeyUnavailableError, match=str(provider.id)):
        await _resolve(OWNER, "chat.ask")


@pytest.mark.usefixtures("two_users")
async def test_from_profile_refuses_a_keyed_suffix_named_stored_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy row saved before the strict rule: resolution refuses by name
    instead of sending the stored key over cleartext http."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(
            name="Legacy", kind="openai-chat", base_url="http://ollama.lan:11434/v1"
        )
        column = save_key(provider.id, "sk-test-secret")
        await providers.update(provider, api_key=column, api_key_hint="cret")
        profile = await ProfileRepository(session, OWNER).create(
            name="Legacy model", provider_id=provider.id, model="m"
        )
        with pytest.raises(ProviderProvisionRefusedError) as refused:
            from_profile(profile, provider)
    assert refused.value.cleartext_fields == ("base_url",)


@pytest.mark.usefixtures("two_users")
async def test_from_profile_serves_a_keyed_private_ip_stored_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The homelab layout that stays: a private IP literal with a key serves."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(
            name="Homelab", kind="openai-chat", base_url="http://192.168.1.42:11434/v1"
        )
        column = save_key(provider.id, "sk-test-secret")
        await providers.update(provider, api_key=column, api_key_hint="cret")
        profile = await ProfileRepository(session, OWNER).create(
            name="Homelab model", provider_id=provider.id, model="m"
        )
        resolved = from_profile(profile, provider)
    assert isinstance(resolved.provider, OpenAIChatProvider)


@pytest.mark.usefixtures("two_users")
async def test_from_profile_serves_an_https_endpoint_with_a_suffix_named_models_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Completions never ride ``models_url``: a keyed https endpoint with a
    legacy suffix-named list URL still resolves for calls; discovery keeps
    vetting the list URL on its own path."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, OWNER)
        provider = await providers.create(
            name="Cloud",
            kind="openai-chat",
            base_url=REMOTE,
            models_url="http://lists.vendor.lan/v1/models",
        )
        column = save_key(provider.id, "sk-test-secret")
        await providers.update(provider, api_key=column, api_key_hint="cret")
        profile = await ProfileRepository(session, OWNER).create(
            name="Cloud model", provider_id=provider.id, model="m"
        )
        resolved = from_profile(profile, provider)
    assert isinstance(resolved.provider, OpenAIChatProvider)


@pytest.mark.usefixtures("two_users")
async def test_from_profile_refuses_an_unknown_provider_kind() -> None:
    """A provider row carrying an unknown kind refuses by name in from_profile."""
    async with Session() as session:
        provider = await ProviderRepository(session, OWNER).create(
            name="Mistral", kind="mistral", base_url=REMOTE
        )
        profile = await ProfileRepository(session, OWNER).create(
            name="Mistral model", provider_id=provider.id, model="mistral-large"
        )
        with pytest.raises(UnknownProviderKindError, match="unknown kind"):
            from_profile(profile, provider)


@pytest.mark.usefixtures("two_users")
async def test_the_resolver_merges_the_catalogs_tunables_with_the_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model's columns win; the catalog's fill the unset; unknown stays None."""
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/turbo-3": ACME})
    async with Session() as session:
        await _fake_profile(
            session, OWNER, name="Catalogued", model="acme/turbo-3", is_default=True
        )
        pinned = await _fake_profile(
            session,
            OWNER,
            name="Pinned",
            model="acme/turbo-3",
            context_window=8_192,
            max_output_tokens=512,
            temperature=0.7,
            request_timeout=30.0,
        )
        unknown = await _fake_profile(session, OWNER, name="Unknown", model="no-catalog-entry")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", pinned.id)
        await assignments.set("knowledge.check-consistency", unknown.id)
        await session.commit()

    catalogued = await _resolve(OWNER, "writing.continuation")
    assert (catalogued.context_window, catalogued.max_output_tokens) == (100_000, 4_096)
    assert (catalogued.temperature, catalogued.request_timeout) == (None, None)

    pinned_resolved = await _resolve(OWNER, "chat.ask")
    assert (pinned_resolved.context_window, pinned_resolved.max_output_tokens) == (8_192, 512)
    assert (pinned_resolved.temperature, pinned_resolved.request_timeout) == (0.7, 30.0)

    unknown_resolved = await _resolve(OWNER, "knowledge.check-consistency")
    assert (unknown_resolved.context_window, unknown_resolved.max_output_tokens) == (None, None)


@pytest.mark.usefixtures("two_users")
async def test_the_resolved_info_is_the_one_merge_of_catalog_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The carrier prices the call from its own facts; no consumer re-merges.

    A model's stored windows override the catalog's; a catalog-only model
    takes both from the catalog; an id no tier reaches carries no info at
    all. The audit and the job handlers read ``resolved.info``, so these are
    the facts their rows price with.
    """
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/turbo-3": ACME})
    async with Session() as session:
        await _fake_profile(
            session, OWNER, name="Catalogued", model="acme/turbo-3", is_default=True
        )
        pinned = await _fake_profile(
            session,
            OWNER,
            name="Pinned",
            model="acme/turbo-3",
            context_window=8_192,
            max_output_tokens=512,
        )
        unknown = await _fake_profile(session, OWNER, name="Unknown", model="no-catalog-entry")
        assignments = AssignmentRepository(session, OWNER)
        await assignments.set("chat.ask", pinned.id)
        await assignments.set("knowledge.check-consistency", unknown.id)
        await session.commit()

    catalogued = await _resolve(OWNER, "writing.continuation")
    assert catalogued.info == ACME
    assert (catalogued.context_window, catalogued.max_output_tokens) == (100_000, 4_096)

    pinned_resolved = await _resolve(OWNER, "chat.ask")
    assert pinned_resolved.info is not None
    assert (
        pinned_resolved.info.context_window,
        pinned_resolved.info.max_output_tokens,
    ) == (8_192, 512)
    assert (
        pinned_resolved.info.input_price_per_mtok,
        pinned_resolved.info.output_price_per_mtok,
    ) == (3.0, 15.0)

    unknown_resolved = await _resolve(OWNER, "knowledge.check-consistency")
    assert unknown_resolved.info is None
    assert (unknown_resolved.context_window, unknown_resolved.max_output_tokens) == (None, None)


@pytest.mark.usefixtures("two_users")
async def test_stored_tunables_survive_an_uncatalogued_model() -> None:
    """Merge edge: on a model no tier reaches, the model's stored values stand.

    The catalog contributes nothing here, so the stored columns are the only
    source — a model whose numbers came from its user keeps them instead of
    collapsing to NULL with the unknown model.
    """
    async with Session() as session:
        pinned = await _fake_profile(
            session,
            OWNER,
            name="Pinned-unknown",
            model="no-catalog-entry-for-this-test",
            context_window=8_192,
            max_output_tokens=256,
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.profile_id == pinned.id
    assert (resolved.context_window, resolved.max_output_tokens) == (8_192, 256)


@pytest.mark.usefixtures("two_users")
async def test_an_unknown_task_key_resolves_through_the_cascade() -> None:
    """Forward compatibility: a task key nobody lists still resolves."""
    async with Session() as session:
        default = await _fake_profile(
            session, OWNER, name="Default", model="default-model", is_default=True
        )
        await session.commit()

    resolved = await _resolve(OWNER, "brandnew.task")
    assert (resolved.profile_id, resolved.model) == (default.id, "default-model")


def test_the_output_profile_vocabulary_carries_the_named_targets() -> None:
    """The W8 vocabulary, pinned: four realistic targets, balanced the default.

    ``custom`` is not a dictionary entry — it is the name for an explicit
    number the assignment stores beside it.
    """
    assert OUTPUT_PROFILES == {
        "quick": 1_024,
        "balanced": 4_096,
        "long_texts": 12_288,
        "comprehensive": 32_768,
    }
    assert DEFAULT_OUTPUT_PROFILE == "balanced"
    assert CUSTOM_OUTPUT_PROFILE == "custom"
    assert "custom" not in OUTPUT_PROFILES


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize(("name", "target"), sorted(OUTPUT_PROFILES.items()))
async def test_each_named_profile_resolves_to_its_target(name: str, target: int) -> None:
    """A model without a stored ceiling invents none: the target stands as is."""
    async with Session() as session:
        profile = await _fake_profile(session, OWNER, name="Model", model="free-model")
        await AssignmentRepository(session, OWNER).set("chat.ask", profile.id, output_profile=name)
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.output_profile == name
    assert resolved.resolved_output_tokens == target
    # The merged ceiling fact is untouched by the profile: still None here.
    assert resolved.max_output_tokens is None


@pytest.mark.usefixtures("two_users")
@pytest.mark.parametrize(
    ("name", "target", "ceiling", "expected"),
    [
        ("balanced", 4_096, 2_048, 2_048),
        ("comprehensive", 32_768, 8_192, 8_192),
        ("quick", 1_024, 512, 512),
        # Under the ceiling the target rides unchanged.
        ("long_texts", 12_288, 16_384, 12_288),
    ],
)
async def test_a_stored_ceiling_caps_the_profile_at_the_minimum(
    name: str, target: int, ceiling: int, expected: int
) -> None:
    """min(profile, ceiling): never above the model row's stored max_output_tokens."""
    assert expected == min(target, ceiling)
    async with Session() as session:
        profile = await _fake_profile(
            session, OWNER, name="Model", model="free-model", max_output_tokens=ceiling
        )
        await AssignmentRepository(session, OWNER).set("chat.ask", profile.id, output_profile=name)
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert resolved.output_profile == name
    assert resolved.resolved_output_tokens == expected


@pytest.mark.usefixtures("two_users")
async def test_the_catalogs_ceiling_never_caps_a_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap is the model row's stored column only: what the catalog knows
    prices the call, it is no ceiling — the target stands above it uncapped."""
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/turbo-3": ACME})
    async with Session() as session:
        profile = await _fake_profile(session, OWNER, name="Catalogued", model="acme/turbo-3")
        await AssignmentRepository(session, OWNER).set(
            "chat.ask", profile.id, output_profile="comprehensive"
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    # The catalog's 4 096 still price the call; the profile's 32 768 stand.
    assert resolved.max_output_tokens == 4_096
    assert resolved.resolved_output_tokens == 32_768


@pytest.mark.usefixtures("two_users")
async def test_a_custom_profile_carries_its_number() -> None:
    """custom stores the explicit number; an unknown ceiling leaves it standing."""
    async with Session() as session:
        profile = await _fake_profile(session, OWNER, name="Model", model="free-model")
        await AssignmentRepository(session, OWNER).set(
            "chat.ask", profile.id, output_profile="custom", output_profile_custom=6_000
        )
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.output_profile, resolved.resolved_output_tokens) == ("custom", 6_000)

    # A ceiling appearing later caps it — the same min() a named profile gets.
    async with Session() as session:
        stored = await ProfileRepository(session, OWNER).get(profile.id)
        assert stored is not None
        await ProfileRepository(session, OWNER).update(stored, max_output_tokens=4_096)
        await session.commit()
    capped = await _resolve(OWNER, "chat.ask")
    assert capped.resolved_output_tokens == 4_096


@pytest.mark.usefixtures("two_users")
async def test_without_an_assignment_the_default_profile_serves() -> None:
    """No assignment on the task or its segment: balanced, uncapped."""
    async with Session() as session:
        await _fake_profile(session, OWNER, name="Default", model="free-model", is_default=True)
        await session.commit()

    resolved = await _resolve(OWNER, "chat.ask")
    assert (resolved.output_profile, resolved.resolved_output_tokens) == ("balanced", 4_096)


class _ScriptedProvider:
    """A provider with one scripted answer, so the audit's facts are the test's."""

    def __init__(self, events: tuple[CompletionEvent, ...]) -> None:
        """Store the events to yield."""
        self.events = events

    def describe(self) -> str:
        """Identify this scripted stand-in."""
        return "scripted"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield every scripted event."""
        for event in self.events:
            yield event

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


@pytest.mark.usefixtures("two_users")
async def test_audited_stream_records_the_resolved_facts_and_the_computed_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bucket names the resolved kind and model, priced by the catalog."""
    monkeypatch.setattr(catalog, "load_catalog", lambda: {"acme/turbo-3": ACME})
    profile_id = uuid4()
    resolved = ResolvedProvider(
        provider=_ScriptedProvider(
            (Delta(text="part "), Usage(input_tokens=1_000, output_tokens=2_000), DONE)
        ),
        profile_id=profile_id,
        kind="openai-chat",
        model="acme/turbo-3",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=REMOTE,
        api_key="sk-never-in-any-row",
        info=ACME,
    )

    events = [
        event
        async for event in audited_stream(
            resolved, CompletionRequest.user("Continue"), user_id=OWNER, task_key="chat.ask"
        )
    ]
    assert events[-1] is DONE

    async with Session() as session:
        row = (
            await session.execute(
                text("SELECT provider_kind, model, cost_usd, priced_calls FROM llm_usage_daily")
            )
        ).one()
    assert (row.provider_kind, row.model, row.priced_calls) == (
        "openai-chat",
        "acme/turbo-3",
        1,
    )
    # 1 000 * 3.0 + 2 000 * 15.0 per million tokens, the resolved facts' price.
    assert row.cost_usd == pytest.approx(0.033)
