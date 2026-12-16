"""HTTP surface. Parses, delegates to the service, returns; no logic here.

The handlers live in per-resource route modules (novels, interchange,
chapters, scenes, passages, continuation, proposals); this facade mounts them in the
original registration order by extending this router's route list, so the
routes -- paths, tags and order -- are exactly the pre-split router's.
"""

from fastapi import APIRouter

from app.capabilities.writing.chapters_routes import router as chapters_router
from app.capabilities.writing.continuation_routes import _continuation_events, continue_scene  # pyright: ignore[reportPrivateUsage]  # test the stream's finalizer
from app.capabilities.writing.continuation_routes import router as continuation_router
from app.capabilities.writing.interchange_routes import router as interchange_router
from app.capabilities.writing.novels_routes import router as novels_router
from app.capabilities.writing.passages_routes import router as passages_router
from app.capabilities.writing.proposals_routes import router as proposals_router
from app.capabilities.writing.scenes_routes import router as scenes_router

__all__ = ["_continuation_events", "continue_scene", "router"]

router = APIRouter(prefix="/api/writing", tags=["writing"])
router.routes.extend(novels_router.routes)
router.routes.extend(interchange_router.routes)
router.routes.extend(chapters_router.routes)
router.routes.extend(scenes_router.routes)
router.routes.extend(passages_router.routes)
router.routes.extend(continuation_router.routes)
router.routes.extend(proposals_router.routes)
