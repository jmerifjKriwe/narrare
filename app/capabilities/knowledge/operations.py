"""The knowledge capability's declared operations.

An operation is metadata only: its stable ID, the OpenAPI operation ID it binds
to, the effects it may have and the help topic it opens.
"""

from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.kernel.operations import Effect, Operation

OPERATIONS = (
    Operation(
        id="knowledge.check-consistency",
        binding="start_consistency_api_knowledge_consistency__novel_id__post",
        effects=(Effect.READ, Effect.SPEND, Effect.TRANSMIT),
        task=CONSISTENCY_KEY,
        prompts=(CONSISTENCY_KEY,),
        check_target="novel_id",
        help="knowledge.knowledge-dock",
        limits=True,
    ),
)
