"""Settings model result types, split out of models_service.py: the
state/result shapes the service returns and the router reads.
models_service.py re-exports them.
"""

from dataclasses import dataclass
from datetime import datetime  # noqa: TC003  the state's field annotation
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it


@dataclass(frozen=True)
class OutputLimitConflict:
    """One output choice the model's known limit cannot carry.

    ``message`` names both numbers for the log; ``limit`` is the ceiling the
    choice exceeded, the one fact the surface needs to make the refusal
    actionable.
    """

    message: str
    limit: int


@dataclass(frozen=True)
class TestResult:
    """What one connection test found: it ran, and it either answered or named why."""

    ok: bool
    error: str | None
    latency_ms: int


@dataclass(frozen=True)
class ModelState:
    """What the settings row's marks say about one model, beyond its columns.

    ``in_catalog`` is the resolution-side lookup's own answer — the same
    :func:`app.kernel.llm.catalog.effective_info` tiers a generation prices
    with — so the page never derives a second truth about what the catalog
    carries. ``catalog_max_output_tokens`` is that lookup's own output
    ceiling for the model string, read-only: the assignment gate bounds a
    custom choice by the model's stored ``max_output_tokens`` when one exists
    and by this catalog number when none does (the catalog prices the call
    and never caps a resolved profile, W8 ruling 5), so the Aufgaben editor
    needs this answer to name — and refuse above — the one limit the provider
    is known to enforce. ``last_error_code``
    and ``last_error_at`` are the profile's slim safe failure mark, present
    only when the newest attempt was a coded failure: a later clean or
    code-less call clears the mark, because it speaks about the *last* call.
    """

    in_catalog: bool
    catalog_max_output_tokens: int | None
    last_error_code: str | None
    last_error_at: datetime | None


@dataclass(frozen=True)
class TaskEffective:
    """One known task key and the provider the cascade actually serves it.

    ``output_profile`` and ``resolved_output_tokens`` carry the task's
    output choice (W8): the serving assignment's profile and the number a
    call reserves — the profile's target, capped by the assigned model's
    stored ceiling where one is stored. Both are ``None`` where no profile
    applies: the audit-only key routes to no model and reserves nothing,
    and an unconfigured row (``kind="none"``) has no serving tier to name
    one.
    """

    task_key: str
    profile_id: UUID | None
    profile_name: str | None
    kind: str
    assignable: bool
    output_profile: str | None
    resolved_output_tokens: int | None
