"""Drive the real product through throwaway databases and synthetic provider answers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from secrets import token_hex
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport
from scripts.ai_eval import contract as c
from scripts.ai_eval import runner
from scripts.ai_eval.adapters.app import (
    TEST_DATABASE_ENV,
    AppAdapter,
    checked_database,
    database_port,
    worker_environment,
    worker_inherited_environment,
    worker_runtime_environment,
)
from scripts.ai_eval.dataset import load_dataset
from scripts.ai_eval.validate import validate_file

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncConnection

    from scripts.ai_eval.dataset import Dataset

pytestmark = pytest.mark.timeout(30)
FIXTURES = runner.repository_root() / "scripts/ai_eval/fixtures"
EMPTY = '{"items":[]}'
INTERVIEW_EMPTY = '{"reply":"What else should we know?","slots":{},"relations":[]}'
INTERVIEW_NAMED = '{"reply":"Tell me more.","slots":{"name":"Liska"},"relations":[]}'
PROTECTED_WORKER = """
from sqlalchemy.ext.asyncio import AsyncConnection
from scripts.ai_eval.runner import IsolationError

execute = AsyncConnection.execute
async def protect(connection, statement, *args, **kwargs):
    if str(statement).lstrip().upper().startswith(('DROP DATABASE', 'COMMENT ON DATABASE')):
        raise IsolationError('synthetic_database_write_blocked')
    return await execute(connection, statement, *args, **kwargs)

AsyncConnection.execute = protect
import runpy
runpy.run_module("scripts.ai_eval.adapters.app_worker", run_name="__main__")
"""


def _worker_env(**extra: str) -> dict[str, str]:
    env = {"PATH": os.defpath}
    for name in TEST_DATABASE_ENV:
        if (value := os.environ.get(name)) is not None:
            env[name] = value
    env.update(extra)
    return env


def dataset(task: str) -> Dataset:
    data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev", langs=("en",))
    return replace(data, units=data.units[:2])


def _fixture_pair(tmp_path: Path, task: str) -> tuple[Path, Dataset]:
    root = tmp_path / "fixtures"
    shutil.copytree(FIXTURES / "knowledge-v1", root / "knowledge-v1")
    selected = {unit.text_id for unit in dataset(task).units}
    for path in (root / "knowledge-v1" / "cases" / task).glob("*.json"):
        if path.stem not in selected and json.loads(path.read_bytes())["split"] == "dev":
            path.unlink()
    return root, load_dataset(root, "knowledge-v1", task=task, split="dev", langs=("en",))


async def run_record(
    adapter: AppAdapter,
    *,
    count: int = 1,
    data: Dataset | None = None,
) -> c.RunRecord:
    data = data if data is not None else dataset(adapter.task)
    return await adapter.run(
        replace(data, units=data.units[:count]),
        repetitions=1,
        variant=adapter.path,
        code_version="82cd589",
        declared={},
        scorers={"domain": "1", "hygiene": "1"},
        max_calls=count * adapter.max_calls_per_unit,
    )


def assert_stand_in_submission(tmp_path: Path, root: Path, record: c.RunRecord) -> None:
    from scripts.ai_eval.export import export
    from scripts.ai_eval.report import build_report

    local = runner.write_record(record, tmp_path)
    assert validate_file(local, datasets_root=root).problems == ()
    submissions = tmp_path / "submissions"
    projection = export(local, datasets_root=root, out_dir=submissions)
    assert validate_file(projection, datasets_root=root, channel="submissions").problems == ()
    report = build_report(tmp_path / "published", submissions, [], datasets_root=root)
    assert f"`{projection.name}` | submissions |" in report
    assert "product-stand-in" in report


@pytest.mark.parametrize("task", [c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW])
async def test_the_fake_provider_run_answers_every_unit(task: str, tmp_path: Path) -> None:
    root, data = _fixture_pair(tmp_path, task)
    with AppAdapter(task, provider="fake") as adapter:
        record = await run_record(adapter, count=2, data=data)
    assert adapter.database_dropped
    assert len(record["cases"]) == 2
    assert all(case["outcome"] in ("ok", "abstain") for case in record["cases"])
    assert all(case["calls_complete"] and case["calls"] for case in record["cases"])
    assert validate_file(runner.write_record(record, tmp_path), datasets_root=root).problems == ()


async def test_an_interview_turn_without_a_proposal_is_an_abstention(tmp_path: Path) -> None:
    root, data = _fixture_pair(tmp_path, c.INTERVIEW)
    with AppAdapter(
        c.INTERVIEW, provider="stand-in", stand_in_answers=(INTERVIEW_EMPTY,)
    ) as adapter:
        record = await run_record(adapter, count=2, data=data)
    case = record["cases"][0]
    assert case["outcome"] == "abstain"
    assert "no_proposal" in case["hints"]
    assert_stand_in_submission(tmp_path, root, record)


@pytest.mark.parametrize("summary", ["Fenja's age changes", "Conflicting accounts"])
async def test_consistency_scores_the_evidence_filed_by_the_product(summary: str) -> None:
    answer = json.dumps(
        {
            "items": [
                {
                    "summary": summary,
                    "detail": None,
                    "quotes": [
                        {"quote": "Fenja was exactly twelve years old."},
                        {"quote": "Fenja was fourteen years old."},
                    ],
                }
            ]
        }
    )
    with AppAdapter(c.CONSISTENCY, provider="stand-in", stand_in_answers=(answer,)) as adapter:
        case = (await run_record(adapter))["cases"][0]
    assert case["outcome"] == "ok"
    assert case["scores"]["passages_located_rate"] == 1
    assert case["scores"]["evidence_valid_rate"] == 1
    assert case["scores"]["quote_pairs_without_claim"] == int(summary == "Conflicting accounts")


async def test_the_stand_in_records_the_request_with_roles_and_schema() -> None:
    with AppAdapter(c.EXTRACTION, provider="stand-in", stand_in_answers=(EMPTY,)) as adapter:
        await run_record(adapter)
        [request] = adapter.requests
    body = request["body"]
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert [message["role"] for message in body["messages"]] == ["user"]
    assert body["response_format"]["type"] == "json_schema"


async def test_a_repeated_request_lists_both_calls_under_the_case() -> None:
    with AppAdapter(
        c.EXTRACTION, provider="stand-in", stand_in_answers=("Prose.", EMPTY)
    ) as adapter:
        record = await run_record(adapter)
        assert adapter.usage_snapshot["calls"] == 2
    case = record["cases"][0]
    assert case["attempts"] == 1
    assert case["outcome"] == "abstain"
    assert case["calls_complete"]
    assert [(call["role"], call["outcome"]) for call in case["calls"]] == [
        ("primary", "error"),
        ("retry", "ok"),
    ]


async def test_a_rolled_back_first_attempt_is_detected_when_the_second_succeeds() -> None:
    with AppAdapter(
        c.EXTRACTION,
        provider="stand-in",
        stand_in_answers=("Prose.", EMPTY),
        stand_in_fail_first_attempt=True,
    ) as adapter:
        case = (await run_record(adapter))["cases"][0]
        assert adapter.usage_snapshot["calls"] == 1
        assert adapter.booked_calls == 3
        assert len(adapter.requests) == 2
    assert case["attempts"] == 2
    assert case["calls_complete"]
    assert [(call["role"], call["outcome"]) for call in case["calls"]] == [
        ("attempt", "error"),
        ("attempt", "error"),  # provider attempt raised before HTTP; still booked
        ("attempt", "ok"),
    ]


async def test_a_failed_job_keeps_all_booked_attempts_and_a_partial_snapshot(
    tmp_path: Path,
) -> None:
    root, data = _fixture_pair(tmp_path, c.EXTRACTION)
    with AppAdapter(c.EXTRACTION, provider="stand-in", stand_in_answers=("Prose.",)) as adapter:
        record = await run_record(adapter, count=2, data=data)
        case = record["cases"][0]
        assert adapter.usage_snapshot["calls"] == 2
        assert adapter.booked_calls == 4
        assert len(adapter.requests) == 4 * len(data.units)
    assert case["outcome"] == "error"
    assert case["error_code"] == "task_failed"
    assert case["attempts"] == 2
    assert case["calls_complete"]
    assert [call["outcome"] for call in case["calls"]] == ["error"] * 4
    assert_stand_in_submission(tmp_path, root, record)


async def test_every_audit_booking_of_an_interview_turn_is_listed() -> None:
    with AppAdapter(
        c.INTERVIEW, provider="stand-in", stand_in_answers=("Prose.", INTERVIEW_NAMED)
    ) as adapter:
        case = (await run_record(adapter))["cases"][0]
        assert adapter.booked_calls == len(adapter.requests) == 2
    assert case["outcome"] == "ok"
    assert case["calls_complete"]
    assert [(call["role"], call["outcome"]) for call in case["calls"]] == [
        ("primary", "error"),
        ("retry", "ok"),
    ]


async def test_a_run_without_usage_reports_unknown_tokens() -> None:
    with AppAdapter(
        c.INTERVIEW,
        provider="stand-in",
        stand_in_answers=("Prose.", INTERVIEW_NAMED),
        stand_in_usage=False,
    ) as adapter:
        record = await run_record(adapter)
    calls = record["cases"][0]["calls"]
    assert len(calls) == 2
    assert all(call["input_tokens"] is None and call["output_tokens"] is None for call in calls)
    assert record["totals"]["unknown_token_cases"] == 1
    assert record["totals"]["input_tokens"] is None


async def test_a_consistency_case_within_the_group_limit_needs_one_request_per_attempt() -> None:
    with AppAdapter(c.CONSISTENCY, provider="stand-in", stand_in_answers=(EMPTY,)) as adapter:
        data = load_dataset(FIXTURES, "knowledge-v1", task=c.CONSISTENCY, split="all")
        for unit in data.units:
            assert (await adapter.preview(unit))["planned_calls"] == 1
        case = (await run_record(adapter))["cases"][0]
        [request] = adapter.requests
    assert case["attempts"] == 1
    assert len(case["calls"]) == 1
    prompt = request["body"]["messages"][0]["content"]
    assert prompt.index("The Outdoor Pools 1") < prompt.index("The Outdoor Pools 2")
    assert "On the morning of 3 July 1987" in prompt
    assert "At supper she said nothing about the dive." in prompt


async def test_an_oversized_consistency_unit_is_refused_before_any_request() -> None:
    from app.kernel.testing.vendor import chat_vendor

    unit = dataset(c.CONSISTENCY).units[0]
    unit = replace(unit, payload={**unit.payload, "bodies": ["First chapter. " * 12000] * 2})
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        with AppAdapter(
            c.CONSISTENCY,
            provider="environment",
            base_url=vendor.base_url,
            model="synthetic",
        ) as adapter:
            assert (await adapter.preview(unit))["planned_calls"] > 1
            with pytest.raises(runner.IsolationError, match="call_bound_exceeded"):
                await adapter.run_unit(unit, 1)
        # A refused unit has no result frame. The receiving server can still
        # see any unintended request, independently of adapter.requests.
        requests_received = len(vendor.received)
        assert requests_received == 0


@pytest.mark.parametrize("target", [{"model": "dummy"}, {"base_url": "http://127.0.0.1:42/v1"}])
def test_the_environment_provider_is_refused_without_an_explicit_base_url_and_model(
    target: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match="missing_target"):
        AppAdapter(c.EXTRACTION, provider="environment", **target)


@pytest.mark.parametrize("url", ["http://outside.invalid/v1", "http://127.0.0.1@outside.invalid"])
def test_a_non_loopback_base_url_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="invalid_target"):
        AppAdapter(c.EXTRACTION, provider="environment", base_url=url, model="dummy")


@pytest.mark.parametrize("provider", ["fake", "stand-in"])
async def test_real_looking_environment_values_are_neither_used_nor_forwarded(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    monkeypatch.setenv("NARRE_LLM_BASE_URL", "https://outside.invalid/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-parent-secret")
    monkeypatch.setenv("NARRE_LLM_MODEL", "synthetic-parent-model")
    monkeypatch.setenv("NARRE_DATABASE_URL", "postgresql://forbidden.invalid/operational")
    monkeypatch.setenv("HTTPS_PROXY", "http://outside.invalid:81")
    with AppAdapter(c.EXTRACTION, provider=provider, stand_in_answers=(EMPTY,)) as adapter:
        record = await run_record(adapter)
        report = json.dumps([adapter.worker_environment, record, adapter.requests])
        assert adapter.worker_environment == ["PATH"]
        if provider == "stand-in":
            assert adapter.requests[0]["headers"]["authorization"] == "Bearer stand-in-not-a-key"
    assert all(
        value not in report for value in ("outside.invalid", "synthetic-parent-", "operational")
    )


def test_worker_environment_carries_only_test_database_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("NARRE_TEST_DB_PORT", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-parent-secret")
    base = {"PATH": os.environ.get("PATH", os.defpath)}
    assert worker_environment() == base
    database_url = "postgresql+asyncpg://narrare:narrare@localhost:5434"
    monkeypatch.setenv("NARRE_TEST_DATABASE_URL", database_url)
    assert worker_environment() == {**base, "NARRE_TEST_DATABASE_URL": database_url}
    monkeypatch.delenv("NARRE_TEST_DATABASE_URL")
    monkeypatch.setenv("NARRE_TEST_DB_PORT", "5434")
    assert worker_environment() == {**base, "NARRE_TEST_DB_PORT": "5434"}
    monkeypatch.setenv("NARRE_TEST_DATABASE_URL", database_url)
    assert worker_environment() == {
        **base,
        "NARRE_TEST_DATABASE_URL": database_url,
        "NARRE_TEST_DB_PORT": "5434",
    }
    monkeypatch.setenv("NARRE_TEST_DATABASE_URL", "")
    monkeypatch.setenv("NARRE_TEST_DB_PORT", "")
    assert worker_environment() == {
        **base,
        "NARRE_TEST_DATABASE_URL": "",
        "NARRE_TEST_DB_PORT": "",
    }


def test_database_port_falls_back_to_the_postgres_default() -> None:
    assert database_port("postgresql+asyncpg://narrare:narrare@localhost:5434/postgres") == 5434
    assert database_port("postgresql+asyncpg://narrare:narrare@localhost/postgres") == 5432


def test_worker_inherited_environment_strips_plumbing_in_place() -> None:
    environ = {
        "PATH": "/synthetic/bin",
        "LC_CTYPE": "C.UTF-8",
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://narrare:narrare@localhost:5434",
        "NARRE_TEST_DB_PORT": "",
    }
    assert worker_inherited_environment(environ) == ["PATH"]
    assert environ == {"PATH": "/synthetic/bin"}


def test_worker_runtime_environment_validates_and_derives_ports() -> None:
    with pytest.raises(runner.IsolationError, match="inherited_database_url"):
        worker_runtime_environment(
            {"PATH": os.defpath, "NARRE_DATABASE_URL": "postgresql://x/y"}, lambda _: ""
        )
    with pytest.raises(runner.IsolationError, match="unexpected_worker_environment"):
        worker_runtime_environment(
            {"PATH": os.defpath, "OPENAI_API_KEY": "synthetic-secret"}, lambda _: ""
        )
    environ = {
        "PATH": os.defpath,
        "LC_CTYPE": "C.UTF-8",
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://narrare:narrare@localhost:5434",
        "NARRE_TEST_DB_PORT": "5434",
    }
    before = dict(environ)
    seen: list[dict[str, str]] = []

    def resolve(database: str) -> str:
        assert database == "postgres"
        seen.append(dict(environ))
        return "postgresql+asyncpg://narrare:narrare@localhost:5434/postgres"

    inherited, ports = worker_runtime_environment(environ, resolve)
    assert seen == [before]
    assert inherited == ["PATH"]
    assert environ == {"PATH": os.defpath}
    assert ports == {5434}
    inherited, ports = worker_runtime_environment(
        {"PATH": os.defpath},
        lambda _: "postgresql+asyncpg://narrare:narrare@localhost/postgres",
    )
    assert inherited == ["PATH"]
    assert ports == {5432}


async def test_explicit_environment_provider_uses_only_the_named_dummy_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    monkeypatch.setenv("OPENAI_API_KEY", "unused-synthetic-key")
    monkeypatch.setenv("NARRE_EVAL_PROOF_KEY", "selected-synthetic-key")
    with chat_vendor() as vendor:
        vendor.set_answer(INTERVIEW_EMPTY)
        with AppAdapter(
            c.INTERVIEW,
            provider="environment",
            base_url=vendor.base_url,
            model="synthetic-local-model",
            api_key_env="NARRE_EVAL_PROOF_KEY",
        ) as adapter:
            record = await run_record(adapter)
        [request] = vendor.received
        assert request["headers"]["authorization"] == "Bearer selected-synthetic-key"
    assert record["model"]["id"] == "synthetic-local-model"
    assert record["cases"][0]["outcome"] == "abstain"
    assert "selected-synthetic-key" not in json.dumps(record)


@pytest.mark.parametrize("status", [307, 308])
async def test_redirect_is_one_failed_http_request_even_on_the_same_server(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    from app.kernel.testing import vendor

    handler = vendor._ChatHandler  # pyright: ignore[reportPrivateUsage]
    original = handler.do_POST

    def redirect(connection: Any) -> None:
        if connection.path != "/v1/chat/completions":
            original(connection)
            return
        connection._record(connection._read_json_body())
        connection.send_response(status)
        connection.send_header("Location", "/v1/unplanned")
        connection.send_header("Content-Length", "0")
        connection.end_headers()

    monkeypatch.setattr(handler, "do_POST", redirect)
    with vendor.chat_vendor() as stand:
        with AppAdapter(
            c.INTERVIEW,
            provider="environment",
            base_url=stand.base_url,
            model="synthetic",
        ) as adapter:
            case = (await run_record(adapter))["cases"][0]
        assert [request["path"] for request in stand.received] == ["/v1/chat/completions"]
    assert case["outcome"] == "error"
    assert case["calls_complete"]
    assert len(case["calls"]) == 1


def test_the_worker_refuses_an_inherited_database_url() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "scripts.ai_eval.adapters.app_worker"],
        input="",
        env=_worker_env(NARRE_DATABASE_URL="postgresql://forbidden.invalid/x"),
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert json.loads(result.stdout) == {"op": "error", "code": "inherited_database_url"}
    assert result.returncode != 0
    assert "forbidden.invalid" not in result.stderr


@pytest.mark.parametrize("operation", ["start", "cleanup"])
def test_the_database_name_is_checked_before_seed_and_drop(operation: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "scripts.ai_eval.adapters.app_worker"],
        input=json.dumps({"op": operation, "database": "narrare_v2_dev", "owner_pid": 1}) + "\n",
        env=_worker_env(),
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert json.loads(result.stdout) == {"op": "error", "code": "unsafe_database"}
    assert result.returncode != 0


@asynccontextmanager
async def _test_catalog() -> AsyncGenerator[AsyncConnection]:
    engine = create_async_engine(
        testsupport.admin_url("postgres"),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT current_user")) == "narrare"
            assert (
                await connection.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = 'narrare_v2_dev'")
                )
                is None
            )
            yield connection
    finally:
        await engine.dispose()


@asynccontextmanager
async def _decoy_database(database: str, prefix: str) -> AsyncGenerator[int]:
    checked_database(database, prefix)
    async with _test_catalog() as connection:
        await connection.execute(text(f'CREATE DATABASE "{database}"'))
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": database}
        )
        try:
            assert isinstance(oid, int)
            yield oid
        finally:
            row = (
                await connection.execute(
                    text(
                        "SELECT oid, pg_get_userbyid(datdba), shobj_description(oid, 'pg_database')"
                        " FROM pg_database WHERE datname = :name"
                    ),
                    {"name": database},
                )
            ).one_or_none()
            # The test cleans up only its own unchanged, exclusively created decoy.
            if row is not None and tuple(row) == (oid, "narrare", None):
                await connection.execute(text(f'DROP DATABASE "{database}"'))
            assert row is not None and tuple(row) == (oid, "narrare", None)


async def test_rescue_refuses_an_unproven_database_without_writing_to_it() -> None:
    prefix = f"narrare_ai_eval_{token_hex(8)}"
    database = f"{prefix}_{token_hex(8)}"
    async with _decoy_database(database, prefix) as oid:
        probe = await asyncio.to_thread(
            subprocess.run,  # fixed synthetic program, guarded DDL
            [sys.executable, "-c", PROTECTED_WORKER],
            input=json.dumps(
                {
                    "op": "cleanup",
                    "database": database,
                    "prefix": prefix,
                    "owner_pid": os.getpid(),
                    "lease": token_hex(16),
                    "database_oid": oid,
                }
            )
            + "\n",
            env=_worker_env(),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        assert json.loads(probe.stdout) == {"op": "error", "code": "database_ownership_unproven"}
        assert probe.returncode != 0


async def test_database_creation_never_adopts_a_racing_database() -> None:
    prefix = f"narrare_ai_eval_{token_hex(8)}"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        PROTECTED_WORKER,
        env=_worker_env(),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write((json.dumps({"op": "prepare", "prefix": prefix}) + "\n").encode())
        await process.stdin.drain()
        prepared = json.loads(await process.stdout.readline())
        assert prepared["op"] == "prepared"
        database = checked_database(prepared["database"], prefix)
        async with _decoy_database(database, prefix):
            output, _ = await asyncio.wait_for(
                process.communicate(
                    (
                        json.dumps(
                            {
                                "op": "start",
                                "task": c.EXTRACTION,
                                "provider": "fake",
                                "lease": token_hex(16),
                            }
                        )
                        + "\n"
                    ).encode()
                ),
                timeout=10,
            )
            assert output is not None
            assert json.loads(output) == {"op": "error", "code": "database_name_collision"}
            assert process.returncode != 0
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


def test_rescue_requires_both_the_recorded_oid_and_the_run_lease() -> None:
    with AppAdapter(c.EXTRACTION, provider="fake") as adapter:
        database = adapter.database
        prefix = adapter._prefix  # pyright: ignore[reportPrivateUsage]
        lease = adapter._lease  # pyright: ignore[reportPrivateUsage]
        oid = adapter._database_oid  # pyright: ignore[reportPrivateUsage]
        assert database is not None and oid is not None
        for presented_lease, presented_oid in (
            (lease, None),
            (lease, oid + 1),
            (token_hex(16), oid),
        ):
            probe = subprocess.run(  # noqa: S603 - fixed synthetic program, guarded DDL
                [sys.executable, "-c", PROTECTED_WORKER],
                input=json.dumps(
                    {
                        "op": "cleanup",
                        "database": database,
                        "prefix": prefix,
                        "lease": presented_lease,
                        "database_oid": presented_oid,
                    }
                )
                + "\n",
                env=_worker_env(),
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
            )
            assert json.loads(probe.stdout) == {
                "op": "error",
                "code": "database_ownership_unproven",
            }
            assert probe.returncode != 0
    assert adapter.database_dropped
    _assert_database_absent(database)


async def test_worker_refuses_a_replacement_database_before_schema_init() -> None:
    # Block the migration even in RED. Only the test can create or remove the
    # same-name decoy, and rescue can remove the original certified resource.
    code = PROTECTED_WORKER.replace(
        "import runpy",
        """
from app.kernel.db import init
async def protect_init(_url):
    import sys
    print("synthetic_database_init_attempted", file=sys.stderr, flush=True)
    raise IsolationError("synthetic_database_init_blocked")
init.init_schema = protect_init
import runpy
""",
    )
    prefix = f"narrare_ai_eval_{token_hex(8)}"
    lease = token_hex(16)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        code,
        env=_worker_env(),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write((json.dumps({"op": "prepare", "prefix": prefix}) + "\n").encode())
        await process.stdin.drain()
        prepared = json.loads(await process.stdout.readline())
        assert prepared["op"] == "prepared"
        database = checked_database(prepared["database"], prefix)
        process.stdin.write(
            (
                json.dumps(
                    {
                        "op": "start",
                        "task": c.EXTRACTION,
                        "provider": "fake",
                        "lease": lease,
                    }
                )
                + "\n"
            ).encode()
        )
        await process.stdin.drain()
        created = json.loads(await process.stdout.readline())
        assert created["op"] == "created"
        cleanup = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "scripts.ai_eval.adapters.app_worker"],
            env=_worker_env(),
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
            input=json.dumps(
                {
                    "op": "cleanup",
                    "database": database,
                    "prefix": prefix,
                    "lease": lease,
                    "database_oid": created["database_oid"],
                }
            )
            + "\n",
        )
        assert json.loads(cleanup.stdout) == {"op": "stopped", "database_dropped": True}
        async with _decoy_database(database, prefix):
            output, diagnostics = await asyncio.wait_for(
                process.communicate(b'{"op":"activate"}\n'), timeout=10
            )
            assert output is not None and diagnostics is not None
            assert b"synthetic_database_init_attempted" not in diagnostics
            assert json.loads(output) == {"op": "error", "code": "database_ownership_unproven"}
            assert process.returncode != 0
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


def test_worker_failed_reports_diagnostics(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("NARRE_TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("NARRE_TEST_DB_PORT", "not-a-port")
    stderr_path = tmp_path / "worker.stderr"
    adapter = AppAdapter(
        c.EXTRACTION,
        provider="fake",
        worker_stderr_path=stderr_path,
    )
    with pytest.raises(runner.IsolationError, match="worker_failed") as caught, adapter:
        pass
    assert str(caught.value) == "worker_failed"
    assert caught.value.diagnostics is not None
    assert "worker exit code: 1" in caught.value.diagnostics
    assert "Traceback (most recent call last)" in caught.value.diagnostics
    assert "ValueError" in caught.value.diagnostics


def test_worker_failed_diagnostics_ignore_earlier_stderr_from_the_same_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("NARRE_TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("NARRE_TEST_DB_PORT", "not-a-port")
    stderr_path = tmp_path / "worker.stderr"
    stderr_path.write_text(
        "Traceback (most recent call last):\nValueError: earlier worker sentinel\n",
        encoding="utf-8",
    )
    adapter = AppAdapter(
        c.EXTRACTION,
        provider="fake",
        worker_stderr_path=stderr_path,
    )
    with pytest.raises(runner.IsolationError, match="worker_failed") as caught, adapter:
        pass
    assert str(caught.value) == "worker_failed"
    assert caught.value.diagnostics is not None
    assert "worker exit code: 1" in caught.value.diagnostics
    assert "Traceback (most recent call last)" in caught.value.diagnostics
    assert "ValueError" in caught.value.diagnostics
    assert "earlier worker sentinel" not in caught.value.diagnostics


def test_stderr_tail_without_new_bytes_is_empty(tmp_path: Path) -> None:
    from scripts.ai_eval.adapters.app import _Pipe  # pyright: ignore[reportPrivateUsage]

    stderr_path = tmp_path / "worker.stderr"
    stderr_path.write_text("earlier worker sentinel\n", encoding="utf-8")
    pipe = _Pipe(stderr_path=stderr_path)
    try:
        assert pipe._stderr_tail() == "(empty)"  # pyright: ignore[reportPrivateUsage]
    finally:
        pipe.close()


def test_an_early_worker_exit_leaves_no_database_behind(tmp_path: Path) -> None:
    stderr_path = tmp_path / "worker.stderr"
    adapter = AppAdapter(
        c.EXTRACTION,
        provider="stand-in",
        stand_in_crash_after="start",
        worker_stderr_path=stderr_path,
    )
    with pytest.raises(runner.IsolationError) as caught, adapter:
        pytest.fail("the worker should have exited before start completed")
    if str(caught.value) != "worker_exited":
        pytest.fail(
            f"expected worker_exited, got {str(caught.value)!r}\n"
            f"diagnostics:\n{caught.value.diagnostics}"
        )
    assert adapter.database is not None
    assert adapter.database_dropped
    _assert_database_absent(adapter.database)


def _assert_database_absent(database: str) -> None:
    code = """
import asyncio
import sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db.testsupport import admin_url

async def check():
    engine = create_async_engine(admin_url("postgres"))
    try:
        async with engine.connect() as connection:
            assert not await connection.scalar(text(
                'SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = :name)'
                ' OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :name)'
            ), {'name': sys.argv[1]})
    finally:
        await engine.dispose()

asyncio.run(check())
"""
    subprocess.run(  # noqa: S603 - fixed query with a bound parameter
        [sys.executable, "-c", code, database],
        env=_worker_env(),
        timeout=5,
        check=True,
    )


def test_an_interrupted_parent_leaves_no_database_behind() -> None:
    code = """
import signal
from scripts.ai_eval.adapters.app import AppAdapter
with AppAdapter("knowledge.extract-entities", provider="fake") as adapter:
    print(adapter.database, flush=True)
    signal.pause()
"""
    with subprocess.Popen(  # noqa: S603 - fixed interpreter and synthetic program
        [sys.executable, "-c", code],
        env=_worker_env(),
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdout is not None
        try:
            database = process.stdout.readline().strip()
            assert database.startswith("narrare_ai_eval_")
        finally:
            process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 128 + signal.SIGTERM
    _assert_database_absent(database)


def test_sigterm_during_stop_still_rescues_the_database() -> None:
    code = """
import json
import signal
from scripts.ai_eval.adapters.app import AppAdapter

with AppAdapter("knowledge.extract-entities", provider="fake") as adapter:
    pipe = adapter._pipe
    assert pipe is not None
    exchange = pipe.exchange
    def at_stop(message, seconds):
        if message["op"] == "stop":
            print(json.dumps({
                "op": "cleanup", "database": adapter.database, "prefix": adapter._prefix,
                "lease": adapter._lease, "database_oid": adapter._database_oid,
            }), flush=True)
        return exchange(message, seconds)
    pipe.exchange = at_stop
    adapter._deadline = 1.0
    pipe.process.send_signal(signal.SIGSTOP)
"""
    with subprocess.Popen(  # noqa: S603 - fixed synthetic program, signals its own worker
        [sys.executable, "-c", code],
        env=_worker_env(),
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdout is not None
        rescue = json.loads(process.stdout.readline())
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=12) == 128 + signal.SIGTERM
    try:
        _assert_database_absent(rescue["database"])
    except subprocess.CalledProcessError:
        # Preserve the failing assertion while rescuing only this test's
        # proven resources, so running the regression in RED is safe.
        cleanup = subprocess.run(
            [sys.executable, "-m", "scripts.ai_eval.adapters.app_worker"],
            env=_worker_env(),
            input=json.dumps(rescue) + "\n",
            text=True,
            capture_output=True,
            timeout=10,
            check=True,
        )
        assert json.loads(cleanup.stdout) == {"op": "stopped", "database_dropped": True}
        raise


async def test_a_worker_timeout_leaves_no_database_behind() -> None:
    adapter = AppAdapter(c.EXTRACTION, provider="fake")
    with pytest.raises(runner.IsolationError, match="worker_timeout"), adapter:
        assert adapter._pipe is not None  # pyright: ignore[reportPrivateUsage]
        adapter._pipe.process.send_signal(signal.SIGSTOP)  # pyright: ignore[reportPrivateUsage]
        adapter._deadline = 0.1  # pyright: ignore[reportPrivateUsage]
        await adapter.run_unit(dataset(c.EXTRACTION).units[0], 1)
    assert adapter.database is not None
    _assert_database_absent(adapter.database)


def test_a_malformed_stop_reply_does_not_skip_database_verification() -> None:
    with AppAdapter(c.EXTRACTION, provider="fake") as adapter:
        pipe = adapter._pipe  # pyright: ignore[reportPrivateUsage]
        assert pipe is not None
        pipe.buffer.extend(b"invalid json\n")
    assert adapter.database_dropped
    assert adapter.database is not None
    _assert_database_absent(adapter.database)


async def test_a_stream_without_done_does_not_count_as_an_answer() -> None:
    with AppAdapter(
        c.INTERVIEW,
        provider="stand-in",
        stand_in_answers=(INTERVIEW_NAMED,),
        stand_in_omit_done=True,
    ) as adapter:
        case = (await run_record(adapter))["cases"][0]
        assert len(adapter.requests) == 1
        assert adapter.booked_calls == 1
    assert case["outcome"] == "error"
    assert case["calls_complete"]
    assert case["calls"][0]["outcome"] == "error"
    assert case["calls"][0]["input_tokens"] == 12


async def test_the_run_facts_come_from_the_executed_run() -> None:
    with AppAdapter(
        c.EXTRACTION, provider="stand-in", model="ignored", stand_in_answers=(EMPTY,)
    ) as adapter:
        record = await run_record(adapter)
        observed = adapter.observed
    assert record["model"]["id"] == observed["model"]["value"] != "ignored"
    assert record["model"]["origin"]["id"] == "observed"
    assert record["prompt"]["fingerprint"] == observed["prompt_version"]["value"]
    assert record["cases"][0]["schema_version"] == observed["schema_version"]["value"]
    assert observed["model_config_hash"]["origin"] == "observed"
    assert record["settings"]["max_output_tokens"] is None
    assert (
        record["environment"]["lock_sha256"]
        == hashlib.sha256((runner.repository_root() / "uv.lock").read_bytes()).hexdigest()
    )
    assert record["environment"]["postgres"]
    assert record["environment"]["pgvector"]
    assert record["environment"]["schema_revision"]


async def test_mixed_model_config_hashes_refuse_the_record(monkeypatch: pytest.MonkeyPatch) -> None:
    with AppAdapter(c.EXTRACTION, provider="fake") as adapter:
        received = adapter._exchange  # pyright: ignore[reportPrivateUsage]

        def mixed(message: dict[str, Any]) -> dict[str, Any]:
            result = received(message)
            if result.get("case_id") == dataset(c.EXTRACTION).units[1].case_id:
                result["observed"]["model_config_hash"]["value"] = "0" * 64
            return result

        monkeypatch.setattr(adapter, "_exchange", mixed)
        with pytest.raises(runner.IsolationError, match="mixed_model_config"):
            await run_record(adapter, count=2)


@pytest.mark.parametrize("task", [c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW])
def test_knowledge_cli_stand_in_reaches_record_and_private_sheet(task: str, tmp_path: Path) -> None:
    from scripts.ai_eval import __main__ as cli

    raw = tmp_path / "raw"
    raw.mkdir(mode=0o700)
    out = tmp_path / "runs"
    assert (
        cli.main(
            [
                "run",
                "--adapter",
                "app",
                "--provider",
                "stand-in",
                "--dataset",
                "knowledge-v1",
                "--task",
                task,
                "--split",
                "dev",
                "--lang",
                "en",
                "--variant",
                "cli",
                "--out",
                str(out),
                "--keep-raw",
                str(raw),
            ]
        )
        == 0
    )
    [record] = out.glob("*.json")
    assert cli.main(["validate", str(record)]) == 0
    result = json.loads(record.read_bytes())
    assert result["execution"]["form"] == "product-stand-in"
    assert all(case["calls_complete"] and case["calls"] for case in result["cases"])
    assert result["totals"]["n_error"] == 0
    if task == c.CONSISTENCY:
        sheet = tmp_path / "sheet"
        sheet.mkdir(mode=0o700)
        assert (
            cli.main(
                [
                    "human",
                    "prepare-knowledge",
                    str(record),
                    str(raw),
                    "--n",
                    "1",
                    "--seed",
                    "1",
                    "--out",
                    str(sheet),
                ]
            )
            == 0
        )
        assert (sheet / "sheet-1.md").is_file()
