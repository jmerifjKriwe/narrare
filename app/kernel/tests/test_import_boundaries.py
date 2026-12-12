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
(``app/kernel/db/migrate.py`` model registration, ``app/kernel/prompts/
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
    "app/kernel/db/migrate.py": 1,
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
        count = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "import_module")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
            )
        )
        if count:
            found[str(path.relative_to(ROOT))] = count
    assert found == ADMITTED_KERNEL_DYNAMIC_IMPORTS, (
        "kernel dynamic-loading sites changed; the admitted set is shrink-only — "
        f"admitted {ADMITTED_KERNEL_DYNAMIC_IMPORTS}, found {found}"
    )


_TS_SPECIFIER = re.compile(
    r"""\bimport\s*\(\s*["'`]([^"'`]+)["'`]\s*\)"""
    r"""|\brequire\s*\(\s*["'`]([^"'`]+)["'`]\s*\)"""
    r"""|\b(?:from|import)\s+(?:type\s+)?["'`]([^"'`]+)["'`]"""
)


def _typescript_files() -> list[Path]:
    files: list[Path] = []
    for base in (ROOT / "web", ROOT / "app" / "capabilities"):
        for path in sorted(base.rglob("*")):
            if path.suffix not in {".ts", ".tsx"} or path.name.endswith(".d.ts"):
                continue
            if (
                ".test." in path.name
                or ".spec." in path.name
                or "node_modules" in path.parts
                or "test" in path.parts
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


def test_typescript_imports_respect_the_shell_split() -> None:
    violations: list[str] = []
    for path in _typescript_files():
        relative = path.relative_to(ROOT)
        source = _area(relative.parts)
        in_generated = relative.parts[:3] == ("web", "lib", "generated")
        for match in _TS_SPECIFIER.finditer(path.read_text(encoding="utf-8")):
            specifier = next(group for group in match.groups() if group is not None)
            target_path = _resolve_specifier(path, specifier)
            if target_path is None:
                continue
            try:
                target_relative = target_path.relative_to(ROOT)
            except ValueError:
                continue
            target = _area(target_relative.parts)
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
    assert not violations, "TypeScript layering violated:\n" + "\n".join(sorted(violations))
