"""Documents that describe the repo today point at paths that exist."""

from __future__ import annotations

import hashlib
import html
import re
import subprocess
import sys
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


def test_regression_fence_closer_matches_opener() -> None:
    text = "````\n```\n[inside](missing-inside.md)\n````\n[after](missing-after.md)\n"
    assert _link_problems(Path("synthetic.md"), text) == ["synthetic.md:5: missing-after.md"]


def test_planned_exemptions_are_still_planned() -> None:
    trees = {relative for doc in DOCUMENTS for _, relative in _tree_directories(_read(doc))}
    for planned in PLANNED:
        assert planned in trees, f"{planned} left the documented tree; remove its PLANNED entry"
        assert not (ROOT / planned).is_dir(), f"{planned} now exists; remove its PLANNED entry"


INSTALL_DOC = Path("docs/user/install.md")


def _commands(section: str) -> str:
    _, blocks = _scan(section)
    return "\n".join(
        line for block in blocks for _, line in block if not line.lstrip().startswith("#")
    )


def _command_blocks(section: str) -> list[str]:
    _, blocks = _scan(section)
    return [
        "\n".join(line for _, line in block if not line.lstrip().startswith("#"))
        for block in blocks
    ]


def _ordered(commands: str, *steps: str) -> None:
    for step in steps:
        _, found, commands = commands.partition(step)
        if not found:
            pytest.fail(f"missing or out-of-order recovery step: {step}")


def _release_start_blocks(section: str) -> tuple[str | None, str | None]:
    blocks = _command_blocks(section)
    return_block = next((block for block in blocks if "cp .env.pg17 .env" in block), None)
    success_block = next(
        (block for block in blocks if "docker compose -f docker-compose.release.yml ps" in block),
        None,
    )
    return return_block, success_block


def _require_release_start_blocks(section: str) -> tuple[str, str]:
    return_block, success_block = _release_start_blocks(section)
    assert return_block is not None, "missing return-to-17 start block"
    assert success_block is not None, "missing PostgreSQL 19 success start block"
    assert return_block != success_block
    return return_block, success_block


def test_new_installation_is_declared_and_the_move_is_explicit() -> None:
    text = _read(INSTALL_DOC)
    new = text.partition("## New installation")[2].partition("\n## ")[0]
    move = text.partition("## Moving an existing installation from PostgreSQL 17")[2].partition(
        "\n## "
    )[0]
    assert new and move
    _ordered(
        _commands(new),
        "NARRE_NEW_INSTALLATION=true",
        "docker compose -f docker-compose.release.yml up -d",
        "docker compose -f docker-compose.release.yml up -d",
    )
    commands = _commands(move)
    _ordered(
        commands,
        "set -euo pipefail",
        "set -C",
        "umask 077",
        "test ! -e docker-compose.release.pg17.yml",
        "test ! -e .env.pg17",
        "cat docker-compose.release.yml > docker-compose.release.pg17.yml",
        "cat .env > .env.pg17",
        "chmod 600 docker-compose.release.pg17.yml .env.pg17",
        "test ! -e pg17-1.counts",
        "test ! -e narrare-pg17-1.dump",
        "test ! -e /mnt/narrare-backup/narrare-pg17-1.dump",
        "docker compose --env-file .env.pg17 -f docker-compose.release.pg17.yml stop app",
        "> pg17-1.counts",
        "test -s pg17-1.counts",
        "SHOW standard_conforming_strings",
        "pg_dump -U narrare -d narrare --format=custom --no-owner > narrare-pg17-1.dump",
        "test -s narrare-pg17-1.dump",
        "pg_restore --list",
        "cp narrare-pg17-1.dump /mnt/narrare-backup/narrare-pg17-1.dump",
        "cmp narrare-pg17-1.dump /mnt/narrare-backup/narrare-pg17-1.dump",
        "docker compose --env-file .env.pg17 -f docker-compose.release.pg17.yml down",
        "docker compose -f docker-compose.release.yml up -d --wait postgres",
        "SELECT count(*) FROM pg_tables",
        "pg_restore --exit-on-error --single-transaction --no-owner --no-acl",
        "test ! -e pg19-1.counts",
        "> pg19-1.counts",
        "diff -u pg17-1.counts pg19-1.counts",
        "SELECT count(*) FROM jobs WHERE status IN ('queued','running')",
        "docker compose -f docker-compose.release.yml down",
        "cp docker-compose.release.pg17.yml docker-compose.release.yml",
        "cp .env.pg17 .env",
        "chmod 600 .env",
    )
    return_block, success_block = _require_release_start_blocks(move)
    _ordered(
        return_block,
        "docker compose -f docker-compose.release.yml down",
        "cp docker-compose.release.pg17.yml docker-compose.release.yml",
        "cp .env.pg17 .env",
        "chmod 600 .env",
        "docker compose -f docker-compose.release.yml up -d",
    )
    _ordered(
        success_block,
        "docker compose -f docker-compose.release.yml up -d",
        "docker compose -f docker-compose.release.yml ps",
    )
    if "cp .env.pg17 .env" in success_block or "docker-compose.release.pg17.yml" in success_block:
        pytest.fail("the PG19 success start must not use the old configuration")
    if re.search(r"volume rm|down -v|--force", commands):
        pytest.fail("the manual move never removes a volume")
    joined = " ".join(move.lower().split())
    for term in (
        "set -euo pipefail",
        "noclobber",
        "umask 077",
        "do not put the new release digest there yet",
        "only after the protected backups exist",
        "now set the new release digest",
        "brings back the old",
        "never overwrite a backup",
        "stop on any non-zero exit",
        "never start the app to test a restore",
        "the dump must be non-empty",
        "new file names on every attempt",
        "never overwrite an earlier dump",
        "stop and fix it",
        "standard_conforming_strings",
        "pgdata19",
        "legacy-pgdata",
        "prove it empty",
        "never restore over a non-empty database",
        "never delete a populated volume",
        "fresh empty",
        "new named volume",
        "diff",
        "provider access",
        "return point — only before the 19 app starts",
        "restore the old configuration from the protected backups",
        "never copy onto the backups",
        "keep that same volume binding",
        "bound to the volume restored above",
        "next unused file suffix",
        "do not rerun the backup-creation block",
        "worker can write",
        "not lossless",
        "no automatic data reconciliation from 19 back to 17",
        "same-major app image change only",
        "never deletes it",
        "restored successfully on a",
        "deliberate decision",
        "old stack stopped while the 19 stack runs",
        "return to postgresql 17",
    ):
        if term not in joined:
            pytest.fail(f"missing manual move precaution: {term}")
    upgrading = " ".join(text.partition("## Upgrading")[2].partition("\n## ")[0].lower().split())
    for term in (
        "check the actual postgresql 19 volume binding before replacing anything",
        "carry that exact volume binding",
        "confirm the binding again before",
        "stale, already populated",
    ):
        if term not in upgrading:
            pytest.fail(f"missing upgrade volume-binding precaution: {term}")
    position = upgrading.find("must not overwrite its compose file here")
    assert position >= 0
    assert position < upgrading.find("cp docker-compose.release.yml docker-compose.previous.yml")
    if "upgrade_postgres_17_to_19.sh" in text:
        pytest.fail("the guide still names the removed migration tool")
    help_text = " ".join(_read(Path("docs/user/troubleshooting.md")).split())
    for message in (
        "nothing declares this as a new installation",
        "legacy data volume",
        "PostgreSQL 19",
        "in 18+, these Docker images",
        "standard_conforming_strings",
        "old PostgreSQL 17 volume",
        "server-version refusal",
    ):
        if message not in help_text:
            pytest.fail(f"no troubleshooting entry for: {message}")
    for removed in (
        "upgrade_postgres_17_to_19.sh",
        "awaits its decision",
        "changed after its dump",
    ):
        if removed in help_text:
            pytest.fail(f"troubleshooting still names the removed tool path: {removed}")


def test_the_move_check_detects_a_missing_pg19_success_start() -> None:
    text = _read(INSTALL_DOC)
    move = text.partition("## Moving an existing installation from PostgreSQL 17")[2].partition(
        "\n## "
    )[0]
    _, success_block = _require_release_start_blocks(move)
    without_success = move.replace(success_block, "")
    assert _release_start_blocks(without_success)[1] is None
    with pytest.raises(AssertionError):
        _require_release_start_blocks(without_success)


def test_quickstart_dumps_pg17_while_it_runs_inside_compose() -> None:
    text = _read(Path("docs/dev/QUICKSTART.md"))
    section = text.partition("### Development databases written by PostgreSQL 17")[2]
    assert section
    if "stop postgres" in section:
        pytest.fail("PostgreSQL 17 must keep running for the dump")
    commands = _commands(section)
    if "127.0.0.1" in commands or "NARRE_DEV_DB_PORT" in commands:
        pytest.fail("the dev guide must use compose exec, not a host port")
    _ordered(
        commands,
        "set -euo pipefail",
        "docker compose -f docker-compose.dev.yml up -d --wait postgres",
        "docker compose -f docker-compose.dev.yml exec -T postgres",
        "pg_dump -U narrare -d narrare_v2_dev --format=custom --no-owner > narrare_v2_dev.dump",
        "test -s narrare_v2_dev.dump",
        "pg_restore --list",
        "docker compose -f docker-compose.dev.yml down",
        "set -euo pipefail",
        "docker compose -f docker-compose.dev.yml up -d --wait postgres",
        "SELECT count(*) FROM pg_tables",
        "pg_restore --exit-on-error --single-transaction --no-owner -U narrare "
        "-d narrare_v2_dev < narrare_v2_dev.dump",
        "just dev-setup",
    )


def test_own_server_migration_documents_the_prepared_topology() -> None:
    text = _read(INSTALL_DOC)
    heading = "## Moving your own server to PostgreSQL 19"
    assert heading in text
    move = text.partition(heading)[2]
    joined = " ".join(move.lower().split())
    for term in (
        "stop writes",
        "standard_conforming_strings = on",
        "refuses other servers by name",
        "pg_restore --exit-on-error --single-transaction --no-owner",
        "extension owner",
        "platform-owned extensions",
        "comment on extension",
        "comment - extension",
        "pg_trgm",
        "unaccent",
        "vector",
        "pg_restore --list",
        "291",
        "288",
        "pg_restore -l",
        "abort",
        "unexpected",
        "never delete comments wholesale",
        "raw documented restore as `app` is not advertised as working",
        "actual privileges",
        "point the app at it and start the new image",
    ):
        if term not in joined:
            pytest.fail(f"missing own-server migration precaution: {term}")


def test_manual_keeps_credentials_out_of_arguments() -> None:
    credential = re.compile(
        r"postgres(?:ql)?(?:\+\w+)?://[^\s/@]*:[^\s/@]+@|"
        r"(?:-e\s*|--env[= ]\s*)[\"']?(?:NARRE_\w*(?:PASSWORD|KEY|URL)|PGPASSWORD)=|"
        r"\bpassword\s*=",
        re.IGNORECASE,
    )
    for doc in (INSTALL_DOC, Path("docs/user/troubleshooting.md")):
        text = _read(doc)
        for number, line in enumerate(text.splitlines(), 1):
            if credential.search(line):
                pytest.fail(f"{doc}:{number}: credential in example (redacted)")
        if "--clean" in text or "mean to overwrite" in text:
            pytest.fail(f"{doc}: unsafe in-place restore")


def test_backup_custody_and_upgrade_limits() -> None:
    text = " ".join(_read(INSTALL_DOC).split()).lower()
    for term in (
        "pending revisions",
        "already holds tables",
        "months",
        "safety net",
        "failed dump stops",
        "`pgdata` alone is not a backup",
        "fernet",
        "password manager",
        "keychain",
        "troubleshooting.md#the-secret-key-is-missing-changed-or-lost",
    ):
        if term not in text:
            pytest.fail(f"missing backup precaution: {term}")
    if not re.search(r"`models`[^.]*replaceable[^.]*download", text):
        pytest.fail("explain how to replace the model cache")


def test_daily_dump_publishes_only_after_copy() -> None:
    backups = _read(INSTALL_DOC).partition("## Backups")[2].partition("## Restoring")[0]
    _ordered(
        _commands(backups),
        "set -euo pipefail",
        "mountpoint -q",
        "date -u",
        "mktemp -d",
        "pg_dump --format=custom --no-owner",
        'cp "$localdir/book.dump" "$remote/book.partial"',
        'cmp "$localdir/book.dump" "$remote/book.partial"',
        'mv "$remote/book.partial" "$remote/book.dump"',
    )
    prose = " ".join(backups.lower().split())
    if not (
        "daily" in prose
        and "off-host" in prose
        and "last restore-tested copy" in prose
        and re.search(r"rotat\w* only after [^.]*copy", prose)
    ):
        pytest.fail("require daily off-host copies and protected rotation")
    if re.search(r"\b(?:rm|unlink|xargs)\b", _commands(backups)):
        pytest.fail("do not automate deletion of archives")


def test_restore_stops_on_failure_and_switches_atomically() -> None:
    restore = _read(INSTALL_DOC).partition("## Restoring")[2]
    commands = _commands(restore)
    _ordered(
        commands,
        "set -euo pipefail",
        "archive=${1:?",
        "image=${2:?",
        "up -d --wait --no-recreate postgres",
        "stop app",
        "/proc/sys/kernel/random/uuid",
        "target=restore_${id//-/}",
        "old=previous_${id//-/}",
        'createdb -U narrare -T template0 "$target"',
        "pg_restore --exit-on-error --single-transaction --no-owner --no-acl",
        '-d "$target" < "$archive"',
        "ON_ERROR_STOP=1",
        "BEGIN READ ONLY",
        "s.body",
        "FROM novels",
        "JOIN chapters",
        "JOIN scenes",
        "FROM jobs",
        "queued",
        "running",
        "if [[ $pending != 0 ]]",
        "exit 1",
        "FROM llm_providers",
        "embedding_profiles",
        "--pull never --network none --env-file recovery.env",
        "Fernet(",
        ".decrypt(",
        "read -r",
        "== promote ]] || exit 1",
        "psql -X",
        "ON_ERROR_STOP=1",
        "ALTER DATABASE narrare RENAME TO $old; ALTER DATABASE $target RENAME TO narrare;",
    )
    if re.search(r"DROP DATABASE|dropdb|\|\| true|--clean|up -d app", commands, re.I):
        pytest.fail("unsafe restore command")
    prose = " ".join(restore.lower().split())
    for term in (
        "empty",
        "separate",
        "fresh dump",
        "old database",
        "switch back",
        "keychain",
        "narre_database_url",
        "pgsslmode",
        "pgport",
        "transaction_timeout",
        "--no-acl",
        "runtime role",
        "does not exist yet",
    ):
        if term not in prose:
            pytest.fail(f"missing restore precaution: {term}")


def test_prepared_restore_verifies_before_switch_and_has_no_fallback() -> None:
    restore = _read(INSTALL_DOC).partition("## Restoring")[2]
    prepared = " ".join(restore.partition("#### Platform-owned extensions")[2].split())
    _ordered(
        prepared,
        "fresh empty database",
        "migration role",
        "independent",
        "pg_restore --list",
        "reference.list",
        "filtered.list",
        "sha256sum --check",
        "pg_restore --exit-on-error --single-transaction --no-owner --no-acl",
        '-L "$work/filtered.list"',
        "effective privileges",
        "before switching",
        "runtime grants",
    )
    assert "--no-comments" not in restore
    assert "never retry" in prepared.lower()


def test_prepared_restore_filters_only_verified_extension_comments(tmp_path: Path) -> None:
    prepared = _read(INSTALL_DOC).partition("#### Platform-owned extensions")[2]
    code = prepared.partition("<<'PY'\n")[2].partition("\nPY\n")[0]
    assert code, "missing prepared restore inventory check"
    reference = tmp_path / "reference.list"
    original = tmp_path / "original.list"
    filtered = tmp_path / "filtered.list"
    # Review the Python excerpt before allowing a changed manual to execute in CI.
    program = (code + "\n").encode()
    reviewed = "493bf49f709adb9d1bd1118398fa52ac33c06bf98371b376175a08e130bd6f24"
    if hashlib.sha256(program).hexdigest() != reviewed:
        pytest.fail("review the prepared restore example before running it")

    def filter_list() -> int:
        return subprocess.run(  # noqa: S603  # fixed isolated Python, reviewed stdin, no shell
            [sys.executable, "-I", "-S", "-", str(reference), str(original), str(filtered)],
            cwd=tmp_path,
            input=program,
            capture_output=True,
            check=False,
        ).returncode

    header = b"; Archive\n\n"
    table = b"10; 1259 42 TABLE public novels narrare\n"
    data = b"11; 0 42 TABLE DATA public novels narrare\n"
    comments = (
        b"12; 0 0 COMMENT - EXTENSION pg_trgm \n"
        b"13; 0 0 COMMENT - EXTENSION unaccent \n"
        b"14; 0 0 COMMENT - EXTENSION vector \n"
    )
    valid = header + table + comments + data
    reference.write_bytes(valid.replace(b" 42 ", b" 77 "))
    for invalid in (
        valid.replace(table, b""),
        valid.replace(b"pg_trgm", b"vector"),
        valid.replace(b"unaccent", b"unknown"),
        valid.replace(b"11;", b"10;"),
        valid.replace(b"11;", b"wrong;"),
        valid.replace(b"TABLE DATA", b"UNKNOWN"),
        valid.replace(b"novels", b"other"),
        valid + b"15; 0 0 COMMENT public TABLE novels narrare\n",
        valid + b"15; 1259 44 TABLE public other narrare\n",
        valid + b"15; 1259 42 TABLE public novels narrare\n",
    ):
        original.write_bytes(invalid)
        assert filter_list() != 0
        assert not filtered.exists()
    original.write_bytes(valid)
    assert filter_list() == 0
    assert filtered.read_bytes() == header + table + data
    assert original.read_bytes() == valid
    filtered.unlink()
    reference.unlink()
    assert filter_list() != 0
    assert not filtered.exists()


def test_external_restore_handles_app_host_loss() -> None:
    prose = " ".join(
        _read(INSTALL_DOC).partition("## Moving your own server to PostgreSQL 19")[2].split()
    )
    _ordered(prose, "docker stop narrare", "abort", "replacement app host", "omit")
    _ordered(
        prose, "verified promotion", "docker start narrare", "docker run", "--env-file", "@sha256:"
    )
    if "other writers" not in prose or re.search(r"docker stop narrare\S*\s*\|\|", prose):
        pytest.fail("require writer isolation and propagate stop failures")


def test_external_restore_uses_distinct_maintenance_db_and_missing_original() -> None:
    prose = " ".join(
        _read(INSTALL_DOC).partition("## Moving your own server to PostgreSQL 19")[2].split()
    )
    _ordered(
        prose,
        "maintenance database",
        "CONNECT",
        "PGPASSFILE",
        "createdb --maintenance-db=maintenance",
        "psql",
        "-d maintenance",
    )
    _ordered(
        prose,
        "replacement database server",
        "absent",
        "createdb --maintenance-db=maintenance -U narrare -T template0 books",
    )
    _ordered(prose, "--no-acl", "verified promotion", "migrate.env", "runtime role")
    if re.search(r"\bcreatedb\b[^.]*\|\|", prose):
        pytest.fail("never ignore a creation failure")
