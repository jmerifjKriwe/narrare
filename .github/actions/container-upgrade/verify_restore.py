#!/usr/bin/env python3
"""Real-database checks for the container upgrade gate.

The composite action runs this inside the candidate image, which carries the
application's asyncpg and cryptography dependencies and the matching
pg_restore client. Integration tests run the same script directly against
isolated local PostgreSQL databases and genuine pg_dump archives.

Connection facts (PGHOST, PGPORT, PGUSER, PGPASSWORD) and NARRE_SECRET_KEY
come from the environment, never from the command line. PGUSER is the
privileged migration role that owns the upgraded objects and performs the
restore; no runtime or former single role's credentials are passed here. The
script never logs plaintext keys or ciphertext: status output carries only
revisions, database names and checks. Its snapshot channel may write the
synthetic ciphertext to the private snapshot file or to stdout redirected by
the action into that file, never to the job log.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path
from typing import Any, NoReturn
from uuid import UUID

import asyncpg
from cryptography.fernet import Fernet


class VerificationFailedError(RuntimeError):
    """One check refused the dump, the target or the source database."""


def fail(message: str) -> NoReturn:
    raise VerificationFailedError(message)


def read_snapshot_text(source: str) -> str:
    """The snapshot JSON text, from stdin for `-` or from a file path."""
    if source == "-":
        return sys.stdin.read()
    return Path(source).read_text(encoding="utf-8")


def write_snapshot(target: Path, snapshot: dict[str, Any]) -> None:
    """Write the snapshot atomically and privately, or fail without touching target.

    The JSON lands in a same-directory temporary file created at mode 0600,
    is flushed and fsynced, and only then replaces the target. Any OSError in
    that path removes the temporary file and becomes one VerificationFailedError;
    the target's previous content and mode survive.
    """
    temporary: str | None = None
    descriptor: int | None = None
    try:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(
                dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                descriptor = None
                json.dump(snapshot, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
            temporary = None
        except BaseException:
            if descriptor is not None:
                with contextlib.suppress(OSError):
                    os.close(descriptor)
            if temporary is not None:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
            raise
    except OSError as exc:
        fail(f"could not write snapshot {target}: {exc}")


def binary(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        fail(f"{name} is not on PATH; install postgresql-client")
    return path


def uuid_value(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        fail(f"not a UUID: {value!r}")


async def connect(database: str) -> asyncpg.Connection:
    user = os.environ.get("PGUSER", "").strip()
    if not user:
        fail("PGUSER is not set; name the privileged migration role in the environment")
    try:
        return await asyncpg.connect(
            host=os.environ.get("PGHOST", "localhost"),
            port=int(os.environ.get("PGPORT", "5432")),
            user=user,
            password=os.environ.get("PGPASSWORD", ""),
            database=database,
        )
    except Exception as exc:
        fail(f"could not connect to {database}: {type(exc).__name__}: {exc}")


async def fetchval(database: str, query: str, *args: Any) -> Any:
    connection = await connect(database)
    try:
        return await connection.fetchval(query, *args)
    except Exception as exc:
        fail(f"query failed on {database}: {type(exc).__name__}: {exc}")
    finally:
        await connection.close()


async def revision(database: str) -> str:
    connection = await connect(database)
    try:
        rows = await connection.fetch("SELECT version_num FROM alembic_version")
    except Exception as exc:
        fail(f"could not read revision from {database}: {type(exc).__name__}: {exc}")
    finally:
        await connection.close()
    if len(rows) != 1 or not rows[0][0]:
        fail(f"database {database} has {len(rows)} alembic revision row(s), expected one")
    return str(rows[0][0])


async def provider_key(database: str, provider_id: str) -> str:
    value = await fetchval(
        database,
        "SELECT api_key FROM llm_providers WHERE id = $1",
        uuid_value(provider_id),
    )
    if not isinstance(value, str) or not value:
        fail(f"database {database} has no encrypted provider key for {provider_id}")
    return value


async def prose_count(database: str, chapter_id: str, prose: str) -> int:
    has_scenes = await fetchval(database, "SELECT to_regclass('public.scenes') IS NOT NULL")
    if has_scenes:
        count = await fetchval(
            database,
            "SELECT count(*) FROM scenes WHERE chapter_id = $1 AND body = $2",
            uuid_value(chapter_id),
            prose,
        )
    else:
        count = await fetchval(
            database,
            "SELECT count(*) FROM chapters WHERE id = $1 AND body = $2",
            uuid_value(chapter_id),
            prose,
        )
    return int(count)


async def require_book(
    database: str,
    *,
    novel_id: str,
    novel_title: str,
    chapter_id: str,
    chapter_title: str,
) -> None:
    novels = await fetchval(
        database,
        "SELECT count(*) FROM novels WHERE id = $1 AND title = $2",
        uuid_value(novel_id),
        novel_title,
    )
    chapters = await fetchval(
        database,
        "SELECT count(*) FROM chapters WHERE id = $1 AND novel_id = $2 AND title = $3",
        uuid_value(chapter_id),
        uuid_value(novel_id),
        chapter_title,
    )
    if int(novels) != 1 or int(chapters) != 1:
        fail(f"database {database} is missing the prepared book or chapter")


async def require_fresh_target(database: str) -> None:
    tables = await fetchval(
        database,
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'",
    )
    if int(tables) != 0:
        fail(f"restore target {database} is not empty ({tables} table(s))")


async def require_restored_owner(database: str) -> None:
    foreign = await fetchval(
        database,
        "SELECT count(DISTINCT tableowner) FROM pg_tables"
        " WHERE schemaname = 'public' AND tableowner <> current_user",
    )
    if int(foreign) != 0:
        fail(f"restored target {database} has tables owned by a role other than PGUSER")


def restore_dump(dump: Path, database: str) -> None:
    if not dump.is_file():
        fail(f"expected dump is missing: {dump}")
    result = subprocess.run(  # noqa: S603  fixed argv, resolved path
        [
            binary("pg_restore"),
            "--no-owner",
            "--exit-on-error",
            "--dbname",
            database,
            str(dump),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or "no message"
        fail(f"pg_restore failed ({result.returncode}): {detail}")


async def capture_snapshot(args: argparse.Namespace) -> int:
    revision_value = await revision(args.database)
    key = await provider_key(args.database, args.provider)
    snapshot = {"revision": revision_value, "api_key": key}
    if args.out == "-":
        print(json.dumps(snapshot))
        return 0
    target = Path(args.out)
    write_snapshot(target, snapshot)
    print(revision_value)
    return 0


async def verify_key(args: argparse.Namespace) -> int:
    """Compare and decrypt the stored provider key after an upgrade.

    This check runs for every upgrade, including a role-only upgrade with no
    pending revision and therefore no pre-migration dump to restore.
    """
    snapshot: dict[str, Any] = json.loads(read_snapshot_text(args.snapshot))
    snapshot_key = snapshot.get("api_key")
    if not isinstance(snapshot_key, str) or not snapshot_key:
        fail("pre-upgrade snapshot has no provider key")
    actual_key = await provider_key(args.database, args.provider)
    if actual_key != snapshot_key:
        fail("stored provider key differs from the pre-upgrade snapshot")
    expected_value = await asyncio.to_thread(
        Path(args.synthetic_key_file).read_text, encoding="utf-8"
    )
    secret = os.environ.get("NARRE_SECRET_KEY")
    if not secret:
        fail("NARRE_SECRET_KEY is not set; cannot decrypt the synthetic provider key")
    try:
        decrypted = Fernet(secret.encode()).decrypt(actual_key.encode()).decode()
    except Exception as exc:
        fail(f"synthetic provider key did not decrypt with the test key ({type(exc).__name__})")
    if decrypted != expected_value:
        fail("decrypted synthetic provider key does not match the expected test value")
    print("provider key decrypted")
    print("provider key verified against pre-upgrade snapshot")
    return 0


async def verify_restore(args: argparse.Namespace) -> int:
    snapshot: dict[str, Any] = json.loads(read_snapshot_text(args.snapshot))
    pre_revision = snapshot.get("revision")
    snapshot_key = snapshot.get("api_key")
    if not isinstance(pre_revision, str) or not pre_revision:
        fail("pre-upgrade snapshot has no revision")
    if not isinstance(snapshot_key, str) or not snapshot_key:
        fail("pre-upgrade snapshot has no provider key")

    dump = Path(args.dump)
    if not await asyncio.to_thread(dump.is_file):
        fail(f"expected dump is missing: {dump}")
    await require_fresh_target(args.target_db)

    source_revision = await revision(args.source_db)
    if source_revision != args.expected_target_revision:
        fail(f"source database is at {source_revision}, expected {args.expected_target_revision}")
    source_key_before = await provider_key(args.source_db, args.provider_id)
    if source_key_before != snapshot_key:
        fail(
            "source database changed before restore verification: "
            "provider key differs from the pre-upgrade snapshot"
        )
    source_prose_before = await prose_count(args.source_db, args.chapter_id, args.prose)
    if source_prose_before != 1:
        fail("source database changed before restore verification: prose is missing")

    restore_dump(dump, args.target_db)
    await require_restored_owner(args.target_db)

    target_revision = await revision(args.target_db)
    if target_revision != pre_revision:
        fail(
            f"restored target is at {target_revision}, expected pre-upgrade revision {pre_revision}"
        )
    await require_book(
        args.target_db,
        novel_id=args.novel_id,
        novel_title=args.novel_title,
        chapter_id=args.chapter_id,
        chapter_title=args.chapter_title,
    )
    if await prose_count(args.target_db, args.chapter_id, args.prose) != 1:
        fail("the restored target is missing the prepared prose")
    restored_key = await provider_key(args.target_db, args.provider_id)
    if restored_key != snapshot_key:
        fail("the restored provider ciphertext differs from the pre-upgrade value")

    expected_value = await asyncio.to_thread(
        Path(args.synthetic_key_file).read_text, encoding="utf-8"
    )
    secret = os.environ.get("NARRE_SECRET_KEY")
    if not secret:
        fail("NARRE_SECRET_KEY is not set; cannot decrypt the synthetic provider key")
    try:
        decrypted = Fernet(secret.encode()).decrypt(restored_key.encode()).decode()
    except Exception as exc:
        fail(f"synthetic provider key did not decrypt with the test key ({type(exc).__name__})")
    if decrypted != expected_value:
        fail("decrypted synthetic provider key does not match the expected test value")
    print("provider key decrypted")

    source_revision_after = await revision(args.source_db)
    source_key_after = await provider_key(args.source_db, args.provider_id)
    source_prose_after = await prose_count(args.source_db, args.chapter_id, args.prose)
    if (
        source_revision_after != args.expected_target_revision
        or source_key_after != source_key_before
        or source_prose_after != source_prose_before
    ):
        fail("source database changed during restore verification")
    print(
        f"restore verified: {dump.name} restored into {args.target_db} at "
        f"{pre_revision} with book, chapter, prose and synthetic provider key"
    )
    print(f"source database unchanged at {source_revision_after}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)

    revision_parser = subcommands.add_parser("revision", help="print one database revision")
    revision_parser.add_argument("--database", required=True)

    snapshot_parser = subcommands.add_parser(
        "snapshot", help="capture revision and provider ciphertext before upgrade"
    )
    snapshot_parser.add_argument("--database", required=True)
    snapshot_parser.add_argument("--provider", required=True)
    snapshot_parser.add_argument("--out", required=True)

    key_parser = subcommands.add_parser(
        "verify-key", help="compare and decrypt the stored provider key after upgrade"
    )
    key_parser.add_argument("--database", required=True)
    key_parser.add_argument("--provider", "--provider-id", dest="provider", required=True)
    key_parser.add_argument("--snapshot", required=True)
    key_parser.add_argument("--synthetic-key-file", required=True)

    verify_parser = subcommands.add_parser(
        "verify-restore", help="restore a dump into a fresh target and prove the state"
    )
    verify_parser.add_argument("--source-db", required=True)
    verify_parser.add_argument("--target-db", required=True)
    verify_parser.add_argument("--expected-target-revision", required=True)
    verify_parser.add_argument("--snapshot", required=True)
    verify_parser.add_argument("--dump", required=True)
    verify_parser.add_argument("--novel-id", required=True)
    verify_parser.add_argument("--novel-title", required=True)
    verify_parser.add_argument("--chapter-id", required=True)
    verify_parser.add_argument("--chapter-title", required=True)
    verify_parser.add_argument("--prose", required=True)
    verify_parser.add_argument("--provider-id", required=True)
    verify_parser.add_argument("--synthetic-key-file", required=True)
    return parser


async def run(args: argparse.Namespace) -> int:
    if args.command == "revision":
        print(await revision(args.database))
        return 0
    if args.command == "snapshot":
        return await capture_snapshot(args)
    if args.command == "verify-key":
        return await verify_key(args)
    return await verify_restore(args)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(run(args))
    except VerificationFailedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
