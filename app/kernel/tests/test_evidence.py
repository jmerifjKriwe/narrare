"""The kernel's pure evidence functions: one hash, two fingerprints (design §8.1).

`content_hash` is the one hash over stored text — writing's body stamp moves
here, knowledge's versions cite it. `schema_fingerprint` and
`configuration_hash` are the two fingerprints a run records; the
configuration ignores the endpoint and the key, which shape where a request
goes and never what shapes it (design §9.3).

`resolve_quote` is the quote resolver (PR 2): it folds exactly the
formatting reader's whitespace class (`app.kernel.content.WHITESPACE`) and
nothing else, and answers offsets in the source's own characters.
"""

from hashlib import sha256

import pytest

from app.kernel.evidence import (
    Ambiguous,
    NotFound,
    Resolved,
    configuration_hash,
    content_hash,
    model_configuration,
    resolve_quote,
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


def test_an_exact_quote_resolves_at_its_offsets() -> None:
    text = "Mira ist 34. Tom ist 40."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved) and text[result.start_n : result.end_n] == "Mira ist 34"


@pytest.mark.parametrize("space", ["\n", "\t", "\u00a0", "\u2007", "\u202f"])
def test_whitespace_folds_to_one_space_and_maps_back(space: str) -> None:
    text = f"Mira{space}ist{space}34."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved)
    assert text[result.start_n : result.end_n] == f"Mira{space}ist{space}34"


def test_context_separates_a_repeated_quote() -> None:
    text = "Erste Stimme. Mira ist 34. Zweite Stimme. Mira ist 34."
    result = resolve_quote(text, "Mira ist 34", prefix="Zweite Stimme. ", suffix=".")
    assert isinstance(result, Resolved) and result.start_n > text.index("Zweite")


def test_two_hits_without_context_are_ambiguous() -> None:
    result = resolve_quote("Mira ist 34. Mira ist 34.", "Mira ist 34")
    assert isinstance(result, Ambiguous) and len(result.hits) == 2


def test_a_missing_quote_is_not_found() -> None:
    assert isinstance(resolve_quote("Mira ist 34.", "Mira ist 37"), NotFound)


@pytest.mark.parametrize("quote", ["", "   "])
def test_an_empty_quote_is_refused(quote: str) -> None:
    with pytest.raises(ValueError):
        resolve_quote("Mira ist 34.", quote)


def test_every_resolved_span_is_the_quote_as_the_source_has_it() -> None:
    text = "Am Morgen. Mira\n ist 34. Am Abend regnet es."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved)
    assert text[result.start_n : result.end_n] == "Mira\n ist 34"
