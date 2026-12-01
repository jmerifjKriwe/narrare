"""The SQLSTATEs capability backstops read off the driver's original error.

The insert and update guards tell a race's duplicate verdict from the
absence a foreign key reports; one capability must not import another's
constants to do it, so the codes live here, beside the database boundary
they belong to.
"""

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"
