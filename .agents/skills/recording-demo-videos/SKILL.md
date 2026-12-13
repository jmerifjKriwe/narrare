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

The `Demo videos` workflow (`scripts/demo_video_decide.py`) re-renders the
affected recipes on pushes that touch the app surface, the capture core or
the renderer, and opens an advisory PR. Force all films with a
`Demo videos: regenerate` commit footer; suppress with
`Demo videos: skip` (a film-path change still wins). Do not force-push or
duplicate an open regeneration PR — review or replace it instead.