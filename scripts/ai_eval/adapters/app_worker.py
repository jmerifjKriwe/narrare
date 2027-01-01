"""Private subprocess entry point for the product-path evaluation adapter."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import sys
import traceback
from contextlib import ExitStack, asynccontextmanager
from dataclasses import replace
from hashlib import sha256
from time import monotonic
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from .. import contract as c
from ..runner import IsolationError, repository_root
from ..target import check_socket, checked_target
from .app import BOUNDS, checked_database, worker_runtime_environment
from .base import UnitOutput

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Mapping
    from typing import TextIO
    from uuid import UUID

    from httpx import AsyncClient
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

    from app.kernel.llm.contract import CompletionEvent, CompletionRequest, TextProvider
    from app.kernel.llm.execution.policy import AttemptObserver
    from app.kernel.testing.vendor import ChatVendor

    from ..scoring import Values


_CASE_FACTS = (
    "prompt_key",
    "prompt_version",
    "schema_version",
    "provider_kind",
    "model",
    "model_revision",
    "model_config_hash",
)


def _read() -> dict[str, Any]:
    line = sys.stdin.readline()
    return json.loads(line) if line else {"op": "stop"}


def _write(protocol: TextIO, op: str, **fields: Any) -> None:
    print(json.dumps({"op": op, **fields}, allow_nan=False), file=protocol, flush=True)


def _network_boundary(ports: set[int]) -> None:
    def guard(event: str, args: tuple[Any, ...]) -> None:
        check_socket(event, args, ports)

    sys.addaudithook(guard)


@asynccontextmanager
async def _admin(*, autocommit: bool = False) -> AsyncGenerator[AsyncConnection]:
    from app.kernel.db.testsupport import admin_url

    options = {"isolation_level": "AUTOCOMMIT"} if autocommit else {}
    engine = create_async_engine(admin_url("postgres"), **options)
    try:
        async with engine.begin() as connection:
            role = (
                await connection.execute(
                    text(
                        "SELECT current_user, rolcreatedb, rolsuper"
                        " FROM pg_roles WHERE rolname = current_user"
                    )
                )
            ).one()
            dev = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = 'narrare_v2_dev'")
            )
            if tuple(role) != ("narrare", True, True) or dev is not None:
                raise IsolationError("unsafe_test_database_role")
            yield connection
    finally:
        await engine.dispose()


async def _database_row(connection: AsyncConnection, database: str) -> tuple[int, str] | None:
    result = await connection.execute(
        text("SELECT oid, pg_get_userbyid(datdba) FROM pg_database WHERE datname = :name"),
        {"name": database},
    )
    row = result.one_or_none()
    return (row[0], row[1]) if row is not None else None


def _lease_marker(lease: object) -> str:
    if not isinstance(lease, str) or re.fullmatch(r"[0-9a-f]{32}", lease) is None:
        raise IsolationError("invalid_database_lease")
    return f"narrare-ai-eval lease={lease}"


async def _role_is_owned(connection: AsyncConnection, database: str, marker: str) -> bool:
    return bool(
        await connection.scalar(
            text(
                "SELECT NOT rolcanlogin AND shobj_description(oid, 'pg_authid') = :marker"
                " FROM pg_roles WHERE rolname = :name"
            ),
            {"name": database, "marker": marker},
        )
    )


class _DatabaseCollisionError(IsolationError):
    """Exclusive CREATE DATABASE refused a name already taken."""


async def _create(database: str, marker: str) -> int:
    # A role with the same name lives in a separate namespace. Its creation
    # and marker commit together; CREATE DATABASE binds this owner atomically.
    async with _admin() as connection:
        await connection.execute(text(f'CREATE ROLE "{database}" NOLOGIN'))
        await connection.execute(text(f"""COMMENT ON ROLE "{database}" IS '{marker}'"""))
    async with _admin(autocommit=True) as connection:
        try:
            await connection.execute(text(f'CREATE DATABASE "{database}" OWNER "{database}"'))
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) not in ("42P04", "23505"):
                raise
            if await _role_is_owned(connection, database, marker):
                await connection.execute(text(f'DROP ROLE "{database}"'))
            raise _DatabaseCollisionError("database_name_collision") from None
        row = await _database_row(connection, database)
        if (
            row is None
            or row[1] != database
            or not await _role_is_owned(connection, database, marker)
        ):
            raise IsolationError("database_ownership_unproven")
        return row[0]


def _sqlstate(error: DBAPIError) -> object:
    return getattr(error.orig, "sqlstate", None)


# Cleanup is bounded: a stuck backend drain or a destructive statement that
# keeps being refused must surface instead of looping forever.
_DRAIN_MAX_ATTEMPTS = 100
_DRAIN_POLL_SECONDS = 0.01
_DROP_MAX_ATTEMPTS = 4


async def _drain_database_backends(connection: AsyncConnection, database: str) -> bool:
    """Terminate every remaining backend of the target database as admin.

    DROP DATABASE ... WITH (FORCE) under SET ROLE runs as the non-superuser
    database role, which may not terminate a lingering superuser backend
    (SQLSTATE 42501). Drain as the admin role first and wait until the
    catalog reports no backend left. Give up after _DRAIN_MAX_ATTEMPTS
    refresh/terminate cycles without masking the failure.
    """

    saw_backend = False
    for attempt in range(_DRAIN_MAX_ATTEMPTS):
        await connection.execute(text("SELECT pg_stat_clear_snapshot()"))
        remaining = await connection.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = :name AND pid <> pg_backend_pid()"
            ),
            {"name": database},
        )
        if not remaining:
            return saw_backend
        saw_backend = True
        await connection.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE datname = :name AND pid <> pg_backend_pid()"
            ),
            {"name": database},
        )
        if attempt + 1 < _DRAIN_MAX_ATTEMPTS:
            await asyncio.sleep(_DRAIN_POLL_SECONDS)
    raise IsolationError("cleanup_unverified")


async def _drop(database: str, prefix: str, marker: str, database_oid: int | None) -> bool:
    checked_database(database, prefix)
    async with _admin(autocommit=True) as connection:
        row = await _database_row(connection, database)
        owned = await _role_is_owned(connection, database, marker)
        if row is not None:
            # Vacancy or a matching name is never a certificate. In
            # particular, a crash before CREATE was acknowledged may leave
            # an isolated remainder, which must not be deleted on a guess.
            if not owned or row != (database_oid, database):
                raise IsolationError("database_ownership_unproven")
            # Have PostgreSQL enforce ownership at the destructive statement,
            # even if a different owner takes the name after our catalog read.
            # A concurrent cleanup of this same proven lease can remove the
            # role or database first; tolerate only that race, and verify the
            # final state against any replacement afterwards.
            # SET ROLE reports a vanished role as 22023 on PostgreSQL.
            last_42501: DBAPIError | None = None
            retried_empty_drain = False
            for _ in range(_DROP_MAX_ATTEMPTS):
                drained = await _drain_database_backends(connection, database)
                if last_42501 is not None and not drained:
                    if retried_empty_drain:
                        raise last_42501
                    retried_empty_drain = True
                elif drained:
                    last_42501 = None
                    retried_empty_drain = False
                try:
                    await connection.execute(text(f'SET ROLE "{database}"'))
                except DBAPIError as error:
                    if _sqlstate(error) not in ("22023", "42704"):
                        raise
                    break
                try:
                    try:
                        await connection.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
                    except DBAPIError as error:
                        state = _sqlstate(error)
                        if state == "3D000":
                            break
                        if state != "42501":
                            raise
                        # A superuser backend appeared after the drain; drop
                        # the role and drain again as admin before retrying,
                        # up to _DROP_MAX_ATTEMPTS total attempts.
                        last_42501 = error
                        continue
                finally:
                    await connection.execute(text("RESET ROLE"))
                break
            else:
                if last_42501 is None:
                    raise IsolationError("cleanup_unverified")
                raise last_42501
        if owned:
            try:
                await connection.execute(text(f'DROP ROLE "{database}"'))
            except DBAPIError as error:
                if _sqlstate(error) != "42704":
                    raise
        role = await connection.scalar(
            text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": database}
        )
        if role is not None or await _database_row(connection, database) is not None:
            raise IsolationError("cleanup_unverified")
        return True


@asynccontextmanager
async def _owned_database(
    url: str,
    database: str,
    marker: str,
    database_oid: int,
) -> AsyncGenerator[None]:
    # Verify the connected database before any schema change. Keep the
    # connection alive throughout use, preventing a concurrent ordinary DROP.
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            identity = (
                await connection.execute(text("SELECT current_database(), current_user"))
            ).one()
            if (
                tuple(identity) != (database, "narrare")
                or await _database_row(connection, database) != (database_oid, database)
                or not await _role_is_owned(connection, database, marker)
            ):
                raise IsolationError("database_ownership_unproven")
            yield
    finally:
        await engine.dispose()


def _conditions(facts: dict[str, Any], environment: dict[str, Any]) -> dict[str, Any]:
    return {
        "prompt": {"key": facts["prompt_key"], "fingerprint": facts["prompt_version"]},
        "output_schema": {"fingerprint": facts["schema_version"]},
        "model": {
            "provider_kind": facts["provider_kind"],
            "id": facts["model"],
            "revision": facts["model_revision"],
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
        },
        "settings": {
            "temperature": None,
            "max_output_tokens": None,
            "seed": None,
            "json_schema_mode": None,
            "origin": dict.fromkeys(
                ("temperature", "max_output_tokens", "seed", "json_schema_mode"), "unknown"
            ),
        },
        "environment": environment,
    }


def _with_origins(facts: dict[str, Any]) -> dict[str, Any]:
    return {
        key: {"value": value, "origin": "unknown" if value is None else "observed"}
        for key, value in facts.items()
    }


class _BoundedProvider:
    """Meter the seam before sending anything, even if a handler's retry loop drifts.

    The kernel hands each attempt an observer; the wrapper carries it to the
    wrapped provider unchanged, so the candidate's wire markers reach the kernel
    exactly as the baseline's do.
    """

    def __init__(self, provider: TextProvider, product: _Product):
        self.provider = provider
        self.product = product

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        product = self.product
        product.started_calls += 1
        product.claim_calls += 1
        if product.claim_calls > min(2, BOUNDS[product.task]):
            raise IsolationError("call_bound_exceeded")
        if product.fail_first_attempt and product.claim == 1 and product.claim_calls == 2:
            raise RuntimeError("synthetic_claim_failure")
        async for event in self.provider.stream(request, observer=observer):
            yield event


class _Product:
    def __init__(self, task: str, start: dict[str, Any]) -> None:
        self.task = task
        self.fail_first_attempt = start["provider"] == "stand-in" and start["fail_first_attempt"]
        self.events: list[dict[str, Any]] = []
        self.claim = 0
        self.claim_calls = 0
        self.started_calls = 0
        self.interview_facts: dict[str, Any] = {}

    async def facts(self, novel_id: UUID | None = None) -> dict[str, Any]:
        from app.capabilities.chat import turns
        from app.capabilities.knowledge.consistency import FINDINGS_SCHEMA
        from app.capabilities.knowledge.extraction import ENTITIES_SCHEMA
        from app.capabilities.writing.proposals import REWRITE_TASK_KEY
        from app.kernel.auth import LOCAL_USER_ID
        from app.kernel.db.session import Session
        from app.kernel.evidence.hashing import configuration_hash, schema_fingerprint
        from app.kernel.llm.resolution import ResolvedProvider, resolve_provider
        from app.kernel.prompts import prompt_fingerprint

        schema = {
            c.EXTRACTION: ENTITIES_SCHEMA,
            c.CONSISTENCY: FINDINGS_SCHEMA,
            c.INTERVIEW: turns.INTERVIEW_SCHEMA,
        }.get(self.task)
        task_key = {
            c.INTERVIEW: turns.CHAT_KEY,
            c.REWRITE: REWRITE_TASK_KEY,
        }.get(self.task, self.task)
        async with Session() as session:
            resolved = await resolve_provider(session, LOCAL_USER_ID, task_key)
            if not isinstance(resolved, ResolvedProvider):
                raise IsolationError("provider_not_configured")
            fingerprint = (
                await prompt_fingerprint(session, LOCAL_USER_ID, self.task, novel_id)
                if schema is not None
                else None
            )
        return {
            "prompt_key": self.task,
            "prompt_version": fingerprint,
            "schema_version": schema_fingerprint(schema) if schema is not None else None,
            "provider_kind": resolved.kind,
            "model": resolved.model,
            "model_revision": None,
            "model_config_hash": configuration_hash(resolved),
        }

    async def environment(self) -> dict[str, Any]:
        from app.kernel.db.migrate import head_revision
        from app.kernel.db.session import Session

        async with Session() as session:
            facts = {
                "python": platform.python_version(),
                "postgres": await session.scalar(text("SHOW server_version")),
                "pgvector": await session.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ),
                "schema_revision": await session.scalar(
                    text("SELECT version_num FROM alembic_version")
                ),
                "lock_sha256": sha256((repository_root() / "uv.lock").read_bytes()).hexdigest(),
                "hardware_class": "unknown",
                "ram_gb": None,
            }
        if not facts["pgvector"] or facts["schema_revision"] != head_revision():
            raise IsolationError("schema_not_initialized")
        return {
            **facts,
            "origin": {
                key: "unknown" if value in ("unknown", None) else "observed"
                for key, value in facts.items()
            },
        }

    async def _audit(self, **facts: Any) -> None:
        from app.kernel.llm.audit import book_attempt
        from app.kernel.llm.catalog import compute_cost

        await book_attempt(**facts)
        self.events.append(
            {
                **facts,
                "claim": self.claim,
                "cost": compute_cost(
                    facts["info"],
                    input_tokens=facts["input_tokens"],
                    output_tokens=facts["output_tokens"],
                    base_url=facts["base_url"],
                    kind=facts["kind"],
                ),
            }
        )

    async def _bookings(self) -> int:
        from app.kernel.auth import LOCAL_USER_ID
        from app.kernel.db.session import Session

        # The ledger has no task or run link. Match the precise attempt IDs
        # observed in the real booking call, not a time window or daily totals.
        if not self.events:
            return 0
        async with Session() as session:
            return sum(
                [
                    (
                        await session.scalar(
                            text(
                                "SELECT 1 FROM llm_attempt_keys"
                                " WHERE user_id = :user AND attempt_id = :id"
                            ),
                            {"user": LOCAL_USER_ID, "id": event["attempt_id"]},
                        )
                    )
                    == 1
                    for event in self.events
                ]
            )

    async def _seed(self, client: AsyncClient, payload: dict[str, Any]) -> tuple[str, str | None]:
        novel = await _json(
            client,
            "POST",
            "/api/writing/novels",
            json={
                "title": payload["novel_title"],
            },
        )
        novel_id = novel["id"]
        chapter_id = None
        if self.task == c.EXTRACTION:
            chapters = [(payload["chapter_title"], payload["body"])]
        elif self.task == c.CONSISTENCY:
            chapters = [
                (f"{payload['chapter_title']} {index}", body)
                for index, body in enumerate(payload["bodies"], start=1)
            ]
        else:
            chapters = []
        for title, body in chapters:
            chapter = await _json(
                client, "POST", f"/api/writing/novels/{novel_id}/chapters", json={"title": title}
            )
            chapter_id = chapter["id"]
            await _json(
                client, "POST", f"/api/writing/chapters/{chapter_id}/scenes", json={"body": body}
            )
        return novel_id, chapter_id

    async def operation(
        self, client: AsyncClient, payload: dict[str, Any], *, preview: bool
    ) -> dict[str, Any]:
        self.events.clear()
        self.started_calls = 0
        self.claim_calls = 0
        if self.task == c.REWRITE:
            if preview:
                raise IsolationError("unsupported_preview")
            return await self._rewrite(client, payload)
        novel_id, chapter_id = await self._seed(client, payload)
        if self.task == c.INTERVIEW:
            if preview:
                raise IsolationError("unsupported_preview")
            return await self._interview(client, novel_id, payload)
        suffix = "extraction" if self.task == c.EXTRACTION else "consistency"
        route = f"/api/knowledge/{suffix}/{novel_id}"
        options = {"chapter_id": chapter_id} if self.task == c.EXTRACTION else {}
        plan = await _json(client, "GET", f"{route}/plan", params=options)
        if preview:
            return {"plan": plan}
        if (
            plan["planned_calls"] != 1
            or plan["max_calls"] != BOUNDS[self.task]
            or plan["answer_retries"] != 1
            or plan["job_attempts"] != 2
        ):
            raise IsolationError("call_bound_exceeded")
        return await self._knowledge(
            client, novel_id, route, {**options, "plan_digest": plan["plan_digest"]}
        )

    async def _knowledge(
        self, client: AsyncClient, novel_id: str, route: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        from app.capabilities.knowledge import audit_booking, consistency, extraction
        from app.capabilities.knowledge.jobs import handlers
        from app.kernel.db.session import Session
        from app.kernel.jobs.worker import Worker

        handler = extraction if self.task == c.EXTRACTION else consistency
        require = handler.require_provider

        async def metered(*args: Any, **kwargs: Any):
            resolved = await require(*args, **kwargs)
            return replace(
                resolved, provider=cast("TextProvider", _BoundedProvider(resolved.provider, self))
            )

        started = monotonic()
        accepted = await _json(client, "POST", route, json=payload)
        job_id = accepted["job_id"]
        worker = Worker(Session, handlers)
        job: dict[str, Any] = {}
        with (
            patch.object(audit_booking, "book_attempt", self._audit),
            patch.object(handler, "require_provider", metered),
        ):
            for self.claim in (1, 2):
                self.claim_calls = 0
                if not await worker.run_once():
                    raise IsolationError("job_not_claimed")
                if self.claim_calls > 2:
                    raise IsolationError("call_bound_exceeded")
                job = await _json(client, "GET", f"/api/jobs/{job_id}")
                if job["status"] in ("done", "failed"):
                    break
            else:
                raise IsolationError("claim_bound_exceeded")
        elapsed = round((monotonic() - started) * 1000)
        runs = await _json(client, "GET", f"/api/knowledge/novels/{novel_id}/runs")
        run_id = next((row["id"] for row in runs if row["job_id"] == job_id), None)
        facts: dict[str, Any] = dict.fromkeys(_CASE_FACTS)
        usage: dict[str, Any] = {}
        if run_id is not None:
            detail = await _json(client, "GET", f"/api/knowledge/runs/{run_id}")
            facts.update({key: detail[key] for key in facts if key != "model_config_hash"})
            async with Session() as session:
                facts["model_config_hash"] = await session.scalar(
                    text("SELECT model_config_hash FROM analysis_runs WHERE id = :id"),
                    {"id": run_id},
                )
            usage = detail["usage"]
            attempts = [event for event in self.events if event["claim"] == self.claim]
            if usage["calls"] != len(attempts) or usage["errors"] != sum(
                event["status"] == "error" for event in attempts
            ):
                raise IsolationError("snapshot_disagrees_with_booking")
        prediction = None
        if job["status"] == "done":
            suffix = "suggestions" if self.task == c.EXTRACTION else "findings"
            rows = await _json(client, "GET", f"/api/knowledge/novels/{novel_id}/{suffix}")
            if self.task == c.EXTRACTION:
                prediction = {
                    "items": [
                        {
                            "name": row["name"],
                            "type": row["type"],
                            "description": row["description"],
                            "relations": [
                                {"target": link["target_name"], "type": link["relation_type"]}
                                for link in row["relations"]
                            ],
                        }
                        for row in rows
                    ]
                }
            else:
                prediction = {
                    "items": [
                        {
                            "summary": row["summary"],
                            "detail": row["detail"],
                            "quotes": [{"quote": hit["quote"]} for hit in row["evidence"]],
                        }
                        for row in rows
                    ]
                }
        return await self._result(prediction, self.claim, elapsed, facts, usage)

    async def _interview(
        self, client: AsyncClient, novel_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        from app.capabilities.chat import turns
        from app.kernel.evidence.hashing import configuration_hash, schema_fingerprint
        from app.kernel.prompts import prompt_fingerprint

        self.claim = 1
        session = await _json(
            client,
            "POST",
            "/api/chat/sessions",
            json={
                "novel_id": novel_id,
                "mode": "knowledge.entity",
                "entity_type": payload["entity_type"],
            },
        )
        self.interview_facts.clear()
        render = turns.render
        resolve = turns.resolve_provider

        async def observed_render(
            session: AsyncSession,
            user_id: UUID,
            key: str,
            variables: Mapping[str, object],
            **kwargs: Any,
        ) -> str:
            fingerprint = await prompt_fingerprint(
                session, user_id, key, kwargs["novel_id"], series_id=kwargs["series_id"]
            )
            prompt = await render(session, user_id, key, variables, **kwargs)
            self.interview_facts.update(prompt_key=key, prompt_version=fingerprint)
            return prompt

        async def observed_resolve(session: AsyncSession, user_id: UUID, task_key: str):
            from app.kernel.llm.resolution import ResolvedProvider

            resolved = await resolve(session, user_id, task_key)
            if isinstance(resolved, ResolvedProvider):
                self.interview_facts.update(
                    provider_kind=resolved.kind,
                    model=resolved.model,
                    model_config_hash=configuration_hash(resolved),
                )
                return replace(
                    resolved,
                    provider=cast("TextProvider", _BoundedProvider(resolved.provider, self)),
                )
            return resolved

        started = monotonic()
        with (
            patch.object(turns, "book_attempt", self._audit),
            patch.object(turns, "render", observed_render),
            patch.object(turns, "resolve_provider", observed_resolve),
        ):
            response = await client.post(
                f"/api/chat/sessions/{session['id']}/turns",
                json={"text": payload["text"]},
            )
        elapsed = round((monotonic() - started) * 1000)
        if response.status_code not in (200, 409, 502):
            raise IsolationError("product_route_failed")
        prediction = None
        if response.status_code == 200:
            turn: dict[str, Any] = response.json()
            slots: dict[str, Any] = turn["proposal"] or {}
            prediction = {"reply": turn["reply"], **slots}
        facts = {
            "prompt_key": None,
            "prompt_version": None,
            "schema_version": schema_fingerprint(turns.INTERVIEW_SCHEMA) if self.events else None,
            "provider_kind": None,
            "model": None,
            "model_revision": None,
            "model_config_hash": None,
            **self.interview_facts,
        }
        return await self._result(prediction, 1, elapsed, facts, {})

    async def _result(
        self,
        prediction: dict[str, Any] | None,
        attempts: int,
        elapsed: int,
        facts: dict[str, Any],
        usage: dict[str, Any],
    ) -> dict[str, Any]:
        calls, booked, complete = await self._capture_calls(attempts)
        if prediction is None:
            outcome = "error"
        elif any(
            prediction.get(key)
            for key in (
                "items",
                "name",
                "aliases",
                "tags",
                "content",
                "relations",
            )
        ):
            outcome = "ok"
        else:
            outcome = "abstain"
        output = UnitOutput(
            prediction,
            None,
            outcome,
            "task_failed" if outcome == "error" else None,
            [],
            elapsed,
            attempts,
            complete,
            calls,
            {},
            None,
            facts["prompt_version"],
            facts["schema_version"],
            prediction,
        )
        return {
            "output": output._asdict(),
            "observed": _with_origins(facts),
            "usage_snapshot": usage,
            "booked_calls": booked,
        }

    async def _capture_calls(self, attempts: int) -> tuple[list[c.CallRecord], int, bool]:
        if self.claim_calls > min(2, BOUNDS[self.task]) or self.started_calls > BOUNDS[self.task]:
            raise IsolationError("call_bound_exceeded")
        calls: list[c.CallRecord] = [
            {
                "seq": index,
                "role": ("attempt" if attempts > 1 else "primary" if index == 1 else "retry"),
                "outcome": event["status"],
                "http_status": None,
                "latency_ms": event["latency_ms"],
                "input_tokens": event["input_tokens"],
                "output_tokens": event["output_tokens"],
                "cost_usd": event["cost"],
                "error_code": event["error_code"],
            }
            for index, event in enumerate(self.events, start=1)
        ]
        booked = await self._bookings()
        return calls, booked, bool(calls) and booked == len(calls) == self.started_calls

    async def _rewrite(self, client: AsyncClient, payload: dict[str, Any]) -> dict[str, Any]:
        from app.capabilities.writing import proposals
        from app.capabilities.writing.textdiff import apply_hunks
        from app.kernel.content import canonicalize
        from app.kernel.content.profiles import SCENE_PROFILE_ID
        from app.kernel.evidence.hashing import configuration_hash

        self.claim = 1
        passage: str = payload["passage"]
        novel = await _json(client, "POST", "/api/writing/novels", json={"title": "Rewrite proof"})
        chapter = await _json(
            client, "POST", f"/api/writing/novels/{novel['id']}/chapters", json={"title": "Passage"}
        )
        scene = await _json(
            client, "POST", f"/api/writing/chapters/{chapter['id']}/scenes", json={"body": passage}
        )
        facts: dict[str, Any] = dict.fromkeys(_CASE_FACTS)
        facts["prompt_key"] = self.task
        require = proposals.require_provider

        async def metered(*args: Any, **kwargs: Any):
            resolved = await require(*args, **kwargs)
            facts.update(
                provider_kind=resolved.kind,
                model=resolved.model,
                model_config_hash=configuration_hash(resolved),
            )
            return replace(
                resolved, provider=cast("TextProvider", _BoundedProvider(resolved.provider, self))
            )

        async def audit(**kwargs: Any) -> None:
            if kwargs["task_key"] != proposals.REWRITE_TASK_KEY:
                raise IsolationError("wrong_audit_task")
            await self._audit(**kwargs)

        started = monotonic()
        with (
            patch.object(proposals, "require_provider", metered),
            patch.object(proposals, "book_attempt", audit),
        ):
            try:
                response = await client.post(
                    f"/api/writing/novels/{novel['id']}/scenes/{scene['id']}/proposals",
                    json={
                        "passage": passage,
                        "instruction": payload["instruction"],
                        "expected_version": scene["body_version"],
                    },
                )
                result = response.json() if response.is_success else None
            except IsolationError:
                raise
            except Exception:
                result = None
        elapsed = round((monotonic() - started) * 1000)
        calls, booked, complete = await self._capture_calls(1)
        outcome = "error"
        answer = None
        scores: Values = {}
        if result is not None:
            proposal = result["proposal"]
            if proposal is None:
                answer, outcome = passage, "unchanged"
            else:
                answer = apply_hunks(
                    proposal["base_passage"],
                    [
                        (hunk["base_start"], hunk["base_end"], hunk["replacement"])
                        for hunk in proposal["hunks"]
                    ],
                )
                outcome = "ok"
                for field in ("prompt_version", "schema_version"):
                    facts[field] = proposal[field]
            canonical = canonicalize(answer, SCENE_PROFILE_ID).text
            scores = {
                "canonical_stable": int(canonical == answer),
                "canonical_delta_chars": abs(len(canonical) - len(answer)),
            }
        output = UnitOutput(
            None,
            answer,
            outcome,
            "task_failed" if outcome == "error" else None,
            [],
            elapsed,
            1,
            complete,
            calls,
            scores,
            None,
            facts["prompt_version"],
            facts["schema_version"],
            None,
        )
        return {
            "output": output._asdict(),
            "observed": _with_origins(facts),
            "usage_snapshot": {},
            "booked_calls": booked,
        }


async def _json(client: AsyncClient, method: str, route: str, **kwargs: Any) -> Any:
    response = await client.request(method, route, **kwargs)
    if not response.is_success:
        raise IsolationError(f"product_route_failed_{response.status_code}")
    return response.json()


def _configure(stack: ExitStack, start: dict[str, Any], ports: set[int]) -> ChatVendor | None:
    name = start["provider"]
    os.environ.update(NARRE_ALLOW_FAKE="1", NARRE_EMBEDDING_PROVIDER="fake")
    if name == "fake":
        os.environ["NARRE_LLM_PROVIDER"] = "fake"
        return None
    if name == "stand-in":
        from app.kernel.testing import vendor

        stand = stack.enter_context(vendor.chat_vendor())
        if start.get("omit_done"):
            stand.omit_done_marker()
        url = stand.base_url
        model, key = "chat-stand-in", "stand-in-not-a-key"
        answers = start["answers"] or [
            {
                c.INTERVIEW: '{"reply":"No proposal.","slots":{}}',
                c.REWRITE: "Synthetische Antwort.",
            }.get(start["task"], '{"items":[]}')
        ]
        original = vendor._chat_frames  # pyright: ignore[reportPrivateUsage]
        index = 0
        stand.set_answer(answers[index])

        def frames(*, done_line: bool, answer: tuple[str, ...]) -> str:
            nonlocal index
            frame = original(done_line=done_line, answer=answer)
            index = min(index + 1, len(answers) - 1)
            stand.set_answer(answers[index])
            if not start["usage"]:
                frame = "\n\n".join(
                    part
                    for part in frame.split("\n\n")
                    if not part.startswith('data: {"choices":[],"usage":')
                )
            return frame

        stack.enter_context(patch.object(vendor, "_chat_frames", frames))
    elif name == "environment":
        stand = None
        url, model, key = start["base_url"], start["model"], start.get("key")
    else:
        raise IsolationError("unsupported_provider")
    _, port = checked_target(url, model)
    ports.add(port)
    # Keep the product's client factory (including retries, headers and
    # timeouts), but one attempt must never fan out into redirected requests.
    from openai import DefaultAsyncHttpx2Client  # nosemgrep

    from app.kernel.llm import openai_chat

    sdk_client = openai_chat.AsyncOpenAI

    def without_redirects(**kwargs: Any):
        return sdk_client(http_client=DefaultAsyncHttpx2Client(follow_redirects=False), **kwargs)

    stack.enter_context(patch.object(openai_chat, "AsyncOpenAI", without_redirects))
    os.environ.update(
        NARRE_LLM_PROVIDER="openai-compatible",
        NARRE_LLM_BASE_URL=url,
        NARRE_LLM_MODEL=model,
    )
    if key is not None:
        os.environ["NARRE_LLM_API_KEY"] = key
    return stand


async def _serve(
    out: TextIO, inherited: list[str], database: str, start: dict[str, Any], ports: set[int]
) -> None:
    from app.kernel.db.init import init_schema
    from app.kernel.db.testsupport import url_for

    with ExitStack() as stack:
        stand = _configure(stack, start, ports)
        await init_schema(url_for(database))
        if start["crash_after"] == "start" and start["provider"] == "stand-in":
            os._exit(70)

        from httpx import ASGITransport, AsyncClient

        from app.api.main import app
        from app.kernel.auth import LOCAL_USER_ID
        from app.kernel.contracts.models import User
        from app.kernel.db.session import Session, engine

        try:
            async with Session.begin() as session:
                identity = (
                    await session.execute(text("SELECT current_database(), current_user"))
                ).one()
                if tuple(identity) != (database, "narrare"):
                    raise IsolationError("unsafe_seed_database")
                session.add(User(id=LOCAL_USER_ID))
            product = _Product(start["task"], start)
            environment = await product.environment()
            facts = await product.facts()
            _write(
                out,
                "started",
                database=database,
                environment=inherited,
                conditions=_conditions(facts, environment),
                observed=_with_origins(facts),
            )
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://localhost"
            ) as client:
                while (message := _read())["op"] != "stop":
                    op = message["op"]
                    if op not in ("unit", "preview") or message["task"] != product.task:
                        raise IsolationError("protocol_error")
                    prior = len(stand.received) if stand is not None else 0
                    result = await product.operation(
                        client, message["payload"], preview=op == "preview"
                    )
                    _write(
                        out,
                        "result" if op == "unit" else "previewed",
                        case_id=message["case_id"],
                        repetition=message["repetition"],
                        requests=stand.received[prior:] if stand is not None else [],
                        **result,
                    )
        finally:
            await engine.dispose()


async def _worker(out: TextIO) -> None:
    from app.kernel.db import testsupport

    inherited, ports = worker_runtime_environment(os.environ, testsupport.admin_url)
    _network_boundary(ports)
    first = _read()
    op = first["op"]
    if op == "cleanup":
        prefix = first.get("prefix", "")
        database = checked_database(first["database"], prefix)
        marker = _lease_marker(first.get("lease"))
        database_oid = first.get("database_oid")
        if database_oid is not None and (type(database_oid) is not int or database_oid <= 0):
            raise IsolationError("invalid_database_lease")
        _write(out, "stopped", database_dropped=await _drop(database, prefix, marker, database_oid))
        return
    if op == "start" and "database" in first:
        raise IsolationError("unsafe_database")
    if op != "prepare":
        raise IsolationError("protocol_error")

    prefix = first["prefix"]
    checked_database(f"{prefix}_{'0' * 16}", prefix)
    database = checked_database(testsupport.test_database(prefix=prefix), prefix)
    async with _admin() as connection:
        if await _database_row(connection, database) is not None:
            raise IsolationError("database_already_exists")
    _write(out, "prepared", database=database)
    start = _read()
    if start["op"] == "stop":  # parent closed before authorizing creation
        return
    if start["op"] != "start" or start.get("task") not in BOUNDS:
        raise IsolationError("protocol_error")
    if start["provider"] == "environment":
        checked_target(start["base_url"], start["model"])
    marker = _lease_marker(start.get("lease"))
    database_oid = None
    try:
        database_oid = await _create(database, marker)
    except _DatabaseCollisionError:
        # Exclusive CREATE refused; the name is not ours to clean up.
        raise
    except BaseException:
        await _drop(database, prefix, marker, None)
        raise
    try:
        _write(out, "created", database=database, database_oid=database_oid)
        next_op = _read()["op"]
        if next_op == "activate":
            url = testsupport.url_for(database)
            async with _owned_database(url, database, marker, database_oid):
                os.environ["NARRE_DATABASE_URL"] = url
                os.environ["NARRE_MIGRATION_BACKUP"] = "skip"
                await _serve(out, inherited, database, start, ports)
        elif next_op != "stop":
            raise IsolationError("protocol_error")
    finally:
        dropped = await _drop(database, prefix, marker, database_oid)
    _write(out, "stopped", database_dropped=dropped)


def main() -> int:
    # Separate the protocol from application output; no product diagnostic
    # (including exception details, prompts or credentials) crosses this pipe.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as out:
        sys.stdout = sys.stderr
        try:
            asyncio.run(_worker(out))
        except BrokenPipeError:
            return 1
        except IsolationError as error:
            _write(out, "error", code=str(error))
            return 1
        except Exception:
            traceback.print_exc(file=sys.stderr)
            _write(out, "error", code="worker_failed")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
