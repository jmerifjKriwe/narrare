"""HTTP surface for the settings. Parses, delegates, returns; no logic here.

The services' closed error vocabulary answers through the central error
handler: a missing model is 404, the gate's refusals are 422s naming their
fields (a ``provider_id`` that is not the user's among them), the default
guard and a create or default swap that lost the race are 409s, and a failed
connection *test* is none of these — it is the 200 that carries the failure,
because the test ran. The routes are named for what they hold:
``/api/settings/models``.

The provider routes speak the same dialect: a missing provider is 404, the
gate's refusals are 422s naming their fields, a delete a model still points
at is a 409 naming the models — the service guard answers first, the FK's
RESTRICT is the atomic backstop behind it and maps to the same 409 —, a key
store that cannot take or produce a key is a 503, and a discovery that
cannot reach its endpoint is a 502.

The embedding-catalog routes reuse the codes the wire already carries: an
unknown entry is the 404, an unaccepted licence and an unpinned entry are
422s with the refusal's own sentence, and a lane already held by an active
download of the same entry is the coded 409 (``job-lane-busy``) naming that
job — the enqueue enqueues (202 with the job id); the download is the
lane's.

The embedding-profile routes speak the profile snapshot's dialect: a missing
profile is 404, the endpoint gate's refusals are 422s naming their fields
(the cleartext rule carries its machine-readable type), a hashed column in a
patch body is the snapshot's 422 naming that field alone, and the guards'
409s carry their facts beside the sentence — the document count, the entry's
state with its missing files. A failed connection *test* is none of these:
it is the 200 that carries the failure, because the test ran — and it still
stamps the row (A6), where the by-value probe stores nothing.


The handlers live in per-resource route modules (settings, models,
providers, assignments, embedding); this facade mounts them in the original
registration order by extending this router's route list, so the routes --
paths, tags and order -- are exactly the pre-split router's.
"""

from fastapi import APIRouter

from app.capabilities.settings.assignments_routes import router as assignments_router
from app.capabilities.settings.embedding_routes import router as embedding_router
from app.capabilities.settings.models_routes import router as models_router
from app.capabilities.settings.providers_routes import router as providers_router
from app.capabilities.settings.settings_routes import router as settings_router

router = APIRouter(tags=["settings"])
router.routes.extend(settings_router.routes)
router.routes.extend(models_router.routes)
router.routes.extend(providers_router.routes)
router.routes.extend(assignments_router.routes)
router.routes.extend(embedding_router.routes)
