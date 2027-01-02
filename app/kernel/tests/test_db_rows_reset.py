"""Guarded row resets drain clients of the owned database only."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport
from app.kernel.testing import db_rows
from app.kernel.testing import stack as stack_support


async def test_guarded_reset_fails_closed_on_its_own_db_and_ignores_other_databases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if stack_support.ATTACH:
        pytest.skip("the reset proof requires disposable databases")
    # Each database is minted by testsupport and cleaned by the repo-root
    # conftest's session finish.
    owned = testsupport.test_database("narrare_test_reset_owned")
    neighbor = testsupport.test_database("narrare_test_reset_neighbor")
    for database in (owned, neighbor):
        testsupport.ensure_database(database)
        engine = create_async_engine(testsupport.url_for(database))
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
                await connection.execute(text("INSERT INTO reset_probe VALUES (42)"))
        finally:
            await engine.dispose()

    monkeypatch.setattr(db_rows, "_CLIENT_DRAIN_TIMEOUT", 0.5, raising=False)
    holder = create_async_engine(testsupport.url_for(owned))
    other = create_async_engine(testsupport.url_for(neighbor))
    try:
        async with other.begin() as untouched:
            assert await untouched.scalar(text("SELECT id FROM reset_probe")) == 42
            async with holder.connect() as busy:
                # A real AccessShareLock, kept until the connection closes.
                assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
                with pytest.raises(RuntimeError, match="clients did not drain"):
                    await asyncio.to_thread(db_rows.reset, owned, wait_for_clients=True)
                assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
            await holder.dispose()
            await asyncio.to_thread(db_rows.reset, owned, wait_for_clients=True)
            assert db_rows.rows(owned, "SELECT id FROM reset_probe") == []
            assert await untouched.scalar(text("SELECT id FROM reset_probe")) == 42
    finally:
        await holder.dispose()
        await other.dispose()


async def test_lock_bounded_reset_fails_fast_on_a_conflicting_transaction() -> None:
    if stack_support.ATTACH:
        pytest.skip("the reset proof requires disposable databases")
    database = testsupport.test_database("narrare_test_reset_bounded")
    testsupport.ensure_database(database)
    engine = create_async_engine(testsupport.url_for(database))
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
            await connection.execute(text("INSERT INTO reset_probe VALUES (42)"))
    finally:
        await engine.dispose()

    holder = create_async_engine(testsupport.url_for(database))
    try:
        async with holder.connect() as busy:
            # A real AccessShareLock, kept until the transaction ends.
            assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
            with pytest.raises(Exception) as excinfo:
                await asyncio.to_thread(db_rows.reset, database, lock_timeout="100ms")
            assert stack_support._is_lock_conflict(excinfo.value)  # pyright: ignore[reportPrivateUsage]
            assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
        await asyncio.to_thread(db_rows.reset, database, lock_timeout="100ms")
        assert db_rows.rows(database, "SELECT id FROM reset_probe") == []
    finally:
        await holder.dispose()
