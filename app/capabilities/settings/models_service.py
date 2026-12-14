"""The model service: the invariants, the gate, the probe.

A model belongs to a provider: the row names its provider and the model
string, and everything endpoint-shaped — kind, base URL, key, mask — lives
on the provider it points at (design D7 and the settings surface). What a
model owns is its identity and its tuning: exactly one default per user with
the flip in one transaction, the delete guard that names the way out, and
the write gate that refuses a model whose ``provider_id`` does not name one
of the user's own providers — a cross-user pointer must be refused, never
silently linked. The probe runs against the model's provider's endpoint: one
cheap completion audited as ``settings.test``, asking for the model string
the row carries.

No side effect beyond the request's own transaction: each method commits
once, and the test probe's audit row rides the audit finalizer's own short
session the way every audited stream's does.
"""

from app.capabilities.settings.assignments import AssignmentMixin
from app.capabilities.settings.base import ModelServiceBase, output_limit_conflict
from app.capabilities.settings.model_errors import (
    DefaultProfileError,
    DefaultProfileRaceError,
    OutputProfileRefusedError,
    ProfileNotFoundError,
    ProfileRefusedError,
)
from app.capabilities.settings.model_types import (
    ModelState,
    OutputLimitConflict,
    TaskEffective,
    TestResult,
)
from app.capabilities.settings.models_crud import ModelCrudMixin

__all__ = [
    "DefaultProfileError",
    "DefaultProfileRaceError",
    "ModelService",
    "ModelState",
    "OutputLimitConflict",
    "OutputProfileRefusedError",
    "ProfileNotFoundError",
    "ProfileRefusedError",
    "TaskEffective",
    "TestResult",
    "output_limit_conflict",
]


class ModelService(ModelCrudMixin, AssignmentMixin, ModelServiceBase):
    """The model invariants over the repositories; the commit is always here."""
