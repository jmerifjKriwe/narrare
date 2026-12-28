"""The pre-migration dump — design D5's copy of the database as it was.

Before an upgrade applies pending revisions to a database that holds tables,
the database is dumped in pg_dump's custom format: a run with pending
revisions either produces a restorable dump or migrates nothing. The dump is
a precondition of that one run, not of the installation — with nothing
pending or nothing to protect (an empty first boot takes no dump), no dump
tool is ever invoked. ``pg_restore --dbname=<fresh database> <file>`` brings a
dump back; the gates' round-trip test proves it.

Everything that can go wrong here — the directory, the command template,
the subprocess, the write — raises ``BackupFailed``, so the caller's one
refusal covers every way a dump cannot be produced. The subprocess is
bounded by ``NARRE_BACKUP_TIMEOUT`` (seconds, default 300): a ``pg_dump``
that stalls — or sits at a password prompt — is killed and becomes that
refusal, not a migration that never returns.
"""

import asyncio
import re
import shlex
import subprocess  # nosec B404
import sys
from contextlib import suppress
from datetime import UTC, datetime
from os import environ, replace
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlencode

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from pathlib import Path


class BackupFailed(RuntimeError):  # noqa: N818  the name is the task interface
    """The pre-migration dump could not be produced."""


# Seconds a dump may run before it is killed and the run fails (D5): a
# stalled pg_dump must not block the migration forever.
DEFAULT_BACKUP_TIMEOUT = 300.0


def _backup_timeout() -> float:
    """The dump subprocess's budget, from ``NARRE_BACKUP_TIMEOUT`` (seconds)."""
    raw = environ.get("NARRE_BACKUP_TIMEOUT")
    if not raw:
        return DEFAULT_BACKUP_TIMEOUT
    try:
        seconds = float(raw)
    except ValueError:
        raise BackupFailed(
            f"NARRE_BACKUP_TIMEOUT is not a number of seconds: {raw!r}; set it to a "
            "positive number, or unset it for the default "
            f"{DEFAULT_BACKUP_TIMEOUT:g}"
        ) from None
    if seconds <= 0:
        raise BackupFailed(
            f"NARRE_BACKUP_TIMEOUT must be a positive number of seconds, not {raw!r}"
        )
    return seconds


def backup_environment(database_url: str, base: dict[str, str] | None = None) -> dict[str, str]:
    """The subprocess environment for a dump: the password travels in PGPASSWORD.

    The URL handed to argv never carries the password, so the decoded password
    is put in ``PGPASSWORD`` only. The environment is never logged.
    """
    env = dict(environ if base is None else base)
    parsed = make_url(database_url)
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    return env


def backup_command(database_url: str, file: Path) -> list[str]:
    """The dump command for one database and one target file.

    ``NARRE_BACKUP_COMMAND`` is a template with ``{url}`` and ``{file}``;
    the compose deployment's form runs pg_dump inside the database container,
    where the client lives, and lets the dump arrive on standard output. The
    default runs ``pg_dump`` from PATH and lets it write the file itself —
    ``dump_database`` accepts either: a written file wins, stdout is taken
    when no file appeared. The URL goes in as the app speaks it and comes
    out as libpq does: ``+asyncpg`` gone, and asyncpg's ``ssl`` option as
    libpq's ``sslmode`` (CodeRabbit round 3, 2026-11-01), and the password
    removed — ``backup_environment`` carries it in ``PGPASSWORD`` for the
    subprocess, never in argv. A template's ``{url}`` gets the same
    translation and the same password-free URL.

    A template with a stray brace or an unbalanced quote raises here;
    ``dump_database`` turns that into ``BackupFailed``.
    """
    url = _libpq_url(database_url)
    template = environ.get("NARRE_BACKUP_COMMAND")
    if template:
        command = shlex.split(template.format(url=url, file=file))
        if not command:
            raise BackupFailed("NARRE_BACKUP_COMMAND resolved to an empty command")
        return command
    return ["pg_dump", "--format=custom", "--no-owner", "--file", str(file), url]


def _libpq_url(database_url: str) -> str:
    """The URL as libpq's pg_dump speaks it: ``+asyncpg`` gone, ``ssl`` renamed.

    The asyncpg dialect spells the TLS option ``ssl``; libpq knows
    ``sslmode``. A URL that reached pg_dump as ``?ssl=require`` died on the
    unknown parameter, and a database reachable only over TLS never got its
    dump (CodeRabbit round 3, 2026-11-01). The value vocabulary is mostly
    shared (require, prefer, disable, verify-ca, verify-full), so the key is
    the only difference: an ``ssl`` becomes ``sslmode``; an ``sslmode``
    already present stays untouched and a duplicate ``ssl`` is dropped
    rather than sent twice; every other parameter passes through. The two
    booleans asyncpg also takes have no sslmode spelling of their own and
    are mapped: ``true`` — encrypt, don't verify — becomes ``require``,
    ``false`` becomes ``disable`` (round 3, closing items, 2026-11-01).

    The query is rendered with ``quote``'s ``%XX`` semantics, not
    ``render_as_string``'s ``quote_plus``: libpq does not decode ``+`` in a
    query value, so ``options=-c%20search_path%3Dpublic`` — a DSN asyncpg
    accepts — must not come back as ``options=-c+search_path…`` and die on
    an ``unrecognized configuration parameter "+search_path"`` (round 3,
    fix 2, 2026-11-01).
    """
    url = make_url(database_url.replace("+asyncpg", ""))
    # Parsing a DSN string yields string values only; SQLAlchemy types
    # URL.query wider (programmatic duplicates become tuples) — narrowed to
    # what a parsed query actually holds.
    query = cast("dict[str, str]", dict(url.query))
    if "ssl" in query:
        value = query.pop("ssl")
        # Only the booleans need a translation: every other ssl value is
        # already an sslmode value. setdefault keeps an sslmode that is
        # present and drops the duplicate ssl either way.
        query.setdefault("sslmode", {"true": "require", "false": "disable"}.get(value, value))
    # URL.set(password=None) keeps the existing password in SQLAlchemy 2.1;
    # _replace removes it so the rendered argv URL carries no credentials.
    stem = url._replace(query={}, password=None).render_as_string(  # pyright: ignore[reportPrivateUsage]
        hide_password=False
    )
    if not query:
        return stem
    return f"{stem}?{urlencode(query, quote_via=quote)}"


def _run_dump(
    command_line: list[str],
    partial: Path,
    *,
    timeout: float,
    file: Path,
    file_existed_before: bool,
    env: dict[str, str],
) -> subprocess.CompletedProcess[bytes]:
    """Run the dump command with its stdout streaming into the sink."""
    try:
        sink = partial.open("wb")
    except OSError as exc:
        raise BackupFailed(f"could not write the dump to {partial}: {exc}") from exc
    try:
        with sink:
            try:
                # nosemgrep -- audit rule; NARRE_BACKUP_COMMAND is operator config
                result = subprocess.run(  # noqa: S603  # nosec B603
                    # nosemgrep -- tainted-env rule anchors on the argument
                    command_line,
                    stdout=sink,
                    stderr=subprocess.PIPE,
                    env=env,
                    check=False,
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired as exc:
                # The stalled run's leftovers go the way every failed
                # run's leftovers go: gone (the name is unique per
                # run; this file was never pre-existing).
                if not file_existed_before:
                    file.unlink(missing_ok=True)
                raise BackupFailed(
                    f"{command_line[0]} did not finish within {timeout:g}s "
                    f"(NARRE_BACKUP_TIMEOUT); a dump that stalls — or sits at a "
                    "password prompt — is killed here instead of blocking the migration"
                ) from exc
            except OSError as exc:
                raise BackupFailed(f"{command_line[0]} could not be run: {exc}") from exc
    except OSError as exc:
        # The close flushes what run() streamed — ENOSPC and EIO surface
        # there, not inside run(); they are the write's failure, not the
        # command's. A --file target the command managed to fill under
        # those conditions is not trusted either: the run failed, and a
        # failed run leaves nothing that looks like a dump.
        if not file_existed_before:
            file.unlink(missing_ok=True)
        raise BackupFailed(f"could not write the dump to {partial}: {exc}") from exc
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace").strip()
        # A failed pg_dump --file run leaves its (zero-byte) target
        # behind; it must not survive as a dump, and must not evict a
        # restorable one from retention. Only this run's leftover goes.
        if not file_existed_before:
            file.unlink(missing_ok=True)
        raise BackupFailed(stderr or f"{command_line[0]} exited {result.returncode}")
    return result


def _read_magic(artifact: Path) -> bytes:
    """The archive's first five bytes — the ``PGDMP`` magic probe.

    Synchronous by design: it runs inside ``_accept_dump``, which
    ``dump_database`` hands to ``asyncio.to_thread``, so the read never
    blocks the event loop (S7493), like the dump itself.
    """
    with artifact.open("rb") as probe:
        return probe.read(5)


def _accept_dump(
    artifact: Path,
    *,
    command_line: list[str],
    timeout: float,
    file: Path,
    file_existed_before: bool,
    env: dict[str, str],
) -> None:
    """Accept the artifact the run left, or refuse it as no restorable copy.

    The first probe is cheap: the ``PGDMP`` magic, which refuses the prose
    a command wrote into ``{file}`` (``pg_dump`` without
    ``--format=custom``) without paying for a subprocess. The second is the
    proof: ``pg_restore --list`` reads the archive's table of contents with
    the toolchain the restore itself needs, so a truncated or corrupt
    archive — the magic on five intact bytes, a cut TOC behind them — is
    refused where the magic alone passed it (CodeRabbit round 3,
    2026-11-01).

    Synchronous, like ``_run_dump``: ``dump_database`` hands it to
    ``asyncio.to_thread``, so the probe's read, ``pg_restore --list`` and
    every refusal's cleanup run in one worker thread and the loop stays free.
    ``timeout`` is ``pg_restore``'s budget (NARRE_BACKUP_TIMEOUT), not a wait.
    """
    magic = _read_magic(artifact)
    if magic != b"PGDMP":
        # The refused artifact goes the way every failed run's leftover
        # goes: gone — unless it pre-existed (the name is unique per
        # run; it never does).
        if not file_existed_before:
            file.unlink(missing_ok=True)
        raise BackupFailed(
            f"{command_line[0]} produced neither a dump file nor output a pg_restore could read"
        )
    try:
        listing = subprocess.run(  # noqa: S603  # nosec B603  fixed argv
            ["pg_restore", "--list", str(artifact)],  # noqa: S607  tool from PATH, like pg_dump
            capture_output=True,
            env=env,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        # A probe failure cleans like a probe refusal: an unproven
        # dump is not left looking like one.
        if not file_existed_before:
            file.unlink(missing_ok=True)
        raise BackupFailed(
            f"pg_restore did not finish within {timeout:g}s "
            "(NARRE_BACKUP_TIMEOUT); an unreadable dump is not accepted"
        ) from exc
    except OSError as exc:
        if not file_existed_before:
            file.unlink(missing_ok=True)
        raise BackupFailed(
            f"pg_restore could not be run: {exc}; install postgresql-client "
            "so the dump can be checked"
        ) from exc
    if listing.returncode != 0:
        # The refusal's cleanup is the magic probe's: the finally takes
        # the partial, and a --file target the command filled is
        # unlinked here — nothing survives that looks like a dump.
        if not file_existed_before:
            file.unlink(missing_ok=True)
        stderr = listing.stderr.decode(errors="replace").strip()
        raise BackupFailed(
            "the dump is unreadable — truncated or corrupt (pg_restore --list "
            f"exited {listing.returncode}: {stderr or 'no message'}); nothing "
            "migrates without a restorable copy"
        )


# The dump filename's timestamp suffix: ``%Y%m%dT%H%M%S%f``.
_DUMP_SUFFIX = r"-\d{8}T\d{6}\d{6}\.dump"


def _database_filename_component(database: str) -> str:
    """Encode a database name as one filesystem-safe, injective path component.

    ``quote(..., safe="")`` leaves ASCII letters, digits, ``_``, ``.``, ``-``
    and ``~`` untouched — ordinary database names keep their exact spelling,
    so existing plain dumps stay in the same retention group — while ``/``,
    ``\\``, ``%``, ``?`` and every other separator or special byte become
    ``%XX``. ``%`` itself is escaped, so distinct database names cannot
    collide (finding 36 / PR #1536).
    """
    return quote(database, safe="")


def _retention_pattern(database: str) -> re.Pattern[str]:
    """Match this database's dumps: current names and legacy query-bearing ones.

    A current name is the encoded database component plus the exact dump
    timestamp suffix; matching the whole name keeps ``books-`` from claiming
    ``books-staging-<timestamp>.dump``. Legacy dumps from before query options
    left filenames used the raw URL tail: for a database without ``/`` that is
    ``<database>?<query>-<timestamp>.dump``, and they join the same retention
    group so they count toward ``keep`` and age out instead of surviving
    forever (finding 36 / PR #1536).
    """
    component = re.escape(_database_filename_component(database))
    patterns = [rf"^{component}{_DUMP_SUFFIX}$"]
    if "/" not in database:
        patterns.append(rf"^{re.escape(database)}\?[^/]*{_DUMP_SUFFIX}$")
    return re.compile("|".join(patterns))


def _retain_dumps(directory: Path, database: str, file: Path, keep: int) -> None:
    """Keep the newest ``keep`` dumps of this database; evict the rest.

    ``keep`` counts the dump just written, so one is the floor: zero would
    slice ``dumps[-1:]`` and evict the wrong set, and the dump this run wrote
    is never its own victim. The clamp sits here, beside the slice, so a
    direct caller meets the same contract as ``dump_database`` (#758); it is
    deliberate, not a silent default (#490).
    """
    keep = max(keep, 1)
    # Only this database's dumps count: the filename carries the encoded
    # database name plus the exact dump timestamp, with legacy query-bearing
    # names for the same database included, and another stack's dumps sharing
    # the directory are not eviction victims (CodeRabbit round 1, 2026-11-01;
    # finding 36 / PR #1536).
    pattern = _retention_pattern(database)
    dumps = sorted(
        (
            path
            for path in directory.glob("*.dump")
            if path != file and pattern.fullmatch(path.name)
        ),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    for stale in dumps[keep - 1 :]:
        stale.unlink()


async def _await_worker[T](worker: Coroutine[Any, Any, T], *, on_cancel: Callable[[], None]) -> T:
    """Await a worker thread to completion, even when cancellation arrives.

    Dump and acceptance both run in worker threads. Cancelling this coroutine
    must not return (and release the migration's advisory lock) while the
    worker still runs or still cleans up after a refusal: a waiting migration
    sharing the directory could already have listed the file for retention and
    then fail on its stat/unlink. Shield the worker task, wait for it when
    cancellation arrives, run the caller's cancellation cleanup, and only then
    let the cancellation continue. Repeated cancellations cannot shorten the
    wait; the worker's own exception is consumed here so the cancellation
    propagates cleanly.
    """
    task = asyncio.create_task(worker)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Keep waiting even if cancellation arrives again: awaiting the
        # worker directly would cancel it and let this coroutine return
        # before the worker finished.
        while not task.done():
            with suppress(asyncio.CancelledError, Exception):
                await asyncio.shield(task)
        with suppress(Exception):
            task.result()
        on_cancel()
        raise


async def dump_database(database_url: str, directory: Path, *, keep: int = 3) -> Path:
    """Dump one database into ``directory``; return the dump's path.

    The command comes from ``backup_command``, which hands pg_dump a URL it
    speaks: ``+asyncpg`` gone, and asyncpg's ``ssl`` option as libpq's
    ``sslmode``. Every failure raises ``BackupFailed``: a
    directory that cannot be created or written, a template that cannot be
    resolved, a command that exits non-zero or cannot start, a command that
    outlives ``NARRE_BACKUP_TIMEOUT`` (seconds, default 300), output no
    pg_restore could read — acceptance is the ``PGDMP`` magic and then
    ``pg_restore --list``, so a truncated archive is refused as roundly as
    a non-dump — a write that does not land. The dump is written
    to a ``.partial`` sink and renamed into place only once accepted, so a
    failed run never leaves a valid-looking ``*.dump`` behind. The filename
    encodes the database name as one filesystem-safe, injective component
    (``_database_filename_component``), so a name with ``/`` cannot become a
    subdirectory or escape the directory and distinct names cannot collide.
    After a successful dump only the newest ``keep`` dumps *of this database*
    remain — the filename carries the encoded database name, so dumps another
    stack keeps in the same directory are never eviction victims (CodeRabbit
    round 1, 2026-11-01; finding 36 / PR #1536) — and the dump just written is
    never its own victim, whatever ``keep`` says.

    The subprocess runs in a worker thread, like the alembic commands: this
    coroutine's loop must stay free. Its stdout streams straight into the
    sink; only stderr (small) is buffered, for the failure message.
    """
    try:
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupFailed(f"could not create the dump directory {directory}: {exc}") from exc
    try:
        url = make_url(database_url)
    except ArgumentError as exc:
        # SQLAlchemy's, not Python's: an unparseable URL must meet the
        # module's contract — every failure is BackupFailed — even
        # though prepare_database never hands one here (latent, direct
        # callers only).
        raise BackupFailed(f"the database URL does not parse: {exc}") from exc
    if not url.database:
        raise BackupFailed("the database URL names no database")
    # The filename and the retention group name the database only, encoded
    # as one filesystem-safe component; connection options (TLS and other
    # query parameters) are not part of it, so changing them keeps the same
    # assignment and still matches old dumps (including legacy query-bearing
    # filenames in retention).
    database = url.database
    component = _database_filename_component(database)
    file = directory / f"{component}-{datetime.now(UTC):%Y%m%dT%H%M%S%f}.dump"
    partial = file.with_name(f"{file.name}.partial")
    try:
        try:
            command_line = backup_command(database_url, file)
        except ArgumentError as exc:
            # SQLAlchemy's, not Python's: an unparseable URL must meet the
            # module's contract — every failure is BackupFailed — even
            # though prepare_database never hands one here (latent, direct
            # callers only).
            raise BackupFailed(f"the database URL does not parse: {exc}") from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise BackupFailed(
                f"NARRE_BACKUP_COMMAND is not a usable template ({type(exc).__name__}: {exc}); "
                "it must contain the {url} and {file} placeholders, and quote any path "
                "that has spaces"
            ) from exc
        # A dump that was just written is never its own victim; the helper
        # clamps "keep" to that floor, so a direct caller cannot slice it away.
        file_existed_before = file.exists()  # the name is unique per run; it never does
        # The timeout is resolved before the sink is opened: a bad
        # NARRE_BACKUP_TIMEOUT must not leave a file descriptor behind.
        # The acceptance probe's pg_restore runs under the same budget.
        timeout = _backup_timeout()
        env = backup_environment(database_url)

        def _remove_cancelled_file() -> None:
            # An aborted run must not leave its --file target behind: the
            # next run's retention could count the unfinished dump and evict
            # a restorable backup. Only this run's file goes (the name is
            # unique per run; it never pre-exists).
            if not file_existed_before:
                with suppress(OSError):
                    file.unlink(missing_ok=True)

        await _await_worker(
            asyncio.to_thread(
                _run_dump,
                command_line,
                partial,
                timeout=timeout,
                file=file,
                file_existed_before=file_existed_before,
                env=env,
            ),
            on_cancel=_remove_cancelled_file,
        )
        # Acceptance runs two probes on whichever artifact the run left —
        # the --file form's own target, or the stdout partial when no file
        # appeared.
        artifact = file if file.exists() and file.stat().st_size > 0 else partial
        await _await_worker(
            asyncio.to_thread(
                _accept_dump,
                artifact,
                command_line=command_line,
                timeout=timeout,
                file=file,
                file_existed_before=file_existed_before,
                env=env,
            ),
            on_cancel=_remove_cancelled_file,
        )
        if artifact is partial:
            replace(partial, file)

        # Retention, on both paths — the --file form's dump ages just the same.
        _retain_dumps(directory, database, file, keep)
        return file
    except OSError as exc:
        # ENOSPC, permission and other filesystem failures during the accept/
        # rename/retention steps must not escape as raw tracebacks: the
        # module's contract is BackupFailed for every way a dump cannot be
        # produced (issue #489).
        raise BackupFailed(f"could not finalise the dump {file}: {exc}") from exc
    finally:
        # Cleanup must not escape as a raw OSError and mask the original
        # failure (issue #489 / review). FileNotFoundError is already
        # tolerated by missing_ok=True; any other failure is converted
        # only when nothing else is propagating.
        try:
            partial.unlink(missing_ok=True)
        except OSError as exc:
            if sys.exc_info()[0] is None:
                raise BackupFailed(f"could not remove the partial dump {partial}: {exc}") from exc
