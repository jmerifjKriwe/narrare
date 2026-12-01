"""The image's runtime Python follows the ``.python-version`` pin.

The runner's Python comes from ``.python-version``; the release bundle's comes
from the ``python:`` base image in the ``Dockerfile``. The two move together or
they disagree, so this test reads both and requires every ``FROM python:``
line to carry the pinned major.minor — including a second Python stage added
later.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_VERSION = ROOT / ".python-version"
DOCKERFILE = ROOT / "Dockerfile"

# Every Python stage, flags included: `FROM --platform=… python:3.14-slim` is a
# normal Dockerfile shape, a later stage may use it, and Dockerfile keywords are
# case-insensitive (`from` is the same instruction).
PYTHON_STAGE = re.compile(r"^FROM\s+(?:--\S+\s+)*python:(\S+)", re.MULTILINE | re.IGNORECASE)


def _minor(version: str) -> str:
    parts = version.split(".")
    return ".".join(parts[:2])


def _stage_minors(dockerfile_text: str) -> list[str]:
    minors: list[str] = []
    for image in PYTHON_STAGE.findall(dockerfile_text):
        tag = image.split("@", 1)[0]
        version = tag.split("-", 1)[0]
        minors.append(_minor(version))
    return minors


def assert_python_pin(dockerfile_text: str, pin: str) -> None:
    """Raise ``AssertionError`` if any ``FROM python:`` stage disagrees with
    ``pin`` on major.minor. A missing stage is also a failure."""
    pinned = _minor(pin)
    stages = PYTHON_STAGE.findall(dockerfile_text)
    if not stages:
        raise AssertionError(f"Dockerfile carries no FROM python: stage (pin {pin})")
    for image in stages:
        tag = image.split("@", 1)[0]
        version = tag.split("-", 1)[0]
        if _minor(version) != pinned:
            raise AssertionError(
                f"Dockerfile builds on python:{tag}, but .python-version pins "
                f"{pin}: this stage's Python minor must match."
            )


class PythonPinTests(unittest.TestCase):
    def test_every_dockerfile_python_stage_uses_the_python_version_minor(self):
        pin = PYTHON_VERSION.read_text(encoding="utf-8").strip()
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        # assert_python_pin raises on any mismatch; reaching the end means green.
        assert_python_pin(dockerfile, pin)

    def test_a_minor_mismatch_fails(self):
        with self.assertRaises(AssertionError):
            assert_python_pin("FROM python:3.15-slim AS runtime\n", "3.14")

    def test_a_patch_level_minor_still_passes(self):
        # 3.14.2 stays within the pinned 3.14 minor.
        assert_python_pin("FROM python:3.14.2-slim AS runtime\n", "3.14")

    def test_a_matching_minor_passes(self):
        assert_python_pin("FROM python:3.14-slim AS runtime\n", "3.14")

    def test_stage_minors_extracts_the_minor(self):
        self.assertEqual(
            _stage_minors("FROM python:3.15-slim AS runtime\n"),
            ["3.15"],
        )

    def test_a_flagged_python_stage_is_seen(self):
        """A stage written with `FROM` flags is still a Python stage."""
        stage = "FROM --platform=linux/amd64 python:3.14-slim@sha256:abc AS deps\n"
        self.assertEqual(PYTHON_STAGE.findall(stage), ["3.14-slim@sha256:abc"])

    def test_a_multi_flag_python_stage_is_seen(self):
        """More than one flag does not hide the image either."""
        stage = "FROM --platform=linux/amd64 --network=host python:3.14-slim AS runtime\n"
        self.assertEqual(PYTHON_STAGE.findall(stage), ["3.14-slim"])

    def test_a_lowercase_from_python_stage_is_seen(self):
        """Dockerfile keywords are case-insensitive; `from` is a Python stage too."""
        stage = "from --platform=linux/amd64 python:3.14-slim AS runtime\n"
        self.assertEqual(PYTHON_STAGE.findall(stage), ["3.14-slim"])


if __name__ == "__main__":
    unittest.main()
