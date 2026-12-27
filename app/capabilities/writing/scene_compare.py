"""The scene write's pure comparisons: the compare-and-swap stamp and the word
delta.

Three body writes -- the ordinary save, the recovery apply, the version restore
-- read the stored prose under the book's lock and decide two things before they
write: whether the stamp the client carried (``expected_version``, the read's
``body_version``) still names that prose, and what the write changes in the
book's daily word count. Both decisions stood inline at each of these three
sites of ``scenes.py``; for these three writes they live here once. The stamp
itself, ``body_version``, moved here with them: a pure function, which
``scenes.py`` imports under the same name, so ``service.py``, ``proposals.py``
and the tests keep their import path. Split, undo split and the acceptance of a
proposal still write bodies with their own inline stamp checks and deltas,
outside this module; a later change decides whether they join.

This module is pure -- no database, no session. What stays in the service at
each site: the lock, the fresh read, the conflict face (the stored scene
re-read and counted for the 409), the word counts (``count_words``, the
repository's SQL over the shelf's one whitespace rule), the activity row and
the commit. Only the comparison and the subtraction live here.
"""

from app.kernel.evidence import content_hash


def body_version(body: str) -> str:
    """The prose's stamp: the body's SHA-256, the scene read's
    ``body_version`` and the value a body write carries back as
    ``expected_version``. Content, not a row timestamp — a title or label
    edit leaves it alone, so the conflict is exactly the prose race. The
    kernel's ``content_hash`` is the one hash over stored text; the check's
    materialised versions cite the same stamp this read carries."""
    return content_hash(body)


def stamp_moved(expected: str | None, old_body: str, *, body_written: bool = True) -> bool:
    """Whether a carried compare-and-swap stamp no longer names the stored prose.

    ``expected`` is the ``expected_version`` the client carried and ``old_body``
    the prose read under the book's lock. An absent stamp is the explicit
    overwrite and never refuses. A stamp that differs from the stored body's
    ``body_version`` moved -- a second tab saved the prose first -- and refuses
    the write. Only a body write is a compare-and-swap: with ``body_written``
    False (the ordinary save's title- or label-only edit) the stamp is ignored.
    The writes that always carry a body -- the recovery apply and the version
    restore -- ask without the flag.
    """
    return expected is not None and body_written and expected != body_version(old_body)


def word_delta(counts: list[int] | None) -> int:
    """The daily-words delta of a body write.

    ``counts`` is the repository's answer to ``count_words(old_body, new_body)``
    -- ``[old, new]``, both counted by the shelf's one whitespace rule -- or
    ``None`` when no body was written: the zero diff that writes no activity
    row. The counting is the database's; only the subtraction lives here.
    """
    if counts is None:
        return 0
    old_words, new_words = counts
    return new_words - old_words
