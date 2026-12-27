"""Pin the catalog's outstanding work against the live registries."""

from pathlib import Path

import pytest

from app.generated.operations import OPERATIONS
from app.kernel.llm.resolution import KNOWN_TASK_KEYS
from app.kernel.prompts import get_registry
from scripts import generate_capabilities as generator

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def gaps() -> generator.OperationGaps:
    locales = generator.locales(ROOT)
    facts = generator.facts(ROOT, locales, generator.catalogs(ROOT, locales))
    return generator.operation_gaps(
        generator.load_operations(ROOT, facts),
        generator.task_inventory(),
        generator.prompt_inventory(),
        tuple(
            f"{owner.capability}.{topic.slug}"
            for owner in generator.scan_help(ROOT)
            for topic in owner.topics
        ),
    )


def test_the_undescribed_inventory_is_exactly_the_recorded_one(
    gaps: generator.OperationGaps,
) -> None:
    assert set(gaps.undescribed) == {
        "task:writing.continuation",
        "task:writing.rewrite",
        "task:chat.ask",
        "task:knowledge.extract-entities",
        "task:settings.test",
        "prompt:chat.ask",
        "prompt:chat.free-chat",
        "prompt:knowledge.entity-interview",
        "prompt:knowledge.extract-entities",
        "prompt:writing.continuation",
    }


def test_internal_only_exceptions_are_empty() -> None:
    assert generator.INTERNAL_ONLY_TASKS == {}


def test_each_registered_key_sits_in_exactly_one_group(gaps: generator.OperationGaps) -> None:
    entries = (
        *gaps.described,
        *gaps.undescribed,
        *gaps.help_without_operation,
        *gaps.operations_without_help,
    )
    prompt_keys = get_registry().keys()
    expected = {
        *(f"task:{key}" for key in KNOWN_TASK_KEYS),
        *(f"prompt:{key}" for key in prompt_keys),
        *(f"operation:{operation.id}" for operation in OPERATIONS),
        *(
            f"help:{owner.name}.{source.stem}"
            for owner in (ROOT / "app" / "capabilities").iterdir()
            for source in (owner / "web" / "help" / generator.SOURCE_LOCALE).glob("*.md")
        ),
    }
    assert len(entries) == len(set(entries))
    assert set(entries) == expected
