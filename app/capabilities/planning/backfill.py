"""The one-time pairing of old scene plans with the scenes already written.

Written scenes arrived after plans did, so the two were created apart. The
migration runs this statement once: a plan links to a scene only when both
share the user, chapter and position, their trimmed titles are equal and not
blank, and the pairing is one-to-one on both sides. A duplicate, a partial
match or a blank title stays unlinked — the writer resolves it, the backfill
never guesses. It is frozen with revision ``9f2c7a1b4e60`` and must be treated
as immutable after shipping: the revision carries its own copy of this SQL (a
migration may not import capability code), and a drift-guard test keeps the
two texts equal.
"""

from sqlalchemy import TextClause, text

BACKFILL_SCENE_LINKS: TextClause = text(
    """
    UPDATE scene_plans AS plan
    SET scene_id = match.scene_id, link_source = 'backfill'
    FROM (
        SELECT candidate.plan_id, candidate.scene_id
        FROM (
            SELECT p.id AS plan_id, s.id AS scene_id,
                   count(*) OVER (PARTITION BY p.id) AS plan_matches,
                   count(*) OVER (PARTITION BY s.id) AS scene_matches
            FROM scene_plans AS p
            JOIN scenes AS s
              ON s.chapter_id = p.chapter_id
             AND s.position = p.position
             AND s.user_id = p.user_id
             AND btrim(s.title) = btrim(p.title)
             AND btrim(p.title) <> ''
            WHERE p.scene_id IS NULL
        ) AS candidate
        WHERE candidate.plan_matches = 1 AND candidate.scene_matches = 1
    ) AS match
    WHERE plan.id = match.plan_id
    """
)
