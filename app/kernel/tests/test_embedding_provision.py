"""The embedding provision kernel: the gate, the activation core, the probe.

The catalogue activation is the rule written once (spec §5.6, build fact and
owner decision 2026-12-07, recommendation A): the kernel
:func:`provision_catalog_profile` runs A3's refusals in order — unknown,
unpinned, unaccepted licence, a state that is not ``ready`` — probes the
model with one short text **before** anything is written, finds an existing
profile by ``configuration_hash`` instead of minting a duplicate, and finally
copies the manifest's acceptance, stamps the passed check and flips the
active row — all inside the caller's transaction, nothing here commits. The
settings one-click activation commits that outcome; Task 7's wizard
provisioning calls the same function, so a bypassed client cannot mint a
stamped profile either. :func:`provision_endpoint_profile` is the
endpoint path the same caller uses: gate, create, activate — the key, if
any, stays the caller's two-tier write. A pin change is another snapshot:
the hash rides the entry's own pinned revision, so the new pin mints a new
profile, never a silent reuse.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings.catalog import CatalogEntry, load_catalog
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider
from app.kernel.embeddings.provision import (
    CLEARTEXT_REFUSAL_TYPE,
    EmbeddingEntryRefusedError,
    EmbeddingLicenseMissingError,
    EmbeddingModelNotReadyError,
    EmbeddingProbeFailedError,
    EmbeddingProvisionRefusedError,
    ProvisionOutcome,
    create_profile,
    entry_values,
    gate_endpoint,
    probe_catalog_entry,
    probe_endpoint,
    provision_catalog_profile,
    provision_endpoint_profile,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(60)

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"

ENTRY_ID = "tiny-embedder-test"
GATED_ENTRY_ID = "gated-round-trip"
LOCAL = "http://127.0.0.1:9/v1"
PUBLIC_HTTP = "http://api.vendor.example/v1"

OWNER = uuid4()

# The committed pinned entry, exactly as the catalog file carries it.
_PINNED: dict[str, Any] = json.loads(TEST_CATALOG.read_text(encoding="utf-8"))["entries"][0]


@pytest.fixture(autouse=True)
def clear_sessions() -> None:
    """No onnx session or tokenizer survives a test: the process caches are
    keyed by the pinned sha, so a warmed graph from another test's model
    directory would answer where the real one cannot load."""
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]


@pytest.fixture
async def session(empty_tables: None, schema: None) -> AsyncIterator[AsyncSession]:
    """One session over empty tables, in a schema built from the models."""
    async with Session() as s:
        yield s


@pytest.fixture
async def user(empty_tables: None, schema: None) -> User:
    """A seeded user row, carried as the model object the tests read ``.id`` from."""
    model = User(id=OWNER)
    await seed_user(OWNER)
    return model


@pytest.fixture
def model_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The model directory this test's reads fill."""
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


def _catalog_file(tmp_path: Path, entries: list[dict[str, object]]) -> Path:
    """A version-2 catalog file carrying these entries, for the override."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"catalog_version": 2, "entries": entries}), encoding="utf-8")
    return path


@pytest.fixture
def pinned_catalog(model_directory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A catalog carrying the pinned tiny entry."""
    path = _catalog_file(tmp_path, [_PINNED])
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(path))
    return path


def _stage_install(
    entry: CatalogEntry, directory: Path, *, accepted: str | None = "2026-12-07T00:00:00+00:00"
) -> None:
    """The entry's install as a finished download leaves it: the pinned files
    in place and a manifest that records every pin — plus, when the request
    accepted, the manifest's ``license_accepted_at``."""
    entry_dir = directory / entry.id
    entry_dir.mkdir(parents=True, exist_ok=True)
    for file in entry.files:
        source = TINY_ASSETS / file.path
        (entry_dir / file.path).write_bytes(source.read_bytes())
    manifest: dict[str, object] = {
        "files": [
            {"path": file.path, "sha256": file.sha256, "bytes": file.bytes} for file in entry.files
        ]
    }
    if accepted is not None:
        manifest["license_accepted_at"] = accepted
    (entry_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


async def _make_active(session: AsyncSession, profile_id: UUID) -> None:
    """Flip one profile row active, inside the caller's transaction."""
    row = await session.get(EmbeddingProfile, profile_id)
    assert row is not None
    row.is_active = True
    await session.flush()


async def _count(session: AsyncSession, model: type) -> int:
    """The table's row count, fresh from the database."""
    count = await session.scalar(select(func.count()).select_from(model))
    return count or 0


# The activation core: A3's order, the probe before every write, the one hash.


async def test_a_ready_accepted_entry_provisions_and_activates(
    user: User, session: AsyncSession, pinned_catalog: Path, model_directory: Path
) -> None:
    """A ready install provisions the onnx profile, copies the manifest's
    acceptance, stamps the passed probe and flips the active row — and the
    second provision reuses the profile instead of minting a duplicate."""
    entry = load_catalog().entries[0]
    assert entry.id == ENTRY_ID
    _stage_install(entry, model_directory)

    outcome = await provision_catalog_profile(session, OWNER, ENTRY_ID, name="Gemma")
    await session.commit()

    assert isinstance(outcome, ProvisionOutcome)
    profile = outcome.profile
    assert profile.kind == "onnx"
    assert profile.model == ENTRY_ID
    assert profile.name == "Gemma"
    assert profile.is_active is True
    assert profile.license_accepted_at is not None
    assert profile.last_check_ok is True
    assert profile.last_checked_at is not None
    revision = next(file.sha256 for file in entry.files if file.path == entry.model_file)
    assert profile.model_revision == revision

    again = await provision_catalog_profile(session, OWNER, ENTRY_ID, name=None)
    assert again.profile.id == profile.id  # reuse by hash, not a duplicate
    async with Session() as fresh:
        assert await _count(fresh, EmbeddingProfile) == 1


async def test_a_gated_entry_without_acceptance_refuses(
    user: User,
    session: AsyncSession,
    model_directory: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A licence-accepting entry whose manifest records no acceptance refuses
    before the state is read — and leaves no row behind."""
    gated: dict[str, object] = {
        **_PINNED,
        "id": GATED_ENTRY_ID,
        "license_id": "test-terms",
        "license_requires_acceptance": True,
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path / "gated", [gated])))
    gated_entry = load_catalog().entries[0]
    assert gated_entry.id == GATED_ENTRY_ID
    _stage_install(gated_entry, model_directory, accepted=None)

    with pytest.raises(EmbeddingLicenseMissingError) as refused:
        await provision_catalog_profile(session, OWNER, GATED_ENTRY_ID, name=None)
    assert refused.value.license_id == "test-terms"
    await session.rollback()
    async with Session() as fresh:
        assert await _count(fresh, EmbeddingProfile) == 0


async def test_the_probe_precedes_every_write(
    user: User, session: AsyncSession, pinned_catalog: Path, model_directory: Path
) -> None:
    """A broken graph refuses with the probe's own sentence — and leaves no
    row: the previous profile stays active and unstamped."""
    entry = load_catalog().entries[0]
    _stage_install(entry, model_directory)
    # A previously active endpoint profile — the row a failed activation
    # must leave standing.
    standing = await create_profile(
        session,
        OWNER,
        {
            "name": "Endpunkt",
            "kind": "openai-compatible",
            "base_url": LOCAL,
            "model": "test-model",
            "dimensions": 8,
            "normalisation": "",
            "prefix_rules": "",
            "language_range": "",
        },
    )
    await _make_active(session, standing.id)
    await (
        session.commit()
    )  # the standing row persists; the rollback below only discards the provision
    (model_directory / ENTRY_ID / "model.onnx").write_bytes(b"not a graph")

    with pytest.raises(EmbeddingProbeFailedError):
        await provision_catalog_profile(session, OWNER, ENTRY_ID, name=None)
    await session.rollback()

    async with Session() as fresh:
        assert await _count(fresh, EmbeddingProfile) == 1  # only the standing row
        row = await fresh.get(EmbeddingProfile, standing.id)
        assert row is not None
        assert row.is_active is True
        assert row.last_check_ok is None  # unstamped


async def test_a_probe_failure_is_a_safe_sentence_without_the_marker(
    pinned_catalog: Path, model_directory: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider failure carrying key and prose markers reaches no exception."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"
    entry = load_catalog().entries[0]
    _stage_install(entry, model_directory)

    async def exploding_embed(
        self: object, texts: object, role: str = "passage"
    ) -> list[list[float]]:
        raise RuntimeError(marker)

    monkeypatch.setattr(OnnxEmbeddingProvider, "embed", exploding_embed)
    with pytest.raises(EmbeddingProbeFailedError) as raised:
        await probe_catalog_entry(ENTRY_ID)
    failure = raised.value
    assert str(failure) == "the embedding model could not be probed"
    assert marker_key not in str(failure) and marker_prose not in str(failure)
    assert failure.__cause__ is None
    assert failure.__context__ is None


async def test_an_endpoint_probe_failure_is_a_safe_sentence_without_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The by-value endpoint probe returns our fixed sentence, never raw text."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"

    async def exploding_embed(
        self: object, texts: object, role: str = "passage"
    ) -> list[list[float]]:
        raise RuntimeError(marker)

    monkeypatch.setattr(OpenAICompatibleEmbeddingProvider, "embed", exploding_embed)
    problem = await probe_endpoint(base_url=LOCAL, api_key="", model="test-model")
    assert problem == "the embedding endpoint failed the probe"
    assert problem is not None
    assert marker_key not in problem and marker_prose not in problem


async def test_a_pin_change_is_another_snapshot(
    user: User,
    session: AsyncSession,
    pinned_catalog: Path,
    model_directory: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hash rides the entry's own pinned revision: a changed pin mints a
    second profile, never a silent reuse of the old generation."""
    entry = load_catalog().entries[0]
    _stage_install(entry, model_directory)
    first = await provision_catalog_profile(session, OWNER, ENTRY_ID, name=None)
    await session.commit()

    # The operator re-pins the entry and a fresh download verifies against
    # the new pin: the catalog row and the manifest both carry sha B now.
    repinned: dict[str, object] = {
        **_PINNED,
        "files": [
            {**file, "sha256": "b" * 64} if file["path"] == "model.onnx" else file
            for file in _PINNED["files"]
        ],
    }
    monkeypatch.setenv(
        "NARRE_EMBEDDING_CATALOG",
        str(_catalog_file(pinned_catalog.parent / "repinned", [repinned])),
    )
    repinned_entry = load_catalog().entries[0]
    _stage_install(repinned_entry, model_directory)

    second = await provision_catalog_profile(session, OWNER, ENTRY_ID, name=None)
    await session.commit()
    assert second.profile.id != first.profile.id
    assert second.profile.model_revision == "b" * 64
    async with Session() as fresh:
        assert await _count(fresh, EmbeddingProfile) == 2


async def test_the_endpoint_branch_honours_the_gate(user: User, session: AsyncSession) -> None:
    """The endpoint path runs the gate first: a public cleartext endpoint
    with a key is the cleartext refusal, and a local endpoint without a key
    provisions an active profile."""
    values: dict[str, object] = {
        "name": "Klar",
        "kind": "openai-compatible",
        "base_url": PUBLIC_HTTP,
        "model": "test-model",
        "dimensions": 8,
        "normalisation": "",
        "prefix_rules": "",
        "language_range": "",
        "api_key": "sk-test-secret",
    }
    with pytest.raises(EmbeddingProvisionRefusedError) as refused:
        await provision_endpoint_profile(session, OWNER, values)
    assert refused.value.cleartext_fields == ("base_url",)
    assert refused.value.type_for("base_url") == CLEARTEXT_REFUSAL_TYPE

    values["base_url"] = "http://127.0.0.1:9/v1///"
    values["api_key"] = None
    profile = await provision_endpoint_profile(session, OWNER, values)
    assert profile.is_active is True
    assert profile.base_url == LOCAL  # the gate's normalized spelling

    # Nothing was committed: the caller's commit makes it visible.
    await session.commit()
    async with Session() as fresh:
        rows = list((await fresh.execute(select(EmbeddingProfile))).scalars().all())
        assert [row.is_active for row in rows] == [True]


async def test_an_unknown_and_an_unpinned_entry_refuse_in_a3s_order(
    user: User,
    session: AsyncSession,
    pinned_catalog: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusals before anything loads: unknown names the entry, an
    unpinned row names ``NARRE_EMBEDDING_CATALOG``."""
    with pytest.raises(EmbeddingEntryRefusedError) as unknown:
        await provision_catalog_profile(session, OWNER, "nope", name=None)
    assert unknown.value.reason == "unknown"

    unpinned: dict[str, object] = {
        **_PINNED,
        "id": "unpinned-test",
        "files": [{**file, "sha256": "", "bytes": 0} for file in _PINNED["files"]],
    }
    monkeypatch.setenv(
        "NARRE_EMBEDDING_CATALOG",
        str(_catalog_file(tmp_path / "unpinned", [unpinned])),
    )
    with pytest.raises(EmbeddingEntryRefusedError) as refused:
        await provision_catalog_profile(session, OWNER, "unpinned-test", name=None)
    assert refused.value.reason == "unpinned"
    assert "NARRE_EMBEDDING_CATALOG" in str(refused.value)


async def test_an_entry_that_is_not_ready_names_the_state_and_the_files(
    user: User, session: AsyncSession, pinned_catalog: Path, model_directory: Path
) -> None:
    """Nothing under the model directory: the refusal names the state and
    every missing file — the download's own configuration_problems list."""
    with pytest.raises(EmbeddingModelNotReadyError) as refused:
        await provision_catalog_profile(session, OWNER, ENTRY_ID, name=None)
    assert refused.value.state == "absent"
    sentences = "; ".join(refused.value.problems)
    assert "model.onnx" in sentences
    assert "tokenizer.json" in sentences


def test_entry_values_derive_the_snapshot_from_the_entry(pinned_catalog: Path) -> None:
    """The entry, not the user, decides every hashed field; the name is the
    display label with the entry id as the fallback."""
    entry = load_catalog().entries[0]
    revision = next(file.sha256 for file in entry.files if file.path == entry.model_file)
    values = entry_values(entry, None)
    assert values == {
        "name": ENTRY_ID,
        "kind": "onnx",
        "model": ENTRY_ID,
        "model_revision": revision,
        "dimensions": entry.dimensions,
        "normalisation": "l2",
        "prefix_rules": json.dumps(entry.role_rules, sort_keys=True, separators=(",", ":")),
        "language_range": ",".join(entry.languages),
    }
    assert entry_values(entry, "Gemma")["name"] == "Gemma"


def test_the_gate_refuses_a_half_configured_endpoint() -> None:
    """The moved gate keeps its sentences: missing base_url, missing key on a
    remote endpoint, cleartext to a public target — a private target passes."""
    with pytest.raises(EmbeddingProvisionRefusedError) as missing:
        gate_endpoint(base_url=None, has_key=True)
    assert missing.value.fields == ("base_url",)
    assert missing.value.message_for("base_url") == (
        "a half-configured embedding endpoint is refused; missing or unusable: base_url"
    )

    with pytest.raises(EmbeddingProvisionRefusedError) as keyless:
        gate_endpoint(base_url="https://api.vendor.example/v1", has_key=False)
    assert keyless.value.fields == ("api_key",)

    with pytest.raises(EmbeddingProvisionRefusedError) as cleartext:
        gate_endpoint(base_url=PUBLIC_HTTP, has_key=True)
    assert cleartext.value.cleartext_fields == ("base_url",)

    gate_endpoint(base_url=LOCAL, has_key=False)  # local: no key needed


def test_the_gate_refuses_a_keyed_suffix_named_cleartext_endpoint() -> None:
    """A suffix name is no private proof once a key would ride cleartext; a
    private IP literal with a key still passes."""
    with pytest.raises(EmbeddingProvisionRefusedError) as refused:
        gate_endpoint(base_url="http://embed.vendor.lan:8080/v1", has_key=True)
    assert refused.value.cleartext_fields == ("base_url",)

    gate_endpoint(base_url="http://192.168.1.42:8080/v1", has_key=True)


def test_the_gate_keeps_refusing_a_keyless_suffix_named_endpoint_for_the_missing_key() -> None:
    """Unchanged: keyless suffix-remote stays the missing-key refusal."""
    with pytest.raises(EmbeddingProvisionRefusedError) as refused:
        gate_endpoint(base_url="http://embed.vendor.lan:8080/v1", has_key=False)
    assert refused.value.fields == ("api_key",)
    assert refused.value.cleartext_fields == ()
