"""Repositories for providers, provider profiles and per-task assignments.

No invariant logic lives here — the default flip and the delete guard are the
settings service's (design D7), and validation of a ``kind`` is its gate too.
These are the narrowed reads and writes that WP2a's resolver (T3) and the
settings HTTP surface (T4) build on; the commit always stays with the caller.
"""

from collections.abc import Sequence  # noqa: TC003
from datetime import datetime  # noqa: TC003
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy import case, delete, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.kernel.db.base import ScopedRepository
from app.kernel.llm.contract import MAX_TOKEN_COUNT, sane_token_count
from app.kernel.llm.models import (
    DEFAULT_OUTPUT_PROFILE,
    LlmAttemptKey,
    LLMProvider,
    LlmUsageDaily,
    ProviderProfile,
    TaskAssignment,
)


class ProviderRepository(ScopedRepository[LLMProvider]):
    """A user's saved providers, through the narrowed base."""

    model = LLMProvider

    async def get(self, provider_id: UUID) -> LLMProvider | None:
        """The user's provider by id; another user's id finds nothing."""
        return await self.session.scalar(self.query().where(LLMProvider.id == provider_id))

    async def ordered(self) -> Sequence[LLMProvider]:
        """Every provider of the user's, by name."""
        result = await self.session.scalars(self.query().order_by(LLMProvider.name))
        return result.all()

    async def create(self, **fields: Any) -> LLMProvider:
        """Flush a new provider with the given columns, leaving the commit alone."""
        provider = LLMProvider(user_id=self.user_id, **fields)
        self.session.add(provider)
        await self.session.flush()
        return provider

    async def update(self, provider: LLMProvider, **fields: Any) -> LLMProvider:
        """Apply the given columns and flush, leaving the commit alone.

        ``user_id`` and ``id`` are refused: ownership and identity are not
        editable columns, and a caller passing them is a bug, not a choice.
        """
        refused = {"user_id", "id"} & fields.keys()
        if refused:
            raise ValueError(f"update() cannot change {', '.join(sorted(refused))}")
        for field, value in fields.items():
            setattr(provider, field, value)
        await self.session.flush()
        return provider

    async def delete(self, provider: LLMProvider) -> None:
        """Remove the provider.

        The FK is RESTRICT: a model still pointed here refuses the delete
        at the flush — the delete guard's atomic backstop (the router maps
        the refusal to the same 409 the guard names the models with).
        """
        await self.session.delete(provider)
        await self.session.flush()


class ProfileRepository(ScopedRepository[ProviderProfile]):
    """A user's provider profiles, through the narrowed base."""

    model = ProviderProfile

    async def get(self, profile_id: UUID) -> ProviderProfile | None:
        """The user's profile by id; another user's id finds nothing."""
        return await self.session.scalar(self.query().where(ProviderProfile.id == profile_id))

    async def ordered(self) -> Sequence[ProviderProfile]:
        """Every profile of the user's: the default first, then by name."""
        result = await self.session.scalars(
            self.query().order_by(ProviderProfile.is_default.desc(), ProviderProfile.name)
        )
        return result.all()

    async def create(self, **fields: Any) -> ProviderProfile:
        """Flush a new profile with the given columns, leaving the commit alone."""
        profile = ProviderProfile(user_id=self.user_id, **fields)
        self.session.add(profile)
        await self.session.flush()
        return profile

    async def update(self, profile: ProviderProfile, **fields: Any) -> ProviderProfile:
        """Apply the given columns and flush, leaving the commit alone.

        ``user_id`` and ``id`` are refused: ownership and identity are not
        editable columns, and a caller passing them is a bug, not a choice.
        """
        refused = {"user_id", "id"} & fields.keys()
        if refused:
            raise ValueError(f"update() cannot change {', '.join(sorted(refused))}")
        for field, value in fields.items():
            setattr(profile, field, value)
        await self.session.flush()
        return profile

    async def delete(self, profile: ProviderProfile) -> None:
        """Remove the profile; its assignments cascade at the database."""
        await self.session.delete(profile)
        await self.session.flush()

    async def count_for_provider(self, provider_id: UUID) -> int:
        """How many of the user's profiles point at this provider.

        The delete guard's count — the user scope is the repository's, so
        another user's profile never blocks (nor is counted for) this one.
        """
        statement = (
            select(func.count())
            .select_from(ProviderProfile)
            .where(self.owned(), ProviderProfile.provider_id == provider_id)
        )
        count = await self.session.scalar(statement)
        return count or 0

    async def mark_last_error(
        self, profile_id: UUID, *, created_at: datetime, error_code: str | None
    ) -> None:
        """Write the slim failure mark under the booking timestamp guard.

        The owner predicate rides the repository; a late-completing older
        attempt cannot overwrite a newer verdict.
        """
        await self.session.execute(
            update(ProviderProfile)
            .where(
                ProviderProfile.id == profile_id,
                self.owned(),
                or_(
                    ProviderProfile.last_error_at.is_(None),
                    ProviderProfile.last_error_at <= created_at,
                ),
            )
            .values(last_error_code=error_code, last_error_at=created_at)
        )

    async def models_for_provider(self, provider_id: UUID) -> Sequence[str]:
        """The names the user's profiles at this provider answer by, sorted.

        A profile that carries no ``model`` names itself instead, so the
        guard's message can name every blocker whatever the row holds.
        """
        named = func.coalesce(ProviderProfile.model, ProviderProfile.name)
        statement = (
            select(named)
            .where(self.owned(), ProviderProfile.provider_id == provider_id)
            .order_by(named)
        )
        result = await self.session.scalars(statement)
        return result.all()


class UsageAccountingRepository(ScopedRepository[LlmAttemptKey]):
    """The anonymous daily bucket and the opaque attempt-key ledger.

    The booking transaction's data access lives here so the writer holds no
    hand-written owner predicate; every statement is scoped to one user.
    """

    model = LlmAttemptKey

    async def insert_attempt_key(self, attempt_id: UUID, created_at: datetime) -> bool:
        """Insert the opaque attempt key; False when it was already booked."""
        inserted = await self.session.scalar(
            pg_insert(LlmAttemptKey)
            .values(attempt_id=attempt_id, user_id=self.user_id, created_at=created_at)
            .on_conflict_do_nothing(index_elements=[LlmAttemptKey.attempt_id])
            .returning(LlmAttemptKey.attempt_id)
        )
        return inserted is not None

    async def add_daily_bucket(
        self,
        *,
        day: Any,
        task_key: str,
        provider_kind: str,
        model: str,
        errors: int,
        input_tokens: int | None,
        output_tokens: int | None,
        cost: float | None,
    ) -> None:
        """Upsert one additive day/task/provider/model bucket for this user.

        Last-line guard: an absurd count stores as unknown and discards the
        row's cost, so no caller can roll the bucket back with a value its
        columns cannot hold.
        """
        clean_input = sane_token_count(input_tokens)
        clean_output = sane_token_count(output_tokens)
        if (clean_input is None and input_tokens is not None) or (
            clean_output is None and output_tokens is not None
        ):
            cost = None
        input_tokens, output_tokens = clean_input, clean_output
        insert_bucket = pg_insert(LlmUsageDaily).values(
            user_id=self.user_id,
            day=day,
            task_key=task_key,
            provider_kind=provider_kind,
            model=model,
            calls=1,
            errors=errors,
            input_tokens=input_tokens if input_tokens is not None else 0,
            input_tokens_unknown=1 if input_tokens is None else 0,
            output_tokens=output_tokens if output_tokens is not None else 0,
            output_tokens_unknown=1 if output_tokens is None else 0,
            cost_usd=cost if cost is not None else 0.0,
            priced_calls=1 if cost is not None else 0,
        )
        excluded = insert_bucket.excluded
        # Aggregate guard: an increment that would overflow the BigInteger
        # totals stores as unknown instead of rolling the booking back.
        input_overflow = LlmUsageDaily.input_tokens > MAX_TOKEN_COUNT - excluded.input_tokens
        output_overflow = LlmUsageDaily.output_tokens > MAX_TOKEN_COUNT - excluded.output_tokens
        priced_overflow = input_overflow | output_overflow
        await self.session.execute(
            insert_bucket.on_conflict_do_update(
                index_elements=[
                    LlmUsageDaily.user_id,
                    LlmUsageDaily.day,
                    LlmUsageDaily.task_key,
                    LlmUsageDaily.provider_kind,
                    LlmUsageDaily.model,
                ],
                set_={
                    "calls": LlmUsageDaily.calls + excluded.calls,
                    "errors": LlmUsageDaily.errors + excluded.errors,
                    "input_tokens": case(
                        (input_overflow, LlmUsageDaily.input_tokens),
                        else_=LlmUsageDaily.input_tokens + excluded.input_tokens,
                    ),
                    "input_tokens_unknown": case(
                        (
                            input_overflow,
                            LlmUsageDaily.input_tokens_unknown + excluded.input_tokens_unknown + 1,
                        ),
                        else_=LlmUsageDaily.input_tokens_unknown + excluded.input_tokens_unknown,
                    ),
                    "output_tokens": case(
                        (output_overflow, LlmUsageDaily.output_tokens),
                        else_=LlmUsageDaily.output_tokens + excluded.output_tokens,
                    ),
                    "output_tokens_unknown": case(
                        (
                            output_overflow,
                            LlmUsageDaily.output_tokens_unknown
                            + excluded.output_tokens_unknown
                            + 1,
                        ),
                        else_=LlmUsageDaily.output_tokens_unknown + excluded.output_tokens_unknown,
                    ),
                    "cost_usd": case(
                        (priced_overflow, LlmUsageDaily.cost_usd),
                        else_=LlmUsageDaily.cost_usd + excluded.cost_usd,
                    ),
                    "priced_calls": case(
                        (priced_overflow, LlmUsageDaily.priced_calls),
                        else_=LlmUsageDaily.priced_calls + excluded.priced_calls,
                    ),
                },
            )
        )

    async def prune_expired_keys(self, cutoff: datetime) -> None:
        """Delete this user's attempt keys older than the cutoff."""
        await self.session.execute(
            delete(LlmAttemptKey).where(
                LlmAttemptKey.created_at < cutoff, LlmAttemptKey.user_id == self.user_id
            )
        )

    async def grouped_daily_rows(self, cutoff: Any) -> Sequence[Any]:
        """The user's grouped daily bucket rows within the window."""
        statement = select(
            LlmUsageDaily.task_key,
            LlmUsageDaily.model,
            LlmUsageDaily.provider_kind,
            func.grouping(LlmUsageDaily.task_key).label("task_grouping"),
            func.grouping(LlmUsageDaily.model).label("model_grouping"),
            func.sum(LlmUsageDaily.calls).label("calls"),
            func.sum(LlmUsageDaily.errors).label("errors"),
            func.sum(LlmUsageDaily.input_tokens).label("input_tokens"),
            func.sum(LlmUsageDaily.input_tokens_unknown).label("input_tokens_unknown"),
            func.sum(LlmUsageDaily.output_tokens).label("output_tokens"),
            func.sum(LlmUsageDaily.output_tokens_unknown).label("output_tokens_unknown"),
            func.sum(LlmUsageDaily.cost_usd).label("cost_usd"),
            func.sum(LlmUsageDaily.priced_calls).label("priced_calls"),
        ).where(LlmUsageDaily.user_id == self.user_id)
        if cutoff is not None:
            statement = statement.where(LlmUsageDaily.day >= cutoff)
        statement = statement.group_by(
            func.grouping_sets(
                tuple_(LlmUsageDaily.task_key),
                tuple_(LlmUsageDaily.model, LlmUsageDaily.provider_kind),
            )
        )
        return (await self.session.execute(statement)).all()


class AssignmentRepository(ScopedRepository[TaskAssignment]):
    """A user's task-key-to-profile assignments, through the narrowed base."""

    model = TaskAssignment

    async def for_task(self, task_key: str) -> TaskAssignment | None:
        """The user's assignment for exactly this task key."""
        return await self.session.scalar(self.query().where(TaskAssignment.task_key == task_key))

    async def for_prefix(self, prefix: str, *, exclude: str | None = None) -> TaskAssignment | None:
        """The user's assignment standing in for a task segment.

        Matches assignments on ``<prefix>.…`` keys; the bare ``prefix`` itself
        never matches — that is an exact assignment :meth:`for_task` owns.
        When several assignments sit in the segment, the lowest task_key
        wins, so the stand-in is deterministic. ``exclude`` drops one key from
        the segment — the cascade passes the exact task key, whose own row
        would otherwise be the lowest stand-in and hide a real sibling.
        """
        statement = self.query().where(
            TaskAssignment.task_key.startswith(f"{prefix}.", autoescape=True)
        )
        if exclude is not None:
            statement = statement.where(TaskAssignment.task_key != exclude)
        result = await self.session.scalars(statement.order_by(TaskAssignment.task_key).limit(1))
        return result.first()

    async def set(
        self,
        task_key: str,
        profile_id: UUID,
        output_profile: str = DEFAULT_OUTPUT_PROFILE,
        output_profile_custom: int | None = None,
    ) -> TaskAssignment:
        """Point the user's task at a profile, replacing an earlier choice.

        The output profile rides every set: both columns are written, so a
        custom choice that becomes a named one leaves no stale number behind.
        The default is the vocabulary's — a caller that names no profile
        stores ``balanced`` (the column has no two-state semantics, W8).
        """
        assignment = await self.for_task(task_key)
        if assignment is None:
            assignment = TaskAssignment(
                user_id=self.user_id,
                task_key=task_key,
                profile_id=profile_id,
                output_profile=output_profile,
                output_profile_custom=output_profile_custom,
            )
            self.session.add(assignment)
        else:
            assignment.profile_id = profile_id
            assignment.output_profile = output_profile
            assignment.output_profile_custom = output_profile_custom
        await self.session.flush()
        return assignment

    async def clear(self, task_key: str) -> None:
        """Remove the user's assignment for the task, quietly if there is none."""
        assignment = await self.for_task(task_key)
        if assignment is not None:
            await self.session.delete(assignment)
            await self.session.flush()

    async def list_all(self) -> Sequence[TaskAssignment]:
        """Every assignment of the user's, ordered by task key."""
        result = await self.session.scalars(self.query().order_by(TaskAssignment.task_key))
        return result.all()
