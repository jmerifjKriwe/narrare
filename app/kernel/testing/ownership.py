"""Database probes shared by kernel and capability tests."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

ROOT = Path(__file__).resolve().parents[3]

INTERCEPT_PREAMBLE = """
import asyncio
import json
import sys

class UnexpectedDatabaseIO(Exception):
    pass

attempts = []

def _attempt(label):
    attempts.append(label)
    raise UnexpectedDatabaseIO(label)

class _Attempt:
    def __init__(self, label):
        self.label = label
    def __enter__(self):
        _attempt(self.label)
    def __exit__(self, *args):
        return False
    async def __aenter__(self):
        _attempt(self.label)
    async def __aexit__(self, *args):
        return False

class _Blocked:
    def __init__(self, kind):
        self.kind = kind
    def connect(self, *args, **kwargs):
        return _Attempt(self.kind + ".connect")
    def begin(self, *args, **kwargs):
        return _Attempt(self.kind + ".begin")
    def raw_connection(self, *args, **kwargs):
        return _Attempt(self.kind + ".raw_connection")

class _BlockedAsync(_Blocked):
    async def dispose(self):
        return None
    def __getattr__(self, name):
        _attempt(self.kind + "." + name)

class _BlockedSync(_Blocked):
    def dispose(self):
        return None
    def __getattr__(self, name):
        _attempt(self.kind + "." + name)

def _blocked_async_engine(*args, **kwargs):
    return _BlockedAsync("async-engine")

def _blocked_sync_engine(*args, **kwargs):
    return _BlockedSync("sync-engine")

import sqlalchemy
import sqlalchemy.engine.create
import sqlalchemy.ext.asyncio
import sqlalchemy.ext.asyncio.engine
sqlalchemy.create_engine = _blocked_sync_engine
sqlalchemy.engine.create.create_engine = _blocked_sync_engine
sqlalchemy.ext.asyncio.create_async_engine = _blocked_async_engine
sqlalchemy.ext.asyncio.engine.create_async_engine = _blocked_async_engine

for module_name in ("asyncpg", "psycopg", "psycopg2"):
    try:
        module = __import__(module_name)
    except Exception:
        continue
    for attr in ("connect", "create_pool"):
        if hasattr(module, attr):
            def _blocked(*a, _m=module_name, _attr=attr, **k):
                return _attempt(_m + "." + _attr)
            setattr(module, attr, _blocked)
    if module_name == "psycopg":
        for attr in ("AsyncConnection", "Connection"):
            cls = getattr(module, attr, None)
            if cls is not None and hasattr(cls, "connect"):
                def _blocked_psycopg(*a, _attr=attr, **k):
                    return _attempt("psycopg." + _attr + ".connect")
                setattr(cls, "connect", classmethod(_blocked_psycopg))
"""


def synthetic_child_env(env: dict[str, str]) -> dict[str, str]:
    """Strip parent pytest-xdist worker metadata from a synthetic child.

    Like test_stack_ports._env, the child is a fresh interpreter that must not
    inherit the calling worker's identity; otherwise the intentional attach
    refusal path sees a second worker before it reaches its assertions.
    """
    return {
        key: value
        for key, value in env.items()
        if key != "PYTEST_CURRENT_TEST" and not key.startswith("PYTEST_XDIST_")
    }


def run_child(script: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(  # noqa: S603  fixed argv, this interpreter, no shell
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=synthetic_child_env(env),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if completed.returncode:
        raise AssertionError(completed.stdout + completed.stderr)
    return completed


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def create_observed_database(name: str) -> int:
    async with testsupport.admin_name_lock(name) as connection:
        # nosemgrep
        await connection.execute(text(f"CREATE DATABASE {quoted(name)}"))
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if oid is None:
            raise AssertionError(f"missing OID after CREATE DATABASE {name!r}")
        return int(oid)


async def drop_observed_database(name: str, expected_oid: int) -> bool:
    """Return whether the name is now absent; False means a different OID."""
    async with testsupport.admin_name_lock(name) as connection:
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if oid is None:
            return True
        if int(oid) != expected_oid:
            return False
        # nosemgrep
        await connection.execute(text(f"DROP DATABASE IF EXISTS {quoted(name)}"))
        return True


async def _seed_sentinel(name: str) -> None:
    engine = create_async_engine(testsupport.url_for(name))
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE sentinel (val text NOT NULL)"))
            await connection.execute(text("INSERT INTO sentinel (val) VALUES ('keep')"))
    finally:
        await engine.dispose()


async def sentinel_rows(name: str) -> list[tuple[str, ...]]:
    engine = create_async_engine(testsupport.url_for(name))
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text("SELECT val FROM sentinel ORDER BY val"))
            return [tuple(row) for row in result.fetchall()]
    finally:
        await engine.dispose()


@pytest.fixture
async def unregistered_scratch_db() -> AsyncIterator[str]:
    name = f"unregistered_scratch_db_{token_hex(4)}_{token_hex(8)}"
    oid = await create_observed_database(name)
    try:
        await _seed_sentinel(name)
        yield name
    finally:
        await drop_observed_database(name, oid)
