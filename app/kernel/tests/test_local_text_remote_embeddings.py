"""Local text with external embeddings: the two boundaries resolve independently.

The text side can be a keyless loopback endpoint while the embedding side is a
remote, keyed https endpoint. The calls go through faked transports only, so no
network is involved.
"""

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import openai_compat, resolve_embedding_provider
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider
from app.kernel.embeddings.provision import create_profile
from app.kernel.llm import openai_chat
from app.kernel.llm.contract import DONE, CompletionRequest, Delta
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import ResolvedProvider, resolve_provider
from app.kernel.secrets import save_key

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

LOCAL = "http://127.0.0.1:9/v1"
REMOTE = "https://embed.vendor.example/v1"
EMBED_KEY = "sk-embed-test"
OWNER = uuid4()


class _FakeStream:
    """The SDK decoded stream stand-in: one delta, marker already observed."""

    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.saw_done = True

    def __aiter__(self) -> AsyncIterator[Any]:
        async def frames() -> AsyncIterator[Any]:
            yield SimpleNamespace(
                usage=None,
                choices=[SimpleNamespace(delta=SimpleNamespace(content=self._reply))],
            )

        return frames()

    async def close(self) -> None:
        pass


class _FakeResponse:
    """The SDK streaming response stand-in: parses to the fake stream."""

    def __init__(self, reply: str) -> None:
        self._reply = reply

    async def parse(self, *, to: Any) -> _FakeStream:
        return _FakeStream(self._reply)


class _FakeResponseContext:
    """The async context manager for the SDK streaming-response surface."""

    def __init__(self, reply: str) -> None:
        self._reply = reply

    async def __aenter__(self) -> _FakeResponse:
        return _FakeResponse(self._reply)

    async def __aexit__(self, *args: object) -> bool:
        return False


class _FakeChatClient:
    """The SDK client stand-in: records its endpoint and key, streams one delta."""

    def __init__(
        self, base_url: str, api_key: str, calls: list[tuple[str, str]], reply: str
    ) -> None:
        calls.append((base_url, api_key))
        self._reply = reply
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(
                with_streaming_response=SimpleNamespace(create=self._create)
            )
        )

    def _create(self, **kwargs: Any) -> _FakeResponseContext:
        return _FakeResponseContext(self._reply)

    async def close(self) -> None:
        pass


def _embedding_client(
    calls: list[tuple[str, dict[str, Any], dict[str, str]]],
) -> type:
    """A real httpx.AsyncClient stand-in that records the embedding request."""

    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeAsyncClient:
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

        async def post(self, url: str, *, json: dict[str, Any], headers: dict[str, str]) -> Any:
            calls.append((url, json, headers))
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"data": [{"index": 0, "embedding": [0.25, 0.5]}]},
            )

    return _FakeAsyncClient


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """Store the embedding key as Fernet ciphertext, never a keychain."""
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


async def test_local_text_and_remote_embeddings_resolve_and_call_independently(
    session: AsyncSession, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keyless loopback text model pairs with a remote, keyed embedding profile.

    Both resolvers answer from their own rows: the text call goes to the loopback
    endpoint without a key, the embedding call to the external https endpoint
    with the stored key. Neither resolution falls through to the other boundary.
    """
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)

    text_provider = await ProviderRepository(session, user.id).create(
        name="Local text", kind="openai-chat", base_url=LOCAL
    )
    text_profile = await ProfileRepository(session, user.id).create(
        name="Local model",
        provider_id=text_provider.id,
        model="local-text",
        is_default=True,
    )
    embedding_profile = await create_profile(
        session,
        user.id,
        {
            "name": "External embeddings",
            "kind": "openai-compatible",
            "base_url": REMOTE,
            "model": "remote-embed",
            "dimensions": 2,
            "normalisation": "",
            "prefix_rules": "",
            "language_range": "",
        },
    )
    embedding_profile.api_key = save_key(embedding_profile.id, EMBED_KEY)
    embedding_profile.api_key_hint = EMBED_KEY[-4:]
    embedding_profile.is_active = True
    await session.commit()

    async with Session() as resolving:
        text = await resolve_provider(resolving, user.id, "writing.continuation")
        embedding = await resolve_embedding_provider(resolving, user.id)

    assert isinstance(text, ResolvedProvider)
    assert isinstance(text.provider, OpenAIChatProvider)
    assert (text.kind, text.profile_id, text.base_url, text.api_key) == (
        "openai-chat",
        text_profile.id,
        LOCAL,
        None,
    )
    assert isinstance(embedding, OpenAICompatibleEmbeddingProvider)
    assert (
        embedding.settings.base_url,
        embedding.settings.model,
        embedding.settings.api_key,
    ) == (REMOTE, "remote-embed", EMBED_KEY)

    text_endpoints: list[tuple[str, str]] = []

    def client_for(base_url: str, api_key: str, **kwargs: Any) -> _FakeChatClient:
        return _FakeChatClient(base_url, api_key, text_endpoints, "local reply")

    monkeypatch.setattr(openai_chat, "client_for", client_for)
    events = [event async for event in text.provider.stream(CompletionRequest.user("Continue."))]
    assert text_endpoints == [(LOCAL, "")]
    assert events == [Delta(text="local reply"), DONE]

    embedding_calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []
    monkeypatch.setattr(
        openai_compat, "httpx", SimpleNamespace(AsyncClient=_embedding_client(embedding_calls))
    )
    vectors = await embedding.embed(["Externer Text"])
    assert vectors == [[0.25, 0.5]]
    assert embedding_calls == [
        (
            f"{REMOTE}/embeddings",
            {"model": "remote-embed", "input": ["Externer Text"], "dimensions": 2},
            {"Authorization": f"Bearer {EMBED_KEY}"},
        )
    ]
