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


def _heading_section(text: str, heading: str) -> str:
    start = re.search(rf"^{re.escape(heading)}\n", text, re.MULTILINE)
    assert start is not None, f"missing section: {heading}"
    return re.split(
        r"^#{1," + str(len(heading.split()[0])) + r"} ",
        text[start.end() :],
        maxsplit=1,
        flags=re.MULTILINE,
    )[0]


def _move_section() -> str:
    return _heading_section(
        _read(INSTALL_DOC), "## Moving an existing installation from PostgreSQL 17"
    )


def _manual_block(heading: str) -> str:
    blocks = _command_blocks(_heading_section(_move_section(), f"### {heading}"))
    assert len(blocks) == 1, f"expected one independent block for {heading}"
    return blocks[0]


@pytest.mark.parametrize(
    ("heading", "writes_files"),
    [
        ("Keep the running configuration", True),
        ("Stop the app and dump PostgreSQL 17", True),
        ("Restore into an empty PostgreSQL 19 database", False),
        ("Verify the restore", True),
        ("Return before the PostgreSQL 19 app starts", True),
        ("Start the PostgreSQL 19 stack", False),
    ],
)
def test_manual_move_blocks_protect_their_own_execution(heading: str, writes_files: bool) -> None:
    block = _manual_block(heading)
    assert block.startswith("set -euo pipefail")
    assert "compgen -e" in block
    assert "^(NARRE_|POSTGRES_|COMPOSE_)" in block
    if writes_files:
        _ordered(block, "umask 077", "set -C")
    if "config" in block:
        assert not re.search(r"\bconfig\s*$", block, re.MULTILINE)


def test_old_source_is_captured_before_stop_and_both_role_shapes_are_documented() -> None:
    capture = _manual_block("Keep the running configuration")
    _ordered(
        capture,
        "mktemp -d",
        "docker inspect",
        "RepoDigests",
        "PG_VERSION",
        "current_database()",
        "pg_get_userbyid",
        "chmod 600",
    )
    assert "stop app" not in capture
    move = _move_section()
    _ordered(
        move,
        "### Keep the running configuration",
        "### Stop the app and dump PostgreSQL 17",
        "### Configure the new release",
        "### Restore into an empty PostgreSQL 19 database",
    )
    config = " ".join(_heading_section(move, "### Configure the new release").split())
    for term in (
        "v0.10.2",
        "only `NARRE_SECRET_KEY`",
        "both default to `narrare`",
        "Single-role source",
        "Already split source",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "NARRE_MIGRATION_DATABASE_URL",
        "NARRE_DB_USER",
        "NARRE_DB_PASSWORD",
        "different",
        "NARRE_SECRET_KEY",
        "NARRE_DB_NAME",
        "NARRE_PORT",
        "NARRE_IMAGE",
        "NARRE_NEW_INSTALLATION",
        "project",
        "volume",
    ):
        assert term in config


def test_manual_move_archives_off_host_before_shutting_down() -> None:
    dump = _manual_block("Stop the app and dump PostgreSQL 17")
    _ordered(
        dump,
        "mountpoint -q",
        "mktemp -d",
        "mktemp -d",
        "SHOW server_version_num",
        "stop app",
        "SELECT (SELECT count(*) FROM novels)",
        "SHOW standard_conforming_strings",
        "pg_dump",
        "--format=custom --no-owner",
        "test -s",
        "pg_restore --list",
        "cp ",
        "cmp ",
        "mv -T",
        " down",
    )
    assert "down -v" not in dump
    assert "pg_restore --list" in dump and "pg_restore --clean" not in dump


def test_minimal_pg17_install_uses_a_new_owner_password() -> None:
    config = " ".join(_heading_section(_move_section(), "### Configure the new release").split())
    single_role = config.split("**Single-role source", 1)[1].split("**Already split source", 1)[0]
    _ordered(
        single_role,
        "only `NARRE_SECRET_KEY`",
        "both default to `narrare`",
        "Keep the old owner name and recorded database name",
        "new strong password",
        "`POSTGRES_PASSWORD`",
        "percent-encode that new password",
        "`NARRE_MIGRATION_DATABASE_URL`",
        "old password belongs only in the protected PostgreSQL 17 recovery settings",
    )
    assert "its effective password" not in single_role


def test_manual_move_requires_empty_target_and_no_pending_jobs_before_app_start() -> None:
    restore = _manual_block("Restore into an empty PostgreSQL 19 database")
    _ordered(
        restore,
        "config --format json",
        "up -d --wait postgres",
        "SHOW server_version_num",
        "SELECT count(*) FROM pg_tables",
        "pg_restore --exit-on-error --single-transaction --no-owner --no-acl",
    )
    verify = _manual_block("Verify the restore")
    _ordered(
        verify,
        "SELECT (SELECT count(*) FROM novels)",
        "diff -u",
        "SELECT count(*) FROM jobs WHERE status IN ('queued','running')",
    )
    start = _manual_block("Start the PostgreSQL 19 stack")
    _ordered(
        start,
        "config --format json",
        ".services.app.image",
        ".services.migrate.image",
        ".volumes[.source].name",
        "up -d",
        " ps",
    )
    assert ".env.pg17" not in start


def test_manual_move_return_uses_the_running_digest_from_before_the_move() -> None:
    move = _move_section()
    rollback = _manual_block("Return before the PostgreSQL 19 app starts")
    _ordered(
        rollback,
        "previous-image",
        " down",
        ".env.pg17",
        "export NARRE_IMAGE",
        "config --format json",
        ".services.app.image",
        " pull",
        " up -d",
    )
    assert "docker-compose.release.pg17.yml" in rollback
    flat = " ".join(move.split())
    for term in (
        "never start the app to test a restore",
        "never restore over a non-empty database",
        "never delete a populated volume",
        "fresh empty",
        "provider access",
        "keep that same volume binding",
        "no automatic data reconciliation from 19 back to 17",
        "restore on 19",
        "never deletes it",
        "independent restore check",
        "deliberate decision",
        "old stack stopped while the 19 stack runs",
    ):
        assert term in flat


def test_keep_the_legacy_volume_until_a_restore_and_a_deliberate_decision() -> None:
    move = _move_section()
    _ordered(
        move, "independent restore check", "deliberate decision", "rm migrate", "docker volume rm"
    )
    assert "<project>_pgdata" not in move
    assert "recreate an empty legacy volume" in " ".join(move.split())
    assert not re.search(r"volume rm|down -v|--force", _commands(move))
    decisions = _read(Path("docs/architecture/decisions/INDEX.md"))
    assert "successful independent restore on 19, then a deliberate operator decision" in decisions
    design = _read(Path("docs/superpowers/specs/2026-12-23-postgresql-19-design.md"))
    assert "**Historical design" in design.partition("## Diagnostics")[0]
    adr = _read(Path("docs/architecture/decisions/ADR-107-postgresql-major-upgrade.md"))
    assert "**Historical status (2026-12-24):**" in adr
    for heading in ("## Context", "## Decision"):
        section = " ".join(_heading_section(adr, heading).split())
        _ordered(section, "successful independent restore on 19", "then a deliberate decision")


def test_quickstart_dumps_pg17_while_it_runs_inside_compose() -> None:
    text = _read(Path("docs/dev/QUICKSTART.md"))
    section = _heading_section(text, "### Development databases written by PostgreSQL 17")
    assert text.index("### Development databases written by PostgreSQL 17") < text.index(
        "just dev-setup"
    )
    dump, restore = _command_blocks(section)
    _ordered(
        dump,
        "set -euo pipefail",
        "umask 077",
        "set -C",
        "mktemp -d",
        "docker-compose.dev.pg17.yml",
        "SHOW server_version_num",
        "pg_dump -U narrare -d narrare_v2_dev --format=custom --no-owner",
        "test -s",
        "pg_restore --list",
        " down",
    )
    assert " up " not in dump and "stop postgres" not in dump
    _ordered(
        restore,
        "set -euo pipefail",
        "docker-compose.dev.yml",
        "up -d --wait postgres",
        "SHOW server_version_num",
        "SELECT count(*) FROM pg_tables",
        "pg_restore --exit-on-error --single-transaction --no-owner --no-acl",
        "just dev-setup",
    )
    assert "127.0.0.1" not in dump + restore and " down -v" not in dump + restore


def test_operational_pointers_use_the_live_major_and_migration_logs() -> None:
    github = _read(Path("docs/architecture/github.md"))
    assert "Postgres service (pinned by digest, `pg19`)" in github
    install = " ".join(_read(INSTALL_DOC).split())
    assert "`postgresql16` template is not compatible" in install
    assert "the live postgresql 19 volume alone is not a backup" in install.lower()
    help_text = " ".join(_read(Path("docs/user/troubleshooting.md")).split())
    for term in (
        "logs migrate",
        "app checks both PostgreSQL major 19 and the Alembic head",
        "nothing declares this as a new installation",
        "legacy data volume",
        "in 18+, these Docker images",
        "standard_conforming_strings",
        "old PostgreSQL 17 volume",
        "server-version refusal",
    ):
        assert term in help_text
    for obsolete in (
        "upgrade_postgres_17_to_19.sh",
        "awaits its decision",
        "changed after its dump",
    ):
        assert obsolete not in help_text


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
        "the live postgresql 19 volume alone is not a backup",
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
    commands = _commands(restore.partition("### Start after an ordinary restore")[0])
    _ordered(
        commands,
        "set -euo pipefail",
        "archive=${1:?",
        "image=${2:?",
        "project=${3:?",
        "volume=${4:?",
        'docker compose -p "$project" -f docker-compose.release.yml',
        "config --format json",
        "up -d --wait --no-recreate postgres",
        "check_binding\n",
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
        "check_binding\n",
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


def test_backup_restore_and_followup_require_explicit_project_and_volume() -> None:
    text = _read(INSTALL_DOC)
    daily = _commands(_heading_section(text, "### Daily copy"))
    _ordered(
        daily,
        "project=${1:?",
        "volume=${2:?",
        'docker compose -p "$project" -f docker-compose.release.yml',
        "ps -q postgres",
        "com.docker.compose.project",
        ' = "$project $volume"',
        "pg_dump",
    )
    move = _move_section()
    _ordered(
        _heading_section(move, "### Start the PostgreSQL 19 stack"),
        'docker compose -p "$project"',
        "images -q app",
        'bash daily-copy.sh "$project" "$volume19"',
    )
    _ordered(
        _heading_section(text, "## Upgrading"),
        "Take a [backup](#backups) first",
        'bash daily-copy.sh "$project" "$volume"',
        'docker compose -p "$project"',
    )
    ordinary = _commands(_heading_section(text, "### Start after an ordinary restore"))
    _ordered(
        ordinary,
        'docker compose -p "$project"',
        "com.docker.compose.project",
        ' = "$project $volume"',
        "run --rm --no-deps migrate",
        "up -d --no-deps app",
    )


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
