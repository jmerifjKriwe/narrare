# Demo videos for first-time viewers, stage 2 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** Approved by the owner 2026-11-29 and landed by Task 0. The owner exceptions at the end record the six decisions accepted on 2026-11-29.

**Goal:** Deliver four self-sufficient English first-time-viewer films — Keep the good line, From conversation to canon, From first open to ready, and Keep the plot honest — and link each one from its root README feature section.

**Architecture:** Reuse the finished Stage-1 recorder, paint alignment, manifest, Remotion renderer, timing validation, CI and review-sheet contracts unchanged. Rewrite the three existing capture packages to the approved Part B storyboards, add one deterministic planning package, and add only the approved exact-match provider-boundary branch for the entity interview. Real captures run through the real browser, API and Postgres; only LLM/embedding providers are stand-ins.

**Tech Stack:** Python 3.14, Playwright sync, pytest, pyright, Ruff; Remotion 4.0.540, TypeScript, Vitest; system `ffmpeg` and Pillow for the existing paint alignment and review sheets.

**Spec:** [`docs/superpowers/specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md`](../specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md), Part B and Verification.

**Stage-1 record:** [`docs/superpowers/plans/2026-11-27-narrare-demo-videos-stage-1-pipeline.md`](./2026-11-27-narrare-demo-videos-stage-1-pipeline.md). Baseline: `feat/maintainer-demo-video`, `ec8f53efed0ba16b270b7ef21d4f9343f503e3ec`, clean tree.

## Scope and expected effort difference

This is maintainer/developer-only demo tooling, not Frontend/UI lane work: it adds no product surface. The approved design already exists; this plan is the remaining design/plan artifact. Implementation and review are subagent-driven, with one implementer and one independent reviewer per task and one whole-branch review.

Stage 1 rebuilt shared capture and render machinery across Python and TypeScript and needed repeated alignment/shutdown proof rounds. **Stage 2 is expected to be materially smaller:** three existing package storyboards, one new planning package, one exact fake-provider branch, four generated film/suggestion pairs, and two small README updates. There is no planned
alignment, manifest, renderer, timing, CI or review-sheet change; the recorder gains one
resting-pointer gesture (`move_pointer`/`place_pointer`) because both packages duplicated
it; no new `just` recipe, check script, dependency or review tool; and no repeated three-run alignment campaign. The only pre-implementation experiment is one planning-film capture, with at most one existing-camera fallback render. Each finished film gets one real render unless a finding requires an affected-film rerun.

A pipeline change is an exception, not a task: it requires a reproduced failure tied to an approved storyboard, the smallest package-level or contract fix, and explicit coordinator review before implementation. Do not redesign a working contract to make a package prettier.

## Tooling Route and Proof

- **Rule:** `docs/_shared/CONSTRAINTS.md:11-19` explicitly includes demo tooling in the maintainer/developer-only exception: it owes unit or integration tests, never an E2E. The two-lane Frontend/UI protocol does not apply because this work adds no product surface.
- **Design and plan:** the approved spec above and this document.
- **Review:** independent task reviews plus one whole-branch review before the local Stage-2 result is reported.
- **Required proof:** unit/integration tests for touched code; `just check` / `just video-check` as applicable; and, for each film, a real `just demo-video --recipe` run with the timing table read, every review sheet opened and the MP4 watched once. The planning film's first capture is its dry run.

## Roles and Gates

- **Coordinator:** routes the work, dispatches each role with an explicit locally chosen model, keeps evidence and makes the final integration decision; does not implement inline.
- **Implementer — demo-video package agent:** owns one task's code, tests, generated assets and evidence, and runs that task's gates before review.
- **Independent Reviewer — read-only review agent:** reads the whole task diff and evidence before any commit, edits nothing, and returns one consolidated finding set. A fresh reviewer repeats this for the whole Stage-2 diff.
- **Research / builder check:** use the explore/general research seat and the reviewer/implementer check seat respectively; neither changes product code during planning.

## Global Constraints

- English code, tests and developer documentation; the four bundled films use the English UI. No German or French film renders.
- No product UI, API, schema, migration or prompt-template change, with one owner-approved exception: the bounded Lane B writing corrections: the editor layout that lets a long scene's last line scroll clear of the floating prompt bar (`EditorColumn` `self-start` + `min-h-[max(780px,100%)]`, its unit test and one Writing E2E check) and the prompt field that shows the pinned instruction whole (a two-row wrapping field, its unit test and the same E2E leg) — owner decisions 2026-11-29. The canonical `dead-signal` archive stays unchanged. The only provider change is the B2 exact-match branch in `app/kernel/llm/fake.py`.
- Real browser, real API and real Postgres against the CLI's isolated throwaway database. Fakes exist only at the LLM/embedding provider boundary. Never attach to an existing stack; run one stack at a time. Cleanup is scoped: never a global `pkill`/`killall` (it reaches every worktree on the machine); stop only this run's Stack-owned process group, or the process listening on this worktree's configured API/WEB ports.
- Output: 1920×1080, 30 fps, H.264. Caption-only guidance; no voice-over, music, stock footage or extra overlays. Publish only after the existing metadata validation; a failed run leaves the previous MP4 untouched.
- Reading: `need = ceil((len(title) + len(caption)) / 15 * fps + 0.8 * fps)`. Output is the longer of needed and live frames. Hold ≤ 3 s and ≤ live frames; a recording is never cut. Title ≤ 32 characters, caption ≤ 90, film/outro title ≤ 30, intro eyebrow ≤ 45.
- Every film is ≤ 45 s. Its last chapter shows the proof for ≥ 2 s of live recording. Captions claim only what their frames show.
- Chapters: ready content must be visible and painted in the captured video. Keep raw chapters contiguous. Non-navigation actions close 0.15 s after the last action; `leaves=True` closes at the click, with the existing outgoing paint marker when needed. Gap > 0.6 s means navigation and a camera cut.
- Camera: 1.2 s eased pre-roll, 0.8 s cut pre-roll; 18-frame cubic ease; still after pre-roll; 6 % edge snap; existing scale clamp ≤ 1.75. No camera move during an action.
- Caption: keep-clear is the focus or the package-named block; corners bottom-left → bottom-right → top-right → top-left; 40 px edge inset; 16 px padding; max width 600 px; title 40 px, caption 32 px, index 16 px. Bottom-left remains only when every corner is blocked, and the sheets must show it.
- Cards: 120-frame intro with series line and film title; 120-frame outro with eyebrow, claim and stand-in disclosure. No subtitle, outro body, title badge or zen ending.
- Visible operation: reuse the NEUTRAL pointer/key-cap contract and real input only — 16 pointer steps of 16 ms, 120 ms pause, typing at 45 ms/character, named-key cap for 900 ms. No renderer-drawn event illustrations.
- Review evidence: read the timing table, open every overview/chapter/action/boundary sheet, and watch each MP4 once. A gate counts only when its output is read. Raw WebM, props, staging and review evidence stay out of the commit.
- Reuse existing package tests and `demo_video_fakes.py`. Demo tooling owes its own unit/integration proof under the standing tool-testing rule.
- Commits: conventional hidden types for tooling/tests/development docs; the root README link commit is `docs` with a real `User-visible:` line. Every agent commit ends with `Assisted-by: OpenCode (<model>)` via `--trailer`. No `--no-verify`, force push, commit pipe or commit before review is green.
- Concrete model pins stay in local dispatch configuration, never in this shared plan. Every dispatch names its implementer/reviewer model explicitly. The reviewer is read-only and does not edit, stage, commit or push.
- Keep all work local; no push, PR or merge until the owner explicitly authorises publication. The SDD ledger/evidence lives in the session-stable main checkout, not this worktree; temporary spike evidence lives under `/tmp/opencode/`.
- Stage 3's `recording-demo-videos` skill is out of scope until all Stage-2 films, links and reviews are green.

## Existing Contracts to Reuse

- `Recorder(page, copy, *, clock=...)`, `chapter(id, focus, ready=..., keep_clear=..., scroll=...)`, and handle/outside actions `hold`, `click(..., leaves=False)`, `type_text`, `press`; `clip(...)` returns contiguous chapters with `freeze_from`.
- `Focus`, `Chapter`, `PaintMarker`, `Clip`; `focus_for_locator`, `paint_marker`, `viewport_marker`, `band_marker`; `align_marked_clip` remains the only paint-alignment path.
- `build_video_props`, `reading_frames`, `hold_frames`, `validate_render`, `write_promotion_suggestions`; the renderer's `chapterWindows`/`sourceOffset` freeze contract.
- `just demo-video` writes the timing table and review sheets under `<system temp>/narrare-demo-video/<recipe id>/`; marked captures require system `ffmpeg`.
- Package shape: `capture(page, api, novel_id, locale) -> Clip`; clip id equals package name; recipe package order equals clip order.

## Film Map and Timing Budget

Retain the three existing recipe IDs, package names and output filenames. Their film titles and B1/B3 outro claims are already correct at the baseline. B2's omitted outro intentionally resolves to `Answers become canon.`.

| Film | Recipe / package | Output | Chapter IDs | Approximate target |
|---|---|---|---|---:|
| Keep the good line | `writing-continuation.json` / `writing_continuation` | `assets/video/writing-continuation.mp4` | `open, ask, review, accept, saved` | 36 s |
| From conversation to canon | `entity-interview.json` / `entity_interview` | `assets/video/entity-interview.mp4` | `graph, start, answers, review, saved` | ≈ 42 s |
| From first open to ready | `first-start.json` / `first_start` | `assets/video/first-start.mp4` | `welcome, structure, ai_rules, library` | 29 s |
| Keep the plot honest | `keep-the-plot-honest.json` / `plot_planning` | `assets/video/keep-the-plot-honest.mp4` | `storyboard, remap, scene_plan, causality` | 35 s |

The targets include the two 4 s cards. For tests, the minimum live floor is `max(need_frames / (2 * fps), need_frames / fps - 3.0, 2.0 for the final proof)`; this enforces both hold bounds. Package tests assert `build_video_props(...).total_frames <= 45 * fps`; real timing tables remain authoritative because typing, API and layout latency can lengthen a chapter.

## File Map

| File | Responsibility / Stage-2 change |
|---|---|
| `scripts/demo_video/packages/writing_continuation.py` | B1 five-chapter storyboard; remove F9/zen; retain recorder pattern |
| `app/kernel/tests/test_demo_video_writing_continuation.py` | Exact B1 copy/actions/focus/timing/no-zen proof |
| `scripts/demo_video/packages/entity_interview.py` | B2 five-chapter storyboard; natural typed answers; proposal/form/payoff |
| `app/kernel/tests/test_demo_video_package.py` | Exact B2 flow, no `fill`, five chapters, save confirmation and suggestion proof |
| `app/kernel/llm/fake.py` | One exact-match branch for the three approved natural sentences |
| `app/kernel/tests/test_fake_provider.py` | Exact cumulative matches, 0.4 s thinking delay, near-miss fallback and unchanged proposal fields |
| `scripts/demo_video/packages/first_start.py` | B3 four narrated chapters; basis/provisioning unseen; reduced marker set |
| `app/kernel/tests/test_demo_video_first_start.py` | Hidden-step, marker, copy, timing and setup-refusal proof |
| `scripts/demo_video/packages/plot_planning.py` | New B4 deterministic real-UI planning capture |
| `app/kernel/tests/test_demo_video_plot_planning.py` | Exact B4 flow, focuses, no-provider and timing proof |
| `docs/demos/keep-the-plot-honest.json` | New English B4 recipe and explicit outro claim |
| `docs/demos/{writing-continuation,entity-interview,first-start}.json` | Read-only verification; retain current IDs/titles/outputs/setup/outros |
| `assets/video/*.mp4`, `assets/video/*.suggestions.json` | Regenerated outputs; B2 keeps one `review-required` entity, the other reports stay empty |
| `README.md` | Four feature-section film links; remove stale “live demo” wording |
| `docs/demos/README.md` | Accurate four-film list, run command and stand-in/planning notes; no Stage-3 skill pointer |

No file under `scripts/demo_video/recorder.py`, `alignment.py`, `review.py`, `scripts/demo_video_manifest.py`, `scripts/demo_video_cli.py`, `video/`, `.github/` or `justfile` is planned to change.

## Review Focus

1. **A near-miss interview sentence triggers the demo branch.** B2 must match only the three exact sentences and preserve existing fallback behavior. — Task 2 fake-provider tests.
2. **Hidden setup/navigation footage becomes visible or a chapter starts on a shell.** B3's four chapter boundaries and outgoing holds must stay painted. — Task 4 marker tests and boundary sheets.
3. **The Causality strip is deterministic but unreadable.** B4 must measure ≥ 24 px source-frame label text and remain legible at README embed size, using only the existing camera if needed. — Task 1 spike and Task 5 final sheets.
4. **A caption outruns its proof or the camera cuts the proof off.** Every film needs readable copy, intact focused blocks, a visible operation and ≥ 2 s live final proof. — Each film's package test plus full sheet review.
5. **Typing/remap latency pushes a film past 45 s or forces an illegal hold.** Each package test pins `total_frames <= 1350`; each real table proves pace/hold/length. — Tasks 2–5.

---

### Task 0: Owner approval, baseline and plan landing

**Files:** this plan only; no product code.

- [ ] **Step 1: Confirm the gate**
  Record owner approval, the fresh builder-check result and the tool-testing route cited above. If approval is still open, stop; do not move or execute the plan.

- [ ] **Step 2: Recheck the baseline**
  Run `git status --short --branch` and `git rev-parse HEAD`.
  Expected: clean `feat/maintainer-demo-video` at `ec8f53efe` or a coordinator-recorded descendant with no unrelated work.

- [ ] **Step 3: Check out a non-busy workspace**
  Use `session.list`; if another session is editing this checkout, move implementation to a worktree before Task 1. Keep the SDD ledger in the main checkout.

- [ ] **Step 4: Move, do not copy, the approved plan**

```bash
mv /home/kiesow/.opencode/plan/2026-11-29-narrare-demo-videos-stage-2-films.md docs/superpowers/plans/2026-11-29-narrare-demo-videos-stage-2-films.md
git add docs/superpowers/plans/2026-11-29-narrare-demo-videos-stage-2-films.md
git commit -m "chore(plan): plan the four first-time-viewer demo films" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
git status --short
```

- [ ] **Step 5: Review**
  Independent reviewer confirms the moved plan matches the approved external artifact and the builder check is closed. No implementation starts before this is green.

### Task 1: Planning-film spike — prove the one real unknown

**Files:**
- Temporary, uncommitted: `scripts/demo_video/packages/plot_planning.py`
- Temporary, uncommitted: `docs/demos/keep-the-plot-honest.json`
- Evidence, outside the repository: `/tmp/opencode/narrare-stage2-planning-spike/`

**Interfaces:**
- Consumes: the real UI/API/Postgres stack, existing `Recorder`, focus/camera and review sheets.
- Produces: a recorded go/no-go decision for Task 5 — the seeded setup path, exact selectors/readiness points, action timings, marker needs, strip focus/scale and measured label size. No durable package code and no commit.

- [ ] **Step 1: Build only the throwaway path to the Causality strip**
  Use the existing seeded `dead-signal` recipe shape (`setup:false`); the CLI's real `/api/setup` import already supplies the seven-chapter book and planning APIs. Drive the real storyboard, Hero's Journey remap, two scene additions, scene edit/save and Causality strip through real input. Do not invent planning rows, perform a second setup or call providers directly.

- [ ] **Step 2: Capture the strip with the existing recorder/camera contract**
  Record a minimal temporary film whose final chapter focuses the Causality strip block and holds it for 3 s. Run `just demo-video --recipe docs/demos/keep-the-plot-honest.json` once. Read the timing table and open `overview.png`, the full-size `chapter-keep-the-plot-honest-causality.png`, and its action/boundary sheets.

- [ ] **Step 3: Apply the approved fallback only if measured**
  Record the strip label's pixel height on the 1080p source frame and judge the overview at native sheet size. First focus the smallest existing common wrapper, `causality-subline.locator("..")`, which contains both the track and count chips. If it is below 24 px or not legible at README width, compute a package-local normalized union of the `causality-subline` and `causality-track` boxes and apply it to the returned causality chapter with `dataclasses.replace`; the existing camera still enforces ≤ 1.75. Rerun once. If it is still unreadable, stop: B4 chapter 4 is mandatory and the film cannot publish. Return the measured failure to the coordinator/owner; do not add a renderer feature, CV dependency or new review tool.

- [ ] **Step 4: Record the decision**
  Save the table, sheet paths, seeded setup path, exact stable selectors, readiness/effect assertions, action durations, marker set, focus rectangle/scale, the observed planning-scene/gap count, pointer continuity into the remap and legibility result under `/tmp/opencode/narrare-stage2-planning-spike/`. State whether any existing contract actually failed; “would be nicer” is not a failure.

- [ ] **Step 5: Remove the throwaway**
  Delete the temporary package, recipe, generated B4 MP4 and suggestions file. Run `git status --short`; only the approved plan-landing state may remain.

- [ ] **Step 6: Review the spike**
  Independent reviewer reads the decision record and the actual sheets, confirms the strip question is answered, and records whether any concrete pipeline/tooling change is justified. Task 2 does not start until this go/no-go is recorded. The approved spike exception means no unit tests or durable code are required for the throwaway.

### Task 2: From conversation to canon — natural answers, confirmed canon

**Files:**
- Modify: `scripts/demo_video/packages/entity_interview.py`
- Modify: `app/kernel/tests/test_demo_video_package.py`
- Modify: `app/kernel/llm/fake.py`
- Modify: `app/kernel/tests/test_fake_provider.py`
- Regenerate: `assets/video/entity-interview.mp4`, `assets/video/entity-interview.suggestions.json`
- Verify only: `docs/demos/entity-interview.json`

**Interfaces:**
- Consumes: `Recorder`, existing entity-interview UI, existing graph/save APIs, the new exact fake branch.
- Produces: five chapters `graph, start, answers, review, saved`; one unchanged `Resonance Transponder LC-89` suggestion related to `Dr. Maya Chen`; no canonical demo edit.

- [ ] **Step 1: Write the failing package and provider tests**
  Pin the exact English Part-B copy and chapter order. Assert three `type_text` events at delay 45 and no `fill` event, using exactly:
  `A resonance transponder, an LC-89.`
  `A relay for the station's pressure curve.`
  `It belongs to Dr. Maya Chen.`
  For each Send, pin `entity-interview-transcript` showing the exact status text `The assistant is thinking ...` before the proposal update; model that state in the package fake's send hook. Pin the three English replies exactly: `Noted. What does it do or open?`, `Noted. Who made or owns it?`, `Noted. Where did it begin?`, and assert the German fallback `Notiert.` never appears. The fake branch must produce the existing slots unchanged: name `Resonance Transponder LC-89`, content `A relay that responds to the station's pressure curve.`, and relation `Dr. Maya Chen` / `connected to`. Assert `graph` eases from full frame onto the one-hop Dr. Maya Chen cluster (`ARIA (Autonomous Response and Intelligence Algorithm)`, `Director Kavic`, `Dr. Lila Chen` and `Nevada Tiefraumarray`) and pin the four-node union arithmetic applied to the returned chapter, `start` begins on the graph with `graph-new-entity` ready and shows that click before Object/Start, `review` has full-frame focus plus the prefilled-form keep-clear, `Save` is a normal click, and `Save entity` is the only leaving click. Assert the prefilled form before it, the dossier close through `entity-dossier` / `Close dossier`, `reset-view` restoring the current-canvas fit, and the saved chapter waiting for both named graph nodes. Pin live minima `graph 3.1`, `start 3.0`, `answers 2.7`, `review 3.5`, `saved 2.5` s, the package-local two-node focus union arithmetic on the returned `saved` chapter, the unchanged suggestion and `total_frames <= 1350`. Retain the existing de/fr UI-copy support with the same five chapter IDs, but add no de/fr film; the three typed sentences remain the approved English provider-boundary contract, as the old marked lines were. Provider tests use cumulative interview prompts, match each whole answer line exactly (never a substring), pin all three slot updates, and prove `DEMO_INTERVIEW_THINKING_SECONDS = 0.4` is awaited once per turn whose newest answer is exact (not once per historical line), and never for a near-miss or the marked-line path. Keep the marked-line test behavior unchanged.

- [ ] **Step 2: Run the tests to verify they fail**
  Run `just test-file app/kernel/tests/test_demo_video_package.py` and `just test-file app/kernel/tests/test_fake_provider.py`.
  Expected: FAIL — the package still calls `fill`, has six chapters, and the fake lacks the natural-sentence branch.

- [ ] **Step 3: Implement the five-chapter package and one fake branch**
  Keep the current graph/start/review/saved holds and API read-back. Before the `graph` chapter, locate the four cluster node cards, measure their package-local normalized union, and after `recorder.clip` apply it as both `graph.focus` and `graph.keep_clear` with `dataclasses.replace`. Start the `start` chapter on the graph with `ready=graph-new-entity`, move the New entity click inside it, then wait for the panel before Object/Start; the panel focus is measured at chapter exit as before. In `answers`, replace each `fill` + 1.6 s hold with natural `type_text`, a full-value assertion, Send, an exact visible thinking-state assertion and the existing proposal-effect assertion. Typing, the provider-boundary thinking delay and real response waits supply the live time. Merge `handover` into `review`: full-frame focus, `keep_clear=entity-create-dialog`, click `entity-interview-save`, assert the prefilled form, then click `entity-create-save` with the existing outgoing paint marker. Between chapters, close the opened dossier through `entity-dossier` / `Close dossier`, click `reset-view`, and wait for `graph-page` plus the `graph-node` cards containing Dr. Maya Chen and Resonance Transponder LC-89. Measure both node boxes, normalize their union with a package-local helper, and apply it to the returned `saved` chapter with `dataclasses.replace`; the existing camera enforces ≤ 1.75. If the pair is not legible in the saved sheet, use the graph's existing zoom/pan controls before the chapter and recompute the union; do not fake graph state or change the shared focus/recorder contract. Add only the approved whole-line exact-match branch before the existing marked-line parser, preserving cumulative interview slots and returning the three pinned English next-question replies. Because the fake path is otherwise synchronous, that branch awaits `DEMO_INTERVIEW_THINKING_SECONDS = 0.4` once before yielding a turn whose newest answer is exact; unit tests pin the delay without sleeping in real time or charging historical lines again. Marked and near-miss paths do not gain it. Do not alter UI or API.

- [ ] **Step 4: Run the scoped checks**
  Run the two test commands again, then `just check` and `git diff --check`.
  Expected: PASS; no product UI/API/schema/prompt file changed.

- [ ] **Step 5: Render and read the film**
  Run `just demo-video --recipe docs/demos/entity-interview.json`.
  Read the table and every overview/chapter/action/boundary sheet; watch the MP4 once. Verify: the graph eases onto the Dr. Maya Chen cluster, the New entity pointer/click is visible, each Send shows the thinking state and the pinned English next question, natural sentences are readable, no marked syntax or `Notiert.` appears, nothing is stored before Save entity, both payoff nodes are legible, final live proof ≥ 2 s, pace/hold limits pass, and total ≤ 45 s. The merged `review` may use bottom-left only if the form blocks all four corners; the sheets must show that exception.

- [ ] **Step 6: Independent review and fix round**
  Reviewer reads the whole task diff, fake tests, timing table, sheets and MP4. Fix every Important/Nit finding in this task; rerun the affected tests and this film's render if capture behavior changed.

- [ ] **Step 7: Commit after green review**

```bash
git add scripts/demo_video/packages/entity_interview.py app/kernel/tests/test_demo_video_package.py app/kernel/llm/fake.py app/kernel/tests/test_fake_provider.py assets/video/entity-interview.mp4 assets/video/entity-interview.suggestions.json
git commit -m "chore(tooling): record natural entity answers and confirmed canon" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
git status --short
```

### Task 3: Keep the good line — proposal, acceptance, autosave

**Files:**
- Modify: `scripts/demo_video/packages/writing_continuation.py`
- Modify: `app/kernel/tests/test_demo_video_writing_continuation.py`
- Regenerate: `assets/video/writing-continuation.mp4`, `assets/video/writing-continuation.suggestions.json`
- Verify only: `docs/demos/writing-continuation.json`

**Interfaces:**
- Consumes: `Recorder`, the existing exact continuation instruction/stand-in, editor/ghost/autosave UI.
- Produces: five chapters `open, ask, review, accept, saved`; no suggestion; no F9/zen action.

- [ ] **Step 1: Write the failing package test**
  Pin the exact B1 title/caption table and chapter order. Assert the instruction is typed with `type_text(..., 45)`, Continue writing is clicked, a real `mouse-move` rests on the `Accept suggestion` / Tab hint without clicking it, Tab is pressed for acceptance, no F9 key or zen assertion occurs, `accept.focus == review.focus` and `accept.keep_clear == review.keep_clear` so the camera/caption stay still, and both `open` and `saved` focus the editor `<article>` containing the scene card and autosave footer. Pin live minima `open 3.0`, `ask 2.8`, `review 3.0`, `accept 2.2`, `saved 3.2` s and `total_frames <= 1350`.

- [ ] **Step 2: Run it to verify it fails**
  Run `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`.
  Expected: FAIL — old copy and the F9/zen ending remain.

- [ ] **Step 3: Rewrite the storyboard on the existing recorder**
  Keep the current ask/review/accept holds and raise `open` from 2.9 s to 3.0 s. Replace the copy with Part B1; keep the exact instruction `Continue in English with a relay beneath the station.` Focus `open` and `saved` on `workspace-prose.locator("../..")`, the editor `<article>` containing the scene card and autosave footer; focus `ask` on the `Writing prompt` form and `review` on `ghost-preview` including its Tab hint. Keep the existing 180 px spacer and `scroll=False` geometry workaround. Move the real page mouse to the `Accept suggestion` button centre without clicking it, so the pointer rests on the Tab hint. After `recorder.clip`, copy the measured `review.focus` and `review.keep_clear` onto `accept` with `dataclasses.replace` so the unmounted ghost cannot change the camera or caption target. Remove the F9 click, zen expectation and centering. Raise `saved`'s recorded hold from 3.3 s to 3.5 s to clear the new caption's three-second hold bound.

- [ ] **Step 4: Run the scoped checks**
  Run `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`, `just check` and `git diff --check`.
  Expected: PASS.

- [ ] **Step 5: Render and read the film**
  Run `just demo-video --recipe docs/demos/writing-continuation.json`.
  Read the table and every sheet; watch once. Verify the typed instruction, pointer resting on the Tab hint, Tab key cap, grey-to-manuscript transition, autosave proof, camera stillness, intact focus, ≥ 2 s final live proof and ≤ 45 s total.

- [ ] **Step 6: Independent review and fix round**
  Reviewer reads the whole task diff and visual evidence. Fix all findings here; rerun the package test and this render if behavior changed.

- [ ] **Step 7: Commit after green review**

```bash
git add scripts/demo_video/packages/writing_continuation.py app/kernel/tests/test_demo_video_writing_continuation.py assets/video/writing-continuation.mp4 assets/video/writing-continuation.suggestions.json
git commit -m "chore(tooling): rebuild the author-decision demo film" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
git status --short
```

### Task 4: From first open to ready — four visible setup chapters

**Files:**
- Modify: `scripts/demo_video/packages/first_start.py`
- Modify: `app/kernel/tests/test_demo_video_first_start.py`
- Regenerate: `assets/video/first-start.mp4`, `assets/video/first-start.suggestions.json`
- Verify only: `docs/demos/first-start.json`

**Interfaces:**
- Consumes: `Recorder`, existing fresh-instance guard, setup wizard, paint markers/alignment, library API.
- Produces: four chapters `welcome, structure, ai_rules, library`; basis/provisioning actions outside chapters; no suggestion.

- [ ] **Step 1: Write the failing package test**
  Pin exact B3 copy/order and `setup:true`. Assert Dead Signal, The Architect, Classic three-act arc, Silent archivist & fact-checker and Balanced strictness value 3 are chosen through real clicks/assertions, with no account/provider/model/key step. Assert basis and provisioning contain no `chapter(...)`, their readiness/effect assertions remain, only the four shown chapters exist, `welcome` focuses the `»Dead Signal«` link card, `structure` focuses the two-card left column (`form_group.locator("../..")`), `ai_rules` has full-frame focus plus role-card keep-clear, `library` focuses the full book hero `<section>` (`book.locator("xpath=ancestor::section[1]")`), and the attached markers are exactly `welcome` outgoing, `structure` incoming/outgoing, `ai_rules` incoming/outgoing and `library` incoming. Pin live minima `welcome 2.6`, `structure 2.4`, `ai_rules 2.6`, `library 2.7` s. Library keeps its 5.0 s recorded hold and 4.5 s post-alignment floor; `total_frames <= 1350`.

- [ ] **Step 2: Run it to verify it fails**
  Run `just test-file app/kernel/tests/test_demo_video_first_start.py`.
  Expected: FAIL — six chapters and hidden-page markers remain.

- [ ] **Step 3: Make basis/provisioning unseen and keep alignment**
  Keep `require_fresh_instance`, setup actions and the shown holds (`welcome 3.55`, `structure 2.95`, `ai_rules 3.95`, `library 5.0` s). Use the Part-B focuses: `welcome=dead_signal_link`, `structure=form_group.locator("../..")`, `ai_rules=None` with `keep_clear=role`, and `library=book.locator("xpath=ancestor::section[1]")`. Move basis/provisioning waits/assertions/clicks to recorder calls outside chapters; remove their recorded holds and the four `basis`/`provisioning` markers. Attach exactly six markers: `welcome` outgoing viewport crop; `structure` incoming role-card crop and outgoing 96 px band; `ai_rules` incoming role-card crop and outgoing viewport crop; `library` incoming book-card crop. Keep `min_live` at `welcome 3.4`, `structure 2.8`, `ai_rules 3.8`, and library `5.0 - 0.5 = 4.5` s. Let incoming alignment move the prior shown chapter's end. Do not add a fixed settle or a new marker scheme.

- [ ] **Step 4: Run the scoped checks**
  Run `just test-file app/kernel/tests/test_demo_video_first_start.py`, `just check` and `git diff --check`.
  Expected: PASS.

- [ ] **Step 5: Render and read the film**
  Run `just demo-video --recipe docs/demos/first-start.json`.
  Read the table and every sheet; watch once. Verify the four ready screens, no basis/provisioning footage, no blank/half-loaded boundary tile, Balanced visible beside the chosen role, the full book-hero-card payoff, ≥ 2 s final live proof and ≤ 45 s total.

- [ ] **Step 6: Independent review and fix round**
  Reviewer reads the whole task diff, marker assertions and visual evidence. Fix all findings here; rerun this film if alignment/capture changed. Do not start a Stage-1-style repeated render campaign without a reproduced failure.

- [ ] **Step 7: Commit after green review**

```bash
git add scripts/demo_video/packages/first_start.py app/kernel/tests/test_demo_video_first_start.py assets/video/first-start.mp4 assets/video/first-start.suggestions.json
git commit -m "chore(tooling): shorten the first-open demo to visible chapters" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
git status --short
```

### Task 5: Keep the plot honest — deterministic planning capture

**Files:**
- Create: `scripts/demo_video/packages/plot_planning.py`
- Create: `app/kernel/tests/test_demo_video_plot_planning.py`
- Create: `docs/demos/keep-the-plot-honest.json`
- Regenerate: `assets/video/keep-the-plot-honest.mp4`, `assets/video/keep-the-plot-honest.suggestions.json`

**Interfaces:**
- Consumes: Task 1's proven seeded path/selectors/timings/focus; `Recorder`; existing storyboard/remap/scene/causality APIs.
- Produces: four chapters `storyboard, remap, scene_plan, causality`; no provider call, no suggestion, no consistency-check chapter.

- [ ] **Step 1: Write the failing package test**
  Pin exact B4 copy/order and the recipe (`id: keep-the-plot-honest`, English, `dead-signal`, package `plot_planning`, `setup:false`, output above, `outro.title: Gaps show before you write.`). Assert seven cards in Setup/Confrontation/Resolution and a real `mouse-move` to chapter 1 without opening its drill-in. Then assert the real action sequence: `Hero's Journey (12 Stages)` → `Apply remap` → preview `Apply`; `Add a scene to chapter 1` twice; edit the first scene; type Conflict `The pressure curve is rising.` and Resolution `Maya must decide whether to trust the relay.`; `Save changes` → `Save scenes`. Use explicit holds `storyboard 3.2 s`, `remap 0.5 s` after Apply, no extra scene-plan hold, and `causality 3.0 s`; assert live minima `3.1 / 2.9 / 2.6 / 3.0 s`. Assert the remap keeps seven cards, preview `Apply` is a normal click so the card movement remains visible, and a package-local pre-click dialog-box snapshot becomes `remap.keep_clear` after `recorder.clip`. Assert the first causality link reads `Forces` and `causality-chain` reads `Causal thread: 1 open gap`: the demo imports no planning scenes, the package adds two through the real UI, and completes one. Assert `storyboard` has full-frame focus plus the stage-grid wrapper (`storyboard-stage.first.locator("..")`) as keep-clear, `remap` uses the pre-click dialog snapshot, `scene_plan` uses the drill-in dock, and `causality` focuses both the track and its gap-count subline. Pin the Task 1 strip scale, no provider-dependent action, empty suggestions and `total_frames <= 1350`.

- [ ] **Step 2: Run it to verify it fails**
  Run `just test-file app/kernel/tests/test_demo_video_plot_planning.py`.
  Expected: FAIL — no package module.

- [ ] **Step 3: Implement the package from the spike evidence**
  Reuse the exact readiness/effect assertions and seeded setup path recorded in Task 1. Use the proven existing locators: `storyboard-page` / `storyboard-stage` / `storyboard-card`; `storyboard-structure-switcher`, `storyboard-remap-notice` and the preview dialog; `drill-in` / `drill-in-scene` with labelled Conflict/Resolution controls; `causality-page` / `causality-track` and `causality-subline`. Before preview `Apply`, measure the dialog box and normalize it; after `recorder.clip`, apply that snapshot to `remap.keep_clear` with `dataclasses.replace` because the dialog unmounts before chapter exit. Keep `Apply` a normal click so the remapped cards remain visible. Start with `causality-subline.locator("..")` as the final focus; if Task 1 required the tighter framing, apply its package-local normalized union of the subline and track boxes to the returned chapter with `dataclasses.replace`. For chapter 1's pointer-only gesture, move the real page mouse to the chapter-card centre; do not click/open the drill-in. Keep the recorder unchanged unless Task 1 records a concrete pointer-continuity failure and the coordinator approves the smallest contract fix. Use recorder actions for actual operations and existing focus/marker helpers. Apply the exact holds/live minima from the test. For `storyboard`, keep full-frame focus and use `storyboard-stage.first.locator("..")` (the grid containing all stage columns) as keep-clear; for `remap`, use the dialog snapshot; for `scene_plan`, use the drill-in dock. Use the proven Causality framing and 3 s final hold. The strip's link is positional: neither caption nor test may claim content-derived causality. Do not add a consistency check, provider call, direct database write, new selector registry or new wait/settle mechanism.

- [ ] **Step 4: Run the scoped checks**
  Run `just test-file app/kernel/tests/test_demo_video_plot_planning.py`, `just check` and `git diff --check`.
  Expected: PASS.

- [ ] **Step 5: Render and read the film**
  Run `just demo-video --recipe docs/demos/keep-the-plot-honest.json`.
  Read the table and every sheet; watch once. Verify seven cards across the expected stages, the remap preview/application, two planning scenes and their saved conflict/resolution, the positional `—Forces→` link and `Causal thread: 1 open gap`, ≥ 24 px strip labels and README-size legibility, intact keep-clears, ≥ 2 s final live proof and ≤ 45 s total. If the strip is unreadable, stop; do not publish a four-chapter film without its proof.

- [ ] **Step 6: Independent review and fix round**
  Reviewer reads the whole task diff, Task 1 decision, timing table, sheets and MP4. Fix all findings here; rerun this film if capture behavior changed.

- [ ] **Step 7: Commit after green review**

```bash
git add scripts/demo_video/packages/plot_planning.py app/kernel/tests/test_demo_video_plot_planning.py docs/demos/keep-the-plot-honest.json assets/video/keep-the-plot-honest.mp4 assets/video/keep-the-plot-honest.suggestions.json
git commit -m "chore(tooling): add the deterministic planning demo film" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
git status --short
```

### Task 6: Link each film from its README section

**Files:**
- Modify: `README.md`
- Modify: `docs/demos/README.md`

**Interfaces:**
- Consumes: the four validated MP4s.
- Produces: four root feature-section links and an accurate maintainer film list; no Stage-3 skill pointer.

- [ ] **Step 1: Add the four root README links**
  Place one short sentence/link in each existing section, using the retained output paths:
  - Writing & Zen → `[Keep the good line](assets/video/writing-continuation.mp4)`
  - Knowledge → `[From conversation to canon](assets/video/entity-interview.mp4)`
  - Why local → `[From first open to ready](assets/video/first-start.mp4)`
  - Planning → `[Keep the plot honest](assets/video/keep-the-plot-honest.mp4)`
  Update the existing AI assistant link to the B2 title and remove “live demo”; the film is a recording with a stand-in. Do not add a new README section, overview film or marketing paragraph.

- [ ] **Step 2: Update the maintainer guide**
  In `docs/demos/README.md`, retitle/describe the four films and outputs, add the B4 run command, replace the marked-syntax filming note with the three natural exact-match sentences, and describe `plot_planning` as real UI/API/Postgres with no provider. Keep the tool rules and review-sheet instructions unchanged. Do not add the Stage-3 skill pointer.

- [ ] **Step 3: Verify the links and docs**
  Run `just check`, `git diff --check`, and `test -f` for all four MP4 targets. Reviewer opens every relative link in its section and confirms the B4 recipe/package/outro text. No new link-check script is added.

- [ ] **Step 4: Independent review**
  Reviewer reads both README diffs against the four film outputs. Fix all findings before commit.

- [ ] **Step 5: Commit after green review**

```bash
git add README.md
git commit -m "docs: link first-time-viewer films from their feature sections" -m "User-visible: Readers can open each feature's short demo from the README." --trailer "Assisted-by: OpenCode (<model>)"
git add docs/demos/README.md
git commit -m "chore(docs): index the four first-time-viewer demo films" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -2
git status --short
```

### Task 7: Stage-2 exit — evidence audit and whole-branch review

**Files:** none unless a finding requires a scoped fix.

- [ ] **Step 1: Confirm the final tree and generated outputs**
  Run `git status --short`, `git diff --check`, and `test -f` for each MP4/suggestions pair. Confirm the canonical demo archive and all Stage-1 pipeline/CI files are unchanged.

- [ ] **Step 2: Run the final scoped gates**
  Run `just check`, `just video-check`, and:
  `just test-file app/kernel/tests/test_demo_video_package.py`
  `just test-file app/kernel/tests/test_fake_provider.py`
  `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`
  `just test-file app/kernel/tests/test_demo_video_first_start.py`
  `just test-file app/kernel/tests/test_demo_video_plot_planning.py`
  Expected: PASS. Record the standing tool-testing exemption; no product E2E suite is added.

- [ ] **Step 3: Audit the existing real-render evidence**
  Task 2 runs first so the only shared provider change precedes every film render. Reuse each task's table/sheets/watched-MP4 evidence while its code and inputs remain unchanged. For each film record every acceptance item: ≤ 15 characters/s, hold ≤ 3 s, no blank/half-loaded boundary, caption clear (only the documented B2 form exception), pointer/key/typing proof, intact focused block, final live proof ≥ 2 s, and total ≤ 45 s. If evidence is missing or a later shared change invalidates it, rerun only the affected film.

- [ ] **Step 4: Whole-branch independent review**
  Fresh reviewer reads the complete Stage-2 diff from `ec8f53efe` to the current tree, the tool-testing route, all task evidence and both READMEs. Reviewer does not edit. One consolidated fix round answers every Important/Nit finding; nothing is deferred. Record tree hashes A and B and the A→B diff under the main checkout's SDD ledger.

- [ ] **Step 5: Scoped re-review and final gates**
  Independent re-review reads only A→B plus the findings it answers. Run the gate covering each fix: `just check` for code, the owning package/fake test for logic, the affected film render for capture/visual changes, and static checks for prose alone. Expected: green review and gates; stop at the green local Stage-2 result and report. Publication waits for explicit owner go-ahead.

- [ ] **Step 6: Stop at the stage boundary**
  Stage 2 is complete only when all four films, README links, reviews and gates are green. Do not start the Stage-3 skill, RED/GREEN exercise or fifth film.

## Self-review

- **Spec coverage:** B1 → Task 3; B2 → Task 2; B3 → Task 4; B4 → Tasks 1 and 5; root README links → Task 6; verification/independent review → Tasks 2–7.
- **Pipeline reuse:** all Stage-1 contracts are consumed read-only. No CI, renderer, recorder, alignment, timing or review-sheet redesign is planned.
- **Proof:** package tests cover deterministic input/state contracts; real `just demo-video` runs cover browser/API/Postgres and rendered output; sheets/tables/watched MP4s cover visual acceptance. The standing tool-testing rule supplies this proof without a product E2E suite.
- **Proportion:** one throwaway planning capture, one render per finished film, scoped tests/checks, one whole-branch review. No new tooling or repeated pipeline-scale proof loop.
- **Out of scope:** Stage 3's skill and test exercise; product changes; de/fr films; consistency-check, extraction, prompts, zen or settings films; an overview film.

## Owner exceptions (2026-11-29)

- **Task 2 length.** The interview film renders at about 47 s (1415 frames) with the approved
  copy, holds and 0.4 s thinking beat. The owner accepted it as an explicit exception to
  the 45 s limit; the copy, holds and beat stay unchanged, and every other timing and
  visual rule applies. Task 7's acceptance records this exception rather than item 7.
Two shared-tooling changes were not in the original File Map because each answers a
reproduced failure: `scripts/demo_video/overlay.py` (the keycap compositing promotion and
its CLI test) and `app/kernel/tests/test_stack_ports.py` (the scoped-cleanup guard after a
global `pkill` stopped another lead's E2E). The bounded Lane B writing files are named in
the Task 3 exception below.

- **Task 3 camera framing and the writing layout (2026-11-29).** The review and acceptance
  chapters use one full-frame camera (the ghost is the caption's keep-clear), so the real Tab
  cap at the page bottom and the acceptance are both in frame while the camera stays still.
  The product layout was corrected under the Lane B exception above: the scene paper opts out
  of the stage's flex stretch and keeps its floor, letting the last line scroll clear of the
  floating prompt bar.
- **B1 prompt field (2026-11-29).** The owner authorised the bounded Lane B correction that
  turns the writing prompt's single-line input into a two-row wrapping field, so the pinned
  53-character instruction is fully visible at once. Enter still submits; Shift+Enter adds a
  newline; the 1–2000 bound and error face are unchanged.
- **B2 graph camera (2026-11-29).** The interview film's first chapter keeps the full-frame
  cluster: the four-node union is wider than the camera's zoom threshold, and the owner
  accepted the full frame as an explicit exception to the intended "easing into the
  cluster" (design B2 row 1). No B2 crop is authorised.
- **B4 Forces link (2026-11-29).** The owner accepted the positional `Forces` link at about
  16.6 px (9 px CSS at the 1.23 crop) as an explicit exception to the 24 px label rule. The
  scene labels remain about 24 px; no product label change.
- **Task 5 crop.** The Task 1 spike measured the Causality strip at 19.5 px on the 1080p
  frame at camera scale 1.0 for both approved framings. The owner authorised a bounded,
  package-local 1.23x zoom/crop for the Causality chapter only: the smallest renderer
  change, unit-tested and independently reviewed, and not generalised. Task 5's package
  supplies the crop; no other film uses it.
