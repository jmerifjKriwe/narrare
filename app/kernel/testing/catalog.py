"""The test catalogue's material: the pinned entries and their Hub staging.

One home for the paths the catalog legs stage and the one function that
stages them, so every suite that downloads a test entry serves the same
committed bytes. The catalogue is the shipped ``test-catalog.json`` asset —
five pinned entries (the single-file embedder, the sentence-output embedder,
the three-file embedder, the licence-gated embedder, the KV-shaped embedder)
— and each entry's
committed asset tree is copied under its repo path into a mirror directory
that ``files_vendor`` serves in the Hub shape.
"""

import shutil
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"

TEST_CATALOG = ASSETS / "test-catalog.json"
"""The catalogue the tests point ``NARRE_EMBEDDING_CATALOG`` at."""

TINY_ASSETS = ASSETS / "tiny-embedder"
"""The single-file entry's two committed files (graph, tokenizer)."""
TINY_REPO = "test/tiny-embedder"
"""The repo path the catalog pins the single-file entry's files under."""

MULTIFILE_ASSETS = ASSETS / "tiny-multifile-embedder"
"""The three-file entry's committed tree (graph, external weight, tokenizer)."""
MULTIFILE_REPO = "test/tiny-multifile-embedder"
"""The repo path the catalog pins the multi-file entry's files under."""

SENTENCE_ASSETS = ASSETS / "tiny-sentence-embedder"
"""The sentence-output entry's two committed files (graph, tokenizer)."""
SENTENCE_REPO = "test/tiny-sentence-embedder"
"""The repo path the catalog pins the sentence-output entry's files under."""

KV_ASSETS = ASSETS / "tiny-kv-embedder"
"""The KV-shaped entry's two committed files (graph, tokenizer)."""
KV_REPO = "test/tiny-kv-embedder"
"""The repo path the catalog pins the KV-shaped entry's files under."""

LICENSED_REPO = "test/tiny-licensed-embedder"
"""The repo path the catalog pins the licence-gated entry's files under.

The gated entry pins the single-file entry's two committed files — the
licence gate is the entry's own ``license_requires_acceptance`` row, not
other bytes — so one asset tree stages two repos: ``TINY_ASSETS`` copies
under both paths, and a download of either fetches exactly the pinned
checksums."""


def stage_catalog_repos(root: Path) -> None:
    """Copy every pinned entry's files under its repo path inside ``root``.

    ``root`` is the mirror directory a :func:`files_vendor` serves — the bare
    origin ``NARRE_EMBEDDING_MODEL_SOURCE`` names — so a download of any
    catalog entry fetches exactly the committed bytes the checksums pin.
    """
    for assets, repo in (
        (TINY_ASSETS, TINY_REPO),
        (MULTIFILE_ASSETS, MULTIFILE_REPO),
        (SENTENCE_ASSETS, SENTENCE_REPO),
        (TINY_ASSETS, LICENSED_REPO),
        (KV_ASSETS, KV_REPO),
    ):
        target = root / repo
        target.mkdir(parents=True, exist_ok=True)
        for asset in sorted(assets.iterdir()):
            shutil.copy(asset, target / asset.name)
