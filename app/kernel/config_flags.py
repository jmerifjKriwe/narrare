"""The development-provider switch as one pure leaf.

The two development fakes sit at their boundaries — LLM and embeddings — and
serve only under ``NARRE_ALLOW_FAKE=1``. Reading the switch here keeps the
boundaries free of the startup validation module, which imports both of them.
"""

from os import environ


def fakes_allowed() -> bool:
    """Whether the development switch permits the fake providers.

    Only the exact value ``1`` counts, after stripping surrounding whitespace.
    ``true``, ``yes`` and ``0`` are refusals, not a silent admission: a user who
    types one into a field gets a named error instead of a fake answer.
    """
    return environ.get("NARRE_ALLOW_FAKE", "").strip() == "1"
