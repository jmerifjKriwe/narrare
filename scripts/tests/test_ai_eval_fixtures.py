"""Offline checks for the public knowledge corpus."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from scripts.ai_eval import runner
from scripts.ai_eval.adapters.fake import FakeAdapter
from scripts.ai_eval.contract import (
    CONSISTENCY,
    EXTRACTION,
    INTERVIEW,
    schema_problems,
    score_problems,
)
from scripts.ai_eval.dataset import case_facts, fingerprint, load_dataset, norm

if TYPE_CHECKING:
    from scripts.ai_eval.dataset import Dataset
    from scripts.ai_eval.scoring import Row

ROOT = Path(__file__).parents[1] / "ai_eval" / "fixtures"
ID = "knowledge-v1"
TASKS = {EXTRACTION: "ext", CONSISTENCY: "con", INTERVIEW: "int"}
DIGEST = "90779a838e2fd1b02ef6bae2ec4d8dc810770fc69a1d617d886eb5fcc3756908"


def dataset(task: str, split: str = "all") -> Dataset:
    assert (ROOT / ID / "manifest.json").is_file()
    return load_dataset(ROOT, ID, task=task, split=split)


def test_the_fixture_set_loads_and_is_balanced():
    manifest = json.loads((ROOT / ID / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == ID and manifest["version"] == 1
    assert manifest["languages"] == ["de", "en"]
    assert set(manifest["tasks"]) == set(TASKS)
    assert len(list((ROOT / ID / "cases").rglob("*.json"))) == 30
    for task, prefix in TASKS.items():
        data = dataset(task)
        expected = {
            "dev": {f"{prefix}-{i:02}" for i in range(1, 7)},
            "heldout": {f"{prefix}-{i:02}" for i in range(7, 11)},
        }
        ids = expected["dev"] | expected["heldout"]
        assert {t.text_id for t in data.texts} == ids
        assert len(data.texts) == 10
        assert len(data.units) == 20
        assert {(u.text_id, u.lang) for u in data.units} == {
            (i, lang) for i in ids for lang in ("de", "en")
        }
        for split, selected in expected.items():
            assert {t.text_id for t in data.texts if t.split == split} == selected
            assert dataset(task, split).units == tuple(
                u for u in data.units if u.text_id in selected
            )


def test_every_case_names_its_authors_and_reviewer():
    manifest = json.loads((ROOT / ID / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["review"] == "single"
    rights = manifest["rights"]
    assert "MIT" in rights["statement"]
    author = "OpenCode (openai/gpt-6.3-astra)"
    assert rights["confirmations"] == [
        {"contributor": author, "date": "2026-12-28", "statement": rights["statement"]}
    ]
    for path in (ROOT / ID / "cases").rglob("*.json"):
        case = json.loads(path.read_text(encoding="utf-8"))
        assert case["authors"] == [author]
        assert case["reviewed_by"] == author


def extraction(ref: Row, body: str) -> bool:
    entities: list[Row] = ref["entities"]
    assert ref["expect_abstain"] is (not entities)
    if not entities:
        return False
    required = [e for e in entities if e["required"]]
    assert 4 <= len(required) <= 8
    assert len({e["type"] for e in required}) >= 3
    names = {e["name"] for e in entities}
    assert len(names) == len(entities)
    ambiguous = False
    for e in entities:
        assert e["name"] in body
        for alias in e["aliases"]:
            if isinstance(alias, str):
                assert alias in body
            else:
                assert alias["ambiguous"] is True and alias["name"] in body
                assert e["type"] == "character"
                assert sum(r["type"] == "character" for r in required) >= 2
                ambiguous = True
        for link in e["relations"]:
            assert link["target"] in names - {e["name"]} and link["type"].strip()
    return ambiguous


def consistency(ref: Row, bodies: list[str]) -> None:
    assert ref["expect_abstain"] is (not ref["findings"])
    assert len(ref["findings"]) <= 2
    for finding in ref["findings"]:
        terms = finding["match_terms"]
        assert 1 <= len(terms) <= 3 and all(len(term.split()) == 1 for term in terms)
        left, right = finding["quotes"]
        assert left and right and left != right
        assert left in bodies[0] and right in bodies[-1]
        assert all(left not in b for b in bodies[1:])
        assert all(right not in b for b in bodies[:-1])


def interview(ref: Row, text: str) -> None:
    assert ref["name"] in text
    for field in ("aliases", "tags"):
        words: list[str] = ref[field]
        assert isinstance(ref[field], list)
        assert all(norm(word) and norm(word) in norm(text) for word in words)
    assert 2 <= len(ref["content_terms"]) <= 4
    for group in ref["content_terms"]:
        assert any(norm(term) in norm(text) for term in group)
    for link in ref["relations"]:
        assert link["target"] in text and link["type"].strip()


@pytest.mark.parametrize("lang", ["de", "en"])
def test_each_task_has_its_traps(lang: str):
    for task in TASKS:
        units = [u for u in dataset(task).units if u.lang == lang]
        facts = [case_facts(u) for u in units]
        controls = sum(f.expect_abstain for f in facts)
        if task != CONSISTENCY:
            positives = [f for f in facts if not f.expect_abstain]
            assert sum(f.has_relations for f in positives) >= 4
            assert sum(not f.has_relations for f in positives) >= 2
        ambiguous = 0
        traps: dict[bool, set[str]] = {True: set(), False: set()}
        for unit in units:
            payload = cast("Row", unit.payload)
            ref = payload["reference"]
            assert payload["novel_title"].strip()
            if task != INTERVIEW:
                assert payload["chapter_title"].strip()
            if task == EXTRACTION:
                ambiguous += extraction(ref, payload["body"])
            elif task == CONSISTENCY:
                consistency(ref, payload["bodies"])
                traps[ref["expect_abstain"]].add(ref["trap"])
            else:
                interview(ref, payload["text"])
        if task == EXTRACTION:
            assert controls == 2 and ambiguous >= 4
        if task == CONSISTENCY:
            assert controls == 4
            assert traps[False] >= {"age", "date", "name", "rephrased"}
            assert traps[True] >= {"move", "change", "similar_names"}


@pytest.mark.parametrize("lang", ["de", "en"])
def test_extraction_includes_three_scenes_with_five_or_six_required_entities(lang: str):
    counts = [
        sum(e["required"] for e in cast("Row", unit.payload)["reference"]["entities"])
        for unit in dataset(EXTRACTION).units
        if unit.lang == lang
    ]
    assert sum(5 <= count <= 6 for count in counts) >= 3


def test_every_chapter_stays_below_the_analysis_limit():
    for task in (EXTRACTION, CONSISTENCY):
        for unit in dataset(task).units:
            payload = cast("Row", unit.payload)
            chapters = [payload["body"]] if task == EXTRACTION else payload["bodies"]
            assert all(0 < len(chapter) <= 20_000 for chapter in chapters)


def test_every_consistency_case_forms_one_chapter_group():
    for unit in dataset(CONSISTENCY).units:
        bodies = cast("list[str]", unit.payload["bodies"])
        assert 2 <= len(bodies) <= 3
        assert sum(map(len, bodies)) <= 12_000


def test_the_texts_keep_the_agreed_lengths():
    for task, field, low, high in ((EXTRACTION, "body", 400, 900), (INTERVIEW, "text", 60, 400)):
        for unit in dataset(task).units:
            assert low <= len(cast("str", unit.payload[field])) <= high, unit.case_id


def test_the_fingerprint_is_pinned():
    assert fingerprint(ROOT, ID) == DIGEST


@pytest.mark.parametrize("task", TASKS)
@pytest.mark.parametrize(("split", "total"), [("dev", 12), ("heldout", 8), ("all", 20)])
async def test_the_empty_fake_run_scores_nothing_and_counts_everything(
    task: str, split: str, total: int
):
    data = dataset(task, split)
    adapter = FakeAdapter("empty")
    record = await runner.run(
        data,
        adapter,
        task=task,
        repetitions=1,
        variant=adapter.path,
        execution={
            "kind": adapter.kind,
            "path": adapter.path,
            "form": adapter.form,
            "code_version": "test",
            "stream": False,
            "repair_retry": False,
        },
        declared={"python": "3.14"},
        scorers={"domain": "1"},
        limitations=[],
        max_calls=0,
    )
    assert schema_problems(record, "record") == []
    assert record["totals"]["n_total"] == record["totals"]["n_abstain"] == total
    for case, unit in zip(record["cases"], data.units, strict=True):
        assert case["outcome"] == "abstain" and not case["calls"]
        assert not score_problems(task, "abstain", case["scores"], case_facts(unit))
        assert case["scores"].get("relation_precision") is None
