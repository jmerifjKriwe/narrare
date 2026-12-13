# Maintainer demo videos

`just demo-video` captures the running application and renders a short, guided
MP4. It is a documentation tool, not a product surface and not a merge gate.

The films are made for **first-time viewers**: someone who has never opened
Narrare should understand what the product does from the film alone, without a
voice-over or a click-by-click walkthrough. That goal sets every rule below — how
long a caption stays, when a chapter starts and ends, where the camera goes, and
what the cards say.

Four recipes make the four first-time-viewer films, all in the English UI:

| Film | Recipe | Output |
|---|---|---|
| Keep the good line | [`writing-continuation.json`](writing-continuation.json) | [`assets/video/writing-continuation.mp4`](../../assets/video/writing-continuation.mp4) |
| From conversation to canon | [`entity-interview.json`](entity-interview.json) | [`assets/video/entity-interview.mp4`](../../assets/video/entity-interview.mp4) |
| From first open to ready | [`first-start.json`](first-start.json) | [`assets/video/first-start.mp4`](../../assets/video/first-start.mp4) |
| Keep the plot honest | [`keep-the-plot-honest.json`](keep-the-plot-honest.json) | [`assets/video/keep-the-plot-honest.mp4`](../../assets/video/keep-the-plot-honest.mp4) |

The `entity-interview` report
[`entity-interview.suggestions.json`](../../assets/video/entity-interview.suggestions.json)
lists the newly created entity for maintainer review; it never changes the demo
archive by itself. The other three reports are empty.

- **Keep the good line** (`writing_continuation`) opens chapter 1 of “Ghost in the
  Machine”, asks for a continuation with one short instruction, shows the ghost,
  accepts it with Tab and proves the autosave footer.
- **From conversation to canon** (`entity_interview`) opens the lore graph, conducts
  the real entity interview with three typed answers, reviews the prefilled proposal
  and saves the entity with its relation to Dr. Maya Chen.
- **From first open to ready** (`first_start`) begins on a genuinely unconfigured
  instance, completes the real setup wizard and ends at the shelf; the basis and
  provisioning steps are passed through, never narrated.
- **Keep the plot honest** (`plot_planning`) reads the storyboard of the imported
  demo, remaps it to the Hero's Journey, types one scene's conflict and resolution
  through the drill-in and ends on the Causality strip. It needs no provider.

## Run it

```bash
docker compose -f docker-compose.dev.yml up -d --wait postgres postgres_test   # Postgres for the capture stack (also started by `just dev-setup`)
uv run playwright install chromium
pnpm --dir video install   # standalone renderer; not part of the root workspace
pnpm --dir video dev       # Remotion Studio, the interactive composition editor
just demo-video
just demo-video --recipe docs/demos/writing-continuation.json
just demo-video --recipe docs/demos/entity-interview.json
just demo-video --recipe docs/demos/first-start.json
just demo-video --recipe docs/demos/keep-the-plot-honest.json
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

## When to re-record

The `Demo videos` workflow keeps the committed films current: on every push
to `main` its decide job (`scripts/demo_video_decide.py`) names the affected
recipes — every film for a frame-changing `web/` or capability-web change,
for `i18n/en.json` only (captures are en-US, so non-English catalogs select
nothing), for the capture/render core, the `video/` renderer, the scripted
replies (`app/kernel/llm/fake.py`) or the bundled novel every recipe
captures (`app/kernel/interchange/demos/dead-signal/`); only the using
recipes for a capture-package or recipe-file change; and nothing for paths
that cannot change a frame — web test and tooling files, the renderer's
tests, docs and tooling config, `scripts/demo_video/review.py` and
`shutdown.py` (review sheets and process teardown only), or the other
bundled demos. CONTRIBUTING.md carries the exact exclusion list —
and the run opens an advisory pull request with the re-rendered films when
they differ; when an update PR is already open the run defers to it instead
of opening a duplicate. The writing film's footer shows the same
not-yet-available AI Assistant state; it is the real UI at capture time.
Re-record by hand with `just demo-video` when you are iterating
on a package locally, or force every film with a `Demo videos: regenerate`
commit footer (a `Demo videos: skip` footer suppresses the workflow unless a
film path changed). Review a regeneration by watching the film and reading
its review sheets: the run uploads one `demo-sheets-<recipe>` artifact per
film, and the render log prints the sheet directory and the timing table.
The workflow is advisory and never a required check; the renderer stays
gated by `video-check`.

## Renderer licence

Remotion 4.0.548 is used under the Free License, and the product owner confirmed on
2026-11-28 that the project meets the free eligibility. The authoritative terms are
[Remotion's `LICENSE.md`](https://github.com/remotion-dev/remotion/blob/main/LICENSE.md),
linked from Remotion's official licence page. The package declares
`SEE LICENSE IN LICENSE.md`, which is not an SPDX expression, so the required
`dependency-review` check may fail as unresolved. That is an expected, consciously
accepted deviation — not a reason to replace the renderer or buy a Company License.
The actual pull-request check must be read before merge; if it fails only for this
reason, its result and this acceptance are recorded here. No pull request exists
yet, so the check is pending.

## Reading time, holds and the timeline

The film is paced by what a viewer can read, not by how long the capture happened
to run. The renderer holds a chapter's last live frame until its title and caption
have been read:

- **15 characters per second**, plus a **0.8 s look** at the frame. A chapter's
  needed reading time is `ceil((title + caption) / 15 * fps + 0.8 * fps)` frames.
- A recording live for less than that is **held** on its last live frame for the
  difference. The hold may not exceed **3 s** and may not exceed the chapter's own
  live part. A chapter that cannot satisfy both is refused with
  `chapter '<id>' is live for <n>s but its caption needs <n>s: shorten the caption
  or let the moment last longer`; the caption is shortened, never sped up.
- Chapter title **≤ 32** characters, caption **≤ 90**. Film and outro titles
  **≤ 30**; the intro eyebrow **≤ 45**.
- `held_s` is the still frame, `gap_s` is the raw tail after the chapter's close
  that is never shown, and `output_s` is `live_s + held_s`. The pace in the timing
  table divides by the output length, so it tells the viewer's speed, not the
  capture's.
- The timing table also prints `need_s` (the reading need above) and
  `live_over_need`: how much of the chapter ran live against how much its caption
  needs. Below `1.0` the chapter is held on its last live frame for the rest of
  its reading time; above it, more ran live than reading requires. It is a
  printed signal for the maintainer reading the run, not a gate — nothing is
  refused or re-paced because of it; the hold limits above are the gate.

Chapters are cut at the **action beats** of the scene they film: typing and
sending are separate chapters, an answer's arrival its own, so a caption is
current while the action it names is on screen instead of describing work the
frame has already moved past. Each beat carries its own title and caption
within the same limits.

A chapter **starts when its screen is ready** — the package waits for the painted
content, and a paint marker can move the start to the recorded frame that actually
shows it (incoming alignment). It **freezes at its close**: the last visible
moment before a navigation or the end of an in-page action. The recorder closes a
leaving click at the click itself, a normal action 0.15 s after it, and a hold at
the hold's end; an outgoing paint marker may then move the freeze back to the last
matching painted frame at or before that close. The raw tail after the close is
never rendered. This is why no chapter shows the old page after a click, a blank
route, or a half-loaded shell.

Raw chapters stay contiguous; the time from a close to the next start is
navigation. If it exceeds 0.6 s the next chapter begins with a **camera cut**;
otherwise it **eases** in. The first chapter of a clip always eases from the full
frame. The recorder's action pre-roll waits 1.2 s before the first action of an
eased chapter and 0.8 s of a cut chapter; the camera's own move is the first
18 frames (0.6 s), after which it is still until the chapter ends. A page edge
that lands within **6 %** of the frame edge is **snapped flush**, so no half
header or margin sliver shows. A focus block that fits at the chosen scale is
kept at least **48 px** inside the frame where page-cover allows, without
breaking page-cover or the snap and lowering the scale in small steps if
needed; a block that does not fit, or that cannot reach the padding within
page-cover (the relations case), keeps today's framing unchanged.

Captions use the chapter's keep-clear rectangle — its focus, or the block a
full-frame chapter talks about. A chapter may name **several blocks** to keep
clear; the recorder keeps the union of all of them clear of the caption,
measured at the same points as a single block (including the pre-click snapshot
when a click leaves the page). The named blocks must be co-visible in one
scroll position: do not union boxes measured across different scroll
positions (the recorder scrolls each block into view before measuring it and
does not check co-visibility — it is the package author's requirement). The
renderer still receives the one union rectangle. The writing `review`
chapter keeps the ghost text and the instruction bar clear together, and the
first-start `ai_rules` chapter keeps both columns — the role cards and the
strictness card beside them — clear in the one frame.
Corners are tried bottom-left, bottom-right,
top-right, top-left, **40 px** from the edges, with **16 px** padding around the
keep-clear; the box is at most **600 px** wide and the types are title 40 px,
caption 32 px, index 16 px. If every corner is blocked, bottom-left stays and the
sheets show it — the entity `review` (its form blocks every corner) and the planning
`storyboard` (its stage grid does) are the two documented examples.

The **intro and outro cards last at least 4 s (120 frames), and longer when
their copy needs the reading time** at the chapter pace (eyebrow plus title,
computed in `build_video_props`). The intro carries only the localized series
line and the film title; the outro only its eyebrow, the closing claim and the
stand-in disclosure. The claim is the recipe's `outro.title`, or the localized
default when the recipe has none (the entity film uses the default
`Answers become canon.`). There is no subtitle and no outro body: the recipe
has no `subtitle` field and its outro carries `title` only. A recipe does not
set card lengths.

## Capture fidelity

The capture starts its own API and web stack against a throwaway database. The
LLM and embedding providers are replaced only at their boundaries by deterministic
stand-ins. The video says so; it does not present stand-in prose as a live model
result. An inherited `NARRE_E2E_ATTACH` is refused rather than allowed to point
the capture at an existing instance.

The pointer and the key caps are recordings, not illustrations. The captured page
draws the pointer at the session's real pointer position and shows a key cap only
for a key that was really pressed, for 900 ms. Nothing is drawn that did not
happen, and printable characters are not echoed as key caps because the typing is
already visible in the field.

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
streams `Somewhere behind the console a relay clicked, once. I held my breath,
waiting for Lila to answer. Her voice came through a heartbeat later, thin with
static.` Every other continuation prompt keeps the existing fake-provider behavior.

The interview film types three natural sentences — `A resonance transponder, an
LC-89.`, `A relay for the station's pressure curve.` and `It belongs to Dr. Maya
Chen.` — and the stand-in matches each whole line exactly; a near miss keeps the
old fallback. That exact-match contract is a provider-boundary stand-in, not text
the product UI requires a writer to type. The stand-in also accepts marked lines
such as `Entity name: …`, `Description: …` and `Relation: … | connected to` for the
tests; the film never shows that syntax.

A failed capture or render leaves the previous MP4 untouched. Raw WebM files,
Remotion props and staging files are temporary and are not committed.

## Review sheets

Review sheets are an optional reading aid for the film and need the system
`ffmpeg` (version 5 or newer): Remotion's bundled binary lacks the `select`,
`tile` and `fps` filters
the sheets use. `just demo-video` prints the review-sheets directory when a render
ends. Without a system `ffmpeg` it prints a notice and skips the sheets; that never
blocks the render or publishing the MP4. A **marked** capture (`first-start`, and
the entity `review`'s outgoing close) needs the system `ffmpeg`, so it fails
loudly without it rather than publishing a film whose frame shows an un-painted
route shell; unmarked films skip the sheets with a notice.

The sheets are where the film is read before it is trusted:

- `overview.png` — one tile per chapter: the caption placement, the camera
  framing and the absence of a title badge.
- `chapter-<clip>-<id>.png` — one settled frame at 60 % of each chapter: the
  caption placement and camera framing at that point. The focused block is fully in
  frame where the chapter's action leaves it there; a block taller than the viewport
  can have its head above the frame (the saved accepted lines do), and the action and
  boundary strips carry the interaction itself.
- `action-<n>-<clip>-<id>.png` — eight frames from the chapter's first frame: the
  cut/ease start is already correct, the pointer is on the control, typed text is
  readable and a key cap shows `Tab` where one is pressed.
- `boundary-<n>-<clip>-<id>.png` — frames around the cut: the previous page is
  held painted through the outgoing hold and the incoming chapter starts painted;
  no blank or half-loaded tile.

## Recipes and packages

A recipe selects reusable capture packages in playback order:

```json
{
  "id": "my-feature",
  "title": "My feature in the running app",
  "demo": "dead-signal",
  "locale": "de",
  "packages": ["entity_interview"],
  "setup": false,
  "output": "assets/video/my-feature.mp4",
  "outro": {"title": "You keep the final say."}
}
```

`title` is the film card (≤ 30 characters); `outro.title` is the closing claim
(≤ 30, title only — there is no outro body). The intro and outro cards last
at least 120 frames (4 s), longer when their copy needs it; a recipe does not
set them. An unknown field,
including the retired `subtitle` or an `outro.body`, is refused at load rather
than ignored.

Each package lives in `scripts/demo_video/packages/<name>.py` and exposes
`capture(page, api, novel_id, locale)`. It drives the real UI and returns one
`Clip` with contiguous chapters. A chapter carries its localized title,
explanatory caption, timing and optional normalized focus rectangle. Remotion
uses that rectangle for a smooth camera move; the caption uses the keep-clear
placement described above. `trim_before` skips navigation or loading footage
before the first narrated moment.

Packages share the recipe's fresh demo instance, so later packages can build on
what earlier ones created. With the default `setup: false`, the CLI installs the
selected demo before the first package. With `setup: true`, the instance starts
unconfigured and the package itself must complete setup. The bundled `dead-signal`
archive remains unchanged: new entities exist only in the throwaway run. Each
package may return promotion suggestions; the runner writes them beside the MP4
as `<stem>.suggestions.json` with status `review-required`. The report carries the
created entity's type, content, aliases, tags and relation. Promoting it into the
canonical demo is a separate maintainer decision.

The bundled `entity_interview` package deliberately uses `Dr. Maya Chen` from
`dead-signal` as its relation target and refuses to run if that row disappears
or the new entity name already exists.

The English-only `first_start` package refuses a configured or populated stack,
then drives the welcome screen, structure, AI rules and library; the bound basis
and provisioning pages are passed through unseen. Its suggestions report is empty:
setup imports the canonical demo but creates no entity or relation to promote.

The `plot_planning` package drives the real storyboard, remap, scene drill-in and
Causality strip against the real API and Postgres; it needs no provider and makes
no model call. Its suggestions report is empty, and the strip's link is positional:
no caption claims it is derived from the scenes' content. The Causality chapter is
the one package-local 1.23x crop (owner exception, 2026-11-29): the strip block is
too wide for the focus camera to zoom, so its 13 px labels stay below the 24 px
legibility bar without it.

The `writing_continuation` suggestions report is intentionally empty too: a
continuation creates no entity or relation to promote.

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
