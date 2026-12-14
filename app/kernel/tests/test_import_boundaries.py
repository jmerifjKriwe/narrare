"""The layering rule (CONSTRAINTS rule 1, spec D13) as an automated gate.

Rules enforced, measured against the production tree only (tests, e2e
suites and the test harness legitimately cross folders):

Python — ``api -> capabilities -> kernel``, one way:

- a capability never imports another capability or the api shell (shared
  code is reached through the kernel and ``app.generated``);
- the kernel imports no capability and not the api shell;
- ``app.api`` is the composition root and may import all of them.

TypeScript — the shell split:

- a capability's ``web/`` imports itself, packages and the shell through
  ``@shell/*`` (or ``@/*``) — never another capability, and never the shell
  by a relative escape;
- the shell (``web/``) imports a capability only from the generated
  composition tables under ``web/lib/generated/``.

Dynamic loading is the one deliberate crossing: ``app.api.main`` mounts
capabilities by folder convention, and two kernel discovery sites load
capability modules through the generated registry / the filesystem
(``app/kernel/db/revisions.py`` model registration, ``app/kernel/prompts/
registry.py`` prompt discovery). The api shell is exempt as the composition
root; the kernel sites are admitted by exact count below, shrink-only —
removing one must remove its admission in the same change.

Governance (spec section 8, owner-approved 2026-12-12 with the review
packages): the failure prevented is a capability silently importing another
capability's internals (or the kernel naming a capability), which review
alone cannot be relied on to catch in dynamic or bulk changes; the
per-change cost is zero unless such an import is added, in which case the
fix is the existing one — move the shared piece to the kernel or reach it
through a generated table; the cheaper alternatives were review-only (the
status quo this gate replaces) and an import-linter dependency (rejected:
the stdlib AST scan follows the `test_user_scoping_rule` precedent and adds
no new tool).
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# Shrink-only: kernel files admitted to load capability modules dynamically,
# with the exact number of `import_module` call sites (bare or attribute
# form) each may keep.
ADMITTED_KERNEL_DYNAMIC_IMPORTS = {
    "app/kernel/db/revisions.py": 1,
    "app/kernel/prompts/registry.py": 1,
}

_MODULE_EXCLUDED_PARTS = {"tests", "e2e", "testing", "generated", "migrations"}


def _area(parts: tuple[str, ...]) -> str:
    if len(parts) >= 3 and parts[0] == "app" and parts[1] == "capabilities":
        return f"capability:{parts[2]}"
    if len(parts) >= 2 and parts[0] == "app":
        return parts[1]
    if parts and parts[0] == "web":
        return "web"
    return "other"


def _python_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted((ROOT / "app").rglob("*.py")):
        if path.name == "__init__.py" and path.parent == ROOT / "app":
            continue
        if _MODULE_EXCLUDED_PARTS & set(path.relative_to(ROOT).parts):
            continue
        if path.name == "conftest.py" or path.name.startswith("test_"):
            continue
        files.append(path)
    return files


def _target_area(module: str) -> str:
    parts = tuple(module.split("."))
    if parts[:2] == ("app", "capabilities"):
        return f"capability:{parts[2]}" if len(parts) > 2 else "capability:*"
    return _area(parts)


def _resolve_relative(source: Path, level: int, module: str | None) -> str:
    relative = source.relative_to(ROOT)
    package = list(relative.with_suffix("").parts[:-1])
    keep = max(0, len(package) - (level - 1))
    parts = package[:keep] + (module.split(".") if module else [])
    return ".".join(parts)


def _dynamic_import_calls(tree: ast.AST) -> list[tuple[int, str | None, str | None]]:
    """Every `import_module` call site, alias-resolved: (lineno, literal
    target or None, literal package or None). The target may arrive
    positionally or as `name=`; the package positionally or as `package=`."""
    loaders = {
        (alias.asname or alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "importlib"
        for alias in node.names
        if alias.name == "import_module"
    }
    found: list[tuple[int, str | None, str | None]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            (isinstance(func, ast.Name) and func.id in loaders)
            or (isinstance(func, ast.Attribute) and func.attr == "import_module")
        ):
            continue
        literal: str | None = None
        package: str | None = None
        if (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            literal = node.args[0].value
        if (
            len(node.args) > 1
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            package = node.args[1].value
        for kw in node.keywords:
            if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                if kw.arg == "name":
                    literal = kw.value.value
                elif kw.arg == "package":
                    package = kw.value.value
        found.append((node.lineno, literal, package))
    return found


def _resolve_dynamic(source: Path, literal: str, package: str | None) -> str:
    """Resolve a relative dynamic-import literal against its package: the
    explicit `package` argument when given, else the source module's own
    package (what a bare `__package__` lookup would compute)."""
    dots = len(literal) - len(literal.lstrip("."))
    rest = literal.lstrip(".")
    if package is None:
        return _resolve_relative(source, dots, rest or None)
    parts = package.split(".")
    keep = max(0, len(parts) - (dots - 1))
    return ".".join(parts[:keep] + (rest.split(".") if rest else []))


def _python_imports(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # The imported names matter, not only the module: `from app import
            # capabilities` names a capability area the bare base (`app`) hides.
            base = (
                _resolve_relative(path, node.level, node.module)
                if node.level
                else (node.module or "")
            )
            found.append((node.lineno, base))
            found.extend((node.lineno, f"{base}.{alias.name}") for alias in node.names)
    # Dynamic loads with a literal target are imports too: a capability
    # loading a sibling by string must meet the same layering rules.
    for lineno, literal, package in _dynamic_import_calls(tree):
        if literal is None:
            continue
        if literal.startswith("."):
            found.append((lineno, _resolve_dynamic(path, literal, package)))
        else:
            found.append((lineno, literal))
    return [(lineno, module) for lineno, module in found if module.startswith("app")]


def test_python_imports_respect_the_layering() -> None:
    violations: list[str] = []
    for path in _python_files():
        source = _area(path.relative_to(ROOT).parts)
        if source in {"generated", "other"}:
            continue
        for lineno, module in _python_imports(path):
            target = _target_area(module)
            forbidden = (
                (
                    source.startswith("capability:")
                    and target.startswith("capability:")
                    and source != target
                )
                or (source == "kernel" and target.startswith("capability:"))
                or (source.startswith("capability:") and target == "api")
                or (source == "kernel" and target == "api")
            )
            if forbidden:
                violations.append(
                    f"{path.relative_to(ROOT)}:{lineno}: {source} imports {module} ({target})"
                )
    assert not violations, (
        "capabilities import only themselves and the kernel; the kernel names no "
        "capability; reach shared code through app.kernel or a generated table:\n"
        + "\n".join(sorted(violations))
    )


def test_kernel_dynamic_imports_stay_within_the_shrink_only_admissions() -> None:
    found: dict[str, int] = {}
    for path in _python_files():
        if _area(path.relative_to(ROOT).parts) != "kernel":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        count = len(_dynamic_import_calls(tree))
        if count:
            found[str(path.relative_to(ROOT))] = count
    assert found == ADMITTED_KERNEL_DYNAMIC_IMPORTS, (
        "kernel dynamic-loading sites changed; the admitted set is shrink-only — "
        f"admitted {ADMITTED_KERNEL_DYNAMIC_IMPORTS}, found {found}"
    )


_TS_GLOB_ARRAY = re.compile(r"""\bimport\.meta\.glob\s*\(\s*\[([^\]]*)\]""")


_TS_SPECIFIER = re.compile(
    r"""\bimport\.meta\.glob\s*\(\s*["'`]([^"'`]+)["'`]"""
    r"""|\bimport\s*\(\s*["'`]([^"'`]+)["'`]\s*\)"""
    r"""|\brequire\s*\(\s*["'`]([^"'`]+)["'`]\s*\)"""
    r"""|\b(?:from|import)\s+(?:type\s+)?["'`]([^"'`]+)["'`]"""
)


def _typescript_files() -> list[Path]:
    files: list[Path] = []
    for base in (ROOT / "web", ROOT / "app" / "capabilities"):
        for path in sorted(base.rglob("*")):
            if path.suffix not in {".ts", ".tsx"} or path.name.endswith(".d.ts"):
                continue
            # Exclusions read repository-relative parts: an absolute checkout
            # path under a directory named `test` must not empty the scan.
            relative_parts = path.relative_to(ROOT).parts
            if (
                ".test." in path.name
                or ".spec." in path.name
                or "node_modules" in relative_parts
                or "test" in relative_parts
            ):
                continue
            files.append(path)
    return files


def _walk(base: Path, specifier: str) -> Path:
    target = base
    for segment in specifier.split("/"):
        if segment == "..":
            target = target.parent
        elif segment not in {".", ""}:
            target = target / segment
    return target


def _resolve_specifier(source: Path, specifier: str) -> Path | None:
    # Aliases normalise exactly like relative specifiers: `@shell/../app/...`
    # really reaches the capabilities tree through the Vite/tsconfig alias.
    if specifier.startswith("@shell/"):
        return _walk(ROOT / "web", specifier[len("@shell/") :])
    if specifier.startswith("@/"):
        return _walk(ROOT / "web", specifier[2:])
    if specifier.startswith("."):
        return _walk(source.parent, specifier)
    return None


def _strip_ts_comments(text: str) -> str:
    """Blank out `//` and `/* */` comments outside strings and regex literals.

    A heuristic scanner, not a parser: template-literal interpolations are
    treated as opaque string content, so a comment marker inside `${...}`
    is missed rather than mis-stripped. Regex literals are recognised by
    the usual heuristic (a `/` where an operand is expected, tracked from
    the last significant token), so a `/*` inside a regex character class
    does not swallow the rest of the file. A commented-out import is not a
    dependency and must not fail the gate.
    """
    out: list[str] = []
    i = 0
    quote: str | None = None
    last_sig = ""
    last_word = ""
    regex_preceders = "(,=:[!&|?{};+-*%<>^~"
    keywords = {
        "return",
        "typeof",
        "case",
        "do",
        "else",
        "in",
        "of",
        "new",
        "delete",
        "void",
        "yield",
        "await",
        "instanceof",
    }
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if quote is None:
            if ch == "/" and nxt == "/":
                while i < len(text) and text[i] != "\n":
                    i += 1
                continue
            if ch == "/" and nxt == "*":
                i += 2
                while i + 1 < len(text) and not (text[i] == "*" and text[i + 1] == "/"):
                    i += 1
                i += 2
                out.append(" ")
                continue
            if ch == "/" and (not last_sig or last_sig in regex_preceders or last_word in keywords):
                # Regex literal: consume to the closing unescaped `/`
                # outside a character class, then its flags.
                out.append(ch)
                i += 1
                in_class = False
                while i < len(text):
                    c = text[i]
                    out.append(c)
                    if c == "\\" and i + 1 < len(text):
                        out.append(text[i + 1])
                        i += 2
                        continue
                    if c == "[":
                        in_class = True
                    elif c == "]":
                        in_class = False
                    elif c == "/" and not in_class:
                        i += 1
                        break
                    elif c == "\n":
                        break
                    i += 1
                while i < len(text) and text[i].isalpha():
                    out.append(text[i])
                    i += 1
                last_sig = ")"
                last_word = ""
                continue
            if ch in "'\"`":
                quote = ch
            out.append(ch)
            if not ch.isspace():
                if ch.isalnum() or ch in "_$":
                    last_word += ch
                else:
                    last_word = ""
                last_sig = ch
            i += 1
            continue
        out.append(ch)
        if ch == "\\" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
            continue
        if ch == quote:
            quote = None
            last_sig = ch
            last_word = ""
        i += 1
    return "".join(out)


def _typescript_violations_for(path: Path, text: str) -> list[str]:
    relative = path.relative_to(ROOT)
    source = _area(relative.parts)
    in_generated = relative.parts[:3] == ("web", "lib", "generated")
    violations: list[str] = []
    stripped = _strip_ts_comments(text)
    specs: list[tuple[str, bool]] = []
    for match in _TS_SPECIFIER.finditer(stripped):
        groups = match.groups()
        specs.append((next(group for group in groups if group is not None), groups[0] is not None))
    for match in _TS_GLOB_ARRAY.finditer(stripped):
        for quoted in re.finditer(r"""["'`]([^"'`]+)["'`]""", match.group(1)):
            if not quoted.group(1).startswith("!"):
                specs.append((quoted.group(1), True))
    for specifier, is_glob in specs:
        if is_glob:
            # Classify the files the pattern actually selects: a wildcard
            # before the capability directory must not hide the area.
            resolved = _resolve_specifier(path, specifier)
            if resolved is None:
                continue
            try:
                pattern = str(resolved.relative_to(ROOT))
            except ValueError:
                continue
            targets = [
                _area(match.relative_to(ROOT).parts)
                for match in sorted(ROOT.glob(pattern))
                if match.is_file()
            ]
        else:
            target_path = _resolve_specifier(path, specifier)
            if target_path is None:
                continue
            try:
                target_relative = target_path.relative_to(ROOT)
            except ValueError:
                continue
            targets = [_area(target_relative.parts)]
        for target in targets:
            cross_capability = (
                source.startswith("capability:")
                and target.startswith("capability:")
                and source != target
            )
            shell_by_relative_escape = (
                source.startswith("capability:")
                and target == "web"
                and not specifier.startswith(("@shell", "@/"))
            )
            shell_names_capability = (
                source == "web" and target.startswith("capability:") and not in_generated
            )
            if cross_capability or shell_by_relative_escape or shell_names_capability:
                violations.append(
                    f"{relative}: imports {specifier!r} ({target}); capabilities use "
                    "@shell/*, the shell reaches capabilities only through web/lib/generated/"
                )
    return violations


def test_typescript_imports_respect_the_shell_split() -> None:
    files = _typescript_files()
    # A scan that collected nothing would pass vacuously; the tree's most
    # central shell entry must be in it.
    assert (ROOT / "web" / "main.tsx") in files
    violations: list[str] = []
    for path in files:
        violations.extend(_typescript_violations_for(path, path.read_text(encoding="utf-8")))
    assert not violations, "TypeScript layering violated:\n" + "\n".join(sorted(violations))


def test_dynamic_import_aliases_and_literals_are_seen() -> None:
    tree = ast.parse(
        "from importlib import import_module as load\n"
        "load('app.capabilities.knowledge.service')\n"
        "load(name='app.capabilities.planning.service')\n"
        "import importlib\n"
        "importlib.import_module(name)\n"
        "importlib.import_module('..knowledge.service', 'app.capabilities.writing')\n"
    )
    assert [(literal, package) for _lineno, literal, package in _dynamic_import_calls(tree)] == [
        ("app.capabilities.knowledge.service", None),
        ("app.capabilities.planning.service", None),
        (None, None),
        ("..knowledge.service", "app.capabilities.writing"),
    ]
    probe = ROOT / "app" / "capabilities" / "writing" / "probe.py"
    assert (
        _resolve_dynamic(probe, "..knowledge.service", "app.capabilities.writing")
        == "app.capabilities.knowledge.service"
    )
    assert (
        _resolve_dynamic(probe, "..knowledge.service", None) == "app.capabilities.knowledge.service"
    )


def test_typescript_violations_ignore_comments_and_see_globs() -> None:
    writing = ROOT / "app" / "capabilities" / "writing" / "web" / "probe.ts"
    commented = (
        '// import { x } from "../../knowledge/web/knowledgeQuery";\n'
        '/* import { y } from "../../knowledge/web/knowledgeQuery"; */\n'
        "export const z = 1;\n"
    )
    assert _typescript_violations_for(writing, commented) == []
    globbed = 'export const mods = import.meta.glob("../../knowledge/web/*.ts");\n'
    assert _typescript_violations_for(writing, globbed)
    shell = ROOT / "web" / "lib" / "probe.ts"
    shell_glob = 'export const mods = import.meta.glob("../../app/capabilities/*/web/*.ts");\n'
    assert _typescript_violations_for(shell, shell_glob)
    clean = 'import { client } from "@shell/lib/api/client";\nexport const c = client;\n'
    assert _typescript_violations_for(writing, clean) == []
    # A regex literal holding `/*` must not swallow the import after it.
    regex_case = 'const re = /[/*]/;\nimport { x } from "../../knowledge/web/knowledgeQuery";\n'
    assert _typescript_violations_for(writing, regex_case)
    # Glob arrays and leading-wildcard globs classify by the files selected.
    array_glob = 'import.meta.glob(["./*.ts", "../../knowledge/web/*.ts"]);\n'
    assert _typescript_violations_for(writing, array_glob)
    deep_glob = 'import.meta.glob("../../**/knowledgeQuery.ts");\n'
    assert _typescript_violations_for(shell, deep_glob)
