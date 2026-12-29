from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from scripts.ai_eval.dataset import ENTITY_TYPES, DatasetError, fingerprint, load_dataset

if TYPE_CHECKING:
    from pathlib import Path

EXTRACT = "knowledge.extract-entities"
CONSISTENCY = "knowledge.check-consistency"
INTERVIEW = "knowledge.entity-interview"
REWRITE = "writing.rewrite"


def _write(file: Path, payload: dict[str, object]) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return file


def _manifest(
    root: Path,
    task: str,
    *,
    confirmations: list[object] | None = None,
    languages: list[str] | None = None,
) -> Path:
    if confirmations is None:
        confirmations = [
            {
                "contributor": "Fixture Author",
                "date": "2026-12-27",
                "statement": "Original synthetic fixture",
            }
        ]
    return _write(
        root / "tiny" / "manifest.json",
        {
            "id": "tiny",
            "version": 1,
            "languages": (
                (["de"] if task == REWRITE else ["de", "en"]) if languages is None else languages
            ),
            "tasks": {task: {}},
            "review": "single",
            "rights": {
                "statement": "Licensed for redistribution",
                "origin": "original",
                "confirmations": confirmations,
            },
        },
    )


def _case(
    root: Path,
    task: str,
    *,
    index: int = 1,
    split: str = "dev",
    entity_type: str = "character",
    content_terms: object = (("met", "encountered"), ("Bo",)),
    quote: str = "E\u0301da   met Bo.",
    bodies: list[str] | None = None,
    expect_abstain: bool = False,
    reviewer: str = "Fixture Author",
    langs: tuple[str, ...] = ("de", "en"),
) -> Path:
    text_id = f"text-{index:02}"
    target = root / "tiny" / "cases"
    data: dict[str, object] = {
        "task": task,
        "text_id": text_id,
        "title": f"Text {index}",
        "authors": ["Fixture Author"],
        "reviewed_by": reviewer,
    }
    unit: dict[str, object]
    if task == REWRITE:
        unit = {"passage": "A made-up passage.", "instruction": "Shorten it."}
        langs = ("de",)
    else:
        target /= task
        data["split"] = split
        if task == EXTRACT:
            unit = {
                "novel_title": "Fixture",
                "chapter_title": "Chapter",
                "body": "Eda met Bo.",
                "reference": {
                    "entities": [
                        {
                            "name": "Eda",
                            "type": entity_type,
                            "aliases": [],
                            "required": True,
                            "relations": [],
                        }
                    ],
                    "expect_abstain": expect_abstain,
                },
            }
        elif task == CONSISTENCY:
            unit = {
                "novel_title": "Fixture",
                "chapter_title": "Chapter",
                "bodies": bodies if bodies is not None else ["Éda met Bo.", "Bo did not meet Éda."],
                "reference": {
                    "findings": [
                        {"quotes": [quote, "Bo did not meet Éda."], "match_terms": ["met"]}
                    ],
                    "expect_abstain": expect_abstain,
                },
            }
        else:
            unit = {
                "novel_title": "Fixture",
                "entity_type": entity_type,
                "text": "Eda met Bo.",
                "reference": {
                    "name": "Eda",
                    "aliases": [],
                    "tags": [],
                    "content_terms": content_terms,
                    "relations": [],
                },
            }
    data["units"] = dict.fromkeys(langs, unit)
    return _write(target / f"{text_id}.json", data)


@pytest.mark.parametrize(
    "terms",
    [
        None,
        [],
        "night",
        ["night"],
        [42],
        [[]],
        [["night"], []],
        [[False]],
        [[""]],
        [["night", "   "]],
        [["night"], ["day", " «…!» "]],
    ],
)
def test_invalid_interview_content_terms_are_rejected_at_load(
    tmp_path: Path, terms: object
) -> None:
    _manifest(tmp_path, INTERVIEW)
    _case(tmp_path, INTERVIEW, content_terms=terms)
    with pytest.raises(DatasetError, match=r"text-01\.json.*units\.de\.reference\.content_terms"):
        load_dataset(tmp_path, "tiny", task=INTERVIEW, split="all")


def test_valid_interview_content_groups_survive_loading(tmp_path: Path) -> None:
    _manifest(tmp_path, INTERVIEW)
    groups = [[" «Éda!» ", "Eda"], ["met Bo"]]
    _case(tmp_path, INTERVIEW, content_terms=groups)
    units = load_dataset(tmp_path, "tiny", task=INTERVIEW, split="all").units
    assert len(units) == 2
    for unit in units:
        reference = unit.payload["reference"]
        assert isinstance(reference, dict) and reference["content_terms"] == groups


@pytest.mark.parametrize("task", [EXTRACT, INTERVIEW])
def test_a_case_with_an_unknown_entity_type_is_refused_naming_the_file(
    tmp_path: Path, task: str
) -> None:
    _manifest(tmp_path, task)
    case = _case(tmp_path, task, entity_type="not-an-entity")
    with pytest.raises(DatasetError, match=r"text-01\.json.*type") as error:
        load_dataset(tmp_path, "tiny", task=task, split="all")
    assert str(case) in str(error.value)
    assert "not-an-entity" not in str(error.value)


def test_a_reference_quote_missing_from_its_chapter_is_refused(tmp_path: Path) -> None:
    _manifest(tmp_path, CONSISTENCY)
    _case(tmp_path, CONSISTENCY, quote="This does not appear.")
    with pytest.raises(DatasetError, match=r"text-01\.json.*quotes"):
        load_dataset(tmp_path, "tiny", task=CONSISTENCY, split="all")


def test_reference_quotes_are_normalized_and_the_inclusive_limit_is_accepted(
    tmp_path: Path,
) -> None:
    _manifest(tmp_path, CONSISTENCY)
    second = "Bo did not meet Éda."
    first = "Éda met Bo.".ljust(12_000 - len(second), "x")
    _case(tmp_path, CONSISTENCY, bodies=[first, second])
    assert len(load_dataset(tmp_path, "tiny", task=CONSISTENCY, split="all").units) == 2


def test_a_consistency_case_over_one_chapter_group_is_refused(tmp_path: Path) -> None:
    _manifest(tmp_path, CONSISTENCY)
    _case(tmp_path, CONSISTENCY, bodies=["Éda met Bo." + "x" * 11_990, "Bo did not meet Éda."])
    with pytest.raises(DatasetError, match=r"text-01\.json.*bodies"):
        load_dataset(tmp_path, "tiny", task=CONSISTENCY, split="all")


@pytest.mark.parametrize("task", [EXTRACT, CONSISTENCY])
def test_an_abstention_reference_with_a_required_entity_or_finding_is_refused(
    tmp_path: Path,
    task: str,
) -> None:
    _manifest(tmp_path, task)
    _case(tmp_path, task, expect_abstain=True)
    with pytest.raises(DatasetError, match=r"text-01\.json.*expect_abstain"):
        load_dataset(tmp_path, "tiny", task=task, split="all")


def test_a_split_is_required(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="split"):
        load_dataset(tmp_path, "tiny", task=EXTRACT)  # pyright: ignore[reportCallIssue]


def test_rewrite_accepts_only_split_all(tmp_path: Path) -> None:
    _manifest(tmp_path, REWRITE)
    _case(tmp_path, REWRITE)
    with pytest.raises(DatasetError, match="split"):
        load_dataset(tmp_path, "tiny", task=REWRITE, split="dev")
    dataset = load_dataset(tmp_path, "tiny", task=REWRITE, split="all")
    assert [unit.case_id for unit in dataset.units] == ["text-01-de"]
    assert dataset.texts[0].split is None


@pytest.fixture
def ten_cases(tmp_path: Path) -> Path:
    _manifest(tmp_path, EXTRACT)
    for index in range(10, 0, -1):
        _case(tmp_path, EXTRACT, index=index, split="dev" if index <= 6 else "heldout")
    return tmp_path


def test_the_split_selects_only_its_cases(ten_cases: Path) -> None:
    dataset = load_dataset(ten_cases, "tiny", task=EXTRACT, split="heldout")
    assert [text.text_id for text in dataset.texts] == ["text-07", "text-08", "text-09", "text-10"]
    assert len(dataset.units) == 8
    assert dataset.id == "tiny"
    assert dataset.version == 1
    assert dataset.sha256 == fingerprint(ten_cases, "tiny")


def test_the_development_split_never_contains_a_heldout_case(ten_cases: Path) -> None:
    dataset = load_dataset(ten_cases, "tiny", task=EXTRACT, split="dev")
    assert [text.text_id for text in dataset.texts] == [f"text-{i:02}" for i in range(1, 7)]
    assert {text.split for text in dataset.texts} == {"dev"}
    assert len(dataset.units) == 12


def test_a_language_filter_selects_its_units(ten_cases: Path) -> None:
    dataset = load_dataset(ten_cases, "tiny", task=EXTRACT, split="heldout", langs=("en",))
    assert [unit.case_id for unit in dataset.units] == [f"text-{i:02}-en" for i in range(7, 11)]
    assert dataset.languages == ("en",)


def test_case_language_coverage_is_checked_before_filtering(tmp_path: Path) -> None:
    _manifest(tmp_path, EXTRACT)
    _case(tmp_path, EXTRACT)
    _case(tmp_path, EXTRACT, index=2, split="heldout", langs=("de",))
    with pytest.raises(DatasetError, match=r"text-02\.json.*units"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="dev", langs=("de",))


def test_a_manifest_without_rights_confirmations_is_refused(tmp_path: Path) -> None:
    _manifest(tmp_path, EXTRACT, confirmations=[])
    with pytest.raises(DatasetError, match=r"manifest\.json.*rights\.confirmations"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")


def test_single_review_with_an_unrelated_reviewer_is_refused(tmp_path: Path) -> None:
    _manifest(tmp_path, EXTRACT)
    _case(tmp_path, EXTRACT, reviewer="Other Fixture Person")
    with pytest.raises(DatasetError, match=r"text-01\.json.*reviewed_by"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")


def test_the_fingerprint_covers_manifest_and_every_case_file(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, EXTRACT)
    case = _case(tmp_path, EXTRACT)
    heldout = _case(tmp_path, EXTRACT, index=2, split="heldout")
    original = fingerprint(tmp_path, "tiny")
    for file in (manifest, case, heldout):
        content = file.read_bytes()
        file.write_bytes(content + b"\n")
        assert fingerprint(tmp_path, "tiny") != original
        file.write_bytes(content)
        assert fingerprint(tmp_path, "tiny") == original
    moved = heldout.with_name("text-03.json")
    heldout.rename(moved)
    assert fingerprint(tmp_path, "tiny") != original


def test_manifest_languages_come_from_the_locale_registry_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import dataset as dataset_module

    registry = tmp_path / "locales.json"
    registry.write_text(json.dumps({"locales": ["es", "de", "en"]}), encoding="utf-8")
    monkeypatch.setattr(dataset_module, "_LOCALES_PATH", registry, raising=False)
    _manifest(tmp_path, EXTRACT, languages=["es", "de"])
    _case(tmp_path, EXTRACT, langs=("es", "de"))
    data = load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")
    assert data.languages == ("es", "de")


def test_manifest_languages_must_follow_registry_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import dataset as dataset_module

    registry = tmp_path / "locales.json"
    registry.write_text(json.dumps({"locales": ["de", "en", "fr"]}), encoding="utf-8")
    monkeypatch.setattr(dataset_module, "_LOCALES_PATH", registry, raising=False)
    _manifest(tmp_path, EXTRACT, languages=["en", "de"])
    _case(tmp_path, EXTRACT, langs=("en", "de"))
    with pytest.raises(DatasetError, match=r"manifest\.json.*languages"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")


def test_manifest_languages_are_the_standalone_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import dataset as dataset_module

    monkeypatch.setattr(dataset_module, "_LOCALES_PATH", tmp_path / "missing.json", raising=False)
    _manifest(tmp_path, EXTRACT, languages=["es", "de"])
    _case(tmp_path, EXTRACT, langs=("es", "de"))
    data = load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")
    assert data.languages == ("es", "de")


@pytest.mark.parametrize("name", [None, "", "   ", 42])
def test_an_extraction_entity_requires_a_nonempty_name(tmp_path: Path, name: object) -> None:
    _manifest(tmp_path, EXTRACT)
    case = _case(tmp_path, EXTRACT)
    loaded = load_dataset(tmp_path, "tiny", task=EXTRACT, split="dev")
    assert [unit.case_id for unit in loaded.units] == ["text-01-de", "text-01-en"]
    data = json.loads(case.read_text(encoding="utf-8"))
    entity = data["units"]["de"]["reference"]["entities"][0]
    if name is None:
        del entity["name"]
    else:
        entity["name"] = name
    case.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(
        DatasetError, match=r"text-01\.json.*units\.de\.reference\.entities\[0\]\.name"
    ):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="dev")


def test_the_entity_types_equal_the_app_s() -> None:
    from app.kernel.contracts.knowledge import ENTITY_TYPES as APP_ENTITY_TYPES

    assert ENTITY_TYPES == APP_ENTITY_TYPES


@pytest.mark.parametrize("operation", ["load", "fingerprint"])
def test_rights_are_checked_before_accessing_case_files(tmp_path: Path, operation: str) -> None:
    _manifest(tmp_path, EXTRACT, confirmations=[])
    case = _case(tmp_path, EXTRACT)
    case.unlink()
    case.symlink_to("missing.json")
    with pytest.raises(DatasetError, match=r"manifest\.json.*rights\.confirmations"):
        if operation == "load":
            load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")
        else:
            fingerprint(tmp_path, "tiny")


def test_double_review_requires_two_named_reviewers(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, EXTRACT)
    _write(manifest, {**json.loads(manifest.read_bytes()), "review": "double"})
    case = _case(tmp_path, EXTRACT)
    _write(case, {**json.loads(case.read_bytes()), "reviewed_by": ["A", "A", "B"]})
    with pytest.raises(DatasetError, match=r"text-01\.json.*reviewed_by"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")


def test_a_duplicate_unit_key_cannot_silently_replace_a_language(tmp_path: Path) -> None:
    _manifest(tmp_path, EXTRACT)
    case = _case(tmp_path, EXTRACT)
    case.write_text(case.read_text().replace('"de":', '"de": {}, "de":'))
    with pytest.raises(DatasetError, match=r"text-01\.json.*duplicate"):
        load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")


@pytest.mark.parametrize("operation", ["load", "fingerprint"])
@pytest.mark.parametrize("obstacle", ["unreadable", "symlink"])
def test_no_case_subtree_can_be_silently_omitted(
    tmp_path: Path, operation: str, obstacle: str
) -> None:
    _manifest(tmp_path, EXTRACT)
    _case(tmp_path, EXTRACT)
    other = tmp_path / "tiny" / "cases" / INTERVIEW
    if obstacle == "symlink":
        other.symlink_to(EXTRACT, target_is_directory=True)
    else:
        other.mkdir()
        (other / "text-02.json").write_text("{}")
        other.chmod(0)
    try:
        with pytest.raises(DatasetError, match=r"knowledge\.entity-interview.*cases"):
            if operation == "load":
                load_dataset(tmp_path, "tiny", task=EXTRACT, split="all")
            else:
                fingerprint(tmp_path, "tiny")
    finally:
        if obstacle == "unreadable":
            other.chmod(0o700)
