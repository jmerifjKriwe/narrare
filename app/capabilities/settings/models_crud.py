"""Settings models_crud seam, split out of models_service.py: one mixin of
ModelService, which the facade in models_service.py composes. Methods here
are verbatim moves; the shared session and repository accessors stay in
base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from datetime import datetime  # noqa: TC003  the state's field annotation
from time import monotonic
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.capabilities.settings.base import ModelServiceBase, output_limit_conflict
from app.capabilities.settings.model_errors import (
    DefaultProfileError,
    DefaultProfileRaceError,
    ProfileNotFoundError,
    ProfileRefusedError,
)
from app.capabilities.settings.model_types import (
    ModelState,
    TestResult,
)
from app.kernel.configuration import fakes_allowed
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.catalog import effective_info
from app.kernel.llm.contract import CompletionRequest, safe_failure_detail
from app.kernel.llm.models import ERROR, LlmCall, LLMProvider, ProviderProfile
from app.kernel.llm.resolution import assignment_output_profile, from_profile

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import ModelCreate, ModelUpdate


PROBE_PROMPT = "Reply with a single word: ok."
"""The one cheap completion a connection test asks for."""


class ModelCrudMixin(ModelServiceBase):
    async def list(self) -> Sequence[tuple[ProviderProfile, LLMProvider]]:
        """Every model of the user's with its provider: the default first.

        The provider comes back beside the model because every read names it;
        the NOT NULL pointer and the FK keep the pair complete for every row
        the writers store. A row whose provider is gone anyway — reachable
        only by repair SQL, never through the writers — is skipped, the way
        :meth:`_paired` refuses by name: the list stays readable instead of
        crashing on a dangling pointer it cannot fix.
        """
        names = {provider.id: provider for provider in await self._providers().ordered()}
        pairs: list[tuple[ProviderProfile, LLMProvider]] = []
        for profile in await self._profiles().ordered():
            provider = names.get(profile.provider_id)
            if provider is not None:
                pairs.append((profile, provider))
        return pairs

    async def create(self, payload: ModelCreate) -> tuple[ProviderProfile, LLMProvider]:
        """Store one model under one of the user's providers; the first is the default.

        The provider's own gate has already vetted the endpoint this model
        points at; the model gate refuses only what the model itself could
        get wrong — a provider that is not the user's, and an output
        reservation that leaves no input room.

        The default race is the profile create's (design D7): two creates
        that both read an empty table collide on the partial unique index,
        the loser rolls back and raises :class:`DefaultProfileRaceError`,
        the coded 409 it carries.
        """
        provider = await self._provider_of(payload.provider_id)
        self._gate(
            provider=provider,
            context_window=payload.context_window,
            max_output_tokens=payload.max_output_tokens,
        )
        profiles = self._profiles()
        # Before the flush: the first model is what makes the new one the
        # default, and after the flush it would already be listed.
        is_default = not await profiles.ordered()
        fields: dict[str, object] = {
            "name": payload.name,
            "provider_id": provider.id,
            "model": payload.model,
            "context_window": payload.context_window,
            "max_output_tokens": payload.max_output_tokens,
            "temperature": payload.temperature,
            "request_timeout": payload.request_timeout,
        }
        if is_default:
            try:
                profile = await profiles.create(**fields, is_default=True)
            except IntegrityError:
                await self.session.rollback()
                raise DefaultProfileRaceError(
                    "another create made its model the default at the same"
                    " moment; only one default can exist — reload and retry"
                ) from None
        else:
            profile = await profiles.create(**fields)
        await self.session.commit()
        return profile, provider

    async def update(
        self, model_id: UUID, payload: ModelUpdate
    ) -> tuple[ProviderProfile, LLMProvider]:
        """Apply the patch; the model string and the provider can both move.

        Clearing the name, the provider or the model string is refused —
        a model without one of them is not a configuration, and an absent
        field means "keep" the way it always did. The gate runs on the
        patched pair before anything is stored. An edit that can move the
        output limit — the model string, the provider, or
        ``max_output_tokens`` — also revalidates every assignment riding the
        model against the resulting configuration: a task the edit would leave
        above the limit refuses the whole patch, never a silent clamp, and a
        stored ``max_output_tokens`` stays the explicit override.
        ``is_default: true`` hands
        the default over from its holder in the same transaction; ``false``
        is refused — "models exist with no default" is not a legal state.
        Two swaps in flight can both unset the old holder before either
        raises its own model, so the later ``is_default = true`` flush trips
        the partial unique index; that one flush is caught and named
        :class:`DefaultProfileRaceError` (the create race's answer), never
        left as a bare ``IntegrityError``.
        """
        profiles = self._profiles()
        profile = await profiles.get(model_id)
        if profile is None:
            raise ProfileNotFoundError(f"no profile {model_id}")
        set_fields = payload.model_fields_set
        for field in ("name", "provider_id", "model"):
            if field in set_fields and getattr(payload, field) is None:
                raise ProfileRefusedError((field,), f"a model's {field} cannot be cleared")

        provider = (
            await self._provider_of(payload.provider_id)
            if "provider_id" in set_fields and payload.provider_id is not None
            else await self._paired(profile)
        )
        context_window = (
            payload.context_window if "context_window" in set_fields else profile.context_window
        )
        max_output_tokens = (
            payload.max_output_tokens
            if "max_output_tokens" in set_fields
            else profile.max_output_tokens
        )
        self._gate(
            provider=provider,
            context_window=context_window,
            max_output_tokens=max_output_tokens,
        )
        if payload.is_default is False:
            raise ProfileRefusedError(
                ("is_default",),
                "a model cannot stop being the default by patching;"
                " make another model the default first",
            )
        if {"model", "provider_id", "max_output_tokens"} & set_fields:
            model = payload.model if "model" in set_fields else profile.model
            info = effective_info(
                model or "",
                vendor=provider.vendor,
                profile_context_window=None,
                profile_max_output_tokens=None,
            )
            catalog_limit = info.max_output_tokens if info is not None else None
            for assignment in await self._assignments().list_all():
                if assignment.profile_id != profile.id:
                    continue
                conflict = output_limit_conflict(
                    assignment_output_profile(assignment),
                    stored=max_output_tokens,
                    catalog=catalog_limit,
                )
                if conflict is not None:
                    raise ProfileRefusedError(
                        ("max_output_tokens",),
                        f"cannot save this model: task {assignment.task_key!r} keeps"
                        f" {conflict.message}; raise the model's max_output_tokens to a"
                        " verified value, shorten the task's output profile, or"
                        " assign the task elsewhere",
                    )

        updates: dict[str, object] = {}
        for field in (
            "name",
            "provider_id",
            "model",
            "context_window",
            "max_output_tokens",
            "temperature",
            "request_timeout",
        ):
            if field in set_fields:
                updates[field] = getattr(payload, field)
        if updates:
            await profiles.update(profile, **updates)
        if payload.is_default:
            try:
                await self._unset_other_defaults(profile)
                await profiles.update(profile, is_default=True)
            except IntegrityError:
                await self.session.rollback()
                raise DefaultProfileRaceError(
                    "another swap made its model the default at the same"
                    " moment; only one default can exist — reload and retry"
                ) from None
        await self.session.commit()
        return profile, provider

    async def delete(self, model_id: UUID) -> None:
        """Remove a non-default model; its assignments cascade at the database.

        The default model is refused — including while it is the only one —
        with the error naming the way out (design D7).
        """
        profiles = self._profiles()
        profile = await profiles.get(model_id)
        if profile is None:
            raise ProfileNotFoundError(f"no profile {model_id}")
        if profile.is_default:
            raise DefaultProfileError(
                "the default model cannot be deleted; create a second model,"
                " make it the default, then delete this one"
            )
        await profiles.delete(profile)
        await self.session.commit()

    async def set_default(self, model_id: UUID) -> None:
        """Make this model the default, unsetting the holder in one transaction.

        The flip has the same lost-update window as :meth:`update`; the
        colliding ``is_default = true`` flush is the named race, never a bare
        ``IntegrityError``.
        """
        profiles = self._profiles()
        profile = await profiles.get(model_id)
        if profile is None:
            raise ProfileNotFoundError(f"no profile {model_id}")
        try:
            await self._unset_other_defaults(profile)
            await profiles.update(profile, is_default=True)
        except IntegrityError:
            await self.session.rollback()
            raise DefaultProfileRaceError(
                "another swap made its model the default at the same"
                " moment; only one default can exist — reload and retry"
            ) from None
        await self.session.commit()

    async def test(self, model_id: UUID) -> TestResult:
        """One cheap completion through the model's provider, audited as settings.test.

        The outcome is data, not a status: a dead endpoint, a refused key or
        a key its tier can no longer produce is a failed test that names why
        — one ``LlmCall`` row per provider call is the audit's identity, so
        the probe's call lands there however it ends.
        """
        profile = await self._profiles().get(model_id)
        if profile is None:
            raise ProfileNotFoundError(f"no profile {model_id}")
        provider = await self._paired(profile)
        started = monotonic()
        if provider.kind == "fake" and not fakes_allowed():
            # A legacy fake row the cascade refuses must not report a green
            # connection: the probe is the model's own diagnostic, so it
            # names the same missing switch the create gate and resolution
            # name. No provider call ran, so no audit row is written.
            return TestResult(
                ok=False,
                error=(
                    "provider kind 'fake' is a development tool; set NARRE_ALLOW_FAKE=1 to use it"
                ),
                latency_ms=round((monotonic() - started) * 1000),
            )
        try:
            resolved = from_profile(profile, provider)
            async for _ in audited_stream(
                resolved,
                CompletionRequest.user(PROBE_PROMPT, max_tokens=resolved.resolved_output_tokens),
                user_id=self.user_id,
                task_key="settings.test",
            ):
                pass
        except Exception as failure:
            error = safe_failure_detail(failure) or "the provider call failed"
            return TestResult(
                ok=False, error=error, latency_ms=round((monotonic() - started) * 1000)
            )
        return TestResult(ok=True, error=None, latency_ms=round((monotonic() - started) * 1000))

    async def state(self, profile: ProviderProfile, provider: LLMProvider) -> ModelState:
        """One model's marks: whether the catalog prices it, and its last failure.

        The single-read shape of :meth:`states` — a create or update answers
        with the same fields the list shows, so no read ever carries a
        half-filled row.
        """
        last_error_code, last_error_at = await self._last_failure(profile.id)
        info = self._catalog_info(profile, provider)
        return ModelState(
            in_catalog=info is not None,
            catalog_max_output_tokens=info.max_output_tokens if info is not None else None,
            last_error_code=last_error_code,
            last_error_at=last_error_at,
        )

    async def states(
        self, pairs: Sequence[tuple[ProviderProfile, LLMProvider]]
    ) -> dict[UUID, ModelState]:
        """Every listed model's marks, for the settings page's three marks.

        The list is small, so the failure read is one newest-first query per
        model instead of a window-function join — the same answer, at a
        shape the catalog lookup can ride beside. Reads only: neither the
        catalog tier nor the audit query writes, and the page's marks are
        never stored anywhere.
        """
        states: dict[UUID, ModelState] = {}
        for profile, provider in pairs:
            last_error_code, last_error_at = await self._last_failure(profile.id)
            info = self._catalog_info(profile, provider)
            states[profile.id] = ModelState(
                in_catalog=info is not None,
                catalog_max_output_tokens=info.max_output_tokens if info is not None else None,
                last_error_code=last_error_code,
                last_error_at=last_error_at,
            )
        return states

    async def _last_failure(self, profile_id: UUID) -> tuple[str | None, datetime | None]:
        """The newest audit row of the model, flattened only when it failed.

        One newest-first query per model, user-scoped like every read here —
        and three columns of it (``status``, ``error_code``, ``created_at``),
        never the whole row: prompt and response are up to 64 KB each of
        text no mark reads. The row speaks about the *last* call, so a
        success after a failure is no mark: an ``ok`` row (and a model never
        called) both answer with the empty pair. A code-less ``error`` row
        is the consumer-interrupted stream — the reader walked away, and
        that is not the model's failure — so it leaves the mark off too;
        a coded failure still marks.
        """
        newest = (
            await self.session.execute(
                select(LlmCall.status, LlmCall.error_code, LlmCall.created_at)
                .where(LlmCall.user_id == self.user_id, LlmCall.profile_id == profile_id)
                .order_by(LlmCall.created_at.desc())
                .limit(1)
            )
        ).first()
        if newest is None or newest.status != ERROR or newest.error_code is None:
            return None, None
        return newest.error_code, newest.created_at

    async def _provider_of(self, provider_id: UUID) -> LLMProvider:
        """The user's provider a model write names, or the named refusal.

        The lookup is user-scoped on purpose (Task 1's carry-forward): the
        FK alone would let a model point at another user's provider, and a
        cross-user ``provider_id`` is refused with the field — never
        silently linked.
        """
        provider = await self._providers().get(provider_id)
        if provider is None:
            raise ProfileRefusedError(
                ("provider_id",), f"no provider {provider_id} of yours to point the model at"
            )
        return provider

    async def _paired(self, profile: ProviderProfile) -> LLMProvider:
        """The provider of a stored model, for the reads and probes that need it.

        The write gate keeps the pointer set and the NOT NULL column plus the
        FK keep it dangling nowhere, so this is total for every row the
        writers store; a row that got here anyway is named, not crashed on.
        """
        provider = await self._providers().get(profile.provider_id)
        if provider is None:
            raise ProfileNotFoundError(f"no provider behind model {profile.id}")
        return provider

    def _gate(
        self,
        *,
        provider: LLMProvider,
        context_window: int | None,
        max_output_tokens: int | None,
    ) -> None:
        """Refuse a model that could never answer, naming the fields.

        The endpoint shape is the provider's, and the provider's own gate
        has vetted it; what is left for the model's gate is the output
        reservation that leaves room for input (``max_output_tokens`` below
        ``context_window`` whenever both are known, on the kinds that answer
        real calls — a catalog-merged pair that still leaves no room is
        refused by the allocator — never clamped, D8 — and the writing
        router maps that refusal). Broken config never reaches a model call
        (design, the settings surface).
        """
        if provider.kind not in ("openai-chat", "anthropic"):
            return
        if (
            context_window is not None
            and max_output_tokens is not None
            and max_output_tokens >= context_window
        ):
            raise ProfileRefusedError(
                ("max_output_tokens",),
                "an output reservation that leaves no input room is refused;"
                " set max_output_tokens below context_window",
            )

    async def _unset_other_defaults(self, chosen: ProviderProfile) -> None:
        """Unset every other default, so the flip leaves exactly one holder."""
        profiles = self._profiles()
        for other in await profiles.ordered():
            if other.is_default and other.id != chosen.id:
                await profiles.update(other, is_default=False)
