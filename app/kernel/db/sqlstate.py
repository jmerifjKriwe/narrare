"""The SQLSTATEs capability backstops read off the driver's original error.

The insert and update guards tell a race's duplicate verdict from the
absence a foreign key reports; one capability must not import another's
constants to do it, so the codes live here, beside the database boundary
they belong to.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.exc import IntegrityError

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"


def foreign_key_constraint(error: IntegrityError) -> str | None:
    """Return the violated FK's name, if the driver reported one."""
    if getattr(error.orig, "sqlstate", None) != FOREIGN_KEY_VIOLATION:
        return None
    # SQLAlchemy's asyncpg adapter leaves the diagnostics on the original cause.
    for candidate in (error.orig, getattr(error.orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str):
            return name
    return None
