"""The operation contract: a capability's stable product action, described once.

An operation is metadata only: stable identity, its bound OpenAPI operation
ID, the effects it may have, its contract version and the links to the model
task, prompts, help topic and check target it uses. It carries no
credentials, no executable code and no manuscript text, and imports nothing
from configuration or model resolution.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

OPERATION_ID = re.compile(r"^[a-z][a-z0-9]*\.[a-z0-9]+(-[a-z0-9]+)*$")
"""The two-segment ID grammar: an owner segment and a kebab-case name."""

_CHECK_TARGET = re.compile(r"^[a-z][a-z0-9_]*$")
"""A check target is a path or field parameter name, such as novel_id."""


class Effect(StrEnum):
    """The effects an operation may have, sorted lexicographically by value."""

    READ = "read"
    PROPOSE = "propose"
    WRITE = "write"
    TRANSMIT = "transmit"
    SPEND = "spend"


def _require_id(label: str, value: object) -> None:
    if not isinstance(value, str) or OPERATION_ID.fullmatch(value) is None:
        raise ValueError(f"{label} {value!r} is outside the operation ID grammar")


def _require_check_target(value: object) -> None:
    if not isinstance(value, str) or _CHECK_TARGET.fullmatch(value) is None:
        raise ValueError(f"check_target {value!r} is not a parameter name")


def _require_text(label: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")


def _require_version(value: object) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"operation version {value!r} must be a positive integer")


def _require_effects(value: object) -> None:
    if not isinstance(value, tuple) or not value:
        raise ValueError("effects must be a nonempty tuple of Effect values")
    items = cast("tuple[object, ...]", value)
    if any(not isinstance(effect, Effect) for effect in items):
        raise ValueError("effects must contain only Effect values")
    effects = cast("tuple[Effect, ...]", value)
    if len(set(effects)) != len(effects):
        raise ValueError("effects must not repeat")
    if effects != tuple(sorted(effects)):
        raise ValueError("effects must be sorted by value")


@dataclass(frozen=True)
class Operation:
    """One capability-owned product action."""

    id: str
    binding: str
    effects: tuple[Effect, ...]
    version: int = 1
    task: str | None = None
    prompts: tuple[str, ...] = ()
    check_target: str | None = None
    help: str | None = None
    limits: bool = False

    def __post_init__(self) -> None:
        _require_id("operation id", self.id)
        _require_text("binding", self.binding)
        if self.task is not None:
            _require_id("task key", self.task)
        for prompt in self.prompts:
            _require_id("prompt key", prompt)
        if self.check_target is not None:
            _require_check_target(self.check_target)
        if self.help is not None:
            _require_id("help topic", self.help)
        _require_version(self.version)
        _require_effects(self.effects)
        if (self.task is None) != (self.check_target is None):
            raise ValueError("check_target requires a task and a task requires a check_target")


@dataclass(frozen=True)
class RetiredOperation:
    """A retired operation ID and the operation that stands in its place."""

    id: str
    replaced_by: str
    reason: str

    def __post_init__(self) -> None:
        _require_id("retired operation id", self.id)
        _require_id("replacement operation id", self.replaced_by)
        _require_text("reason", self.reason)
        if self.id == self.replaced_by:
            raise ValueError(f"retired operation {self.id!r} cannot replace itself")
