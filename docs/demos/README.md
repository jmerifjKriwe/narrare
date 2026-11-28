# Maintainer demo videos

`just demo-video` captures the running application and renders a short, guided
MP4. It is a documentation tool, not a product surface and not a merge gate.

The bundled recipe, [`entity-interview.json`](entity-interview.json), uses the
English UI and opens the `dead-signal` demo, conducts the real entity interview,
reviews the proposal and saves the resulting entity with its relation. The output is
[`assets/video/entity-interview.mp4`](../../assets/video/entity-interview.mp4).
A sibling [`entity-interview.suggestions.json`](../../assets/video/entity-interview.suggestions.json)
lists newly created entities for maintainer review; it never changes the demo
archive by itself.

The [`first-start.json`](first-start.json) recipe begins on a genuinely
unconfigured instance. It chooses `dead-signal`, completes the real setup wizard
and ends at the library. Its output is
[`assets/video/first-start.mp4`](../../assets/video/first-start.mp4).

## Run it

```bash
just dev-services
uv run playwright install chromium
pnpm --dir video install   # standalone renderer; not part of the root workspace
just demo-video
just demo-video --recipe docs/demos/writing-continuation.json
just demo-video --recipe docs/demos/first-start.json
just video-check           # optional locally, required on normal CI events
```

The renderer has its own lockfile outside the root workspace, so it is covered on
its own: `video/` carries a monthly Dependabot entry with the root entry's 7-day,
30-day-for-majors cooldown, `minor-patch`/`major-updates` grouping and `chore`
prefixed commit with a scope; the nightly audits both locks — `pnpm audit` at the
root and `pnpm --dir video audit` for the renderer; and normal CI runs
`pnpm --dir video install --frozen-lockfile` plus `just video-check` in the
`video-check` job, which has no path filter on normal events (review events and
release PRs legitimately skip it). Both CI and the nightly refuse to run when
`video/pnpm-workspace.yaml` or `video/pnpm-lock.yaml` is missing, because without
the workspace file pnpm resolves the root workspace and would check the wrong
lock.

## Renderer licence

Remotion 4.0.540 is used under the Free License, and the product owner confirmed on
2026-11-28 that the project meets the free eligibility. The authoritative terms are
[Remotion's `LICENSE.md`](https://github.com/remotion-dev/remotion/blob/main/LICENSE.md),
linked from Remotion's official licence page. The package declares
`SEE LICENSE IN LICENSE.md`, which is not an SPDX expression, so the required
`dependency-review` check may fail as unresolved. That is an expected, consciously
accepted deviation — not a reason to replace the renderer or buy a Company License.
The actual pull-request check must be read before merge; if it fails only for this
reason, its result and this acceptance are recorded here. No pull request exists
yet, so the check is pending.

The capture starts its own API and web stack against a throwaway database. The
LLM and embedding providers are replaced only at their boundaries by deterministic
stand-ins. The video says so; it does not present stand-in prose as a live model
result. An inherited `NARRE_E2E_ATTACH` is refused rather than allowed to point
the capture at an existing instance.

The pointer and the key caps are recordings, not illustrations. The captured page
draws the pointer at the session's real pointer position and shows a key cap only for
a key that was really pressed, for 900 ms. Nothing is drawn that did not happen, and
printable characters are not echoed as key caps because the typing is already visible
in the field.

Review sheets are an optional reading aid for the film and need the system `ffmpeg`:
Remotion's bundled binary lacks the `select`, `tile` and `fps` filters the sheets use.
`just demo-video` prints the review-sheets directory when a render ends. Without a
system `ffmpeg` it prints a notice and skips the sheets; that never blocks the render
or publishing the MP4.

The `first-start` film is the exception: its library chapter carries a paint marker and
is aligned to the recorded frame after capture, which needs the system `ffmpeg` (Pillow
does the crops). A marked capture without a system `ffmpeg` fails loudly rather than
publishing a film whose first library frame is the un-painted shell.

The browser keeps a 1280×720 CSS viewport for stable package layouts and records
at a native 1920×1080. The window's device scale factor and the context's device
scale factor both sit at 1.5, so each CSS pixel rasterises into 1.5 device pixels.
Without the window flag Playwright still captures the 1280×720 CSS window and
grey-pads the 1920×1080 canvas; with it, the frame is recorded natively rather
than upscaled or padded.

A recipe with `"setup": true` skips that automatic seed and its settings writes.
The first package must perform the product's real setup; the CLI then reads the
created novel id for any later packages. The setup wizard has no provider, model
or API-key step, so the first-start video does not invent one.

The `writing_continuation` package uses the exact provider-boundary instruction
`Continue in English with a relay beneath the station.` Its deterministic stand-in
streams `Somewhere behind the console a relay clicked, once.` Every other continuation
prompt keeps the existing fake-provider behavior.

The deterministic interview stand-in accepts marked input lines such as
`Entity name: …`, `Description: …` and `Relation: … | connected to`. That syntax is
a provider-boundary contract for reproducible captures, not text the product UI
requires a writer to type. The assistant's opening question is the real localized
UI; the stand-in acknowledges each English object-track answer and asks the next
question so the recording shows a guided exchange rather than three silent form
submissions.

A failed capture or render leaves the previous MP4 untouched. Raw WebM files,
Remotion props and staging files are temporary and are not committed.

## Recipes and packages

A recipe selects reusable capture packages in playback order:

```json
{
  "id": "my-feature",
  "title": "My feature in the running app",
  "subtitle": "One sentence explaining what the viewer will see.",
  "demo": "dead-signal",
  "locale": "de",
  "packages": ["entity_interview"],
  "setup": false,
  "output": "assets/video/my-feature.mp4"
}
```

Each package lives in `scripts/demo_video/packages/<name>.py` and exposes
`capture(page, api, novel_id, locale)`. It drives the real UI and returns one
`Clip` with contiguous chapters. A chapter carries its localized title,
explanatory caption, timing and optional normalized focus rectangle. Remotion
uses that rectangle for a smooth camera move; the caption stays in a separate
lower-left area. `trim_before` skips navigation or loading footage before the
first narrated moment.

Packages share the recipe's fresh demo instance, so later packages can build on
what earlier ones created. With the default `setup: false`, the CLI installs the
selected demo before the first package. With `setup: true`, the instance starts
unconfigured and the package itself must complete setup. The bundled `dead-signal`
archive remains unchanged:
new entities exist only in the throwaway run. Each package may return promotion
suggestions; the runner writes them beside the MP4 as `<stem>.suggestions.json`
with status `review-required`. The report carries the created entity's type,
content, aliases, tags and relation. Promoting it into the canonical demo is a
separate maintainer decision.

The bundled `entity_interview` package deliberately uses `Dr. Maya Chen` from
`dead-signal` as its relation target and refuses to run if that row disappears
or the new entity name already exists.

The [`writing-continuation.json`](writing-continuation.json) recipe selects the
English-only `writing_continuation` package. It opens chapter 1, “Ghost in the
Machine”, requests a continuation, reviews the ghost proposal, accepts it with
Tab and waits for autosave. Its output is
[`assets/video/writing-continuation.mp4`](../../assets/video/writing-continuation.mp4).
The sibling suggestions report is intentionally empty because continuation
creates no entity or relation to promote.

The English-only `first_start` package refuses a configured or populated stack,
then drives the welcome screen, bound template, structure, AI rules, provisioning
and library. Its suggestions report is also empty: setup imports the canonical
demo but creates no entity or relation to promote.

Reuse means reusing package code and chapter definitions. Every selected package
runs again against the fresh demo; recordings are not cached.

## Add a feature

1. Add a package module under `scripts/demo_video/packages/`.
2. Add or update a recipe under `docs/demos/`.
3. Run `just demo-video --recipe docs/demos/<recipe>.json`; the run prints the
   directory holding its review sheets when the render ends.
4. Open that directory's overview, action and boundary sheets, then watch the
   rendered MP4 and verify that every shown interaction is real. The sheets are
   where the film is read before it is trusted.

Keep each package independently understandable. Prefer a complete feature scene
over a single page, and do not claim a surface that is not actually available in
the running application.
