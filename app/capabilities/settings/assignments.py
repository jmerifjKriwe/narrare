"""Settings assignments seam, split out of models_service.py: one mixin of
ModelService, which the facade in models_service.py composes. Methods here
are verbatim moves; the shared session and repository accessors stay in
base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import Literal
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from app.capabilities.settings.base import ModelServiceBase, output_limit_conflict
from app.capabilities.settings.model_errors import (
    OutputProfileRefusedError,
    ProfileNotFoundError,
    ProfileRefusedError,
)
from app.capabilities.settings.model_types import TaskEffective
from app.kernel.contracts.models import User
from app.kernel.llm.models import TaskAssignment  # noqa: TC001
from app.kernel.llm.provision import ProviderProvisionRefusedError
from app.kernel.llm.resolution import (
    AUDIT_ONLY_TASK_KEYS,
    KNOWN_TASK_KEYS,
    AiDisabled,
    OutputProfile,
    resolve_provider,
)


class AssignmentMixin(ModelServiceBase):
    async def assignments(self) -> Sequence[TaskAssignment]:
        """Every assignment of the user's, ordered by task key."""
        return await self._assignments().list_all()

    async def tasks(self) -> Sequence[TaskEffective]:
        """One row per known task key, naming the provider that serves it.

        Each routable key is resolved on this request's read-only session,
        through the same cascade a generation uses, so the answer is what the
        next call will get: the exact assignment, a sibling's segment
        assignment, the default model, or the environment tier. When no tier
        serves — no assignment, no default model, no environment choice and
        no fake without the switch — the row reads ``kind="none"``. The
        user's own switch reads the same way: ``users.ai_disabled`` standing
        means the cascade answers the sentinel, and the row reads ``none``
        as well, because the row names what serves, and the switch names
        what may. ``profile_name`` is ``None`` exactly when no model serves.
        The row's ``resolved_output_tokens`` is the same number the next
        call reserves — one truth, never a second derivation. Audit-only
        keys (:data:`AUDIT_ONLY_TASK_KEYS`) are never routed — the settings
        probe audits its call under ``settings.test`` but tests the clicked
        model — so they report ``kind="audit"`` and are not assignable,
        without consulting the cascade. Resolution never writes, so reading
        the list creates no assignment and audits no call.
        """
        names = {profile.id: profile.name for profile, _ in await self.list()}
        rows: list[TaskEffective] = []
        for task_key in KNOWN_TASK_KEYS:
            if task_key in AUDIT_ONLY_TASK_KEYS:
                rows.append(
                    TaskEffective(
                        task_key=task_key,
                        profile_id=None,
                        profile_name=None,
                        kind="audit",
                        assignable=False,
                        output_profile=None,
                        resolved_output_tokens=None,
                    )
                )
                continue
            try:
                resolved = await resolve_provider(self.session, self.user_id, task_key)
            except ProviderProvisionRefusedError:
                # A stored endpoint the provision gate refuses (a legacy
                # cleartext row) reads ``none`` here: the refusal still
                # bites before any model call, but this read must not fail
                # — the settings page shows the provider row itself, which
                # is where the endpoint gets repaired.
                resolved = None
            if resolved is None or isinstance(resolved, AiDisabled):
                # No tier serves, or the user's own switch stands: the row
                # states the absence — it names no model and reserves no
                # number. A switched-off user's rows read ``none`` too; the
                # driver's disabled face is the read above this one.
                rows.append(
                    TaskEffective(
                        task_key=task_key,
                        profile_id=None,
                        profile_name=None,
                        kind="none",
                        assignable=True,
                        output_profile=None,
                        resolved_output_tokens=None,
                    )
                )
                continue
            rows.append(
                TaskEffective(
                    task_key=task_key,
                    profile_id=resolved.profile_id,
                    profile_name=names.get(resolved.profile_id) if resolved.profile_id else None,
                    kind=resolved.kind,
                    assignable=True,
                    output_profile=resolved.output_profile,
                    resolved_output_tokens=resolved.resolved_output_tokens,
                )
            )
        return rows

    async def driver(self) -> Literal["fake", "configured", "unconfigured", "disabled"]:
        """The instance's driver kind: the tasks read's own answer, reduced.

        ``"unconfigured"`` while nothing serves any assignable task,
        ``"fake"`` while every serving tier is the fake adapter — the
        cascade's floor or a stored fake row — else ``"configured"``.
        ``"disabled"`` while the user's own AI switch stands: the row is
        read before the reduction, because a switched-off user's rows all
        read ``none`` and would speak ``"unconfigured"`` — the word names
        what may answer, and the switch shadows every tier. The reduction
        runs over :meth:`tasks`, the one resolution path: no second cascade
        exists to drift from it, and a provider whose key its tier can no
        longer produce fails here as it fails there, before the word is
        spoken. Audit-only keys name no driver and are skipped, as there.
        """
        user = await self.session.get(User, self.user_id)
        if user is not None and user.ai_disabled:
            return "disabled"
        kinds = {row.kind for row in await self.tasks() if row.assignable}
        if kinds <= {"none"}:
            return "unconfigured"
        return "fake" if kinds <= {"fake", "none"} else "configured"

    async def assign(
        self,
        task_key: str,
        profile_id: UUID | None,
        output_profile: OutputProfile | None = None,
    ) -> TaskAssignment | None:
        """Point the task at one of the user's models, or clear it with ``None``.

        Any non-empty task key is accepted — the known keys are a kernel
        constant for readers, not a format; a new capability's key can be
        assigned before its list entry ships.

        The output profile rides the assignment (W8). A choice the caller did
        not carry is the vocabulary's default — absent and null both mean
        ``balanced``, no two-state semantics. A custom choice is bounded to a
        known ceiling at save: a number above the assigned model's stored
        ``max_output_tokens`` is refused with the field (never silently
        clamped, the allocator's own rule). With no stored ceiling the
        catalog's own output limit is the known ceiling, so a target above it
        — a custom number or a named constant — is refused the same way,
        naming the limit: the provider enforces it, and a raw writer outside
        the editor must not store a call it would reject. A stored ceiling
        bounds the custom choice; the editor's larger-of cap names a stored
        ceiling above the catalog, while this gate reads the catalog only when
        the row stores none. With neither known nothing bounds the choice, and
        resolution caps a named profile at the stored ceiling as before.
        """
        if not task_key:
            raise ProfileRefusedError(("task_key",), "a task key cannot be empty")
        assignments = self._assignments()
        if profile_id is None:
            await assignments.clear(task_key)
            await self.session.commit()
            return None
        profile = await self._profiles().get(profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"no profile {profile_id}")
        choice = output_profile if output_profile is not None else OutputProfile()
        catalog_limit: int | None = None
        if profile.max_output_tokens is None:
            provider = await self._providers().get(profile.provider_id)
            info = self._catalog_info(profile, provider) if provider is not None else None
            catalog_limit = info.max_output_tokens if info is not None else None
        conflict = output_limit_conflict(
            choice, stored=profile.max_output_tokens, catalog=catalog_limit
        )
        if conflict is not None:
            if profile.max_output_tokens is not None:
                remedy = (
                    "pick a number at or under it, a named profile, or raise the"
                    " model's max_output_tokens"
                )
            elif catalog_limit is not None and catalog_limit <= 1:
                remedy = (
                    "set the model's max_output_tokens to a verified value or"
                    " assign a different model"
                )
            else:
                remedy = (
                    "set the model's max_output_tokens to a verified higher ceiling,"
                    " or pick a number at or under it or a shorter named profile"
                )
            raise OutputProfileRefusedError(f"{conflict.message}; {remedy}", limit=conflict.limit)
        assignment = await assignments.set(task_key, profile.id, choice.name, choice.custom)
        await self.session.commit()
        return assignment
