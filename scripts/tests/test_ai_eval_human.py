"""Offline proofs of product rewrites and the private human handover."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

import pytest

from scripts.ai_eval import contract as c
from scripts.ai_eval import human, runner
from scripts.ai_eval.__main__ import main
from scripts.ai_eval.adapters.app import AppAdapter
from scripts.ai_eval.adapters.fake import FakeAdapter
from scripts.ai_eval.dataset import load_dataset
from scripts.ai_eval.validate import validate_file

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

FIXTURES = runner.repository_root() / "scripts/ai_eval/fixtures"
ANSWER = (
    "Am unteren Pegel spürte ich das Rohr in den Zähnen.\n\n"
    "Über mir führte die Treppe vom Wasser weg. Auf der dritten Stufe lag ein blauer Handschuh.\n\n"
    "Ich legte die Hand auf den Stein. Das andere Ufer schwieg.\n\n"
    "Die Kirchturmuhr war von hier aus nicht zu sehen.\n\n"
    "Als die Schleuse zum zweiten Mal klackte, blieben noch sieben Minuten bis zur Ablösung.\n\n"
    "Ich notierte die Uhrzeit auf der Rückseite meines Fahrscheins.\n\n"
    "Die Uhr am Tor blieb dunkel."
)
FINDING = {
    "summary": "Fenja's age changes",
    "detail": "The two ages cannot both be true at the same moment.",
    "quotes": [
        {"quote": "Fenja was exactly twelve years old."},
        {"quote": "Fenja was fourteen years old."},
    ],
}


def private(parent: Path, name: str) -> Path:
    path = parent / name
    path.mkdir(mode=0o700)
    return path


def put(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    path.chmod(0o600)


def read(path: Path):
    return json.loads(path.read_bytes())


@dataclass(frozen=True)
class Run:
    file: Path
    raw: Path
    record: c.RunRecord

    def handover(self, index: int = 0) -> Path:
        case = self.record["cases"][index]
        return (
            self.raw
            / self.record["dataset"]["id"]
            / self.record["task"]
            / f"{case['case_id']}-r{case['repetition']}.json"
        )


async def sample(
    parent: Path,
    name: str,
    task: str,
    *,
    answers: tuple[str, ...] | None = None,
    budget: int = 0,
    repetitions: int = 1,
    omit_done: bool = False,
) -> Run:
    raw = private(parent, name)
    dataset_id = "rewrite-v1" if task == c.REWRITE else "knowledge-v1"
    data = load_dataset(
        FIXTURES,
        dataset_id,
        task=task,
        split="all" if task == c.REWRITE else "dev",
        langs=("de",) if task == c.REWRITE else ("en",),
    )
    scorers = {"domain": "1", "hygiene": "1"}
    if answers is None:
        record = await runner.run(
            data,
            FakeAdapter("empty"),
            task=task,
            limitations=[],
            execution={
                "kind": "fake",
                "form": "harness",
                "path": name,
                "code_version": "test",
                "stream": False,
                "repair_retry": False,
            },
            repetitions=repetitions,
            variant=name,
            declared={},
            scorers=scorers,
            max_calls=budget,
            keep_raw=raw,
        )
    else:
        with AppAdapter(
            task, provider="stand-in", stand_in_answers=answers, stand_in_omit_done=omit_done
        ) as adapter:
            record = await adapter.run(
                data,
                repetitions=repetitions,
                variant=name,
                code_version="test",
                declared={},
                scorers=scorers,
                max_calls=budget,
                keep_raw=raw,
            )
        assert adapter.database_dropped
        expected = budget if task == c.REWRITE else 1
        requests_received = len(adapter.requests)
        assert requests_received == expected
        assert adapter.booked_calls == 1
        assert record["totals"]["calls_listed"] == expected
        assert adapter.worker_environment == ["PATH"]
    path = runner.write_record(record, parent)
    assert not validate_file(path, datasets_root=FIXTURES).problems
    return Run(path, raw, record)


@pytest.fixture(scope="module")
def product(tmp_path_factory: pytest.TempPathFactory) -> tuple[Run, Run, Run, Run]:
    parent = tmp_path_factory.mktemp("human-product")
    data = load_dataset(FIXTURES, "rewrite-v1", task=c.REWRITE, split="all")
    first = cast("str", data.units[0].payload["passage"])
    second = cast("str", data.units[1].payload["passage"])

    def build(spec: tuple[str, str, dict[str, Any]]) -> Run:
        name, task, options = spec
        return asyncio.run(sample(parent, name, task, **options))

    # The four evaluations are independent — each its own worker process, stand-in
    # server on an ephemeral port and database — so they run side by side: about one
    # evaluation's wall-clock instead of four. One after another the setup took 19 s
    # alone and more than the suite's 30 s under load (2026-12-30: pytest-timeout
    # then ended each worker silently with "node down").
    with ThreadPoolExecutor(max_workers=4) as pool:
        changed, unchanged, consistency, failed = pool.map(
            build,
            (
                ("changed", c.REWRITE, {"answers": (ANSWER, second), "budget": 2}),
                ("unchanged", c.REWRITE, {"answers": (first,), "budget": 1}),
                (
                    "consistency",
                    c.CONSISTENCY,
                    {"answers": (json.dumps({"items": [FINDING]}),), "budget": 4},
                ),
                ("failed", c.REWRITE, {"answers": (ANSWER,), "budget": 1, "omit_done": True}),
            ),
        )
    return changed, unchanged, consistency, failed


@pytest.fixture
async def two_runs(tmp_path: Path) -> tuple[Run, Run]:
    return (
        await sample(tmp_path, "alpha", c.REWRITE, repetitions=3),
        await sample(tmp_path, "beta", c.REWRITE, repetitions=3),
    )


async def portable_knowledge(parent: Path, name: str = "portable", task: str = c.EXTRACTION) -> Run:
    from app.kernel.testing.vendor import chat_vendor
    from scripts.ai_eval.adapters.openai_compatible import OpenAICompatibleAdapter

    raw = private(parent, f"{name}-raw")
    answer = '{"reply":"No proposal.","slots":{}}' if task == c.INTERVIEW else '{"items":[]}'
    data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev", langs=("en",))
    with chat_vendor() as vendor:
        vendor.set_answer(answer)
        record = await OpenAICompatibleAdapter(vendor.base_url, "synthetic-model").run(
            data,
            repetitions=1,
            variant="portable",
            code_version="test",
            declared={},
            scorers={"domain": "1", "hygiene": "1"},
            max_calls=len(data.units),
            keep_raw=raw,
        )
    path = runner.write_record(record, parent)
    assert not validate_file(path, datasets_root=FIXTURES).problems
    return Run(path, raw, record)


async def product_knowledge(parent: Path, name: str = "product", task: str = c.EXTRACTION) -> Run:
    raw = private(parent, f"{name}-raw")
    data = load_dataset(FIXTURES, "knowledge-v1", task=task, split="dev", langs=("en",))
    with AppAdapter(task, provider="fake") as adapter:
        record = await adapter.run(
            data,
            repetitions=1,
            variant=name,
            code_version="test",
            declared={},
            scorers={"domain": "1", "hygiene": "1"},
            max_calls=runner.planned_calls(data, task, 1, adapter),
            keep_raw=raw,
        )
    assert adapter.database_dropped
    path = runner.write_record(record, parent)
    assert not validate_file(path, datasets_root=FIXTURES).problems
    return Run(path, raw, record)


@pytest.mark.parametrize("task", [c.EXTRACTION, c.CONSISTENCY, c.INTERVIEW])
@pytest.mark.parametrize("adapter_kind", ["fake", "product", "portable"])
async def test_prepare_knowledge_positive_chain_for_every_adapter(
    tmp_path: Path, task: str, adapter_kind: str
) -> None:
    suffix = task.split(".")[-1]
    if adapter_kind == "fake":
        run = await sample(tmp_path, f"fake-{suffix}", task)
    elif adapter_kind == "product":
        run = await product_knowledge(tmp_path, f"product-{suffix}", task)
    else:
        run = await portable_knowledge(tmp_path, f"portable-{suffix}", task)
    prepared = human.prepare_knowledge(
        run.file,
        run.raw,
        n=1,
        seed=2,
        out_dir=private(tmp_path, f"review-{adapter_kind}-{suffix}"),
    )
    sheet = (prepared / "sheet-1.md").read_text()
    assert "# Knowledge scoring check" in sheet
    assert "## p01" in sheet


async def test_a_portable_knowledge_run_reaches_the_check_sheet(tmp_path: Path) -> None:
    run = await portable_knowledge(tmp_path)
    handover = read(run.handover())
    assert handover["result_view"] is None
    assert handover["answer"] == '{"items":[]}'
    prepared = human.prepare_knowledge(
        run.file, run.raw, n=1, seed=2, out_dir=private(tmp_path, "review")
    )
    sheet = (prepared / "sheet-1.md").read_text()
    assert "Result view" in sheet
    assert '"items": []' in sheet


async def test_a_portable_handover_still_binds_its_raw_digest(tmp_path: Path) -> None:
    run = await portable_knowledge(tmp_path)
    for index in range(len(run.record["cases"])):
        handover = run.handover(index)
        take = read(handover)
        take["answer"] = '{"items": []}'
        put(handover, take)
    with pytest.raises(human.HumanError, match=r"invalid_handover: ext-[0-9]{2}-en-r1\.json"):
        human.prepare_knowledge(run.file, run.raw, n=1, seed=2, out_dir=private(tmp_path, "review"))


def replace_take(run: Run, index: int, *, answer: str | None = None) -> None:
    path = run.handover(index)
    take = read(path)
    case = run.record["cases"][index]
    if answer is None:
        take.update(outcome="error", answer=None)
        case.update(outcome="error", error_code="harness_error", answer_sha256=None, scores={})
    else:
        take.update(outcome="ok", answer=answer)
        case.update(
            outcome="ok",
            answer_sha256=hashlib.sha256(answer.encode()).hexdigest(),
            scores={"answer_chars": len(answer)},
        )
    put(path, take)
    run.record["totals"] = c.totals(run.record["cases"])
    put(run.file, run.record)


def prepare(
    parent: Path,
    runs: tuple[Run, Run],
    *,
    name: str = "review",
    raters: int = 1,
    seed: int = 72,
) -> Path:
    a, b = runs
    return human.prepare_rewrite(
        a.file, a.raw, b.file, b.raw, raters=raters, seed=seed, out_dir=private(parent, name)
    )


def ratings(path: Path, rater: int, verdicts: list[str]) -> None:
    pairs = read(path / "key.json")["pairs"]
    put_ballot(
        path,
        rater,
        {
            pair: dict.fromkeys((*human.CRITERIA, "overall"), verdict)
            | {"reason": "Private review reason."}
            for pair, verdict in zip(pairs, verdicts, strict=True)
        },
    )


def sheet_id(sheet: str) -> str:
    match = re.search(r"^Sheet ID: `([a-f0-9]{64})`$", sheet, re.MULTILINE)
    assert match is not None
    return match[1]


def put_ballot(path: Path, rater: int, votes: dict[str, dict[str, str]]) -> None:
    identity = sheet_id((path / f"sheet-{rater}.md").read_text())
    put(path / f"ratings-{rater}.json", {"sheet_id": identity, "ratings": votes})


def sheet_items(sheet: str) -> str:
    # Ignore the opaque, per-sheet identifier and template.
    return sheet[sheet.index("\n## p") :]


def test_several_hunks_rebuild_the_complete_passage(product: tuple[Run, Run, Run, Run]) -> None:
    run = product[0]
    assert read(run.handover())["answer"] == ANSWER


def test_an_unchanged_passage_is_not_an_abstention(product: tuple[Run, Run, Run, Run]) -> None:
    run = product[1]
    assert run.record["cases"][0]["outcome"] == "unchanged"
    assert run.record["totals"]["n_abstain"] == 0
    assert (
        read(run.handover())["answer"]
        == load_dataset(FIXTURES, "rewrite-v1", task=c.REWRITE, split="all")
        .units[0]
        .payload["passage"]
    )


def test_an_unchanged_rewrite_passage_records_no_versions_and_says_so(
    product: tuple[Run, Run, Run, Run],
) -> None:
    changed, unchanged, *_ = product
    for run, index in ((changed, 1), (unchanged, 0)):
        case = run.record["cases"][index]
        assert case["prompt_version"] is case["schema_version"] is None
        assert "versions_not_recorded_for_unchanged" in run.record["limitations"]
    case = changed.record["cases"][0]
    assert case["prompt_version"] and case["schema_version"]
    assert changed.record["prompt"]["fingerprint"] == case["prompt_version"]
    assert changed.record["output_schema"]["fingerprint"] == case["schema_version"]
    assert unchanged.record["prompt"] == {"key": None, "fingerprint": None}
    assert unchanged.record["output_schema"] == {"fingerprint": None}


async def test_canonical_stability_is_measured_on_the_product_result(tmp_path: Path) -> None:
    answer = "Unruhig blieb es.  \n"
    run = await sample(tmp_path, "canonical", c.REWRITE, answers=(answer,), budget=1)
    assert read(run.handover())["answer"] == answer
    assert run.record["cases"][0]["scores"]["canonical_stable"] == 0
    assert run.record["cases"][0]["scores"]["canonical_delta_chars"] == 3
    assert "raw_generation_not_accessible" in run.record["limitations"]


def test_the_rewrite_call_is_the_audited_row(product: tuple[Run, Run, Run, Run]) -> None:
    for run, outcome in ((product[0], "ok"), (product[3], "error")):
        case = run.record["cases"][0]
        assert case["outcome"] == outcome
        assert case["calls_complete"] and case["attempts"] == 1
        [call] = case["calls"]
        assert call["role"] == "primary" and call["outcome"] == outcome
        assert call["input_tokens"] is not None
        assert run.record["execution"]["repair_retry"] is False


def test_the_rewrite_fixture_set_loads() -> None:
    data = load_dataset(FIXTURES, "rewrite-v1", task=c.REWRITE, split="all")
    assert len(data.units) == len(data.texts) == 10
    assert data.languages == ("de",)
    assert all(text.split is None for text in data.texts)
    for unit in data.units:
        assert 300 <= len(cast("str", unit.payload["passage"])) <= 600
        assert 0 < len(cast("str", unit.payload["instruction"])) <= 200


def test_the_take_rule_selects_the_first_usable_repetition(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    a, _ = two_runs
    replace_take(a, 0)
    replace_take(a, 1, answer="Selected synthetic answer.")
    replace_take(a, 2, answer="Later synthetic answer.")
    a.record["cases"][1:3] = reversed(a.record["cases"][1:3])
    put(a.file, a.record)
    sheet = (prepare(tmp_path, two_runs) / "sheet-1.md").read_text()
    assert "Later synthetic answer." in sheet
    assert "Selected synthetic answer." not in sheet


def test_an_unchanged_take_is_rated_as_the_base_passage(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    path = prepare(tmp_path, two_runs)
    passage = read(two_runs[0].handover())["answer"].splitlines()[0]
    assert (path / "sheet-1.md").read_text().count(passage) == 3


def test_a_case_without_a_take_in_both_runs_is_an_incomplete_pair(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    a, _ = two_runs
    for i in range(3):
        replace_take(a, i)
    path = prepare(tmp_path, two_runs)
    ratings(path, 1, ["tie"] * 9)
    result = human.tally(path)
    assert result["incomplete_pairs"] == [a.record["cases"][0]["case_id"]]
    assert result["errors"] == {"a": 3, "b": 0}
    assert result["raters"][0]["summary"]["overall"]["tie"] == 9


@pytest.mark.parametrize("damage", ["swapped", "replaced", "missing", "outcome", "symlink"])
def test_a_raw_file_that_does_not_hash_to_its_record_is_refused(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    damage: str,
) -> None:
    a, _ = two_runs
    path = a.handover()
    if damage == "missing":
        path.unlink()
    elif damage == "symlink":
        text = path.read_bytes()
        path.unlink()
        target = tmp_path / "substitute.json"
        target.write_bytes(text)
        target.chmod(0o600)
        path.symlink_to(target)
    else:
        take = read(a.handover(1) if damage == "swapped" else path)
        if damage == "replaced":
            take["answer"] = "Replacement synthetic answer"
        if damage == "outcome":
            take["outcome"] = "ok"
        put(path, take)
    with pytest.raises(ValueError, match=path.name):
        prepare(tmp_path, two_runs)
    assert not list((tmp_path / "review").iterdir())


def test_a_rewrite_result_reaches_the_rating_sheet_end_to_end(
    tmp_path: Path,
    product: tuple[Run, Run, Run, Run],
) -> None:
    path = prepare(tmp_path, (product[0], product[1]))
    sheet = (path / "sheet-1.md").read_text()
    assert all(line in sheet for line in ANSWER.splitlines())
    assert len(read(path / "key.json")["pairs"]) == 1


def test_a_consistency_result_view_reaches_the_check_sheet(
    tmp_path: Path,
    product: tuple[Run, Run, Run, Run],
) -> None:
    run = product[2]
    path = private(tmp_path, "knowledge")
    assert (
        main(
            [
                "human",
                "prepare-knowledge",
                str(run.file),
                str(run.raw),
                "--n",
                "1",
                "--seed",
                "2",
                "--out",
                str(path),
            ]
        )
        == 0
    )
    sheet = (path / "sheet-1.md").read_text()
    assert cast("str", FINDING["summary"]) in sheet and cast("str", FINDING["detail"]) in sheet
    assert "Fenja was fourteen years old." in sheet
    [line] = read(path / "key.json")["pairs"]
    put_ballot(path, 1, {line: {"verdict": "partly", "reason": "Synthetic input."}})
    assert human.tally(path)["raters"][0]["summary"]["verdict"] == {
        "confirmed": 0,
        "partly_confirmed": 1,
        "denied": 0,
    }


def test_sides_are_balanced_and_reproducible(tmp_path: Path, two_runs: tuple[Run, Run]) -> None:
    one = prepare(tmp_path, two_runs, raters=2)
    two = prepare(tmp_path, two_runs, name="second")
    other_seed = prepare(tmp_path, two_runs, name="other-seed", seed=73)
    sides = [pair["left"] for pair in read(one / "key.json")["pairs"].values()]
    assert sides.count("a") == sides.count("b") == 5
    mapping = {
        pair["takes"]["a"]["case_id"]: pair["left"]
        for pair in read(one / "key.json")["pairs"].values()
    }
    assert mapping == {
        pair["takes"]["a"]["case_id"]: pair["left"]
        for pair in read(two / "key.json")["pairs"].values()
    }
    assert mapping != {
        pair["takes"]["a"]["case_id"]: pair["left"]
        for pair in read(other_seed / "key.json")["pairs"].values()
    }
    sheets = [
        (path / name).read_text()
        for path, name in (
            (one, "sheet-1.md"),
            (two, "sheet-1.md"),
            (one, "sheet-2.md"),
        )
    ]
    assert sheet_items(sheets[0]) == sheet_items(sheets[1]) == sheet_items(sheets[2])
    assert len({sheet_id(sheet) for sheet in sheets}) == 3


def test_a_directory_inside_the_repository_is_refused(two_runs: tuple[Run, Run]) -> None:
    a, b = two_runs
    with pytest.raises(ValueError, match="unsafe_directory"):
        human.prepare_rewrite(
            a.file, a.raw, b.file, b.raw, seed=13, out_dir=runner.repository_root()
        )


def test_the_key_file_is_not_part_of_a_sheet(tmp_path: Path, two_runs: tuple[Run, Run]) -> None:
    path = prepare(tmp_path, two_runs)
    sheet = (path / "sheet-1.md").read_text()
    key = path / "key.json"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    for run in two_runs:
        assert hashlib.sha256(run.file.read_bytes()).hexdigest() not in sheet
        assert run.file.name not in sheet
        assert run.record["cases"][0]["case_id"] not in sheet


def test_one_rater_is_labelled_and_reports_no_agreement(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    path = prepare(tmp_path, two_runs)
    ratings(path, 1, ["left"] * 10)
    result = human.tally(path)
    assert result["agreement"] == []
    assert result["limitations"] == ["single_rater"]
    assert result["note"] == "single judgement; no agreement is reported"


def test_two_raters_are_shown_apart_before_their_agreement(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    path = prepare(tmp_path, two_runs, raters=2)
    ratings(path, 1, ["left"] * 10)
    ratings(path, 2, ["left"] * 7 + ["tie"] * 3)
    result = human.tally(path)
    assert [r["rater"] for r in result["raters"]] == [1, 2]
    assert [r["summary"]["overall"]["tie"] for r in result["raters"]] == [0, 3]
    assert result["agreement"][0]["criteria"]["overall"]["percent"] == 70


def test_kappa_is_given_only_when_defined(tmp_path: Path, two_runs: tuple[Run, Run]) -> None:
    path = prepare(tmp_path, two_runs, raters=4)
    ratings(path, 1, ["tie"] * 10)
    ratings(path, 2, ["tie"] * 10)
    ratings(path, 3, ["left"] * 5 + ["tie"] * 5)
    ratings(path, 4, ["left"] * 5 + ["tie"] * 5)
    r12, r13, _, _, _, r34 = human.tally(path)["agreement"]
    assert r12["criteria"]["overall"]["reason"] == "kappa_undefined"
    assert r12["criteria"]["overall"]["kappa"] is None
    # A constant rater and a mixed rater: observed = expected = 0.5, kappa = 0.
    assert r13["criteria"]["overall"]["reason"] is None
    assert r13["criteria"]["overall"]["kappa"] == 0.0
    assert r34["criteria"]["overall"]["kappa"] == 1.0


def test_all_ties_give_no_win_share(tmp_path: Path, two_runs: tuple[Run, Run]) -> None:
    path = prepare(tmp_path, two_runs)
    ratings(path, 1, ["tie"] * 10)
    overall = human.tally(path)["raters"][0]["summary"]["overall"]
    assert overall["win_share_a"] is overall["interval"] is None


def test_the_tally_carries_no_text_and_binds_each_text_to_its_case(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    path = prepare(tmp_path, two_runs)
    ratings(path, 1, ["left"] * 10)
    result = human.tally(path)
    content = json.dumps(result, ensure_ascii=False)
    assert "Private review reason." not in content
    a, b = two_runs
    assert [run["sha256"] for run in result["runs"].values()] == [
        hashlib.sha256(run.file.read_bytes()).hexdigest() for run in (a, b)
    ]
    assert result["dataset_sha256"] == a.record["dataset"]["sha256"]
    assert result["runs"]["a"]["scorers"] == a.record["scorers"]
    for row in result["raters"][0]["verdicts"]:
        assert row["verdicts"]["overall"] == read(path / "key.json")["pairs"][row["id"]]["left"]
        for side, run in (("a", a), ("b", b)):
            rated = row["takes"][side]
            case = next(ca for ca in run.record["cases"] if ca["case_id"] == rated["case_id"])
            assert rated == {
                key: case[key] for key in ("case_id", "lang", "repetition", "answer_sha256")
            }
            assert read(run.handover())["answer"].splitlines()[0] not in content


@pytest.mark.parametrize("task", [c.EXTRACTION, c.INTERVIEW])
async def test_the_knowledge_sheet_draws_its_sample_reproducibly(tmp_path: Path, task: str) -> None:
    run = await sample(tmp_path, "knowledge", task)
    # Product knowledge exposes the structured result, not a string answer.
    for i, case in enumerate(run.record["cases"]):
        view: dict[str, object] = (
            {"items": []} if task == c.EXTRACTION else {"reply": "Synthetic reply"}
        )
        raw = read(run.handover(i))
        put(run.handover(i), raw | {"answer": None, "result_view": view})
        case["answer_sha256"] = hashlib.sha256(c.canonical_json(view)).hexdigest()
    put(run.file, run.record)
    paths = [
        human.prepare_knowledge(run.file, run.raw, n=2, seed=28, out_dir=private(tmp_path, name))
        for name in ("one", "two")
    ]
    sheets = [sheet_items((path / "sheet-1.md").read_text()) for path in paths]
    assert sheets[0] == sheets[1]
    assert sheets[0].count("\n## p") == 2
    assert "agree" in sheets[0] and "disagree" in sheets[0]


def test_the_consistency_sheet_asks_whether_the_stated_contradiction_is_true(
    tmp_path: Path,
    product: tuple[Run, Run, Run, Run],
) -> None:
    run = product[2]
    path = human.prepare_knowledge(
        run.file, run.raw, n=1, seed=2, out_dir=private(tmp_path, "knowledge")
    )
    sheet = (path / "sheet-1.md").read_text()
    assert "Is the stated contradiction true (yes, no or partly)?" in sheet


def test_cli_prepares_and_writes_the_text_free_tally(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    capsys: pytest.CaptureFixture[str],
) -> None:
    a, b = two_runs
    path = private(tmp_path, "cli")
    assert (
        main(
            [
                "human",
                "prepare-rewrite",
                str(a.file),
                str(a.raw),
                str(b.file),
                str(b.raw),
                "--seed",
                "3",
                "--out",
                str(path),
            ]
        )
        == 0
    )
    ratings(path, 1, ["tie"] * 10)
    out = tmp_path / "tally.json"
    assert main(["human", "tally", str(path), "--out", str(out)]) == 0
    assert read(out) == human.tally(path)
    assert "Private review reason." not in capsys.readouterr().out


def test_rewrite_run_cli_requires_explicit_call_budget(tmp_path: Path) -> None:
    assert (
        main(
            [
                "run",
                "--adapter",
                "app",
                "--provider",
                "fake",
                "--task",
                c.REWRITE,
                "--dataset",
                "rewrite-v1",
                "--split",
                "all",
                "--variant",
                "cli",
                "--out",
                str(tmp_path),
            ]
        )
        == 2
    )
    assert not list(tmp_path.iterdir())


def test_rewrite_run_cli_uses_the_product_path(tmp_path: Path) -> None:
    raw = private(tmp_path, "raw")
    out = tmp_path / "records"
    assert (
        main(
            [
                "run",
                "--adapter",
                "app",
                "--provider",
                "stand-in",
                "--task",
                c.REWRITE,
                "--dataset",
                "rewrite-v1",
                "--split",
                "all",
                "--variant",
                "cli",
                "--max-calls",
                "1",
                "--keep-raw",
                str(raw),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    [file] = out.glob("*.json")
    record = read(file)
    assert not validate_file(file, datasets_root=FIXTURES).problems
    assert record["execution"]["form"] == "product-stand-in"
    assert record["totals"]["calls_listed"] == 1
    assert record["cases"][0]["outcome"] == "ok"


def test_markdown_in_a_take_stays_inside_the_literal_block(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    replace_take(two_runs[0], 0, answer="First line.\r![Synthetic marker](local-image.png)")
    sheet = (prepare(tmp_path, two_runs) / "sheet-1.md").read_text()
    assert "    First line.\n    ![Synthetic marker](local-image.png)" in sheet


async def test_unknown_run_hint_is_refused_before_sheet_creation(tmp_path: Path) -> None:
    run = await sample(tmp_path, "unknown-hint", c.INTERVIEW)
    planted = "![Synthetic metadata](local-image.png)"
    for i, case in enumerate(run.record["cases"]):
        view = {"reply": "Synthetic reply"}
        raw = read(run.handover(i))
        put(run.handover(i), raw | {"answer": None, "result_view": view})
        case["answer_sha256"] = hashlib.sha256(c.canonical_json(view)).hexdigest()
        case["hints"].append(planted)
    put(run.file, run.record)
    out = private(tmp_path, "review-hint")
    with pytest.raises(human.HumanError, match="invalid_run:") as denied:
        human.prepare_knowledge(run.file, run.raw, n=1, seed=3, out_dir=out)
    assert planted not in str(denied.value)
    assert not list(out.iterdir())


def test_key_accepts_a_registry_language_outside_the_old_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import dataset as dataset_module

    registry = tmp_path / "locales.json"
    registry.write_text(json.dumps({"locales": ["es", "de", "en", "fr"]}), encoding="utf-8")
    monkeypatch.setattr(dataset_module, "_LOCALES_PATH", registry, raising=False)
    directory = private(tmp_path, "key")
    key: dict[str, Any] = {
        "task": c.EXTRACTION,
        "raters": 1,
        "runs": {"a": {"sha256": "a" * 64, "scorers": {"domain": "1"}}},
        "dataset_sha256": "b" * 64,
        "sheet_nonce": "c" * 64,
        "pairs": {
            "p01.1": {
                "takes": {
                    "a": {
                        "case_id": "text-01-es",
                        "lang": "es",
                        "repetition": 1,
                        "answer_sha256": "d" * 64,
                    }
                }
            }
        },
        "incomplete_pairs": [],
        "errors": {"a": 0},
    }
    put(directory / "key.json", key)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        parsed = human._read_key(fd)  # pyright: ignore[reportPrivateUsage]
    finally:
        os.close(fd)
    assert parsed == key


@pytest.mark.parametrize("difference", ["seed", "runs"])
def test_a_same_size_foreign_ballot_is_refused(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    difference: str,
) -> None:
    source = prepare(tmp_path, two_runs)
    ratings(source, 1, ["left"] * 10)
    if difference == "runs":
        replace_take(two_runs[0], 0, answer="A different synthetic take.")
    destination = prepare(
        tmp_path,
        two_runs,
        name="second",
        seed=3 if difference == "seed" else 72,
    )
    foreign = (source / "ratings-1.json").read_bytes()
    target = destination / "ratings-1.json"
    target.write_bytes(foreign)
    target.chmod(0o600)
    with pytest.raises(ValueError, match=r"invalid_ratings: ratings-1\.json"):
        human.tally(destination)


def test_a_ballot_is_bound_to_the_side_mapping_and_rater(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
) -> None:
    path = prepare(tmp_path, two_runs, raters=2)
    ratings(path, 1, ["left"] * 10)
    put(path / "ratings-2.json", read(path / "ratings-1.json"))
    with pytest.raises(ValueError, match=r"invalid_ratings: ratings-2\.json"):
        human.tally(path)
    ratings(path, 2, ["right"] * 10)
    key = read(path / "key.json")
    pair = next(iter(key["pairs"].values()))
    pair["left"] = "b" if pair["left"] == "a" else "a"
    put(path / "key.json", key)
    with pytest.raises(ValueError, match=r"invalid_ratings: ratings-1\.json"):
        human.tally(path)


@pytest.mark.parametrize("damage", ["different_case", "duplicate_case", "rated_as_incomplete"])
def test_inconsistent_rewrite_pairs_are_refused(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    damage: str,
) -> None:
    path = prepare(tmp_path, two_runs)
    ratings(path, 1, ["left"] * 10)
    key = read(path / "key.json")
    first, second, *_ = key["pairs"].values()
    if damage == "different_case":
        second["takes"]["b"] = first["takes"]["b"]
    elif damage == "duplicate_case":
        second["takes"] = first["takes"]
    else:
        key["incomplete_pairs"] = [first["takes"]["a"]["case_id"]]
    put(path / "key.json", key)
    with pytest.raises(ValueError, match=r"invalid_key: key\.json"):
        human.tally(path)


@pytest.mark.parametrize(
    ("field", "changed"),
    [("postgres", "19.0"), ("pgvector", "0.8.2"), ("schema_revision", "b23c4d")],
)
def test_rewrite_refuses_different_database_states(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    field: Literal["postgres", "pgvector", "schema_revision"],
    changed: str,
) -> None:
    a, b = two_runs
    for run in (a, b):
        run.record["environment"].update(
            postgres="17.4",
            pgvector="0.8.1",
            schema_revision="a12b3c",
        )
    b.record["environment"][field] = changed
    for run in (a, b):
        run.record["compatibility_key"] = c.compatibility_key(run.record)
        put(run.file, run.record)
        assert not validate_file(run.file, datasets_root=FIXTURES).problems
    with pytest.raises(ValueError, match="database_state"):
        prepare(tmp_path, two_runs)
    assert not list((tmp_path / "review").iterdir())


async def test_consistency_reviews_unmatched_without_counting_a_reference_hit(
    tmp_path: Path,
) -> None:
    unmatched = {
        "summary": "The station clock jumps back",
        "detail": "A synthetic unindexed claim.",
        "quotes": [{"quote": "There is no station clock in these chapters."}],
    }
    duplicate = FINDING | {"summary": "Duplicate synthetic claim"}
    run = await sample(
        tmp_path,
        "mixed-findings",
        c.CONSISTENCY,
        answers=(json.dumps({"items": [FINDING, duplicate, unmatched]}),),
        budget=4,
    )
    assert run.record["cases"][0]["scores"]["unmatched_findings"] == 1
    assert run.record["cases"][0]["scores"]["duplicate_findings"] == 1
    path = human.prepare_knowledge(
        run.file,
        run.raw,
        n=1,
        seed=2,
        out_dir=private(tmp_path, "review-findings"),
    )
    sheet = (path / "sheet-1.md").read_text()
    assert sheet.count("Located reference") == 1
    assert "Unmatched prediction" in sheet and "The station clock jumps back" in sheet
    assert "Duplicate synthetic claim" not in sheet
    pairs = read(path / "key.json")["pairs"]
    put_ballot(path, 1, {pair: {"verdict": "yes"} for pair in pairs})
    result = human.tally(path)["raters"][0]
    assert result["summary"]["verdict"] == {"confirmed": 1, "partly_confirmed": 0, "denied": 0}
    assert result["summary"]["unmatched"] == {"confirmed": 1, "partly_confirmed": 0, "denied": 0}
    assert {row["classification"] for row in result["verdicts"]} == {"located", "unmatched"}


@pytest.mark.parametrize("source", ["record", "key"])
def test_scorer_credential_names_are_refused_without_echo(
    tmp_path: Path,
    two_runs: tuple[Run, Run],
    source: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    recognizable = "github_pat_" + "SyntheticMarker" * 2
    a, b = two_runs
    out = private(tmp_path, "out")
    if source == "record":
        a.record["scorers"][recognizable] = "1"
        a.record["compatibility_key"] = c.compatibility_key(a.record)
        put(a.file, a.record)
        arguments = [
            "human",
            "prepare-rewrite",
            str(a.file),
            str(a.raw),
            str(b.file),
            str(b.raw),
            "--seed",
            "72",
            "--out",
            str(out),
        ]
    else:
        path = prepare(tmp_path, two_runs)
        ratings(path, 1, ["left"] * 10)
        key = read(path / "key.json")
        key["runs"]["a"]["scorers"][recognizable] = "1"
        put(path / "key.json", key)
        arguments = ["human", "tally", str(path), "--out", str(out / "tally.json")]
    status = main(arguments)
    messages = capsys.readouterr()
    assert not (recognizable in messages.out or recognizable in messages.err)
    assert status == 2
    assert not list(out.iterdir())
