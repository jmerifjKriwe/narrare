"""Knowledge job prose assembly, split out of jobs.py: the scene-prose
projection the extraction and consistency handlers (and the prompts
assembly) read through.
"""

from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.prompts import BODY_LIMIT
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Scene

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.kernel.jobs.models import Job


def projected_prose(scenes: Sequence[Scene]) -> dict[UUID, str]:
    """The projected join, from scene rows already read: each stored body
    projected to plain text and joined in position order with a blank line,
    the manuscript's paragraph seam. The scenes must arrive in their reading
    order (chapter, then position) — the order the check's and this module's
    own reads use. The projection is spec §8's: the extraction and
    consistency prompts receive words, never the storage's Markdown markers.
    """
    bodies: dict[UUID, list[str]] = {}
    for scene in scenes:
        bodies.setdefault(scene.chapter_id, []).append(project_text(scene.body, SCENE_PROFILE_ID))
    return {chapter_id: "\n\n".join(parts) for chapter_id, parts in bodies.items()}


async def prose_by_chapter(
    session: AsyncSession, user_id: UUID, chapter_ids: Sequence[UUID]
) -> dict[UUID, str]:
    """Each chapter's prose as its scenes carry it (W4 §5): the scene bodies
    projected to plain text and joined in position order with a blank line.
    A chapter is a grouping shell now — its prose lives on its scenes — so
    the jobs read the scenes, never the retired chapter body. Each body is
    projected through the scene profile before the join, so a single-scene
    chapter reads back as that scene's plain projection (the migration's wrap
    included), not its stored Markdown bytes. The join is the one convention
    the interchange export shares: an empty chapter reads "". Scoped to the
    job's owner; chapters without scenes have no entry and the caller's
    ``.get(..., "")`` answers the empty prose.
    """
    if not chapter_ids:
        return {}
    scenes = (
        await session.scalars(
            select(Scene)
            .where(Scene.chapter_id.in_(chapter_ids), Scene.user_id == user_id)
            .order_by(Scene.chapter_id, Scene.position)
        )
    ).all()
    return projected_prose(scenes)


def owner(job: Job) -> UUID:
    """The job's owning user — never absent for a knowledge kind.

    The jobs table's CHECK fences ownerless rows to the download kind (the
    wizard's installation work), so a knowledge job always carries the user
    whose request enqueued it; this narrow is the model's ``UUID | None``
    meeting that fact, typed once instead of asserted at every use — an
    explicit named error, not an ``assert`` that ``python -O`` strips into
    an ``AttributeError``.
    """
    user_id = job.user_id
    if user_id is None:
        raise RuntimeError(
            f"job {job.id} of kind {job.kind!r} carries no user:"
            " only the download kind runs ownerless"
        )
    return user_id


def chapter_groups(
    chapters: Sequence[Chapter],
    prose: dict[UUID, str],
) -> tuple[list[list[Chapter]], list[dict[str, object]]]:
    """Pack chapters into prompt-sized groups in reading order.

    A group carries at most ``BODY_LIMIT`` characters of prose, so a pass cannot
    overflow a real model's window. The prose is the chapter's scenes joined
    (:func:`prose_by_chapter`), not a chapter column. Chapters over the bound on
    their own come back as skipped: a chapter half-read would yield findings
    that claim a completeness the check does not have.
    """
    groups: list[list[Chapter]] = []
    skipped: list[dict[str, object]] = []
    current: list[Chapter] = []
    size = 0
    for chapter in chapters:
        body = prose.get(chapter.id, "")
        if len(body) > BODY_LIMIT:
            # Position and stored title, no invented wording: a chapter usually
            # has no title yet (renaming is WP6), and the dock carries the
            # localized fallback. The backend must not speak one locale.
            skipped.append({"position": chapter.position, "title": chapter.title})
            continue
        if current and size + len(body) > BODY_LIMIT:
            groups.append(current)
            current = []
            size = 0
        current.append(chapter)
        size += len(body)
    if current:
        groups.append(current)
    return groups, skipped
