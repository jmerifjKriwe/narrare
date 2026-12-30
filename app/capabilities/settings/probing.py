"""Embedding probing seam, split out of embedding_service.py: one mixin of
EmbeddingService, which the facade in embedding_service.py composes.
Methods here are verbatim moves; the shared session and owned-profile
guard stay in embedding_base.py.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy.exc import DBAPIError

from app.capabilities.settings.embedding_base import ENDPOINT_KIND, EmbeddingServiceBase
from app.capabilities.settings.embedding_errors import (
    EmbeddingActivationConflictError,
    is_embedding_activation_conflict,
)
from app.kernel.embeddings.models import EmbeddingProfile  # noqa: TC001
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BATCH_SIZE,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.embeddings.provision import (
    PROBE_TEXT,
    ProvisionOutcome,
    gate_endpoint,
    provision_catalog_profile,
)
from app.kernel.errors import safe_error_text
from app.kernel.secrets import PROBE_KEY_STORE_REMEDY, can_store_key

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import EmbeddingProfileCreate
    from app.kernel.embeddings.contract import EmbeddingProvider


@dataclass(frozen=True)
class TestOutcome:
    """One probe's facts, before the caller decides what to store."""

    ok: bool
    dimension: int | None
    latency_ms: int
    error: str | None


class EmbeddingProbeMixin(EmbeddingServiceBase):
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
        answer is a refusal naming the field — then the key store stands
        guard with its remedy (the same sentence every probe door names),
        and one short text goes to the endpoint the form names. No row, no
        stamp, no keyring write: the key travels in the request only.
        """
        started = monotonic()
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        gate_endpoint(base_url=base_url, has_key=bool(payload.api_key))
        if base_url is None:  # the gate refuses the absence above
            raise RuntimeError("the endpoint gate let a probe through without a base URL")
        if payload.api_key and not can_store_key():
            # §5.6: a probe that carries a key checks the store first and
            # reports its absence as the probe problem — not as a 503 the
            # user meets later at provisioning.
            return TestOutcome(
                ok=False,
                dimension=None,
                latency_ms=round((monotonic() - started) * 1000),
                error=PROBE_KEY_STORE_REMEDY,
            )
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
                error=safe_error_text(failure, fallback="the embedding call failed"),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )

    async def activate_entry(self, entry_id: str, name: str | None) -> ProvisionOutcome:
        """The card's one-click activation: the kernel's rule, this commit.

        :func:`app.kernel.embeddings.provision.provision_catalog_profile`
        owns the rule — the refusals in A3's order before anything loads,
        the probe *before* every write, create-or-reuse by hash, the
        acceptance copy, the stamp, the flip old-false before new-true —
        and this service owns the transaction: one commit, whatever the
        outcome wrote. The wizard's provisioning calls the kernel function
        directly, so a bypassed client cannot mint a stamped profile
        either. The call never starts a job.
        A flip that loses a concurrent activation race rolls back and
        answers the named 409; any other failure propagates unchanged.
        """
        try:
            outcome = await provision_catalog_profile(
                self.session, self.user_id, entry_id, name=name
            )
            await self.session.commit()
        except DBAPIError as error:
            if not is_embedding_activation_conflict(error):
                raise
            await self.session.rollback()
            raise EmbeddingActivationConflictError(
                "another profile was activated at the same moment; reload and retry"
            ) from None
        return outcome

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
                error=safe_error_text(failure, fallback="the embedding call failed"),
            )
        return TestOutcome(
            ok=True,
            dimension=len(vectors[0]) if vectors else None,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )
