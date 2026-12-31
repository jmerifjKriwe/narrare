"""Run a bounded product proof in a process with no inherited application state."""

from __future__ import annotations

import json
import math
import os
import re
import select
import signal
import subprocess
import sys
import threading
from contextlib import suppress
from dataclasses import asdict
from secrets import token_hex
from time import monotonic
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy.engine import make_url

from .. import contract as c
from ..runner import IsolationError, planned_calls, repository_root, run
from ..target import checked_target
from .base import Conditions, UnitOutput

if TYPE_CHECKING:
    from collections.abc import Callable, MutableMapping
    from pathlib import Path
    from types import FrameType, TracebackType

    from ..dataset import Dataset, Unit

BOUNDS = {c.EXTRACTION: 4, c.CONSISTENCY: 4, c.INTERVIEW: 2, c.REWRITE: 1}
DB_PREFIX = "narrare_ai_eval"

# The worker imports app.kernel.db.testsupport, which resolves the test server
# from NARRE_TEST_DATABASE_URL / NARRE_TEST_DB_PORT. Both must cross the spawn
# boundary, or the adapter creates its database on the compose default while
# the rest of the suite uses the override. Everything else in the parent
# environment stays out: the worker sets its own product and database
# variables, and parent secrets or a parent NARRE_DATABASE_URL must never reach
# it. LC_CTYPE is tolerated by the worker because CPython may inject it, but is
# never forwarded by this builder.
TEST_DATABASE_ENV = frozenset({"NARRE_TEST_DATABASE_URL", "NARRE_TEST_DB_PORT"})
WORKER_ENV_ALLOWED = TEST_DATABASE_ENV | {"PATH", "LC_CTYPE"}


def worker_environment() -> dict[str, str]:
    """The environment a worker process inherits: PATH and test-server overrides only."""
    environment = {"PATH": os.environ.get("PATH", os.defpath)}
    for name in sorted(TEST_DATABASE_ENV):
        value = os.environ.get(name)
        if value is not None:
            environment[name] = value
    return environment


def database_port(admin_url: str) -> int:
    """The port in a resolved test-server URL, or PostgreSQL's 5432 when omitted."""
    return make_url(admin_url).port or 5432


def worker_inherited_environment(environ: MutableMapping[str, str]) -> list[str]:
    """Strip worker plumbing from `environ` and return the sorted names the product sees."""
    # CPython may introduce LC_CTYPE itself under a cleared environment.
    environ.pop("LC_CTYPE", None)
    for name in TEST_DATABASE_ENV:
        environ.pop(name, None)
    return sorted(environ)


def worker_runtime_environment(
    environ: MutableMapping[str, str],
    admin_url: Callable[[str], str],
) -> tuple[list[str], set[int]]:
    """Validate and prepare the worker env in place; return its report and allowed DB ports."""
    if "NARRE_DATABASE_URL" in environ:
        raise IsolationError("inherited_database_url")
    if set(environ) - WORKER_ENV_ALLOWED:
        raise IsolationError("unexpected_worker_environment")
    ports = {database_port(admin_url("postgres"))}
    # The test-server overrides direct the resolver; they are plumbing the
    # product must not see, so strip them after resolving and before reporting.
    return worker_inherited_environment(environ), ports


def checked_database(database: str, prefix: str) -> str:
    if (
        re.fullmatch(rf"{DB_PREFIX}_[0-9a-f]{{16}}", prefix) is None
        or re.fullmatch(rf"{prefix}_[0-9a-f]{{16}}", database) is None
    ):
        raise IsolationError("unsafe_database")
    return database


def _interrupt(signum: int) -> None:
    if signum == signal.SIGINT:
        raise KeyboardInterrupt
    raise SystemExit(128 + signum)


class _Pipe:
    """One bounded JSON-lines conversation; a hung worker cannot hold either pipe."""

    def __init__(self, *, stderr_path: Path | None = None) -> None:
        self._stderr_path = stderr_path
        self._stderr_file = stderr_path.open("ab") if stderr_path is not None else None
        self._stderr_start = 0
        try:
            if self._stderr_file is not None:
                self._stderr_start = os.fstat(self._stderr_file.fileno()).st_size
            process = subprocess.Popen(
                [sys.executable, "-m", "scripts.ai_eval.adapters.app_worker"],
                cwd=repository_root(),
                env=worker_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr_file if self._stderr_file is not None else subprocess.DEVNULL,
                bufsize=0,
            )
            stdin = process.stdin
            stdout = process.stdout
            if stdin is None or stdout is None:  # the PIPE arguments above guarantee both
                process.kill()
                process.wait()
                raise IsolationError("worker_pipes_unavailable")
        except BaseException:
            if self._stderr_file is not None:
                self._stderr_file.close()
            raise
        self.process = process
        self.reader = stdout
        self.writer = stdin
        os.set_blocking(self.writer.fileno(), False)
        self.buffer = bytearray()

    def _exit_code(self, deadline: float) -> str:
        code = self.process.poll()
        if code is None:
            try:
                code = self.process.wait(timeout=max(0.0, deadline - monotonic()))
            except subprocess.TimeoutExpired:
                code = None
        return "unknown" if code is None else str(code)

    def _stderr_tail(self) -> str:
        if self._stderr_path is None:
            return "(empty)"
        try:
            with self._stderr_path.open("rb") as file:
                file.seek(0, os.SEEK_END)
                size = max(self._stderr_start, file.tell())
                file.seek(max(self._stderr_start, size - 4096 * 4))
                data = file.read()
        except OSError:
            return "(empty)"
        tail = data.decode("utf-8", errors="replace")[-4096:]
        return tail if tail else "(empty)"

    def _error(self, code: str, deadline: float) -> IsolationError:
        diagnostics = (
            f"worker exit code: {self._exit_code(deadline)}\n"
            f"worker stderr tail:\n{self._stderr_tail()}"
        )
        return IsolationError(code, diagnostics=diagnostics)

    def exchange(self, message: dict[str, Any], seconds: float) -> dict[str, Any]:
        deadline = monotonic() + seconds
        content = memoryview((json.dumps(message, allow_nan=False) + "\n").encode())
        try:
            while content:
                if not select.select([], [self.writer], [], max(0, deadline - monotonic()))[1]:
                    raise self._error("worker_timeout", deadline)
                content = content[os.write(self.writer.fileno(), content) :]
            while b"\n" not in self.buffer:
                if not select.select([self.reader], [], [], max(0, deadline - monotonic()))[0]:
                    raise self._error("worker_timeout", deadline)
                received = os.read(self.reader.fileno(), 65536)
                if not received:
                    raise self._error("worker_exited", deadline)
                self.buffer.extend(received)
        except BrokenPipeError:
            raise self._error("worker_exited", deadline) from None
        line, _, self.buffer = self.buffer.partition(b"\n")
        try:
            response = json.loads(line)
        except ValueError:
            raise IsolationError("protocol_error") from None
        if not isinstance(response, dict):
            raise IsolationError("protocol_error")
        response = cast("dict[str, Any]", response)
        if response.get("op") == "error":
            code = response.get("code")
            if not isinstance(code, str) or re.fullmatch(r"[a-z0-9_]{1,64}", code) is None:
                raise IsolationError("protocol_error")
            raise self._error(code, deadline)
        return response

    def close(self) -> None:
        self.writer.close()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.reader.close()
            if self._stderr_file is not None:
                self._stderr_file.close()


class AppAdapter:
    """One task's private database and one worker for the lifetime of a run."""

    kind = "app"
    limitations = (
        "request_settings_not_exposed",
        "model_revision_unknown",
        "truncation_not_signalled",
        "raw_generation_not_accessible",
    )

    def __init__(
        self,
        path: str,
        *,
        provider: str,
        base_url: str | None = None,
        model: str | None = None,
        api_key_env: str | None = None,
        stand_in_answers: tuple[str, ...] = (),
        stand_in_usage: bool = True,
        stand_in_crash_after: str | None = None,
        stand_in_fail_first_attempt: bool = False,
        stand_in_omit_done: bool = False,
        poll_deadline_s: float = 120.0,
        worker_stderr_path: Path | None = None,
    ) -> None:
        if path not in BOUNDS:
            raise ValueError("unsupported_task")
        if provider not in ("fake", "stand-in", "environment"):
            raise ValueError("unsupported_provider")
        if provider == "environment":
            checked_target(base_url, model)
            if (
                api_key_env is not None
                and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", api_key_env) is None
            ):
                raise ValueError("invalid_key_variable")
        elif base_url is not None:
            checked_target(base_url, model or provider)
        if not math.isfinite(poll_deadline_s) or poll_deadline_s <= 0:
            raise ValueError("invalid_deadline")
        self.task = path
        self.path = provider
        self.form = {
            "fake": "product-fake",
            "stand-in": "product-stand-in",
            "environment": "product",
        }[provider]
        self.max_calls_per_unit = BOUNDS[path]
        self._options = {
            "task": path,
            "provider": provider,
            "base_url": base_url if provider == "environment" else None,
            "model": model if provider == "environment" else None,
            "answers": stand_in_answers,
            "usage": stand_in_usage,
            "crash_after": stand_in_crash_after,
            "fail_first_attempt": stand_in_fail_first_attempt,
            "omit_done": stand_in_omit_done,
        }
        self._api_key_env = api_key_env if provider == "environment" else None
        self._worker_stderr_path = worker_stderr_path
        self._deadline = poll_deadline_s
        self._pipe: _Pipe | None = None
        self._conditions: Conditions | None = None
        self._baseline: dict[str, Any] = {}
        self._prefix = f"{DB_PREFIX}_{token_hex(8)}"
        self._lease = token_hex(16)
        self._database_oid: int | None = None
        self._previous_signals: dict[int, Any] = {}
        self._closing = False
        self._deferred_signal: int | None = None
        self.database: str | None = None
        self.database_dropped = False
        self.worker_environment: list[str] = []
        self.requests: list[dict[str, Any]] = []
        self.observed: dict[str, Any] = {}
        self.usage_snapshot: dict[str, Any] = {}
        self.booked_calls = 0

    def _exchange(self, message: dict[str, Any]) -> dict[str, Any]:
        if self._pipe is None:
            raise IsolationError("worker_not_started")
        return self._pipe.exchange(message, self._deadline)

    def __enter__(self) -> AppAdapter:
        if self._pipe is not None or self.database is not None:
            raise IsolationError("worker_already_used")
        try:
            if threading.current_thread() is threading.main_thread():
                for signum in (signal.SIGTERM, signal.SIGINT):
                    self._previous_signals[signum] = signal.signal(signum, self._on_signal)
            self._pipe = _Pipe(stderr_path=self._worker_stderr_path)
            prepared = self._exchange({"op": "prepare", "prefix": self._prefix})
            if prepared.get("op") != "prepared":
                raise IsolationError("protocol_error")
            self.database = checked_database(prepared["database"], self._prefix)
            key = os.environ.get(self._api_key_env) if self._api_key_env is not None else None
            created = self._exchange(
                {"op": "start", **self._options, "key": key, "lease": self._lease}
            )
            oid = created.get("database_oid")
            if (
                created.get("op") != "created"
                or created.get("database") != self.database
                or type(oid) is not int
                or oid <= 0
            ):
                raise IsolationError("protocol_error")
            self._database_oid = oid
            started = self._exchange({"op": "activate"})
            if started.get("op") != "started" or started["database"] != self.database:
                raise IsolationError("protocol_error")
            self.worker_environment = started["environment"]
            self._conditions = Conditions(**started["conditions"])
            self._baseline = started["observed"]
        except BaseException:
            self._close(graceful=False)
            raise
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self._close(graceful=_exc_type is None)

    def _on_signal(self, signum: int, _frame: FrameType | None) -> None:
        if self._closing:
            if self._deferred_signal is None:
                self._deferred_signal = signum
            return
        _interrupt(signum)

    def _close(self, *, graceful: bool) -> None:
        self._closing = True
        try:
            pipe = self._pipe
            if pipe is not None:
                try:
                    if graceful:
                        with suppress(IsolationError):
                            reply = pipe.exchange({"op": "stop"}, min(self._deadline, 5))
                            self.database_dropped = reply == {
                                "op": "stopped",
                                "database_dropped": True,
                            }
                finally:
                    try:
                        pipe.close()
                    finally:
                        self._pipe = None
                        if self.database is not None and not self.database_dropped:
                            self._rescue(self.database)
        finally:
            for signum, previous in self._previous_signals.items():
                signal.signal(signum, previous)
            self._previous_signals.clear()
            self._closing = False
        if self._deferred_signal is not None:
            _interrupt(self._deferred_signal)

    def _rescue(self, database: str) -> None:
        rescue = _Pipe(stderr_path=self._worker_stderr_path)
        try:
            reply = rescue.exchange(
                {
                    "op": "cleanup",
                    "database": database,
                    "prefix": self._prefix,
                    "lease": self._lease,
                    "database_oid": self._database_oid,
                },
                10,
            )
            self.database_dropped = reply == {"op": "stopped", "database_dropped": True}
            if not self.database_dropped:
                raise IsolationError("cleanup_unverified")
        finally:
            rescue.close()

    def conditions(self) -> Conditions:
        if self._conditions is None:
            raise IsolationError("worker_not_started")
        return self._conditions

    async def run(
        self,
        dataset: Dataset,
        *,
        repetitions: int,
        variant: str,
        code_version: str,
        declared: dict[str, str],
        scorers: dict[str, str],
        max_calls: int | None,
        limitations: tuple[str, ...] = (),
        keep_raw: Path | None = None,
        note: str = "",
    ) -> c.RunRecord:
        """Run the shared scorer and add this run's product-specific limitations."""
        declarations = {
            key: value
            for key, value in declared.items()
            if key
            in ("revision", "quantization", "tokenizer", "runtime", "hardware_class", "ram_gb")
            and value not in ("unknown", "")
        }
        limits = [*self.limitations, *limitations]
        if "revision" in declarations:
            limits.remove("model_revision_unknown")
        if max_calls is None:
            max_calls = planned_calls(dataset, self.task, repetitions, self)
        record = await run(
            dataset,
            self,
            task=self.task,
            repetitions=repetitions,
            variant=variant,
            execution={
                "kind": "app",
                "form": self.form,
                "path": variant,
                "code_version": code_version,
                "stream": True,
                "repair_retry": self.task != c.REWRITE,
            },
            declared=declarations,
            scorers=scorers,
            limitations=limits,
            max_calls=max_calls,
            keep_raw=keep_raw,
            note=note,
        )
        if any(not case["calls_complete"] for case in record["cases"]):
            record["limitations"] = list(
                dict.fromkeys([*record["limitations"], "calls_not_persisted"])
            )
        if self.task == c.REWRITE:
            versions = next(
                (case for case in record["cases"] if case["prompt_version"] is not None), None
            )
            record["prompt"] = (
                {"key": c.REWRITE, "fingerprint": versions["prompt_version"]}
                if versions is not None
                else {"key": None, "fingerprint": None}
            )
            record["output_schema"] = {
                "fingerprint": versions["schema_version"] if versions is not None else None
            }
            if any(case["outcome"] == "unchanged" for case in record["cases"]):
                record["limitations"] = list(
                    dict.fromkeys([*record["limitations"], "versions_not_recorded_for_unchanged"])
                )
            record["compatibility_key"] = c.compatibility_key(record)
        return record

    def _unit(self, op: str, unit: Unit, repetition: int = 1) -> dict[str, Any]:
        if unit.task != self.task:
            raise IsolationError("wrong_task")
        # References are for the offline scorers and are never sent to the product.
        case = asdict(unit)
        case["payload"].pop("reference", None)
        response = self._exchange({"op": op, **case, "repetition": repetition})
        if (
            response.get("op") != ("result" if op == "unit" else "previewed")
            or response.get("case_id") != unit.case_id
            or response.get("repetition") != repetition
        ):
            raise IsolationError("protocol_error")
        return response

    async def preview(self, unit: Unit) -> dict[str, Any]:
        """Run the product's read-only planning route, without a provider request."""
        return self._unit("preview", unit)["plan"]

    async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
        result = self._unit("unit", unit, repetition)
        output = UnitOutput(**result["output"])
        self.observed = result["observed"]
        config = "model_config_hash"
        config_unknown = output.outcome == "error" and self.observed[config]["value"] is None
        if not config_unknown and self.observed[config] != self._baseline[config]:
            raise IsolationError("mixed_model_config")
        if any(
            self.observed[key] != value
            for key, value in self._baseline.items()
            if key != config
            and not (self.task == c.REWRITE and key in ("prompt_version", "schema_version"))
            and (output.outcome != "error" or self.observed[key]["value"] is not None)
        ):
            raise IsolationError("mixed_product_conditions")
        self.requests.extend(result["requests"])
        self.usage_snapshot = result["usage_snapshot"]
        self.booked_calls = result["booked_calls"]
        return output
