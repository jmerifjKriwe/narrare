"""The word rule's whitespace class, compiled once for every Python reader.

One class, one name: ``WHITESPACE`` is Python's ``\\s`` on ``str`` — the
same word-gap class its three homes hold, never a copy: the web count's
``WORD_GAP`` (`web/lib/words.ts:20`) and the two SQL strips
(`app/capabilities/writing/repository_helpers.py:21`,
`app/capabilities/planning/repository.py:27`), with Python's ``\\s`` as its
own native spelling of it (the SQL strips write the near spaces out because
Postgres' ``\\s`` lacks them). It is the pattern evidence PR 2's
``resolve_quote`` and the metrics wave fold. No reader defines a second
class.
"""

from __future__ import annotations

import re

WHITESPACE: re.Pattern[str] = re.compile(r"\s+")
