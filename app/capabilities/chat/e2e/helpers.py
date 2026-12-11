"""Helpers for the chat E2E: the shared database name the suite runs on.

``DATABASE`` is defined here once; the fixtures import it from this module
and the tests import it from here too.
"""

from app.kernel.db import testsupport

DATABASE = testsupport.test_database()
