"""Operation declarations, validation, generated views and the inventory comparison."""

import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from app.kernel.operations import Effect, Operation, RetiredOperation
from scripts import generate_capabilities as generate_capabilities

ROOT = Path(__file__).parents[2]

TASKS = ("demo.task", "other.task")
PROMPT_TASKS = {"demo.prompt": "demo.task", "other.prompt": "other.task"}
HELP_IDS = ("demo.help", "other.help")
CATALOG_KEYS = {
    "en": {
        "demo.action.title",
        "demo.action.purpose",
        "demo.other.title",
        "demo.other.purpose",
    },
    "de": {
        "demo.action.title",
        "demo.action.purpose",
        "demo.other.title",
        "demo.other.purpose",
    },
}


def _operation(**overrides: Any) -> Operation:
    fields: dict[str, Any] = {
        "id": "demo.action",
        "binding": "demo_action_api_demo_post",
        "effects": (Effect.READ,),
        "help": "demo.help",
    }
    fields.update(overrides)
    return Operation(**fields)


def _declared(
    operations: tuple[Operation, ...] = (),
    retired: tuple[RetiredOperation, ...] = (),
    *,
    owner: str = "demo",
) -> dict[str, Any]:
    return {
        owner: generate_capabilities.OperationsModule(
            operations=operations if operations else (_operation(),),
            retired=retired,
        )
    }


def _errors(declared: dict[str, Any], **overrides: Any) -> list[str]:
    arguments: dict[str, Any] = {
        "tasks": TASKS,
        "prompt_tasks": PROMPT_TASKS,
        "help_ids": HELP_IDS,
        "catalog_keys": CATALOG_KEYS,
    }
    arguments.update(overrides)
    return generate_capabilities.validate_operations(declared, **arguments)


def _physical_operation(**overrides: Any) -> Operation:
    """An Operation row that bypasses the contract's frozen constructor.

    The generator still validates a duck-typed declaration loaded from a
    repository; this builds the invalid shape a stray module could supply.
    """
    fields: dict[str, Any] = {
        "id": "demo.action",
        "binding": "demo_action_api_demo_post",
        "effects": (Effect.READ,),
        "version": 1,
        "task": None,
        "prompts": (),
        "check_target": None,
        "help": "demo.help",
        "limits": False,
    }
    fields.update(overrides)
    operation = object.__new__(Operation)
    for name, value in fields.items():
        object.__setattr__(operation, name, value)
    return operation


def _write_operations_module(root: Path, source: str, *, capability: str = "demo") -> Path:
    folder = root / "app" / "capabilities" / capability
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "capability.yaml").write_text(f"id: {capability}\nneeds: []\n", encoding="utf-8")
    path = folder / "operations.py"
    path.write_text(source, encoding="utf-8")
    return path


def _facts(owner: str = "demo") -> tuple[Any, ...]:
    return (
        generate_capabilities.Facts(
            id=owner,
            title=None,
            path=None,
            needs=(),
            nav=False,
        ),
    )


def _generator_repository(tmp_path: Path, *, help_id: str = "demo.help") -> Path:
    """A complete miniature repository the real generator entry can run in."""
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    central = {key: key for key in generate_capabilities.REQUIRED_DOC_KEYS}
    (i18n / "en.json").write_text(
        json.dumps(dict(sorted(central.items()))) + "\n", encoding="utf-8"
    )
    registry = i18n / "registry" / "locales.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"locales": ["en"]}) + "\n", encoding="utf-8")
    folder = tmp_path / "app" / "capabilities" / "demo"
    (folder / "web" / "help" / "en").mkdir(parents=True)
    (folder / "web" / "i18n").mkdir(parents=True)
    (folder / "capability.yaml").write_text(
        "id: demo\ntitle: demo.heading\npath: /demo\nneeds: []\nnav: false\n",
        encoding="utf-8",
    )
    catalog = {
        "demo.heading": "Demo",
        "demo.action.title": "Action",
        "demo.action.purpose": "Purpose",
    }
    (folder / "web" / "i18n" / "en.json").write_text(
        json.dumps(dict(sorted(catalog.items()))) + "\n", encoding="utf-8"
    )
    (folder / "web" / "help" / "en" / "help.md").write_text(
        "---\ntopic: help\ntitle: Demo help\nsurfaces: [demo]\n---\n\n# Demo help\n\nBody.\n",
        encoding="utf-8",
    )
    (folder / "operations.py").write_text(
        "from app.kernel.operations import Effect, Operation\n"
        "OPERATIONS = (\n"
        "    Operation(\n"
        "        id='demo.action',\n"
        "        binding='demo_action_api_demo_post',\n"
        "        effects=(Effect.READ,),\n"
        f"        help={help_id!r},\n"
        "    ),\n"
        ")\n",
        encoding="utf-8",
    )
    return tmp_path


def test_committed_views_match_the_declarations() -> None:
    known = generate_capabilities.locales(ROOT)
    loaded = generate_capabilities.catalogs(ROOT, known)
    loaded_facts = generate_capabilities.facts(ROOT, known, loaded)
    declared = generate_capabilities.load_operations(ROOT, loaded_facts)
    assert (ROOT / "app" / "generated" / "operations.py").read_text(
        encoding="utf-8"
    ) == generate_capabilities.python_operations(declared), (
        "app/generated/operations.py is stale: run `just generate` and commit the result"
    )
    assert (ROOT / "web" / "lib" / "generated" / "operations.ts").read_text(
        encoding="utf-8"
    ) == generate_capabilities.typescript_operations(declared), (
        "web/lib/generated/operations.ts is stale: run `just generate` and commit the result"
    )


def test_an_id_whose_prefix_is_not_the_owner_stops_generation() -> None:
    declared = _declared((_operation(id="other.action"),))
    errors = _errors(declared)
    assert any("other.action" in error and "demo" in error for error in errors)


def test_a_dangling_help_link_stops_generation() -> None:
    declared = _declared((_operation(help="demo.missing"),))
    errors = _errors(declared)
    assert any("demo.missing" in error for error in errors)


def test_a_task_outside_the_registry_stops_generation() -> None:
    declared = _declared((_operation(task="unknown.task", check_target="novel_id"),))
    errors = _errors(declared)
    assert any("unknown.task" in error for error in errors)


def test_a_prompt_whose_task_differs_stops_generation() -> None:
    declared = _declared(
        (
            _operation(
                task="demo.task",
                prompts=("other.prompt",),
                check_target="novel_id",
            ),
        )
    )
    errors = _errors(declared)
    assert any("other.prompt" in error and "demo.task" in error for error in errors)


def test_a_check_target_without_a_task_stops_generation() -> None:
    declared = _declared((_physical_operation(check_target="novel_id"),))
    errors = _errors(declared)
    assert any("check_target" in error for error in errors)
    declared = _declared((_physical_operation(task="demo.task"),))
    errors = _errors(declared)
    assert any("task" in error for error in errors)


def test_a_missing_translation_is_named_with_key_and_locale(tmp_path: Path) -> None:
    folder = tmp_path / "app" / "capabilities" / "demo" / "web" / "i18n"
    folder.mkdir(parents=True)
    (folder / "en.json").write_text(
        json.dumps({"demo.action.title": "Title", "demo.action.purpose": "Purpose"}) + "\n",
        encoding="utf-8",
    )
    (folder / "de.json").write_text(
        json.dumps({"demo.action.title": "Titel"}) + "\n",
        encoding="utf-8",
    )
    catalog_keys = {
        locale: set(json.loads((folder / f"{locale}.json").read_text(encoding="utf-8")))
        for locale in ("en", "de")
    }
    errors = _errors(_declared(), catalog_keys=catalog_keys)
    assert any("demo.action.purpose" in error and "de" in error for error in errors), errors


def test_the_generator_entry_stops_before_writing_on_a_damaged_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _generator_repository(tmp_path, help_id="demo.missing")
    monkeypatch.chdir(root)

    def refuse_write(self: Path, data: str, encoding: str | None = None) -> int:
        raise AssertionError(f"generator wrote {self} before stopping")

    monkeypatch.setattr(Path, "write_text", refuse_write)
    with pytest.raises(SystemExit) as failure:
        generate_capabilities.main()
    assert "demo.action" in str(failure.value)
    assert "demo.missing" in str(failure.value)
    assert not (root / "app" / "generated").exists()
    assert not (root / "web" / "lib" / "generated").exists()


def test_the_generator_entry_writes_views_and_prints_the_four_groups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _generator_repository(tmp_path)
    monkeypatch.chdir(root)
    generate_capabilities.main()
    output = capsys.readouterr().out
    for heading in (
        "  Described:",
        "  Not yet described:",
        "  Help topics without an operation:",
        "  Operations without a help topic:",
    ):
        assert f"\n{heading}\n" in output, output
    assert "    help:demo.help" in output
    assert "    operation:demo.action" in output
    generated = root / "app" / "generated" / "operations.py"
    assert generated.is_file()
    assert "OperationView(" in generated.read_text(encoding="utf-8")
    assert (root / "web" / "lib" / "generated" / "operations.ts").is_file()


def test_two_owners_of_one_id_stop_generation_naming_both() -> None:
    declared = {
        "demo": generate_capabilities.OperationsModule(
            operations=(_operation(id="demo.action"),),
            retired=(),
        ),
        "other": generate_capabilities.OperationsModule(
            operations=(_operation(id="demo.action", help="other.help"),),
            retired=(),
        ),
    }
    errors = _errors(declared)
    assert any(
        "demo.action" in error and "demo" in error and "other" in error for error in errors
    ), errors


def test_an_id_declared_more_than_once_in_one_module_names_that_owner() -> None:
    for count in (2, 3):
        declared = _declared(tuple(_operation() for _ in range(count)))
        errors = _errors(declared)
        assert any(
            "demo.action" in error and "declared more than once" in error and "demo" in error
            for error in errors
        ), errors
        assert not any("['demo', 'demo']" in error for error in errors), errors


def test_a_retired_id_cannot_have_two_replacements() -> None:
    declared = _declared(
        (_operation(), _operation(id="demo.other")),
        retired=(
            RetiredOperation(id="demo.old", replaced_by="demo.action", reason="renamed"),
            RetiredOperation(id="demo.old", replaced_by="demo.other", reason="moved"),
        ),
    )
    errors = _errors(declared)
    assert any("demo.old" in error and "declared more than once" in error for error in errors), (
        errors
    )


def test_a_retired_id_cannot_be_redeclared() -> None:
    declared = _declared(
        (
            _operation(id="demo.action"),
            _operation(id="demo.replacement"),
        ),
        retired=(
            RetiredOperation(
                id="demo.action",
                replaced_by="demo.replacement",
                reason="renamed",
            ),
        ),
    )
    errors = _errors(declared)
    assert any("demo.action" in error and "retired" in error for error in errors), errors


def test_a_retired_id_with_an_unknown_replacement_stops_generation() -> None:
    declared = _declared(
        (_operation(id="demo.action"),),
        retired=(
            RetiredOperation(
                id="demo.old",
                replaced_by="demo.ghost",
                reason="renamed",
            ),
        ),
    )
    errors = _errors(declared)
    assert any("demo.ghost" in error for error in errors), errors


def test_an_operations_module_outside_the_registry_stops_the_scan(tmp_path: Path) -> None:
    source = (
        "from app.kernel.operations import Effect, Operation\n"
        "OPERATIONS = (Operation(id='stray.action', binding='x', effects=(Effect.READ,)),)\n"
    )
    path = _write_operations_module(tmp_path, source, capability="stray")
    with pytest.raises(SystemExit) as failure:
        generate_capabilities.load_operations(tmp_path, _facts("demo"))
    assert str(path) in str(failure.value)


def test_a_module_without_operations_stops_the_scan(tmp_path: Path) -> None:
    path = _write_operations_module(tmp_path, "VALUE = 1\n")
    with pytest.raises(SystemExit) as failure:
        generate_capabilities.load_operations(tmp_path, _facts())
    assert str(path) in str(failure.value)


def test_a_module_that_fails_to_import_stops_the_scan(tmp_path: Path) -> None:
    path = _write_operations_module(tmp_path, "raise RuntimeError('broken')\n")
    with pytest.raises(SystemExit) as failure:
        generate_capabilities.load_operations(tmp_path, _facts())
    assert str(path) in str(failure.value)


def test_load_operations_loads_each_declaration_owner(tmp_path: Path) -> None:
    source = (
        "from app.kernel.operations import Effect, Operation, RetiredOperation\n"
        "OPERATIONS = (\n"
        "    Operation(\n"
        "        id='demo.action', binding='demo_action_api_demo_post',\n"
        "        effects=(Effect.READ,),\n"
        "    ),\n"
        ")\n"
        "RETIRED = (\n"
        "    RetiredOperation(\n"
        "        id='demo.old', replaced_by='demo.action', reason='renamed',\n"
        "    ),\n"
        ")\n"
    )
    _write_operations_module(tmp_path, source)
    declared = generate_capabilities.load_operations(tmp_path, _facts())
    assert list(declared) == ["demo"]
    assert [operation.id for operation in declared["demo"].operations] == ["demo.action"]
    assert [retired.id for retired in declared["demo"].retired] == ["demo.old"]


def test_the_views_carry_data_only() -> None:
    declared = _declared(
        (
            _operation(id="demo.other", effects=(Effect.READ, Effect.SPEND)),
            _operation(id="demo.action"),
        )
    )
    python_view = generate_capabilities.python_operations(declared)
    typescript_view = generate_capabilities.typescript_operations(declared)
    for view in (python_view, typescript_view):
        assert "api_key" not in view
        assert "sk-" not in view

    module_name = "_test_generated_operations_view"
    module = types.ModuleType(module_name)
    sys.modules[module_name] = module
    try:
        exec(compile(python_view, "<operations view>", "exec"), module.__dict__)  # noqa: S102
    finally:
        sys.modules.pop(module_name, None)
    annotations = module.OperationView.__annotations__
    allowed = (str, int, tuple[str, ...], str | None)
    for name, annotation in annotations.items():
        assert annotation in allowed, f"{name}: {annotation!r}"
    assert set(annotations) == {
        "id",
        "owner",
        "binding",
        "effects",
        "version",
        "task",
        "check_target",
        "prompts",
        "help",
        "title_key",
        "purpose_key",
        "limits_key",
    }
    rows = module.OPERATIONS
    assert [row.id for row in rows] == ["demo.action", "demo.other"]
    assert rows[0].title_key == "demo.action.title"
    assert rows[0].purpose_key == "demo.action.purpose"
    assert rows[0].limits_key is None
    assert rows[0].task is None
    assert rows[0].check_target is None
    assert module.RETIRED == ()


def test_the_typescript_view_carries_typed_links_and_nulls() -> None:
    declared = _declared(
        (_operation(id="demo.other"), _operation(id="demo.action")),
        retired=(RetiredOperation(id="demo.old", replaced_by="demo.action", reason="renamed"),),
    )
    view = generate_capabilities.typescript_operations(declared)
    assert "export type OperationId =" in view
    assert "export interface Operation {" in view
    assert "export const operations = [" in view
    assert "export const retiredOperations = [" in view
    assert 'from "../api/schema"' in view
    assert "keyof typeof catalogs.en" in view
    assert "as const satisfies ReadonlyArray<Operation>" in view
    assert "as const satisfies ReadonlyArray<RetiredOperation>" in view
    assert 'effects: readonly ("read" | "propose" | "write" | "transmit" | "spend")[];' in view
    assert "task?: " not in view
    assert "checkTarget?: " not in view
    assert "help?: " not in view
    assert "limitsKey?: " not in view
    assert "task: null," in view
    assert "checkTarget: null," in view
    assert "limitsKey: null," in view
    assert view.index('id: "demo.action"') < view.index('id: "demo.other"')


def test_the_printed_inventory_puts_each_key_in_one_group() -> None:
    declared = {
        "demo": generate_capabilities.OperationsModule(
            operations=(
                _operation(
                    task="demo.task",
                    prompts=("demo.prompt",),
                    check_target="novel_id",
                ),
                _operation(id="demo.bare", help=None),
            ),
            retired=(),
        )
    }
    gaps = generate_capabilities.operation_gaps(
        declared,
        ("demo.task", "demo.unused"),
        {"demo.prompt": "demo.task", "demo.unmentioned": "demo.task"},
        ("demo.help", "other.help"),
    )
    groups = {
        "described": tuple(gaps.described),
        "undescribed": tuple(gaps.undescribed),
        "help_without_operation": tuple(gaps.help_without_operation),
        "operations_without_help": tuple(gaps.operations_without_help),
    }
    all_entries = [entry for entries in groups.values() for entry in entries]
    assert len(all_entries) == len(set(all_entries))
    assert set(all_entries) == {
        "task:demo.task",
        "task:demo.unused",
        "prompt:demo.prompt",
        "prompt:demo.unmentioned",
        "help:demo.help",
        "help:other.help",
        "operation:demo.action",
        "operation:demo.bare",
    }
    assert "task:demo.task" in groups["described"]
    assert "prompt:demo.prompt" in groups["described"]
    assert "help:demo.help" in groups["described"]
    assert "operation:demo.action" in groups["described"]
    assert "task:demo.unused" in groups["undescribed"]
    assert "prompt:demo.unmentioned" in groups["undescribed"]
    assert "help:other.help" in groups["help_without_operation"]
    assert "operation:demo.bare" in groups["operations_without_help"]


def test_an_unreferenced_registry_key_is_listed_not_excused() -> None:
    declared = _declared()
    gaps = generate_capabilities.operation_gaps(
        declared,
        ("demo.task", "demo.unreferenced"),
        {"demo.prompt": "demo.task", "demo.unreferenced": "demo.task"},
        HELP_IDS,
    )
    assert "task:demo.unreferenced" in gaps.undescribed
    assert "prompt:demo.unreferenced" in gaps.undescribed
    assert "task:demo.unreferenced" not in gaps.described
    assert "prompt:demo.unreferenced" not in gaps.described


def test_internal_only_exceptions_are_explicit() -> None:
    exceptions = generate_capabilities.INTERNAL_ONLY_TASKS
    assert exceptions == {}, "no internal-only task exception exists today"
    tasks = set(generate_capabilities.task_inventory())
    for key, reason in exceptions.items():
        assert reason.strip(), f"{key} needs a non-empty reason"
        assert key in tasks, f"{key} is not a registered task key"


def test_the_inventory_reads_the_live_registries() -> None:
    tasks = generate_capabilities.task_inventory()
    prompts = generate_capabilities.prompt_inventory()
    assert "settings.test" in tasks
    assert prompts["knowledge.check-consistency"] == "knowledge.check-consistency"
    assert prompts["knowledge.entity-interview"] == "chat.ask"
    spec = importlib.util.find_spec("scripts.generate_capabilities")
    assert spec is not None


def test_the_generator_the_registries_and_the_app_import_in_either_order() -> None:
    app = "import app.api.main"
    generator = "import scripts.generate_capabilities as generator"
    registry = "from app.kernel.prompts import get_registry"
    for first, last in ((app, generator), (generator, app)):
        script = "\n".join(
            (
                first,
                registry,
                "keys = get_registry().keys()",
                last,
                "assert keys and keys == get_registry().keys()",
                "assert set(keys) == set(generator.prompt_inventory())",
            )
        )
        subprocess.run(  # noqa: S603 - fixed imports, this interpreter, no shell
            [sys.executable, "-c", script], cwd=ROOT, check=True
        )
