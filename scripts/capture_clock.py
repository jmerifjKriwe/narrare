"""The pinned clock label every capture installs, shared by both entry points.

A transcript's stamp is the server turn's ``created_at``, rendered in the
browser through ``Intl.DateTimeFormat`` — pinning ``Date``'s clock alone
cannot fix it, and an override of ``Date.prototype.toLocaleTimeString``
pins an API the app never calls. Both capture entry points (the README
screenshots in ``scripts/screenshots.py`` and the demo films in
``scripts/demo_video_cli.py``) therefore install the same init script: it
wraps the ``Intl.DateTimeFormat.prototype.format`` accessor and answers
every formatter whose resolved options ask for an hour and a minute with
the one fixed label, while date-only and relative formatting keep their
real values. The wrap reads the property descriptor first: on current
engines ``format`` is an accessor whose getter throws off-prototype, so
the original is captured per formatter through that getter and the
property is redefined with ``Object.defineProperty``. The module imports
nothing but the standard library, so both callers can use it without an
import cycle.
"""

from __future__ import annotations

import json


def clock_init_script(label: str) -> str:
    """Build the init script that pins hour+minute formatting to ``label``.

    The label travels through ``json.dumps`` so a quote or backslash in
    it cannot break out of the string literal.
    """
    pinned = json.dumps(label)
    return (
        "(() => {"
        "const proto = Intl.DateTimeFormat.prototype;"
        "const desc = Object.getOwnPropertyDescriptor(proto, 'format');"
        "if (desc === undefined) return;"
        "const getOriginal = desc.get"
        "? (formatter) => desc.get.call(formatter)"
        ": (formatter) => desc.value;"
        f"const label = {pinned};"
        "const wrapped = function (...parts) {"
        "const options = proto.resolvedOptions.call(this);"
        "if (options.hour !== undefined && options.minute !== undefined) {"
        "return label;"
        "}"
        "return getOriginal(this).apply(this, parts);"
        "};"
        "Object.defineProperty(proto, 'format', {"
        "value: wrapped, writable: true, enumerable: true, configurable: true});"
        "})();"
    )
