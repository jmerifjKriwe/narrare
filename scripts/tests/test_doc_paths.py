"""Documents that describe the repo today point at paths that exist."""

from __future__ import annotations

import html
import re
from pathlib import Path
from urllib.parse import unquote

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
    "docs/demos/*.md",
    "docs/dev/**/*.md",
    "docs/features/*.md",
    "docs/screenshots/*.md",
    "docs/superpowers/*.md",
    "docs/superpowers/plans/**/*.md",
    "docs/superpowers/reports/**/*.md",
    "docs/superpowers/specs/**/*.md",
    "docs/user/**/*.md",
)


def _found(root: Path) -> set[Path]:
    return {path.relative_to(root) for pattern in GLOBS for path in root.glob(pattern)}


FOUND = _found(ROOT)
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


def _split_target(raw: str) -> tuple[str, str]:
    match = re.match(r"<([^>]*)>|(\S+)", raw.strip())
    if not match:
        return "", ""
    target = match.group(1) if match.group(1) is not None else match.group(2)
    path, _, fragment = target.partition("#")
    return path, fragment


ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*))?$")
SETEXT_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
CLOSING_HASHES = re.compile(r"[ \t]+#+[ \t]*$")
BLOCKQUOTE = re.compile(r"^ {0,3}(?:>[ \t]?)+")
LIST_ITEM = re.compile(r"^ {0,3}(?:[-*+]|\d+[.)])[ \t]")


def _plain_heading_text(raw: str) -> str:
    """Reduce the inline Markdown/HTML of a heading to its rendered text."""
    # Code-span contents are literal text: protect them behind placeholders
    # before link, HTML, entity and emphasis processing can mistake a
    # `<path>`, a link, or an underscore inside the span for markup, and
    # restore them afterwards. The sentinel run cannot occur in the heading.
    sentinel = "\x00"
    while sentinel in raw:
        sentinel += "\x00"
    spans: list[str] = []

    def protect(match: re.Match[str]) -> str:
        spans.append(match.group(2))
        return f"{sentinel}{len(spans) - 1}{sentinel}"

    text = INLINE_CODE.sub(protect, raw)
    text = HTML_COMMENT.sub("", text)
    linked = r"\((?:[^()]|\([^()]*\))*\)"
    text = re.sub(r"!\[([^\]]*)\]" + linked, r"\1", text)
    text = re.sub(r"!\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]" + linked, r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"<((?:[A-Za-z][A-Za-z0-9+.-]*:)[^>\s]*|[^>\s/@]+@[^>\s]+)>", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    # Paired underscore emphasis renders without its underscores; intraword
    # underscores (snake_case) are literal and stay.
    for _ in range(3):
        stripped = re.sub(r"(?<![\w])_+([^\s_](?:.*?[^\s_])?)_+(?![\w])", r"\1", text)
        if stripped == text:
            break
        text = stripped
    for index, span in enumerate(spans):
        text = text.replace(f"{sentinel}{index}{sentinel}", span)
    return text.strip()


def _heading_slug(raw: str) -> str:
    text = _plain_heading_text(raw).lower().replace("\t", " ")
    # GitHub keeps word characters, hyphens and spaces, drops other
    # punctuation, and turns each space into a hyphen without collapsing:
    # "Frontend & UI" anchors as #frontend--ui.
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _heading_slugs(text: str) -> set[str]:
    prose, _ = _scan(HTML_COMMENT.sub(_blank, text))
    headings: list[str] = []
    previous: str | None = None
    for _, line in prose:
        content = BLOCKQUOTE.sub("", line)
        atx = ATX_HEADING.match(content)
        if atx:
            headings.append(CLOSING_HASHES.sub("", atx.group(1) or ""))
            previous = None
        elif previous is not None and SETEXT_UNDERLINE.match(content):
            headings.append(previous)
            previous = None
        elif not content.strip() or SETEXT_UNDERLINE.match(content) or LIST_ITEM.match(content):
            previous = None
        else:
            previous = content
    slugs: set[str] = set()
    occurrences: dict[str, int] = {}
    for heading in headings:
        base = _heading_slug(heading)
        slug = base
        while slug in occurrences:
            occurrences[base] = occurrences.get(base, 0) + 1
            slug = f"{base}-{occurrences[base]}"
        occurrences[slug] = 0
        slugs.add(slug)
    return slugs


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
    own_anchors: set[str] | None = None
    anchors_by_path: dict[str, set[str]] = {}

    def report(number: int, display: str) -> None:
        if display not in reported:
            reported.add(display)
            problems.append(f"{doc.as_posix()}:{number}: {display}")

    for (number, _), line in zip(prose, masked, strict=True):
        raw_targets = _link_targets(line)
        reference = REFERENCE.match(line)
        if reference:
            raw_targets.append(reference.group(1))
        for raw in raw_targets:
            path, fragment = _split_target(raw)
            if path.startswith("/") or SCHEME.match(path):
                continue
            display = f"{path}#{fragment}" if fragment else path
            if not path:
                if not fragment:
                    continue
                if own_anchors is None:
                    own_anchors = _heading_slugs(text)
                if unquote(fragment) not in own_anchors:
                    report(number, display)
                continue
            resolved = ROOT / doc.parent / path
            if not resolved.exists():
                report(number, display)
                continue
            if not fragment or not path.lower().endswith(".md") or not resolved.is_file():
                continue
            anchors = anchors_by_path.get(path)
            if anchors is None:
                anchors = _heading_slugs(resolved.read_text(encoding="utf-8", errors="replace"))
                anchors_by_path[path] = anchors
            if unquote(fragment) not in anchors:
                report(number, display)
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
        "# Anchor\n\n"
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
    assert _link_problems(Path("docs/superpowers/reports/synthetic.md"), "[x](missing.md)") == [
        "docs/superpowers/reports/synthetic.md:1: missing.md"
    ]
    # Only plans/ and reports/ are exempt: specs/ and the plans2/ prefix
    # sibling are not dated records.
    assert _tree_problems(Path("docs/superpowers/specs/synthetic.md"), text) == [
        "docs/superpowers/specs/synthetic.md:5: app/kernel/missing/"
    ]
    assert _tree_problems(Path("docs/superpowers/plans2/synthetic.md"), text) == [
        "docs/superpowers/plans2/synthetic.md:5: app/kernel/missing/"
    ]


def test_regression_bad_anchor_is_reported() -> None:
    text = "# Present heading\n\n[ok](#present-heading) [bad](#missing-heading)\n"
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:3: #missing-heading"]
    assert _link_problems(Path("synthetic.md"), "[x](AGENTS.md#frontend--ui)\n") == []
    assert _link_problems(Path("synthetic.md"), "[x](AGENTS.md#missing-heading)\n") == [
        "synthetic.md:1: AGENTS.md#missing-heading"
    ]
    duplicates = "## Repeat\n\n## Repeat\n\n[second](#repeat-1) [third](#repeat-2)\n"
    assert _link_problems(Path("synthetic.md"), duplicates) == ["synthetic.md:5: #repeat-2"]


def test_regression_inline_code_heading_anchors_are_literal() -> None:
    # `<path>` inside a code span is literal text, not an HTML tag: the
    # heading renders to #4-just-test-e2e-file-path.
    assert _heading_slug("4. `just test-e2e-file <path>`") == "4-just-test-e2e-file-path"
    text = (
        "### 4. `just test-e2e-file <path>`\n\n"
        "[ok](#4-just-test-e2e-file-path) [bad](#4-just-test-e2e-file-)\n"
    )
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:3: #4-just-test-e2e-file-"]
    # The same heading exists for real in the E2E parallel design spec.
    spec = "docs/superpowers/specs/2026-11-11-e2e-parallel-design.md"
    assert _heading_slug("4. `just test-e2e-file <path>`") in _heading_slugs(_read(Path(spec)))
    assert _link_problems(Path("synthetic.md"), f"[ok]({spec}#4-just-test-e2e-file-path)\n") == []
    assert _link_problems(Path("synthetic.md"), f"[bad]({spec}#4-just-test-e2e-file-)\n") == [
        f"synthetic.md:1: {spec}#4-just-test-e2e-file-"
    ]
    # Underscores inside a code span are literal, not emphasis delimiters:
    # snake_case stays intact and the paired underscores of __init__ stay.
    assert _plain_heading_text("The `snake_case` helper") == "The snake_case helper"
    expected = "the-snake_case-helper-and-__init__-method"
    assert _heading_slug("The `snake_case` helper and `__init__` method") == expected
    underscored = f"## The `snake_case` helper and `__init__` method\n\n[ok](#{expected})\n"
    assert _link_problems(Path("synthetic.md"), underscored) == []
    # Emphasis outside a code span still renders without its underscores.
    assert _plain_heading_text("_`code`_ and _plain_") == "code and plain"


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


def test_regression_locale_glob_reaches_user_subfolders(tmp_path: Path) -> None:
    for relative in (
        "docs/user/guide.md",
        "docs/user/de/guide.md",
        "docs/user/fr/guide.md",
        "docs/user/de/nested/guide.md",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic\n", encoding="utf-8")
    found = _found(tmp_path)
    assert Path("docs/user/guide.md") in found
    assert Path("docs/user/de/guide.md") in found
    assert Path("docs/user/fr/guide.md") in found
    assert found == {
        Path("docs/user/guide.md"),
        Path("docs/user/de/guide.md"),
        Path("docs/user/fr/guide.md"),
        Path("docs/user/de/nested/guide.md"),
    }


def test_regression_fence_closer_matches_opener() -> None:
    text = "````\n```\n[inside](missing-inside.md)\n````\n[after](missing-after.md)\n"
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:5: missing-after.md"]


def test_planned_exemptions_are_still_planned() -> None:
    trees = {relative for doc in DOCUMENTS for _, relative in _tree_directories(_read(doc))}
    for planned in PLANNED:
        assert planned in trees, f"{planned} left the documented tree; remove its PLANNED entry"
        assert not (ROOT / planned).is_dir(), f"{planned} now exists; remove its PLANNED entry"
