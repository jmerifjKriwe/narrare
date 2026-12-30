"""Advisory AI evaluation commands."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import socket
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, NoReturn, cast
from unittest.mock import patch

from . import contract as c
from . import runner
from .dataset import load_dataset
from .describe import check_comparable, compare
from .export import ExportWriteError, export
from .report import (
    REPORTS,
    build_local_report,
    build_report,
    changed_paths,
    comparison_json,
    comparison_table,
    dependency_changes,
    load_curated,
    write_report,
)
from .target import checked_target
from .validate import InvalidRecordError, check_run_metadata, read_checked, validate, validate_file

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from .dataset import Dataset

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RUNS = REPORTS / "runs"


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
    validate.add_argument(
        "--channel", choices=("local", "published", "submissions"), default="local"
    )
    projection = commands.add_parser("export", allow_abbrev=False)
    projection.add_argument("record", type=Path)
    projection.add_argument("--out", type=Path, default=REPORTS / "published")
    projection.add_argument("--publish-model")
    projection.add_argument("--publish-fact", nargs=2, action="append", default=[])
    comparison = commands.add_parser("compare", allow_abbrev=False)
    comparison.add_argument("a", type=Path)
    comparison.add_argument("b", type=Path)
    comparison.add_argument("--allow", nargs="+", action="extend", default=[])
    comparison.add_argument("--out", type=Path)
    report = commands.add_parser("report", allow_abbrev=False)
    report.add_argument("--root", type=Path, default=REPORTS)
    report.add_argument("--local", action="store_true")
    dashboard = commands.add_parser("dashboard", allow_abbrev=False)
    dashboard.add_argument("--root", type=Path, default=REPORTS)
    dashboard.add_argument("--repo")
    dashboard.add_argument("--port", type=int, default=8765)
    dashboard.add_argument("--offline", action="store_true")
    human = commands.add_parser("human", allow_abbrev=False)
    review = human.add_subparsers(dest="review", required=True)
    rewrite = review.add_parser("prepare-rewrite", allow_abbrev=False)
    for side in ("a", "b"):
        rewrite.add_argument(f"run_{side}", type=Path, help="Local rewrite run record.")
        rewrite.add_argument(f"raw_dir_{side}", type=Path, help="Root supplied to run --keep-raw.")
    rewrite.add_argument("--raters", type=int, default=1)
    knowledge = review.add_parser("prepare-knowledge", allow_abbrev=False)
    knowledge.add_argument("run", type=Path, help="Local knowledge run record.")
    knowledge.add_argument("raw_dir", type=Path, help="Root supplied to run --keep-raw.")
    knowledge.add_argument("--n", type=int, required=True)
    tally = review.add_parser("tally", allow_abbrev=False)
    tally.add_argument("dir", type=Path)
    for subcommand in (rewrite, knowledge, tally):
        subcommand.add_argument("--out", type=Path, required=True)
    for subcommand in (rewrite, knowledge):
        subcommand.add_argument("--seed", type=int, required=True)
        subcommand.description = "Prepare a sheet in an existing private mode-0700 directory."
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
    if args.repetitions < 1 or (args.max_calls is not None and args.max_calls < 0):
        raise ValueError("invalid_plan")
    if (args.adapter == "openai-compatible" or args.provider == "environment") and (
        not args.base_url or not args.model
    ):
        raise ValueError("missing_target")
    if args.adapter == "openai-compatible" and args.api_key_env is not None:
        raise InvalidRecordError("unsupported_key_option")
    if args.base_url is not None:
        checked_target(args.base_url, args.model or args.adapter)
    if args.adapter == "app":
        if args.provider not in ("fake", "stand-in", "environment") or (
            args.task == c.REWRITE and args.max_calls is None
        ):
            raise ValueError("invalid_app_plan")
    elif args.adapter not in ("fake", "openai-compatible") or args.provider is not None:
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
    code_version: str,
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
            "code_version": code_version,
            "stream": False,
            "repair_retry": False,
        },
        declared={
            "python": platform.python_version(),
            **(declared or {}),
        },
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

    # Another test in the same worker may have imported the product app before
    # this proof starts; only new or replaced app modules count as a breach.
    preloaded_app = {
        name: module
        for name, module in tuple(sys.modules.items())
        if name == "app" or name.startswith("app.")
    }

    def check() -> None:
        # Even an adapter that caught the socket exception must fail the proof.
        # Only app modules loaded (or replaced) during the proof count; an import
        # another test made before entering it is not this proof's work.
        if attempted or any(
            (name == "app" or name.startswith("app.")) and preloaded_app.get(name) is not module
            for name, module in tuple(sys.modules.items())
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
    """Prove the local and public contracts on development data only."""
    with _offline_proof() as check, TemporaryDirectory() as tmp:
        root = Path(tmp)
        published = root / "published"
        count = 0
        code_version = runner.code_version()
        for task in (c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW):
            data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev")
            records: list[c.RunRecord] = []
            for behaviour in ("empty", "broken"):
                record = await _fake(data, task, behaviour, code_version=code_version)
                check()
                path = runner.write_record(record, root / "runs")
                if validate_file(path, datasets_root=FIXTURES).problems:
                    raise ValueError("invalid_harness_record")
                projection = export(path, datasets_root=FIXTURES, out_dir=published)
                if validate_file(projection, datasets_root=FIXTURES, channel="published").problems:
                    raise ValueError("invalid_harness_projection")
                print("validated", path.name)
                records.append(record)
                count += 1
            result = compare(*records, allow=("execution.path",))
            print(f"compared cases={result.n_cases}")
        markdown = build_report(published, root / "submissions", [], datasets_root=FIXTURES)
        if markdown.count("| published |") != count:
            raise ValueError("invalid_harness_report")
        write_report(markdown, root / "RESULTS.md")
        print(f"reported proofs={count}")
    return 0


async def _run(args: argparse.Namespace) -> int:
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
    check_run_metadata(args.note, declared)
    _guard(args)
    code_version = runner.code_version()
    data = load_dataset(
        FIXTURES,
        args.dataset,
        task=args.task,
        split=args.split,
        langs=tuple(args.lang) if args.lang else None,
    )
    runner.check_case_limit(data, args.task, args.repetitions)
    if args.adapter == "app":
        from .adapters.app import AppAdapter

        with AppAdapter(
            args.task,
            provider=args.provider,
            base_url=args.base_url,
            model=args.model,
            api_key_env=args.api_key_env,
        ) as adapter:
            record = await adapter.run(
                data,
                repetitions=args.repetitions,
                variant=args.variant,
                code_version=code_version,
                declared=declared,
                scorers={"domain": "1", "hygiene": "1"},
                max_calls=args.max_calls,
                note=args.note,
                keep_raw=args.keep_raw,
            )
    elif args.adapter == "openai-compatible":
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
            code_version=code_version,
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
            code_version=code_version,
        )
    checked = validate(record, datasets_root=FIXTURES)
    if checked.problems:
        raise InvalidRecordError(", ".join(checked.problems))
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


def _validate_command(record: Path, channel: str) -> int:
    result = validate_file(record, datasets_root=FIXTURES, channel=channel)
    print(result.verdict)
    if result.problems:
        print(", ".join(result.problems), file=sys.stderr)
        return 2
    return 0


def _comparison_command(a: Path, b: Path, allow: tuple[str, ...], out: Path | None) -> int:
    checked_a, raw_a = read_checked(a, datasets_root=FIXTURES, channel="local")
    checked_b, raw_b = read_checked(b, datasets_root=FIXTURES, channel="local")
    if checked_a.problems or checked_b.problems:
        for side, checked in (("A", checked_a), ("B", checked_b)):
            if checked.problems:
                print(f"{side}: {', '.join(checked.problems)}", file=sys.stderr)
        return 2
    left, right = cast("c.RunRecord", raw_a), cast("c.RunRecord", raw_b)
    differences = check_comparable(left, right, allow=())
    permitted = set(c.LEAF_PATHS).intersection(allow)
    allowed = tuple(path for path in differences if path in permitted)
    problems = [path for path in differences if path not in permitted]
    if set(allow) - permitted:
        problems.append("invalid_allowance")
    if problems:
        safe = dict.fromkeys(
            "scorers.<field>" if problem.startswith("scorers.") else problem for problem in problems
        )
        print(f"refused: {', '.join(safe)}", file=sys.stderr)
        if allowed:
            print(f"Allowed differences: {', '.join(allowed)}", file=sys.stderr)
        return 2
    result = compare(left, right, allow=allow)
    uncontrolled: dict[str, object] = {}
    if {"execution.code_version", "environment.lock_sha256"}.intersection(allow):
        code_a, code_b = left["execution"]["code_version"], right["execution"]["code_version"]
        try:
            uncontrolled.update(changed_paths(code_a, code_b))
            uncontrolled["dependency_changes"] = dependency_changes(code_a, code_b)
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
    if out is not None:
        if out.resolve() in (a.resolve(), b.resolve()):
            raise ValueError("unsafe_output")
        write_report(comparison_json(result, allow=allowed, uncontrolled=uncontrolled), out)
    if allowed:
        print(f"Allowed differences: {', '.join(allowed)}")
    if uncontrolled:
        print("Uncontrolled changes (between recorded Git commits):")
        print(json.dumps(uncontrolled, sort_keys=True))
    print(
        comparison_table(
            result,
            consistency=left["task"] == c.CONSISTENCY,
            calls_incomplete=any(
                not case["calls_complete"] for record in (left, right) for case in record["cases"]
            ),
        )
    )
    return 0


def _report_command(root: Path, local: bool) -> int:
    manifest = root / "curated.json"
    curated = (
        load_curated(manifest, datasets_root=FIXTURES)
        if manifest.exists() or manifest.is_symlink()
        else []
    )
    published, submissions = root / "published", root / "submissions"
    if local:
        print(
            build_local_report(
                root / "runs", published, submissions, curated, datasets_root=FIXTURES
            ),
            end="",
        )
    else:
        markdown = build_report(published, submissions, curated, datasets_root=FIXTURES)
        write_report(markdown, root / "RESULTS.md")
    return 0


def _human_command(args: argparse.Namespace) -> int:
    from . import human

    try:
        if args.review == "prepare-rewrite":
            path = human.prepare_rewrite(
                args.run_a,
                args.raw_dir_a,
                args.run_b,
                args.raw_dir_b,
                raters=args.raters,
                seed=args.seed,
                out_dir=args.out,
            )
        elif args.review == "prepare-knowledge":
            path = human.prepare_knowledge(
                args.run,
                args.raw_dir,
                n=args.n,
                seed=args.seed,
                out_dir=args.out,
            )
        else:
            result = human.tally(args.dir)
            path = args.out
            with path.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
    except human.HumanError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(f"review={path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        args = _arguments(argv)
        if args.command == "prove":
            return asyncio.run(prove_harness())
        if args.command == "validate":
            return _validate_command(args.record, args.channel)
        if args.command == "export":
            facts = dict(args.publish_fact)
            if len(facts) != len(args.publish_fact):
                raise ValueError("duplicate_publish_fact")
            export(
                args.record,
                datasets_root=FIXTURES,
                out_dir=args.out,
                publish_model=args.publish_model,
                publish_facts=facts,
            )
            return 0
        if args.command == "compare":
            return _comparison_command(args.a, args.b, tuple(args.allow), args.out)
        if args.command == "report":
            return _report_command(args.root, args.local)
        if args.command == "dashboard":
            if not 0 <= args.port <= 65535:
                raise ValueError("invalid_arguments")
            from . import dashboard as dashboard_module

            return dashboard_module.run_dashboard(
                args.root, repository=args.repo, port=args.port, offline=args.offline
            )
        if args.command == "human":
            return _human_command(args)
        if args.command == "export-requests":
            asyncio.run(export_requests(args.dataset, args.task, args.split))
            return 0
        return asyncio.run(_run(args))
    except runner.IsolationError:
        print("isolation_violation", file=sys.stderr)
        return 1
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    except InvalidRecordError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ExportWriteError:
        print("export_write_failed", file=sys.stderr)
        return ExportWriteError.exit_code
    except ValueError, FileNotFoundError, PermissionError, NotADirectoryError, FileExistsError:
        print("refused", file=sys.stderr)
        return 2
    except Exception:
        print("harness_error", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
