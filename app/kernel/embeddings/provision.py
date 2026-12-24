"""The profile's provision: the snapshot's hash, the create, the activation.

Small, deliberate moves over :class:`~app.kernel.embeddings.models.EmbeddingProfile`
that the settings service (the surfaces) and the resolver (the read side)
share. Nothing here commits: a caller keeps its transaction — the activation
is one transaction's flip, the create is one request's write, and a refusal
anywhere along the way must leave the stored rows untouched.

``configuration_hash`` is the snapshot's fingerprint (build fact 2): sha256
over kind, model, model revision, dimensions, normalisation, prefix rules
and language range — the fields whose change means "another model, another
generation". The endpoint, the key and the batch size are deliberately
outside it: a rotated key or a tuned batch does not change a vector, so it
must not mint a new profile.

The provision layer beside those moves (plan PR 3 Task 5): the endpoint gate
the settings form and the wizard's provisioning share, the catalogue
activation's core (:func:`provision_catalog_profile` — A3's refusals in
order, the probe *before* every write, create-or-reuse by hash, the
acceptance copy, the stamp, the flip, no commit), and the endpoint path
(:func:`provision_endpoint_profile` — gate, create, activate). The settings
one-click activation commits that outcome and Task 7's wizard provisioning
calls the same function, so the rule is written once.
"""

import hashlib
import json
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

import httpx
from sqlalchemy import func, select, update

from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.catalog import (
    CatalogEntry,
    catalog_entry,
    entry_is_unpinned,
    entry_state,
    manifest_license_accepted_at,
    model_dir,
)
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BATCH_SIZE,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.errors import (
    CLEARTEXT_REFUSAL_TYPE,
    DomainError,
    field_refusal_detail,
    safe_error_text,
)
from app.kernel.network import is_private_endpoint, is_strict_private_endpoint
from app.kernel.secrets import (
    PROBE_KEY_STORE_REMEDY,
    NoKeyStoreError,
    can_store_key,
)
from app.kernel.vendor import needs_api_key

if TYPE_CHECKING:
    from pathlib import Path
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

PROBE_TEXT = "A short sentence for the connection test."
"""The one short text every probe embeds: wide enough to answer, cheap enough
to run on a phone-sized endpoint."""


def configuration_hash(
    *,
    kind: str,
    model: str,
    model_revision: str | None,
    dimensions: int | None,
    normalisation: str,
    prefix_rules: str,
    language_range: str,
) -> str:
    """The snapshot's sha256, over the canonical JSON of the named fields.

    The field order is the amendment's — kind, model, model revision,
    dimensions, normalisation, prefix rules, language range — and the JSON
    is compact, so the same configuration always hashes the same bytes and
    two rows of one entry collide into one profile. ``None`` hashes as
    ``null``: an endpoint profile without a reported revision is as much a
    snapshot as an onnx row with its pin.
    """
    canonical = json.dumps(
        {
            "kind": kind,
            "model": model,
            "model_revision": model_revision,
            "dimensions": dimensions,
            "normalisation": normalisation,
            "prefix_rules": prefix_rules,
            "language_range": language_range,
        },
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def create_profile(
    session: AsyncSession, user_id: UUID, values: dict[str, object]
) -> EmbeddingProfile:
    """The user's new profile row, flushed but not committed.

    ``values`` carries the column values the caller means to store; the
    hash is computed here from exactly the hashed fields, so a caller
    cannot mint a row whose fingerprint disagrees with its columns. The
    caller keeps the transaction — the settings service commits, the
    catalogue activation commits with the switch.
    """
    fields = dict(values)
    digest = configuration_hash(
        kind=str(fields["kind"]),
        model=str(fields["model"]),
        model_revision=fields.get("model_revision"),  # type: ignore[arg-type]
        dimensions=fields.get("dimensions"),  # type: ignore[arg-type]
        normalisation=str(fields.get("normalisation", "")),
        prefix_rules=str(fields.get("prefix_rules", "")),
        language_range=str(fields.get("language_range", "")),
    )
    profile = EmbeddingProfile(user_id=user_id, configuration_hash=digest, **fields)  # type: ignore[arg-type]
    session.add(profile)
    await session.flush()
    return profile


async def profile_for_hash(
    session: AsyncSession, user_id: UUID, digest: str
) -> EmbeddingProfile | None:
    """The user's profile with this exact snapshot fingerprint, or ``None``.

    The catalogue activation's reuse lookup (A3): an entry whose snapshot
    hash matches an existing row reuses that row instead of minting a
    duplicate. The hash covers the hashed fields only, so a renamed or
    re-keyed profile of the same configuration is still found — and a
    moved catalog pin hashes differently, by design, because it is another
    snapshot.
    """
    return await session.scalar(
        select(EmbeddingProfile).where(
            EmbeddingProfile.user_id == user_id,
            EmbeddingProfile.configuration_hash == digest,
        )
    )


async def activate(session: AsyncSession, user_id: UUID, profile: EmbeddingProfile) -> int:
    """Flip the user's active row to ``profile``; answer the stale count.

    Old-false before new-true, so the partial unique index never sees two
    active rows; the whole move stays inside the caller's transaction, and
    the answer is the count of the user's documents outside the new
    generation — every NULL (environment-embedded) row and every row of
    another profile. The caller commits; nothing here does.
    """
    await session.execute(
        update(EmbeddingProfile)
        .where(EmbeddingProfile.user_id == user_id, EmbeddingProfile.id != profile.id)
        .values(is_active=False)
    )
    profile.is_active = True
    stale: int | None = await session.scalar(
        select(func.count())
        .select_from(Document)
        .where(
            Document.user_id == user_id,
            Document.embedding_profile_id.is_distinct_from(profile.id),
        )
    )
    return stale or 0


async def active_generation(session: AsyncSession, user_id: UUID) -> UUID | None:
    """The active profile's id — the generation retrieval filters by.

    ``None`` is the environment's generation: no profile is active, so the
    documents that matter are the NULL-stamped ones.
    """
    return await session.scalar(
        select(EmbeddingProfile.id).where(
            EmbeddingProfile.user_id == user_id, EmbeddingProfile.is_active
        )
    )


def _missing_field(field: str) -> str:
    """The refusal sentence for a field that is absent or unusable as a URL."""
    return f"a half-configured embedding endpoint is refused; missing or unusable: {field}"


def _cleartext_message(*, has_key: bool) -> str:
    """The scheme refusal for a public target, naming the actual consequence."""
    consequence = (
        "plain http is cleartext and would carry the API key unprotected"
        if has_key
        else "plain http is cleartext"
    )
    return (
        "an embedding endpoint at a non-local endpoint refuses http://: "
        f"{consequence}; use an https:// base_url, or an endpoint on this "
        "machine or in your local network"
    )


class EmbeddingProvisionRefusedError(DomainError, ValueError):
    """The gate refuses this create, update or probe; ``fields`` names the columns.

    Same shape as the language-model provision's refusal: ``field_messages``
    names a field's own reason when the shared sentence would be wrong for
    it, and ``cleartext_fields`` marks the fields whose refusal is the
    cleartext scheme rule — the router gives them the machine-readable
    detail type.
    """

    status = 422

    def __init__(
        self,
        fields: tuple[str, ...],
        message: str,
        *,
        field_messages: dict[str, str] | None = None,
        cleartext_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.fields = fields
        self.field_messages = field_messages or {}
        self.cleartext_fields = cleartext_fields

    def message_for(self, field: str) -> str:
        """The refusal to show for one field; the shared sentence when it has none."""
        return self.field_messages.get(field, str(self))

    def type_for(self, field: str) -> str:
        """The 422 detail type for one field; the cleartext rule has its own."""
        return CLEARTEXT_REFUSAL_TYPE if field in self.cleartext_fields else "value_error"

    def response_detail(self) -> list[dict[str, object]]:
        return field_refusal_detail(self.fields, self.message_for, self.type_for)


def gate_endpoint(*, base_url: str | None, has_key: bool) -> None:
    """Refuse an endpoint configuration that could never answer, naming the fields.

    The provider service's locality rules, one rule for the embedding
    endpoint too: the row *is* the endpoint, so a missing ``base_url`` is
    refused; a remote endpoint needs an ``api_key`` (a local server may
    answer without one); and an ``https://`` endpoint is required whenever
    the key would cross the network — except to a private target, where
    plain http is the normal homelab layout; once a key is carried, only a
    private literal or an exact local name spares http (the strict
    predicate in :mod:`app.kernel.network`), never a homelab suffix alone.
    A present but unsupported
    scheme keeps the missing-field wording, and so does a scheme without an
    authority.
    """
    messages: dict[str, str] = {}
    cleartext_fields: list[str] = []
    if not base_url:
        messages["base_url"] = _missing_field("base_url")
    elif needs_api_key(base_url):
        if not has_key:
            messages["api_key"] = _missing_field("api_key")
        url = httpx.URL(base_url)
        if not url.host:
            messages["base_url"] = _missing_field("base_url")
        elif url.scheme == "http":
            private = (
                is_strict_private_endpoint(url.host) if has_key else is_private_endpoint(url.host)
            )
            if not private:
                messages["base_url"] = _cleartext_message(has_key=has_key)
                cleartext_fields.append("base_url")
        elif url.scheme != "https":
            messages["base_url"] = _missing_field("base_url")
    if messages:
        raise EmbeddingProvisionRefusedError(
            tuple(messages),
            "; ".join(messages.values()),
            field_messages=messages,
            cleartext_fields=tuple(cleartext_fields),
        )


class EmbeddingEntryRefusedError(DomainError):
    """A catalog entry the activation refuses before anything loads.

    ``reason`` is the download's own closed set this path shares —
    ``"unknown"`` maps to the scoped 404, ``"unpinned"`` to the 422 that
    names ``NARRE_EMBEDDING_CATALOG`` — and ``message`` is the same sentence
    the download refuses with, so the catalog speaks with one voice.
    """

    def __init__(self, message: str, *, reason: Literal["unknown", "unpinned"]) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason

    @property
    def status(self) -> int:  # pyright: ignore[reportIncompatibleVariableOverride]
        return 404 if self.reason == "unknown" else 422

    def response_detail(self) -> str:
        return self.message


class EmbeddingLicenseMissingError(DomainError, RuntimeError):
    """A licence-accepting entry whose manifest records no acceptance.

    ``license_id`` names the licence the card must offer the checkbox for;
    the acceptance lives only in the manifest — the download that recorded
    it is the fix, exactly as the listing's licence mark reads it.
    """

    status = 422

    def __init__(self, license_id: str, message: str) -> None:
        super().__init__(message)
        self.license_id = license_id

    def response_detail(self) -> dict[str, object]:
        return {"detail": str(self), "license_id": self.license_id}


class EmbeddingModelNotReadyError(DomainError, RuntimeError):
    """The entry's install is not ``ready``; ``state`` and ``problems`` name it.

    ``problems`` is the download's own ``configuration_problems`` list — one
    sentence per missing file or manifest fault — so the 409 names the state
    and every missing file, never a bare word.
    """

    status = 409

    def __init__(self, state: str, problems: Sequence[str], message: str) -> None:
        super().__init__(message)
        self.state = state
        self.problems = tuple(problems)

    def response_detail(self) -> dict[str, object]:
        return {
            "detail": str(self),
            "state": self.state,
            "problems": list(self.problems),
        }


class EmbeddingProbeFailedError(DomainError, RuntimeError):
    """The activation's probe failed: a fixed safe sentence is the answer."""

    status = 422


@dataclass(frozen=True)
class ProvisionOutcome:
    """What a catalogue provision answered: the profile and its two counts.

    The activation's caller commits, then carries the answer to its
    surface — ``stale_documents`` is the face the section shows, the
    re-embed is the user's next click.
    """

    profile: EmbeddingProfile
    stale_documents: int
    embedded_documents: int


def entry_values(entry: CatalogEntry, name: str | None) -> dict[str, object]:
    """The snapshot values an entry mints: the entry, not the user, decides.

    The optional ``name`` is the display label (the web sends the localised
    card name, the entry id is the fallback); every hashed field is the
    entry's own — kind ``onnx``, the entry id, the graph file's pinned
    sha256, the dimensions, the normalisation rule, the role prefixes as
    canonical JSON and the language range — so two activations of one entry
    collide into one profile by hash, and a pin change is another snapshot.
    """
    revision = next(file.sha256 for file in entry.files if file.path == entry.model_file)
    return {
        "name": name or entry.id,
        "kind": "onnx",
        "model": entry.id,
        "model_revision": revision,
        "dimensions": entry.dimensions,
        "normalisation": "l2" if entry.normalize else "",
        "prefix_rules": json.dumps(entry.role_rules, sort_keys=True, separators=(",", ":")),
        "language_range": ",".join(entry.languages),
    }


def _refused_entry(entry_id: str) -> tuple[CatalogEntry, Path, datetime | None]:
    """The activation's refusals in A3's order, before anything loads.

    One prefix, two callers: the catalogue probe door runs it before its
    one-text check, and :func:`provision_catalog_profile` runs it before
    its write. An unknown entry is the scoped 404, an unpinned entry names
    ``NARRE_EMBEDDING_CATALOG``, a licence-accepting entry whose manifest
    records no acceptance names the licence, and a state that is not
    ``ready`` names the state and every missing file. The answer carries
    the verified entry, its model directory and the manifest's acceptance
    — read unconditionally, so a reused profile does not lose it to a bare
    re-activation; only a licence-accepting entry *refuses* on its absence.
    """
    entry = catalog_entry(entry_id)
    if entry is None:
        raise EmbeddingEntryRefusedError(
            f"the catalog carries no entry named {entry_id}", reason="unknown"
        )
    if entry_is_unpinned(entry):
        raise EmbeddingEntryRefusedError(
            f"entry {entry.id} is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row",
            reason="unpinned",
        )
    directory = model_dir()
    accepted = manifest_license_accepted_at(entry, directory)
    if entry.license_requires_acceptance and accepted is None:
        raise EmbeddingLicenseMissingError(
            entry.license_id,
            f"entry {entry.id} is licensed under {entry.license_id};"
            " the licence must be accepted before the activation",
        )
    state = entry_state(entry, directory)
    if state != "ready":
        problems = OnnxEmbeddingProvider(entry, directory).configuration_problems()
        raise EmbeddingModelNotReadyError(
            state,
            problems,
            f"entry {entry.id} is {state}, not ready: {'; '.join(problems) or state}",
        )
    return entry, directory, accepted


async def _load_and_embed(entry: CatalogEntry, directory: Path) -> None:
    """The probe's own act: load the model and embed one short text.

    A file that cannot load, a missing file or a wrong graph output is
    a safe refusal — our own marked sentence or the fixed fallback, never
    raw library text; the caller has written nothing yet, so the
    previously active profile stays exactly as it was.
    """
    provider = OnnxEmbeddingProvider(entry, directory)
    failure: Exception | None = None
    try:
        await provider.embed([PROBE_TEXT])
    except Exception as caught:
        failure = caught
    if failure is not None:
        raise EmbeddingProbeFailedError(
            safe_error_text(failure, fallback="the embedding model could not be probed")
        ) from None


async def probe_catalog_entry(entry_id: str) -> CatalogEntry:
    """The activation's own check, by value — the catalogue probe door.

    The refusals run first (:func:`_refused_entry`, the exact sequence the
    activation runs), then the model loads and embeds one short text —
    nothing is stored: no row, no stamp, no keyring write. The answer is
    the verified entry, whose ``dimensions`` the by-value answer carries
    beside the latency. A failed check raises the activation's own
    refusals and :class:`EmbeddingProbeFailedError` with a fixed safe
    sentence.
    """
    entry, directory, _accepted = _refused_entry(entry_id)
    await _load_and_embed(entry, directory)
    return entry


async def probe_endpoint(
    *, base_url: str, api_key: str, model: str, dimensions: int | None = None
) -> str | None:
    """One short embed against the endpoint by value — nothing stored.

    The provisioning re-prove for the endpoint branch (spec §5.6: the
    wizard proved it, the server says so too): the gate runs first — the
    same refusal the create answers with — then the key store stands
    guard, and one short text goes to the endpoint the form names. A
    carried key with no store raises :class:`NoKeyStoreError` — the named
    error the setup surface maps to its 503 (call 14: provisioning keeps
    the store as the race guard); the settings probe door answers its own
    200 ``{ok: false, error: remedy}`` and never runs through here. A red
    endpoint is a safe sentence, carried as data: our own marked sentence
    or the fixed fallback, never raw transport or parse text.
    """
    resolved = base_url.rstrip("/") if base_url else None
    gate_endpoint(base_url=resolved, has_key=bool(api_key))
    if api_key and not can_store_key():
        raise NoKeyStoreError(PROBE_KEY_STORE_REMEDY)
    provider = OpenAICompatibleEmbeddingProvider(
        OpenAIEmbeddingSettings(
            base_url=resolved or "",
            model=model,
            api_key=api_key,
            dimensions=dimensions,
            batch_size=DEFAULT_BATCH_SIZE,
        )
    )
    failure: Exception | None = None
    try:
        await provider.embed([PROBE_TEXT])
    except Exception as caught:
        failure = caught
    if failure is not None:
        return safe_error_text(failure, fallback="the embedding endpoint failed the probe")
    return None


async def provision_catalog_profile(
    session: AsyncSession, user_id: UUID, entry_id: str, *, name: str | None
) -> ProvisionOutcome:
    """The catalogue activation's core, in A3's order — and never a commit.

    The refusals run before anything loads and the probe — load and one
    short text — runs *before* anything is written, so a failure leaves
    the previous profile active and unstamped. Only on success does the
    caller's transaction create-or-reuse by ``configuration_hash``, copy
    the manifest's acceptance onto the profile, stamp the passed check and
    flip the active row old-false before new-true — the flip the caller
    commits with everything else.
    """
    entry, directory, accepted = _refused_entry(entry_id)
    values = entry_values(entry, name)
    digest = configuration_hash(
        kind=str(values["kind"]),
        model=str(values["model"]),
        model_revision=values["model_revision"],  # type: ignore[arg-type]
        dimensions=values["dimensions"],  # type: ignore[arg-type]
        normalisation=str(values["normalisation"]),
        prefix_rules=str(values["prefix_rules"]),
        language_range=str(values["language_range"]),
    )
    # The probe precedes every write: a failed probe finds no row to
    # leave half-created, and the previously active profile stays
    # active and unstamped.
    await _load_and_embed(entry, directory)
    profile = await profile_for_hash(session, user_id, digest)
    if profile is None:
        profile = await create_profile(session, user_id, values)

    # The switch, one transaction: the manifest's acceptance, the passed
    # check's stamp, the flip old-false before new-true.
    profile.license_accepted_at = accepted
    profile.last_checked_at = datetime.now(UTC)
    profile.last_check_ok = True
    stale = await activate(session, user_id, profile)
    return ProvisionOutcome(
        profile=profile,
        stale_documents=stale,
        embedded_documents=await embedded_documents(session, user_id, profile.id),
    )


async def provision_endpoint_profile(
    session: AsyncSession, user_id: UUID, values: dict[str, object]
) -> EmbeddingProfile:
    """The endpoint path's provision: gate, create, activate — never a commit.

    ``values`` carries the profile's column values as the create form fills
    them; the gate vets the endpoint (the normalized ``base_url`` is what
    the row stores) before anything is written, and the profile is born the
    active generation — the caller commits the create and the flip together.
    The key, if ``values`` carries one, is the caller's two-tier write: the
    keyring entry names the flushed row's id, so the storing order and the
    failed-commit erase stay with the transaction's owner.
    """
    values = dict(values)
    carried_key = str(values.pop("api_key", "") or "")
    base_url = values.get("base_url")
    base_url = base_url.rstrip("/") if isinstance(base_url, str) and base_url else None
    gate_endpoint(base_url=base_url, has_key=bool(carried_key))
    # The plaintext never reaches the column: the key is the caller's
    # two-tier write (store_key on the flushed row), exactly as the
    # settings create orders it.
    profile = await create_profile(session, user_id, {**values, "base_url": base_url})
    await activate(session, user_id, profile)
    return profile


async def embedded_documents(session: AsyncSession, user_id: UUID, profile_id: UUID) -> int:
    """The user's documents that embed with one profile — the guards' count.

    The one count the activation's outcome answers and the settings
    surface's guards refuse with: a document no profile embeds with is
    outside every count, and the user scope is the rule's own.
    """
    count = await session.scalar(
        select(func.count())
        .select_from(Document)
        .where(
            Document.user_id == user_id,
            Document.embedding_profile_id == profile_id,
        )
    )
    return int(count or 0)
