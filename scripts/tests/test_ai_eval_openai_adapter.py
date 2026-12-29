"""Prove the portable adapter and the exported development requests offline."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
from copy import deepcopy
from typing import TYPE_CHECKING, Any, cast

import pytest

from scripts.ai_eval import __main__ as cli
from scripts.ai_eval import contract as c
from scripts.ai_eval import runner
from scripts.ai_eval.adapters import openai_compatible as portable_module
from scripts.ai_eval.adapters.openai_compatible import OpenAICompatibleAdapter
from scripts.ai_eval.dataset import load_dataset
from scripts.ai_eval.describe import compare
from scripts.ai_eval.validate import validate_file

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.ai_eval.contract import RunRecord
    from scripts.ai_eval.dataset import Dataset, Unit

pytestmark = pytest.mark.timeout(30)
FIXTURES = runner.repository_root() / "scripts/ai_eval/fixtures"
REQUESTS = FIXTURES / "knowledge-v1/requests/dev"
EMPTY = '{"items":[]}'
INTERVIEW_EMPTY = '{"reply":"What else should we know?","slots":{},"relations":[]}'

# The total-timeout tests below run a 1 s total deadline against trickling
# local servers. A 50 ms deadline raced the loaded coverage runner: the
# server's headers or first frame could be delayed by scheduling, so
# http_status or input_tokens became None before the deadline could abort
# an actually trickling stream. One second gives the first frame realistic
# headroom; the deadline stays well below both stream completions (~4 s
# for the paced heartbeat stream, ~1.6 s for the byte-trickled response
# headers at a 20 ms interval).
# The elapsed bound is a hang guard with margin above the 1 s deadline, not
# a precision check on the deadline — the refused/status/token asserts pin
# the outcome — and stays below the ~4 s heartbeat stream completion.
# The client-closed waits share the cause: the server thread observes
# the disconnect on its next trickle write (normally within ~80 ms),
# but under load that thread can be starved for seconds before it gets
# to write at all, as single-node runs of the header-trickle test
# showed well past a 1 s wait.
TOTAL_TIMEOUT_S = 1.0
TOTAL_TIMEOUT_ELAPSED_BOUND_S = 2.0
CLIENT_CLOSED_WAIT_S = 10.0


def dataset(task: str) -> Dataset:
    return load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev")


def export_path(case_id: str, root: Path = REQUESTS) -> Path:
    return root / f"{case_id}.json"


def load_export(case_id: str) -> dict[str, object]:
    return json.loads(export_path(case_id).read_text(encoding="utf-8"))


def canonical_sha256(value: object) -> str:
    content = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def reference_item(unit: Unit) -> dict[str, object]:
    reference = cast("dict[str, object]", unit.payload["reference"])
    entities = cast("list[dict[str, object]]", reference["entities"])
    entity = next(row for row in entities if row["required"])
    return {
        "name": entity["name"],
        "type": entity["type"],
        "description": None,
        "relations": [],
    }


def valid_record(tmp_path: Path, record: RunRecord) -> None:
    path = runner.write_record(record, tmp_path)
    assert validate_file(path, datasets_root=FIXTURES).problems == ()


async def run_adapter(
    adapter: OpenAICompatibleAdapter, data: Dataset, *, variant: str = "portable"
) -> RunRecord:
    return await adapter.run(
        data,
        repetitions=1,
        variant=variant,
        code_version="unknown",
        declared={},
        scorers={"domain": "1", "hygiene": "1"},
        max_calls=len(data.units),
    )


def test_a_run_needs_an_explicit_base_url_and_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for base_url, model in (
        ("", "synthetic-model"),
        ("http://127.0.0.1:9/v1", ""),
        ("http://127.0.0.1:9/v1", "   "),
    ):
        with pytest.raises(ValueError, match="missing_target"):
            OpenAICompatibleAdapter(base_url, model)
    for url in ("https://outside.invalid/v1", "http://localhost@outside.invalid/v1"):
        with pytest.raises(ValueError, match="invalid_target"):
            OpenAICompatibleAdapter(url, "synthetic-model")
    from app.kernel.testing.vendor import chat_vendor

    with chat_vendor() as vendor:
        for extra in (
            [],
            ["--base-url", vendor.base_url],
            ["--model", "synthetic-model"],
            ["--base-url", "https://outside.invalid/v1", "--model", "synthetic-model"],
        ):
            args = [
                "run",
                "--dataset",
                "knowledge-v1",
                "--task",
                c.EXTRACTION,
                "--split",
                "dev",
                "--adapter",
                "openai-compatible",
                "--variant",
                "portable",
                "--out",
                str(tmp_path),
                *extra,
            ]
            assert cli.main(args) == 2
        assert vendor.received == []
    captured = capsys.readouterr()
    assert vendor.base_url not in captured.out + captured.err


async def test_the_replayed_request_carries_roles_schema_and_streaming(
    tmp_path: Path,
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = dataset(c.EXTRACTION)
    unit = data.units[0]
    exported = load_export(unit.case_id)
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(vendor.received) == len(data.units) == 12
        assert {entry["path"] for entry in vendor.received} == {"/v1/chat/completions"}
        for index, entry in enumerate(vendor.received):
            sent = entry["body"]
            exported_unit = load_export(data.units[index].case_id)
            body = exported_unit["body"]
            assert isinstance(body, dict)
            assert sent == {**body, "model": "synthetic-model"}
            assert [m["role"] for m in sent["messages"]] == ["user"]
            assert all(isinstance(m["content"], str) and m["content"] for m in sent["messages"])
            assert sent["response_format"]["type"] == "json_schema"
            assert (
                sent["response_format"]["json_schema"]["schema"]
                == (body["response_format"]["json_schema"]["schema"])
            )
            assert sent["stream"] is True
            assert sent["stream_options"] == {"include_usage": True}
    sent = vendor.received[0]["body"]
    body = exported["body"]
    assert isinstance(body, dict)
    assert adapter.kind == "openai-compatible"
    assert adapter.form == "portable-raw"
    assert adapter.max_calls_per_unit == 1
    execution = record["execution"]
    assert execution["kind"] == "openai-compatible"
    assert execution["form"] == "portable-raw"
    assert execution["stream"] is True
    assert execution["repair_retry"] is False
    assert "portable_without_repair_or_retry" in record["limitations"]
    assert record["prompt"] == {
        "key": exported["prompt_key"],
        "fingerprint": exported["prompt_fingerprint"],
    }
    assert record["output_schema"] == {"fingerprint": exported["schema_fingerprint"]}
    assert record["model"]["id"] == "synthetic-model"
    assert record["model"]["origin"]["id"] == "observed"
    assert record["model"]["provider_kind"] == "openai-compatible"
    assert record["model"]["origin"]["provider_kind"] == "observed"
    assert record["settings"]["json_schema_mode"] == "json_schema"
    assert record["settings"]["origin"]["json_schema_mode"] == "observed"
    if "max_tokens" in body:
        assert record["settings"]["max_output_tokens"] == body["max_tokens"]
        assert record["settings"]["origin"]["max_output_tokens"] == "observed"
    if "temperature" in body:
        assert record["settings"]["temperature"] == body["temperature"]
        assert record["settings"]["origin"]["temperature"] == "observed"
    for key in ("postgres", "pgvector", "schema_revision", "lock_sha256"):
        assert record["environment"][key] is None
        assert record["environment"]["origin"][key] == "unknown"
    assert record["cases"][0]["prompt_version"] == exported["prompt_fingerprint"]
    assert record["cases"][0]["schema_version"] == exported["schema_fingerprint"]
    product = deepcopy(record)
    product["execution"].update(kind="app", form="product")
    with pytest.raises(ValueError, match="execution\\.form"):
        compare(record, product, allow=("execution.form", "execution.kind", "execution.path"))
    portable_submission(tmp_path, record)


async def test_a_streamed_answer_is_assembled_and_scored(tmp_path: Path) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = dataset(c.EXTRACTION)
    unit = data.units[0]
    answer = json.dumps({"items": [reference_item(unit)]}, ensure_ascii=False)
    with chat_vendor() as vendor:
        vendor.set_answer(answer)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(vendor.received) == len(data.units) == 12
    case = record["cases"][0]
    assert case["outcome"] == "ok"
    assert case["error_code"] is None
    assert case["attempts"] == 1
    assert case["calls_complete"] is True
    assert len(case["calls"]) == 1
    call = case["calls"][0]
    assert call["role"] == "primary"
    assert call["outcome"] == "ok"
    assert call["http_status"] == 200
    assert call["input_tokens"] == 12
    assert call["output_tokens"] == 7
    assert call["cost_usd"] is None
    assert call["error_code"] is None
    assert case["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    assert case["scores"]["json_valid"] == 1
    assert case["scores"]["precision"] == 1
    assert case["scores"]["answer_chars"] == len(answer)
    assert record["totals"]["input_tokens"] == 12 * 12
    assert record["totals"]["output_tokens"] == 7 * 12
    assert all(item["outcome"] == "ok" for item in record["cases"])
    valid_record(tmp_path, record)


async def test_an_interview_answer_without_a_proposal_is_an_abstention(
    tmp_path: Path,
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = dataset(c.INTERVIEW)
    with chat_vendor() as vendor:
        vendor.set_answer(INTERVIEW_EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
    assert len(record["cases"]) == 12
    assert all(case["outcome"] == "abstain" for case in record["cases"])
    assert all("no_proposal" in case["hints"] for case in record["cases"])
    assert all(case["scores"]["json_valid"] == 1 for case in record["cases"])
    assert all(case["scores"]["task_success"] == 0 for case in record["cases"])
    valid_record(tmp_path, record)


async def test_a_stream_without_usage_reports_unknown_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    original = vendor_module._chat_frames  # pyright: ignore[reportPrivateUsage]

    def without_usage(*, done_line: bool, answer: tuple[str, ...]) -> str:
        return "\n\n".join(
            part
            for part in original(done_line=done_line, answer=answer).split("\n\n")
            if not part.startswith('data: {"choices":[],"usage":')
        )

    monkeypatch.setattr(vendor_module, "_chat_frames", without_usage)
    data = dataset(c.EXTRACTION)
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
    assert len(record["cases"]) == 12
    assert all(case["outcome"] == "abstain" for case in record["cases"])
    assert all(case["calls_complete"] is True for case in record["cases"])
    assert all(
        call["outcome"] == "ok" and call["input_tokens"] is None and call["output_tokens"] is None
        for case in record["cases"]
        for call in case["calls"]
    )
    assert record["totals"]["input_tokens"] is None
    assert record["totals"]["output_tokens"] is None
    assert record["totals"]["unknown_token_cases"] == 12
    assert record["totals"]["cost_complete"] is False
    valid_record(tmp_path, record)


async def test_a_stream_without_a_finish_frame_is_ok_with_the_closed_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    original = vendor_module._chat_frames  # pyright: ignore[reportPrivateUsage]

    def without_finish(*, done_line: bool, answer: tuple[str, ...]) -> str:
        return "\n\n".join(
            part
            for part in original(done_line=done_line, answer=answer).split("\n\n")
            if '"finish_reason"' not in part
        )

    monkeypatch.setattr(vendor_module, "_chat_frames", without_finish)
    data = dataset(c.EXTRACTION)
    answer = json.dumps({"items": [reference_item(data.units[0])]}, ensure_ascii=False)
    with chat_vendor() as vendor:
        vendor.set_answer(answer)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(record["cases"]) == 12
        assert all(case["outcome"] == "ok" for case in record["cases"])
        assert all("incomplete_stream" in case["hints"] for case in record["cases"])
        assert all(case["scores"]["json_valid"] == 1 for case in record["cases"])
        valid_record(tmp_path, record)
        vendor.set_answer("This is not JSON.")
        second = await run_adapter(
            OpenAICompatibleAdapter(vendor.base_url, "synthetic-model"), data, variant="broken"
        )
        assert all(case["outcome"] == "error" for case in second["cases"])
        assert all(case["error_code"] == "invalid_json" for case in second["cases"])
        assert all("incomplete_stream" not in case["hints"] for case in second["cases"])
        assert all(case["scores"]["json_valid"] == 0 for case in second["cases"])
        valid_record(tmp_path, second)


@pytest.mark.parametrize(
    ("task", "answer"),
    [
        (c.EXTRACTION, '{"reply":"No items.","slots":{}}'),
        (c.CONSISTENCY, '{"items":"not an array"}'),
        (c.INTERVIEW, '{"items":[]}'),
    ],
)
async def test_valid_json_with_the_wrong_answer_shape_is_wrong_shape(
    task: str, answer: str, tmp_path: Path
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = dataset(task)
    with chat_vendor() as vendor:
        vendor.set_answer(answer)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(vendor.received) == 12
    assert len(record["cases"]) == 12
    assert all(case["outcome"] == "error" for case in record["cases"])
    assert all(case["error_code"] == "wrong_shape" for case in record["cases"])
    assert all(case["calls_complete"] is True for case in record["cases"])
    for case in record["cases"]:
        [call] = case["calls"]
        assert call["outcome"] == "error"
        assert call["error_code"] == "wrong-shape"
        assert case["scores"]["json_valid"] == 1
        assert case["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    portable_submission(tmp_path, record)


async def test_a_wrong_path_or_status_is_a_transport_error(tmp_path: Path) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = dataset(c.EXTRACTION)
    with chat_vendor() as vendor:
        adapter = OpenAICompatibleAdapter(vendor.base_url + "/wrong", "synthetic-model")
        record = await run_adapter(adapter, data, variant="wrong-path")
        assert len(record["cases"]) == 12
        assert all(case["outcome"] == "error" for case in record["cases"])
        assert all(case["error_code"] == "refused" for case in record["cases"])
        for case in record["cases"]:
            assert case["calls_complete"] is True
            [call] = case["calls"]
            assert call["outcome"] == "error"
            assert call["http_status"] == 404
            assert call["error_code"] == "refused"
        valid_record(tmp_path, record)

        vendor.refuse_requests(401)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data, variant="wrong-status")
        assert len(record["cases"]) == 12
        assert all(case["error_code"] == "refused" for case in record["cases"])
        for case in record["cases"]:
            assert case["calls_complete"] is True
            [call] = case["calls"]
            assert call["outcome"] == "error"
            assert call["http_status"] == 401
            assert call["error_code"] == "refused"
        valid_record(tmp_path, record)

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    adapter = OpenAICompatibleAdapter(f"http://127.0.0.1:{port}/v1", "synthetic-model")
    record = await run_adapter(adapter, data, variant="transport")
    assert len(record["cases"]) == 12
    assert all(case["outcome"] == "error" for case in record["cases"])
    assert all(case["error_code"] == "refused" for case in record["cases"])
    for case in record["cases"]:
        assert case["calls_complete"] is True
        [call] = case["calls"]
        assert call["http_status"] is None
        assert call["error_code"] == "refused"
    valid_record(tmp_path, record)


async def test_invalid_json_is_an_error_not_a_repaired_answer(tmp_path: Path) -> None:
    from app.kernel.testing.vendor import chat_vendor

    answer = 'Here is JSON:\n```json\n{"items": []}\n```'
    data = dataset(c.EXTRACTION)
    with chat_vendor() as vendor:
        vendor.set_answer(answer)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(vendor.received) == 12
    assert len(record["cases"]) == 12
    assert all(case["outcome"] == "error" for case in record["cases"])
    assert all(case["error_code"] == "invalid_json" for case in record["cases"])
    for case in record["cases"]:
        assert case["calls_complete"] is True
        assert len(case["calls"]) == 1
        assert case["calls"][0]["outcome"] == "error"
        assert case["calls"][0]["error_code"] == "invalid-json"
        assert case["scores"]["json_valid"] == 0
        assert case["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    assert record["totals"]["error_rate"] == 1
    portable_submission(tmp_path, record)


async def test_a_heartbeat_stream_cannot_outlive_the_total_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    first = (
        'data: {"choices":[{"index":0,"delta":{"content":"partial"}}],'
        '"usage":{"prompt_tokens":12,"completion_tokens":7}}\n\n'
    )
    frame = 'data: {"choices":[{"index":0,"delta":{}}]}\n\n'

    def frames(*, done_line: bool, answer: tuple[str, ...]) -> str:
        return first + frame * 200 + ("data: [DONE]\n\n" if done_line else "")

    monkeypatch.setattr(vendor_module, "_chat_frames", frames)
    from dataclasses import replace
    from time import monotonic

    data = replace(dataset(c.EXTRACTION), units=dataset(c.EXTRACTION).units[:1])
    with chat_vendor() as vendor:
        vendor.pace_chunks(0.02)
        adapter = OpenAICompatibleAdapter(
            vendor.base_url, "synthetic-model", timeout_s=TOTAL_TIMEOUT_S
        )
        started = monotonic()
        record = await run_adapter(adapter, data)
        elapsed = monotonic() - started
        assert elapsed < TOTAL_TIMEOUT_ELAPSED_BOUND_S
        assert vendor.client_closed.wait(CLIENT_CLOSED_WAIT_S)
    [case] = record["cases"]
    assert case["outcome"] == "error"
    assert case["error_code"] == "refused"
    assert len(case["calls"]) == 1
    assert case["calls"][0]["http_status"] == 200
    assert case["calls"][0]["error_code"] == "refused"
    assert case["calls"][0]["input_tokens"] == 12
    assert case["calls"][0]["output_tokens"] == 7
    assert case["answer_sha256"] == hashlib.sha256(b"partial").hexdigest()
    assert case["scores"]["json_valid"] == 0


async def test_a_stream_without_newlines_cannot_outlive_the_total_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace
    from time import monotonic

    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    def raw_chunks(handler: object, server: object) -> None:
        raw = cast("Any", handler)
        state = cast("Any", server)
        raw.send_response(200)
        raw.send_header("Content-Type", "text/event-stream")
        raw.send_header("Transfer-Encoding", "chunked")
        raw.end_headers()
        try:
            while not state.stop.is_set():
                raw._write_chunk(b"x" * 64)
                state.endless_chunks += 1
                if state.stop.wait(state.endless_interval):
                    break
            raw.close_connection = True
        except BrokenPipeError, ConnectionResetError, OSError:
            state.client_closed.set()

    monkeypatch.setattr(
        vendor_module._ChatHandler,  # pyright: ignore[reportPrivateUsage]
        "_stream_endlessly",
        raw_chunks,
    )
    original = dataset(c.EXTRACTION)
    data = replace(original, units=original.units[:1])
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        adapter = OpenAICompatibleAdapter(
            vendor.base_url, "synthetic-model", timeout_s=TOTAL_TIMEOUT_S
        )
        started = monotonic()
        record = await run_adapter(adapter, data)
        elapsed = monotonic() - started
        assert elapsed < TOTAL_TIMEOUT_ELAPSED_BOUND_S
        assert vendor.client_closed.wait(CLIENT_CLOSED_WAIT_S)
    [case] = record["cases"]
    assert case["outcome"] == "error"
    assert case["error_code"] == "refused"
    assert len(case["calls"]) == 1
    assert case["calls"][0]["http_status"] == 200
    assert case["calls"][0]["error_code"] == "refused"
    assert case["scores"]["json_valid"] is None


async def test_a_trickling_chunk_header_cannot_outlive_the_total_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace
    from time import monotonic

    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    def trickle(handler: object, server: object) -> None:
        raw = cast("Any", handler)
        state = cast("Any", server)
        raw.send_response(200)
        raw.send_header("Content-Type", "text/event-stream")
        raw.send_header("Transfer-Encoding", "chunked")
        raw.end_headers()
        try:
            while not state.stop.is_set():
                raw.wfile.write(b"1")
                raw.wfile.flush()
                state.endless_chunks += 1
                if state.stop.wait(state.endless_interval):
                    break
            raw.close_connection = True
        except BrokenPipeError, ConnectionResetError, OSError:
            state.client_closed.set()

    monkeypatch.setattr(
        vendor_module._ChatHandler,  # pyright: ignore[reportPrivateUsage]
        "_stream_endlessly",
        trickle,
    )
    original = dataset(c.EXTRACTION)
    data = replace(original, units=original.units[:1])
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        adapter = OpenAICompatibleAdapter(
            vendor.base_url, "synthetic-model", timeout_s=TOTAL_TIMEOUT_S
        )
        started = monotonic()
        record = await run_adapter(adapter, data)
        elapsed = monotonic() - started
        assert elapsed < TOTAL_TIMEOUT_ELAPSED_BOUND_S
        assert vendor.client_closed.wait(CLIENT_CLOSED_WAIT_S)
    [case] = record["cases"]
    assert case["outcome"] == "error"
    assert case["error_code"] == "refused"
    assert len(case["calls"]) == 1
    assert case["calls"][0]["http_status"] == 200
    assert case["calls"][0]["error_code"] == "refused"
    assert case["scores"]["json_valid"] is None


async def test_trickling_response_headers_cannot_outlive_the_total_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace
    from time import monotonic

    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    def trickle(handler: object, server: object) -> None:
        raw = cast("Any", handler)
        state = cast("Any", server)
        headers = (
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
        )
        try:
            for byte in headers:
                if state.stop.is_set():
                    break
                raw.wfile.write(bytes([byte]))
                raw.wfile.flush()
                if state.stop.wait(state.endless_interval):
                    break
            raw.close_connection = True
        except BrokenPipeError, ConnectionResetError, OSError:
            state.client_closed.set()

    monkeypatch.setattr(
        vendor_module._ChatHandler,  # pyright: ignore[reportPrivateUsage]
        "_stream_endlessly",
        trickle,
    )
    original = dataset(c.EXTRACTION)
    data = replace(original, units=original.units[:1])
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        adapter = OpenAICompatibleAdapter(
            vendor.base_url, "synthetic-model", timeout_s=TOTAL_TIMEOUT_S
        )
        started = monotonic()
        record = await run_adapter(adapter, data)
        elapsed = monotonic() - started
        assert elapsed < TOTAL_TIMEOUT_ELAPSED_BOUND_S
        assert vendor.client_closed.wait(CLIENT_CLOSED_WAIT_S)
    [case] = record["cases"]
    assert case["outcome"] == "error"
    assert case["error_code"] == "refused"
    assert len(case["calls"]) == 1
    assert case["calls"][0]["http_status"] is None
    assert case["calls"][0]["error_code"] == "refused"


async def test_a_deeply_nested_frame_keeps_the_call_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from app.kernel.testing import vendor as vendor_module
    from app.kernel.testing.vendor import chat_vendor

    nested = "[" * 50_000 + "0" + "]" * 50_000

    def frames(*, done_line: bool, answer: tuple[str, ...]) -> str:
        return (
            f"data: {nested}\n\n"
            'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":7}}\n\n'
            + ("data: [DONE]\n\n" if done_line else "")
        )

    monkeypatch.setattr(vendor_module, "_chat_frames", frames)
    original = dataset(c.EXTRACTION)
    data = replace(original, units=original.units[:1])
    with chat_vendor() as vendor:
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
    [case] = record["cases"]
    assert case["outcome"] == "error"
    assert case["error_code"] == "invalid_json"
    assert len(case["calls"]) == 1
    call = case["calls"][0]
    assert call["outcome"] == "error"
    assert call["http_status"] == 200
    assert call["input_tokens"] == 12
    assert call["output_tokens"] == 7
    assert case["scores"]["json_valid"] == 0


def _fixture_copy(tmp_path: Path, folder: str = "fixtures") -> Path:
    root = tmp_path / folder
    shutil.copytree(
        FIXTURES / "knowledge-v1",
        root / "knowledge-v1",
        ignore=shutil.ignore_patterns("requests"),
    )
    return root


@pytest.mark.parametrize("task", [c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW])
async def test_the_committed_requests_match_a_new_export(
    task: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_copy(tmp_path)
    monkeypatch.setattr(cli, "FIXTURES", root)
    written = await cli.export_requests("knowledge-v1", task, "dev")
    data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev")
    assert written == len(data.units) == 12
    fresh = root / "knowledge-v1/requests/dev"
    expected = {f"{unit.case_id}.json" for unit in data.units}
    assert {path.name for path in fresh.iterdir()} == expected
    for unit in data.units:
        generated = (fresh / f"{unit.case_id}.json").read_bytes()
        committed_path = export_path(unit.case_id)
        assert committed_path.is_file()
        assert generated == committed_path.read_bytes()
        payload = json.loads(generated)
        assert set(payload) == {
            "case_id",
            "text_id",
            "lang",
            "prompt_key",
            "prompt_fingerprint",
            "schema_fingerprint",
            "body",
            "sha256",
        }
        assert payload["case_id"] == unit.case_id
        assert payload["text_id"] == unit.text_id
        assert payload["lang"] == unit.lang
        assert payload["prompt_key"] == task
        assert payload["sha256"] == canonical_sha256(payload["body"])


def test_the_development_export_contains_no_heldout_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_copy(tmp_path)
    monkeypatch.setattr(cli, "FIXTURES", root)
    dev = load_dataset(FIXTURES, "knowledge-v1", task=c.EXTRACTION, split="dev")
    heldout = load_dataset(FIXTURES, "knowledge-v1", task=c.EXTRACTION, split="heldout")
    assert not {u.case_id for u in dev.units} & {u.case_id for u in heldout.units}
    assert asyncio.run(cli.export_requests("knowledge-v1", c.EXTRACTION, "dev")) == len(dev.units)
    fresh = root / "knowledge-v1/requests/dev"
    assert {path.name for path in fresh.iterdir()} == {f"{u.case_id}.json" for u in dev.units}
    assert not any((fresh / f"{u.case_id}.json").exists() for u in heldout.units)
    assert not (root / "knowledge-v1/requests/heldout").exists()
    for task in (c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW):
        for unit in load_dataset(FIXTURES, "knowledge-v1", task=task, split="heldout").units:
            assert not export_path(unit.case_id).exists()
    assert (
        cli.main(
            [
                "export-requests",
                "--dataset",
                "knowledge-v1",
                "--task",
                c.EXTRACTION,
                "--split",
                "all",
            ]
        )
        == 2
    )


async def test_request_preparation_is_scoped_to_the_dataset_and_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    root = _fixture_copy(tmp_path)
    dev = root / "knowledge-v1/requests/dev"
    dev.mkdir(parents=True)
    shutil.copytree(FIXTURES / "knowledge-v1/requests/dev", dev, dirs_exist_ok=True)
    poisoned = root / "knowledge-v1/requests/heldout"
    poisoned.mkdir(parents=True)
    (poisoned / "ext-01-de.json").write_text("{not json", encoding="utf-8")
    foreign = root / "other/requests/dev"
    foreign.mkdir(parents=True)
    (foreign / "ext-01-de.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(portable_module, "FIXTURES", root)
    data = load_dataset(root, "knowledge-v1", task=c.EXTRACTION, split="dev")
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await run_adapter(adapter, data)
        assert len(vendor.received) == len(data.units) == 12
    assert len(record["cases"]) == 12
    assert adapter.conditions().prompt["key"] == c.EXTRACTION
    valid_record(tmp_path, record)
    with pytest.raises(ValueError, match="invalid_request"):
        adapter.prepare(c.EXTRACTION, dataset_id="knowledge-v1", split="heldout")


async def test_export_refuses_symlinks_below_the_dataset_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for position in ("requests", "target"):
        root = _fixture_copy(tmp_path, position)
        outside = tmp_path / position / "outside"
        outside.mkdir(parents=True)
        if position == "requests":
            (root / "knowledge-v1/requests").symlink_to(outside, target_is_directory=True)
        else:
            dev = root / "knowledge-v1/requests/dev"
            dev.mkdir(parents=True)
            (dev / "ext-01-de.json").symlink_to(outside / "target.json")
        monkeypatch.setattr(cli, "FIXTURES", root)
        with pytest.raises(ValueError, match="unsafe_export_path"):
            await cli.export_requests("knowledge-v1", c.EXTRACTION, "dev")
        assert list(outside.iterdir()) == []


def test_only_an_explicit_heldout_export_writes_heldout_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_copy(tmp_path)
    monkeypatch.setattr(cli, "FIXTURES", root)
    heldout = load_dataset(FIXTURES, "knowledge-v1", task=c.EXTRACTION, split="heldout")
    assert asyncio.run(cli.export_requests("knowledge-v1", c.EXTRACTION, "heldout")) == len(
        heldout.units
    )
    assert {p.name for p in (root / "knowledge-v1/requests/heldout").iterdir()} == {
        f"{u.case_id}.json" for u in heldout.units
    }
    assert not (root / "knowledge-v1/requests/dev").exists()


ISOLATED_PROBE = """
import importlib.util
import runpy
import sys

root = sys.argv[1]
sys.path.insert(0, root)
assert importlib.util.find_spec("app") is None
sys.argv = ["scripts.ai_eval", *sys.argv[2:]]
try:
    runpy.run_module("scripts.ai_eval", run_name="__main__")
except SystemExit as exc:
    raise SystemExit(exc.code)
"""


def isolated(copy: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    env = {
        key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "VIRTUAL_ENV")
    }
    return subprocess.run(  # noqa: S603 - fixed synthetic stress probe
        [sys.executable, "-I", "-c", ISOLATED_PROBE, str(copy), *arguments],
        cwd=copy,
        env=env,
        text=True,
        capture_output=True,
        timeout=25,
        check=False,
    )


def test_the_core_runs_without_the_app_in_isolated_mode(tmp_path: Path) -> None:
    from app.kernel.testing.vendor import chat_vendor

    copy = tmp_path / "portable"
    package = copy / "scripts" / "ai_eval"
    shutil.copytree(
        runner.repository_root() / "scripts" / "ai_eval",
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (copy / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    assert not copy.resolve().is_relative_to(runner.repository_root().resolve())
    out = tmp_path / "records"
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        result = isolated(
            copy,
            "run",
            "--dataset",
            "knowledge-v1",
            "--task",
            c.EXTRACTION,
            "--split",
            "dev",
            "--adapter",
            "openai-compatible",
            "--variant",
            "portable",
            "--base-url",
            vendor.base_url,
            "--model",
            "synthetic-model",
            "--out",
            str(out),
        )
        assert result.returncode == 0, result.stderr
        [record_path] = list(out.glob("*.json"))
        validated = isolated(copy, "validate", str(record_path))
        assert validated.returncode == 0, validated.stderr
        assert validated.stdout.strip() == "consistent"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["execution"]["form"] == "portable-raw"
    assert len(record["cases"]) == 12
    assert all(case["calls_complete"] for case in record["cases"])
    assert importlib.util.find_spec("app") is not None


@pytest.mark.parametrize("split", ["dev", "all"])
async def test_replay_preflights_all_requests_before_contacting_the_stand_in(
    split: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = load_dataset(FIXTURES, "knowledge-v1", task=c.EXTRACTION, split=split)
    if split == "dev":
        # The complete prefix must not be sent even when only the last file is missing.
        copied = tmp_path / "knowledge-v1" / "requests" / "dev"
        shutil.copytree(REQUESTS, copied)
        export_path(data.units[-1].case_id, copied).unlink()
        monkeypatch.setattr(portable_module, "FIXTURES", tmp_path)
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        with pytest.raises(ValueError, match="request_mismatch"):
            await run_adapter(adapter, data)
        assert vendor.received == []


async def test_replay_sends_each_repetition_once() -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = load_dataset(FIXTURES, "knowledge-v1", task=c.EXTRACTION, split="dev", langs=("en",))
    with chat_vendor() as vendor:
        vendor.set_answer(EMPTY)
        adapter = OpenAICompatibleAdapter(vendor.base_url, "synthetic-model")
        record = await adapter.run(
            data,
            repetitions=2,
            variant="portable",
            code_version="unknown",
            declared={},
            scorers={"domain": "1"},
            max_calls=2 * len(data.units),
        )
        expected = [load_export(u.case_id)["body"] for u in data.units for _ in range(2)]
        assert [request["body"] for request in vendor.received] == [
            cast("dict[str, object]", body) | {"model": "synthetic-model"} for body in expected
        ]
    assert record["totals"]["n_error"] == 0
    assert all(case["calls_complete"] and len(case["calls"]) == 1 for case in record["cases"])


async def test_replay_with_located_quotes_and_null_detail() -> None:
    from app.kernel.testing.vendor import chat_vendor

    data = load_dataset(FIXTURES, "knowledge-v1", task=c.CONSISTENCY, split="dev", langs=("en",))
    with chat_vendor() as vendor:
        vendor.set_answer(
            json.dumps(
                {
                    "items": [
                        {
                            "summary": "Conflicting accounts",
                            "detail": None,
                            "quotes": [
                                {"quote": "Fenja was exactly twelve years old."},
                                {"quote": "Fenja was fourteen years old."},
                            ],
                        }
                    ]
                }
            )
        )
        record = await run_adapter(
            OpenAICompatibleAdapter(vendor.base_url, "synthetic-model"), data
        )
    case = next(case for case in record["cases"] if case["case_id"] == "con-01-en")
    assert case["outcome"] == "ok"
    assert case["scores"]["quote_pairs_without_claim"] == 1


def test_localhost_resolving_outside_loopback_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(*args: object, **kwargs: object) -> list[object]:
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("192.0.2.1", 8765))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ValueError, match="invalid_target"):
        OpenAICompatibleAdapter("http://localhost:8765/v1", "synthetic-model")


def test_portable_cli_refuses_key_env_before_contact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.kernel.testing.vendor import chat_vendor

    with chat_vendor() as vendor:
        assert (
            cli.main(
                [
                    "run",
                    "--adapter",
                    "openai-compatible",
                    "--api-key-env",
                    "SYNTHETIC_KEY",
                    "--dataset",
                    "knowledge-v1",
                    "--task",
                    c.EXTRACTION,
                    "--split",
                    "dev",
                    "--variant",
                    "portable",
                    "--base-url",
                    vendor.base_url,
                    "--model",
                    "synthetic-model",
                    "--out",
                    str(tmp_path),
                ]
            )
            == 2
        )
        assert vendor.received == []
    assert "unsupported_key_option" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def portable_submission(tmp_path: Path, record: RunRecord) -> None:
    from scripts.ai_eval.export import export
    from scripts.ai_eval.report import build_report

    local = runner.write_record(record, tmp_path)
    submissions = tmp_path / "submissions"
    projection = export(local, datasets_root=FIXTURES, out_dir=submissions)
    assert validate_file(projection, datasets_root=FIXTURES, channel="submissions").problems == ()
    report = build_report(tmp_path / "published", submissions, [], datasets_root=FIXTURES)
    assert f"`{projection.name}` | submissions |" in report
    assert "portable-raw" in report
