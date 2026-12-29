"""Identity and relation scoring; descriptions never participate."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..contract import EXTRACTION
from . import Row, Score, Values, assignment, finish, norm, ratio

if TYPE_CHECKING:
    from collections.abc import Sequence


def _keys(entity: Row) -> tuple[set[str], set[str]]:
    clear = {norm(entity["name"])}
    ambiguous: set[str] = set()
    for alias in entity.get("aliases", []):
        if isinstance(alias, str):
            clear.add(norm(alias))
        else:
            keys = ambiguous if alias.get("ambiguous") else clear
            keys.add(norm(alias["name"]))
    return clear, ambiguous


def relations(
    predicted: Sequence[tuple[int | None, Row]], references: Sequence[Row], hints: list[str]
) -> Values:
    keys = [_keys(entity) for entity in references]
    ambiguous = {alias for _, uncertain in keys for alias in uncertain}
    identities = {key: i for i, (clear, _) in enumerate(keys) for key in clear}

    def target(link: Row) -> int | str:
        name = norm(link["target"])
        return identities.get(name, name)

    expected = [
        (i, target(link), link["type"])
        for i, ref in enumerate(references)
        for link in ref["relations"]
    ]
    total = len(expected)
    scored = matched = 0
    for source, link in predicted:
        identity = target(link)
        if identity in ambiguous:
            hints.append("ambiguous_relation_target")
            continue
        scored += 1
        if source is None:
            continue
        edge = (source, identity, link["type"])
        if edge in expected:
            expected.remove(edge)
            matched += 1
    return {"relation_precision": ratio(matched, scored), "relation_recall": ratio(matched, total)}


def score(items: Sequence[Row] | None, reference: Row, *, outcome: str) -> Score:
    if outcome != "ok" or not items:
        return finish(EXTRACTION, reference, "abstain" if outcome == "ok" else outcome, {}, [])

    refs: list[Row] = sorted(reference["entities"], key=lambda ref: not ref["required"])
    keys = [_keys(ref) for ref in refs]
    hints: list[str] = []
    options: list[list[int]] = []
    mismatches = unknown = 0
    for item in items:
        name = norm(item["name"])
        named = [i for i, (clear, _) in enumerate(keys) if name in clear]
        typed = [i for i in named if refs[i]["type"] == item["type"]]
        options.append(typed)
        if typed:
            continue
        uncertain = [i for i, (_, aliases) in enumerate(keys) if name in aliases]
        if any(refs[i]["type"] == item["type"] for i in uncertain):
            hints.append("ambiguous_surface")
        elif named or uncertain:
            mismatches += 1
        else:
            unknown += 1

    matches = assignment(options)
    duplicates = sum(map(bool, options)) - len(matches)
    matched = sum(1 for i in matches.values() if refs[i]["required"])
    required = sum(1 for ref in refs if ref["required"])
    links = [(matches.get(i), link) for i, item in enumerate(items) for link in item["relations"]]
    values = relations(links, refs, hints)
    values.update(
        precision=ratio(matched, matched + mismatches + duplicates + unknown),
        recall=ratio(matched, required),
        type_mismatches=mismatches,
        duplicate_suggestions=duplicates,
        task_success=int(not (duplicates or unknown or mismatches) and matched == required),
    )
    return finish(EXTRACTION, reference, outcome, values, hints)
