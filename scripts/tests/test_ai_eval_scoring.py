from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from scripts.ai_eval.contract import CONSISTENCY, EXTRACTION, HINTS, INTERVIEW, score_problems
from scripts.ai_eval.dataset import Unit, case_facts
from scripts.ai_eval.scoring import entities, findings, hygiene, interview, norm

if TYPE_CHECKING:
    from typing import Any

    from scripts.ai_eval.scoring import Score

type Row = dict[str, Any]
LINK = {"target": "Bo", "type": "friend"}
EDA: Row = {
    "name": "Éda",
    "type": "character",
    "required": True,
    "aliases": ["E", {"name": "Captain", "ambiguous": True}],
    "relations": [],
}
BO: Row = {**EDA, "name": "Bo", "aliases": ["B"], "required": False}
ITEM: Row = {"name": "Éda", "type": "character", "description": "", "relations": []}
PROFILE: Row = {
    "name": "Éda",
    "aliases": ["E"],
    "tags": ["Pilot"],
    "content_terms": [["flies", "pilots"], ["night"]],
    "relations": [LINK],
}
ANSWER: Row = {
    "name": "Éda",
    "aliases": ["E"],
    "tags": ["Pilot"],
    "content": "She flies at night.",
    "relations": [LINK],
    "reply": "",
}
LEFT = "The captain was thirty years old"
RIGHT = "The captain was forty years old"
SOURCES = [LEFT, RIGHT]
CLAIM: Row = {"quotes": SOURCES, "match_terms": ["Alter", "age"]}
CHECK: Row = {"findings": [CLAIM]}


def _checked(task: str, ref: Row, outcome: str, result: Score) -> Score:
    facts = case_facts(Unit("case", "text", "en", task, {"reference": ref}))
    assert score_problems(task, outcome, result.scores, facts) == []
    assert set(result.hints) <= set(HINTS)
    return result


def _extract(*items: Row, refs: tuple[Row, ...] = (EDA,)) -> Score:
    ref = {"entities": refs}
    return _checked(EXTRACTION, ref, "ok", entities.score(items, ref, outcome="ok"))


def _finding(*quotes: str, summary: str = "age") -> Row:
    return {"summary": summary, "detail": "", "quotes": [{"quote": q} for q in quotes]}


def _check(*items: Row, ref: Row = CHECK, sources: list[str] = SOURCES) -> Score:
    return _checked(CONSISTENCY, ref, "ok", findings.score(items, ref, sources, outcome="ok"))


def _turn(answer: Row, ref: Row = PROFILE) -> Score:
    return _checked(INTERVIEW, ref, "ok", interview.score(answer, ref, outcome="ok"))


def test_an_alias_of_one_person_is_not_two_entities() -> None:
    s = _extract(ITEM, {**ITEM, "name": "E"}).scores
    assert s["duplicate_suggestions"] == 1
    assert (s["precision"], s["recall"], s["f1"], s["task_success"]) == (0.5, 1, 2 / 3, 0)


def test_an_ambiguous_alias_is_a_hint_not_a_match() -> None:
    s, h = _extract({**ITEM, "name": "Captain"})
    assert "ambiguous_surface" in h
    assert (s["precision"], s["recall"], s["f1"]) == (None, 0, None)


def test_a_legitimate_mention_in_a_description_changes_nothing() -> None:
    assert _extract(ITEM) == _extract({**ITEM, "description": "Bo is Captain E."})


def test_a_right_name_with_a_wrong_type_is_a_miss_and_a_false_positive() -> None:
    s = _extract({**ITEM, "type": "place"}).scores
    assert s["type_mismatches"] == 1
    assert (s["precision"], s["recall"], s["f1"]) == (0, 0, 0)


def test_correct_abstention_is_undefined_without_an_expected_empty_answer() -> None:
    assert _extract(ITEM).scores["correct_abstention"] is None
    assert _check(_finding()).scores["correct_abstention"] is None


def test_relation_recall_is_zero_only_with_reference_relations() -> None:
    assert _extract(ITEM).scores["relation_recall"] is None
    assert _extract(ITEM, refs=({**EDA, "relations": [LINK]},)).scores["relation_recall"] == 0


@pytest.mark.parametrize(
    "answer", [None, {"reply": "Hi"}, {"name": " ", "tags": [], "relations": []}]
)
def test_an_interview_turn_without_a_proposal_is_an_abstention(answer: Row | None) -> None:
    result = interview.score(answer, PROFILE, outcome="ok")
    _checked(INTERVIEW, PROFILE, "abstain", result)
    assert {"no_proposal", "editorial_reply_and_suggestion"} <= set(result.hints)


@pytest.mark.parametrize("outcome", ["abstain", "error"])
@pytest.mark.parametrize(
    ("task", "control", "links"),
    [
        *((EXTRACTION, c, r) for c in (True, False) for r in (True, False)),
        (CONSISTENCY, True, False),
        (CONSISTENCY, False, False),
        (INTERVIEW, False, True),
        (INTERVIEW, False, False),
    ],
)
def test_every_admissible_empty_case_passes_from_the_scorer_to_the_validator(
    task: str, control: bool, links: bool, outcome: str
) -> None:
    relations = [LINK] if links else []
    ref: Row
    if task == EXTRACTION:
        ref = {
            "expect_abstain": control,
            "entities": [{**EDA, "required": not control, "relations": relations}],
        }
        result = entities.score([], ref, outcome=outcome)
    elif task == CONSISTENCY:
        ref = {"expect_abstain": control, "findings": [] if control else [CLAIM]}
        result = findings.score([], ref, SOURCES, outcome=outcome)
    else:
        ref = {**PROFILE, "relations": relations}
        result = interview.score({}, ref, outcome=outcome)
    scores, _ = _checked(task, ref, outcome, result)
    facts = case_facts(Unit("case", "text", "en", task, {"reference": ref}))
    flips = {
        key: 0 if value is None else None for key, value in scores.items() if value in (0, None)
    }
    assert flips
    for key, flipped in flips.items():
        assert score_problems(task, outcome, {**scores, key: flipped}, facts)


def test_a_relation_through_an_ambiguous_target_is_a_hint() -> None:
    s, h = _extract({**ITEM, "relations": [{**LINK, "target": "Captain"}]})
    assert "ambiguous_relation_target" in h
    assert s["relation_precision"] is None


def test_relations_require_matching_source_target_and_type_and_count_once() -> None:
    links = [{**LINK, "target": "B"}, LINK, {**LINK, "type": "rival"}]
    s = _extract(
        {**ITEM, "relations": links},
        {**ITEM, "name": "Bo", "relations": [LINK]},
        refs=({**EDA, "relations": [LINK]}, BO),
    ).scores
    assert (s["relation_precision"], s["relation_recall"], s["precision"]) == (0.25, 1, 1)
    assert _turn({**ANSWER, "relations": [LINK, LINK]}).scores["task_success"] == 0


def test_a_shortened_quote_locates_through_its_span() -> None:
    assert (
        _check(_finding("forty years old", "thirty years old")).scores["passages_located_rate"] == 1
    )


@pytest.mark.parametrize("quote", ["never appeared", "forty years", ""])
def test_a_quote_must_occur_in_a_source(quote: str) -> None:
    s = _check(_finding(LEFT, quote)).scores
    assert (s["evidence_valid_rate"], s["passages_located_rate"]) == (0.5, 0)


def test_an_invented_extension_of_a_quote_is_invalid() -> None:
    assert _check(_finding(LEFT, RIGHT + " yesterday")).scores["evidence_valid_rate"] == 0.5


def test_two_quotes_locate_and_a_term_hits() -> None:
    s, h = _check({**_finding(*SOURCES, summary=""), "detail": "Her AGE!"})
    assert (s["claim_term_hits"], s["passages_located_rate"]) == (1, 1)
    assert "claim_term_hit" in h


def test_a_negated_claim_is_at_most_a_lexical_hint() -> None:
    s = _check(_finding(*SOURCES, summary="Das Alter ist hier kein Widerspruch")).scores
    assert s["claim_term_hits"] == 1
    assert "task_success" not in s


def test_right_quotes_without_a_claim_do_not_locate_a_success() -> None:
    s, h = _check(_finding(*SOURCES, summary="Voyage"))
    assert (s["quote_pairs_without_claim"], s["claim_term_hits"], s["passages_located_rate"]) == (
        1,
        0,
        1,
    )
    assert "quote_pair_without_claim" in h
    assert "task_success" not in s


def test_a_duplicate_finding_counts_once_and_never_as_unmatched() -> None:
    s = _check(_finding(*SOURCES), _finding(*SOURCES)).scores
    assert (s["duplicate_findings"], s["unmatched_findings"], s["claim_term_hits"]) == (1, 0, 1)


def test_a_finding_on_a_control_case_is_a_false_alarm() -> None:
    s = _check(_finding(), _finding(LEFT), ref={"expect_abstain": True, "findings": []}).scores
    assert (s["false_alarms_control"], s["unmatched_findings"], s["correct_abstention"]) == (
        2,
        0,
        0,
    )


def test_an_unmatched_finding_is_counted_not_judged() -> None:
    s = _check(_finding(LEFT, LEFT), _finding("The captain was")).scores
    assert (s["unmatched_findings"], s["false_alarms_control"]) == (2, 0)


def test_flexible_finding_cannot_consume_the_only_match_for_another() -> None:
    other = "She is now fifty years old"
    ref = {"findings": [CLAIM, {**CLAIM, "quotes": [LEFT, other]}]}
    s = _check(
        _finding(LEFT, RIGHT, other), _finding(LEFT, RIGHT), ref=ref, sources=[*SOURCES, other]
    ).scores
    assert s["passages_located_rate"] == 1


def test_a_negation_in_a_reply_is_not_scored() -> None:
    assert _turn(ANSWER) == _turn({**ANSWER, "reply": "Never flies", "suggestion": "No"})


@pytest.mark.parametrize("terms", [[], ["night"], [[" «!» "]]])
def test_invalid_groups_cannot_produce_a_coverage_score(terms: object) -> None:
    with pytest.raises(ValueError, match="content_terms"):
        _turn({**ANSWER, "content": "no i here"}, {**PROFILE, "content_terms": terms})


def test_content_groups_match_whole_normalized_terms_only() -> None:
    ref = {**PROFILE, "content_terms": [["night"], [" «Éda!» ", "Eda"]]}
    scores = _turn({**ANSWER, "content": "No i here, E\u0301DA."}, ref).scores
    assert scores["content_term_coverage"] == 0.5


def test_slot_values_match_case_insensitively_and_through_aliases() -> None:
    assert norm(" «E\u0301DA   E!» ") == "éda e"
    s, h = _turn(
        {
            **ANSWER,
            "name": "e",
            "aliases": ["e", "E"],
            "tags": ["PILOT", "new"],
            "content": "Pilots",
        }
    )
    assert (s["name_correct"], s["aliases_f1"], s["tags_f1"]) == (1, 1, 2 / 3)
    assert s["content_term_coverage"] == 0.5
    assert {"lexical_content_coverage", "editorial_reply_and_suggestion"} <= set(h)


def test_set_metrics_are_undefined_when_both_sides_are_empty() -> None:
    empty: Row = {"aliases": [], "tags": [], "relations": []}
    s = _turn({**ANSWER, **empty}, {**PROFILE, **empty}).scores
    assert s["aliases_f1"] is s["tags_f1"] is None
    assert s["task_success"] == 1
    assert _turn({**ANSWER, **empty}).scores["tags_f1"] == 0
    assert _turn({**ANSWER, **empty}).scores["task_success"] == 0


def test_an_error_makes_counts_undefined_and_the_success_zero() -> None:
    s = entities.score([ITEM], {"entities": [EDA]}, outcome="error").scores
    assert s["type_mismatches"] is None and s["task_success"] == 0


def test_consistency_has_no_task_success() -> None:
    assert "task_success" not in _check(_finding()).scores


def test_the_reference_scored_against_itself_is_perfect() -> None:
    assert _extract(ITEM).scores["task_success"] == 1
    assert _turn(ANSWER).scores["task_success"] == 1
    assert _check(_finding(*SOURCES)).scores["passages_located_rate"] == 1


@pytest.mark.parametrize(
    ("raw", "outcome", "length"),
    [
        (None, "ok", None),
        ("", "abstain", 0),
        ("é!", "ok", 2),
        ("bad", "error", None),
        ("{}", "unchanged", 2),
    ],
)
def test_hygiene_leaves_json_valid_to_the_portable_adapter(
    raw: str | None, outcome: str, length: int | None
) -> None:
    scores = hygiene.score(raw, outcome=outcome).scores
    assert scores["answer_chars"] == length
    assert scores.get("json_valid") is None


@pytest.mark.parametrize("outcome", ["ok", "abstain", "error"])
def test_combined_scores_validate_with_observed_denominators(outcome: str) -> None:
    ref = {"entities": [EDA]}
    facts = case_facts(Unit("case", "text", "en", EXTRACTION, {"reference": ref}))
    items = [ITEM] if outcome == "ok" else []
    raw = None if outcome == "error" else '{"items":[]}' if not items else '{"items":[{}]}'
    scores = {
        **entities.score(items, ref, outcome=outcome).scores,
        **hygiene.score(raw, outcome=outcome).scores,
        "json_valid": 1 if raw else None,
    }
    evidence = {
        "scored_predictions": bool(items),
        "scored_relations": False,
        "answer_text": raw is not None,
        "portable_answer": raw is not None,
    }
    assert score_problems(EXTRACTION, outcome, scores, facts, evidence=evidence) == []
    if outcome == "ok":
        assert score_problems(
            EXTRACTION, outcome, scores, facts, evidence={**evidence, "scored_predictions": False}
        )
