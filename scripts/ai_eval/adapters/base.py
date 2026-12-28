"""The only interface the offline runner needs from an execution path."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, Protocol

if TYPE_CHECKING:
    from ..contract import CallRecord, Environment, ModelRef, PromptRef, SchemaRef, Settings
    from ..dataset import Unit
    from ..scoring import Values


class Conditions(NamedTuple):
    prompt: PromptRef
    output_schema: SchemaRef
    model: ModelRef
    settings: Settings
    environment: Environment


class UnitOutput(NamedTuple):
    prediction: dict[str, object] | None
    raw: str | None
    outcome: str
    error_code: str | None
    hints: list[str]
    product_latency_ms: int | None
    attempts: int
    calls_complete: bool
    calls: list[CallRecord]
    extra_scores: Values
    answer_sha256: str | None
    prompt_version: str | None
    schema_version: str | None
    result_view: dict[str, object] | None


class Adapter(Protocol):
    kind: str
    form: str
    path: str
    max_calls_per_unit: int

    def conditions(self) -> Conditions: ...
    async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput: ...
