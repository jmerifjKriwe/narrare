"""The image's web stage builds on the Node major ``.nvmrc`` pins.

The runner's Node version comes from ``.nvmrc``; the release bundle's comes from
the ``node:`` base image in the ``Dockerfile``. The two move together or they
disagree, so this test reads both and requires every ``FROM node:`` line to
carry the pinned major — including a second Node stage added later.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NVM_RC = ROOT / ".nvmrc"
DOCKERFILE = ROOT / "Dockerfile"

# Every Node stage, flags included: `FROM --platform=… node:24-slim` is a
# normal Dockerfile shape, a later stage may use it, and Dockerfile keywords are
# case-insensitive (`from` is the same instruction).
NODE_STAGE = re.compile(r"^FROM\s+(?:--\S+\s+)*node:(\S+)", re.MULTILINE | re.IGNORECASE)


class NodePinTests(unittest.TestCase):
    def test_every_dockerfile_node_stage_uses_the_nvmrc_major(self):
        pin = NVM_RC.read_text(encoding="utf-8").strip()
        pinned_major = pin.split(".", 1)[0]
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        stages = NODE_STAGE.findall(dockerfile)
        self.assertTrue(stages, f"{DOCKERFILE.name} carries no FROM node: stage")
        for image in stages:
            tag = image.split("@", 1)[0]
            major = tag.split("-", 1)[0]
            self.assertEqual(
                major,
                pinned_major,
                f"{DOCKERFILE.name} builds on node:{tag}, but {NVM_RC.name} pins "
                f"major {pinned_major}: this stage's Node major must be the major "
                f"{NVM_RC.name} names. A Dependabot pull request that crosses the "
                "major stays red until the pin moves with it.",
            )

    def test_a_flagged_node_stage_is_seen(self):
        """A stage written with `FROM` flags is still a Node stage."""
        stage = "FROM --platform=linux/amd64 node:24-slim@sha256:abc AS web\n"
        self.assertEqual(NODE_STAGE.findall(stage), ["24-slim@sha256:abc"])

    def test_a_multi_flag_node_stage_is_seen(self):
        """More than one flag does not hide the image either."""
        stage = "FROM --platform=linux/amd64 --network=host node:24-slim AS web\n"
        self.assertEqual(NODE_STAGE.findall(stage), ["24-slim"])

    def test_a_lowercase_from_node_stage_is_seen(self):
        """Dockerfile keywords are case-insensitive; `from` is a Node stage too."""
        stage = "from --platform=linux/amd64 node:24-slim AS web\n"
        self.assertEqual(NODE_STAGE.findall(stage), ["24-slim"])


if __name__ == "__main__":
    unittest.main()
