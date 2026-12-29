"""Private, blinded rewrite ratings and checks of knowledge scoring.

Prepare into an existing mode-0700 directory outside Git worktrees. Give
raters only their sheet; the key and filled JSON ratings stay private.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from itertools import chain, combinations
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, Any, TypedDict, cast

from . import contract as c
from .dataset import LANGUAGE_PATTERN, is_language, load_dataset, registry_languages
from .describe import bootstrap_interval
from .normalize import prediction
from .scoring import findings
from .validate import has_secret, valid_scorer_versions, validate

if TYPE_CHECKING:
    from collections.abc import Generator

    from .dataset import Dataset, Unit

CRITERIA = ("instruction", "meaning", "voice", "readability")
_REWRITE_FIELDS = (*CRITERIA, "overall")
_CHOICES = {
    c.REWRITE: ("left", "tie", "right"),
    c.CONSISTENCY: ("yes", "no", "partly"),
    c.EXTRACTION: ("agree", "disagree"),
    c.INTERVIEW: ("agree", "disagree"),
}
_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_DIRECTORY_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW


def _rank(seed: int, purpose: str, value: str) -> bytes:
    """Deterministic ordering rank; no PRNG and no secret material."""
    return hashlib.sha256(f"{seed}\0{purpose}\0{value}".encode()).digest()


def _order(seed: int, purpose: str, values: list[str]) -> list[str]:
    return sorted(values, key=lambda value: (_rank(seed, purpose, value), value))


class HumanError(ValueError):
    """Refusal with a safe code and, when applicable, the offending filename."""


class Tally(TypedDict):
    task: str
    runs: dict[str, dict[str, Any]]
    dataset_sha256: str
    errors: dict[str, int]
    incomplete_pairs: list[str]
    raters: list[dict[str, Any]]
    agreement: list[dict[str, Any]]
    limitations: list[str]
    note: str | None


@contextmanager
def _directory(path: Path, parent: int | None = None) -> Generator[int]:
    fd = os.open(path, _DIRECTORY_FLAGS, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _private(path: Path) -> Generator[tuple[Path, int]]:
    try:
        root = path.resolve(strict=True)
        if any((folder / ".git").exists() for folder in (root, *root.parents)):
            raise HumanError("unsafe_directory")
        # No symlink in the resolved chain may point us somewhere else at open.
        fd = os.open(root.anchor, _DIRECTORY_FLAGS)
        try:
            for part in root.parts[1:]:
                child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise HumanError("unsafe_directory")
            yield root, fd
        finally:
            os.close(fd)
    except OSError:
        raise HumanError("unsafe_directory") from None


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate_key")
    return result


def _decode(raw: bytes) -> dict[str, Any]:
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError("expected_object")
    return cast("dict[str, Any]", value)


def _private_json(directory: int, name: str) -> dict[str, Any]:
    file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(file, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ValueError("unsafe_file")
        return _decode(stream.read())


def _run(path: Path) -> tuple[c.RunRecord, Dataset, dict[str, Any]]:
    try:
        raw = path.read_bytes()
        record = cast("c.RunRecord", _decode(raw))
        if validate(record, datasets_root=_FIXTURES).problems:
            raise ValueError("invalid_record")
        ref = record["dataset"]
        dataset = load_dataset(
            _FIXTURES,
            ref["id"],
            task=record["task"],
            split=ref["split"],
            langs=tuple(ref["languages"]),
        )
        if (
            dataset.sha256 != ref["sha256"]
            or not valid_scorer_versions(record["scorers"])
            or has_secret(record["scorers"])
        ):
            raise ValueError("invalid_provenance")
    except OSError, ValueError, RecursionError:
        raise HumanError(f"invalid_run: {path.name}") from None
    return (
        record,
        dataset,
        {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "scorers": record["scorers"],
        },
    )


def _first_takes(record: c.RunRecord, outcomes: tuple[str, ...]) -> dict[str, c.CaseResult]:
    takes: dict[str, c.CaseResult] = {}
    for case in record["cases"]:
        if case["outcome"] in outcomes:
            takes.setdefault(case["case_id"], case)
    return takes


def _handover(
    raw: Path, dataset: Dataset, task: str, cases: list[c.CaseResult]
) -> dict[str, str | dict[str, Any]]:
    bound: dict[str, str | dict[str, Any]] = {}
    if not cases:
        return bound
    name = dataset.id
    try:
        with (
            _private(raw) as (_, root),
            _directory(Path(dataset.id), root) as group,
            _directory(Path(task), group) as directory,
        ):
            for case in cases:
                name = f"{case['case_id']}-r{case['repetition']}.json"
                view = _private_json(directory, name)
                if type(view.get("repetition")) is not int or any(
                    view.get(field) != case[field]
                    for field in ("case_id", "text_id", "lang", "repetition", "outcome")
                ):
                    raise ValueError("wrong_take")
                if task == c.REWRITE:
                    value = view["answer"]
                    if not isinstance(value, str):
                        raise ValueError("wrong_answer")
                    content = value.encode("utf-8")
                    if hashlib.sha256(content).hexdigest() != case["answer_sha256"]:
                        raise ValueError("digest_mismatch")
                    bound[case["case_id"]] = value
                    continue
                result_view = view.get("result_view")
                answer = view.get("answer")
                if isinstance(result_view, dict):
                    value = cast("dict[str, Any]", result_view)
                    content = c.canonical_json(value)
                    if hashlib.sha256(content).hexdigest() != case["answer_sha256"]:
                        raise ValueError("digest_mismatch")
                    bound[case["case_id"]] = value
                    continue
                if not isinstance(answer, str):
                    raise ValueError("wrong_result_view")
                content = answer.encode("utf-8")
                if hashlib.sha256(content).hexdigest() != case["answer_sha256"]:
                    raise ValueError("digest_mismatch")
                try:
                    parsed: object = json.loads(answer)
                except ValueError:
                    raise ValueError("wrong_result_view") from None
                shaped = prediction(task, parsed)
                if shaped is None:
                    raise ValueError("wrong_result_view")
                bound[case["case_id"]] = shaped[0]
    except OSError, ValueError, KeyError, RecursionError:
        # Even a missing private directory names the first required handover.
        if name == dataset.id:
            name = f"{cases[0]['case_id']}-r{cases[0]['repetition']}.json"
        raise HumanError(f"invalid_handover: {name}") from None
    return bound


def _take(case: c.CaseResult) -> dict[str, object]:
    return {
        "case_id": case["case_id"],
        "lang": case["lang"],
        "repetition": case["repetition"],
        "answer_sha256": case["answer_sha256"],
    }


def _literal(title: str, text: str) -> str:
    # Indented code blocks keep prose and embedded Markdown literal.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return f"{title}\n\n" + "".join(f"    {line}\n" for line in lines) + "\n"


def _json_text(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _sheet_id(key: dict[str, Any], rater: int) -> str:
    # Bind the whole layout and rater number without exposing the private
    # mapping or an unsalted digest a rater could use to guess the mapping.
    nonce = bytes.fromhex(key["sheet_nonce"])
    return hmac.digest(nonce, c.canonical_json([key, rater]), "sha256").hex()


def _ballot_instructions(key: dict[str, Any], rater: int) -> str:
    sheet_id = _sheet_id(key, rater)
    label = next(iter(key["pairs"]), None)
    if key["task"] == c.REWRITE:
        example = {
            "instruction": "left",
            "meaning": "tie",
            "voice": "right",
            "readability": "left",
            "overall": "left",
            "reason": "optional",
        }
    else:
        example = {"verdict": _CHOICES[key["task"]][0], "reason": "optional"}
    ballot = json.dumps({"sheet_id": sheet_id, "ratings": {label: example} if label else {}})
    return (
        f"Sheet ID: `{sheet_id}`\n\n"
        f"Save `ratings-{rater}.json` in the private directory (mode 0600). "
        f"Copy this sheet ID, then supply one rating per item:\n\n    {ballot}\n\n"
    )


def _save(out: Path, key: dict[str, Any], sheet: str) -> Path:
    with _private(out) as (root, directory):
        if any(
            name == "key.json" or name.startswith(("sheet-", "ratings-"))
            for name in os.listdir(directory)
        ):
            raise HumanError("review_collision")
        key["sheet_nonce"] = token_hex(32)
        heading, body = sheet.split("\n\n", 1)
        contents = chain(
            [("key.json", _json_text(key))],
            (
                (f"sheet-{i}.md", f"{heading}\n\n{_ballot_instructions(key, i)}{body}")
                for i in range(1, key["raters"] + 1)
            ),
        )
        created: list[str] = []
        try:
            for name, content in contents:
                file = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
                created.append(name)
                with os.fdopen(file, "w", encoding="utf-8") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(content)
        except BaseException:
            for name in reversed(created):
                with suppress(OSError):
                    os.unlink(name, dir_fd=directory)
            raise
        return root


def prepare_rewrite(
    run_a: Path,
    raw_dir_a: Path,
    run_b: Path,
    raw_dir_b: Path,
    *,
    raters: int = 1,
    seed: int,
    out_dir: Path,
) -> Path:
    """Bind the first successful or unchanged take per run and case, then blind."""
    if type(raters) is not int or raters < 1:
        raise HumanError("invalid_raters")
    a, data, ref_a = _run(run_a)
    b, other, ref_b = _run(run_b)
    if (
        a["task"] != c.REWRITE
        or b["task"] != c.REWRITE
        or data.sha256 != other.sha256
        or data.languages != other.languages
    ):
        raise HumanError("mismatched_rewrite_runs")
    if any(a["environment"][field] != b["environment"][field] for field in c.DATABASE_STATE_FIELDS):
        raise HumanError("mismatched_database_state")
    first_a = _first_takes(a, ("ok", "unchanged"))
    first_b = _first_takes(b, ("ok", "unchanged"))
    complete = sorted(first_a.keys() & first_b.keys())
    units = {unit.case_id: unit for unit in data.units}
    incomplete = sorted(units.keys() - set(complete))
    raw_a = _handover(raw_dir_a, data, c.REWRITE, [first_a[case] for case in complete])
    raw_b = _handover(raw_dir_b, data, c.REWRITE, [first_b[case] for case in complete])
    # Order and balance come from SHA-256 ranks of the seed and case id.
    complete = _order(seed, "rewrite-order", complete)
    side_tokens = [("a", index) for index in range(len(complete) // 2)] + [
        ("b", index) for index in range(len(complete) // 2)
    ]
    if len(complete) % 2:
        extra = "a" if _rank(seed, "rewrite-extra", "side")[0] % 2 == 0 else "b"
        side_tokens.append((extra, len(complete) // 2))
    side_tokens.sort(
        key=lambda token: (_rank(seed, "rewrite-side", f"{token[0]}:{token[1]}"), token)
    )
    sides = [side for side, _ in side_tokens]
    pairs: dict[str, Any] = {}
    sheet = [
        "# Blinded rewrite review\n\n"
        "For each pair choose left, tie or right for instruction, meaning, voice, "
        "readability and overall. Judge the two versions against the passage and instruction.\n\n"
    ]
    for number, (case_id, side) in enumerate(zip(complete, sides, strict=True), 1):
        pair = f"p{number:02}"
        unit = units[case_id]
        passage = cast("str", unit.payload["passage"])
        take_a, take_b = first_a[case_id], first_b[case_id]
        answer_a, answer_b = cast("str", raw_a[case_id]), cast("str", raw_b[case_id])
        for case, answer in ((take_a, answer_a), (take_b, answer_b)):
            if case["outcome"] == "unchanged" and answer != passage:
                raise HumanError(f"invalid_handover: {case_id}-r{case['repetition']}.json")
        left, right = (answer_a, answer_b) if side == "a" else (answer_b, answer_a)
        pairs[pair] = {"left": side, "takes": {"a": _take(take_a), "b": _take(take_b)}}
        sheet.extend(
            (
                f"## {pair}\n\n",
                _literal("Passage", passage),
                _literal("Instruction", cast("str", unit.payload["instruction"])),
                _literal("Left", left),
                _literal("Right", right),
                "Instruction: ___ · Meaning: ___ · Voice: ___ · Readability: ___ · "
                "Overall: ___ · Reason (optional): ___\n\n",
            )
        )
    key = {
        "task": c.REWRITE,
        "raters": raters,
        "runs": {"a": ref_a, "b": ref_b},
        "dataset_sha256": data.sha256,
        "pairs": pairs,
        "incomplete_pairs": incomplete,
        "errors": {"a": a["totals"]["n_error"], "b": b["totals"]["n_error"]},
    }
    return _save(out_dir, key, "".join(sheet))


def _consistency_lines(
    unit: Unit,
    view: dict[str, Any],
    outcome: str,
) -> list[tuple[str, str]]:
    if outcome == "abstain":
        return []
    items = view["items"]
    reference = cast("dict[str, Any]", unit.payload["reference"])
    matches, options, _, _ = findings.locate(
        items, reference, cast("list[str]", unit.payload["bodies"])
    )

    def prediction(finding: dict[str, Any]) -> str:
        return (
            _literal("Predicted quotes", "\n".join(hit["quote"] for hit in finding["quotes"]))
            + _literal(
                "Predicted summary and detail", f"{finding['summary']}\n{finding['detail'] or ''}"
            )
            + "Is the stated contradiction true (yes, no or partly)? ___\n\n"
        )

    return [
        (
            "located",
            _literal("Located reference", "\n".join(reference["findings"][ref]["quotes"]))
            + prediction(items[index]),
        )
        for index, ref in sorted(matches.items(), key=lambda item: item[1])
    ] + [
        ("unmatched", "Unmatched prediction (no located reference)\n\n" + prediction(items[index]))
        for index, candidates in enumerate(options)
        if not candidates
    ]


def prepare_knowledge(run: Path, raw_dir: Path, *, n: int, seed: int, out_dir: Path) -> Path:
    """Sample distinct case/language units and check located and unmatched findings."""
    record, data, ref = _run(run)
    task = record["task"]
    if task == c.REWRITE:
        raise HumanError("expected_knowledge_run")
    takes = _first_takes(record, ("ok", "abstain"))
    if type(n) is not int or not 1 <= n <= len(takes):
        raise HumanError("invalid_sample_size")
    sample = _order(seed, "knowledge-sample", sorted(takes))[:n]
    cases = [takes[case_id] for case_id in sample]
    views = _handover(raw_dir, data, task, cases)
    units = {unit.case_id: unit for unit in data.units}
    choices = ", ".join(_CHOICES[task])
    sheet = [f"# Knowledge scoring check\n\nRespond to each numbered line ({choices}).\n\n"]
    checks: dict[str, Any] = {}
    for number, case in enumerate(cases, 1):
        pair = f"p{number:02}"
        view = cast("dict[str, Any]", views[case["case_id"]])
        unit = units[case["case_id"]]
        sheet.append(f"## {pair}\n\n")
        if task == c.CONSISTENCY:
            try:
                findings_lines = _consistency_lines(unit, view, case["outcome"])
            except KeyError, TypeError, ValueError:
                raise HumanError(
                    f"invalid_handover: {case['case_id']}-r{case['repetition']}.json"
                ) from None
            if not findings_lines:
                sheet.append("No located or unmatched finding to rate.\n\n")
            else:
                sheet.append(
                    _literal(
                        "Source chapters", "\n\n".join(cast("list[str]", unit.payload["bodies"]))
                    )
                )
            for index, (classification, line) in enumerate(findings_lines, 1):
                line_id = f"{pair}.{index}"
                checks[line_id] = {
                    "takes": {"a": _take(case)},
                    "classification": classification,
                }
                sheet.extend((f"### {line_id}\n\n", line))
            continue
        else:
            sheet.extend(
                (
                    _literal(
                        "Source",
                        cast("str", unit.payload["body" if task == c.EXTRACTION else "text"]),
                    ),
                    _literal("Result view", _json_text(view).rstrip("\n")),
                    _literal("Reference", _json_text(unit.payload["reference"]).rstrip("\n")),
                )
            )
            lines = [
                f"Scorer outcome: {case['outcome']}. Agree or disagree? ___\n\n",
                *(
                    f"Scorer classification: {metric} = {value}. Agree or disagree? ___\n\n"
                    for metric, value in case["scores"].items()
                    if metric not in ("answer_chars", "json_valid") and value is not None
                ),
                *(
                    f"Scorer classification: {hint}. Agree or disagree? ___\n\n"
                    for hint in case["hints"]
                    if hint in c.HINTS
                ),
            ]
        for index, line in enumerate(lines, 1):
            line_id = f"{pair}.{index}"
            checks[line_id] = {"takes": {"a": _take(case)}}
            sheet.extend((f"### {line_id}\n\n", line))
    return _save(
        out_dir,
        {
            "task": task,
            "raters": 1,
            "runs": {"a": ref},
            "dataset_sha256": data.sha256,
            "pairs": checks,
            "incomplete_pairs": [],
            "errors": {"a": record["totals"]["n_error"]},
        },
        "".join(sheet),
    )


def _matches(pattern: str, value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _digest(value: object) -> bool:
    return _matches(r"[a-fA-F0-9]{64}", value)


def _case_id(value: object) -> bool:
    return _matches(rf"[a-z]+-[0-9]{{2}}-{LANGUAGE_PATTERN}", value)


def _read_key(directory: int) -> dict[str, Any]:
    # Validate exactly the fields that can leave the private directory. A
    # hand-edited key must not introduce free text into an exported tally.
    try:
        key = _private_json(directory, "key.json")
        task = key["task"]
        sides = {"a", "b"} if task == c.REWRITE else {"a"}
        if (
            task not in _CHOICES
            or has_secret(key)
            or type(key["raters"]) is not int
            or key["raters"] < 1
            or not _digest(key["dataset_sha256"])
            or not _digest(key["sheet_nonce"])
            or not isinstance(key["incomplete_pairs"], list)
            or not all(map(_case_id, cast("list[object]", key["incomplete_pairs"])))
            or set(key["runs"]) != sides
            or set(key["errors"]) != sides
            or any(type(n) is not int or n < 0 for n in key["errors"].values())
        ):
            raise ValueError("wrong_key")
        for run in key["runs"].values():
            if (
                set(run) != {"sha256", "scorers"}
                or not _digest(run["sha256"])
                or not valid_scorer_versions(run["scorers"])
            ):
                raise ValueError("wrong_run")
        known_languages = registry_languages()
        seen: set[str] = set()
        incomplete_ids = cast("list[str]", key["incomplete_pairs"])
        incomplete = set(incomplete_ids)
        if len(incomplete) != len(incomplete_ids):
            raise ValueError("duplicate_incomplete_case")
        for label, pair in key["pairs"].items():
            pattern = r"p[0-9]{2,}" if task == c.REWRITE else r"p[0-9]{2,}\.[1-9][0-9]*"
            if (
                not _matches(pattern, label)
                or set(pair["takes"]) != sides
                or (task == c.REWRITE and pair["left"] not in sides)
                or (
                    task == c.CONSISTENCY and pair["classification"] not in ("located", "unmatched")
                )
            ):
                raise ValueError("wrong_pair")
            for take in pair["takes"].values():
                language = take["lang"]
                valid_language = is_language(language) and (
                    known_languages is None or language in known_languages
                )
                if (
                    set(take) != {"case_id", "lang", "repetition", "answer_sha256"}
                    or not _case_id(take["case_id"])
                    or not valid_language
                    or not take["case_id"].endswith("-" + language)
                    or type(take["repetition"]) is not int
                    or take["repetition"] < 1
                    or not _digest(take["answer_sha256"])
                ):
                    raise ValueError("wrong_take")
            if task == c.REWRITE:
                a, b = pair["takes"]["a"], pair["takes"]["b"]
                case_id = a["case_id"]
                if case_id != b["case_id"] or case_id in seen or case_id in incomplete:
                    raise ValueError("inconsistent_pair")
                seen.add(case_id)
    except OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError:
        raise HumanError("invalid_key: key.json") from None
    return key


def _ballot(directory: int, rater: int, key: dict[str, Any]) -> dict[str, dict[str, str]]:
    name = f"ratings-{rater}.json"
    task, pairs = key["task"], key["pairs"]
    try:
        envelope = _private_json(directory, name)
        if (
            set(envelope) != {"sheet_id", "ratings"}
            or not _digest(envelope["sheet_id"])
            or not hmac.compare_digest(envelope["sheet_id"], _sheet_id(key, rater))
            or not isinstance(envelope["ratings"], dict)
        ):
            raise ValueError("wrong_sheet")
        ballot = cast("dict[str, Any]", envelope["ratings"])
        fields = _REWRITE_FIELDS if task == c.REWRITE else ("verdict",)
        if ballot.keys() != pairs.keys():
            raise ValueError("wrong_ballot")
        ratings: dict[str, dict[str, str]] = {}
        for label, value in ballot.items():
            if not isinstance(value, dict):
                raise ValueError("wrong_verdict")
            entry = cast("dict[str, Any]", value)
            if (
                set(entry) - {*fields, "reason"}
                or not isinstance(entry.get("reason", ""), str)
                or any(entry.get(field) not in _CHOICES[task] for field in fields)
            ):
                raise ValueError("wrong_verdict")
            ratings[label] = {field: entry[field] for field in fields}
            if task == c.REWRITE:
                left = pairs[label]["left"]
                unblind = {"left": left, "tie": "tie", "right": "b" if left == "a" else "a"}
                ratings[label] = {field: unblind[entry[field]] for field in fields}
        return ratings
    except OSError, ValueError, RecursionError:
        raise HumanError(f"invalid_ratings: {name}") from None


def _summary(task: str, verdicts: list[str]) -> dict[str, Any]:
    if task == c.CONSISTENCY:
        return {
            "confirmed": verdicts.count("yes"),
            "partly_confirmed": verdicts.count("partly"),
            "denied": verdicts.count("no"),
        }
    if task != c.REWRITE:
        return {verdict: verdicts.count(verdict) for verdict in _CHOICES[task]}
    wins, losses = verdicts.count("a"), verdicts.count("b")
    decisive = wins + losses
    interval = bootstrap_interval([1.0] * wins + [0.0] * losses) if decisive else None
    return {
        "a": wins,
        "tie": verdicts.count("tie"),
        "b": losses,
        "win_share_a": wins / decisive if decisive else None,
        "interval": [interval.low, interval.high] if interval else None,
        "interval_exploratory": interval is not None,
    }


def _agreement(a: list[str], b: list[str]) -> dict[str, object]:
    n = len(a)
    if not n:
        return {"percent": None, "kappa": None, "reason": "kappa_undefined"}
    observed = sum(first == second for first, second in zip(a, b, strict=True)) / n
    expected = sum(a.count(v) * b.count(v) for v in set(a)) / n**2
    # Cohen's kappa is undefined only when chance agreement reaches 1.
    kappa = None if 1 - expected == 0 else (observed - expected) / (1 - expected)
    return {
        "percent": observed * 100,
        "kappa": kappa,
        "reason": "kappa_undefined" if kappa is None else None,
    }


def tally(directory: Path) -> Tally:
    """Unblind independent ballots and return only decisions and provenance."""
    with _private(directory) as (_, fd):
        key = _read_key(fd)
        task, pairs = key["task"], key["pairs"]
        ballots = [_ballot(fd, n, key) for n in range(1, key["raters"] + 1)]
    fields = _REWRITE_FIELDS if task == c.REWRITE else ("verdict",)
    raters: list[dict[str, Any]] = []
    for n, ballot in enumerate(ballots, 1):
        rows: list[dict[str, Any]] = [
            {"id": label, "takes": pairs[label]["takes"], "verdicts": verdicts}
            for label, verdicts in ballot.items()
        ]
        if task == c.CONSISTENCY:
            for row in rows:
                row["classification"] = pairs[row["id"]]["classification"]
            summary = {
                field: _summary(
                    task,
                    [
                        row["verdicts"]["verdict"]
                        for row in rows
                        if row["classification"] == category
                    ],
                )
                for category, field in (("located", "verdict"), ("unmatched", "unmatched"))
            }
        else:
            summary = {
                field: _summary(task, [verdicts[field] for verdicts in ballot.values()])
                for field in fields
            }
        raters.append({"rater": n, "verdicts": rows, "summary": summary})
    agreement = [
        {
            "raters": [i, j],
            "criteria": {
                field: _agreement(
                    [a[label][field] for label in pairs], [b[label][field] for label in pairs]
                )
                for field in fields
            },
        }
        for (i, a), (j, b) in combinations(enumerate(ballots, 1), 2)
    ]
    single = len(ballots) == 1
    return {
        "task": task,
        "runs": key["runs"],
        "dataset_sha256": key["dataset_sha256"],
        "errors": key["errors"],
        "incomplete_pairs": key["incomplete_pairs"],
        "raters": raters,
        "agreement": agreement,
        "limitations": ["single_rater"] if single else [],
        "note": "single judgement; no agreement is reported" if single else None,
    }
