"""Replay exported product requests against a loopback OpenAI-compatible endpoint."""

from __future__ import annotations

import hashlib
import json
import math
import platform
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, TypeGuard, cast
from urllib.parse import urlsplit

import httpx

from .. import contract as c
from .base import Conditions, UnitOutput

if TYPE_CHECKING:
    from ..dataset import Dataset, Unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
KNOWLEDGE = (c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW)
REQUEST_FIELDS: frozenset[str] = frozenset(
    (
        "case_id",
        "text_id",
        "lang",
        "prompt_key",
        "prompt_fingerprint",
        "schema_fingerprint",
        "body",
        "sha256",
    )
)


def _number(value: object) -> TypeGuard[int | float]:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _checked_target(base_url: object, model: object) -> tuple[str, str]:
    if not isinstance(base_url, str) or not isinstance(model, str):
        raise ValueError("missing_target")
    if not base_url.strip() or not model.strip():
        raise ValueError("missing_target")
    try:
        parts = urlsplit(base_url)
        if (
            parts.scheme not in ("http", "https")
            or parts.hostname not in LOOPBACK
            or parts.username is not None
            or parts.port == 0
            or "\\" in base_url
            or "?" in base_url
            or "#" in base_url
            or any(ord(char) <= 32 or ord(char) == 127 for char in base_url)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("invalid_target") from None
    return base_url.rstrip("/"), model


def _checked_body(body: object) -> dict[str, object]:
    if not isinstance(body, dict):
        raise ValueError("invalid_request")
    data = cast("dict[str, object]", body)
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ValueError("invalid_request")
    for message in cast("list[object]", messages):
        if not isinstance(message, dict):
            raise ValueError("invalid_request")
        message_data = cast("dict[str, object]", message)
        if not isinstance(message_data.get("role"), str) or not isinstance(
            message_data.get("content"), str
        ):
            raise ValueError("invalid_request")
    if data.get("stream") is not True or not isinstance(data.get("stream_options"), dict):
        raise ValueError("invalid_request")
    if "model" in data and not isinstance(data["model"], str):
        raise ValueError("invalid_request")
    response_format = data.get("response_format")
    if response_format is not None:
        if not isinstance(response_format, dict):
            raise ValueError("invalid_request")
        format_data = cast("dict[str, object]", response_format)
        if format_data.get("type") != "json_schema":
            raise ValueError("invalid_request")
        json_schema = format_data.get("json_schema")
        if not isinstance(json_schema, dict):
            raise ValueError("invalid_request")
        if not isinstance(cast("dict[str, object]", json_schema).get("schema"), dict):
            raise ValueError("invalid_request")
    return data


def _checked_request(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("invalid_request")
    data = cast("dict[str, object]", value)
    if set(data) != set(REQUEST_FIELDS):
        raise ValueError("invalid_request")
    for key in (
        "case_id",
        "text_id",
        "lang",
        "prompt_key",
        "prompt_fingerprint",
        "schema_fingerprint",
        "sha256",
    ):
        if not isinstance(data[key], str) or not data[key]:
            raise ValueError("invalid_request")
    body = _checked_body(data["body"])
    digest = hashlib.sha256(c.canonical_json(body)).hexdigest()
    if data["sha256"] != digest:
        raise ValueError("invalid_request")
    return data


def request_record(
    *,
    case_id: str,
    text_id: str,
    lang: str,
    prompt_key: str,
    prompt_fingerprint: str,
    schema_fingerprint: str,
    body: dict[str, object],
) -> dict[str, object]:
    """Build one deterministic exported request with the digest of its body."""
    checked = _checked_body(body)
    record: dict[str, object] = {
        "case_id": case_id,
        "text_id": text_id,
        "lang": lang,
        "prompt_key": prompt_key,
        "prompt_fingerprint": prompt_fingerprint,
        "schema_fingerprint": schema_fingerprint,
        "body": checked,
        "sha256": hashlib.sha256(c.canonical_json(checked)).hexdigest(),
    }
    return _checked_request(record)


def _safe_segment(value: str) -> bool:
    return bool(value) and Path(value).name == value and value not in (".", "..")


def _request_directories(dataset_id: str, split: str) -> list[Path]:
    if not _safe_segment(dataset_id) or split not in ("dev", "heldout", "all"):
        raise ValueError("invalid_request_scope")
    dataset = FIXTURES / dataset_id
    requests = dataset / "requests"
    for path in (dataset, requests):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("unsafe_request")
    names = ("dev", "heldout") if split == "all" else (split,)
    directories: list[Path] = []
    for name in names:
        directory = requests / name
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError("unsafe_request")
        if directory.is_dir():
            directories.append(directory)
    return directories


def _scoped_requests(dataset_id: str, split: str, task: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for directory in _request_directories(dataset_id, split):
        for path in sorted(directory.glob("*.json")):
            if path.is_symlink() or not path.is_file():
                raise ValueError("unsafe_request")
            try:
                raw: object = json.loads(path.read_text(encoding="utf-8"))
            except OSError, ValueError, RecursionError:
                raise ValueError("invalid_request") from None
            if not isinstance(raw, dict):
                raise ValueError("invalid_request")
            raw_data = cast("dict[str, object]", raw)
            if raw_data.get("prompt_key") != task:
                continue
            found.append(_checked_request(raw_data))
    if not found:
        raise ValueError("missing_requests")
    return found


def _settings_from_body(body: dict[str, object]) -> tuple[dict[str, object], dict[str, str]]:
    temperature = body.get("temperature")
    max_tokens = body.get("max_tokens")
    seed = body.get("seed")
    response_format = body.get("response_format")
    schema_mode = "none"
    if isinstance(response_format, dict) and (
        cast("dict[str, object]", response_format).get("type") == "json_schema"
    ):
        schema_mode = "json_schema"
    values: dict[str, object] = {
        "temperature": float(temperature) if _number(temperature) else None,
        "max_output_tokens": (max_tokens if type(max_tokens) is int and max_tokens >= 0 else None),
        "seed": float(seed) if _number(seed) else None,
        "json_schema_mode": schema_mode,
    }
    origin = {
        "temperature": "observed" if values["temperature"] is not None else "unknown",
        "max_output_tokens": ("observed" if values["max_output_tokens"] is not None else "unknown"),
        "seed": "observed" if values["seed"] is not None else "unknown",
        "json_schema_mode": "observed",
    }
    return values, origin


def _conditions_from(payloads: list[dict[str, object]], model: str) -> Conditions:
    first = payloads[0]
    prompt_key = cast("str", first["prompt_key"])
    prompt_fingerprint = cast("str", first["prompt_fingerprint"])
    schema_fingerprint = cast("str", first["schema_fingerprint"])
    settings, settings_origin = _settings_from_body(cast("dict[str, object]", first["body"]))
    for payload in payloads[1:]:
        if (
            payload["prompt_key"] != prompt_key
            or payload["prompt_fingerprint"] != prompt_fingerprint
            or payload["schema_fingerprint"] != schema_fingerprint
        ):
            raise ValueError("mixed_request_metadata")
        other, _ = _settings_from_body(cast("dict[str, object]", payload["body"]))
        if other != settings:
            raise ValueError("mixed_request_settings")
    return Conditions(
        {"key": prompt_key, "fingerprint": prompt_fingerprint},
        {"fingerprint": schema_fingerprint},
        {
            "provider_kind": "openai-compatible",
            "id": model,
            "revision": None,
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
        cast("Any", {**settings, "origin": settings_origin}),
        {
            "python": platform.python_version(),
            "postgres": None,
            "pgvector": None,
            "schema_revision": None,
            "lock_sha256": None,
            "hardware_class": "unknown",
            "ram_gb": None,
            "origin": {
                "python": "observed",
                "postgres": "unknown",
                "pgvector": "unknown",
                "schema_revision": "unknown",
                "lock_sha256": "unknown",
                "hardware_class": "unknown",
                "ram_gb": "unknown",
            },
        },
    )


def _token(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _extraction_prediction(task: str, data: object) -> tuple[dict[str, object], bool] | None:
    if not isinstance(data, dict):
        return None
    document = cast("dict[str, object]", data)
    raw_items = document.get("items")
    if not isinstance(raw_items, list):
        return None
    items: list[dict[str, object]] = []
    for entry in cast("list[object]", raw_items):
        if not isinstance(entry, dict):
            return None
        entry_data = cast("dict[str, object]", entry)
        if task == c.EXTRACTION:
            name = entry_data.get("name")
            type_ = entry_data.get("type")
            description = entry_data.get("description")
            relations = entry_data.get("relations", [])
            if (
                not isinstance(name, str)
                or not isinstance(type_, str)
                or (description is not None and not isinstance(description, str))
                or not isinstance(relations, list)
            ):
                return None
            links: list[dict[str, object]] = []
            for link in cast("list[object]", relations):
                if not isinstance(link, dict):
                    return None
                link_data = cast("dict[str, object]", link)
                if not isinstance(link_data.get("target"), str) or not isinstance(
                    link_data.get("type"), str
                ):
                    return None
                links.append({"target": link_data["target"], "type": link_data["type"]})
            items.append(
                {
                    "name": name,
                    "type": type_,
                    "description": description,
                    "relations": links,
                }
            )
            continue
        summary = entry_data.get("summary")
        detail = entry_data.get("detail")
        quotes = entry_data.get("quotes", [])
        if (
            not isinstance(summary, str)
            or (detail is not None and not isinstance(detail, str))
            or not isinstance(quotes, list)
        ):
            return None
        readings: list[dict[str, object]] = []
        for quote in cast("list[object]", quotes):
            if not isinstance(quote, dict):
                return None
            quote_data = cast("dict[str, object]", quote)
            if not isinstance(quote_data.get("quote"), str):
                return None
            readings.append({"quote": quote_data["quote"]})
        items.append({"summary": summary, "detail": detail, "quotes": readings})
    return {"items": items}, not items


def _interview_prediction(data: object) -> tuple[dict[str, object], bool] | None:
    if not isinstance(data, dict):
        return None
    document = cast("dict[str, object]", data)
    reply = document.get("reply")
    slots = document.get("slots")
    if not isinstance(reply, str) or not isinstance(slots, dict):
        return None
    slot_data = cast("dict[str, object]", slots)
    name = slot_data.get("name")
    content = slot_data.get("content")
    aliases = slot_data.get("aliases")
    tags = slot_data.get("tags")
    if name is not None and not isinstance(name, str):
        return None
    if content is not None and not isinstance(content, str):
        return None
    label_sets: list[list[str]] = []
    for labels in (aliases, tags):
        if labels is None:
            label_sets.append([])
        elif isinstance(labels, list) and all(
            isinstance(label, str) for label in cast("list[object]", labels)
        ):
            label_sets.append(list(cast("list[str]", labels)))
        else:
            return None
    relations = document.get("relations")
    if relations is None:
        relation_list: list[dict[str, object]] = []
    elif isinstance(relations, list):
        relation_list = []
        for link in cast("list[object]", relations):
            if not isinstance(link, dict):
                return None
            link_data = cast("dict[str, object]", link)
            if not isinstance(link_data.get("target"), str) or not isinstance(
                link_data.get("type"), str
            ):
                return None
            note = link_data.get("note")
            if note is not None and not isinstance(note, str):
                return None
            relation_list.append(
                {
                    "target": link_data["target"],
                    "type": link_data["type"],
                    "note": note or "",
                }
            )
    else:
        return None
    suggestion = document.get("suggestion")
    if suggestion is not None and not isinstance(suggestion, str):
        return None
    prediction: dict[str, object] = {
        "reply": reply,
        "name": name or "",
        "aliases": label_sets[0],
        "tags": label_sets[1],
        "content": content or "",
        "relations": relation_list,
    }
    filled = any(
        value.strip()
        for value in (
            name or "",
            content or "",
            *label_sets[0],
            *label_sets[1],
        )
    )
    return prediction, not (filled or relation_list)


def _prediction(task: str, data: object) -> tuple[dict[str, object], bool] | None:
    if task == c.INTERVIEW:
        return _interview_prediction(data)
    return _extraction_prediction(task, data)


class OpenAICompatibleAdapter:
    """Replay one exported request per unit; one request, no repair, no retry."""

    kind = "openai-compatible"
    form = "portable-raw"
    max_calls_per_unit = 1
    path = "portable"

    def __init__(self, base_url: str, model: str, *, timeout_s: float = 120.0) -> None:
        checked_url, checked_model = _checked_target(base_url, model)
        if not _number(timeout_s) or float(timeout_s) <= 0:
            raise ValueError("invalid_timeout")
        self.base_url = checked_url
        self.model = checked_model
        self.timeout_s = float(timeout_s)
        self._endpoint = checked_url + "/chat/completions"
        self._requests: dict[str, dict[str, object]] | None = None
        self._conditions: Conditions | None = None
        self._task: str | None = None

    def prepare(self, task: str, *, dataset_id: str, split: str) -> None:
        if task not in KNOWLEDGE:
            raise ValueError("unsupported_task")
        payloads = _scoped_requests(dataset_id, split, task)
        requests: dict[str, dict[str, object]] = {}
        for payload in payloads:
            case_id = cast("str", payload["case_id"])
            if case_id in requests:
                raise ValueError("ambiguous_request")
            requests[case_id] = payload
        self._conditions = _conditions_from(payloads, self.model)
        self._requests = requests
        self._task = task

    def conditions(self) -> Conditions:
        if self._conditions is None:
            raise ValueError("requests_not_selected")
        return self._conditions

    def _request_for(self, unit: Unit) -> dict[str, object]:
        if self._requests is None or self._task != unit.task:
            raise ValueError("requests_not_selected")
        payload = self._requests.get(unit.case_id)
        if (
            payload is None
            or payload["text_id"] != unit.text_id
            or payload["lang"] != unit.lang
            or payload["prompt_key"] != unit.task
        ):
            raise ValueError("request_mismatch")
        return payload

    def _result(
        self,
        payload: dict[str, object],
        *,
        outcome: str,
        error_code: str | None,
        raw: str | None,
        prediction: dict[str, object] | None,
        hints: list[str],
        extra: dict[str, object],
        status: int | None,
        elapsed: int,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> UnitOutput:
        call: c.CallRecord = {
            "seq": 1,
            "role": "primary",
            "outcome": "ok" if outcome in ("ok", "abstain") else "error",
            "http_status": status,
            "latency_ms": elapsed,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": None,
            "error_code": error_code if outcome == "error" else None,
        }
        extra_scores = cast("Any", extra)
        return UnitOutput(
            prediction,
            raw,
            outcome,
            error_code,
            hints,
            elapsed,
            1,
            True,
            [call],
            extra_scores,
            None,
            cast("str", payload["prompt_fingerprint"]),
            cast("str", payload["schema_fingerprint"]),
            None,
        )

    def _from_text(
        self,
        unit: Unit,
        payload: dict[str, object],
        text: str,
        *,
        finish_seen: bool,
        input_tokens: int | None,
        output_tokens: int | None,
        status: int,
        elapsed: int,
    ) -> UnitOutput:
        hints: list[str] = []
        try:
            parsed: object = json.loads(text)
        except ValueError, RecursionError:
            return self._result(
                payload,
                outcome="error",
                error_code="invalid_json",
                raw=text,
                prediction=None,
                hints=[],
                extra={"json_valid": 0},
                status=status,
                elapsed=elapsed,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        if not finish_seen:
            hints.append("incomplete_stream")
        shaped = _prediction(unit.task, parsed)
        if shaped is None:
            return self._result(
                payload,
                outcome="error",
                error_code="wrong_shape",
                raw=text,
                prediction=None,
                hints=hints,
                extra={"json_valid": 1},
                status=status,
                elapsed=elapsed,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        prediction, abstain = shaped
        outcome = "abstain" if abstain else "ok"
        return self._result(
            payload,
            outcome=outcome,
            error_code=None,
            raw=text,
            prediction=prediction,
            hints=hints,
            extra={"json_valid": 1},
            status=status,
            elapsed=elapsed,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _refused(
        self,
        payload: dict[str, object],
        *,
        status: int | None,
        raw: str | None,
        elapsed: int,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> UnitOutput:
        return self._result(
            payload,
            outcome="error",
            error_code="refused",
            raw=raw,
            prediction=None,
            hints=[],
            extra={},
            status=status,
            elapsed=elapsed,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _send(
        self, unit: Unit, payload: dict[str, object], body: dict[str, object], start: float
    ) -> UnitOutput:
        parts: list[str] = []
        finish_seen = False
        input_tokens: int | None = None
        output_tokens: int | None = None
        status: int | None = None
        try:
            with (
                httpx.Client(
                    timeout=self.timeout_s,
                    follow_redirects=False,
                    trust_env=False,
                ) as client,
                client.stream("POST", self._endpoint, json=body) as response,
            ):
                status = response.status_code
                if status != 200:
                    elapsed = max(0, round((monotonic() - start) * 1000))
                    return self._refused(
                        payload,
                        status=status,
                        raw=None,
                        elapsed=elapsed,
                        input_tokens=None,
                        output_tokens=None,
                    )
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk: object = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    item = cast("dict[str, object]", chunk)
                    usage = item.get("usage")
                    if isinstance(usage, dict):
                        usage_data = cast("dict[str, object]", usage)
                        if "prompt_tokens" in usage_data:
                            input_tokens = _token(usage_data.get("prompt_tokens"))
                        if "completion_tokens" in usage_data:
                            output_tokens = _token(usage_data.get("completion_tokens"))
                    choices = item.get("choices")
                    if not isinstance(choices, list):
                        continue
                    for choice in cast("list[object]", choices):
                        if not isinstance(choice, dict):
                            continue
                        choice_data = cast("dict[str, object]", choice)
                        if choice_data.get("finish_reason") is not None:
                            finish_seen = True
                        delta = choice_data.get("delta")
                        if isinstance(delta, dict):
                            delta_data = cast("dict[str, object]", delta)
                            content = delta_data.get("content")
                            if isinstance(content, str):
                                parts.append(content)
        except httpx.HTTPError, OSError:
            elapsed = max(0, round((monotonic() - start) * 1000))
            partial = "".join(parts) if parts else None
            return self._refused(
                payload,
                status=status,
                raw=partial,
                elapsed=elapsed,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        elapsed = max(0, round((monotonic() - start) * 1000))
        return self._from_text(
            unit,
            payload,
            "".join(parts),
            finish_seen=finish_seen,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            status=200,
            elapsed=elapsed,
        )

    async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
        if repetition != 1:
            raise ValueError("invalid_repetition")
        payload = self._request_for(unit)
        recorded = cast("dict[str, object]", payload["body"])
        body = {**recorded, "model": self.model}
        start = monotonic()
        return self._send(unit, payload, body, start)

    async def run(
        self,
        dataset: Dataset,
        *,
        repetitions: int,
        variant: str,
        code_version: str,
        declared: dict[str, str],
        scorers: dict[str, str],
        max_calls: int,
        limitations: tuple[str, ...] = (),
        keep_raw: Path | None = None,
        note: str = "",
    ) -> c.RunRecord:
        if not dataset.units or len({unit.task for unit in dataset.units}) != 1:
            raise ValueError("unsupported_task")
        task = dataset.units[0].task
        self.prepare(task, dataset_id=dataset.id, split=dataset.split)
        from .. import runner

        return await runner.run(
            dataset,
            self,
            task=task,
            repetitions=repetitions,
            variant=variant,
            execution={
                "kind": "openai-compatible",
                "form": "portable-raw",
                "path": variant,
                "code_version": code_version,
                "stream": True,
                "repair_retry": False,
            },
            declared=declared,
            scorers=scorers,
            limitations=["portable_without_repair_or_retry", *limitations],
            max_calls=max_calls,
            keep_raw=keep_raw,
            note=note,
        )
