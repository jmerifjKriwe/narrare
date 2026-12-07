"""The embedding profile service: the snapshot's gates, the stamp, the activation.

The row is a snapshot (spec §5.4): the hashed columns are immutable at the
write gate — a changed model is a new profile, because the vectors already
stored answer the old one — while name, key and base URL stay editable. The
endpoint gate copies the provider service's URL locality rules: a remote
endpoint needs a key, and a key never crosses plain http except to a private
target, where a model server in the user's own network speaks http as the
normal homelab layout. The keyring write follows the provider ordering:
``save_key`` on the flushed row, ``erase_key`` when a later commit fails, so
no orphaned secret survives a failed save and no visible row points at a key
that was never written.

The stamp (A6) is one check's truth: ``POST …/{id}/test`` stores
``last_checked_at`` / ``last_check_ok`` in the same transaction as its
answer, a failure included — the last attempt overwrites. The by-value probe
stores nothing. The catalogue card's activation (A3) refuses in the order a
caller can act on — unknown entry, unpinned entry, unaccepted licence, a
state that is not ``ready`` — then probes the model with one short text
*before* anything is written, finds an existing profile by
``configuration_hash`` instead of minting a duplicate, and finally flips and
stamps in one transaction. The call never starts a job: the stale count in
its answer is the face the section shows, the re-embed is the user's next
click.

No side effect beyond the request's own transaction: each method commits once.
"""

import contextlib
import ipaddress
import json
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import TYPE_CHECKING, Literal
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.catalog_service import manifest_license_accepted_at
from app.capabilities.settings.providers_service import CLEARTEXT_REFUSAL_TYPE
from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.catalog import (
    CatalogEntry,
    catalog_entry,
    entry_is_unpinned,
    entry_state,
    model_dir,
)
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BATCH_SIZE,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.embeddings.provision import (
    activate,
    configuration_hash,
    create_profile,
    profile_for_hash,
)
from app.kernel.secrets import NoKeyStoreError, erase_key, load_key, save_key
from app.kernel.vendor import needs_api_key

if TYPE_CHECKING:
    from pathlib import Path

    from app.capabilities.settings.schemas import EmbeddingProfileCreate, EmbeddingProfileUpdate
    from app.kernel.embeddings.contract import EmbeddingProvider

ENDPOINT_KIND = "openai-compatible"
"""The one kind a create or a probe may name: an onnx profile is born by
activating a catalog entry, never by the form."""

SNAPSHOT_FIELDS: tuple[str, ...] = (
    "kind",
    "model",
    "model_revision",
    "dimensions",
    "normalisation",
    "prefix_rules",
    "language_range",
    "configuration_hash",
)
"""The columns a patch may never carry: the snapshot's identity, in the
amendment's order. A change to any of them is another profile, so the write
gate refuses by name instead of silently moving a generation."""

PROBE_TEXT = "A short sentence for the connection test."
"""The one short text every probe embeds: wide enough to answer, cheap enough
to run on a phone-sized endpoint."""

_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
"""The address blocks a model server in the user's own network lives in.
Copied from the provider service: one locality rule for every saved endpoint,
so the two forms cannot drift."""

_PRIVATE_NAME_SUFFIXES = (".lan", ".local", ".internal", ".home.arpa")
"""The name endings a homelab DNS uses; matched on a label boundary, folded."""


def _is_private_endpoint(host: str | None) -> bool:
    """Whether ``host`` is a private target the cleartext rule spares.

    The provider service's own predicate, copied verbatim: address literals
    against the explicit blocks, names against the homelab suffixes, and no
    DNS resolution — a validator must not gain a network side effect in the
    request path.
    """
    if not host:
        return False
    name = host.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return any(name == suffix[1:] or name.endswith(suffix) for suffix in _PRIVATE_NAME_SUFFIXES)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        # ``::ffff:192.168.1.1`` is the same host as its IPv4 spelling; unwrap
        # it before the block comparison so the homelab form is not "public".
        address = address.ipv4_mapped
    return any(
        address.version == network.version and address in network for network in _PRIVATE_NETWORKS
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


class EmbeddingProfileNotFoundError(LookupError):
    """No embedding profile of the user's carries the id."""


class EmbeddingProfileRefusedError(ValueError):
    """The gate refuses this create, update or probe; ``fields`` names the columns.

    Same shape as the provider service's refusal: ``field_messages`` names a
    field's own reason when the shared sentence would be wrong for it, and
    ``cleartext_fields`` marks the fields whose refusal is the cleartext
    scheme rule — the router gives them the machine-readable detail type.
    """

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


class EmbeddingSnapshotRefusedError(ValueError):
    """A hashed column in a patch body; ``field`` names it.

    The snapshot's own refusal, not a field-list one: exactly one column was
    attacked, and the answer names it alone so the row's note can quote the
    rule — a profile is a snapshot, the changed model is a new profile.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


class EmbeddingProfileInUseError(RuntimeError):
    """Documents still embed with this profile; ``count`` names how many."""

    def __init__(self, count: int, message: str) -> None:
        super().__init__(message)
        self.count = count


class EmbeddingProfileActiveError(RuntimeError):
    """The profile is active: activate another profile before this write."""


class EmbeddingEntryRefusedError(Exception):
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


class EmbeddingLicenseMissingError(RuntimeError):
    """A licence-accepting entry whose manifest records no acceptance.

    ``license_id`` names the licence the card must offer the checkbox for;
    the acceptance lives only in the manifest — the download that recorded
    it is the fix, exactly as the listing's licence mark reads it.
    """

    def __init__(self, license_id: str, message: str) -> None:
        super().__init__(message)
        self.license_id = license_id


class EmbeddingModelNotReadyError(RuntimeError):
    """The entry's install is not ``ready``; ``state`` and ``problems`` name it.

    ``problems`` is the download's own ``configuration_problems`` list — one
    sentence per missing file or manifest fault — so the 409 names the state
    and every missing file, never a bare word.
    """

    def __init__(self, state: str, problems: Sequence[str], message: str) -> None:
        super().__init__(message)
        self.state = state
        self.problems = tuple(problems)


class EmbeddingProbeFailedError(RuntimeError):
    """The activation's probe failed: the provider's own sentence is the answer."""


@dataclass(frozen=True)
class ActivationResult:
    """What the card's click answered: the profile and its two counts."""

    profile: EmbeddingProfile
    stale_documents: int
    embedded_documents: int


@dataclass(frozen=True)
class TestOutcome:
    """One probe's facts, before the caller decides what to store."""

    ok: bool
    dimension: int | None
    latency_ms: int
    error: str | None


def _endpoint_gate(*, base_url: str | None, has_key: bool) -> None:
    """Refuse an endpoint configuration that could never answer, naming the fields.

    The provider service's locality rules, copied for the embedding endpoint:
    the row *is* the endpoint, so a missing ``base_url`` is refused; a remote
    endpoint needs an ``api_key`` (a local server may answer without one);
    and an ``https://`` endpoint is required whenever the key would cross the
    network — except to a private target, where plain http is the normal
    homelab layout. A present but unsupported scheme keeps the missing-field
    wording, and so does a scheme without an authority.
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
            if not _is_private_endpoint(url.host):
                messages["base_url"] = _cleartext_message(has_key=has_key)
                cleartext_fields.append("base_url")
        elif url.scheme != "https":
            messages["base_url"] = _missing_field("base_url")
    if messages:
        raise EmbeddingProfileRefusedError(
            tuple(messages),
            "; ".join(messages.values()),
            field_messages=messages,
            cleartext_fields=tuple(cleartext_fields),
        )


class EmbeddingService:
    """The embedding profile invariants over the kernel's provision helpers.

    The kernel owns the moves (:mod:`app.kernel.embeddings.provision`): the
    hash, the create, the flip. This service owns the gates and the commit —
    the caller-visible unit of work is always one transaction here.
    """

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        """Bind profile operations to this user's session."""
        self.session = session
        self.user_id = user_id

    async def list(self) -> list[tuple[EmbeddingProfile, int]]:
        """The user's profiles, the active row first, with their document counts.

        ``embedded_documents`` is one grouped count over the user's
        documents (build fact 7), never a per-row query — and a profile no
        document embeds with answers 0, not a guessed number.
        """
        rows = (
            (
                await self.session.execute(
                    select(EmbeddingProfile)
                    .where(EmbeddingProfile.user_id == self.user_id)
                    .order_by(
                        EmbeddingProfile.is_active.desc(),
                        EmbeddingProfile.created_at,
                        EmbeddingProfile.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        counts: dict[UUID | None, int] = dict(
            (
                await self.session.execute(
                    select(Document.embedding_profile_id, func.count())
                    .where(
                        Document.user_id == self.user_id,
                        Document.embedding_profile_id.is_not(None),
                    )
                    .group_by(Document.embedding_profile_id)
                )
            ).all()
        )
        return [(profile, counts.get(profile.id, 0)) for profile in rows]

    async def create(self, payload: EmbeddingProfileCreate) -> EmbeddingProfile:
        """Store one endpoint profile; the key goes to the best tier.

        The gate vets the endpoint before anything is written; the keyring
        write runs on the flushed row so a key tier that fails there aborts
        before anything a reader could see is committed, and a commit that
        fails after the write rolls the keyring write back with
        ``erase_key`` — the provider service's ordering, unchanged.
        """
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        _endpoint_gate(base_url=base_url, has_key=bool(payload.api_key))
        profile = await create_profile(
            self.session,
            self.user_id,
            {
                "name": payload.name,
                "kind": payload.kind,
                "base_url": base_url,
                "model": payload.model,
                "dimensions": payload.dimensions,
                "normalisation": "",
                "prefix_rules": "",
                "language_range": "",
                "batch_size": None,
            },
        )
        column, hint = self._store_key(profile.id, payload.api_key)
        if hint is not None:
            profile.api_key = column
            profile.api_key_hint = hint
        try:
            await self.session.commit()
        except Exception:
            # The keyring write already happened; roll it back so a failed
            # commit leaves no orphaned secret behind a row that never landed.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(profile.id)
            await self.session.rollback()
            raise
        return profile

    async def update(
        self, profile_id: UUID, payload: EmbeddingProfileUpdate
    ) -> tuple[EmbeddingProfile, int]:
        """Apply the patch; an absent or empty ``api_key`` keeps the stored one.

        A hashed column in the body is the snapshot's refusal, named by
        field, and so is any other field the patch does not carry — silence
        would answer 200 while changing nothing, which hides the client's
        bug. An ``onnx`` profile has no endpoint and stores no key, so a
        body that carries ``base_url`` or ``api_key`` at one is refused by
        field, the same rule in reverse: the row must never store a
        credential it can never read. The gate runs on the patched endpoint
        with the stored key taken into account, the way the provider patch
        does — redirecting a stored credential to a cleartext endpoint is
        refused here too, and the stored ``base_url`` is the normalized
        form the gate computed. ``is_active: true`` flips old-false before
        new-true and probes nothing (the stamp stays whatever the last test
        wrote); ``false`` is refused with the document count while
        documents embed here. The answer carries the row and its document
        count.
        """
        profile = await self._owned(profile_id)
        extra = payload.model_extra or {}
        for field in SNAPSHOT_FIELDS:
            if field in extra:
                raise EmbeddingSnapshotRefusedError(
                    field,
                    f"{field} is part of the profile's snapshot and cannot change;"
                    " create a new profile for another configuration",
                )
        unknown = next((field for field in extra if field not in SNAPSHOT_FIELDS), None)
        if unknown is not None:
            raise EmbeddingProfileRefusedError(
                (unknown,),
                f"{unknown} is not a field an embedding profile's patch carries;"
                " name, base_url, api_key and is_active are the editable ones",
            )
        set_fields = payload.model_fields_set
        # An explicitly carried null or empty api_key means keep — it is not
        # a key field for the snapshot gate below (value-blind `in
        # set_fields` would refuse the keep on an onnx profile); only a
        # non-empty carried string is.
        carried = set_fields - ({"api_key"} if not payload.api_key else set())
        if profile.kind != ENDPOINT_KIND:
            keyed = [field for field in ("api_key", "base_url") if field in carried]
            if keyed:
                raise EmbeddingProfileRefusedError(
                    tuple(keyed),
                    "an onnx profile has no endpoint and stores no key;"
                    f" {', '.join(keyed)} belongs to an endpoint profile",
                )
        if "name" in set_fields and payload.name is None:
            raise EmbeddingProfileRefusedError(
                ("name",), "an embedding profile name cannot be cleared"
            )

        base_url = (
            (payload.base_url.rstrip("/") if payload.base_url else None)
            if "base_url" in set_fields
            else profile.base_url
        )
        if profile.kind == ENDPOINT_KIND:
            stored_a_key = bool(profile.api_key) or profile.api_key_hint is not None
            _endpoint_gate(base_url=base_url, has_key=bool(payload.api_key) or stored_a_key)
        if payload.is_active is True:
            # The flip the profile row's own door offers: no probe, no stamp.
            await activate(self.session, self.user_id, profile)
        elif payload.is_active is False:
            count = await self._document_count(profile.id)
            if count:
                raise EmbeddingProfileInUseError(
                    count,
                    f"{count} documents still embed with this profile;"
                    " point them at another profile before deactivating it",
                )
            profile.is_active = False

        prior_column = profile.api_key
        prior_plaintext: str | None = None
        if prior_column:
            with contextlib.suppress(Exception):
                prior_plaintext = load_key(profile.id, prior_column)
        elif profile.api_key_hint is not None:
            # The keychain tier: the column is empty and the credential
            # lives in the keychain entry the save below is about to
            # overwrite. Capture it now — after the overwrite, the
            # failed-commit restore could not put it back, and a failed
            # commit must not leave the profile keyless.
            with contextlib.suppress(Exception):
                prior_plaintext = load_key(profile.id, "")
        if "name" in set_fields and payload.name is not None:
            profile.name = payload.name
        if "base_url" in set_fields:
            # The normalized spelling, never the payload's raw one.
            profile.base_url = base_url
        await self.session.flush()
        if payload.api_key:
            column, hint = self._store_key(profile.id, payload.api_key)
            profile.api_key = column
            profile.api_key_hint = hint
        try:
            await self.session.commit()
        except Exception:
            # A new key was already written to the keyring; roll it back and
            # restore the prior credential so a failed commit does not leave
            # the profile keyless. The ciphertext tier needs no restore — its
            # credential sits in the row, which the failed commit never
            # changed — but the keychain entry the save overwrote is put
            # back from the captured plaintext, whichever tier held it.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(profile.id)
                if prior_plaintext is not None:
                    with contextlib.suppress(Exception):
                        save_key(profile.id, prior_plaintext)
            await self.session.rollback()
            raise
        return profile, await self._document_count(profile.id)

    async def delete(self, profile_id: UUID) -> None:
        """Remove a profile no document embeds with and that is not active.

        The active row is refused first — deactivation is the user's own
        move — then the document count: a generation deletion would erase.
        The flush is the refusal point before the keychain is touched: the
        database's RESTRICT is the atomic backstop behind the count, and a
        key-store failure at the erase still prevents the delete.
        """
        profile = await self._owned(profile_id)
        if profile.is_active:
            raise EmbeddingProfileActiveError(
                "the profile is active; activate another profile before deleting it"
            )
        count = await self._document_count(profile.id)
        if count:
            raise EmbeddingProfileInUseError(
                count,
                f"{count} documents still embed with this profile;"
                " point them at another profile before deleting it",
            )
        await self.session.delete(profile)
        await self.session.flush()
        try:
            erase_key(profile.id)
        except NoKeyStoreError:
            raise
        except Exception as failure:
            raise NoKeyStoreError(f"the key store failed while erasing: {failure}") from failure
        await self.session.commit()

    async def test(self, profile_id: UUID) -> TestOutcome:
        """One short probe through the profile's own configuration, stamped.

        The outcome is data, not a status: a dead endpoint, a refused key, a
        missing model file or a lost keychain is a failed test that names why.
        The stamp always rides the answer's transaction — a failure
        overwrites an older success (A6), because the stamp is one check's
        truth, not a health claim.
        """
        profile = await self._owned(profile_id)
        outcome = await self._probe_profile(profile)
        profile.last_checked_at = datetime.now(UTC)
        profile.last_check_ok = outcome.ok
        await self.session.commit()
        return outcome

    async def probe(self, payload: EmbeddingProfileCreate) -> TestOutcome:
        """The form's probe: by value, stores nothing.

        The gate vets the configuration first — a probe that could never
        answer is a refusal naming the field — then one short text goes to
        the endpoint the form names. No row, no stamp, no keyring write: the
        key travels in the request only.
        """
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        _endpoint_gate(base_url=base_url, has_key=bool(payload.api_key))
        assert base_url is not None  # the gate refuses the absence above
        provider = OpenAICompatibleEmbeddingProvider(
            OpenAIEmbeddingSettings(
                base_url=base_url,
                model=payload.model,
                api_key=payload.api_key,
                dimensions=payload.dimensions,
                batch_size=DEFAULT_BATCH_SIZE,
            )
        )
        started = monotonic()
        try:
            vectors = await provider.embed([PROBE_TEXT])
        except Exception as failure:
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=str(failure),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )

    async def activate_entry(self, entry_id: str, name: str | None) -> ActivationResult:
        """The card's one-click activation, in A3's order, and never a job.

        The refusals run before anything loads: an unknown entry is the
        scoped 404, an unpinned entry names ``NARRE_EMBEDDING_CATALOG``, a
        licence-accepting entry whose manifest records no acceptance names
        the licence, and a state that is not ``ready`` names the state and
        every missing file. Then the probe — load and one short text — runs
        *before* anything is written, so a failure leaves the previous
        profile active and unstamped. Only on success does one transaction
        create-or-reuse by ``configuration_hash``, copy the manifest's
        acceptance onto the profile, stamp the passed check and flip the
        active row old-false before new-true.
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
        # The manifest's acceptance is read unconditionally: a non-gated
        # entry's download records an acceptance whenever the request
        # carried one, and a reused profile must not lose it to a bare
        # re-activation. Only a licence-accepting entry *refuses* on its
        # absence — the gate A3 names.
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

        values = self._entry_values(entry, name)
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
        await self._probe_entry(entry, directory)
        profile = await profile_for_hash(self.session, self.user_id, digest)
        if profile is None:
            profile = await create_profile(self.session, self.user_id, values)

        # The switch, one transaction: the manifest's acceptance, the passed
        # check's stamp, the flip old-false before new-true.
        profile.license_accepted_at = accepted
        profile.last_checked_at = datetime.now(UTC)
        profile.last_check_ok = True
        stale = await activate(self.session, self.user_id, profile)
        await self.session.commit()
        return ActivationResult(
            profile=profile,
            stale_documents=stale,
            embedded_documents=await self._document_count(profile.id),
        )

    def _entry_values(self, entry: CatalogEntry, name: str | None) -> dict[str, object]:
        """The snapshot values an entry mints: the entry, not the user, decides.

        The body's optional ``name`` is the display label (the web sends the
        localised card name, the entry id is the fallback); every hashed
        field is the entry's own — kind ``onnx``, the entry id, the graph
        file's pinned sha256, the dimensions, the normalisation rule, the
        role prefixes as canonical JSON and the language range — so two
        activations of one entry collide into one profile by hash.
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

    @staticmethod
    async def _probe_entry(entry: CatalogEntry, directory: Path) -> None:
        """Load the entry's model and embed one short text — nothing stored.

        A file that cannot load, a missing file or a wrong graph output is
        the provider's own sentence as the refusal; the caller has written
        nothing yet, so the previously active profile stays exactly as it
        was. ``directory`` is the model directory the provider reads its
        files under.
        """
        provider = OnnxEmbeddingProvider(entry, directory)
        try:
            await provider.embed([PROBE_TEXT])
        except Exception as failure:
            raise EmbeddingProbeFailedError(str(failure)) from failure

    async def _probe_profile(self, profile: EmbeddingProfile) -> TestOutcome:
        """One short probe through a stored row's configuration, unstamped.

        An ``onnx`` row runs its pin-checked entry, an endpoint row its
        endpoint; a stored ``fake`` — or any kind no adapter knows — serves
        nothing and says so, the same refusal resolution answers with. The
        adapter's *construction* belongs inside the try as much as the call:
        an onnx row whose entry left the catalog or whose pin moved refuses
        in ``from_profile``, and an endpoint row whose key its tier can no
        longer produce refuses in the key read — both are failed checks the
        answer carries as data, never a 500, so the stamp can honestly
        record them (A6).
        """
        started = monotonic()
        if profile.kind not in ("onnx", ENDPOINT_KIND):
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=(
                    f"a profile of kind {profile.kind!r} serves nothing;"
                    " create an endpoint profile or activate a catalog entry"
                ),
            )
        try:
            provider: EmbeddingProvider
            if profile.kind == "onnx":
                provider = OnnxEmbeddingProvider.from_profile(profile)
            else:
                provider = OpenAICompatibleEmbeddingProvider.from_profile(profile)
            vectors = await provider.embed([PROBE_TEXT])
        except Exception as failure:
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=str(failure),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )

    async def _owned(self, profile_id: UUID) -> EmbeddingProfile:
        """The user's profile with this id, or the scoped absence."""
        profile = await self.session.scalar(
            select(EmbeddingProfile).where(
                EmbeddingProfile.id == profile_id, EmbeddingProfile.user_id == self.user_id
            )
        )
        if profile is None:
            raise EmbeddingProfileNotFoundError(f"no embedding profile {profile_id}")
        return profile

    async def _document_count(self, profile_id: UUID) -> int:
        """The user's documents that embed with this profile — the guards' count."""
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(Document)
                .where(
                    Document.user_id == self.user_id,
                    Document.embedding_profile_id == profile_id,
                )
            )
            or 0
        )

    def _store_key(self, profile_id: UUID, plaintext: str) -> tuple[str, str | None]:
        """Store the key in the best tier; return the column value and the hint.

        The provider service's mapping, unchanged: the raw exceptions a
        keyring backend can raise between its probe and its write land in
        the closed vocabulary — the caller names a refusal, never a
        traceback.
        """
        if not plaintext:
            return "", None
        try:
            column = save_key(profile_id, plaintext)
        except NoKeyStoreError:
            raise
        except Exception as failure:
            raise NoKeyStoreError(f"the key store failed while saving: {failure}") from failure
        return column, plaintext[-4:]
