# Screenshot and video audit — Design

**Date:** 2026-12-12
**Status:** approved (purpose, language, Way B and the greenfield clause confirmed in the plan discussion)
**Purpose of the screenshots/videos:** Help for users in documentation and onboarding as well as outward presentation — first impression for interested parties. Internal E2E evidence is secondary verification, not the yardstick.

## Goals

- Assess all four classes separately: product screenshots (assets/screenshots/, 26 PNG), demo videos (assets/video/, 4 MP4), Stitch drafts (docs/design/stitch/, 105 WebP, design templates, not captures), ephemeral E2E traces/screenshots-on-failure.
- Measure contents at their consumer: README hero (8 images) and films by their effect on first-time viewers, user-guide embeds (7) and the overall inventory by executability and currency against the real UI.
- Measure tools and method by reproducibility (Python Playwright, Remotion, system ffmpeg/Pillow, Stitch download): pinned vs. system dependencies, version drift, manual steps.
- Measure process and place: triggers (manual, advisory CI PR, gate), storage/naming/manifest, ephemeral review artifacts, repo cost.
- Way B: prioritise findings by effect on purpose and design a decision-ready target process (keep/replace per layer, content selection, capture specification, storage, trigger). No implementation in the audit.

## Non-goals

- No implementation of findings, no new channels (website, store, social other than the existing social OG check), no de/fr, no voice-over.
- No introduction of visual regression/pixel comparison without separate justification against the standing decision in AGENTS.md and the specs of 2026-10-22, 2026-10-30 and 2026-10-31.
- The brand/favicon pipeline (scripts/brand_assets.py, gate in just check) is not part of any greenfield cut.

## Constraints

- Language of the assets: English. en-US captures and en films are the target; what is to be checked is consistency (UI texts, alt texts, captions, documentation terminology).
- Standing decisions remain the starting point until a finding overturns them: no dedicated visual-regression tooling, screenshot/demo tooling without E2E (constraint 2 in docs/_shared/CONSTRAINTS.md), advisory workflows instead of gates for regeneration.
- Greenfield clause: the audit may recommend greenfield if determinism or maintainability fail in principle. Then a fixed order: first deactivate (stop generation/workflows, keep assets readable), switch consumers (README, guide, demo page, index), only then delete (scripts, manifests, workflows, binary files; supersede specs). Implementation would be a separate Lane A project with its own design and plan.

## Approaches

- **A — Current-state audit only:** finding list without a target process. Rejected: the brief explicitly covers the question of where and how something is produced.
- **B — Current-state audit plus target process (chosen):** assessment plus decision-ready target process including greenfield Gate 1. The recommendation follows from the inventory: deterministic pipelines already exist; a greenfield without examining them would duplicate them.
- **C — Pure greenfield:** ignore existing pipelines and redesign. Rejected: contradicts the existing, partly gated reality (manifest, asset tests, video-check).

## Gates

- **Gate 1** after the current-state audit: *keep and harden* vs. *greenfield* (deactivate, switch, delete). Decision by the owner based on the finding list.
- **Gate 2** after the target-process design: approve or discard the recommendation before anything is implemented.

## Known drift from the inventory (starting point, to be verified)

- Remotion version: docs 4.0.540 (docs/demos/README.md:67) vs. installed 4.0.548 (video/package.json).
- docs/design/stitch/SCREENSHOT-COMPARISON.md references capture files that do not exist.
- The copied Remotion skill under .agents/skills/remotion/ describes a Stitch slideshow, not the real live recording; the planned recording-demo-videos skill does not exist in the tree.
- No JS Playwright, no playwright.config.*, no de/fr films; E2E without video flag.