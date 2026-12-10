"""Documents that describe the repo today point at paths that exist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

EXPLICIT = (
    "README.md",
    "CONTRIBUTING.md",
    "TESTING.md",
    "AGENTS.md",
    "SECURITY.md",
    "ROADMAP.md",
    "REVIEW.md",
    "THIRD-PARTY-NOTICES.md",
    "CHANGELOG.md",
    "docs/superpowers/follow-ups.md",
    "docs/README.md",
)
GLOBS = (
    "docs/_shared/*.md",
    "docs/architecture/**/*.md",
    "docs/design/**/*.md",
    "docs/dev/*.md",
    "docs/features/*.md",
    "docs/superpowers/plans/**/*.md",
    "docs/superpowers/reports/**/*.md",
    "docs/superpowers/specs/**/*.md",
    "docs/user/*.md",
)
FOUND = {path.relative_to(ROOT) for pattern in GLOBS for path in ROOT.glob(pattern)}
DOCUMENTS = tuple(sorted({Path(name) for name in EXPLICIT} | FOUND))

# Spec §3 is a target structure. The spec records that these are not built.
PLANNED = {
    "app/kernel/events": "spec §3 target structure; the spec says kernel/events is not built",
}

# Dated records are history: exempt from the tree check only (owner decision
# 2026-12-10, design §"Owner decisions" 3). Link checking stays mandatory.
DATED_RECORDS = (
    Path("docs/superpowers/plans"),
    Path("docs/superpowers/reports"),
)

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"(`+)(.+?)\1", re.DOTALL)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
REFERENCE = re.compile(r"^ {0,3}\[(?!\^)[^\]]+\]:\s*(\S+)")
TREE_ENTRY = re.compile(
    r"^(?P<indent> *)(?P<name>[A-Za-z0-9._@-]+(?:/[A-Za-z0-9._@-]+)*)/"
    r"(?:(?: {2,})(?P<desc>\S.*))?\s*$"
)
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _read(doc: Path) -> str:
    path = ROOT / doc
    assert path.is_file(), f"{doc.as_posix()} is missing from the covered set"
    return path.read_text(encoding="utf-8")


def _scan(text: str) -> tuple[list[tuple[int, str]], list[list[tuple[int, str]]]]:
    prose: list[tuple[int, str]] = []
    blocks: list[list[tuple[int, str]]] = []
    marker: str | None = None
    length = 0
    block: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if match:
            fence = match.group(1)
            char, run = fence[0], len(fence)
            if marker is None:
                marker, length, block = char, run, []
                continue
            if char == marker and run >= length and not line[match.end() :].strip():
                blocks.append(block)
                marker = None
                continue
        (prose if marker is None else block).append((number, line))
    return prose, blocks


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _mask(text: str) -> str:
    """Blank HTML comments, then inline code one Markdown paragraph at a time."""
    commented = HTML_COMMENT.sub(_blank, text)
    output: list[str] = []
    paragraph: list[str] = []
    for line in commented.split("\n"):
        if line.strip():
            paragraph.append(line)
            continue
        if paragraph:
            output.extend(INLINE_CODE.sub(_blank, "\n".join(paragraph)).split("\n"))
            paragraph = []
        output.append(line)
    if paragraph:
        output.extend(INLINE_CODE.sub(_blank, "\n".join(paragraph)).split("\n"))
    return "\n".join(output)


def _target(raw: str) -> str:
    match = re.match(r"<([^>]*)>|(\S+)", raw.strip())
    return (match.group(1) or match.group(2)).split("#", 1)[0] if match else ""


def _link_targets(line: str) -> list[str]:
    targets: list[str] = []
    start = 0
    while True:
        open_at = line.find("](", start)
        if open_at == -1:
            return targets
        depth, index = 1, open_at + 2
        while index < len(line):
            char = line[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    targets.append(line[open_at + 2 : index])
                    break
            index += 1
        start = index + 1 if depth == 0 else open_at + 2


def _link_problems(doc: Path, text: str) -> list[str]:
    prose, _ = _scan(text)
    joined = "\n".join(line for _, line in prose)
    masked = _mask(joined).split("\n") if prose else []
    problems: list[str] = []
    reported: set[str] = set()
    for (number, _), line in zip(prose, masked, strict=True):
        raw_targets = _link_targets(line)
        reference = REFERENCE.match(line)
        if reference:
            raw_targets.append(reference.group(1))
        for raw in raw_targets:
            target = _target(raw)
            if not target or target.startswith("/") or SCHEME.match(target):
                continue
            if not (ROOT / doc.parent / target).exists() and target not in reported:
                reported.add(target)
                problems.append(f"{doc.as_posix()}:{number}: {target}")
    return problems


def _tree_directories(text: str) -> list[tuple[int, str]]:
    _, blocks = _scan(text)
    directories: list[tuple[int, str]] = []
    for block in blocks:
        entries: list[tuple[int, int, str]] = []
        described = False
        for number, line in block:
            match = TREE_ENTRY.match(line)
            if match:
                entries.append((number, len(match.group("indent")), match.group("name")))
                described = described or bool(match.group("desc"))
        if len(entries) < 3 or not described:
            continue
        heads = [line for _, line in block if line.strip()]
        # A tree whose root line is not a path (for example the
        # `app/capabilities/<name>/web/` template) has no base to resolve its
        # children against; anchoring them at ROOT would invent directories.
        if not heads or not TREE_ENTRY.match(heads[0]):
            continue
        stack: list[tuple[int, Path]] = []
        for number, indent, name in entries:
            while stack and stack[-1][0] >= indent:
                stack.pop()
            path = (stack[-1][1] if stack else ROOT) / name
            stack.append((indent, path))
            directories.append((number, path.relative_to(ROOT).as_posix()))
    return directories


def _tree_problems(doc: Path, text: str) -> list[str]:
    if any(doc.is_relative_to(tree) for tree in DATED_RECORDS):
        return []
    return [
        f"{doc.as_posix()}:{number}: {relative}/"
        for number, relative in _tree_directories(text)
        if relative not in PLANNED and not (ROOT / relative).is_dir()
    ]


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc.as_posix())
def test_covered_document_exists(doc: Path) -> None:
    assert (ROOT / doc).is_file(), f"{doc.as_posix()} is missing"


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc.as_posix())
def test_relative_targets_resolve(doc: Path) -> None:
    problems = _link_problems(doc, _read(doc))
    assert not problems, "Broken relative targets:\n" + "\n".join(problems)


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc.as_posix())
def test_documented_directory_trees_exist(doc: Path) -> None:
    problems = _tree_problems(doc, _read(doc))
    assert not problems, "Tree entries without a directory:\n" + "\n".join(problems)


def test_regressions() -> None:
    clean = (
        "[a](/settings) [b](//host/path) [c](tel:123) [d](HTTPS://example.test) "
        "[e](ftp:x) [f](#anchor)\n<!-- [g](missing.md) -->\n[ref]: /settings\n"
    )
    assert _link_problems(Path("synthetic.md"), clean) == []
    assert _link_targets("see [a](docs/a_(b).md)") == ["docs/a_(b).md"]
    assert _link_problems(Path("synthetic.md"), "[^1]: See the guide.\n") == []
    references = "[a](missing.md)\n[b]: missing.md\n[ref]: other-missing.md\n"
    assert _link_problems(Path("synthetic.md"), references) == [
        "synthetic.md:1: missing.md",
        "synthetic.md:3: other-missing.md",
    ]


def test_regression_missing_tree_directory_is_reported() -> None:
    text = "```\napp/\n  kernel/\n    db/     built\n    missing/   not built\n```\n"
    assert _tree_problems(Path("synthetic.md"), text) == ["synthetic.md:5: app/kernel/missing/"]


def test_regression_dated_records_are_exempt_from_tree_check() -> None:
    text = "```\napp/\n  kernel/\n    db/     built\n    missing/   not built\n```\n"
    assert _tree_problems(Path("docs/superpowers/plans/synthetic.md"), text) == []
    assert _tree_problems(Path("docs/superpowers/reports/synthetic.md"), text) == []
    assert _tree_problems(Path("docs/dev/synthetic.md"), text) == [
        "docs/dev/synthetic.md:5: app/kernel/missing/"
    ]
    # The exemption is tree-check only: dead links in dated records still fail.
    assert _link_problems(Path("docs/superpowers/plans/synthetic.md"), "[x](missing.md)") == [
        "docs/superpowers/plans/synthetic.md:1: missing.md"
    ]


def test_regression_tree_without_parseable_root_is_skipped() -> None:
    text = (
        "```\n"
        "app/capabilities/<name>/web/\n"
        "  help/          optional\n"
        "    en/\n"
        "      missing/   not resolved against ROOT\n"
        "```\n"
    )
    assert _tree_problems(Path("synthetic.md"), text) == []


def test_regression_inline_code_does_not_cross_paragraphs() -> None:
    text = "First ` paragraph.\n\n[guide](missing.md) and a stray ` tick.\n"
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:3: missing.md"]


def test_regression_fence_closer_matches_opener() -> None:
    text = "````\n```\n[inside](missing-inside.md)\n````\n[after](missing-after.md)\n"
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:5: missing-after.md"]


def test_planned_exemptions_are_still_planned() -> None:
    trees = {relative for doc in DOCUMENTS for _, relative in _tree_directories(_read(doc))}
    for planned in PLANNED:
        assert planned in trees, f"{planned} left the documented tree; remove its PLANNED entry"
        assert not (ROOT / planned).is_dir(), f"{planned} now exists; remove its PLANNED entry"
