"""The pure hashing behind the evidence record: one content hash, two fingerprints.

`content_hash` is the one hash over stored text — writing's body stamp and
knowledge's source versions share it, so a version always cites exactly what
the editor's read carried. `schema_fingerprint` and `configuration_hash`
fingerprint the two things a run records beside its input: the answer shape
it asked for and the configuration that shaped the request. The endpoint and
the API key are deliberately absent from the configuration — where a request
goes is not what shapes it (design §9.3); `kind` and `model` are inside the
dict because the hash covers them, while the run's own columns repeat the two
for querying — one source, one hash, so the stored dict and the stored hash
cannot drift.
"""

import hashlib
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.kernel.llm.resolution import ResolvedProvider


def content_hash(text: str) -> str:
    """The stored text's SHA-256 — writing's body_version, one home."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_json(value: object) -> str:
    """SHA-256 over the value's canonical JSON: sorted keys, compact, UTF-8."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def schema_fingerprint(schema: Mapping[str, object]) -> str:
    """The response schema's fingerprint: canonical JSON, key order invisible."""
    return _sha256_json(dict(schema))


def model_configuration(resolved: ResolvedProvider) -> dict[str, object]:
    """The one shaping dict: what `configuration_hash` hashes and what a run stores."""
    return {
        "kind": resolved.kind,
        "model": resolved.model,
        "temperature": resolved.temperature,
        "request_timeout": resolved.request_timeout,
        "output_profile": resolved.output_profile,
        "resolved_output_tokens": resolved.resolved_output_tokens,
        "context_window": resolved.context_window,
        "max_output_tokens": resolved.max_output_tokens,
    }


def configuration_hash(resolved: ResolvedProvider) -> str:
    """The resolved configuration's fingerprint, endpoint and key excluded."""
    return _sha256_json(model_configuration(resolved))
