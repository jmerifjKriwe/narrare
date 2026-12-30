"""Embedding profiles seam, split out of embedding_service.py: one mixin of
EmbeddingService, which the facade in embedding_service.py composes.
Methods here are verbatim moves; the shared session and owned-profile
guard stay in embedding_base.py.
"""

from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.capabilities.settings.embedding_base import ENDPOINT_KIND, EmbeddingServiceBase
from app.capabilities.settings.embedding_errors import (
    EmbeddingActivationConflictError,
    EmbeddingProfileActiveError,
    EmbeddingProfileInUseError,
    EmbeddingProfileNotFoundError,
    EmbeddingSnapshotRefusedError,
    is_embedding_activation_conflict,
)
from app.kernel.contracts.knowledge import Document
from app.kernel.embeddings.openai_compat import effective_base_url

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import EmbeddingProfileCreate, EmbeddingProfileUpdate
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import (
    EmbeddingProvisionRefusedError,
    activate,
    create_profile,
    gate_endpoint,
)
from app.kernel.llm.provision import store_key
from app.kernel.network import endpoint_origin
from app.kernel.secrets import NoKeyStoreError, erase_key, previous_key, rollback_key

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


class EmbeddingProfileMixin(EmbeddingServiceBase):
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
        ``rollback_key`` — the provider service's ordering, unchanged.
        """
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        gate_endpoint(base_url=base_url, has_key=bool(payload.api_key))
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
        written_column: str | None = None
        try:
            column, hint = store_key(profile.id, payload.api_key)
            written_column = column if hint is not None else None
            if hint is not None:
                profile.api_key = column
                profile.api_key_hint = hint
            await self.session.commit()
        except Exception:
            rollback_key(profile.id, "", None, None, written_column)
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
        count. A lost activation race rolls back as the named 409.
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
            raise EmbeddingProvisionRefusedError(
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
                raise EmbeddingProvisionRefusedError(
                    tuple(keyed),
                    "an onnx profile has no endpoint and stores no key;"
                    f" {', '.join(keyed)} belongs to an endpoint profile",
                )
        if "name" in set_fields and payload.name is None:
            raise EmbeddingProvisionRefusedError(
                ("name",), "an embedding profile name cannot be cleared"
            )

        base_url = (
            (payload.base_url.rstrip("/") if payload.base_url else None)
            if "base_url" in set_fields
            else profile.base_url
        )
        if profile.kind == ENDPOINT_KIND:
            stored_a_key = bool(profile.api_key) or profile.api_key_hint is not None
            gate_endpoint(base_url=base_url, has_key=bool(payload.api_key) or stored_a_key)
            if (
                "base_url" in set_fields
                and stored_a_key
                and not payload.api_key
                and endpoint_origin(effective_base_url(profile.base_url))
                != endpoint_origin(effective_base_url(base_url))
            ):
                raise EmbeddingProvisionRefusedError(
                    ("base_url",),
                    "changing the embedding endpoint's origin requires a new api_key;"
                    " the stored key stays bound to its previous origin",
                )
        if payload.api_key:
            # The keychain compensation reads the predecessor key and writes
            # the replacement before commit; the row lock serializes
            # concurrent key replacements so the captured predecessor is the
            # committed winner's key, never a stale pre-commit value.
            locked = await self.session.scalar(
                select(EmbeddingProfile)
                .where(
                    EmbeddingProfile.id == profile_id,
                    EmbeddingProfile.user_id == self.user_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if locked is None:
                raise EmbeddingProfileNotFoundError(f"no embedding profile {profile_id}")
            profile = locked
        prior_column = profile.api_key
        prior_hint = profile.api_key_hint
        prior_key = previous_key(profile_id, prior_column, prior_hint)
        written_column: str | None = None
        compensated = False
        try:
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

            if "name" in set_fields and payload.name is not None:
                profile.name = payload.name
            if "base_url" in set_fields:
                # The normalized spelling, never the payload's raw one.
                profile.base_url = base_url
            await self.session.flush()
            try:
                if payload.api_key:
                    column, hint = store_key(profile_id, payload.api_key)
                    written_column = column
                    profile.api_key = column
                    profile.api_key_hint = hint
                await self.session.commit()
            except Exception:
                rollback_key(profile_id, prior_column, prior_hint, prior_key, written_column)
                await self.session.rollback()
                compensated = True
                raise
        except DBAPIError as error:
            if not is_embedding_activation_conflict(error):
                raise
            if not compensated:
                rollback_key(profile_id, prior_column, prior_hint, prior_key, written_column)
                await self.session.rollback()
            raise EmbeddingActivationConflictError(
                "another profile was activated at the same moment; reload and retry"
            ) from None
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
        # Read the prior tier before the erase overwrites the keychain.
        prior_column = profile.api_key
        prior_hint = profile.api_key_hint
        prior_key = previous_key(profile.id, prior_column, prior_hint)
        await self.session.delete(profile)
        try:
            await self.session.flush()
        except IntegrityError:
            await self.session.rollback()
            raise EmbeddingProfileInUseError(count=None) from None
        try:
            erase_key(profile.id)
        except NoKeyStoreError:
            raise
        except Exception:
            raise NoKeyStoreError("the key store failed while erasing") from None
        try:
            await self.session.commit()
        except Exception:
            # The erase touched the keychain only when the row was keychain-backed
            # (empty column); a Fernet-tier row's ciphertext rolled back with the row.
            # A failed capture (prior_key None) means the erase may have no-opped;
            # calling rollback with None would delete an intact key, so trust only
            # a key that was actually captured.
            if prior_key is not None:
                rollback_key(profile.id, prior_column, prior_hint, prior_key, prior_column)
            await self.session.rollback()
            raise
