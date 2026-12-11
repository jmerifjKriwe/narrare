# Demo videos — presentation quality, stages 1–4

**Date:** 2026-12-10 · **Status:** approved by the product owner in the plan session
of 2026-12-10 (approach 2, staged).

**What it amends:** `docs/superpowers/specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md`
(the four-film spec) and `docs/demos/README.md` (the tool's authority).

## Intent

A frame audit of the four rendered films (1 fps contact sheets, full frames per
chapter, measured with ffprobe) found the pipeline sound — pace is enforced,
no blank navigation frames, pointer and typing are real recordings, proof
holds exist — but the presentation weak in three places: long chapters keep
one caption while the action moves on, captions cover neighbouring content
outside the focus block, and zoomed frames cut blocks at the edges. The
audit also scored film lengths against the spec's rounded estimates; the
owner rejected that yardstick: **a film's length is not a target, its seconds
must be earned** — every second shows a new state, an operation, or the
proof.

## Goals

- Each caption still describes the action running while it is on screen
  (action beats instead of one caption per long chapter).
- The focus block is fully in frame; captions keep clear of named neighbour
  blocks, not only of the focus.
- The proof is legible at README embed size (~800 px).
- The timing table carries a printed signal (live time vs. reading need per
  chapter) for review — no new gate, no total-length limit.

## Non-goals

- No product UI, API, schema or prompt change.
- No voice-over, no subtitle file, no music.
- No new gates: demo video stays a documentation tool, not a merge gate.

## Constraints (unchanged from the 2026-11-27 spec)

- 15 characters/s + 0.8 s look; hold ≤ 3 s and ≤ the chapter's live part;
  title ≤ 32, caption ≤ 90 characters; intro/outro 120 frames each.
- 1920×1080, 30 fps, H.264; deterministic stand-in disclosed on every film.
- Proof chapter ≥ 2 s of live recording; captions claim only what the frame
  shows.
- Commits: hidden types for tooling (`chore(tooling)`), trailer, nothing
  committed before the independent review is green.

## Stages

1. **Presentation of the four films** (plan:
   `docs/superpowers/plans/2026-12-10-demo-video-stage-1-presentation.md`):
   beat-split long chapters in the packages, multi-block keep-clear in the
   recorder, a camera edge padding in the renderer, a `live_over_need` signal
   in the timing table. Re-record all four films.
2. **Skill:** `.agents/skills/recording-demo-videos/SKILL.md` (< 500 words,
   judgement only), written against the reworked films; RED/GREEN with the
   zen film as the test vehicle, per Part C of the 2026-11-27 spec.
3. **Missing films:** zen mode first; the consistency check only after the
   fake provider stops reporting phantom findings on `dead-signal`
   (`Scene: 1 vs. 2 vs. 3`, `Level: 4 vs. 3`) and answers a typed
   contradiction instead. Reject-per-Esc stays optional.
4. **de/fr renderings:** localized package copy for writing, first-start and
   plot planning (the entity package already carries de/fr copy); German
   before French; localized outputs named `<id>-de.mp4` / `<id>-fr.mp4`.

Each stage lands as its own plan after the previous stage's example exists
(the skill is written against proven films, the consistency film against a
fixed stand-in).

## Calls (mine, recorded)

- Beat cuts are additional recorder chapters, not a new caption format.
- The timing table's signal is printed, never enforced.
- Localized asset filenames carry a `-de`/`-fr` suffix.
