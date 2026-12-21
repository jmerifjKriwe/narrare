---
name: recording-demo-videos
description: Record and render Narrare's maintainer demo films from the real app (Playwright capture + Remotion render) — use instead of any generic Stitch-to-video skill for this repo.
---

# Recording Narrare demo videos

This repo's films are live-app recordings, not slideshow videos over design
drops. The pipeline is `scripts/demo_video_cli.py` (Playwright capture of the
real stack, deterministic model stand-in at the model boundary) plus the
standalone Remotion renderer in `video/`. The authoritative runbook is
`docs/demos/README.md`; this skill is the short form.

## Run a film

```bash
just dev-services
uv run playwright install chromium
pnpm --dir video install   # standalone renderer; not the root workspace
just demo-video            # default recipe: entity-interview
just demo-video --recipe docs/demos/first-start.json
just video-check           # renderer lint/types/tests (CI-required)
```

Prerequisites: system `ffmpeg` 5 or newer (alignment, review sheets),
pnpm, a running Postgres (`just dev-services`).

## Rules that do not bend

- Capture packages live in `scripts/demo_video/packages/`; a recipe in
  `docs/demos/<id>.json` names its packages and its `assets/video/<id>.mp4`
  output. The filename stem must equal the recipe id.
- Never hand-edit, crop or retouch a rendered MP4. A wrong frame is fixed in
  the package, then the film is re-recorded.
- Chapter copy obeys `scripts/demo_video_manifest.py` limits (title ≤ 32,
  caption ≤ 90 chars, ~15 chars/s reading pace). A caption must not cover
  the block it describes: set `keep_clear` to that block.
- The stand-in disclosure stays in the outro. Films never imply a real
  model answered.
- Review sheets are written to a fresh private temp dir and printed by the
  CLI; read them (and the timing table) before publishing. Stale sheets
  roots from earlier runs are removed automatically.

## When the workflow re-records for you

The `Demo videos` workflow (`scripts/demo_video_decide.py`) re-renders only
on request: a manual dispatch renders every film, and a push renders only
when a non-merge commit in its range carries the `Demo videos: regenerate`
commit footer — without it the films stay as committed. After the merge it
commits the re-rendered films straight to `main` with `scripts/media_push.py`:
there is no PR to merge, the films are deliberately reviewed nowhere, and the
review sheets are how to inspect a render afterwards.