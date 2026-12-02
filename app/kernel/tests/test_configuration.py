"""Startup configuration is observable and fails fast on a mismatch."""

import logging

import pytest

from app.kernel.configuration import (
    DEFAULT_ALLOWED_ORIGINS,
    allowed_origins,
    normalize_origin,
    validate_configuration,
)

LOOPBACK_ORIGINS = frozenset(
    {
        "http://127.0.0.1:3100",
        "http://localhost:3100",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }
)


def test_the_active_providers_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    with caplog.at_level(logging.INFO, logger="narrare"):
        validate_configuration()
    assert "llm=fake" in caplog.text
    assert "embedding=fake" in caplog.text


@pytest.mark.parametrize(
    "value",
    [pytest.param(None, id="unset"), pytest.param("  ", id="blank")],
)
def test_a_fresh_configuration_refuses_a_silent_embedding_fake(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    """An unset or blank provider stops startup, naming the choice.

    The fake matches words, not meaning, and nothing in the retrieval surface
    says so. A fresh install must therefore choose: ``fake`` when that is what
    it wants, or a real model. It cannot inherit the fake from a default, and
    whitespace is not a choice either.
    """
    if value is None:
        monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", value)
    with pytest.raises(
        RuntimeError,
        match=(
            r"NARRE_EMBEDDING_PROVIDER.*\.env.*fake, openai-compatible"
            r".*matches words, not meaning"
        ),
    ):
        validate_configuration()


def test_a_half_configured_real_provider_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("NARRE_LLM_MODEL", raising=False)
    monkeypatch.delenv("NARRE_LLM_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NARRE_LLM_MODEL"):
        validate_configuration()


def test_a_half_configured_real_embedding_provider_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("NARRE_EMBEDDING_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL"):
        validate_configuration()


def test_a_malformed_embedding_batch_size_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """A batch size that cannot work refuses startup, not the first upload."""
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("NARRE_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("NARRE_EMBEDDING_BATCH_SIZE", "0")
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_BATCH_SIZE"):
        validate_configuration()


def test_an_unknown_provider_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "nonsense")
    with pytest.raises(RuntimeError, match="unknown LLM provider"):
        validate_configuration()


def test_loopback_origins_are_allowed_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NARRE_ALLOWED_ORIGINS", raising=False)
    assert DEFAULT_ALLOWED_ORIGINS == LOOPBACK_ORIGINS
    assert allowed_origins() == LOOPBACK_ORIGINS


def test_a_blank_setting_adds_no_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "   ")
    assert allowed_origins() == LOOPBACK_ORIGINS


def test_configured_public_origins_extend_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "NARRE_ALLOWED_ORIGINS",
        "https://narrare.example,https://narrare.example:443",
    )
    assert allowed_origins() == LOOPBACK_ORIGINS | {"https://narrare.example"}


def test_normalize_origin_lowercases_and_drops_default_ports() -> None:
    assert normalize_origin("HTTPS://Narrare.Example:443") == "https://narrare.example"
    assert normalize_origin("http://127.0.0.1:80") == "http://127.0.0.1"


def test_normalize_origin_rebrackets_ipv6_literals() -> None:
    assert normalize_origin("http://[::1]:3100") == "http://[::1]:3100"
    assert normalize_origin("http://[2001:DB8::1]:9000") == "http://[2001:db8::1]:9000"
    assert normalize_origin("https://[::1]") == "https://[::1]"


@pytest.mark.parametrize(
    "value",
    [
        "https://narrare.example/app",
        "https://narrare.example/",
        "https://narrare.example?",
        "https://narrare.example#",
        "https://narrare.example/#",
        "ftp://narrare.example",
        "https://user:secret@narrare.example",
        "https://narrare.example:70000",
    ],
)
def test_malformed_allowed_origins_fail_fast(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", value)
    with pytest.raises(RuntimeError, match="NARRE_ALLOWED_ORIGINS"):
        allowed_origins()


def test_startup_logs_the_resolved_origins(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example")
    with caplog.at_level(logging.INFO, logger="narrare"):
        validate_configuration()
    assert "allowed origins" in caplog.text
    for origin in LOOPBACK_ORIGINS | {"https://narrare.example"}:
        assert origin in caplog.text


def test_startup_validation_refuses_malformed_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://narrare.example/app")
    with pytest.raises(RuntimeError, match="NARRE_ALLOWED_ORIGINS"):
        validate_configuration()


def test_the_catalog_builds_every_entry_it_advertises() -> None:
    from app.kernel.embeddings import EMBEDDING_PROVIDERS
    from app.kernel.llm.resolution import ENV_PROVIDERS

    for name, build in ENV_PROVIDERS.items():
        provider = build()
        assert isinstance(provider.describe(), str), name
        assert isinstance(provider.configuration_problems(), list), name

    for name, build in EMBEDDING_PROVIDERS.items():
        embeddings = build()
        assert isinstance(embeddings.describe(), str), name
        assert isinstance(embeddings.configuration_problems(), list), name
