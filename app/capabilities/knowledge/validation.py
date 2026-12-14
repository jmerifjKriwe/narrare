"""Knowledge entity/relation validation, split out of the service module:
the label cleaning and name/type checks the entity and relation writes
share, kept in one leaf module both mixins import.
"""

from collections.abc import Sequence  # noqa: TC003

from app.capabilities.knowledge.errors import InvalidEntityUpdateError, InvalidRelationError
from app.capabilities.knowledge.jobs import MAX_NAME_LENGTH
from app.kernel.contracts.models import ENTITY_TYPES

MAX_LABEL_LENGTH = 200
"""The width an alias or tag may carry, the name column's own limit."""


def clean_labels(values: list[str] | None, what: str) -> list[str]:
    """Aliases or tags as the contract stores them: stripped, each nonblank
    and at most MAX_LABEL_LENGTH, deduped case-insensitively (first spelling
    wins). No count limit — a writer's novel, not a form."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        label = value.strip()
        if not label:
            raise InvalidEntityUpdateError(f"an entity's {what} cannot be blank", field=what)
        if len(label) > MAX_LABEL_LENGTH:
            raise InvalidEntityUpdateError(
                f"an entity's {what} is over the {MAX_LABEL_LENGTH} character limit", field=what
            )
        folded = label.casefold()
        if folded not in seen:
            seen.add(folded)
            cleaned.append(label)
    return cleaned


def validate_entity_name(name: str | None) -> str:
    """The name the contract stores: nonblank after stripping, at most the
    column's width. The one check both the birth and the correction read."""
    if not name or not name.strip():
        raise InvalidEntityUpdateError("an entity needs a name", field="name")
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidEntityUpdateError(
            f"an entity's name is over the {MAX_NAME_LENGTH} character limit", field="name"
        )
    return name


def validate_entity_type(type_: str | None) -> str:
    """The type the contract stores: one of the extraction vocabulary's."""
    if type_ is None or type_ not in ENTITY_TYPES:
        raise InvalidEntityUpdateError(
            f"an entity's type is not one of {'|'.join(ENTITY_TYPES)}", field="type"
        )
    return type_


def union_labels(
    base: list[str], additions: Sequence[str], *, taken: Sequence[str] = ()
) -> list[str]:
    """Base labels then the additions not already there, case-insensitively —
    the merge's union, order-stable: the survivor's words keep their order.
    ``taken`` seeds the set with words owned elsewhere, so an addition that
    spells one is dropped: the survivor's own name is not its alias."""
    seen = {label.casefold() for label in base}
    seen.update(label.casefold() for label in taken)
    union = list(base)
    for label in additions:
        folded = label.casefold()
        if folded not in seen:
            seen.add(folded)
            union.append(label)
    return union


def validate_relation_type(relation_type: str | None) -> str:
    """The relation_type the contract stores: nonblank, at most 80 characters,
    stripped — the stored form is the edge's identity, so a padded twin must
    not dodge the duplicate check by its whitespace."""
    if relation_type is None or not relation_type.strip():
        raise InvalidRelationError("a relation needs a type")
    if len(relation_type) > 80:
        raise InvalidRelationError("a relation's type is over the 80 character limit")
    return relation_type.strip()
