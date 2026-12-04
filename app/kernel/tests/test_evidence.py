"""The kernel's pure evidence functions: one hash, two fingerprints (design §8.1).

`content_hash` is the one hash over stored text — writing's body stamp moves
here, knowledge's versions cite it. `schema_fingerprint` and
`configuration_hash` are the two fingerprints a run records; the
configuration ignores the endpoint and the key, which shape where a request
goes and never what shapes it (design §9.3).
"""

from hashlib import sha256

from app.kernel.evidence import (
    configuration_hash,
    content_hash,
    model_configuration,
    schema_fingerprint,
)
from app.kernel.evidence.hashing import _sha256_json  # pyright: ignore[reportPrivateUsage]  the brief's own canonical-JSON seam
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider


def _resolved(**changes: object) -> ResolvedProvider:
    fields: dict[str, object] = {
        "provider": FakeProvider(),
        "profile_id": None,
        "kind": "fake",
        "model": "fake",
        "context_window": None,
        "max_output_tokens": None,
        "temperature": 0.2,
        "request_timeout": 30.0,
        "base_url": "http://localhost:11434",
        "api_key": "sk-test",
        "output_profile": "balanced",
        "resolved_output_tokens": 4096,
    }
    return ResolvedProvider(**{**fields, **changes})  # pyright: ignore[reportArgumentType]


def test_the_content_hash_is_the_stored_texts_sha256() -> None:
    assert content_hash("Mira ist 34.") == sha256(b"Mira ist 34.").hexdigest()


def test_the_content_hash_keeps_whitespace_and_markers() -> None:
    assert content_hash("a\n b") != content_hash("a b")
    assert content_hash("*Mira*") != content_hash("Mira")
    assert content_hash("ä") != content_hash("a")


def test_the_schema_fingerprint_is_canonical_and_change_sensitive() -> None:
    base = {"type": "object", "properties": {"items": {"type": "array"}}}
    reordered = {"properties": base["properties"], "type": "object"}
    assert schema_fingerprint(base) == schema_fingerprint(reordered)
    assert schema_fingerprint(base) != schema_fingerprint({**base, "required": ["items"]})


def test_the_configuration_hash_changes_with_the_temperature() -> None:
    cold = configuration_hash(_resolved(temperature=0.0))
    warm = configuration_hash(_resolved(temperature=0.7))
    assert cold != warm


def test_the_configuration_hash_ignores_the_endpoint_and_the_key() -> None:
    first = _resolved(base_url="http://one", api_key="a")
    second = _resolved(base_url="http://two", api_key="b")
    assert configuration_hash(first) == configuration_hash(second)


def test_the_configuration_hash_changes_with_the_output_ceiling() -> None:
    small = configuration_hash(_resolved(resolved_output_tokens=4096))
    large = configuration_hash(_resolved(resolved_output_tokens=8192))
    assert small != large


def test_the_model_configuration_is_the_one_shaping_source() -> None:
    resolved = _resolved(temperature=0.2)
    config = model_configuration(resolved)
    assert config["kind"] == "fake" and config["model"] == "fake"
    assert config["temperature"] == 0.2
    assert "base_url" not in config and "api_key" not in config
    assert configuration_hash(resolved) == _sha256_json(model_configuration(resolved))
