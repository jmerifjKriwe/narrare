"""Advisory AI evaluation command. Only the offline harness is available."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import socket
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, NoReturn
from unittest.mock import patch
from urllib.parse import urlsplit

from . import contract as c
from . import runner
from .dataset import load_dataset
from .describe import compare

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from .dataset import Dataset

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RUNS = Path("docs/superpowers/reports/ai-eval/runs")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse's default diagnostics can echo credentials and endpoint URLs.
        raise ValueError("invalid_arguments")


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = _Parser(allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    prove = commands.add_parser("prove", allow_abbrev=False)
    prove.add_argument("target", choices=["harness"])
    validate = commands.add_parser("validate", allow_abbrev=False)
    validate.add_argument("record", type=Path)
    export_requests = commands.add_parser("export-requests", allow_abbrev=False)
    export_requests.add_argument("--dataset", required=True)
    export_requests.add_argument("--task", required=True, choices=c.TASK_KEYS)
    export_requests.add_argument("--split", required=True, choices=c.SPLITS)
    run = commands.add_parser("run", allow_abbrev=False)
    run.add_argument("--dataset", required=True)
    run.add_argument("--task", required=True, choices=c.TASK_KEYS)
    run.add_argument("--split", required=True, choices=c.SPLITS)
    run.add_argument("--adapter", required=True, choices=c.EXECUTION_KINDS)
    run.add_argument("--variant", required=True)
    run.add_argument("--lang", action="append")
    run.add_argument("--repetitions", type=int, default=1)
    run.add_argument("--max-calls", type=int)
    run.add_argument("--out", type=Path, default=RUNS)
    run.add_argument("--keep-raw", type=Path)
    run.add_argument("--note", default="")
    for flag in (
        "provider",
        "base-url",
        "model",
        "api-key-env",
        "model-revision",
        "quantization",
        "tokenizer",
        "runtime",
        "hardware-class",
        "ram-gb",
    ):
        run.add_argument("--" + flag)
    return parser.parse_args(argv)


def _guard(args: argparse.Namespace) -> None:
    if args.ram_gb is not None and (
        not math.isfinite(float(args.ram_gb)) or float(args.ram_gb) <= 0
    ):
        raise ValueError("invalid_ram")
    if args.repetitions < 1 or (args.max_calls is not None and args.max_calls < 0):
        raise ValueError("invalid_plan")
    if (args.adapter == "openai-compatible" or args.provider == "environment") and (
        not args.base_url or not args.model
    ):
        raise ValueError("missing_target")
    if args.base_url is not None:
        url = urlsplit(str(args.base_url))
        if (
            url.scheme not in ("http", "https")
            or url.hostname not in ("127.0.0.1", "localhost", "::1")
            or url.username is not None
            or url.port == 0
            or "\\" in args.base_url
            or url.query
            or url.fragment
            or any(ord(ch) <= 32 for ch in args.base_url)
        ):
            raise ValueError("invalid_target")
    if args.adapter not in ("fake", "openai-compatible") or args.provider is not None:
        raise ValueError("unsupported_adapter")


async def _fake(
    data: Dataset,
    task: str,
    variant: str,
    *,
    repetitions: int = 1,
    limit: int | None = None,
    declared: dict[str, str] | None = None,
    note: str = "",
    raw: Path | None = None,
) -> c.RunRecord:
    from .adapters.fake import FakeAdapter

    adapter = FakeAdapter(variant)
    if limit is None:
        limit = runner.planned_calls(data, task, repetitions, adapter)
    return await runner.run(
        data,
        adapter,
        task=task,
        repetitions=repetitions,
        variant=variant,
        execution={
            "kind": adapter.kind,
            "form": adapter.form,
            "path": adapter.path,
            "code_version": "unknown",
            "stream": False,
            "repair_retry": False,
        },
        declared=declared or {},
        scorers={"domain": "1", "hygiene": "1"},
        limitations=[],
        note=note,
        keep_raw=raw,
        max_calls=limit,
    )


@contextmanager
def _offline_proof() -> Generator[Callable[[], None]]:
    """Install after asyncio creates its local wakeup socket pair."""
    attempted = False

    def blocked(*args: object, **kwargs: object) -> NoReturn:
        nonlocal attempted
        attempted = True
        raise runner.IsolationError

    def check() -> None:
        # Even an adapter that caught the socket exception must fail the proof.
        if attempted or any(
            name == "app" or name.startswith("app.") for name in tuple(sys.modules)
        ):
            raise runner.IsolationError

    check()
    with ExitStack() as stack:
        for name in (
            "socket",
            "create_connection",
            "getaddrinfo",
            "gethostbyname",
            "gethostbyname_ex",
            "gethostbyaddr",
            "getnameinfo",
        ):
            stack.enter_context(patch.object(socket, name, blocked))
        yield check
        check()


async def prove_harness() -> int:
    """Prove the local contract and comparison on development data only."""
    with _offline_proof() as check, TemporaryDirectory() as tmp:
        for task in (c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW):
            data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev")
            records: list[c.RunRecord] = []
            for behaviour in ("empty", "broken"):
                record = await _fake(data, task, behaviour)
                check()
                path = runner.write_record(record, Path(tmp))
                print("validated", path.name)
                records.append(record)
            result = compare(*records, allow=("execution.path",))
            print(f"compared cases={result.n_cases}")
    return 0


async def _run(args: argparse.Namespace) -> int:
    _guard(args)
    data = load_dataset(
        FIXTURES,
        args.dataset,
        task=args.task,
        split=args.split,
        langs=tuple(args.lang) if args.lang else None,
    )
    declared = {
        key: value
        for key, value in {
            "id": args.model,
            "revision": args.model_revision,
            "quantization": args.quantization,
            "tokenizer": args.tokenizer,
            "runtime": args.runtime,
            "hardware_class": args.hardware_class,
            "ram_gb": args.ram_gb,
        }.items()
        if value is not None
    }
    if args.adapter == "openai-compatible":
        from .adapters.openai_compatible import OpenAICompatibleAdapter

        adapter = OpenAICompatibleAdapter(args.base_url or "", args.model or "")
        limit = (
            args.max_calls
            if args.max_calls is not None
            else runner.planned_calls(data, args.task, args.repetitions, adapter)
        )
        record = await adapter.run(
            data,
            repetitions=args.repetitions,
            variant=args.variant,
            code_version="unknown",
            declared=declared,
            scorers={"domain": "1", "hygiene": "1"},
            max_calls=limit,
            note=args.note,
            keep_raw=args.keep_raw,
        )
    else:
        record = await _fake(
            data,
            args.task,
            args.variant,
            repetitions=args.repetitions,
            limit=args.max_calls,
            declared=declared,
            note=args.note,
            raw=args.keep_raw,
        )
    path = runner.write_record(record, args.out)
    print(f"errors={record['totals']['n_error']} record={path}")
    return 0


async def export_requests(dataset_id: str, task: str, split: str) -> int:
    """Record one request body per unit of the selected split under stand-in."""
    if task not in (c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW) or split not in ("dev", "heldout"):
        raise ValueError("invalid_request_export")
    data = load_dataset(FIXTURES, dataset_id, task=task, split=split)
    answer = '{"reply":"Synthetic export.","slots":{}}' if task == c.INTERVIEW else '{"items":[]}'
    from .adapters.app import AppAdapter
    from .adapters.openai_compatible import request_record

    split_fd = _open_export_split(dataset_id, split)
    try:
        for unit in data.units:
            name = f"{unit.case_id}.json"
            try:
                info = os.stat(name, dir_fd=split_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError:
                raise ValueError("unsafe_export_path") from None
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise ValueError("unsafe_export_path")
        payloads: list[tuple[str, dict[str, object]]] = []
        with AppAdapter(task, provider="stand-in", stand_in_answers=(answer,)) as adapter:
            for unit in data.units:
                before = len(adapter.requests)
                await adapter.run_unit(unit, 1)
                recorded = adapter.requests[before:]
                if len(recorded) != 1 or not isinstance(recorded[0].get("body"), dict):
                    raise runner.IsolationError("request_capture_failed")
                observed = adapter.observed
                values = {
                    key: observed[key]["value"]
                    for key in ("prompt_key", "prompt_version", "schema_version")
                }
                if not all(isinstance(value, str) and value for value in values.values()):
                    raise runner.IsolationError("request_metadata_missing")
                payload = request_record(
                    case_id=unit.case_id,
                    text_id=unit.text_id,
                    lang=unit.lang,
                    prompt_key=str(values["prompt_key"]),
                    prompt_fingerprint=str(values["prompt_version"]),
                    schema_fingerprint=str(values["schema_version"]),
                    body=recorded[0]["body"],
                )
                payloads.append((unit.case_id, payload))
        for case_id, payload in payloads:
            content = (
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                + "\n"
            )
            try:
                fd = os.open(
                    f"{case_id}.json",
                    os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
                    0o644,
                    dir_fd=split_fd,
                )
            except OSError:
                raise ValueError("unsafe_export_path") from None
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(content)
    finally:
        os.close(split_fd)
    print(f"requests={len(payloads)}")
    return len(payloads)


def _open_export_child(parent_fd: int, name: str, *, create: bool) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            raise ValueError("unsafe_export_path") from None
        try:
            os.mkdir(name, 0o755, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError:
            raise ValueError("unsafe_export_path") from None
        try:
            return os.open(name, flags, dir_fd=parent_fd)
        except OSError:
            raise ValueError("unsafe_export_path") from None
    except OSError:
        raise ValueError("unsafe_export_path") from None


def _open_export_split(dataset_id: str, split: str) -> int:
    if (
        not dataset_id
        or Path(dataset_id).name != dataset_id
        or dataset_id in (".", "..")
        or split not in ("dev", "heldout")
    ):
        raise ValueError("unsafe_export_path")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        base_fd = os.open(FIXTURES, flags)
    except OSError:
        raise ValueError("unsafe_export_path") from None
    try:
        dataset_fd = _open_export_child(base_fd, dataset_id, create=False)
        try:
            requests_fd = _open_export_child(dataset_fd, "requests", create=True)
            try:
                return _open_export_child(requests_fd, split, create=True)
            finally:
                os.close(requests_fd)
        finally:
            os.close(dataset_fd)
    finally:
        os.close(base_fd)


def _validate_command(record: Path) -> int:
    from .validate import validate_file

    result = validate_file(record, datasets_root=FIXTURES)
    print(result.verdict)
    if result.problems:
        print(", ".join(result.problems), file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        args = _arguments(argv)
        if args.command == "prove":
            return asyncio.run(prove_harness())
        if args.command == "validate":
            return _validate_command(args.record)
        if args.command == "export-requests":
            asyncio.run(export_requests(args.dataset, args.task, args.split))
            return 0
        return asyncio.run(_run(args))
    except runner.IsolationError:
        print("isolation_violation", file=sys.stderr)
        return 1
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    except ValueError, FileNotFoundError, PermissionError, NotADirectoryError, FileExistsError:
        print("refused", file=sys.stderr)
        return 2
    except Exception:
        print("harness_error", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
