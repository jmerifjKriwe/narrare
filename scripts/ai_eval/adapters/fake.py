"""Exercise record handling without simulating model quality."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from ..contract import INTERVIEW, REWRITE
from .base import Conditions, UnitOutput

if TYPE_CHECKING:
    from ..dataset import Unit


class FakeAdapter:
    kind = "fake"
    form = "harness"
    max_calls_per_unit = 0

    def __init__(self, behaviour: str):
        if behaviour not in ("empty", "broken"):
            raise ValueError("invalid_behaviour")
        self.path = behaviour

    def conditions(self) -> Conditions:
        return Conditions(
            {"key": None, "fingerprint": None},
            {"fingerprint": None},
            {
                "provider_kind": "unknown",
                "id": "unknown",
                "revision": None,
                "quantization": None,
                "tokenizer": None,
                "runtime": None,
                "origin": {},
            },
            {
                "temperature": None,
                "max_output_tokens": None,
                "seed": None,
                "json_schema_mode": None,
                "origin": {},
            },
            {
                "python": "unknown",
                "postgres": None,
                "pgvector": None,
                "schema_revision": None,
                "lock_sha256": None,
                "hardware_class": "unknown",
                "ram_gb": None,
                "origin": {},
            },
        )

    async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput:
        prediction: dict[str, object] | None = None
        error = None
        if self.path == "broken":
            raw = "This is prose."
            outcome, error = "error", "invalid_json"
        elif unit.task == REWRITE:
            raw = cast("str", unit.payload["passage"])
            outcome = "unchanged"
        elif unit.task == INTERVIEW:
            prediction = {
                "reply": "No proposal.",
                "name": "",
                "aliases": [],
                "tags": [],
                "content": "",
                "relations": [],
            }
            raw = json.dumps({"reply": "No proposal.", "slots": {}})
            outcome = "abstain"
        else:
            prediction = {"items": []}
            raw = json.dumps(prediction)
            outcome = "abstain"
        return UnitOutput(
            prediction, raw, outcome, error, [], None, 1, True, [], {}, None, None, None, None
        )
