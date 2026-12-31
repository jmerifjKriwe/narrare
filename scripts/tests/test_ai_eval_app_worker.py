"""In-process behavior checks for the app evaluation worker's logic."""

from __future__ import annotations

import io
import json
import os
import sys
from contextlib import ExitStack, asynccontextmanager, suppress
from secrets import token_hex
from typing import TYPE_CHECKING, Any, cast

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.kernel.llm.contract import DONE, CompletionEvent, CompletionRequest, Delta
from app.kernel.llm.structured import AuditedCall, ask_structured
from scripts.ai_eval import contract as c
from scripts.ai_eval.adapters import app_worker
from scripts.ai_eval.runner import IsolationError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable

    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(30)

NO_SCHEMA: dict[str, object] = {}


def test_worker_protocol_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    app_worker._write(stream, "prepared", database="db")  # pyright: ignore[reportPrivateUsage]
    assert json.loads(stream.getvalue()) == {"op": "prepared", "database": "db"}
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"op": "stop"}\n'))
    assert app_worker._read() == {"op": "stop"}  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert app_worker._read() == {"op": "stop"}  # pyright: ignore[reportPrivateUsage]


def test_lease_marker_validates_and_formats() -> None:
    lease = token_hex(16)
    assert (
        app_worker._lease_marker(lease)  # pyright: ignore[reportPrivateUsage]
        == f"narrare-ai-eval lease={lease}"
    )
    for invalid in (None, 1, "short", "A" * 32, "g" * 32):
        with pytest.raises(IsolationError, match="invalid_database_lease"):
            app_worker._lease_marker(invalid)  # pyright: ignore[reportPrivateUsage]


def test_conditions_and_origins_shape_observed_facts() -> None:
    facts: dict[str, Any] = {
        "prompt_key": "task",
        "prompt_version": "p" * 64,
        "schema_version": "s" * 64,
        "provider_kind": "fake",
        "model": "synthetic",
        "model_revision": "r1",
        "model_config_hash": "c" * 64,
    }
    environment = {"python": "3.14", "origin": {"python": "observed"}}
    conditions = app_worker._conditions(facts, environment)  # pyright: ignore[reportPrivateUsage]
    assert conditions["prompt"] == {"key": "task", "fingerprint": "p" * 64}
    assert conditions["output_schema"] == {"fingerprint": "s" * 64}
    assert conditions["model"] == {
        "provider_kind": "fake",
        "id": "synthetic",
        "revision": "r1",
        "quantization": None,
        "tokenizer": None,
        "runtime": None,
        "origin": {
            "provider_kind": "observed",
            "id": "observed",
            "revision": "unknown",
            "quantization": "unknown",
            "tokenizer": "unknown",
            "runtime": "unknown",
        },
    }
    assert conditions["environment"] is environment
    assert app_worker._with_origins({"a": None, "b": "value"}) == {  # pyright: ignore[reportPrivateUsage]
        "a": {"value": None, "origin": "unknown"},
        "b": {"value": "value", "origin": "observed"},
    }


class _FakeProvider:
    def __init__(self, events: list[dict[str, object]]) -> None:
        self.events = events

    async def stream(
        self, _request: object, *, observer: object | None = None
    ) -> AsyncIterator[dict[str, object]]:
        for event in self.events:
            yield event


async def test_bounded_provider_meters_and_enforces_the_bound() -> None:
    product = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.EXTRACTION, {"provider": "stand-in", "fail_first_attempt": False}
    )
    provider = cast("Any", _FakeProvider([{"event": "text"}, {"event": "done"}]))
    bounded = app_worker._BoundedProvider(provider, product)  # pyright: ignore[reportPrivateUsage]
    events = [event async for event in bounded.stream(cast("Any", {"synthetic": True}))]
    assert events == [{"event": "text"}, {"event": "done"}]
    assert (product.started_calls, product.claim_calls) == (1, 1)
    product.claim_calls = 2
    with pytest.raises(IsolationError, match="call_bound_exceeded"):
        async for _event in bounded.stream(cast("Any", {})):
            pass
    failing = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.EXTRACTION, {"provider": "stand-in", "fail_first_attempt": True}
    )
    failing.claim = 1
    failing.claim_calls = 1
    failing_bounded = app_worker._BoundedProvider(provider, failing)  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(RuntimeError, match="synthetic_claim_failure"):
        async for _event in failing_bounded.stream(cast("Any", {})):
            pass


class _RecordingTextProvider:
    """A TextProvider double answering from a script, recording each call's observer."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.observers: list[AttemptObserver | None] = []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.observers.append(observer)
        yield Delta(text=self.answers.pop(0))
        yield DONE


class _RecordingBounded(app_worker._BoundedProvider):  # pyright: ignore[reportPrivateUsage]
    """The meter wrapper, remembering the observer each call gave it."""

    def __init__(self, provider: object, product: Any) -> None:
        super().__init__(cast("Any", provider), product)
        self.given: list[AttemptObserver | None] = []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.given.append(observer)
        async for event in super().stream(request, observer=observer):
            yield event


async def test_the_bounded_wrapper_carries_the_kernel_observer_to_the_provider() -> None:
    """Driven through the kernel's real ask_structured — the entry point of the
    knowledge tasks and the interview — every call reaches the wrapped provider
    with the very observer the wrapper was given, none without one, and the meter
    counts each call once. A wrapper that dropped the observer would keep the
    candidate's wire markers from the kernel: its dispatch evidence would read
    unknown on the new side, a silent parity defect in the comparison."""
    product = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.EXTRACTION, {"provider": "stand-in", "fail_first_attempt": False}
    )
    wrapped = _RecordingTextProvider("kein JSON", '{"ok": true}')
    bounded = _RecordingBounded(wrapped, product)
    calls: list[AuditedCall] = []

    async def audit(call: AuditedCall) -> None:
        calls.append(call)

    answer = await ask_structured(
        cast("Any", bounded), "prompt", schema=NO_SCHEMA, parse=json.loads, audit=audit
    )
    assert answer == {"ok": True}
    assert len(bounded.given) == len(wrapped.observers) == 2
    assert all(observer is not None for observer in bounded.given)
    assert all(given is seen for given, seen in zip(bounded.given, wrapped.observers, strict=True))
    assert (product.started_calls, product.claim_calls) == (2, 2)
    assert [call.dispatch for call in calls] == ["unknown", "unknown"]


class _Response:
    def __init__(
        self, payload: object = None, *, status_code: int = 200, is_success: bool = True
    ) -> None:
        self.payload = payload
        self.status_code = status_code
        self.is_success = is_success

    def json(self) -> object:
        return self.payload


class _QueueClient:
    def __init__(self, responses: list[_Response]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, object]]] = []

    async def request(self, method: str, route: str, **kwargs: object) -> _Response:
        self.calls.append((method, route, kwargs))
        return self.responses.pop(0)


async def test_seed_creates_the_task_shaped_novel() -> None:
    start = {"provider": "stand-in", "fail_first_attempt": False}
    extraction = app_worker._Product(c.EXTRACTION, start)  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient(
        [_Response({"id": "novel-1"}), _Response({"id": "chapter-1"}), _Response({"id": "scene-1"})]
    )
    assert await extraction._seed(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client),
        {"novel_title": "Novel", "chapter_title": "Chapter", "body": "Body"},
    ) == ("novel-1", "chapter-1")
    assert [call[1] for call in client.calls] == [
        "/api/writing/novels",
        "/api/writing/novels/novel-1/chapters",
        "/api/writing/chapters/chapter-1/scenes",
    ]
    consistency = app_worker._Product(c.CONSISTENCY, start)  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient(
        [
            _Response({"id": "novel-2"}),
            _Response({"id": "chapter-2"}),
            _Response({"id": "scene-2"}),
            _Response({"id": "chapter-3"}),
            _Response({"id": "scene-3"}),
        ]
    )
    assert await consistency._seed(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client),
        {"novel_title": "Novel", "chapter_title": "Chapter", "bodies": ["One", "Two"]},
    ) == ("novel-2", "chapter-3")
    interview = app_worker._Product(c.INTERVIEW, start)  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient([_Response({"id": "novel-3"})])
    assert await interview._seed(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client), {"novel_title": "Novel", "text": "Hello"}
    ) == ("novel-3", None)
    assert len(client.calls) == 1


async def test_operation_preview_and_failure_paths() -> None:
    start = {"provider": "stand-in", "fail_first_attempt": False}
    rewrite = app_worker._Product(c.REWRITE, start)  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient([])
    with pytest.raises(IsolationError, match="unsupported_preview"):
        await rewrite.operation(cast("Any", client), {}, preview=True)
    interview = app_worker._Product(c.INTERVIEW, start)  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient([_Response({"id": "novel-1"})])
    with pytest.raises(IsolationError, match="unsupported_preview"):
        await interview.operation(
            cast("Any", client), {"novel_title": "Novel", "text": "Hello"}, preview=True
        )
    extraction = app_worker._Product(c.EXTRACTION, start)  # pyright: ignore[reportPrivateUsage]
    plan = {
        "planned_calls": 1,
        "max_calls": app_worker.BOUNDS[c.EXTRACTION],
        "answer_retries": 1,
        "job_attempts": 2,
        "plan_digest": "d" * 64,
    }
    client = _QueueClient(
        [
            _Response({"id": "novel-1"}),
            _Response({"id": "chapter-1"}),
            _Response({"id": "scene-1"}),
            _Response(plan),
        ]
    )
    result = await extraction.operation(
        cast("Any", client),
        {"novel_title": "Novel", "chapter_title": "Chapter", "body": "Body"},
        preview=True,
    )
    assert result == {"plan": plan}
    bad_plan = {**plan, "planned_calls": 2}
    client = _QueueClient(
        [
            _Response({"id": "novel-1"}),
            _Response({"id": "chapter-1"}),
            _Response({"id": "scene-1"}),
            _Response(bad_plan),
        ]
    )
    with pytest.raises(IsolationError, match="call_bound_exceeded"):
        await extraction.operation(
            cast("Any", client),
            {"novel_title": "Novel", "chapter_title": "Chapter", "body": "Body"},
            preview=False,
        )


async def test_json_helper_refuses_failed_responses() -> None:
    client = _QueueClient([_Response({"ok": True})])
    assert await app_worker._json(cast("Any", client), "GET", "/ok") == {"ok": True}  # pyright: ignore[reportPrivateUsage]
    client = _QueueClient([_Response(None, status_code=500, is_success=False)])
    with pytest.raises(IsolationError, match="product_route_failed_500"):
        await app_worker._json(cast("Any", client), "POST", "/failed")  # pyright: ignore[reportPrivateUsage]


async def test_product_result_and_capture_calls() -> None:
    product = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.EXTRACTION, {"provider": "stand-in", "fail_first_attempt": False}
    )
    product.claim = 1
    product.started_calls = 1
    product.claim_calls = 1
    facts = {"prompt_version": "p", "schema_version": "s"}
    ok = await product._result({"items": [{"name": "x"}]}, 1, 12, facts, {})  # pyright: ignore[reportPrivateUsage]
    assert ok["output"]["outcome"] == "ok"
    assert ok["output"]["calls"] == []
    assert ok["booked_calls"] == 0
    assert ok["observed"] == {
        "prompt_version": {"value": "p", "origin": "observed"},
        "schema_version": {"value": "s", "origin": "observed"},
    }
    error = await product._result(None, 2, 12, facts, {})  # pyright: ignore[reportPrivateUsage]
    assert error["output"]["outcome"] == "error"
    assert error["output"]["error_code"] == "task_failed"
    abstain = await product._result({"items": []}, 1, 12, facts, {})  # pyright: ignore[reportPrivateUsage]
    assert abstain["output"]["outcome"] == "abstain"
    product.claim_calls = 3
    with pytest.raises(IsolationError, match="call_bound_exceeded"):
        await product._capture_calls(1)  # pyright: ignore[reportPrivateUsage]
    product.claim_calls = 1
    product.started_calls = app_worker.BOUNDS[c.EXTRACTION] + 1
    with pytest.raises(IsolationError, match="call_bound_exceeded"):
        await product._capture_calls(1)  # pyright: ignore[reportPrivateUsage]
    empty = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.EXTRACTION, {"provider": "stand-in", "fail_first_attempt": False}
    )
    assert await empty._bookings() == 0  # pyright: ignore[reportPrivateUsage]


class _PostClient(_QueueClient):
    def __init__(self, pre: list[_Response], proposal: object) -> None:
        super().__init__(pre)
        self.proposal = proposal

    async def post(self, route: str, json: object = None) -> _Response:
        self.calls.append(("POST", route, {"json": json}))
        return _Response({"proposal": self.proposal})


async def test_product_rewrite_answers_unchanged_and_changed() -> None:
    start = {"provider": "stand-in", "fail_first_attempt": False}
    passage = "Base passage."
    product = app_worker._Product(c.REWRITE, start)  # pyright: ignore[reportPrivateUsage]
    client = _PostClient(
        [
            _Response({"id": "novel-1"}),
            _Response({"id": "chapter-1"}),
            _Response({"id": "scene-1", "body_version": 1}),
        ],
        None,
    )
    unchanged = await product._rewrite(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client), {"passage": passage, "instruction": "Shorten."}
    )
    assert unchanged["output"]["outcome"] == "unchanged"
    assert unchanged["output"]["raw"] == passage
    assert unchanged["output"]["extra_scores"]["canonical_stable"] == 1
    proposal = {
        "base_passage": passage,
        "hunks": [{"base_start": 0, "base_end": 4, "replacement": "New"}],
        "prompt_version": "p" * 64,
        "schema_version": "s" * 64,
    }
    product = app_worker._Product(c.REWRITE, start)  # pyright: ignore[reportPrivateUsage]
    client = _PostClient(
        [
            _Response({"id": "novel-1"}),
            _Response({"id": "chapter-1"}),
            _Response({"id": "scene-1", "body_version": 1}),
        ],
        proposal,
    )
    changed = await product._rewrite(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client), {"passage": passage, "instruction": "Shorten."}
    )
    assert changed["output"]["outcome"] == "ok"
    assert changed["output"]["raw"] == "New passage."
    assert changed["output"]["prompt_version"] == "p" * 64
    assert changed["output"]["schema_version"] == "s" * 64


class _FailingPostClient(_PostClient):
    async def post(self, route: str, json: object = None) -> _Response:
        self.calls.append(("POST", route, {"json": json}))
        raise RuntimeError("synthetic route failure")


async def test_product_rewrite_route_failure_is_recorded() -> None:
    product = app_worker._Product(  # pyright: ignore[reportPrivateUsage]
        c.REWRITE, {"provider": "stand-in", "fail_first_attempt": False}
    )
    client = _FailingPostClient(
        [
            _Response({"id": "novel-1"}),
            _Response({"id": "chapter-1"}),
            _Response({"id": "scene-1", "body_version": 1}),
        ],
        None,
    )
    failed = await product._rewrite(  # pyright: ignore[reportPrivateUsage]
        cast("Any", client), {"passage": "Base passage.", "instruction": "Shorten."}
    )
    assert failed["output"]["outcome"] == "error"
    assert failed["output"]["error_code"] == "task_failed"
    assert failed["output"]["raw"] is None


def test_configure_fake_provider_sets_and_restores_environment() -> None:
    keys = (
        "NARRE_ALLOW_FAKE",
        "NARRE_EMBEDDING_PROVIDER",
        "NARRE_LLM_PROVIDER",
        "NARRE_LLM_BASE_URL",
        "NARRE_LLM_MODEL",
        "NARRE_LLM_API_KEY",
    )
    original = dict(os.environ)
    try:
        for key in keys:
            os.environ.pop(key, None)
        ports: set[int] = set()
        with ExitStack() as stack:
            assert (
                app_worker._configure(  # pyright: ignore[reportPrivateUsage]
                    stack, {"provider": "fake", "task": c.EXTRACTION}, ports
                )
                is None
            )
        assert os.environ["NARRE_ALLOW_FAKE"] == "1"
        assert os.environ["NARRE_EMBEDDING_PROVIDER"] == "fake"
        assert os.environ["NARRE_LLM_PROVIDER"] == "fake"
        assert ports == set()
        with ExitStack() as stack, pytest.raises(IsolationError, match="unsupported_provider"):
            app_worker._configure(  # pyright: ignore[reportPrivateUsage]
                stack, {"provider": "unsupported", "task": c.EXTRACTION}, ports
            )
    finally:
        os.environ.clear()
        os.environ.update(original)
    assert dict(os.environ) == original


def test_configure_stand_in_and_environment_providers() -> None:
    original = dict(os.environ)
    try:
        ports: set[int] = set()
        with ExitStack() as stack:
            stand = app_worker._configure(  # pyright: ignore[reportPrivateUsage]
                stack,
                {
                    "provider": "stand-in",
                    "task": c.EXTRACTION,
                    "omit_done": False,
                    "answers": [],
                    "usage": True,
                },
                ports,
            )
            assert stand is not None
            assert os.environ["NARRE_LLM_PROVIDER"] == "openai-compatible"
            assert os.environ["NARRE_LLM_BASE_URL"] == stand.base_url
            assert os.environ["NARRE_LLM_MODEL"] == "chat-stand-in"
            assert os.environ["NARRE_LLM_API_KEY"] == "stand-in-not-a-key"
            assert len(ports) == 1
        environment_ports: set[int] = set()
        with ExitStack() as stack:
            assert (
                app_worker._configure(  # pyright: ignore[reportPrivateUsage]
                    stack,
                    {
                        "provider": "environment",
                        "base_url": "http://127.0.0.1:9/v1",
                        "model": "synthetic-model",
                        "key": "synthetic-key",
                        "task": c.EXTRACTION,
                    },
                    environment_ports,
                )
                is None
            )
            assert os.environ["NARRE_LLM_BASE_URL"] == "http://127.0.0.1:9/v1"
            assert os.environ["NARRE_LLM_MODEL"] == "synthetic-model"
            assert os.environ["NARRE_LLM_API_KEY"] == "synthetic-key"
            assert environment_ports == {9}
    finally:
        os.environ.clear()
        os.environ.update(original)
    assert dict(os.environ) == original


def test_network_boundary_guard_refuses_non_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    hooks: list[Callable[[str, tuple[object, ...]], None]] = []
    monkeypatch.setattr(sys, "addaudithook", hooks.append)
    app_worker._network_boundary({5433})  # pyright: ignore[reportPrivateUsage]
    [guard] = hooks
    with pytest.raises(OSError, match="non_loopback_dns"):
        guard("socket.getaddrinfo", ("outside.invalid", 80))
    guard("open", ("/synthetic/path", "r"))


async def test_database_lifecycle_helpers() -> None:
    from app.kernel.db import testsupport

    prefix = f"narrare_ai_eval_{token_hex(8)}"
    database = f"{prefix}_{token_hex(8)}"
    marker = app_worker._lease_marker(token_hex(16))  # pyright: ignore[reportPrivateUsage]
    oid: int | None = None
    try:
        oid = await app_worker._create(database, marker)  # pyright: ignore[reportPrivateUsage]
        assert oid > 0
        async with app_worker._admin() as connection:  # pyright: ignore[reportPrivateUsage]
            assert await app_worker._database_row(connection, database) == (  # pyright: ignore[reportPrivateUsage]
                oid,
                database,
            )
            assert await app_worker._role_is_owned(connection, database, marker)  # pyright: ignore[reportPrivateUsage]
            assert not await app_worker._role_is_owned(connection, database, marker + "x")  # pyright: ignore[reportPrivateUsage]
        with pytest.raises(IsolationError, match="database_ownership_unproven"):
            await app_worker._drop(database, prefix, marker, oid + 1)  # pyright: ignore[reportPrivateUsage]
        url = testsupport.url_for(database)
        async with app_worker._owned_database(url, database, marker, oid):  # pyright: ignore[reportPrivateUsage]
            pass
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
        oid = None
        async with app_worker._admin() as connection:  # pyright: ignore[reportPrivateUsage]
            assert await app_worker._database_row(connection, database) is None  # pyright: ignore[reportPrivateUsage]
            assert not await app_worker._role_is_owned(connection, database, marker)  # pyright: ignore[reportPrivateUsage]
    finally:
        if oid is not None:
            async with app_worker._admin(autocommit=True) as connection:  # pyright: ignore[reportPrivateUsage]
                await connection.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
                await connection.execute(text(f'DROP ROLE IF EXISTS "{database}"'))


async def _owned_database_fixture() -> tuple[str, str, str, int]:
    prefix = f"narrare_ai_eval_{token_hex(8)}"
    database = f"{prefix}_{token_hex(8)}"
    marker = app_worker._lease_marker(token_hex(16))  # pyright: ignore[reportPrivateUsage]
    oid = await app_worker._create(database, marker)  # pyright: ignore[reportPrivateUsage]
    return prefix, database, marker, oid


async def _force_cleanup(database: str) -> None:
    async with app_worker._admin(autocommit=True) as connection:  # pyright: ignore[reportPrivateUsage]
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
        await connection.execute(text(f'DROP ROLE IF EXISTS "{database}"'))


class _ProxyConnection:
    def __init__(
        self,
        connection: Any,
        *,
        before_execute: Callable[[str], Awaitable[None]] | None = None,
        after_execute: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.connection = connection
        self.before_execute = before_execute
        self.after_execute = after_execute

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        label = str(statement)
        if self.before_execute is not None:
            await self.before_execute(label)
        result = await self.connection.execute(statement, *args, **kwargs)
        if self.after_execute is not None:
            await self.after_execute(label)
        return result

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return await self.connection.scalar(statement, *args, **kwargs)


async def test_drop_drains_superuser_backends_before_dropping_as_owner() -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.kernel.db import testsupport

    prefix, database, marker, oid = await _owned_database_fixture()
    engine = create_async_engine(testsupport.admin_url(database))
    connection = await engine.connect()
    try:
        identity = (await connection.execute(text("SELECT current_database(), current_user"))).one()
        assert tuple(identity) == (database, "narrare")
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
        async with app_worker._admin() as admin:  # pyright: ignore[reportPrivateUsage]
            assert await app_worker._database_row(admin, database) is None  # pyright: ignore[reportPrivateUsage]
            assert not await app_worker._role_is_owned(admin, database, marker)  # pyright: ignore[reportPrivateUsage]
    finally:
        try:
            with suppress(SQLAlchemyError):
                await connection.close()
        finally:
            await engine.dispose()
        await _force_cleanup(database)


async def test_drop_redrains_when_a_superuser_backend_appears_before_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.kernel.db import testsupport

    prefix, database, marker, oid = await _owned_database_fixture()
    real_admin = app_worker._admin  # pyright: ignore[reportPrivateUsage]
    intruder_engine = create_async_engine(testsupport.admin_url(database))
    intruder: Any = None
    opened = False
    real_sqlstate = app_worker._sqlstate  # pyright: ignore[reportPrivateUsage]
    seen_states: list[object] = []

    def spy_sqlstate(error: DBAPIError) -> object:
        state = real_sqlstate(error)
        seen_states.append(state)
        return state

    async def sneak_in(statement: str) -> None:
        nonlocal intruder, opened
        if "SET ROLE" in statement and not opened:
            opened = True
            intruder = await intruder_engine.connect()
            assert await intruder.scalar(text("SELECT current_database()")) == database

    @asynccontextmanager
    async def racing_admin(*, autocommit: bool = False) -> AsyncGenerator[Any]:
        async with real_admin(autocommit=autocommit) as connection:
            yield _ProxyConnection(connection, before_execute=sneak_in)

    monkeypatch.setattr(app_worker, "_sqlstate", spy_sqlstate)
    monkeypatch.setattr(app_worker, "_admin", racing_admin)
    try:
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
        assert opened
        assert intruder is not None
        assert seen_states.count("42501") == 1
    finally:
        monkeypatch.setattr(app_worker, "_admin", real_admin)
        try:
            if intruder is not None:
                with suppress(SQLAlchemyError):
                    await intruder.close()
        finally:
            await intruder_engine.dispose()
        await _force_cleanup(database)


async def test_drain_gives_up_after_bounded_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleared = 0
    terminated = 0

    class _StuckConnection:
        async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> None:
            nonlocal cleared, terminated
            label = str(statement)
            if "pg_stat_clear_snapshot" in label:
                cleared += 1
            if "pg_terminate_backend" in label:
                terminated += 1

        async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> int:
            return 1

    monkeypatch.setattr(app_worker, "_DRAIN_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(app_worker, "_DRAIN_POLL_SECONDS", 0)
    with pytest.raises(IsolationError, match="cleanup_unverified"):
        await app_worker._drain_database_backends(  # pyright: ignore[reportPrivateUsage]
            cast("Any", _StuckConnection()), "database"
        )
    assert cleared == 2
    assert terminated == 2


async def test_drop_is_idempotent_when_the_owned_database_vanishes_after_precheck(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    checked = app_worker._role_is_owned  # pyright: ignore[reportPrivateUsage]
    raced = False

    async def racing_owned(connection: Any, presented_database: str, presented_marker: str) -> bool:
        nonlocal raced
        owned = await checked(connection, presented_database, presented_marker)
        if not raced and presented_database == database and owned:
            raced = True
            async with app_worker._admin(autocommit=True) as other:  # pyright: ignore[reportPrivateUsage]
                await other.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
        return owned

    monkeypatch.setattr(app_worker, "_role_is_owned", racing_owned)
    try:
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
        assert raced
    finally:
        await _force_cleanup(database)


async def test_drop_is_idempotent_when_database_and_role_vanish_after_precheck(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    checked = app_worker._role_is_owned  # pyright: ignore[reportPrivateUsage]
    raced = False

    async def racing_owned(connection: Any, presented_database: str, presented_marker: str) -> bool:
        nonlocal raced
        owned = await checked(connection, presented_database, presented_marker)
        if not raced and presented_database == database and owned:
            raced = True
            async with app_worker._admin(autocommit=True) as other:  # pyright: ignore[reportPrivateUsage]
                await other.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
                await other.execute(text(f'DROP ROLE "{database}"'))
        return owned

    monkeypatch.setattr(app_worker, "_role_is_owned", racing_owned)
    try:
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
        assert raced
    finally:
        await _force_cleanup(database)


async def test_drop_is_idempotent_when_the_role_vanishes_before_role_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    real_admin = app_worker._admin  # pyright: ignore[reportPrivateUsage]

    async def vanish_role(statement: str) -> None:
        if "DROP DATABASE" in statement:
            async with real_admin(autocommit=True) as other:
                await other.execute(text(f'DROP ROLE "{database}"'))

    @asynccontextmanager
    async def racing_admin(*, autocommit: bool = False) -> AsyncGenerator[Any]:
        async with real_admin(autocommit=autocommit) as connection:
            yield _ProxyConnection(connection, after_execute=vanish_role)

    monkeypatch.setattr(app_worker, "_admin", racing_admin)
    try:
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
    finally:
        monkeypatch.setattr(app_worker, "_admin", real_admin)
        await _force_cleanup(database)


async def test_drop_refuses_a_replacement_database_after_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    real_admin = app_worker._admin  # pyright: ignore[reportPrivateUsage]
    replaced = False

    async def replace_database(statement: str) -> None:
        nonlocal replaced
        if "DROP DATABASE" in statement and not replaced:
            replaced = True
            async with real_admin(autocommit=True) as other:
                await other.execute(text(f'CREATE DATABASE "{database}"'))

    @asynccontextmanager
    async def racing_admin(*, autocommit: bool = False) -> AsyncGenerator[Any]:
        async with real_admin(autocommit=autocommit) as connection:
            yield _ProxyConnection(connection, after_execute=replace_database)

    monkeypatch.setattr(app_worker, "_admin", racing_admin)
    try:
        with pytest.raises(IsolationError, match="cleanup_unverified"):
            await app_worker._drop(database, prefix, marker, oid)  # pyright: ignore[reportPrivateUsage]
        assert replaced
        async with real_admin(autocommit=True) as connection:
            assert (
                await connection.scalar(  # pyright: ignore[reportPrivateUsage]
                    text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": database}
                )
                == 1
            )
    finally:
        monkeypatch.setattr(app_worker, "_admin", real_admin)
        await _force_cleanup(database)


@pytest.mark.parametrize("presented", ["wrong_oid", "wrong_marker"])
async def test_drop_still_refuses_unproven_ownership(presented: str) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    try:
        if presented == "wrong_oid":
            with pytest.raises(IsolationError, match="database_ownership_unproven"):
                await app_worker._drop(database, prefix, marker, oid + 1)  # pyright: ignore[reportPrivateUsage]
        else:
            with pytest.raises(IsolationError, match="database_ownership_unproven"):
                await app_worker._drop(database, prefix, marker + "x", oid)  # pyright: ignore[reportPrivateUsage]
        assert await app_worker._drop(database, prefix, marker, oid) is True  # pyright: ignore[reportPrivateUsage]
    finally:
        await _force_cleanup(database)


class _SyntheticDBAPIError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"synthetic {sqlstate}")
        self.sqlstate = sqlstate


def _dbapi_error(sqlstate: str) -> DBAPIError:
    return DBAPIError("synthetic", {}, _SyntheticDBAPIError(sqlstate))


@pytest.mark.parametrize(
    ("statement", "sqlstate"),
    [
        ("SET ROLE", "42501"),
        ("DROP DATABASE", "55006"),
        ("DROP ROLE", "42501"),
    ],
)
async def test_drop_propagates_non_race_dbapi_errors(
    monkeypatch: pytest.MonkeyPatch,
    statement: str,
    sqlstate: str,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    real_admin = app_worker._admin  # pyright: ignore[reportPrivateUsage]

    async def fail_statement(executed: str) -> None:
        if statement in executed:
            raise _dbapi_error(sqlstate)

    @asynccontextmanager
    async def racing_admin(*, autocommit: bool = False) -> AsyncGenerator[Any]:
        async with real_admin(autocommit=autocommit) as connection:
            yield _ProxyConnection(connection, before_execute=fail_statement)

    monkeypatch.setattr(app_worker, "_admin", racing_admin)
    try:
        with pytest.raises(DBAPIError) as caught:
            await app_worker._drop(database, prefix, marker, oid)  # pyright: ignore[reportPrivateUsage]
        assert getattr(caught.value.orig, "sqlstate", None) == sqlstate
        async with real_admin(autocommit=True) as connection:
            role_present = (
                await connection.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": database}
                )
                == 1
            )
            database_present = (
                await connection.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": database}
                )
                == 1
            )
        assert role_present
        assert database_present is (statement != "DROP ROLE")
    finally:
        monkeypatch.setattr(app_worker, "_admin", real_admin)
        await _force_cleanup(database)


async def test_drop_retries_once_then_raises_when_42501_persists_with_empty_drain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, database, marker, oid = await _owned_database_fixture()
    real_admin = app_worker._admin  # pyright: ignore[reportPrivateUsage]
    drop_attempts = 0

    async def fail_drop(executed: str) -> None:
        nonlocal drop_attempts
        if "DROP DATABASE" in executed:
            drop_attempts += 1
            raise _dbapi_error("42501")

    @asynccontextmanager
    async def failing_admin(*, autocommit: bool = False) -> AsyncGenerator[Any]:
        async with real_admin(autocommit=autocommit) as connection:
            yield _ProxyConnection(connection, before_execute=fail_drop)

    monkeypatch.setattr(app_worker, "_admin", failing_admin)
    try:
        with pytest.raises(DBAPIError) as caught:
            await app_worker._drop(database, prefix, marker, oid)  # pyright: ignore[reportPrivateUsage]
        assert getattr(caught.value.orig, "sqlstate", None) == "42501"
        assert drop_attempts == 2
    finally:
        monkeypatch.setattr(app_worker, "_admin", real_admin)
        await _force_cleanup(database)


async def test_drop_is_idempotent_when_database_and_role_are_already_absent() -> None:
    prefix = f"narrare_ai_eval_{token_hex(8)}"
    database = f"{prefix}_{token_hex(8)}"
    marker = app_worker._lease_marker(token_hex(16))  # pyright: ignore[reportPrivateUsage]
    assert (
        await app_worker._drop(database, prefix, marker, None) is True  # pyright: ignore[reportPrivateUsage]
    )
