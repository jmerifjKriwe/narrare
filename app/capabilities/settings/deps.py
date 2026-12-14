"""Settings dependency factories, split out of router.py: the session-
and user-bound service providers the route modules' `Depends` aliases read.
"""

from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.settings.catalog_service import CatalogService
from app.capabilities.settings.embedding_service import EmbeddingService
from app.capabilities.settings.models_service import ModelService
from app.capabilities.settings.providers_service import ProviderService
from app.capabilities.settings.service import SettingsService
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]


def _service(session: SessionDep, user_id: UserDep) -> SettingsService:
    return SettingsService(session, user_id)


ServiceDep = Annotated[SettingsService, Depends(_service)]


def _models(session: SessionDep, user_id: UserDep) -> ModelService:
    return ModelService(session, user_id)


ModelServiceDep = Annotated[ModelService, Depends(_models)]


def _providers(session: SessionDep, user_id: UserDep) -> ProviderService:
    return ProviderService(session, user_id)


ProviderServiceDep = Annotated[ProviderService, Depends(_providers)]


def _catalog(session: SessionDep, user_id: UserDep) -> CatalogService:
    return CatalogService(session, user_id)


CatalogServiceDep = Annotated[CatalogService, Depends(_catalog)]


def _embedding(session: SessionDep, user_id: UserDep) -> EmbeddingService:
    return EmbeddingService(session, user_id)


EmbeddingServiceDep = Annotated[EmbeddingService, Depends(_embedding)]
