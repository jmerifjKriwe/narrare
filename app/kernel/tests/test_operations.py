"""The operation contract: stable IDs, effects and linked identities.

The contract is metadata only; it must not reach configuration or model
resolution code (the catalog carries no credentials).
"""

import ast
from pathlib import Path

import pytest

from app.kernel.operations import Effect, Operation, RetiredOperation

ROOT = Path(__file__).parents[3]


def _operation(**overrides: object) -> Operation:
    fields: dict[str, object] = {
        "id": "demo.action",
        "binding": "demo_action_api_demo_post",
        "effects": (Effect.READ,),
    }
    fields.update(overrides)
    return Operation(**fields)  # type: ignore[arg-type]


def _retired(**overrides: object) -> RetiredOperation:
    fields: dict[str, object] = {
        "id": "demo.old",
        "replaced_by": "demo.new",
        "reason": "renamed",
    }
    fields.update(overrides)
    return RetiredOperation(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "operation_id",
    [
        "knowledge..check-consistency",
        "knowledge.check_consistency",
        "knowledge.check-consistency.extra",
        "Knowledge.check-consistency",
    ],
)
def test_an_id_with_a_wrong_separator_is_refused(operation_id: str) -> None:
    with pytest.raises(ValueError):
        _operation(id=operation_id)


def test_a_valid_two_segment_id_is_accepted() -> None:
    assert _operation(id="knowledge.check-consistency").id == "knowledge.check-consistency"


def test_a_task_or_prompt_key_outside_the_grammar_is_refused() -> None:
    with pytest.raises(ValueError):
        _operation(task="bad_task", check_target="novel_id")
    with pytest.raises(ValueError):
        _operation(task="demo.task", check_target="novel_id", prompts=("demo..prompt",))
    with pytest.raises(ValueError):
        _operation(task="demo.task", check_target="Novel_id")


def test_a_check_target_grammar_accepts_a_path_parameter_name() -> None:
    operation = _operation(task="demo.task", check_target="novel_id")
    assert operation.check_target == "novel_id"


def test_effects_must_be_sorted_unique_and_nonempty() -> None:
    with pytest.raises(ValueError):
        _operation(effects=())
    with pytest.raises(ValueError):
        _operation(effects=(Effect.READ, Effect.READ))
    with pytest.raises(ValueError):
        _operation(effects=(Effect.WRITE, Effect.READ))
    operation = _operation(effects=(Effect.READ, Effect.SPEND, Effect.TRANSMIT))
    assert operation.effects == (Effect.READ, Effect.SPEND, Effect.TRANSMIT)


def test_a_version_below_one_is_refused() -> None:
    with pytest.raises(ValueError):
        _operation(version=0)
    with pytest.raises(ValueError):
        _operation(version=-1)


def test_a_check_target_requires_a_task_and_the_reverse() -> None:
    with pytest.raises(ValueError):
        _operation(task="demo.task")
    with pytest.raises(ValueError):
        _operation(check_target="novel_id")
    operation = _operation(task="demo.task", check_target="novel_id")
    assert operation.task == "demo.task"
    assert operation.check_target == "novel_id"


def test_a_binding_must_be_nonempty_text() -> None:
    with pytest.raises(ValueError):
        _operation(binding="")
    with pytest.raises(ValueError):
        _operation(binding="   ")
    with pytest.raises(ValueError):
        _operation(binding=123)


def test_a_retired_id_may_not_equal_its_replacement() -> None:
    with pytest.raises(ValueError):
        RetiredOperation(id="demo.old", replaced_by="demo.old", reason="renamed")
    retired = RetiredOperation(id="demo.old", replaced_by="demo.new", reason="renamed")
    assert (retired.id, retired.replaced_by) == ("demo.old", "demo.new")


def test_a_retired_reason_must_be_nonempty_text() -> None:
    with pytest.raises(ValueError):
        _retired(reason="")
    with pytest.raises(ValueError):
        _retired(reason="   ")
    with pytest.raises(ValueError):
        _retired(reason=123)


def test_the_module_imports_nothing_from_configuration_or_llm() -> None:
    source = ROOT / "app" / "kernel" / "operations.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = [
        name
        for name in imported
        if name == "app" or name.startswith("app.") or "configuration" in name or "llm" in name
    ]
    assert forbidden == [], f"operations contract imports forbidden modules: {forbidden}"
