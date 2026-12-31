"""The one retry policy, read by every layer that retries (PR V, design §7.1).

Model-free: the doubles sit at the provider boundary, the two HTTP stand-ins
are the wire's, and nothing here calls a model or leaves the machine.
"""

import inspect
from contextlib import ExitStack
from typing import TYPE_CHECKING, get_args

import pytest

from app.kernel.errors import SafeRuntimeError
from app.kernel.jobs import worker
from app.kernel.llm.anthropic_messages import AnthropicMessagesProvider
from app.kernel.llm.contract import DONE, CompletionEvent, CompletionRequest, Delta, TextProvider
from app.kernel.llm.execution.policy import RETRY_POLICY, AbortReason, AttemptObserver
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.openai_chat import OpenAIChatProvider
from app.kernel.llm.structured import AuditedCall, MalformedAnswerError, ask_structured
from app.kernel.testing.vendor import ChatVendor, MessagesVendor, chat_vendor, messages_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator

SCHEMA: dict[str, object] = {"type": "array", "items": {"type": "string"}}


class AlwaysMalformedProvider:
    """A TextProvider whose every answer is prose: no attempt is ever readable."""

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that never answers JSON."""
        return "malformed"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with prose, then DONE."""
        self.requests.append(request)
        yield Delta(text="kein JSON, nur Prosa.")
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _Audit:
    """The caller's audit callback as a counting double: ``calls`` is the attempts booked."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, call: AuditedCall) -> None:
        self.calls += 1


def failing_parse(answer: str) -> list[str]:
    """A parse that refuses every answer with a message a writer can act on."""
    raise ValueError("not the contracted JSON")


def legacy_provider_of(kind: str, vendor: ChatVendor | MessagesVendor) -> TextProvider:
    """The legacy adapter of ``kind``, aimed at the stand-in's address."""
    if kind == "openai-chat":
        return OpenAIChatProvider(base_url=vendor.base_url, model="vendor-mini", api_key="test-key")
    return AnthropicMessagesProvider(
        base_url=vendor.base_url, model="vendor-mini", api_key="test-key"
    )


@pytest.fixture
def always_malformed_provider() -> AlwaysMalformedProvider:
    """The provider behind the structured path's retry loop."""
    return AlwaysMalformedProvider()


@pytest.fixture
def audit() -> _Audit:
    """The audit callback that counts the attempts it books."""
    return _Audit()


@pytest.fixture
def stand_in_of() -> Iterator[Callable[[str], ChatVendor | MessagesVendor]]:
    """Start the chat or the messages stand-in for ``kind``; both stop after the test."""
    with ExitStack() as stack:

        def start(kind: str) -> ChatVendor | MessagesVendor:
            if kind == "openai-chat":
                return stack.enter_context(chat_vendor())
            return stack.enter_context(messages_vendor())

        yield start


async def test_the_policy_reaches_the_structured_path(
    always_malformed_provider: AlwaysMalformedProvider, audit: _Audit
) -> None:
    with pytest.raises(MalformedAnswerError):
        await ask_structured(
            always_malformed_provider, "p", schema=SCHEMA, parse=failing_parse, audit=audit
        )
    assert audit.calls == 1 + RETRY_POLICY.output_retries == 2
    assert len(always_malformed_provider.requests) == 2


def test_the_policy_reaches_the_job_bound() -> None:
    assert worker.MAX_ATTEMPTS == RETRY_POLICY.job_attempts == 2
    assert RETRY_POLICY.sdk_dispatches_per_call == 1 and RETRY_POLICY.destination_switches == 0


@pytest.mark.parametrize(
    "provider",
    [
        FakeProvider(),
        OpenAIChatProvider(base_url="http://x", model="m", api_key="k"),
        AnthropicMessagesProvider(base_url="http://x", model="m", api_key="k"),
    ],
)
async def test_every_provider_accepts_an_observer(
    provider: FakeProvider | OpenAIChatProvider | AnthropicMessagesProvider,
) -> None:
    parameter = inspect.signature(provider.stream).parameters["observer"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is None
    assert isinstance(
        provider.reports_wire_events, bool
    )  # the value belongs to the state that sets it: Tasks 6 and 8


def test_the_fake_never_reports_wire_events() -> None:
    assert FakeProvider().reports_wire_events is False


def test_the_abort_reasons_keep_the_time_budget_apart_from_authorisation() -> None:
    assert get_args(AbortReason) == ("cancelled", "transport", "provider", "time_budget")


@pytest.mark.parametrize("kind", ["openai-chat", "anthropic"])
async def test_a_refused_legacy_attempt_is_the_only_dispatch(
    kind: str, stand_in_of: Callable[[str], ChatVendor | MessagesVendor]
) -> None:
    vendor = stand_in_of(kind)
    vendor.refuse_requests(status=429)
    with pytest.raises(SafeRuntimeError):
        _ = [
            event
            async for event in legacy_provider_of(kind, vendor).stream(
                CompletionRequest.user("hello")
            )
        ]
    assert len(vendor.received) == 1  # one request, none retried, by either adapter
