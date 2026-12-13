# Screenshot and video audit — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Audit of all screenshot/video assets, their generation and their process against the purposes of user help and outward presentation, with a decision-ready target-process design (Way B, greenfield Gate 1).

**Architecture:** Coordinator-led audit: explore subagents deliver the evidence (inventory, visual review, method tests), the coordinator synthesises findings with path:line evidence, an independent reviewer subagent checks the report, then the report lands as a documentation change. No production code is touched; implementing a target process is a separate Lane A decision after Gate 2.

**Tech Stack:** Python Playwright (scripts/screenshots.py), Remotion + system ffmpeg/Pillow (scripts/demo_video_cli.py, video/), Stitch REST download (scripts/stitch_download.py), ffprobe, GitHub Actions advisory workflows.

**Spec:** docs/superpowers/specs/2026-12-12-screenshot-video-audit-design.md

## Global Constraints

- Language of the assets: English (en-US captures, en films are the target).
- No implementation in the audit; the owner decides Gate 1 (keep vs. greenfield) and Gate 2 (target-process approval).
- Attack the standing decision against visual regression/pixel comparison only with justification.
- Research goes to explore subagents; the coordinator decides and reviews, it does not search itself (AGENTS.md Research).
- The brand/favicon pipeline is exempt from the greenfield cut.
- Nothing is committed before the review is green; commits end with the Assisted-by trailer.

## Review Focus

- An asset shows outdated UI or wrong features — the guide/README statement becomes wrong (check hero and guide assets visually against the current UI first).
- English terminology drifts between UI text, alt text, captions and documentation — name the affected chain in every finding.
- Demo data in captures/films contains secrets or realistic third-party data — report the locations with paths, print none of it in the report.
- A consumer links a dead or never-generated asset (README, guide, docs/screenshots/README.md, demo page, social OG) — dead references are major findings.
- Mobile/GitHub small view makes hero images and captions unreadable — check readability at reduced dimensions, not only at 1600x1000 native.

---

### Task 1: Formalise the inventory

- [ ] **Step 1:** explore subagent re-verifies the count and the consumer links (README, guide, index, demo page, web/index.html, Unraid XML) with path:line; mark deviations from the recon.
- [ ] **Step 2:** Carry the result into the audit report (Task 6) as a table.

### Task 2: Visual content audit of screenshots

- [ ] **Step 1:** explore subagent reads all 26 PNGs as images and assesses each asset: current UI (cross-check against code/routes where needed), light/dark pairing, English terminology, demo data without secrets, readability when scaled down.
- [ ] **Step 2:** Assess the hero 8 and guide 7 more strictly than the rest of the inventory; record gaps (missing surfaces, missing dark variant, no mobile view) as findings with severity for the respective purpose.
- [ ] **Step 3:** Check the social OG against the hero claim.

### Task 3: Visual content audit of videos

- [ ] **Step 1:** explore subagent extracts contact sheets (ffmpeg select/tile as in scripts/demo_video/review.py, output under /tmp/opencode/) and reads them as images; re-verifies the ffprobe data.
- [ ] **Step 2:** Check captions against the manifest limits (scripts/demo_video_manifest.py:26-45) and against the UI terminology from Task 2; include the suggestions files.

### Task 4: Method and reproducibility audit

- [ ] **Step 1:** Static check via explore: pinning (Python deps, video/package.json Remotion 4.0.548 vs. docs 4.0.540, system ffmpeg), determinism levers (fonts, srgb, clock, locale, animations=disabled) against specs 2026-11-26/27.
- [ ] **Step 2:** Executable spot check by the coordinator: run just test-file app/kernel/tests/test_screenshot_assets.py and read the output; run just video-check and read the output. Write no regeneration into the tree.
- [ ] **Step 3:** Continue the drift list: SCREENSHOT-COMPARISON.md dead pairs, missing recording-demo-videos skill, dc check only in plans, Remotion skill describes the wrong method.

### Task 5: Process, place and governance audit

- [ ] **Step 1:** explore subagent maps per pipeline: trigger, generation, storage, consumers, gate with path:line; record gaps (no trigger on a pure text change, no owner) as findings.
- [ ] **Step 2:** Cross-check against standing decisions (no visual regression, tooling without E2E) and against specs 2026-11-26, 2026-11-27, 2026-11-30, 2026-12-10; name each spec/tree deviation at its place.

### Task 6: Synthesis — audit report and target-process design

**Files:** Create: docs/superpowers/specs/2026-12-12-screenshot-video-audit.md

- [ ] **Step 1:** Write the report: one section per class (content, method, place/process), then the finding table, then the target process, then the open owner decisions.
- [ ] **Step 2:** Every finding names path:line or an asset; strike claims without evidence.
- [ ] **Step 3:** Gate check: run just check, read the output.

### Task 7: Independent review and completion

- [ ] **Step 1:** Reviewer subagent (read-only) checks the report against Tasks 1-5 and the spec: missing assets, unsupported claims, confused classes, wrong severity.
- [ ] **Step 2:** Work in the fix round, read the review output again.
- [ ] **Step 3:** Check git diff --stat (docs only), commit chore(docs) with the Assisted-by trailer, push to docs/screenshot-video-audit. PR only at the owner's request.

## Self-Review

- Spec coverage: goals (content/method/place per class, Way B, gates, greenfield order) map to Task 2/3 (content), Task 4 (method), Task 5 (place/process), Task 6 (synthesis + gates). Non-goals (no implementation, no new channels, no visual regression without justification, brand exempt) are in Global Constraints and Task 6.
- Review Focus mapped to own tasks: outdated UI to Task 2; language drift to Task 2+3; secrets in demo data to Task 2 Step 1; dead links to Task 1; small view to Task 2 Step 1.
- Proportion: the plan describes check steps, not code bodies.