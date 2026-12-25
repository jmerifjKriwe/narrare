"""The llm usage privacy migration: schema, data move, cleanup and refusal.

Replays the real history to the previous head, seeds an empty and a populated
database, upgrades to head and pins the bucket, snapshot, profile-mark, orphan
job cleanup and drop of llm_calls. Downgrade refuses and leaves head untouched.
"""

import asyncio
import json
from datetime import UTC, datetime
from os import environ
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.kernel.db.migrate import (
    default_config,
    diff_against_models,
    head_revision,
)
from app.kernel.db.testsupport import drop_every_table
from app.kernel.llm.usage import summarise

if TYPE_CHECKING:
    from collections.abc import Iterator

    from alembic.config import Config

REVISION = "b7e4c1a9f203"
PREVIOUS = "dd4b8de714ac"


@pytest.fixture(autouse=True)
def _restore_url() -> Iterator[None]:
    previous = environ.get("NARRE_DATABASE_URL")
    yield
    if previous is None:
        environ.pop("NARRE_DATABASE_URL", None)
    else:
        environ["NARRE_DATABASE_URL"] = previous


@pytest.fixture(autouse=True)
def _skip_backup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_MIGRATION_BACKUP", "skip")


def _config(url: str) -> Config:
    environ["NARRE_DATABASE_URL"] = url
    return default_config()


async def _models_diff(url: str) -> list[Any]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(lambda sc: diff_against_models(_config(url), sc))
    finally:
        await engine.dispose()


async def _version_row(url: str) -> str | None:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(text("SELECT version_num FROM alembic_version"))
    finally:
        await engine.dispose()


async def _upgrade_to(url: str, revision: str) -> None:
    await asyncio.to_thread(command.upgrade, _config(url), revision)


async def _upgrade_head(url: str) -> None:
    await asyncio.to_thread(command.upgrade, _config(url), "head")


async def _scalar(url: str, sql: str, params: dict[str, Any] | None = None) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(text(sql), params or {})
    finally:
        await engine.dispose()


async def test_empty_database_upgrades_to_one_head_with_models_equal(url: str) -> None:
    await drop_every_table(url)
    await _upgrade_head(url)
    head = head_revision()
    assert head
    assert await _version_row(url) == head
    assert await _models_diff(url) == []

    assert await _scalar(url, "SELECT to_regclass('public.llm_calls')") is None
    assert await _scalar(url, "SELECT to_regclass('public.llm_usage_daily')") is not None
    assert await _scalar(url, "SELECT to_regclass('public.llm_attempt_keys')") is not None
    assert (
        await _scalar(
            url,
            "SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_llm_attempt_keys_created_at'",
        )
        == 1
    )
    assert (
        await _scalar(
            url,
            "SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_llm_attempt_keys_user_id'",
        )
        == 1
    )
    for column in (
        "usage_calls",
        "usage_errors",
        "usage_input_tokens",
        "usage_output_tokens",
        "usage_cost_usd",
        "usage_latency_ms",
    ):
        assert (
            await _scalar(
                url,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'analysis_runs' "
                "AND column_name = :column",
                {"column": column},
            )
            == 1
        )
    for column in ("last_error_code", "last_error_at"):
        assert (
            await _scalar(
                url,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'provider_profiles' "
                "AND column_name = :column",
                {"column": column},
            )
            == 1
        )


async def test_every_revision_refuses_a_downgrade(url: str) -> None:
    """The privacy revision and the current head both refuse a downgrade."""
    await drop_every_table(url)
    await _upgrade_head(url)
    head = head_revision()
    for revision_id in dict.fromkeys((REVISION, head)):
        revision = ScriptDirectory.from_config(_config(url)).get_revision(revision_id)
        assert revision is not None
        with pytest.raises(RuntimeError) as refused:
            revision.module.downgrade()
        message = str(refused.value)
        assert "downgrade is not supported" in message
        assert "pre-migration dump" in message
    assert await _version_row(url) == head
    assert await _scalar(url, "SELECT to_regclass('public.llm_calls')") is None


ANSWER_MARKER = "REJECTED ANSWER EXCERPT"
"""A legacy failed job's error excerpt that the upgrade must not retain."""

T1 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 1, 23, 59, tzinfo=UTC)
T3 = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)


def _call_values(
    *,
    user_id: UUID,
    task_key: str,
    provider_kind: str,
    model: str,
    created_at: datetime,
    status: str = "ok",
    input_tokens: int | None = 100,
    output_tokens: int | None = 50,
    cost_usd: float | None = 0.25,
    latency_ms: int = 10,
    run_id: UUID | None = None,
    job_id: UUID | None = None,
    profile_id: UUID | None = None,
    error_code: str | None = None,
    novel_id: UUID | None = None,
    prompt_key: str | None = None,
    label: str = "call",
) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "user_id": user_id,
        "novel_id": novel_id,
        "profile_id": profile_id,
        "job_id": job_id,
        "run_id": run_id,
        "task_key": task_key,
        "prompt_key": prompt_key,
        "provider_kind": provider_kind,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
        "latency_ms": latency_ms,
        "status": status,
        "error": None if status == "ok" else "SECRET ERROR SENTENCE",
        "error_code": error_code,
        "prompt_text": f"SECRET PROMPT {label}",
        "response_text": f"SECRET ANSWER {label}",
        "truncated": False,
        "created_at": created_at,
    }


async def _insert_previous(url: str) -> dict[str, Any]:
    user_a, user_b = uuid4(), uuid4()
    novel_1, novel_2 = uuid4(), uuid4()
    chapter_1, chapter_2 = uuid4(), uuid4()
    provider = uuid4()
    profile_fail, profile_clean, profile_codeless, profile_multi = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    (
        job_run_1,
        job_run_2,
        job_run_4,
        job_orphan_novel,
        job_orphan_chapter,
        job_existing_chapter,
        job_unrelated,
    ) = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    run_1, run_2, run_3, run_4 = uuid4(), uuid4(), uuid4(), uuid4()
    missing = uuid4()

    calls = [
        # Bucket test rows (chat.ask / model-x and writing.continuation / fake)
        _call_values(
            user_id=user_a,
            task_key="chat.ask",
            provider_kind="openai-chat",
            model="model-x",
            created_at=T1,
            profile_id=profile_clean,
            label="b1",
        ),
        _call_values(
            user_id=user_a,
            task_key="chat.ask",
            provider_kind="openai-chat",
            model="model-x",
            created_at=T2,
            status="error",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
            latency_ms=12,
            error_code="provider-auth",
            profile_id=profile_clean,
            label="b2",
        ),
        _call_values(
            user_id=user_a,
            task_key="chat.ask",
            provider_kind="openai-chat",
            model="model-x",
            created_at=T3,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            profile_id=profile_multi,
            label="b3",
        ),
        _call_values(
            user_id=user_a,
            task_key="writing.continuation",
            provider_kind="fake",
            model="fake",
            created_at=T1,
            input_tokens=5,
            output_tokens=5,
            cost_usd=0.0,
            profile_id=profile_codeless,
            label="b4",
        ),
        _call_values(
            user_id=user_a,
            task_key="settings.test",
            provider_kind="fake",
            model="fake",
            created_at=datetime(2026, 12, 5, 10, 0, tzinfo=UTC),
            status="error",
            error_code="provider-auth",
            input_tokens=1,
            output_tokens=1,
            cost_usd=0.0,
            latency_ms=1,
            profile_id=profile_fail,
            label="m1",
        ),
        _call_values(
            user_id=user_a,
            task_key="settings.test",
            provider_kind="fake",
            model="fake",
            created_at=datetime(2026, 12, 5, 11, 0, tzinfo=UTC),
            input_tokens=1,
            output_tokens=1,
            cost_usd=0.0,
            latency_ms=1,
            profile_id=profile_fail,
            label="m2",
        ),
        _call_values(
            user_id=user_a,
            task_key="settings.test",
            provider_kind="fake",
            model="fake",
            created_at=datetime(2026, 12, 5, 12, 0, tzinfo=UTC),
            status="error",
            error_code=None,
            input_tokens=1,
            output_tokens=1,
            cost_usd=0.0,
            latency_ms=1,
            profile_id=profile_codeless,
            label="m3",
        ),
        _call_values(
            user_id=user_b,
            task_key="chat.ask",
            provider_kind="openai-chat",
            model="model-x",
            created_at=T1,
            input_tokens=999,
            output_tokens=999,
            cost_usd=9.99,
            label="b5",
        ),
        # Run 1: two run_id rows and one job fallback; error and code semantics.
        _call_values(
            user_id=user_a,
            task_key="knowledge.extract-entities",
            provider_kind="openai-chat",
            model="model-run",
            created_at=datetime(2026, 12, 4, 9, 0, tzinfo=UTC),
            run_id=run_1,
            job_id=job_run_1,
            novel_id=novel_1,
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.2,
            latency_ms=10,
            label="c1",
        ),
        _call_values(
            user_id=user_a,
            task_key="knowledge.extract-entities",
            provider_kind="openai-chat",
            model="model-run",
            created_at=datetime(2026, 12, 4, 9, 1, tzinfo=UTC),
            run_id=None,
            job_id=job_run_1,
            novel_id=novel_1,
            status="error",
            error_code="extraction-failed",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
            latency_ms=7,
            label="c2",
        ),
        _call_values(
            user_id=user_a,
            task_key="knowledge.extract-entities",
            provider_kind="openai-chat",
            model="model-run",
            created_at=datetime(2026, 12, 4, 9, 2, tzinfo=UTC),
            run_id=run_1,
            job_id=None,
            novel_id=novel_1,
            status="ok",
            error_code="extraction-failed",
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.2,
            latency_ms=3,
            label="c3",
        ),
        # Run 2: job fallback only, unpriced cost, known tokens.
        _call_values(
            user_id=user_a,
            task_key="knowledge.check-consistency",
            provider_kind="openai-chat",
            model="model-run",
            created_at=datetime(2026, 12, 4, 9, 5, tzinfo=UTC),
            run_id=None,
            job_id=job_run_2,
            novel_id=novel_2,
            input_tokens=10,
            output_tokens=20,
            cost_usd=None,
            latency_ms=5,
            label="c4",
        ),
        # Another user's row with run_4's ids never enters run 4.
        _call_values(
            user_id=user_b,
            task_key="knowledge.check-consistency",
            provider_kind="openai-chat",
            model="model-run",
            created_at=datetime(2026, 12, 4, 9, 6, tzinfo=UTC),
            run_id=run_4,
            job_id=job_run_4,
            input_tokens=999,
            output_tokens=999,
            cost_usd=9.99,
            latency_ms=99,
            label="c5",
        ),
    ]

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            for user in (user_a, user_b):
                await connection.execute(
                    text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                    {"id": user},
                )
            for novel, chapter_id, title in (
                (novel_1, chapter_1, "Buch Eins"),
                (novel_2, chapter_2, "Buch Zwei"),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                        "VALUES (:id, :user_id, :title, now(), now())"
                    ),
                    {"id": novel, "user_id": user_a, "title": title},
                )
                await connection.execute(
                    text(
                        "INSERT INTO chapters "
                        "(id, user_id, novel_id, title, position, created_at, updated_at) "
                        "VALUES (:id, :user_id, :novel_id, 'Kapitel', 1, now(), now())"
                    ),
                    {"id": chapter_id, "user_id": user_a, "novel_id": novel},
                )
            await connection.execute(
                text(
                    "INSERT INTO llm_providers "
                    "(id, user_id, name, kind, base_url, models_url, vendor, api_key, "
                    "api_key_hint, created_at, updated_at) "
                    "VALUES (:id, :user_id, 'Provider', 'openai-chat', "
                    "'https://api.vendor.example/v1', NULL, 'acme', '', NULL, now(), now())"
                ),
                {"id": provider, "user_id": user_a},
            )
            for profile, name in (
                (profile_fail, "fail"),
                (profile_clean, "clean"),
                (profile_codeless, "codeless"),
                (profile_multi, "multi"),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO provider_profiles "
                        "(id, user_id, name, provider_id, model, is_default, "
                        "created_at, updated_at) "
                        "VALUES (:id, :user_id, :name, :provider_id, 'model-x', false, "
                        "now(), now())"
                    ),
                    {
                        "id": profile,
                        "user_id": user_a,
                        "name": name,
                        "provider_id": provider,
                    },
                )
            for job_id, payload, status, error, retry in (
                (
                    job_run_1,
                    {"novel_id": str(novel_1)},
                    "failed",
                    f"MalformedAnswerError: not a JSON array of entities: {ANSWER_MARKER}",
                    1,
                ),
                (job_run_2, {"novel_id": str(novel_2)}, "queued", None, 0),
                (job_run_4, {"novel_id": str(novel_1)}, "queued", None, 0),
                (job_orphan_novel, {"novel_id": str(missing)}, "failed", "orphan error", 1),
                (job_orphan_chapter, {"chapter_id": str(missing)}, "queued", None, 0),
                (job_existing_chapter, {"chapter_id": str(chapter_1)}, "queued", None, 0),
                (job_unrelated, {"kind": "reembed"}, "failed", "unrelated failure kept", 1),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO jobs "
                        "(id, user_id, kind, status, progress, error, retry_count, payload, "
                        "result, created_at, updated_at) "
                        "VALUES (:id, :user_id, 'check-consistency', :status, NULL, :error,"
                        " :retry, CAST(:payload AS json), NULL, now(), now())"
                    ),
                    {
                        "id": job_id,
                        "user_id": user_a,
                        "payload": json.dumps(payload),
                        "status": status,
                        "error": error,
                        "retry": retry,
                    },
                )
            for run_id, job_id, novel, analysis in (
                (run_1, job_run_1, novel_1, "knowledge.extract-entities"),
                (run_2, job_run_2, novel_2, "knowledge.check-consistency"),
                (run_3, None, novel_1, "knowledge.check-consistency"),
                (run_4, job_run_4, novel_1, "knowledge.check-consistency"),
            ):
                await connection.execute(
                    text(
                        "INSERT INTO analysis_runs "
                        "(id, user_id, job_id, novel_id, analysis, created_at) "
                        "VALUES (:id, :user_id, :job_id, :novel_id, :analysis, now())"
                    ),
                    {
                        "id": run_id,
                        "user_id": user_a,
                        "job_id": job_id,
                        "novel_id": novel,
                        "analysis": analysis,
                    },
                )
            for call in calls:
                await connection.execute(
                    text(
                        "INSERT INTO llm_calls "
                        "(id, user_id, novel_id, profile_id, job_id, run_id, task_key, "
                        "prompt_key, provider_kind, model, input_tokens, output_tokens, "
                        "cost_usd, latency_ms, status, error, error_code, prompt_text, "
                        "response_text, truncated, created_at) "
                        "VALUES (:id, :user_id, :novel_id, :profile_id, :job_id, :run_id, "
                        ":task_key, :prompt_key, :provider_kind, :model, :input_tokens, "
                        ":output_tokens, :cost_usd, :latency_ms, :status, :error, :error_code, "
                        ":prompt_text, :response_text, :truncated, :created_at)"
                    ),
                    call,
                )
    finally:
        await engine.dispose()
    return {
        "user_a": user_a,
        "user_b": user_b,
        "novel_1": novel_1,
        "novel_2": novel_2,
        "profile_fail": profile_fail,
        "profile_clean": profile_clean,
        "profile_codeless": profile_codeless,
        "profile_multi": profile_multi,
        "run_1": run_1,
        "run_2": run_2,
        "run_3": run_3,
        "run_4": run_4,
        "job_run_1": job_run_1,
        "job_run_2": job_run_2,
        "job_run_4": job_run_4,
        "job_orphan_novel": job_orphan_novel,
        "job_orphan_chapter": job_orphan_chapter,
        "job_existing_chapter": job_existing_chapter,
        "job_unrelated": job_unrelated,
    }


async def _seed_previous(url: str) -> dict[str, Any]:
    await drop_every_table(url)
    await _upgrade_to(url, PREVIOUS)
    return await _insert_previous(url)


async def test_populated_database_moves_calls_into_buckets_snapshots_marks_and_cleanup(
    url: str,
) -> None:
    ids = await _seed_previous(url)
    await _upgrade_head(url)
    assert await _models_diff(url) == []
    assert await _scalar(url, "SELECT to_regclass('public.llm_calls')") is None

    # Buckets: exact additive aggregates per (user, day, task, kind, model).
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT user_id, day, task_key, provider_kind, model, calls, errors, "
                        "input_tokens, input_tokens_unknown, output_tokens, "
                        "output_tokens_unknown, cost_usd, priced_calls "
                        "FROM llm_usage_daily ORDER BY user_id, day, task_key, model"
                    )
                )
            ).all()
    finally:
        await engine.dispose()
    by_key = {
        (row.user_id, row.day.isoformat(), row.task_key, row.provider_kind, row.model): tuple(row)[
            5:
        ]
        for row in rows
    }
    assert by_key[(ids["user_a"], "2026-12-01", "chat.ask", "openai-chat", "model-x")] == (
        2,
        1,
        100,
        1,
        50,
        1,
        pytest.approx(0.25),
        1,
    )
    assert by_key[(ids["user_a"], "2026-12-02", "chat.ask", "openai-chat", "model-x")] == (
        1,
        0,
        0,
        0,
        0,
        0,
        0.0,
        1,
    )
    assert by_key[(ids["user_a"], "2026-12-01", "writing.continuation", "fake", "fake")] == (
        1,
        0,
        5,
        0,
        5,
        0,
        0.0,
        1,
    )
    assert by_key[(ids["user_b"], "2026-12-01", "chat.ask", "openai-chat", "model-x")] == (
        1,
        0,
        999,
        0,
        999,
        0,
        pytest.approx(9.99),
        1,
    )
    assert by_key[(ids["user_a"], "2026-12-05", "settings.test", "fake", "fake")] == (
        3,
        2,
        3,
        0,
        3,
        0,
        0.0,
        3,
    )

    # Summaries over the migrated buckets equal the old summary totals.
    old_engine = create_async_engine(url)
    try:
        async with AsyncSession(old_engine) as session:
            summary_a = await summarise(session, ids["user_a"], days=0)
            summary_b = await summarise(session, ids["user_b"], days=0)
    finally:
        await old_engine.dispose()
    assert summary_a.totals.calls == 11
    assert summary_a.totals.errors == 4
    assert summary_b.totals.calls == 2
    assert summary_b.totals.errors == 0
    assert summary_b.totals.cost_usd == pytest.approx(19.98)

    # Run snapshots: exact strict sums, job fallback, error predicate, no-call run.
    async with engine.connect() as connection:
        runs = {
            row.id: (
                row.usage_calls,
                row.usage_errors,
                row.usage_input_tokens,
                row.usage_output_tokens,
                row.usage_cost_usd,
                row.usage_latency_ms,
            )
            for row in (
                await connection.execute(
                    text(
                        "SELECT id, usage_calls, usage_errors, usage_input_tokens, "
                        "usage_output_tokens, usage_cost_usd, usage_latency_ms "
                        "FROM analysis_runs"
                    )
                )
            ).all()
        }
        profiles = {
            row.id: (row.last_error_code, row.last_error_at)
            for row in (
                await connection.execute(
                    text("SELECT id, last_error_code, last_error_at FROM provider_profiles")
                )
            ).all()
        }
        surviving_jobs = set(
            (await connection.execute(text("SELECT id FROM jobs"))).scalars().all()
        )
    await engine.dispose()

    assert runs[ids["run_1"]] == (3, 2, None, None, None, 20)
    assert runs[ids["run_2"]] == (1, 0, 10, 20, None, 5)
    assert runs[ids["run_3"]] == (0, 0, None, None, None, None)
    assert runs[ids["run_4"]] == (0, 0, None, None, None, None)

    # Profile marks: newest row per profile, coded failure only.
    assert profiles[ids["profile_clean"]][0] == "provider-auth"
    assert profiles[ids["profile_clean"]][1] is not None
    assert profiles[ids["profile_fail"]] == (None, None)
    assert profiles[ids["profile_codeless"]] == (None, None)
    assert profiles[ids["profile_multi"]] == (None, None)

    # Orphan book jobs gone; existing and unrelated jobs kept.
    assert ids["job_orphan_novel"] not in surviving_jobs
    assert ids["job_orphan_chapter"] not in surviving_jobs
    assert ids["job_run_1"] in surviving_jobs
    assert ids["job_run_2"] in surviving_jobs
    assert ids["job_run_4"] in surviving_jobs
    assert ids["job_existing_chapter"] in surviving_jobs
    assert ids["job_unrelated"] in surviving_jobs

    # The legacy failed book job kept its status/retry fields but its error
    # cannot retain the rejected-answer excerpt; unrelated jobs keep theirs.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            failed_job = (
                await connection.execute(
                    text("SELECT status, retry_count, error FROM jobs WHERE id = :id"),
                    {"id": ids["job_run_1"]},
                )
            ).one()
            unrelated_error = await connection.scalar(
                text("SELECT error FROM jobs WHERE id = :id"), {"id": ids["job_unrelated"]}
            )
    finally:
        await engine.dispose()
    assert failed_job.status == "failed"
    assert failed_job.retry_count == 1
    assert failed_job.error in (
        "AI job failed; error details were not retained.",
        None,
    )
    assert ANSWER_MARKER not in (failed_job.error or "")
    assert unrelated_error == "unrelated failure kept"

    # No surviving table carries the removed per-call text or subject columns.
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            bad_columns = (
                await connection.execute(
                    text(
                        "SELECT table_name, column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND ("
                        "column_name IN ('prompt_text', 'response_text', 'prompt_key', "
                        "'run_id', 'job_id', 'profile_id', 'novel_id', 'error', 'truncated')"
                        ") AND table_name IN ('llm_usage_daily', 'llm_attempt_keys')"
                    )
                )
            ).all()
            assert bad_columns == []
            tables = (
                (
                    await connection.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            for table in tables:
                text_columns = (
                    (
                        await connection.execute(
                            text(
                                "SELECT column_name FROM information_schema.columns "
                                "WHERE table_schema = 'public' AND table_name = :table "
                                "AND data_type IN ('text', 'character varying', 'json', 'jsonb')"
                            ),
                            {"table": table},
                        )
                    )
                    .scalars()
                    .all()
                )
                for col in text_columns:
                    for marker in ("SECRET ", ANSWER_MARKER):
                        found = await connection.scalar(
                            text(
                                f'SELECT count(*) FROM "{table}" '  # noqa: S608
                                f'WHERE CAST("{col}" AS text) LIKE :pattern'
                            ),
                            {"pattern": f"%{marker}%"},
                        )
                        assert found == 0, (table, col, marker)
    finally:
        await engine.dispose()

    # A second upgrade is a no-op; re-running the mover on an empty table changes nothing.
    before = await _scalar(url, "SELECT count(*) FROM llm_usage_daily")
    await _upgrade_head(url)
    assert await _scalar(url, "SELECT count(*) FROM llm_usage_daily") == before

    revision = ScriptDirectory.from_config(_config(url)).get_revision(REVISION)
    assert revision is not None
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "CREATE TABLE llm_calls ("
                    "id uuid PRIMARY KEY, user_id uuid NOT NULL, task_key varchar(100) NOT NULL, "
                    "provider_kind varchar(40) NOT NULL, model varchar(200) NOT NULL, "
                    "status varchar(16) NOT NULL, input_tokens integer, output_tokens integer, "
                    "cost_usd double precision, created_at timestamptz NOT NULL)"
                )
            )
            await connection.run_sync(lambda sc: revision.module.move_legacy_calls(sc))
            await connection.run_sync(lambda sc: revision.module.move_legacy_calls(sc))
            await connection.execute(text("DROP TABLE llm_calls"))
    finally:
        await engine.dispose()
    assert await _scalar(url, "SELECT count(*) FROM llm_usage_daily") == before
    assert await _scalar(url, "SELECT count(*) FROM llm_attempt_keys") == 0
