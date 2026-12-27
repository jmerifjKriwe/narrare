"""The passage anchor's pure parts: one scene text in anchor coordinates.

A passage comment's quote is resolved in the scene text's *normal form* -- the
content kernel's projection of the text under the scene profile -- and the
comment stores the quote the server found there with the 32 characters either
side of the hit, cut from that same form (``CONTEXT_CHARACTERS``). The
client's context is an input to the resolution only, never stored truth.
Both steps were repeated inline at every anchor site of ``scenes.py``
(creation, the re-check after a landed body write, split, undo and an import's
chapter replacement); they live here once.

This module is pure -- no database, no session -- and projects a text exactly
once per :func:`scene_anchors` call. A scene with many passage comments is
projected once per resolution batch, never once per comment: a batch is one
pass of comments resolved against one text, and the projection is the
expensive step (measured 2026-12-25: about 0.4 ms per thousand characters),
the resolver is not. The undo of a split runs two batches on one text when
the surviving scene has passage comments of its own: first the survivor's
body ``restored``, for those comments; then ``merged_text`` -- the same
value -- for the comments stranded on the deleted scene. That second
projection predates the seam.
"""

from dataclasses import dataclass
from typing import NamedTuple

from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.evidence import (
    CONTEXT_CHARACTERS,
    Ambiguous,
    NotFound,
    Resolved,
    resolve_quote,
)


class AnchorContext(NamedTuple):
    """What a comment stores beside a hit: the quote and the server's own cut."""

    quote: str
    prefix: str
    suffix: str


@dataclass(frozen=True)
class SceneAnchors:
    """One scene text in anchor coordinates: its normal form, projected once."""

    normal: str

    def resolve(
        self, quote: str, prefix: str | None = None, suffix: str | None = None
    ) -> Resolved | Ambiguous | NotFound:
        """Find ``quote`` in the text; the verdict's offsets address the text."""
        return resolve_quote(self.normal, quote, prefix, suffix)

    def context(self, verdict: Resolved) -> AnchorContext:
        """The stored anchor of a hit: the quote at its offsets and the
        ``CONTEXT_CHARACTERS`` either side, cut from the normal form."""
        normal = self.normal
        start, end = verdict.start_n, verdict.end_n
        return AnchorContext(
            quote=normal[start:end],
            prefix=normal[max(0, start - CONTEXT_CHARACTERS) : start],
            suffix=normal[end : end + CONTEXT_CHARACTERS],
        )


def scene_anchors(text: str) -> SceneAnchors:
    """The anchor coordinates of one scene text: its normal form."""
    return SceneAnchors(project_text(text, SCENE_PROFILE_ID))
