"""Synthetic, offline evidence for comparison, reporting and provenance."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import types
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest

from scripts.ai_eval import __main__ as cli
from scripts.ai_eval import contract as c
from scripts.ai_eval.dataset import load_dataset
from scripts.ai_eval.report import (
    build_local_report,
    build_report,
    changed_paths,
    check_curated,
    dependency_changes,
    load_curated,
    parse_curated,
    write_curated,
    write_report,
)
from scripts.ai_eval.validate import validate_file
from scripts.tests.test_ai_eval_runner import tree as tree
from scripts.tests.test_ai_eval_validate import _quality  # pyright: ignore[reportPrivateUsage]

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.ai_eval.dataset import Dataset

PROOF = "Technical proof"
QUALITY = "Local quality runs"
PORTABLE = "Published portable evidence"
COMMUNITY = "Community self-reports — validated for consistency only"
CURATED = "Reproduced and curated — maintainer decisions"


@dataclass
class Records:
    root: Path

    @property
    def reports(self) -> Path:
        return self.root.parent / "reports" / "ai-eval"

    @property
    def manifest(self) -> Path:
        return self.reports / "curated.json"

    def record(self, *, form: str = "product", task: str = c.EXTRACTION) -> c.RunRecord:
        target = self.root.parent / "generated"
        assert (
            cli.main(
                [
                    "run",
                    "--dataset",
                    "knowledge-v1",
                    "--task",
                    task,
                    "--split",
                    "dev",
                    "--adapter",
                    "fake",
                    "--variant",
                    "empty",
                    "--out",
                    str(target),
                ]
            )
            == 0
        )
        (record_path,) = target.glob(f"*-{task.split('.')[-1]}-empty.json")
        record = cast("c.RunRecord", json.loads(record_path.read_bytes()))
        record_path.unlink()
        record["note"] = "synthetic note reserved for local records"
        if form != "harness":
            _quality(record)
            record["execution"]["form"] = form
            record["compatibility_key"] = c.compatibility_key(record)
        return record

    def local(self, record: c.RunRecord, name: str) -> Path:
        runs = self.reports / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        record["compatibility_key"] = c.compatibility_key(record)
        path = runs / f"{name}.json"
        path.write_bytes(c.canonical_json(record))
        return path

    def publish(self, record: c.RunRecord, name: str, channel: str = "published") -> Path:
        local = self.local(record, name)
        out = self.reports / channel
        assert cli.main(["export", str(local), "--out", str(out)]) == 0
        return out / f"{name}.public.json"

    def curate(
        self, subject: Path, basis: Path, *, pr: int = 102, level: str = "reproduced"
    ) -> None:
        self.manifest.write_bytes(
            c.canonical_json(
                [
                    {
                        "record": str(subject.relative_to(self.reports)),
                        "level": level,
                        "by": "Maintainer",
                        "on": "2026-12-28",
                        "basis": {
                            "record": str(basis.relative_to(self.reports)),
                            "pull_request": 101,
                            "record_pull_request": pr,
                        },
                    }
                ]
            )
        )

    def render(self) -> str:
        curated = (
            load_curated(self.manifest, datasets_root=self.root) if self.manifest.exists() else []
        )
        return build_report(
            self.reports / "published",
            self.reports / "submissions",
            curated,
            datasets_root=self.root,
        )


@pytest.fixture
def records(tree: Path) -> Records:
    return Records(tree)


def _section(report: str, title: str) -> str:
    return report.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(  # noqa: S603
        ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=root,
        text=True,
    ).strip()


@pytest.fixture
def revisions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    repo = tmp_path / "synthetic-git"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Synthetic")
    _git(repo, "config", "user.email", "synthetic@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "uv.lock").write_text(
        'version = 1\n\n[[package]]\nname = "alpha"\nversion = "1"\n'
        '\n[[package]]\nname = "stable"\nversion = "1"\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "before")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "app/kernel/llm").mkdir(parents=True)
    (repo / "app/kernel/llm/synthetic.py").touch()
    (repo / "other.md").touch()
    (repo / "uv.lock").write_text(
        'version = 1\n\n[[package]]\nname = "alpha"\nversion = "2"\n'
        '\n[[package]]\nname = "stable"\nversion = "1"\n'
        '\n[[package]]\nname = "beta"\nversion = "1"\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "after")
    monkeypatch.chdir(repo)
    return before, _git(repo, "rev-parse", "HEAD")


def test_one_record_passes_validator_compare_and_report(
    records: Records, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    record = records.record()
    submission = records.publish(record, "submitted", "submissions")
    local = records.reports / "runs/submitted.json"
    assert validate_file(submission, datasets_root=records.root, channel="submissions").verdict == (
        "consistent"
    )
    out = tmp_path / "comparison.json"
    assert cli.main(["compare", str(local), str(local), "--out", str(out)]) == 0
    payload = json.loads(out.read_bytes())
    assert payload["n_cases"] == 2
    stdout = capsys.readouterr().out
    assert "| Metric | Language |" in stdout
    assert payload["notice"] in stdout
    report_path = tmp_path / "RESULTS.md"
    write_report(records.render(), report_path)
    assert submission.name in _section(report_path.read_text(encoding="utf-8"), COMMUNITY)


def test_compare_refuses_every_unallowed_difference_and_names_it(
    records: Records, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    record = records.record()
    a = records.local(record, "a")
    record["execution"].update(path="other-path", code_version="abcdef1")
    record["environment"].update(lock_sha256="b" * 64, postgres="19")
    b = records.local(record, "b")
    out = tmp_path / "comparison.json"
    assert (
        cli.main(["compare", str(a), str(b), "--allow", "execution.path", "--out", str(out)]) == 2
    )
    err = capsys.readouterr().err
    assert all(
        path in err
        for path in ("execution.code_version", "environment.lock_sha256", "environment.postgres")
    )
    refused, allowed = err.splitlines()
    assert "execution.path" not in refused
    assert allowed == "Allowed differences: execution.path"
    assert not out.exists()


def test_uncontrolled_changed_paths_are_listed(
    records: Records, revisions: tuple[str, str], tmp_path: Path
) -> None:
    a, b = revisions
    expected = {
        "execution_layer": ["app/kernel/llm/synthetic.py"],
        "other": ["other.md", "uv.lock"],
    }
    assert changed_paths(a, b) == expected
    record = records.record()
    record["execution"]["code_version"] = a
    left = records.local(record, "a")
    record["execution"]["code_version"] = b
    right = records.local(record, "b")
    out = tmp_path / "comparison.json"
    assert (
        cli.main(
            [
                "compare",
                str(left),
                str(right),
                "--allow",
                "execution.code_version",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    changes = json.loads(out.read_bytes())["uncontrolled_changes"]
    assert {key: changes[key] for key in expected} == expected


def test_changed_paths_ignore_git_diff_relative(
    revisions: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathlib import Path

    a, b = revisions
    repo = Path.cwd()
    _git(repo, "config", "diff.relative", "true")
    monkeypatch.chdir(repo / "app/kernel/llm")
    assert changed_paths(a, b) == {
        "execution_layer": ["app/kernel/llm/synthetic.py"],
        "other": ["other.md", "uv.lock"],
    }


def test_dependency_changes_use_the_root_lockfile_from_a_subdirectory(
    revisions: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = {"changed_lines": 6, "changed_dependencies": 2}
    assert dependency_changes(*revisions) == expected

    monkeypatch.chdir("app/kernel/llm")
    assert dependency_changes(*revisions) == expected


def test_dependency_changes_are_listed_when_the_lockfile_is_allowed(
    records: Records, revisions: tuple[str, str], tmp_path: Path
) -> None:
    a, b = revisions
    record = records.record()
    record["execution"]["code_version"] = a
    record["environment"]["lock_sha256"] = "a" * 64
    left = records.local(record, "a")
    record["execution"]["code_version"] = b
    record["environment"]["lock_sha256"] = "b" * 64
    right = records.local(record, "b")
    out = tmp_path / "comparison.json"
    args = ["compare", str(left), str(right), "--out", str(out)]
    assert cli.main([*args, "--allow", "execution.code_version"]) == 2
    assert not out.exists()
    assert cli.main([*args, "--allow", "execution.code_version", "environment.lock_sha256"]) == 0
    changes = json.loads(out.read_bytes())["uncontrolled_changes"]
    assert changes["dependency_changes"] == {"changed_lines": 6, "changed_dependencies": 2}


def test_the_report_reads_public_projections_only(records: Records) -> None:
    record = records.record()
    path = records.local(record, "private-run")
    public = records.render()
    assert path.name not in public
    assert record["note"] not in public
    local = build_local_report(
        path.parent,
        records.reports / "published",
        records.reports / "submissions",
        [],
        datasets_root=records.root,
    )
    assert path.name in _section(local, "Unpublished local runs")
    assert record["compatibility_key"] in local
    assert record["note"] not in local


def test_provenance_follows_the_directory(records: Records) -> None:
    path = records.publish(records.record(), "moved")
    public = records.render()
    assert path.name in _section(public, QUALITY)
    assert path.name not in _section(public, COMMUNITY)
    submissions = records.reports / "submissions"
    submissions.mkdir()
    path.rename(submissions / path.name)
    public = records.render()
    assert path.name in _section(public, COMMUNITY)
    assert path.name not in _section(public, QUALITY)


def test_the_report_keeps_the_sections_apart(records: Records) -> None:
    record = records.record()
    basis = records.publish(record, "project")
    subject = records.publish(record, "community", "submissions")
    records.curate(subject, basis)
    proof = records.publish(records.record(form="harness"), "proof")
    report = records.render()
    assert [line[3:] for line in report.splitlines() if line.startswith("## ")] == [
        PROOF,
        QUALITY,
        PORTABLE,
        COMMUNITY,
        CURATED,
    ]
    assert proof.name in _section(report, PROOF)
    assert proof.name not in _section(report, CURATED)
    assert basis.name in _section(report, QUALITY)
    assert subject.name in _section(report, COMMUNITY)
    assert subject.name in _section(report, CURATED)
    assert "Maintainer" in _section(report, CURATED)
    assert subject.name not in _section(report, QUALITY)


def test_published_portable_evidence_has_its_own_section(records: Records) -> None:
    record = records.record(form="harness")
    record["execution"].update(
        kind="openai-compatible", form="portable-raw", stream=True, repair_retry=False
    )
    for case in record["cases"]:
        case["scores"]["json_valid"] = 1
    record["totals"] = c.totals(record["cases"])
    record["compatibility_key"] = c.compatibility_key(record)
    path = records.publish(record, "portable")
    report = records.render()
    portable = _section(report, PORTABLE)
    assert path.name in portable
    assert "published" in portable
    assert "portable-raw" in portable
    assert path.name not in _section(report, QUALITY)
    assert path.name not in _section(report, COMMUNITY)
    assert path.name not in _section(report, PROOF)
    assert "Rejected files" not in report


def test_a_fake_provider_run_appears_under_technical_proof(records: Records) -> None:
    path = records.publish(records.record(form="product-fake"), "fake-provider")
    report = records.render()
    assert path.name in _section(report, PROOF)
    assert path.name not in _section(report, QUALITY)


def test_a_stand_in_run_appears_under_technical_proof(records: Records) -> None:
    path = records.publish(records.record(form="product-stand-in"), "stand-in")
    report = records.render()
    assert path.name in _section(report, PROOF)
    assert path.name not in _section(report, QUALITY)


def test_an_invalid_record_is_listed_by_name_and_codes(records: Records) -> None:
    path = records.publish(records.record(), "corrupt")
    path.write_text("not JSON", encoding="utf-8")
    report = records.render()
    assert f"`{path.name}`: invalid_json" in _section(report, "Rejected files")
    assert path.name not in _section(report, QUALITY)
    assert "not JSON" not in report


def test_a_rejected_submission_mirrors_nothing_private(records: Records) -> None:
    path = records.publish(records.record(), "malformed", "submissions")
    data = json.loads(path.read_bytes())
    data["model"]["planted-private-field"] = "https://server.invalid/private-manuscript"
    path.write_bytes(c.canonical_json(data))
    (path.parent / "[unsafe](https:evil).json").symlink_to(path)
    report = records.render()
    rejected = _section(report, "Rejected files")
    assert path.name in rejected
    assert "unsafe_file" in rejected
    assert "](https:" not in rejected
    assert "private-manuscript" not in report
    assert "planted-private-field" not in report
    assert "model." not in rejected


def test_a_single_record_changes_no_default(
    records: Records, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    record = records.record()
    records.publish(record, "single")
    settings = tmp_path / "shipped-defaults.toml"
    settings.write_text('default_model = "synthetic-default"\n', encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    out = records.reports / "RESULTS.md"
    assert cli.main(["report", "--root", str(records.reports)]) == 0
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == {**before, out: out.read_bytes()}
    assert "default_model" not in out.read_text(encoding="utf-8")


def test_no_row_is_marked_best(records: Records) -> None:
    record = records.record()
    record["created"] = "2026-12-28T12:00:00.1Z"
    later = records.publish(record, "a-later")
    record["created"] = "2026-12-28T12:00:00Z"
    earlier = records.publish(record, "z-earlier")
    record["execution"]["path"] = "different-key"
    other = records.publish(record, "another-key")
    report = _section(records.render(), QUALITY)
    assert report.index(earlier.name) < report.index(later.name)
    assert report.count("### ") == 2
    assert other.name in report
    assert "best" not in report.lower()
    assert "rank" not in report.lower()


@pytest.mark.parametrize("level", ["curated", "reproduced"])
def test_a_promotion_cannot_use_its_own_record_as_basis(records: Records, level: str) -> None:
    subject = records.publish(records.record(), "primary", "submissions")
    records.curate(subject, subject, level=level)
    with pytest.raises(ValueError, match="invalid_curated"):
        load_curated(records.manifest, datasets_root=records.root)


@pytest.mark.parametrize("problem", ["same-pr", "wrong-key", "unknown", "proof"])
def test_reproduced_requires_a_record_from_another_pull_request(
    records: Records, problem: str
) -> None:
    record = records.record()
    subject = records.publish(record, "primary", "submissions")
    if problem == "wrong-key":
        record["execution"]["path"] = "different"
    if problem == "proof":
        record = records.record(form="harness")
        subject = records.publish(record, "technical", "submissions")
    basis = records.publish(record, "basis")
    if problem == "unknown":
        basis.unlink()
    records.curate(subject, basis, pr=101 if problem == "same-pr" else 102)
    with pytest.raises(ValueError, match="invalid_curated"):
        load_curated(records.manifest, datasets_root=records.root)


def test_the_report_carries_its_two_fixed_sentences(records: Records) -> None:
    assert records.render().splitlines()[:3] == [
        "Numbers are comparable only within one compatibility key; rows under other keys stay "
        "listed, never ranked against these.",
        "",
        "These results hold for the published cases; "
        "they do not generalise to unknown manuscripts.",
    ]


def test_every_consistency_row_says_its_contradictions_are_not_verified(records: Records) -> None:
    record = records.record(task=c.CONSISTENCY)
    basis = records.publish(record, "project")
    subject = records.publish(record, "community", "submissions")
    records.curate(subject, basis)
    proof = records.publish(records.record(task=c.CONSISTENCY, form="harness"), "proof")
    report = records.render()
    for title, path in [(PROOF, proof), (QUALITY, basis), (COMMUNITY, subject), (CURATED, subject)]:
        row = next(line for line in _section(report, title).splitlines() if path.name in line)
        assert "contradictions not automatically verified" in row


def test_incomplete_calls_are_visible_in_every_row(records: Records) -> None:
    record = records.record()
    record["cases"][0]["calls_complete"] = False
    record["totals"] = c.totals(record["cases"])
    basis = records.publish(record, "project")
    subject = records.publish(record, "community", "submissions")
    records.curate(subject, basis)
    for title, path in [(QUALITY, basis), (COMMUNITY, subject), (CURATED, subject)]:
        row = next(
            line for line in _section(records.render(), title).splitlines() if path.name in line
        )
        assert "calls incomplete" in row


def test_a_fake_projection_in_submissions_is_a_technical_proof(records: Records) -> None:
    path = records.publish(records.record(form="harness"), "fake-submission", "submissions")
    report = records.render()
    assert path.name in _section(report, PROOF)
    assert "submissions" in _section(report, PROOF)
    assert path.name not in _section(report, COMMUNITY)


def test_harness_reports_the_offline_export_chain(
    records: Records, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["prove", "harness"]) == 0
    assert "reported proofs=6" in capsys.readouterr().out


def test_harness_proof_allows_an_app_imported_before_the_proof(
    records: Records, capsys: pytest.CaptureFixture[str]
) -> None:
    module = importlib.import_module("app")
    assert sys.modules["app"] is module
    assert cli.main(["prove", "harness"]) == 0
    assert "reported proofs=6" in capsys.readouterr().out


def test_harness_proof_refuses_an_app_module_loaded_during_the_proof(
    records: Records,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = "app._offline_proof_probe"

    def load_dataset_with_probe(
        root: Path,
        dataset_id: str,
        *,
        task: str,
        split: str,
        langs: tuple[str, ...] | None = None,
    ) -> Dataset:
        sys.modules[probe] = types.ModuleType(probe)
        return load_dataset(root, dataset_id, task=task, split=split, langs=langs)

    monkeypatch.setattr(cli, "load_dataset", load_dataset_with_probe)
    try:
        assert cli.main(["prove", "harness"]) == 1
        assert "isolation_violation" in capsys.readouterr().err
    finally:
        sys.modules.pop(probe, None)


def test_compare_does_not_echo_private_scorer_names(
    records: Records, capsys: pytest.CaptureFixture[str]
) -> None:
    record = records.record()
    a = records.local(record, "a")
    record["scorers"]["synthetic-private-name"] = "1"
    b = records.local(record, "b")
    assert cli.main(["compare", str(a), str(b)]) == 2
    err = capsys.readouterr().err
    assert "scorers.<field>" in err
    assert "synthetic-private-name" not in err


def test_comparison_uses_neutral_signs_for_answer_length(
    records: Records, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    record = records.record()
    record_path = records.local(record, "record")
    out = tmp_path / "comparison.json"
    assert cli.main(["compare", str(record_path), str(record_path), "--out", str(out)]) == 0
    table = capsys.readouterr().out
    rows = [line for line in table.splitlines() if line.startswith("| answer_chars |")]
    assert rows and all("increases / equal / decreases" in row for row in rows)
    per_language = json.loads(out.read_bytes())["metrics"]["answer_chars"]
    for summary in per_language.values():
        assert {"increases", "equal", "decreases"} <= summary.keys()
        assert not {"better", "worse"} & summary.keys()


def test_a_report_refuses_an_existing_non_directory_channel(
    records: Records, capsys: pytest.CaptureFixture[str]
) -> None:
    records.reports.mkdir(parents=True)
    (records.reports / "submissions").write_text("synthetic obstruction", encoding="utf-8")
    assert cli.main(["report", "--root", str(records.reports)]) == 2
    assert not (records.reports / "RESULTS.md").exists()
    assert "synthetic obstruction" not in capsys.readouterr().err


def test_cli_records_capture_clean_revisions_and_dirty_state(
    revisions: tuple[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.ai_eval import runner

    checkout = tmp_path / "synthetic-git"
    monkeypatch.setattr(runner, "repository_root", lambda: checkout)

    def run(label: str) -> Path:
        out = tmp_path / label
        assert (
            cli.main(
                [
                    "run",
                    "--adapter",
                    "fake",
                    "--variant",
                    "empty",
                    "--dataset",
                    "knowledge-v1",
                    "--task",
                    c.EXTRACTION,
                    "--split",
                    "dev",
                    "--lang",
                    "en",
                    "--out",
                    str(out),
                ]
            )
            == 0
        )
        [path] = out.glob("*.json")
        return path

    a, b = revisions
    _git(checkout, "switch", "--detach", a)
    left = run("before")
    _git(checkout, "switch", "--detach", b)
    right = run("after")
    assert json.loads(left.read_bytes())["execution"]["code_version"] == a
    assert json.loads(right.read_bytes())["execution"]["code_version"] == b
    comparison = tmp_path / "comparison.json"
    assert (
        cli.main(
            [
                "compare",
                str(left),
                str(right),
                "--allow",
                "execution.code_version",
                "--out",
                str(comparison),
            ]
        )
        == 0
    )
    changes = json.loads(comparison.read_bytes())["uncontrolled_changes"]
    assert changes["execution_layer"] == ["app/kernel/llm/synthetic.py"]
    (checkout / "other.md").write_text("dirty", encoding="utf-8")
    dirty = run("dirty")
    assert json.loads(dirty.read_bytes())["execution"]["code_version"] == f"{b}-dirty"
    assert cli.main(["compare", str(right), str(dirty), "--allow", "execution.code_version"]) == 2


MANIFEST = {
    "record": "submissions/subject.public.json",
    "level": "reproduced",
    "by": "Maintainer",
    "on": "2026-12-29",
    "basis": {
        "record": "published/basis.public.json",
        "pull_request": 101,
        "record_pull_request": 102,
    },
}


def test_check_curated_accepts_valid_and_rejects_duplicates_and_missing(
    records: Records,
) -> None:
    subject = records.record()
    records.publish(subject, "subject", channel="submissions")
    records.publish(subject, "basis", channel="published")
    entry = parse_curated(MANIFEST)
    check_curated([entry], records.reports, datasets_root=records.root)
    with pytest.raises(ValueError, match="invalid_curated"):
        check_curated([entry, entry], records.reports, datasets_root=records.root)
    missing = parse_curated({**MANIFEST, "record": "submissions/missing.public.json"})
    with pytest.raises(ValueError, match="invalid_curated"):
        check_curated([missing], records.reports, datasets_root=records.root)


def test_dump_curated_and_write_curated_round_trip(records: Records) -> None:
    subject = records.record()
    records.publish(subject, "subject", channel="submissions")
    records.publish(subject, "basis", channel="published")
    entry = parse_curated(MANIFEST)
    path = records.reports / "curated.json"
    write_curated([entry], path)
    assert json.loads(path.read_text()) == [MANIFEST]
    assert path.read_text().endswith("\n")
    assert load_curated(path, datasets_root=records.root) == [entry]


def test_write_report_cleans_temp_file_when_replace_fails(tmp_path: Path) -> None:
    target = tmp_path / "RESULTS.md"
    target.mkdir()
    with pytest.raises(OSError):
        write_report("# x\n", target)
    assert list(tmp_path.iterdir()) == [target]
