"""Standing rule 4: hand-written ``user_id`` comparisons stay inside scoped repositories.

Standing rule 4 (``docs/_shared/CONSTRAINTS.md``) requires user-owned data access
to go through ``ScopedRepository`` (``app/kernel/db/base.py``). Because local runs
use one fixed user id, a forgotten ``user_id`` filter would otherwise stay green.

This test scans production Python under ``app/`` (excluding ``tests/``, ``e2e/``,
``app/kernel/testing/``, ``conftest.py``, ``test_*.py`` and
``app/kernel/db/testsupport.py``)
with ``ast`` for ``==`` and ``!=`` comparisons (either operand order) involving a
``*.user_id`` attribute.

Allowance rule (file-level):
    A comparison is allowed without admission only in ``app/kernel/db/base.py``
    (which defines ``ScopedRepository``) or in a file that imports
    ``ScopedRepository`` from ``app.kernel.db.base`` and defines at least one
    direct or same-module transitive subclass of it. File-level allowance covers
    repository methods on joined tables and shared module-level repository helpers
    (currently ``app/capabilities/knowledge/repository.py::touch_novel``).

All remaining legacy comparisons are pinned in ``ADMITTED_COMPARISONS`` as
``(relative_posix_path, enclosing_qualname) -> count`` so entries survive line
shifts. The check enforces shrinkage in both directions: any new comparison
outside the list (or exceeding a scope's count) fails, and any entry whose count
has dropped fails until tightened or removed.
"""

import ast
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCOPED_BASE_MODULE = "app.kernel.db.base"
SCOPED_BASE_PATH = "app/kernel/db/base.py"
SCOPED_BASE_CLASS = "ScopedRepository"

# Legacy hand-written ``*.user_id`` equality comparisons outside ScopedRepository
# files: ``(relative_posix_path, enclosing_qualname) -> exact count``.
# Shrink-only: migrate a query to ScopedRepository, then decrement or delete here.
ADMITTED_COMPARISONS: dict[tuple[str, str], int] = {
    ("app/capabilities/knowledge/evidence.py", "_recheck_scene_spans"): 2,
    ("app/capabilities/knowledge/evidence.py", "live_scene_ids"): 2,
    ("app/capabilities/knowledge/evidence.py", "materialise_scenes"): 1,
    ("app/capabilities/knowledge/evidence.py", "run_for_job"): 1,
    ("app/capabilities/knowledge/evidence.py", "spans_with_sources"): 2,
    ("app/capabilities/knowledge/consistency.py", "check_consistency"): 3,
    ("app/capabilities/knowledge/extraction.py", "extract_entities"): 1,
    ("app/capabilities/knowledge/prose.py", "prose_by_chapter"): 1,
    ("app/capabilities/knowledge/reembed.py", "_generation_name"): 1,
    ("app/capabilities/knowledge/reembed.py", "reembed_documents"): 1,
    ("app/capabilities/knowledge/prompts.py", "_assemble_consistency"): 1,
    ("app/capabilities/knowledge/prompts.py", "_latest_chapter"): 1,
    ("app/capabilities/knowledge/prompts.py", "_latest_novel"): 1,
    ("app/capabilities/knowledge/base.py", "KnowledgeServiceBase._own_novel"): 1,
    ("app/capabilities/knowledge/enqueues.py", "EnqueueMixin.enqueue_extraction"): 1,
    ("app/capabilities/prompts/service.py", "PromptService._require_novel"): 1,
    ("app/capabilities/settings/embedding_base.py", "EmbeddingServiceBase._owned"): 1,
    ("app/capabilities/settings/profiles.py", "EmbeddingProfileMixin.list"): 2,
    ("app/capabilities/settings/models_crud.py", "ModelCrudMixin._last_failure"): 1,
    ("app/capabilities/settings/service.py", "SettingsService._owned_novel"): 1,
    ("app/capabilities/writing/continuation_routes.py", "continue_scene"): 1,
    ("app/capabilities/writing/chapters.py", "ChapterMixin.delete_chapter"): 1,
    ("app/capabilities/writing/continuation.py", "ContinuationMixin.latest_scene"): 2,
    ("app/capabilities/writing/novels.py", "NovelShelfMixin.delete_novel"): 1,
    ("app/capabilities/writing/scenes.py", "SceneMixin.delete_scene"): 1,
    ("app/kernel/contracts/positions.py", "lock_novel"): 1,
    ("app/kernel/contracts/positions.py", "next_chapter_position"): 1,
    ("app/kernel/contracts/positions.py", "next_scene_position"): 1,
    ("app/kernel/embeddings/__init__.py", "resolve_embedding_provider"): 1,
    ("app/kernel/embeddings/provision.py", "activate"): 2,
    ("app/kernel/embeddings/provision.py", "active_generation"): 1,
    ("app/kernel/embeddings/provision.py", "embedded_documents"): 1,
    ("app/kernel/embeddings/provision.py", "profile_for_hash"): 1,
    ("app/kernel/embeddings/state.py", "embedding_state"): 3,
    ("app/kernel/jobs/models.py", "active_job"): 1,
    ("app/kernel/jobs/router.py", "get_job"): 1,
}


@dataclass(frozen=True)
class ComparisonFinding:
    path: str
    qualname: str
    lineno: int
    expression: str

    @property
    def scope_key(self) -> tuple[str, str]:
        return (self.path, self.qualname)


def _is_test_module(rel_path: Path) -> bool:
    parts = rel_path.parts
    if "tests" in parts or "e2e" in parts or parts[:3] == ("app", "kernel", "testing"):
        return True
    if rel_path.name == "conftest.py" or rel_path.name.startswith("test_"):
        return True
    return rel_path.as_posix() == "app/kernel/db/testsupport.py"


def _resolve_import_from(rel_posix: str, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module
    pkg = list(Path(rel_posix).with_suffix("").parts[:-1])
    drop = node.level - 1
    if drop > len(pkg):
        return None
    anchor = pkg[: len(pkg) - drop]
    return ".".join([*anchor, node.module] if node.module else anchor)


def _scoped_repository_refs(tree: ast.AST, rel_posix: str) -> tuple[set[str], set[str]]:
    direct_names: set[str] = set()
    module_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            resolved = _resolve_import_from(rel_posix, node)
            if resolved == SCOPED_BASE_MODULE:
                direct_names.update(
                    a.asname or a.name for a in node.names if a.name == SCOPED_BASE_CLASS
                )
            elif resolved == "app.kernel.db":
                module_aliases.update(a.asname or a.name for a in node.names if a.name == "base")
        elif isinstance(node, ast.Import):
            module_aliases.update(
                a.asname or a.name for a in node.names if a.name == SCOPED_BASE_MODULE
            )
    return direct_names, module_aliases


def _dotted_expr(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_expr(node.value)
        return f"{prefix}.{node.attr}" if prefix is not None else None
    return None


def _base_matches(base: ast.expr, allowed_names: set[str], module_aliases: set[str]) -> bool:
    target = base.value if isinstance(base, ast.Subscript) else base
    if isinstance(target, ast.Name):
        return target.id in allowed_names
    dotted = _dotted_expr(target)
    if dotted is None or "." not in dotted:
        return False
    module_part, attr = dotted.rsplit(".", 1)
    return attr == SCOPED_BASE_CLASS and module_part in module_aliases


def is_allowed_scoped_repository_file(tree: ast.AST, rel_posix: str) -> bool:
    """True for ``app/kernel/db/base.py`` or a file defining a ``ScopedRepository`` subclass."""
    if rel_posix == SCOPED_BASE_PATH:
        return True
    direct_names, module_aliases = _scoped_repository_refs(tree, rel_posix)
    if not direct_names and not module_aliases:
        return False
    classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    subclasses: set[str] = set()
    changed = True
    while changed:
        changed = False
        allowed = direct_names | subclasses
        for cls in classes:
            if cls.name not in subclasses and any(
                _base_matches(base, allowed, module_aliases) for base in cls.bases
            ):
                subclasses.add(cls.name)
                changed = True
    return bool(subclasses)


def _is_user_id_attribute(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "user_id"


class _UserIdComparisonVisitor(ast.NodeVisitor):
    def __init__(self, rel_posix: str) -> None:
        self._rel_posix = rel_posix
        self._scope: list[str] = []
        self.findings: list[ComparisonFinding] = []

    def _visit_scoped(self, name: str, node: ast.AST) -> None:
        self._scope.append(name)
        self.generic_visit(node)
        self._scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_scoped(node.name, node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_scoped(node.name, node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_scoped(node.name, node)

    def visit_Compare(self, node: ast.Compare) -> None:
        operands = [node.left, *node.comparators]
        for left, op, right in zip(operands[:-1], node.ops, operands[1:], strict=True):
            if isinstance(op, ast.Eq | ast.NotEq) and (
                _is_user_id_attribute(left) or _is_user_id_attribute(right)
            ):
                self.findings.append(
                    ComparisonFinding(
                        path=self._rel_posix,
                        qualname=".".join(self._scope) or "<module>",
                        lineno=node.lineno,
                        expression=ast.unparse(node),
                    )
                )
        self.generic_visit(node)


def scan_source(source: str, rel_posix: str) -> tuple[bool, list[ComparisonFinding]]:
    tree = ast.parse(source, filename=rel_posix)
    visitor = _UserIdComparisonVisitor(rel_posix)
    visitor.visit(tree)
    return is_allowed_scoped_repository_file(tree, rel_posix), visitor.findings


def evaluate_admit_list(
    findings: list[ComparisonFinding],
    admitted: dict[tuple[str, str], int],
) -> tuple[list[str], list[str]]:
    by_scope: dict[tuple[str, str], list[ComparisonFinding]] = {}
    for finding in findings:
        by_scope.setdefault(finding.scope_key, []).append(finding)
    actual_counts = Counter(finding.scope_key for finding in findings)
    unexpected: list[str] = []
    stale: list[str] = []
    for key in sorted(actual_counts):
        actual, expected = actual_counts[key], admitted.get(key, 0)
        if actual > expected:
            locs = ", ".join(f"L{item.lineno} ({item.expression})" for item in by_scope[key])
            unexpected.append(f"{key[0]}::{key[1]} — found {actual}, admitted {expected}: {locs}")
    for key in sorted(admitted):
        expected, actual = admitted[key], actual_counts.get(key, 0)
        if expected <= 0 or actual < expected:
            stale.append(
                f"{key[0]}::{key[1]} — admitted {expected}, found {actual} "
                "(remove or lower the ADMITTED_COMPARISONS entry)"
            )
    return unexpected, stale


def _scan_production_app(root: Path = ROOT) -> list[ComparisonFinding]:
    findings: list[ComparisonFinding] = []
    for file_path in sorted((root / "app").rglob("*.py")):
        rel_path = file_path.relative_to(root)
        if _is_test_module(rel_path):
            continue
        rel_posix = rel_path.as_posix()
        allowed, file_findings = scan_source(file_path.read_text(encoding="utf-8"), rel_posix)
        if not allowed:
            findings.extend(file_findings)
    return findings


def test_detector_finds_both_operand_orders_and_ignores_prose_and_identity() -> None:
    """AST scan catches ``==``/``!=`` in either operand order and ignores prose and ``is``."""
    source = '''
"""Docstring mentioning Model.user_id == user_id is not a comparison."""

class Service:
    def check(self, user_id):
        # Comment: Model.user_id == user_id
        return (
            Model.user_id == user_id,
            user_id == Other.user_id,
            Model.user_id != user_id,
            user_id != Other.user_id,
            expected == Chain.user_id == user_id,
            Model.user_id is None,
        )
'''
    allowed, findings = scan_source(source, "app/capabilities/demo/service.py")
    assert allowed is False
    assert [(f.qualname, f.expression) for f in findings] == [
        ("Service.check", "Model.user_id == user_id"),
        ("Service.check", "user_id == Other.user_id"),
        ("Service.check", "Model.user_id != user_id"),
        ("Service.check", "user_id != Other.user_id"),
        ("Service.check", "expected == Chain.user_id == user_id"),
        ("Service.check", "expected == Chain.user_id == user_id"),
    ]


def test_detector_allows_only_real_scoped_repository_subclasses_and_base() -> None:
    """Only ``base.py`` and files subclassing the imported ``ScopedRepository`` pass."""
    subclassed = (
        "from app.kernel.db.base import ScopedRepository as SR\n"
        "class BaseRepo(SR[Model]): pass\n"
        "class ChildRepo(BaseRepo):\n"
        "    def f(self): return Model.user_id == self.user_id\n"
    )
    allowed, findings = scan_source(subclassed, "app/capabilities/demo/repository.py")
    assert allowed is True
    assert len(findings) == 1

    unimported = (
        "class ScopedRepository: pass\n"
        "class FakeRepo(ScopedRepository):\n"
        "    def f(self): return Model.user_id == self.user_id\n"
    )
    allowed_fake, findings_fake = scan_source(unimported, "app/capabilities/demo/fake.py")
    assert allowed_fake is False
    assert len(findings_fake) == 1

    base_only = (
        "class ScopedRepository:\n    def owned(self): return self.model.user_id == self.user_id\n"
    )
    assert scan_source(base_only, SCOPED_BASE_PATH)[0] is True


def test_admit_list_fails_on_unexpected_findings_and_stale_entries() -> None:
    """The shrinking-list evaluator flags both new findings and removed ones."""
    findings = [
        ComparisonFinding("app/a.py", "fn_ok", 10, "M.user_id == u"),
        ComparisonFinding("app/a.py", "fn_grew", 20, "M.user_id == u"),
        ComparisonFinding("app/a.py", "fn_grew", 21, "N.user_id == u"),
        ComparisonFinding("app/b.py", "fn_new", 5, "u == M.user_id"),
    ]
    admitted = {("app/a.py", "fn_ok"): 1, ("app/a.py", "fn_grew"): 1, ("app/c.py", "fn_removed"): 1}
    unexpected, stale = evaluate_admit_list(findings, admitted)
    assert len(unexpected) == 2
    assert any("app/a.py::fn_grew" in msg for msg in unexpected)
    assert any("app/b.py::fn_new" in msg for msg in unexpected)
    assert len(stale) == 1
    assert "app/c.py::fn_removed" in stale[0]


def test_handwritten_user_id_comparisons_match_shrinking_admit_list() -> None:
    """Rule 4: no new hand-written ``user_id`` comparisons outside scoped repositories,
    and no stale admit-list entries left behind after migration."""
    assert (ROOT / SCOPED_BASE_PATH).is_file(), "ROOT path resolution drifted"
    findings = _scan_production_app(ROOT)
    unexpected, stale = evaluate_admit_list(findings, ADMITTED_COMPARISONS)
    problems: list[str] = []
    if unexpected:
        problems.append(
            "Unexpected hand-written user_id comparison(s) outside a ScopedRepository file "
            "(move the query into a ScopedRepository subclass):\n  - " + "\n  - ".join(unexpected)
        )
    if stale:
        problems.append(
            "Stale ADMITTED_COMPARISONS entry/entries (shrink the admit list):\n  - "
            + "\n  - ".join(stale)
        )
    assert not problems, "\n\n".join(problems)
