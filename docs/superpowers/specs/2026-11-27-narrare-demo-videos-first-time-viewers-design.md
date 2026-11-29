# Demo videos for first-time viewers — design

**Date:** 2026-11-27 · **Status:** approved (plan-mode artifact; the build session moves
it to `docs/superpowers/specs/` with the plan)

**What it amends:** `docs/demos/README.md` (the tool's authority), the approved
`2026-11-27-first-start-demo-package-design.md` (six-chapter flow, 2 s / 3 s cards) and
`2026-11-27-writing-continuation-demo-package-design.md` (zen-mode ending).

## Intent

Three demo films exist: `assets/video/{first-start,writing-continuation,entity-interview}.mp4`,
made with `just demo-video` (Playwright capture, Remotion render). A frame-by-frame review
found the macro structure sound (title card → numbered, captioned moments → claim card) and
the execution unfit for the viewer they are now meant for.

The product owner decided:

- **Audience:** someone who sees Narrare for the first time, before installing it. Working
  assumption, to be corrected: they meet the films in the README, one per section.
- **Job of the films:** leave a feeling for what Narrare can do and why it is different from
  other writing programs. Not a tutorial; nobody is expected to repeat the steps.
- **Shape:** several films, one feature each. A single overview is not feasible in 45 s.
- **Make it stick:** later films must respect the findings without anyone remembering them.

Each film carries one difference, taken from the README:

1. The AI proposes, the author decides.
2. The world of the book becomes a knowledge base.
3. No account, no key; it runs on the user's machine.
4. Planning that keeps the plot honest.

## Evidence

Measured on the rendered files (one frame per second everywhere, ten per second around every
cut; no real-time viewing, so motion smoothness was not judged):

| Finding | Where |
|---|---|
| Captions run at 16–60 characters/s; at most 2 of 17 reach the usual subtitle ceiling of 20 | all three films; "Accept the suggestion" 79 chars in 1.3 s |
| The caption box covers the element it describes | first-start 3 s, 10 s, 13.5 s, 17.5 s; writing 7.5 s; entity 3 s, 17 s |
| No visible operation: no pointer, text appears at once, keys invisible | all actions |
| The key moments are the shortest; the proof is zoomed out of frame | entity-interview 18.6–19.0 s |
| The new caption leads the picture by 0.3–0.5 s; blank pages of 0.2–0.5 s | first-start 4.6–4.9, 12.4–12.8, 15.7–16.0, 19.8–20.0 s |
| Camera moves while the state changes | writing 9.4–9.5 s; first-start 15.4–16.4 s (four framings in one second) |
| Zoom computed from a single line cuts headings, buttons and header | first-start 6.5, 10, 13.5, 21.5 s; writing 7.5 s |
| Cards carry 97 chars in 2 s and about 170 in 3 s | intro and outro |
| Content gaps | instruction never fully legible; canon strictness shown 0.3 s; "first writing session" over "Chapter 7 · 11,166 words"; an unanswered question, then a cut; unexplained zen dimming over the accepted text |

## Goals

- Four films for first-time viewers, each about one difference, each self-sufficient.
- A first-time viewer can read every caption, see every operation and see each film's proof.
- The tool makes the mechanical findings impossible to reproduce; a skill carries the rest.
- README sections link their film.

## Non-goals

- No voice-over or TTS.
- No overview film.
- No product UI, API, schema or prompt-template change; the canonical `dead-signal` archive stays unchanged. The stand-in `app/kernel/llm/fake.py` gains one exact-match branch (B2), as it did for the continuation film.
- No reject-path chapter (Esc) in the continuation film; no consistency-check, extraction, prompts, zen or settings films (later batches).
- No additional overlays such as outlines or arrows.
- No German or French renderings of the four films.

## Anti-goals

- A film that fails in a way a "keep it short" fix would hide: shorter captions that no longer say why.
- A caption claiming something its frames do not show.
- A second home for the rules. The tool is the only place that enforces; the skill holds judgment only.
- A marketing look: music, stock footage, motion graphics.
- A film over 45 s.

## Constraints

- Standing rules (`docs/_shared/CONSTRAINTS.md`): English in code, tests and developer docs; real UI, API and Postgres with fakes only at the provider boundary; governance budget, spec §8 (see below).
- Process (`AGENTS.md`): implementation and review by subagents; hidden commit types for tooling, tests and development docs; `docs` with a `User-visible:` line for the README links; nothing committed before the review is green.
- Kept from the existing designs: 1920×1080, 30 fps, H.264; caption-only guidance; deterministic stand-in and its disclosure on every film; isolated throwaway database; publish only after metadata validation; chapters contiguous in raw time; `just demo-video` is a documentation tool, not a merge gate.
- From the frames: README media is shown about 800 px wide, 42 % of 1920. On-screen text below about 24 px at 1080p is not legible there.

## Approaches

### Decided with the product owner

1. **One film per feature** instead of one overview: at newcomer pace an overview of four stations runs past a minute.
2. **Tool first, skill last:** what code can enforce goes into code; the skill is written against a proven example.

### My calls on the how

1. **Pace: automatic hold with a bound**, not fail-only. A still of the real recording gives the reading time; failing alone would push dead waiting time into every capture.
2. **Navigation: freeze the outgoing frame and start the next chapter when its screen is ready.** Rejected: trimming each chapter's head (shifts every later timestamp, breaks contiguity); detecting blank frames in the renderer (brittle).
3. **Camera moves only in a chapter's pre-roll; hard cut after a navigation; edges snap to the page edge.** Rejected: a per-chapter camera-delay setting (one invariant is easier to test and to explain).
4. **Caption picks its corner.** Rejected: an exclusion zone in the camera math (fails for full-height panels); both (two mechanisms for one problem).
5. **Visible operation is recorded in the page, driven by the real pointer and key events.** Rejected: overlays drawn by the renderer from an event log (a second data path through the props, and events replayed rather than recorded).
6. **Cards: longer, with less text.** Rejected: 2 s and 3 s with shorter copy (85 characters do not fit 2 s at any reading speed).
7. **Review sheets come from `just demo-video` itself.** Rejected: a new `just video-review` (a new check script needs `NEEDS-APPROVAL`, and looking at the result is already step 4 of the tool's README).

## Part A — The pipeline

### A1 Reading pace and caption limits

In `scripts/demo_video_manifest.py`:

| Constant | Value | Why |
|---|---|---|
| `READING_CHARS_PER_SECOND` | 15 | subtitle ceilings are 20; these captions are read while watching a screen |
| `LOOK_SECONDS` | 0.8 | one look at the screen after reading |
| `MAX_HOLD_SECONDS` | 3.0 | at least half of a chapter is live recording |
| `TITLE_MAX_CHARS` | 32 | one line at 40 px |
| `CAPTION_MAX_CHARS` | 90 | three lines at 32 px |
| intro eyebrow / title, outro title | 45 / 30 / 30 | read in 4 s |

For every chapter, `chars = len(title) + len(caption)` and
`need = ceil((chars / 15 + 0.8) * fps)`. A chapter is *live* from its start to the moment the
package closes it (A2). Its output length is the longer of `need` and its live frames: a
recording is never cut. When `need` is longer, the last live frame is held for the
difference, and that hold may be at most 3 s and at most as long as the live part. Beyond
that `build_video_props` raises a `TimelineError` naming the chapter, its live seconds and
the seconds its caption needs. Longer captions than the limits are rejected the same way.
The time between a chapter's close and the next chapter's start is neither shown nor counted.

### A2 A chapter starts when its screen is ready

- The recorder (A7) starts a chapter only once the chapter's ready locator is visible **and the screen has painted in the captured video**. DOM visibility alone is insufficient: the real first-start render showed the shelf heading and card laid out while the route shell was still on screen. Where content visibility precedes captured paint, the package saves a reference screenshot plus a content crop before the chapter; after Playwright writes the raw WebM, the CLI finds the first recorded frame at or after the nominal start whose crop matches that reference and moves the chapter start to that frame. No fixed millisecond settle, parallel screencast or new computer-vision dependency is used. A missing match fails loudly.
- A chapter is live from its start until the package closes it. A non-navigation action closes 0.15 s after its last action, so the pressed control is in the last frame. A `leaves=True` navigation click closes at the click itself: the real setup route can repaint inside 0.15 s, and waiting would freeze the blank/half-loaded navigation frame. Because the captured click frame can itself lag, the package also captures an outgoing reference crop before a leaving click; post-capture alignment moves `freeze_from` to the last matching recorded frame at or before that click. The incoming chapter's paint alignment skips its own stale head.
- `Chapter` gains `freeze_from: float | None` (seconds since clip start): the close. From
  then until the chapter's end the renderer holds that frame. Raw chapters stay contiguous
  and still cover the clip — the time up to the next start is the closed chapter's tail — so
  the existing validation is unchanged.
- More than 0.6 s between a close and the next start means navigation: the next chapter
  begins with a camera cut (A3). Less means an in-page transition: it eases.
- Actions between chapters (passing through a page that has no chapter) are allowed and are
  never shown.
- Navigation footage — the old page after the click, the blank page, the half-loaded page —
  is never shown.

### A3 Camera

- **Pre-roll.** No action before 1.2 s into a chapter whose camera eases (18 frames of
  easing and a 0.6 s beat), or before 0.8 s into a chapter whose camera cuts.
- **Cut after navigation.** `Chapter` gains `camera: "ease" | "cut"`. The recorder sets
  `"cut"` when more than 0.6 s passed between the previous chapter's close and this start
  (A2). The first chapter of a clip eases from the full frame.
- **Still during action.** After the pre-roll the camera does not move until the chapter
  ends. `cameraForFrame(frame)` equals the chapter's target from `localStartFrame + 18` on.
- **Edges snap.** The page is the recorded viewport. After the pan is clamped, a side of the
  visible region that begins or ends within 6 % of the viewport's edge is pulled flush to
  it. No half header, no margin sliver.
- The scale formula is unchanged. Block-level focus rectangles are the skill's job (Part C).

### A4 Caption

- Every chapter has a keep-clear rectangle: its focus, or — in a full-frame chapter — the
  block the caption talks about, named by the package (`keep_clear`). The camera ignores it.
- Corners in order: bottom-left, bottom-right, top-right, top-left, 40 px from the edges.
  The caption takes the first corner whose box does not intersect the on-screen keep-clear
  rectangle (16 px padding). If every corner intersects, bottom-left stays; the sheets (A8)
  show it.
- The box shrinks to its text, up to 600 px. Title 40 px, caption 32 px, index 16 px.
- Corner choice needs the box height before layout; it is estimated from the caption length
  in a pure, tested function (26 characters per line, 42 px per line, 116 px fixed).
- The bottom progress bar stays.

### A5 Cards

- **Intro, 120 frames:** the series line and the film title. Nothing else.
  Series line (en): `Narrare · Local-first, AI-assisted writing`; de and fr follow in `copy.ts`.
- **Outro, 120 frames:** eyebrow (unchanged, localized: "The author decides."), the recipe's
  claim (at most 30 characters), the stand-in disclosure (unchanged).
- `Recipe.subtitle` and `OutroCopy.body` are removed; nothing renders them any more.
- "Live product demo" is not used: the films are recordings with a stand-in.

### A6 Visible operation, recorded in the page

- The existing `page.add_init_script` in `scripts/demo_video_cli.py` also installs two
  fixed elements outside the app root, `pointer-events: none`, above the app chrome. Owner
  decision, 2026-11-28: **NEUTRAL** — ink on paper, unobtrusive:
  - a 24×24 CSS-pixel arrow, fill `#1E1B16`, stroke `#F6F3ED` at 1.5 px, no shadow; its
    translation follows `pointermove` without a transition, so its tip is at the real pointer
    position; its inner SVG pulses to scale 0.88 for 160 ms, then returns over 80 ms;
  - a small key cap, bottom centre (32 px from the bottom), paper background at 96 % opacity,
    ink text at 22 px sans, a 1 px ink border at 35 % opacity, 6 px radius, 6×10 px padding;
    shown for 900 ms on `keydown` of a named key (Tab, Esc, Enter, F-keys, arrows,
    combinations); printable characters while typing are not shown.
- The recorder acts through real input only:
  - `click`: scroll into view, `mouse.move` to the centre in 16 steps with a 16 ms wait after
    each, 120 ms pause, click;
  - `type_text`: click, then `press_sequentially(text, delay=45)` — about 22 characters per second;
  - `press`: `keyboard.press(key)`.
- Honest by construction: the pointer is the session's real pointer position, the key cap a
  real key event. `docs/demos/README.md` says so next to the stand-in disclosure.

### A7 Recorder

`scripts/demo_video/recorder.py` replaces the three copies of `begin` / `end` / `hold` in
the packages. Behavioural contract (names are the builder's):

- `chapter(identifier, focus, ready=…, keep_clear=…)`, used as a context manager: waits for
  `ready` (default: the focus locator), marks the start, begins the pre-roll; on exit it
  waits 0.15 s if the last event was an action, then closes the chapter (A2) and records it
  with its copy, focus and keep-clear rectangle.
- On the handle: `hold(seconds)`, `click(locator, leaves=False)`, `type_text(locator, text)`,
  `press(key)`. Actions are `click`, `type_text` and `press`; `hold` is not. A leaving click
  snapshots focus and keep-clear before it runs, so a navigation cannot detach the locators
  before they are measured. The first action waits until the pre-roll has elapsed; it never
  fails. Packages call `expect(...)` directly.
- Outside a chapter the recorder offers the same four for actions that are performed but
  never shown (A2).
- Packages keep their own `expect(...)` assertions for readiness and effects.

### A8 Review sheets

After `validate_render` passes and before the file is published, `just demo-video` writes,
outside the repo, under `<system temp>/narrare-demo-video/<recipe id>/`:

- `overview.png`: the intro frame, one frame per chapter at 60 % of its length, the outro
  frame; three per row at 800×450, the width at which a README shows a film;
- `chapter-<clip id>-<chapter id>.png`: each of those chapter frames again at full size;
- `boundary-<n>-<clip id>-<chapter id>.png`: ten frames per second from 0.5 s before to 1.0 s
  after each chapter start; 4×4 tiles at 480×270;
- `action-<n>-<clip id>-<chapter id>.png`: five frames per second over each chapter's first
  1.6 s, the pre-roll and the first action; 4×2 tiles at 480×270;
- a table on stdout, one line per chapter: live s, held s, gap s (not shown), output s,
  characters, characters/s, camera mode.

The recipe's previous sheet directory is removed before a new set is written, so stale frames
cannot be mistaken for the current render. No text is burned into a sheet; the table names the
frames. It prints the directory. System `ffmpeg` makes the sheets: Remotion's bundled binary is
built without `select`, `tile` and `fps`. `ffmpeg` is therefore a prerequisite for review sheets
(not for publishing the MP4); if it is absent or a sheet fails, the film is still published and
the run says that the MP4 must be watched.

### A9 Removed

- The top-left title badge (`ClipContext`): it covered the app's header and repeated the title.
- The zen-mode ending of the continuation film — with stage 2's storyboard, which drops the
  chapter's F9 step.

### A10 Contract and tests

- `Chapter`: `freeze_from`, `keep_clear`, `camera`. `PlacedChapter` / `DemoChapter`:
  `live_frames`, `hold_frames`, `gap_frames`, `duration_frames`, `keep_clear`, `camera`.
  JSON carries `gapFrames`; clip placement sums output lengths.
- Defaults: `intro_frames=120`, `outro_frames=120`.
- Tests that change: `test_demo_video_manifest.py` (frame math, pace, limits, freeze),
  `test_demo_video_first_start.py` (four chapters), `test_demo_video_package.py` and
  `test_demo_video_writing_continuation.py` (chapter lists, recorder actions instead of
  `fill`, no zen), `test_demo_video_cli.py` (init script, sheets, unchanged publish order),
  `video/src/camera.test.ts` (still-during-action, cut mode, edge snap; existing cases stay).
- New tests: pace arithmetic, corner choice and box estimate, recorder pre-roll and
  navigation detection.

## Part B — The four films

Common frame: English; intro and outro as in A5; each film stands alone; the first chapter
of a film establishes where we are before any term is used; the last chapter holds the proof
for at least 2 s of live recording. Durations below are the pace minimum of A1 (title +
caption), rounded; typing may make a chapter longer. Captions show only what the frame shows.

### B1 Keep the good line — the AI proposes, the author decides

| # | Title · Caption | The viewer sees | Focus |
|---|---|---|---|
| 1 | The scene ends on a hook · Chapter 1 stops here: Maya wants to bring Lila home. (5.9 s) | the editor, last lines of chapter 1 | scene card |
| 2 | Ask for the next lines · Type a short instruction, then Continue writing. (5.6 s) | pointer to the field, `Continue in English with a relay beneath the station.` typed, click | instruction bar, whole and uncut |
| 3 | A ghost, not your text · The continuation arrives grey, outside your manuscript. (6.0 s) | the ghost streaming in below the prose; pointer resting on the Tab hint | ghost block with the hint |
| 4 | You decide · Tab accepts the ghost: now it is manuscript. (4.5 s) | key cap "Tab"; the ghost becomes manuscript text | same as 3, camera still |
| 5 | Saved with your scene · The accepted lines are in the chapter. Autosave does the rest. (6.2 s) | accepted lines and the footer "Automatically saved" | scene card with footer |

Outro claim: "You keep the final say." About 36 s.

### B2 From conversation to canon — the world of the book becomes a knowledge base

| # | Title · Caption | The viewer sees | Focus |
|---|---|---|---|
| 1 | The lore graph of your novel · Dead Signal's people, places and systems, connected. (6.1 s) | full frame, easing into the cluster around Dr. Maya Chen | cluster of nodes |
| 2 | Start a new entity · New entity, type Object: the assistant takes it from there. (5.9 s) | click New entity; click Object; start | panel |
| 3 | Answer three questions · Name, description, relation, in your own words. (5.3 s; typing makes it about 9 s) | three answers typed and sent, "The assistant is thinking …", a reply after each | panel |
| 4 | A proposal, not canon yet · Save opens the prefilled form. Nothing is stored until you confirm. (6.9 s) | the filled proposal card; click Save; the prefilled form; click Save entity | full frame; keep-clear: the form |
| 5 | It joins the lore graph · The new object, linked to Dr. Maya Chen. (5.0 s) | the new node beside Dr. Maya Chen, legible; payoff hold | new node and Dr. Maya Chen |

After Save entity the graph lays itself out again and fits all nodes. For the payoff the
package finds the new node and Dr. Maya Chen by their text and frames both, legibly —
through the graph's own pan and zoom controls, or through the camera (at most 1.75).

The three answers are typed as natural sentences — "A resonance transponder, an LC-89.",
"A relay for the station's pressure curve.", "It belongs to Dr. Maya Chen." — not in the
stand-in's marked syntax (`Entity name: …`), which no writer would type. The stand-in gains
an exact-match branch for these three sentences, as it did for the continuation instruction;
the marked syntax stays for the tests. Name, description and relation in the proposal are
unchanged.

Outro claim: "Answers become canon." About 41 s.

### B3 From first open to ready — no account, no key, your machine

| # | Title · Caption | The viewer sees | Focus |
|---|---|---|---|
| 1 | First open · No account, no key. Start from a demo or a blank book. (5.1 s) | the welcome page, easing onto the card with »Dead Signal«; click | that card |
| 2 | You shape the story · Pick a working style and a dramatic form. (4.8 s) | click The Architect (Plotter); click Classic three-act arc; Continue | structure cards |
| 3 | You set the AI's role · The silent fact-checker never writes unasked. (5.1 s) | click Silent archivist & fact-checker; strictness stays at Balanced, visible beside it; Continue | full frame; keep-clear: the role cards |
| 4 | Your library is ready · Dead Signal waits on the shelf, ready to write. (5.3 s) | the shelf with the book | book card |

The basis step and the provisioning page are passed through between chapters, unseen (A2).
Outro claim: "Your atelier is ready." About 29 s.

### B4 Keep the plot honest — planning that keeps the plot honest

The demo archive brings no planning data; everything below is created through the real UI
and needs no provider. That is why the consistency check is not in this film (see the note
under the table).

| # | Title · Caption | The viewer sees | Focus |
|---|---|---|---|
| 1 | Your chapters as cards · Seven chapters in the stages of the structure you chose. (5.9 s) | the storyboard: chapters 1–2 in setup, 3–5 in confrontation, 6–7 in resolution; pointer to chapter 1 | full frame; keep-clear: the stage columns |
| 2 | Switch the structure · Pick another structure: Narrare remaps every chapter. (5.8 s) | click Hero's Journey, Apply remap, the preview dialog, Apply; the cards move | full frame; keep-clear: the remap dialog |
| 3 | Plan a scene · Conflict and resolution, typed before the first word. (5.1 s, typing makes it longer) | Add a scene to chapter 1, twice; Edit the scene; Conflict and Resolution typed; Save changes; Save scenes | drill-in dock |
| 4 | The chain shows the gap · Scenes without conflict or resolution show as idling. (5.9 s) | the Causality strip: scene 1 —Forces→ scene 2, the idling count; payoff hold | strip |

The strip's link is positional: a caption must not say the link is derived from the
scenes' content.

**No consistency check in this film.** The stand-in's check reads manuscript prose only and
reports, on `dead-signal` as imported, `Scene: 1 vs. 2 vs. 3` and `Level: 4 vs. 3` — scene
headings and "Level" phrases, not contradictions. A film that names a contradiction needs a
stand-in that ignores such tokens and a typed contradiction first. Later batch.

The package's first capture is a dry run for one question: is the strip's label text at
least 24 px on the 1080p frame, judged on the overview sheet at full size? If the page view
is below that, the camera zooms onto the strip block. Chapter 4 is mandatory; if neither
framing is legible, the film is not published in this batch. There is no other outro claim.

Outro claim: "Gaps show before you write." About 35 s.

## Part C — The skill

- **Home and name:** `.agents/skills/recording-demo-videos/SKILL.md`, first-party, listed
  beside `remediate-review` in `THIRD-PARTY-NOTICES.md`.
- **Description** (third person, triggers only): "Use when adding or changing a demo-video
  package or recipe under scripts/demo_video/ or docs/demos/, when just demo-video fails on
  a timeline or caption error, or when a rendered demo video must be checked before it is
  published."
- **Body, under 500 words:** the core principle (a first-time viewer must see the operation,
  have time to read, and see the proof; the tool guarantees the second, the author owns the
  other two); a workflow checklist (name the difference → write the chapters with the
  recorder → `just demo-video` → read the sheets → watch once); the story contract with
  required slots (one difference per film, at most six chapters, block-level focus, first
  chapter establishes, last chapter holds the proof, caption shows only what the frame
  shows); what the tool already guarantees; the mistakes of the review with their fixes; one
  example, the reworked `writing_continuation.py`.
- **No document per film.** The package code is the storyboard.
- **RED / GREEN, as for code:** RED is the review above plus a fresh run — a subagent that
  has only `docs/demos/README.md` and the reworked tool is asked for a film of the next
  batch (zen mode); its result is recorded. GREEN is a fresh subagent with the skill doing
  the same; the sheets pass and the acceptance list below holds. Neither run is committed:
  their recorded results are the evidence, and a zen film arrives through the normal flow.
- **Pointer:** `docs/demos/README.md`, "Add a feature", step one: load the skill. `AGENTS.md`
  is unchanged.

## Governance budget (spec §8)

This design adds no rule, registry, hook, required field, check script, `just` recipe or
mandatory document. The skill is guidance loaded on demand and demands no document.

One new behaviour inside the existing tool refuses output, so it is reported in the §8 form:

**Pace hold and caption limits** (`build_video_props`)

1. *Failure prevented:* a caption faster than a first-time viewer can read. Of the 17
   captions reviewed, 15 ran above 20 characters per second and two above 50.
2. *Effort per change:* none for product changes. Per demo-video change, one failed run that
   names the chapter, fixed by shortening a caption or letting a moment last longer.
3. *Cheaper alternative:* none that types or generation give — reading speed is invisible to
   the compiler, and a lint on caption length alone would miss short moments. Placing it in
   the validation that already runs adds no script.

The product owner's approval of this design is the explicit approval §8 asks for.

Owner decision, 2026-11-28: extend the existing Dependabot updater and nightly `pnpm audit` to
the standalone `video/` workspace, with the root entry's schedule/cooldown/grouping/commit shape
and an additional `pnpm --dir video audit --audit-level high` step. Normal CI events also run a no-path-filter `video-check` job (standalone frozen install plus
`just video-check`), because a
path-filtered required check is a pending-check trap. The root workspace does not change. This
adds no new rule or gate type; Task 5b implements and documents it.

## Verification

- **Unit:** the tests listed in A10, green under `just video-check`, `just check` and
  `just test-file` for the files touched.
- **Real runs:** `just demo-video --recipe` for the four recipes. The printed table is read;
  every sheet is opened; each MP4 is watched once. A gate counts only when its output was
  read.
- **Acceptance, per film, each item checkable on the sheets:**
  1. No chapter above 15 characters/s; no hold above 3 s.
  2. No blank or half-loaded frame in any boundary strip.
  3. The caption box does not touch the chapter's keep-clear rectangle in any overview frame, except where every corner is blocked (the entity handover), where bottom-left stays by design.
  4. The pointer is on the control in every action frame; typed text is readable; the key cap
     shows for Tab.
  5. Nothing is half-cut at a frame edge inside the focused block.
  6. The last chapter shows the proof for at least 2 s of live recording.
  7. Length at most 45 s (stage 2; stage 1 is accepted on items 1–5 and on the sheets of its
     three re-rendered films).
- **Planning film:** the first capture is the dry run of B4; its result and, if needed, the fallback are recorded.
- **Skill:** RED and GREEN as in Part C, with the recorded outputs.
- **Independent review** before any commit (`AGENTS.md`).

## Stages

Built in three stages, each green on its own and reviewable as one pull request:

1. **Pipeline:** A1–A10, and the three existing packages ported to the recorder with their
   copy unchanged (holds grow until the pace table passes). Two pull requests: the capture
   side, then the render side and the pace. With the old copy the films run 46–48 s; the 45 s
   limit is stage 2's acceptance. The interview's answers stay entered with `fill` until
   stage 2's natural sentences, so the stand-in's marked syntax is never shown as typed
   text. Before the stage starts, the pipeline work that is uncommitted on the branch must
   have landed.
2. **Films:** the storyboards of Part B, the planning film's dry run, the README links.
3. **Skill:** Part C.

## Risks

- **Planning film:** the demo archive has no planning data; whether the Causality strip reads well at embed size is known only after the first capture (fallback in B4).
- **Remotion hold:** freezing a frame across per-chapter sequences is new in the renderer; it
  is the first thing built in stage 1.
- **Fake-page tests:** visible typing and pointer steps change what the package tests' fake
  pages must record.
- **Length creep:** B2 is at about 41 s, B4 at 35 s; one more chapter in either breaks the
  45 s anti-goal. Typing at 22 characters/s sets the length of the chapters that type.

## Left to the builder

- Recorder API names and module layout within the contract of A7.
- How the renderer realises hold and freeze, given the props contract of A10 and
  `validate_render`.
- How the sheets are produced, within A8's constraints.
- The pointer's and key cap's look is fixed by the owner's NEUTRAL decision in A6; the builder
  implements those values and does not design a variant.
- German and French wording of the series line.
- Selectors for the new flows, taken from the existing E2E tests.
- Test names and structure.

## Calls to check

Mine, not the product owner's, each easy to overturn:

1. Intro 4 s with the series line and title only; subtitle dropped. Outro 4 s; body dropped.
2. 15 characters/s, 0.8 s look, hold at most 3 s; captions at most 32 and 90 characters.
3. Navigation footage frozen out; chapters start when the screen is ready.
4. Camera only in the pre-roll, cut after navigation, 6 % edge snap.
5. Caption chooses its corner; type grows from 34/26 to 40/32 px.
6. Title badge and zen ending removed.
7. Pointer, typing and key caps recorded in the page.
8. first-start: four chapters; basis and provisioning passed through unseen.
9. first-start: the silent fact-checker is picked although the page recommends another role;
   the caption gives the reason. Alternative: pick the recommended role.
10. Entity interview: five chapters; the prefilled form is shown inside the proposal chapter;
    the payoff is the new node in the graph.
11. No separate `just video-review`; the checks live in `just demo-video`.
12. The skill is written last, against the reworked films as its example.
13. README sections link their film — based on the assumption that first-time viewers read the README.
14. Planning film titled "Keep the plot honest": four chapters, without the consistency check,
    although the approved list named it (reason in B4).
15. The interview's answers are typed as natural sentences, and the stand-in learns exactly
    those three (B2).
16. The skill's test runs are recorded, not committed; no fifth film on this branch.
17. The planning film's strip chapter is mandatory; without a legible strip there is no film.
18. The continuation film's caption names Tab only. Esc is not shown, so it is not claimed.
19. A chapter is live until the package closes it, 0.15 s after its last action; the time up
    to the next chapter is a freeze and is never navigation footage.

## Found on the way

Not part of this work; candidates for a follow-up issue each:

- The stand-in consistency provider (`app/kernel/llm/fake.py`, `_findings_answer`) reports
  `Scene: 1 vs. 2 vs. 3` and `Level: 4 vs. 3` on `dead-signal`: scene headings and "Level"
  phrases pass its name–number pattern. Any later consistency-check film depends on it.
- The interview stand-in understands only marked lines (`Entity name: …`, `Description: …`,
  `Relation: … | connected to`). Shown as typed text, that syntax misrepresents the product;
  call 15 avoids it with three exact sentences.
- The reviewed first-start film picks a role the page does not mark as recommended and says
  nothing about it (B3, call 9).

## Approval

Approved by the product owner on 2026-11-27: scope, the pipeline (Part A), the four films
(Part B), the skill (Part C), and calls 1–19 as listed.

## Owner exceptions (2026-11-29)

Six decisions against this design were put to the product owner and accepted on
2026-11-29 during Stage 2. They are exceptions, not new rules.

- **B2 length.** With the approved Part B2 copy, the natural typed answers and the 0.4 s
  thinking beat, the interview film renders at about 47 s (1415 frames after the review's transcript
  scrolls), not ≤45 s. The owner accepted the length as an explicit exception; the captions, holds and thinking beat stay
  unchanged, and every other timing and visual rule still applies.
- **B1 camera framing and the writing layout (2026-11-29).** The review and acceptance
  chapters render full frame, with the ghost as the caption's keep-clear, so the page-bottom
  band that carries the real Tab cap and the acceptance stays inside the shot; the camera
  stays still between them. The underlying product layout was corrected too (Lane B): the
  editor's scrolling stage no longer stretches the scene paper to the stage height, so a long
  scene's last line scrolls fully above the floating instruction bar.
- **B1 prompt field (2026-11-29).** The owner authorised the bounded Lane B correction that
  makes the writing prompt's field a two-row wrapping textarea, so the pinned 53-character
  instruction is visible whole at once. Enter submits, Shift+Enter adds a newline, and the
  existing bound and error face stay.
- **B2 full-frame cluster (2026-11-29).** The owner accepted the full-frame lore graph as an
  explicit exception to B2 row 1's "easing into the cluster": the four-node union is wider
  than the camera's zoom threshold, and the cluster stays fully visible without a crop.
- **B4 positional Forces link (2026-11-29).** The owner accepted the positional `Forces`
  link at about 16.6 px as an explicit exception to the 24 px label bar. The strip's scene
  labels remain about 24 px; the link's meaning is positional and no caption claims content.
- **B4 legibility and the bounded crop.** The first B4 capture measured the Causality strip
  at 19.5 px on the 1080p frame (13 px CSS at a 1.5 device scale) at camera scale 1.0 in
  both approved framings: the strip block is 1152 CSS px wide, and `targetFor` only zooms a
  focus narrower than 58 % of the frame. The owner authorised a bounded, package-local
  1.23x zoom/crop for the Causality chapter only, with unit tests and independent review, to
  bring its labels to about 24 px. It is not a new camera system and is not generalised to
  other chapters or films.
