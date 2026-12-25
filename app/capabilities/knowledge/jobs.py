"""Knowledge's background jobs: handlers the api app discovers by convention.

One job kind, one function (spec §9 D10). A handler receives its own session
and owns its terminal transaction: the rows it files land in one commit at the
end. Each real provider attempt is booked anonymously in its own short
transaction via ``book_attempt``, so a malformed answer raises before any
filed row exists — no run, entities or findings land — while the failed
attempt is still counted in the usage buckets and the lane records the failure.

The handlers live in extraction.py, consistency.py and reembed.py, their
shared parsing in parsing.py and their prose assembly in prose.py; this
module re-exports the names other modules import from it and assembles the
`handlers` dict the api app discovers.
"""

from typing import TYPE_CHECKING

from app.capabilities.knowledge.consistency import check_consistency
from app.capabilities.knowledge.extraction import extract_entities
from app.capabilities.knowledge.parsing import MAX_NAME_LENGTH, parse_entities, parse_findings
from app.capabilities.knowledge.prompts import BODY_LIMIT
from app.capabilities.knowledge.prose import chapter_groups, prose_by_chapter
from app.capabilities.knowledge.reembed import reembed_documents
from app.kernel.embeddings.state import REEMBED_JOB_KIND
from app.kernel.llm.structured import MalformedAnswerError

if TYPE_CHECKING:
    from app.kernel.jobs.worker import JobHandler

__all__ = [
    "BODY_LIMIT",
    "KIND",
    "KIND_CHECK",
    "MAX_NAME_LENGTH",
    "MalformedAnswerError",
    "chapter_groups",
    "check_consistency",
    "extract_entities",
    "handlers",
    "parse_entities",
    "parse_findings",
    "prose_by_chapter",
    "reembed_documents",
]

KIND = "extract-entities"
KIND_CHECK = "check-consistency"


# The annotation is the convention the api app reads (``jobs.py`` exporting
# ``handlers``); the explicit type keeps dict invariance honest.
handlers: dict[str, JobHandler] = {
    KIND: extract_entities,
    KIND_CHECK: check_consistency,
    REEMBED_JOB_KIND: reembed_documents,
}
