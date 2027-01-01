"""The refusal exception for destructive test-database helpers.

A module of its own because the class must survive a module reload of the
guard: every destructive helper raises this one class, and cleanup handlers —
including ones imported before a configuration reload — catch exactly it.
"""


class DestructiveTestDatabaseRefused(RuntimeError):  # noqa: N818  the name is the task interface
    """A destructive test helper refused a target it does not own."""
