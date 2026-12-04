"""The evidence kernel: the pure functions the run record is built from.

No table lives here — the tables and their writer are the capability's
(design §6, §8.1); this package holds what both sides of a later move use:
the one content hash over stored text and the two fingerprints a run
records. Every function is pure: values in, values out, no session.
"""

from app.kernel.evidence.hashing import (
    configuration_hash,
    content_hash,
    model_configuration,
    schema_fingerprint,
)

__all__ = [
    "configuration_hash",
    "content_hash",
    "model_configuration",
    "schema_fingerprint",
]
