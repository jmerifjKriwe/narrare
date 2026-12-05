"""The evidence kernel: the pure functions the run record is built from.

No table lives here — the tables and their writer are the capability's
(design §6, §8.1); this package holds what both sides of a later move use:
the one content hash over stored text, the two fingerprints a run records,
and the quote resolver PR 2's spans are built from
(:mod:`app.kernel.evidence.quotes`). Every function is pure: values in,
values out, no session.
"""

from app.kernel.evidence.hashing import (
    configuration_hash,
    content_hash,
    model_configuration,
    schema_fingerprint,
)
from app.kernel.evidence.quotes import (
    CONTEXT_CHARACTERS,
    MAX_QUOTE_LENGTH,
    RESOLUTIONS,
    Ambiguous,
    NotFound,
    Resolved,
    resolve_quote,
)

__all__ = [
    "CONTEXT_CHARACTERS",
    "MAX_QUOTE_LENGTH",
    "RESOLUTIONS",
    "Ambiguous",
    "NotFound",
    "Resolved",
    "configuration_hash",
    "content_hash",
    "model_configuration",
    "resolve_quote",
    "schema_fingerprint",
]
