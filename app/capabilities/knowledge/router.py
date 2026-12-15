"""HTTP surface. Parses, delegates to the service, returns; no logic here.

The handlers live in per-resource route modules (documents, extraction,
consistency, entities, relations); this facade mounts them in the original
registration order by extending this router's route list, so the routes --
paths, tags and order -- are exactly the pre-split router's.
"""

from fastapi import APIRouter

from app.capabilities.knowledge.consistency_routes import router as consistency_router
from app.capabilities.knowledge.documents_routes import router as documents_router
from app.capabilities.knowledge.entities_routes import router as entities_router
from app.capabilities.knowledge.extraction_routes import router as extraction_router
from app.capabilities.knowledge.relations_routes import router as relations_router
from app.capabilities.knowledge.runs_routes import router as runs_router

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
router.routes.extend(documents_router.routes)
router.routes.extend(extraction_router.routes)
router.routes.extend(consistency_router.routes)
router.routes.extend(entities_router.routes)
router.routes.extend(relations_router.routes)
router.routes.extend(runs_router.routes)
