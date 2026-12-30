"""The prompt fingerprint: the effective sources' stable identity.

A run must be able to name the prompt it asked under (design §14 rule 2),
and the only stable identity of a prompt's sources is their content: an
override is replaced in place (:meth:`PromptTemplateRepository.save`), so no
row id or timestamp survives a save. The fingerprint is therefore SHA-256
over the canonical JSON of the key's include closure's ``(key, effective
source)`` pairs, each source picked by the same chain the render walks —
the novel's override, else the series one in a series context, else the
global one, else the bundled template
(:func:`app.kernel.prompts.rendering.render`). The closure follows the
template's own ``{% include %}`` targets through the Jinja AST, cycle-safe,
so an included key's override moves the including key's fingerprint — the
effective text is what changed.

The fingerprint covers the sources, never the rendered text: the manuscript
variables are versioned as input rows, and rendered prompts are never stored
in the usage accounting (design §9.3).
"""

import json
from hashlib import sha256
from typing import TYPE_CHECKING, NamedTuple

from jinja2 import TemplateSyntaxError, nodes
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  the parameter

from app.kernel.prompts.models import PromptTemplateRepository
from app.kernel.prompts.registry import PromptRenderError, get_registry
from app.kernel.prompts.rendering import parse_source

if TYPE_CHECKING:
    from collections.abc import Mapping
    from uuid import UUID


_LOAD_NODES: tuple[type[nodes.Node], ...] = (
    nodes.Include,
    nodes.Extends,
    nodes.Import,
    nodes.FromImport,
)
"""The AST nodes whose template the loader serves: the include (single or
list form), the extends parent, the import and from-import modules. The set
is the loader's contract (`_IncludeLoader.get_source` answers every
`get_template`/`select_template` those nodes reach) — no more, no less."""


class _LoadSite(NamedTuple):
    """One load node's static names and whether its target is computed."""

    names: tuple[str, ...]
    dynamic: bool


def _const_load_name(node: nodes.Node | None) -> str | None:
    """The name a constant string node carries, else ``None``."""
    if isinstance(node, nodes.Const) and isinstance(node.value, str):
        return node.value
    return None


def _load_sites(source: str) -> list[_LoadSite]:
    """Every load node's static names, and whether its target is computed.

    One AST read shared by the fingerprint's closure and the save gate's
    dynamic-include refusal, so the two cannot disagree about what a load
    names. A source that cannot parse names nothing: the render's ``syntax``
    (or ``runtime`` for a recursion-depth parse failure) refusal lands first.
    """
    try:
        tree = parse_source(source)
    except TemplateSyntaxError, RecursionError:
        return []
    sites: list[_LoadSite] = []
    for node in tree.find_all(_LOAD_NODES):
        # Every node in the set carries ``template``; jinja2's own annotations
        # do not say so, hence the getattr and the declared type.
        template: nodes.Node | None = getattr(node, "template", None)
        single = _const_load_name(template)
        if single is not None:
            sites.append(_LoadSite((single,), False))
        elif isinstance(template, nodes.List | nodes.Tuple):
            members = [_const_load_name(item) for item in template.items]
            static = [member for member in members if member is not None]
            dynamic = not members or any(member is None for member in members)
            # The loader's only candidate is the first member; the closure
            # carries the first static name, the gate refuses a dynamic one.
            sites.append(_LoadSite(tuple(static[:1]), dynamic))
        else:
            sites.append(_LoadSite((), True))
    return sites


def _include_targets(source: str) -> list[str]:
    """Every name a load of the source can put on the chain, per site, in order.

    The rule is the loader's own, and it is narrower than the spelled syntax:
    a list-form include runs Jinja's ``select_template``, which falls through
    to the next name only on ``TemplateNotFound``/``UndefinedError`` — but
    the chain's loader (:class:`app.kernel.prompts.rendering._IncludeLoader`)
    raises ``PromptRenderError`` for a name the chain has no source for, so
    the refusal propagates and the FIRST member is the only candidate a list
    ever serves. A list therefore contributes its first constant member and
    its tail enters nothing (the loader can never serve it); a single-string
    include, an extends parent and an import / from-import module contribute
    their one name. A source that cannot parse contributes nothing — for such
    a source the render's syntax refusal lands first, so the fingerprint
    never becomes the thing that has to judge it. A dynamic load
    (``{% include name %}``, an extends of a variable) names no constant the
    chain could resolve and contributes nothing; :func:`has_dynamic_include`
    is the save gate's refusal of that same source.
    """
    return [name for site in _load_sites(source) for name in site.names]


def has_dynamic_include(source: str) -> bool:
    """Whether any load site names a target that is not a static constant.

    The save gate refuses such a source: :func:`_include_targets` captures
    only constant targets, so a computed target would be absent from the
    snapshot and fingerprint while the render still resolved it through the
    live chain. The load-node set and AST parse are the fingerprint's own
    (:func:`_load_sites`); a source that cannot parse answers ``False``
    because the render's ``syntax`` or ``runtime`` refusal lands first.
    """
    return any(site.dynamic for site in _load_sites(source))


async def _closure_pairs(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    novel_id: UUID | None,
    seen: set[str],
    series_id: UUID | None = None,
) -> list[tuple[str, str]]:
    """The key's ``(key, effective source)`` pairs, includes walked depth-first.

    The effective source is the same pick
    :func:`app.kernel.prompts.rendering.render` makes — the novel's override,
    else the series one when a series context rides, else the global one,
    else the bundled template. ``seen`` keeps the walk
    cycle-safe: a key that includes itself (directly or through a chain)
    contributes its pair once and recurses no further, the guard's
    ``include-cycle`` at fingerprint time instead of render time.

    Each load site contributes its first name only (:func:`_include_targets`
    states why that is the loader's exact rule), and a name the chain has no
    source for is the render's own refusal: the walk lets the registry's
    ``KeyError`` happen and raises
    :class:`app.kernel.prompts.rendering.PromptRenderError` with the loader's
    exact construction — reason ``include-missing``, the name field set, the
    loader's sentence with the ``KeyError``'s own repr in the parentheses,
    raised from that error — so a broken chain reads identically whether it
    was fingerprinted or rendered first. An unknown *entry* key stays the
    registry's ``KeyError``: the render refuses it before any read too (the
    caller's 404), and the fingerprint is never asked for one.
    """
    if key in seen:
        return []
    seen.add(key)
    repository = PromptTemplateRepository(session, user_id)
    override = await repository.effective(key, novel_id, series_id=series_id)
    # The same pick :func:`app.kernel.prompts.rendering.render` makes.
    source = override.content if override is not None else get_registry().spec(key).template
    pairs = [(key, source)]
    for name in _include_targets(source):
        try:
            override = await repository.effective(name, novel_id, series_id=series_id)
            if override is None:
                # The pick the loader's callback makes: the registry's
                # KeyError for a name the chain has no source for is the
                # refusal's underlying cause.
                get_registry().spec(name)
            pairs.extend(
                await _closure_pairs(session, user_id, name, novel_id, seen, series_id=series_id)
            )
        except KeyError as error:
            raise PromptRenderError(
                "include-missing",
                f"the include chain has no source for '{name}' ({error})",
                name=name,
            ) from error
    return pairs


async def prompt_sources(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    novel_id: UUID | None,
    series_id: UUID | None = None,
) -> dict[str, str]:
    """The closure's effective sources as one map: key → the chain's pick.

    The same walk :func:`prompt_fingerprint` hashes — the novel's override,
    else the series one when a series context rides, else the global one,
    else the bundled template, includes followed and cycle-safe. Built
    once, it is the snapshot a run can both fingerprint and render from,
    so an override saved after the snapshot cannot move the provider
    prompt away from the recorded ``prompt_version`` (Rule 7: a series
    override a versioned run asked under is in its fingerprint).
    Read-only: no write here, the caller owns the transaction.
    """
    return dict(await _closure_pairs(session, user_id, key, novel_id, set(), series_id=series_id))


async def prompt_fingerprint(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    novel_id: UUID | None,
    series_id: UUID | None = None,
    *,
    sources: Mapping[str, str] | None = None,
) -> str:
    """SHA-256 over the key's include closure, each source as the chain picks it.

    Sorted by key, canonical JSON, so the hash is stable across runs and
    processes. ``sources`` is a snapshot from :func:`prompt_sources`: the
    hash covers exactly those pairs without re-reading the chain, so a caller
    that renders from the same map records the prompt it actually asks under.
    Absent, the walk runs here. Read-only: no write here, the caller owns
    the transaction.
    """
    if sources is None:
        sources = await prompt_sources(session, user_id, key, novel_id, series_id=series_id)
    ordered = sorted(sources.items(), key=lambda pair: pair[0])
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
