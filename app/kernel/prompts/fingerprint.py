"""The prompt fingerprint: the effective sources' stable identity.

A run must be able to name the prompt it asked under (design §14 rule 2),
and the only stable identity of a prompt's sources is their content: an
override is replaced in place (:meth:`PromptTemplateRepository.save`), so no
row id or timestamp survives a save. The fingerprint is therefore SHA-256
over the canonical JSON of the key's include closure's ``(key, effective
source)`` pairs, each source picked by the same chain the render walks —
the novel's override, else the global one, else the bundled template
(:func:`app.kernel.prompts.rendering.render`). The closure follows the
template's own ``{% include %}`` targets through the Jinja AST, cycle-safe,
so an included key's override moves the including key's fingerprint — the
effective text is what changed.

The fingerprint covers the sources, never the rendered text: the manuscript
variables are versioned as input rows, and the rest of the render is audited
per call in ``llm_calls.prompt_text`` (design §9.3).
"""

import json
from hashlib import sha256
from typing import TYPE_CHECKING

from jinja2 import Environment, TemplateSyntaxError, nodes
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  the parameter

from app.kernel.prompts.models import PromptTemplateRepository
from app.kernel.prompts.registry import get_registry

if TYPE_CHECKING:
    from uuid import UUID


def _include_targets(source: str) -> list[str]:
    """The keys the source includes, in order of appearance.

    Read off the parsed AST, the same read
    :func:`app.kernel.prompts.rendering.referenced_names` makes; a source
    that cannot parse includes nothing — the render refuses it first, so the
    fingerprint of a broken template never matters. A dynamic include
    (``{% include name %}``) names no constant and contributes nothing: the
    fingerprint records the sources the chain can actually resolve.
    """
    try:
        tree = Environment(autoescape=False).parse(source)  # noqa: S701  # nosec B701
    except TemplateSyntaxError:
        return []
    return [
        node.template.value
        for node in tree.find_all(nodes.Include)
        if isinstance(node.template, nodes.Const) and isinstance(node.template.value, str)
    ]


async def _closure_pairs(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    novel_id: UUID | None,
    seen: set[str],
) -> list[tuple[str, str]]:
    """The key's ``(key, effective source)`` pairs, includes walked depth-first.

    The effective source is the same pick
    :func:`app.kernel.prompts.rendering.render` makes — the novel's override,
    else the global one, else the bundled template. ``seen`` keeps the walk
    cycle-safe: a key that includes itself (directly or through a chain)
    contributes its pair once and recurses no further, the guard's
    ``include-cycle`` at fingerprint time instead of render time.
    """
    if key in seen:
        return []
    seen.add(key)
    repository = PromptTemplateRepository(session, user_id)
    override = await repository.effective(key, novel_id)
    # The same pick :func:`app.kernel.prompts.rendering.render` makes.
    source = override.content if override is not None else get_registry().spec(key).template
    pairs = [(key, source)]
    for name in _include_targets(source):
        pairs.extend(await _closure_pairs(session, user_id, name, novel_id, seen))
    return pairs


async def prompt_fingerprint(
    session: AsyncSession, user_id: UUID, key: str, novel_id: UUID | None
) -> str:
    """SHA-256 over the key's include closure, each source as the chain picks it.

    Sorted by key, canonical JSON, so the hash is stable across runs and
    processes. Read-only: no write here, the caller owns the transaction.
    """
    pairs = await _closure_pairs(session, user_id, key, novel_id, set())
    ordered = sorted(pairs, key=lambda pair: pair[0])
    # The canonical-JSON rule the run record's other fingerprints share
    # (app.kernel.evidence.hashing._sha256_json), applied to the pair list.
    return sha256(
        json.dumps(
            [[name, source] for name, source in ordered],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
