"""Startup configuration is observable and fails fast on a mismatch."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from app.kernel.configuration import (
    DEFAULT_ALLOWED_ORIGINS,
    allowed_hosts,
    allowed_origins,
    normalize_host_header,
    normalize_origin,
    validate_configuration,
)
from app.kernel.llm.resolution import environment_provider

LOOPBACK_ORIGINS = frozenset(
    {
        "http://127.0.0.1:3100",
        "http://localhost:3100",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }
)

# Every variable the startup configuration, the environment provider tier
# and the embedding environment read. A developer .env (loaded by just's
# dotenv-load) must not decide what these tests assert: each test sets the
# variables it means to exercise, on top of this cleared baseline.
_ENVIRONMENT = (
    "NARRE_ALLOWED_ORIGINS",
    "NARRE_ALLOW_FAKE",
    "NARRE_EMBEDDING_API_KEY",
    "NARRE_EMBEDDING_BASE_URL",
    "NARRE_EMBEDDING_BATCH_SIZE",
    "NARRE_EMBEDDING_CATALOG",
    "NARRE_EMBEDDING_DIMENSIONS",
    "NARRE_EMBEDDING_MODEL",
    "NARRE_EMBEDDING_MODEL_SOURCE",
    "NARRE_EMBEDDING_PROVIDER",
    "NARRE_INTERCHANGE_ROOT",
    "NARRE_LLM_API_KEY",
    "NARRE_LLM_BASE_URL",
    "NARRE_LLM_MODEL",
    "NARRE_LLM_PROVIDER",
    "NARRE_MODEL_DIR",
)


@pytest.fixture(autouse=True)
def _clean_configuration_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


def test_the_development_switch_has_its_own_flag_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fake switch reads by itself, independent of the validation module."""
    from app.kernel.config_flags import fakes_allowed

    for value, expected in (("1", True), (" 1 ", True), ("true", False), ("", False)):
        monkeypatch.setenv("NARRE_ALLOW_FAKE", value)
        assert fakes_allowed() is expected


@pytest.mark.parametrize(
    "statement",
    [
        "import app.kernel.configuration; import app.kernel.llm.resolution",
        "import app.kernel.llm.resolution; import app.kernel.configuration",
        "import app.kernel.config_flags; import app.kernel.llm.resolution",
        "import app.kernel.embeddings.state; import app.kernel.configuration",
        "import app.kernel.configuration; import app.kernel.embeddings.state",
        "import app.api.main",
    ],
)
def test_fresh_process_import_orders_succeed(statement: str) -> None:
    """Either fresh import order boots without the configuration cycle."""
    root = Path(__file__).resolve().parents[3]
    result = subprocess.run(  # noqa: S603  fixed argv, this interpreter, no shell
        [sys.executable, "-c", statement],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_the_active_providers_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "fake")
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    with caplog.at_level(logging.INFO, logger="narrare"):
        validate_configuration()
    assert "llm=fake" in caplog.text
    assert "embedding=fake" in caplog.text


@pytest.mark.parametrize("value", ["", "true", "0", "yes", " 1 "])
def test_only_the_exact_switch_value_admits_the_fake(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Only the exact switch value admits the fake; every other spelling refuses."""
    monkeypatch.setenv("NARRE_ALLOW_FAKE", value)
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "fake")
    if value.strip() == "1":
        resolved = environment_provider()
        assert resolved is not None
        assert resolved.kind == "fake"
    else:
        with pytest.raises(RuntimeError, match="NARRE_ALLOW_FAKE"):
            environment_provider()


def test_a_fresh_configuration_starts_without_providers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No AI configuration at all is a valid start: both boundaries report none."""
    with caplog.at_level(logging.INFO, logger="narrare"):
        validate_configuration()
    assert "llm=none" in caplog.text and "embedding=none" in caplog.text


def test_a_fake_without_the_switch_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit LLM fake without the switch names both variables."""
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "fake")
    with pytest.raises(RuntimeError, match=r"NARRE_LLM_PROVIDER.*NARRE_ALLOW_FAKE"):
        validate_configuration()


def test_a_fake_embedding_without_the_switch_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit embedding fake without the switch names both variables."""
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    with pytest.raises(RuntimeError, match=r"NARRE_EMBEDDING_PROVIDER.*NARRE_ALLOW_FAKE"):
        validate_configuration()


def test_a_half_configured_real_provider_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_BASE_URL", "https://api.openai.com/v1")
    with pytest.raises(RuntimeError, match="NARRE_LLM_MODEL"):
        validate_configuration()


def test_a_half_configured_real_embedding_provider_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", "https://api.openai.com/v1")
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


def test_a_malformed_source_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The download source is fetched long after the start; the bad scheme refuses now."""
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", "ftp://example.invalid")
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL_SOURCE"):
        validate_configuration()


def test_a_missing_catalog_path_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A catalog file that does not exist would surface as an empty listing later."""
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "absent.json"))
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_CATALOG"):
        validate_configuration()


def test_a_malformed_embedding_dimensions_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dimensions hint that cannot work refuses startup, not the first upload."""
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("NARRE_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("NARRE_EMBEDDING_DIMENSIONS", "768px")
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_DIMENSIONS"):
        validate_configuration()


def test_an_unknown_provider_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "nonsense")
    with pytest.raises(RuntimeError, match="unknown LLM provider"):
        validate_configuration()


def test_loopback_origins_are_allowed_by_default() -> None:
    assert DEFAULT_ALLOWED_ORIGINS == LOOPBACK_ORIGINS
    assert allowed_origins() == LOOPBACK_ORIGINS


def test_allowed_hosts_are_the_origin_hostnames(monkeypatch: pytest.MonkeyPatch) -> None:
    assert allowed_hosts() == {"127.0.0.1", "localhost"}
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://Narrare.Example:8443,http://[::1]:3100")
    assert allowed_hosts() == {"127.0.0.1", "localhost", "narrare.example", "::1"}


def test_normalize_host_header_reads_the_hostname_only() -> None:
    assert normalize_host_header("Example.LAN:8000") == "example.lan"
    assert normalize_host_header("[::1]:3100") == "::1"
    assert normalize_host_header("narrare.example.:8443") == "narrare.example"
    assert normalize_host_header("127.0.0.1:8000") == "127.0.0.1"
    assert normalize_host_header("xn--bcher-kva.example") == "xn--bcher-kva.example"
    assert normalize_host_header("xn--fa-hia.de") == "xn--fa-hia.de"
    assert normalize_host_header("[2001:0db8::0001]:8000") == "2001:db8::1"
    assert normalize_host_header("localhost:65535") == "localhost"
    for value in (
        "",
        "   ",
        "http://x",
        "x:abc",
        "[::1",
        "::1",
        "localhost:0",
        "localhost:65536",
        "localhost:²",
        "[localhost]",
        "[127.0.0.1]",
        "[::1.]",
        "localhost....",
        "localhost..",
        "exam ple.com",
        "\r\nlocalhost",
        "local#host",
        "a..b.example",
    ):
        with pytest.raises(ValueError):
            normalize_host_header(value)


def test_allowed_hosts_canonicalize_idn_trailing_dot_and_ipv6(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Origin side and Host side share one canonical form: A-labels, no
    trailing dot, compressed IPv6 — a browser's Host always matches."""
    monkeypatch.setenv(
        "NARRE_ALLOWED_ORIGINS",
        "https://bücher.example,https://xn--bcher-kva.example,"
        "https://narrare.example.,http://[2001:0db8:0000:0000:0000:0000:0000:0001]:8000",
    )
    assert allowed_hosts() == {
        "127.0.0.1",
        "localhost",
        "xn--bcher-kva.example",
        "narrare.example",
        "2001:db8::1",
    }


def test_allowed_hosts_match_the_browsers_punycode_for_sharp_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``ß`` is xn--fa-hia under IDNA2008 (httpx/browsers), never ``fass``:
    the origin side must keep httpx's ASCII form, not the builtin idna codec's."""
    monkeypatch.setenv("NARRE_ALLOWED_ORIGINS", "https://faß.de")
    assert allowed_hosts() == {"127.0.0.1", "localhost", "xn--fa-hia.de"}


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


def test_the_catalog_builds_every_entry_it_advertises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.kernel.embeddings import EMBEDDING_PROVIDERS
    from app.kernel.llm.resolution import ENV_PROVIDERS

    for name, build in ENV_PROVIDERS.items():
        provider = build()
        assert isinstance(provider.describe(), str), name
        assert isinstance(provider.configuration_problems(), list), name

    # The onnx entry builds only what the environment names: the test catalog's
    # tiny entry and a model directory of its own. The model name rides the onnx
    # build alone — no other entry understands it — so every advertised entry
    # builds and answers in its own honest environment, with no download on disk.
    test_catalog = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(test_catalog))
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    for name, build in EMBEDDING_PROVIDERS.items():
        if name == "onnx":
            monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "tiny-embedder-test")
        else:
            monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
        embeddings = build()
        assert isinstance(embeddings.describe(), str), name
        assert isinstance(embeddings.configuration_problems(), list), name


@pytest.mark.parametrize("value", [None, "", "   "])
def test_an_unset_or_blank_interchange_root_is_valid(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    """Unset or whitespace-only leaves server-side path mode disabled, not invalid."""
    if value is None:
        monkeypatch.delenv("NARRE_INTERCHANGE_ROOT", raising=False)
    else:
        monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", value)
    validate_configuration()


@pytest.mark.parametrize(
    "value", ["/archives", "/srv/narrare/archives", "/var/a/./b/", "/var//archives"]
)
def test_a_valid_interchange_root_is_accepted(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", value)
    validate_configuration()


@pytest.mark.parametrize("value", ["archives", "srv/narrare/archives", "./archives"])
def test_a_relative_interchange_root_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", value)
    with pytest.raises(RuntimeError, match="NARRE_INTERCHANGE_ROOT") as raised:
        validate_configuration()
    assert "absolute" in str(raised.value)


@pytest.mark.parametrize("value", ["/srv/../archives", "/../archives", "/a/.."])
def test_an_interchange_root_with_a_parent_segment_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", value)
    with pytest.raises(RuntimeError, match="NARRE_INTERCHANGE_ROOT") as raised:
        validate_configuration()
    assert ".." in str(raised.value)


@pytest.mark.parametrize("value", ["/archives\x00x", "/\x00"])
def test_an_interchange_root_with_nul_refuses_at_start_by_name(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """POSIX environments cannot hold NUL, so the operator mapping is patched."""
    import app.kernel.configuration as configuration

    monkeypatch.setattr(configuration, "environ", {"NARRE_INTERCHANGE_ROOT": value})
    with pytest.raises(RuntimeError, match="NARRE_INTERCHANGE_ROOT") as raised:
        validate_configuration()
    assert "NUL" in str(raised.value)


@pytest.mark.parametrize("value", ["/", "///", "/./"])
def test_the_filesystem_root_is_not_an_interchange_root(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", value)
    with pytest.raises(RuntimeError, match="NARRE_INTERCHANGE_ROOT") as raised:
        validate_configuration()
    assert "root" in str(raised.value)
