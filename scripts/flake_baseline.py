"""Ratchet the test suite's wall-clock workarounds against a committed baseline.

A flake is a defect to fix, not a delay to raise (docs/_shared/CONSTRAINTS.md#flakes).
This gate freezes the wall-clock workarounds already in the tree so a change
can still pay one down, but cannot add a new one or raise an existing value.
It scans tracked test and test-harness sources for the two evidenced classes
of explicit waits and timeouts:

Python test sources (rooted set, matching pytest's collection convention):
- every .py under app/**/tests/, app/**/e2e/, e2e/ and scripts/tests/
  (helpers and conftest included);
- every test_*.py under app/ outside those folders — the files pytest
  collects from testpaths = ["app", "scripts/tests"] (e.g. app/api/).

Kinds scanned in those files:
- wait_for_timeout — Playwright *.wait_for_timeout(...) and
  getattr(<anything>, "wait_for_timeout")(...); a timeout= keyword supplies
  the value when there is no positional argument;
- time.sleep, asyncio.sleep — direct module forms plus per-file import
  resolution: import time|asyncio [as x] binds module aliases, and
  from time|asyncio import sleep [as y] (including star imports) binds
  bare sleep names; getattr(x, "sleep")(...) resolves when x is a bound
  time/asyncio module alias; a delay= (or secs=) keyword supplies the value
  when there is no positional argument;
- pytest.mark.timeout — explicit markers, in pytestmark or decorators,
  resolved through per-file imports too: import pytest [as x] and
  from pytest import mark [as y] (including star imports).
Residual: dynamic getattr names, getattr(x, "sleep") where x is not a bound
time/asyncio module alias, and dynamic __import__/importlib imports are not
resolved.

Frontend test sources (rooted set):
- tracked files matching Vitest's include pattern
  *.{test,spec}.?(c|m)[jt]s?(x) under app/, web/ or video/.

Kinds scanned in those files:
- asyncUtilTimeout — suite-level configure({ asyncUtilTimeout: N });
- testTimeout — suite-level vi.setConfig({ testTimeout: N }).
Frontend call sites are found in code only (comments and string/template
literals are skipped), then the configure/vi.setConfig object argument is
parsed with balanced braces, nested values and quoted property names.
Per-call assertion options such as waitFor(..., { timeout: N }) are
deliberately out of scope in v1: today there are 86 waitFor/findBy/expect
timeout sites across 5 files, and zero per-test it/test { timeout } sites.
Those are per-assertion budgets, not suite-level wall-clock workarounds; a
per-test { timeout } option is a future bypass to close if it appears.

Non-literal arguments (a variable, attribute, call or expression) are recorded
under the value <expr>. That way replacing a frozen literal with a variable
does not evade the ratchet: the literal entry disappears (a decrease, allowed)
and a new <expr> tuple appears (blocked unless already frozen).

Baseline: scripts/flake_baseline.json, a sorted JSON object with a version
and entries, each {file, kind, value, count}. Check mode (default) recomputes
the tree and verifies three things:

- the current scan against the baseline file in the working tree (including
  uncommitted edits);
- the current scan against the trusted baseline from the target branch
  (git show <base-ref>:scripts/flake_baseline.json), so a PR cannot add a new
  wait or raise a count and regenerate its own baseline in the same change;
- the baseline file in the working tree against the trusted base baseline:
  the worktree baseline may only shrink (decreases and removals) relative to
  the target branch. New entries or raised counts are blocked, so a PR cannot
  pre-fill an entry for a wait that does not exist yet and let a later PR use
  it.

Every violation fails with the comparison named; decreases remain
information only. The trusted base-ref resolves in this order: --base-ref;
GITHUB_BASE_REF (origin/<ref>, then <ref>); GITHUB_BASE_SHA; then the remotes
origin/main, narrare/main and main. Each candidate is verified with
git rev-parse and the baseline is read with git show. In CI (CI or
GITHUB_ACTIONS set) an unresolvable base-ref fails closed; locally without a
usable git ref the check warns and still runs the worktree-baseline comparison.
--write still regenerates the committed baseline, and warns when the written
baseline exceeds the trusted base; check mode remains the gate.

CLI: uv run python -m scripts.flake_baseline [--base-ref REF] [--write] — the
check-flake-baseline recipe. Stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess  # nosec B404 - fixed argv git commands, no shell
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_PATH = REPO_ROOT / "scripts" / "flake_baseline.json"
BASELINE_REL_PATH = "scripts/flake_baseline.json"
BASELINE_VERSION = 1
EXPR = "<expr>"

EntryKey = tuple[str, str, str]
Counts = dict[EntryKey, int]

_FRONTEND_TEST_NAME_RE = re.compile(r"\.(?:test|spec)\.(?:[cm]?[jt]sx?)$")

_CONFIGURE_CALL_RE = re.compile(r"\bconfigure\s*\(")
_VI_SETCONFIG_CALL_RE = re.compile(r"\bvi\.setConfig\s*\(")
_FRONTEND_NUMBER_RE = re.compile(r"\d[\d_]*(?:\.\d[\d_]*)?")
_JS_IDENTIFIER_RE = re.compile(r"[A-Za-z_$][\w$]*")
# S8705: every CLI/env value that could become a git argv value is validated
# before any subprocess runs. Refs are safe ASCII revision names with no
# leading dash, spaces or shell metacharacters; SHAs are full 40-hex ids.
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


class BaselineError(ValueError):
    """A baseline file that cannot be trusted."""


@dataclass(frozen=True)
class Comparison:
    """The ratchet verdict: violations block, decreases are information only."""

    violations: tuple[str, ...]
    decreases: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.violations


def is_python_test_source(rel: str) -> bool:
    """Whether a repo-relative path belongs to the Python test rooted set."""
    path = PurePosixPath(rel)
    if path.suffix != ".py":
        return False
    parts = path.parts
    if parts[0] == "e2e":
        return True
    if parts[:2] == ("scripts", "tests"):
        return True
    if parts[0] == "app":
        if any(part in {"tests", "e2e"} for part in parts[1:-1]):
            return True
        return path.name.startswith("test_")
    return False


def is_frontend_test_source(rel: str) -> bool:
    """Whether a repo-relative path belongs to the frontend test rooted set."""
    path = PurePosixPath(rel)
    if path.parts[0] not in {"app", "web", "video"}:
        return False
    return _FRONTEND_TEST_NAME_RE.search(path.name) is not None


def _git_tracked_files(root: Path) -> list[str] | None:
    """Tracked paths in a git checkout, or None for a plain directory (tests)."""
    try:
        completed = subprocess.run(  # nosec  # fixed argv, no shell
            ["git", "ls-files", "-z"],  # noqa: S607  # git from PATH
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return [path for path in completed.stdout.split("\0") if path]


def _walk_files(root: Path) -> list[str]:
    ignored = {".git", ".venv", "__pycache__", "node_modules"}
    files: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in ignored for part in rel_parts):
            continue
        files.append(PurePosixPath(*rel_parts).as_posix())
    return files


def discover_sources(root: Path) -> list[str]:
    """Sorted repo-relative paths in the rooted set.

    In a git checkout only tracked files count, so an untracked scratch test
    cannot move the baseline; on a plain directory (unit-test tmp trees) every
    matching file is walked.
    """
    tracked = _git_tracked_files(root)
    candidates = tracked if tracked is not None else _walk_files(root)
    return sorted(
        rel for rel in candidates if is_python_test_source(rel) or is_frontend_test_source(rel)
    )


def _canonical_number(value: int | float) -> str:
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


def _numeric_value(node: ast.expr | None) -> str:
    if (
        isinstance(node, ast.Constant)
        and not isinstance(node.value, bool)
        and isinstance(node.value, (int, float))
    ):
        return _canonical_number(node.value)
    return EXPR


@dataclass(frozen=True)
class PythonImports:
    """Per-file bindings that resolve sleep/wait and pytest-marker calls."""

    modules: Mapping[str, str]
    sleeps: Mapping[str, str]
    marks: frozenset[str]


def _resolve_python_imports(tree: ast.Module) -> PythonImports:
    """Collect time/asyncio/pytest aliases and sleep/mark bindings in source order.

    Handles import x [as y], from x import name [as y], and star imports.
    Bindings are file-wide (scope-insensitive): a nested import shadows the
    module binding for the whole file, the same heuristic the gate documents.
    """
    modules: dict[str, str] = {}
    sleeps: dict[str, str] = {}
    marks: set[str] = set()
    imports: list[ast.Import | ast.ImportFrom] = [
        node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    imports.sort(key=lambda node: (node.lineno, node.col_offset))
    for node in imports:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in {"time", "asyncio", "pytest"}:
                    modules[alias.asname or alias.name] = alias.name
            continue
        if node.level != 0 or node.module not in {"time", "asyncio", "pytest"}:
            continue
        module = node.module
        for alias in node.names:
            if module == "pytest":
                if alias.name == "mark":
                    marks.add(alias.asname or "mark")
                elif alias.name == "*":
                    marks.add("mark")
            elif alias.name == "sleep":
                sleeps[alias.asname or "sleep"] = f"{module}.sleep"
            elif alias.name == "*":
                sleeps["sleep"] = f"{module}.sleep"
    return PythonImports(modules, sleeps, frozenset(marks))


def _is_pytest_timeout(func: ast.expr, imports: PythonImports) -> bool:
    if not (isinstance(func, ast.Attribute) and func.attr == "timeout"):
        return False
    target = func.value
    if isinstance(target, ast.Name):
        return target.id in imports.marks
    return (
        isinstance(target, ast.Attribute)
        and target.attr == "mark"
        and isinstance(target.value, ast.Name)
        and imports.modules.get(target.value.id) == "pytest"
    )


def _pytest_timeout_value(node: ast.Call) -> str:
    if node.args:
        return _numeric_value(node.args[0])
    for keyword in node.keywords:
        if keyword.arg == "timeout":
            return _numeric_value(keyword.value)
    return EXPR


def _getattr_literal_name(node: ast.Call) -> str | None:
    """The literal attribute name of getattr(obj, "name", ...), or None."""
    if not (isinstance(node.func, ast.Name) and node.func.id == "getattr"):
        return None
    if len(node.args) < 2:
        return None
    name = node.args[1]
    if isinstance(name, ast.Constant) and isinstance(name.value, str):
        return name.value
    return None


def _call_kind(func: ast.expr, imports: PythonImports) -> str | None:
    """The scanned kind of a call target, after import resolution."""
    if isinstance(func, ast.Name):
        return imports.sleeps.get(func.id)
    if isinstance(func, ast.Attribute):
        if func.attr == "wait_for_timeout":
            return "wait_for_timeout"
        if func.attr == "sleep" and isinstance(func.value, ast.Name):
            module = imports.modules.get(func.value.id)
            if module == "time" or module == "asyncio":
                return f"{module}.sleep"
        return None
    if isinstance(func, ast.Call):
        name = _getattr_literal_name(func)
        if name == "wait_for_timeout":
            return "wait_for_timeout"
        if name == "sleep" and func.args:
            target = func.args[0]
            if isinstance(target, ast.Name):
                module = imports.modules.get(target.id)
                if module == "time" or module == "asyncio":
                    return f"{module}.sleep"
    return None


def _call_value(node: ast.Call, kind: str) -> str:
    """The scanned call's wait/timeout value, positional or relevant keyword."""
    if node.args:
        return _numeric_value(node.args[0])
    keywords = ("timeout",) if kind == "wait_for_timeout" else ("delay", "secs")
    for keyword in node.keywords:
        if keyword.arg in keywords:
            return _numeric_value(keyword.value)
    return EXPR


def scan_python_source(text: str) -> list[tuple[str, str]]:
    """Return (kind, value) for every scanned call in one Python source."""
    tree = ast.parse(text)
    imports = _resolve_python_imports(tree)
    found: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _is_pytest_timeout(node.func, imports):
            found.append(("pytest.mark.timeout", _pytest_timeout_value(node)))
            continue
        kind = _call_kind(node.func, imports)
        if kind is None:
            continue
        found.append((kind, _call_value(node, kind)))
    return found


def _strip_js_comments(text: str) -> str:
    """Remove // and /* */ comments while preserving string literals."""
    out: list[str] = []
    index = 0
    length = len(text)
    quote: str | None = None
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if quote is not None:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(nxt)
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "/" and nxt == "/":
            while index < length and text[index] != "\n":
                index += 1
            continue
        if char == "/" and nxt == "*":
            index += 2
            while index < length and not (
                text[index] == "*" and index + 1 < length and text[index + 1] == "/"
            ):
                if text[index] == "\n":
                    out.append("\n")
                index += 1
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _code_mask(text: str) -> str:
    """Blank comments and string/template literal contents, preserving offsets.

    The mask has the same length as text so call-site regex matches can only
    hit real code; the original text is then parsed string-aware for the
    object argument (quoted property names stay visible there).
    """
    out = list(text)
    index = 0
    length = len(text)
    quote: str | None = None
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if quote is not None:
            if char == "\\" and index + 1 < length:
                if out[index] != "\n":
                    out[index] = " "
                if out[index + 1] != "\n":
                    out[index + 1] = " "
                index += 2
                continue
            if char == quote:
                out[index] = " "
                quote = None
            elif char != "\n":
                out[index] = " "
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
            out[index] = " "
            index += 1
            continue
        if char == "/" and nxt == "/":
            out[index] = " "
            out[index + 1] = " "
            index += 2
            while index < length and text[index] != "\n":
                out[index] = " "
                index += 1
            continue
        if char == "/" and nxt == "*":
            out[index] = " "
            out[index + 1] = " "
            index += 2
            while index < length and not (
                text[index] == "*" and index + 1 < length and text[index + 1] == "/"
            ):
                if text[index] != "\n":
                    out[index] = " "
                index += 1
            if index < length:
                out[index] = " "
                index += 1
            if index < length:
                out[index] = " "
                index += 1
            continue
        index += 1
    return "".join(out)


def _balanced_object_body(text: str, start: int) -> str | None:
    """Return the text inside the brace-balanced object starting at start."""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    index = start
    length = len(text)
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if char in {"'", '"', "`"}:
            quote = char
            index += 1
            while index < length:
                if text[index] == "\\" and index + 1 < length:
                    index += 2
                    continue
                if text[index] == quote:
                    index += 1
                    break
                index += 1
            continue
        if char == "/" and nxt == "/":
            index += 2
            while index < length and text[index] != "\n":
                index += 1
            continue
        if char == "/" and nxt == "*":
            index += 2
            while index < length and not (
                text[index] == "*" and index + 1 < length and text[index + 1] == "/"
            ):
                index += 1
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : index]
        index += 1
    return None


def _find_call_objects(text: str, mask: str, pattern: re.Pattern[str]) -> list[str]:
    """Object-argument bodies of code-only calls matching pattern."""
    bodies: list[str] = []
    for match in pattern.finditer(mask):
        index = match.end()
        while index < len(mask) and mask[index].isspace():
            index += 1
        if index >= len(mask) or mask[index] != "{":
            continue
        body = _balanced_object_body(text, index)
        if body is not None:
            bodies.append(body)
    return bodies


def _find_top_level_colon(chunk: str) -> int | None:
    depth = 0
    index = 0
    length = len(chunk)
    while index < length:
        char = chunk[index]
        if char in {"'", '"', "`"}:
            quote = char
            index += 1
            while index < length:
                if chunk[index] == "\\" and index + 1 < length:
                    index += 2
                    continue
                if chunk[index] == quote:
                    index += 1
                    break
                index += 1
            continue
        if char in "{[(":
            depth += 1
        elif char in "}])":
            depth = max(0, depth - 1)
        elif char == ":" and depth == 0:
            return index
        index += 1
    return None


def _property_name(raw: str) -> str | None:
    name = raw.strip()
    if not name:
        return None
    if len(name) >= 2 and name[0] in {"'", '"', "`"} and name[-1] == name[0]:
        inner = name[1:-1]
        decoded: list[str] = []
        index = 0
        while index < len(inner):
            if inner[index] == "\\" and index + 1 < len(inner):
                decoded.append(inner[index + 1])
                index += 2
            else:
                decoded.append(inner[index])
                index += 1
        return "".join(decoded)
    if _JS_IDENTIFIER_RE.fullmatch(name):
        return name
    return None


def _iter_object_properties(body: str) -> list[tuple[str, str]]:
    """Top-level (name, raw value) properties of an object body."""
    chunks: list[str] = []
    depth = 0
    index = 0
    start = 0
    length = len(body)
    while index < length:
        char = body[index]
        if char in {"'", '"', "`"}:
            quote = char
            index += 1
            while index < length:
                if body[index] == "\\" and index + 1 < length:
                    index += 2
                    continue
                if body[index] == quote:
                    index += 1
                    break
                index += 1
            continue
        if char in "{[(":
            depth += 1
        elif char in "}])":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            chunks.append(body[start:index])
            start = index + 1
        index += 1
    chunks.append(body[start:])
    properties: list[tuple[str, str]] = []
    for chunk in chunks:
        colon = _find_top_level_colon(chunk)
        if colon is None:
            continue
        name = _property_name(chunk[:colon])
        if name is not None:
            properties.append((name, chunk[colon + 1 :].strip()))
    return properties


def _frontend_value(raw: str) -> str:
    value = raw.strip()
    if _FRONTEND_NUMBER_RE.fullmatch(value):
        normalized = value.replace("_", "")
        if "." in normalized:
            return _canonical_number(float(normalized))
        return str(int(normalized))
    return EXPR


def scan_frontend_source(text: str) -> list[tuple[str, str]]:
    """Return (kind, value) for every suite-level timeout config in one file."""
    mask = _code_mask(text)
    found: list[tuple[str, str]] = []
    for body in _find_call_objects(text, mask, _CONFIGURE_CALL_RE):
        for name, value in _iter_object_properties(_strip_js_comments(body)):
            if name == "asyncUtilTimeout":
                found.append(("asyncUtilTimeout", _frontend_value(value)))
    for body in _find_call_objects(text, mask, _VI_SETCONFIG_CALL_RE):
        for name, value in _iter_object_properties(_strip_js_comments(body)):
            if name == "testTimeout":
                found.append(("testTimeout", _frontend_value(value)))
    return found


def scan_tree(root: Path) -> Counts:
    """Count every scanned (file, kind, value) tuple under root."""
    counts: Counts = {}
    for rel in discover_sources(root):
        text = (root / rel).read_text(encoding="utf-8")
        if is_python_test_source(rel):
            try:
                found = scan_python_source(text)
            except SyntaxError as exc:
                raise ValueError(f"{rel}: cannot parse Python source: {exc}") from exc
        else:
            found = scan_frontend_source(text)
        for kind, value in found:
            key = (rel, kind, value)
            counts[key] = counts.get(key, 0) + 1
    return counts


def baseline_payload(counts: Mapping[EntryKey, int]) -> dict[str, object]:
    """The baseline document with entries sorted by (file, kind, value)."""
    entries = [
        {"file": file, "kind": kind, "value": value, "count": counts[(file, kind, value)]}
        for file, kind, value in sorted(counts)
    ]
    return {"version": BASELINE_VERSION, "entries": entries}


def render_baseline(counts: Mapping[EntryKey, int]) -> str:
    """Deterministic JSON text for the committed baseline."""
    return json.dumps(baseline_payload(counts), indent=2, ensure_ascii=False) + "\n"


def parse_baseline(text: str) -> Counts:
    """Parse and validate baseline JSON text; raise BaselineError when malformed."""
    try:
        raw: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BaselineError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise BaselineError("baseline must be a JSON object")
    document = cast("dict[str, object]", raw)
    if document.get("version") != BASELINE_VERSION:
        raise BaselineError(f"baseline version must be {BASELINE_VERSION}")
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise BaselineError("baseline entries must be a list")
    counts: Counts = {}
    for index, raw_entry in enumerate(cast("list[object]", raw_entries)):
        if not isinstance(raw_entry, dict):
            raise BaselineError(f"entry {index} must be an object")
        entry = cast("dict[str, object]", raw_entry)
        file = entry.get("file")
        kind = entry.get("kind")
        value = entry.get("value")
        count = entry.get("count")
        if not isinstance(file, str) or not isinstance(kind, str) or not isinstance(value, str):
            raise BaselineError(f"entry {index} needs string file, kind and value")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise BaselineError(f"entry {index} count must be a positive integer")
        key = (file, kind, value)
        if key in counts:
            raise BaselineError(f"duplicate entry: {file} {kind} {value}")
        counts[key] = count
    return counts


def load_baseline(path: Path) -> Counts:
    return parse_baseline(path.read_text(encoding="utf-8"))


def compare_counts(baseline: Mapping[EntryKey, int], current: Mapping[EntryKey, int]) -> Comparison:
    """Compare current counts to the baseline.

    A new tuple or an increased count is a violation; a decreased count or a
    removed tuple is a decrease and always allowed. A changed value is a
    removal plus a new tuple, so it fails until the baseline is regenerated
    deliberately.
    """
    violations: list[str] = []
    decreases: list[str] = []
    for key in sorted(current):
        file, kind, value = key
        current_count = current[key]
        base_count = baseline.get(key)
        if base_count is None:
            violations.append(f"NEW {file} [{kind}={value}] count={current_count}")
        elif current_count > base_count:
            violations.append(f"INCREASED {file} [{kind}={value}] {base_count} -> {current_count}")
        elif current_count < base_count:
            decreases.append(f"DECREASED {file} [{kind}={value}] {base_count} -> {current_count}")
    for key in sorted(baseline):
        if key not in current:
            file, kind, value = key
            decreases.append(f"REMOVED {file} [{kind}={value}] {baseline[key]} -> 0")
    return Comparison(tuple(violations), tuple(decreases))


class BaseRefError(BaselineError):
    """A trusted base ref that cannot be resolved or read."""


@dataclass(frozen=True)
class TrustedBaseline:
    """A baseline read from a verified git revision."""

    counts: Counts
    label: str


def _is_ci(env: Mapping[str, str]) -> bool:
    return bool(env.get("GITHUB_ACTIONS") or env.get("CI"))


def _validated_ref(value: str) -> str | None:
    """Return value when it is a safe git ref name, else None (S8705)."""
    if _SAFE_REF_RE.fullmatch(value):
        return value
    return None


def _validated_sha(value: str) -> str | None:
    """Return value when it is a full 40-hex commit id, else None (S8705)."""
    if _COMMIT_SHA_RE.fullmatch(value):
        return value
    return None


def _git_command(root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str] | None:
    """Run a fixed-argv git command in root, or None when git is unavailable."""
    try:
        return subprocess.run(  # noqa: S603  # nosec B603 - fixed argv, no shell
            [  # noqa: S607  # git from PATH
                "git",
                "--no-lazy-fetch",
                "--no-replace-objects",
                *args,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None


def _resolve_commit(root: Path, ref: str) -> str | None:
    validated_ref = _validated_ref(ref)
    if validated_ref is None:
        return None
    completed = _git_command(
        root,
        [
            "rev-parse",
            "--verify",
            "--quiet",
            "--end-of-options",
            f"{validated_ref}^{{commit}}",
        ],
    )
    if completed is None or completed.returncode != 0:
        return None
    return _validated_sha(completed.stdout.strip())


def base_ref_candidates(env: Mapping[str, str]) -> list[str]:
    """Candidate base refs in resolution order, deduplicated.

    Malformed env hints are dropped before they can reach git.
    """
    candidates: list[str] = []
    base_ref = _validated_ref(env.get("GITHUB_BASE_REF", ""))
    if base_ref is not None:
        candidates.extend([f"origin/{base_ref}", base_ref])
    base_sha = _validated_sha(env.get("GITHUB_BASE_SHA", ""))
    if base_sha is not None:
        candidates.append(base_sha)
    candidates.extend(["origin/main", "narrare/main", "main"])
    unique: list[str] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def _read_baseline_at_commit(
    root: Path, ref: str, sha: str, rel: str = BASELINE_REL_PATH
) -> TrustedBaseline:
    validated_sha = _validated_sha(sha)
    if validated_sha is None:
        raise BaseRefError(f"resolved base revision {sha!r} is not a 40-hex commit id")
    if rel != BASELINE_REL_PATH:
        raise BaseRefError(f"unsupported baseline path {rel!r}")
    completed = _git_command(root, ["show", "--end-of-options", f"{validated_sha}:{rel}"])
    if completed is None:
        raise BaseRefError("git is not available to read the trusted base baseline")
    short_sha = validated_sha[:12]
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "git show failed"
        raise BaseRefError(f"cannot read {rel} at base ref {ref!r} ({short_sha}): {detail}")
    label = f"{ref} ({short_sha})"
    try:
        counts = parse_baseline(completed.stdout)
    except BaselineError as exc:
        raise BaseRefError(f"{rel} at base ref {ref!r} ({short_sha}) is invalid: {exc}") from exc
    return TrustedBaseline(counts, label)


def resolve_base_baseline(
    root: Path = REPO_ROOT,
    *,
    base_ref: str | None = None,
    env: Mapping[str, str] | None = None,
    rel: str = BASELINE_REL_PATH,
) -> TrustedBaseline | None:
    """Resolve the trusted baseline from the target branch in git.

    An explicit base_ref must have a safe ref form, resolve to a commit and
    carry a readable, valid baseline (BaseRefError otherwise). Without one,
    safe candidates are tried in order and None is returned when none
    resolves to a commit; malformed env hints are skipped before git.
    """
    if rel != BASELINE_REL_PATH:
        raise BaseRefError(f"unsupported baseline path {rel!r}")
    environ = os.environ if env is None else env
    if base_ref is not None:
        candidate = base_ref
        if not candidate:
            raise BaseRefError("--base-ref must not be empty")
        if _validated_ref(candidate) is None:
            raise BaseRefError(f"base ref {candidate!r} has an invalid form")
        sha = _resolve_commit(root, candidate)
        if sha is None:
            raise BaseRefError(f"base ref {candidate!r} does not resolve to a commit in {root}")
        return _read_baseline_at_commit(root, candidate, sha, rel)
    for raw_candidate in base_ref_candidates(environ):
        candidate = _validated_ref(raw_candidate)
        if candidate is None:
            continue
        sha = _resolve_commit(root, candidate)
        if sha is None:
            continue
        return _read_baseline_at_commit(root, candidate, sha, rel)
    return None


def _trusted_baseline(
    root: Path,
    *,
    base_baseline: Mapping[EntryKey, int] | None,
    base_label: str,
    base_ref: str | None,
    env: Mapping[str, str] | None,
) -> TrustedBaseline | None:
    if base_baseline is not None:
        return TrustedBaseline(dict(base_baseline), base_label)
    return resolve_base_baseline(root, base_ref=base_ref, env=env)


def write_baseline(
    root: Path = REPO_ROOT,
    path: Path = BASELINE_PATH,
    *,
    base_baseline: Mapping[EntryKey, int] | None = None,
    base_label: str = "injected base",
    base_ref: str | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    counts = scan_tree(root)
    path.write_text(render_baseline(counts), encoding="utf-8")
    print(f"wrote {path} ({len(counts)} entries)")
    environ = os.environ if env is None else env
    try:
        trusted = _trusted_baseline(
            root,
            base_baseline=base_baseline,
            base_label=base_label,
            base_ref=base_ref,
            env=environ,
        )
    except BaseRefError as exc:
        print(
            f"warning: cannot verify written baseline against trusted base: {exc}",
            file=sys.stderr,
        )
        return 0
    if trusted is None:
        if _is_ci(environ):
            print(
                "warning: cannot resolve a trusted base ref in CI; "
                "written baseline was not verified against the target branch",
                file=sys.stderr,
            )
        return 0
    above = compare_counts(trusted.counts, counts)
    if not above.ok:
        print(
            f"warning: written baseline exceeds trusted base ({trusted.label}); "
            "check mode will fail until those workarounds are removed:",
            file=sys.stderr,
        )
        for line in above.violations:
            print(f"  {line}", file=sys.stderr)
    return 0


def check_baseline(
    root: Path = REPO_ROOT,
    path: Path = BASELINE_PATH,
    *,
    base_baseline: Mapping[EntryKey, int] | None = None,
    base_label: str = "injected base",
    base_ref: str | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    try:
        baseline = load_baseline(path)
    except (OSError, BaselineError) as exc:
        print(
            f"flake baseline unreadable at {path}: {exc}; "
            "run uv run python -m scripts.flake_baseline --write",
            file=sys.stderr,
        )
        return 1
    environ = os.environ if env is None else env
    try:
        trusted = _trusted_baseline(
            root,
            base_baseline=base_baseline,
            base_label=base_label,
            base_ref=base_ref,
            env=environ,
        )
    except BaseRefError as exc:
        print(f"flake baseline: trusted base baseline unavailable: {exc}", file=sys.stderr)
        return 1
    if trusted is None:
        if _is_ci(environ):
            print(
                "flake baseline: cannot resolve a trusted base ref in CI; "
                "pass --base-ref or fetch the target branch (failing closed)",
                file=sys.stderr,
            )
            return 1
        print(
            "warning: cannot resolve a trusted base ref; checking only the worktree baseline",
            file=sys.stderr,
        )
    current = scan_tree(root)
    worktree = compare_counts(baseline, current)
    for line in worktree.decreases:
        print(f"info: {line}")
    violations: list[str] = [f"worktree-baseline-vs-scan: {line}" for line in worktree.violations]
    if trusted is not None:
        scan_vs_base = compare_counts(trusted.counts, current)
        baseline_vs_base = compare_counts(trusted.counts, baseline)
        violations.extend(
            f"scan-vs-trusted-base ({trusted.label}): {line}" for line in scan_vs_base.violations
        )
        violations.extend(
            f"worktree-baseline-vs-trusted-base ({trusted.label}): {line}"
            for line in baseline_vs_base.violations
        )
        for line in baseline_vs_base.decreases:
            print(f"info: worktree-baseline-vs-trusted-base ({trusted.label}): {line}")
    if violations:
        for line in violations:
            print(line, file=sys.stderr)
        print(
            "flake baseline: new or increased wall-clock workarounds are blocked; "
            "remove the wait or timeout instead of raising the baseline; "
            "the worktree baseline may only shrink relative to the target branch",
            file=sys.stderr,
        )
        return 1
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.flake_baseline",
        description=(
            "Ratchet test wall-clock workarounds against scripts/flake_baseline.json "
            "and the target branch baseline; the worktree baseline may only shrink."
        ),
    )
    parser.add_argument(
        "--base-ref",
        default=None,
        metavar="REF",
        help=(
            "trusted target-branch git ref for the baseline comparison "
            "(default: GITHUB_BASE_REF/SHA or origin/main, narrare/main, main)"
        ),
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help=(
            "regenerate scripts/flake_baseline.json from the current tree "
            "(check mode still blocks growth over the trusted base)"
        ),
    )
    args = parser.parse_args(argv)
    effective_root = REPO_ROOT if root is None else root
    effective_path = BASELINE_PATH if path is None else path
    try:
        if args.write:
            return write_baseline(
                effective_root,
                effective_path,
                base_ref=args.base_ref,
                env=env,
            )
        return check_baseline(
            effective_root,
            effective_path,
            base_ref=args.base_ref,
            env=env,
        )
    except ValueError as exc:
        print(f"flake baseline scan failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
