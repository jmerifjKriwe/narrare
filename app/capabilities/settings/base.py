"""The ModelService base: session-bound state every mixin shares.

The repository accessors, the catalog-info read and the output-limit
conflict check live here so each mixin module reads as its own seam.
`list` is declared here and implemented by the models mixin; the
facade's MRO puts the mixins first, so the stub never answers.
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.model_types import OutputLimitConflict
from app.kernel.llm.catalog import ModelInfo, effective_info
from app.kernel.llm.models import CUSTOM_OUTPUT_PROFILE, LLMProvider, ProviderProfile
from app.kernel.llm.repositories import AssignmentRepository, ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import OutputProfile  # noqa: TC001


def output_limit_conflict(
    choice: OutputProfile, *, stored: int | None, catalog: int | None
) -> OutputLimitConflict | None:
    """The choice's conflict with the model's known output limit, or None.

    ``stored`` is the model row's own ceiling and wins when it is set: a
    custom target above it is refused, while a named profile is capped at it
    by resolution. With no stored ceiling the catalog's number is the only
    known limit, and any target above it — custom or named — is refused.
    ``catalog <= 1`` cannot carry a usable task output at all; the caller's
    message names the stored override as the way out.
    """
    target = choice.target
    if stored is not None:
        if choice.name == CUSTOM_OUTPUT_PROFILE and target > stored:
            return OutputLimitConflict(
                f"a custom output of {target} tokens above the model's stored ceiling of {stored}",
                limit=stored,
            )
        return None
    if catalog is None:
        return None
    if catalog <= 1:
        return OutputLimitConflict(
            f"an output the model's catalog limit of {catalog} tokens cannot carry",
            limit=catalog,
        )
    if target > catalog:
        return OutputLimitConflict(
            f"an output of {target} tokens above the model's catalog limit of {catalog}",
            limit=catalog,
        )
    return None


class ModelServiceBase:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id

    def _profiles(self) -> ProfileRepository:
        return ProfileRepository(self.session, self.user_id)

    def _providers(self) -> ProviderRepository:
        return ProviderRepository(self.session, self.user_id)

    def _assignments(self) -> AssignmentRepository:
        return AssignmentRepository(self.session, self.user_id)

    def _catalog_info(self, profile: ProviderProfile, provider: LLMProvider) -> ModelInfo | None:
        """The catalog's own fact sheet for the model string — or None.

        The same :func:`effective_info` tiers a generation prices with, the
        same vendor spelling the resolver tries first — asked without the
        row's stored overrides, which the lookup applies to the numbers
        AFTER the tiers decide and so never touched the presence the
        ``in_catalog`` mark states. The known-limit answer must be the
        catalog's own number, not the model row's: the stored ceiling has
        its own column on every read.
        """
        return effective_info(
            profile.model or "",
            vendor=provider.vendor,
            profile_context_window=None,
            profile_max_output_tokens=None,
        )

    async def list(self) -> Sequence[tuple[ProviderProfile, LLMProvider]]:
        raise NotImplementedError
