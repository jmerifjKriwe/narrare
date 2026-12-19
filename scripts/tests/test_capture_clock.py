"""The pinned clock script, proven against the real Intl in Node.

The init script is a string until a browser runs it, so this suite
executes it with Node and asserts every side of the wrap: an hour+minute
formatter answers with the pinned label whatever the formatted instant
is, an hour-only and a date-only formatter still answer with the real
values, and the accessor keeps the shape Playwright's clock reads: its
getter hands out a function that still answers without the formatter as
receiver. A label carrying a double quote must survive too — that is
what the ``json.dumps`` escaping is for.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocation of node, no shell

import pytest

from scripts.capture_clock import clock_init_script

PROBE = """
const engineDescriptor = Object.getOwnPropertyDescriptor(Intl.DateTimeFormat.prototype, "format");
const engineHasGetter = typeof engineDescriptor.get === "function";
{script}
const pinned = new Intl.DateTimeFormat("en-US", {{
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
}});
const stamped = pinned.format(new Date(2026, 11, 14, 9, 30));
if (stamped !== {expected}) {{
  throw new Error(`hour+minute answered ${{JSON.stringify(stamped)}}`);
}}
// The wrap's guard asks for an hour AND a minute: an hour-only formatter
// must fall through to the engine's own answer, never the label.
const hourOnly = new Intl.DateTimeFormat("en-US", {{
  hour: "numeric",
  hour12: true,
}});
const hour = hourOnly.format(new Date(2026, 11, 14, 9, 30));
if (hour !== "9 AM") {{
  throw new Error(`hour-only answered ${{JSON.stringify(hour)}}`);
}}
const day = new Intl.DateTimeFormat("en-US", {{
  year: "numeric",
  month: "long",
  day: "numeric",
}});
const real = day.format(new Date(2026, 11, 14));
if (real !== "December 14, 2026") {{
  throw new Error(`date-only answered ${{JSON.stringify(real)}}`);
}}
// Playwright's clock reads the native prototype's `format` getter when it
// builds its fake Intl, calls it for a formatter of its own, and invokes the
// function it gets back WITHOUT the formatter as receiver (#1472). A value
// where it expects a getter, or a wrapper that reads `this`, throws there.
// The shape check only holds the engine to what it was before the wrap: the
// script keeps a data property a data property, so an engine without the
// getter skips the clock half instead of failing on its own shape.
const descriptor = Object.getOwnPropertyDescriptor(Intl.DateTimeFormat.prototype, "format");
if (engineHasGetter && typeof descriptor.get !== "function") {{
  throw new Error("format is no longer an accessor");
}}
if (engineHasGetter) {{
  const clockFormat = (formatter) => descriptor.get.call(formatter);
  const cases = [
    [
      {{ hour: "2-digit", minute: "2-digit", hour12: true }},
      new Date(2026, 11, 14, 9, 30),
      {expected},
    ],
    [{{ hour: "numeric", hour12: true }}, new Date(2026, 11, 14, 9, 30), "9 AM"],
    [
      {{ year: "numeric", month: "long", day: "numeric" }},
      new Date(2026, 11, 14),
      "December 14, 2026",
    ],
  ];
  for (const [options, instant, wanted] of cases) {{
    const answer = clockFormat(new Intl.DateTimeFormat("en-US", options))(instant);
    if (answer !== wanted) {{
      throw new Error(`the clock wrapper answered ${{JSON.stringify(answer)}}`);
    }}
  }}
}}
"""


def _run_probe(label: str) -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            # CI must be able to go red here: the tests job's composite setup
            # installs no Node on purpose (_test.yml, `node: "false"`), so the
            # runner image is the only Node supplier this probe has. A silent
            # skip would hide exactly the drift the probe exists to catch —
            # the moment the image loses Node, this gate must fail, not pass.
            pytest.fail(
                "node is required to execute the generated clock script and CI "
                "provides none: the composite setup installs no Node (_test.yml "
                '`node: "false"`), so the runner image is the supplier'
            )
        pytest.skip("node is required to execute the generated clock script")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [node, "-e", PROBE.format(script=clock_init_script(label), expected=json.dumps(label))],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_hour_and_minute_answers_the_label_and_other_formats_stay_real() -> None:
    _run_probe("12:00 PM")


def test_a_label_with_a_quote_survives_the_escaping() -> None:
    _run_probe('12"00')
