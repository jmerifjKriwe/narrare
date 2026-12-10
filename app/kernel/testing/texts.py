"""Catalog texts by key for E2E expectations: ``t("prompts.live.test")``.

Reads the catalogs the app ships — the shared ``i18n/<locale>.json`` and
every capability's ``web/i18n/<locale>.json`` — once per locale. The
frontend build refuses a key defined in two catalogs, so the merge is
unambiguous. The answer is the base register: the German formality
overlay is empty, and the E2E runs the de-DE face.

A message that takes parameters is refused rather than formatted: a
second ICU renderer in Python would drift from the app's, so the test
builds a parameterized expectation itself. Braces inside ICU-quoted
literals are text, not parameters, and are served as the app renders them.
"""

import functools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


@functools.cache
def _messages(locale: str) -> dict[str, str]:
    messages: dict[str, str] = {}
    shared: dict[str, str] = json.loads(
        (ROOT / "i18n" / f"{locale}.json").read_text(encoding="utf-8")
    )
    messages.update(shared)
    for path in sorted((ROOT / "app" / "capabilities").glob(f"*/web/i18n/{locale}.json")):
        capability: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
        messages.update(capability)
    return messages


def _takes_parameters(message: str) -> bool:
    """True when an unquoted ``{`` opens an ICU argument.

    Braces inside single-quoted literals are text, as the app renders
    them: an apostrophe quotes only before a syntax character, and a
    doubled apostrophe is a literal one.
    """
    quoted = False
    index = 0
    while index < len(message):
        char = message[index]
        following = message[index + 1] if index + 1 < len(message) else ""
        if char == "'":
            if following == "'":
                index += 2
                continue
            if quoted:
                quoted = False
            elif following and following in "{#|}":
                quoted = True
            index += 1
            continue
        if char == "{" and not quoted:
            return True
        index += 1
    return False


def t(key: str, locale: str = "de") -> str:
    """The shipped message for ``key``; unknown and parameterized keys raise."""
    messages = _messages(locale)
    try:
        message = messages[key]
    except KeyError:
        raise KeyError(f"no catalog message for '{key}' in '{locale}'") from None
    if _takes_parameters(message):
        raise ValueError(f"'{key}' takes parameters; build the expectation in the test")
    return message
