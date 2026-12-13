# Screenshot and video audit

**Date:** 2026-12-12
**Brief:** Way B — current-state audit of all screenshot/video assets, their generation and their process plus a decision-ready target-process design. No implementation.
**Yardstick:** English ("en-US" captures, "en" films are the target). Purposes: help for users in documentation and onboarding as well as outward presentation, first impression for interested parties. Internal E2E evidence is secondary verification.
**Design basis:** docs/superpowers/specs/2026-12-12-screenshot-video-audit-design.md

## Verdict in brief

**Gate 1: Keep and harden — no greenfield now.** The screenshot pipeline runs deterministically and is gated by tests (asset tests 48 passed), the video renderer runs in CI (`just video-check` 37 passed, exit 0) — the film recording itself has no trigger (see F1); all 26 screenshots and 4 films were read visually: English throughout, no secrets, no invented features, stand-in use disclosed in the image. Greenfield would rebuild the manifest, publish atomicity, asset tests and the renderer gate only to end up with the same methods. Major findings: F1 (process) — no regeneration trigger of any kind exists for demo videos, so a UI or copy change can let the four films in the README go stale silently. Plus F10 against the HEAD film `first-start` (cropped edge, caption names a door that cannot be seen); the newly framed version sits uncommitted in the tree and was not audited. Greenfield would remain right if reproducibility fails twice, if the ffmpeg pinning cannot be established, or if the maintenance effort of the tools exceeds their benefit — criteria that no finding meets today.

## Baseline

What was checked was HEAD `d94cc4613` plus the assets committed in the tree. At the time of the audit the working tree contained 15 uncommitted files of an in-progress `first-start` revision (`introSubtitle`, camera, newly framed film) — they are not part of this audit; where a finding concerns only the HEAD state, that is marked (F10, F17).

## Inventory (verified)

| Class | Stock | Generation | Consumers |
|---|---|---|---|
| Product screenshots | 26 PNG, 1600×1000, <1 MB each, 3.5 MB together, in assets/screenshots/ | Python Playwright, scripts/screenshots.py + manifest scripts/screenshot_manifest.py; `just screenshots` | README hero (8), user guide (7), collection index docs/screenshots/README.md (all 26) |
| Demo videos | 4 MP4, 1920×1080@30 H.264, faststart, silent, 3.2–6.0 MiB, plus 4 suggestions.json | Playwright recording + Remotion render + system ffmpeg/Pillow; `just demo-video` (manual) | README.md:69,91,105,125,138; docs/demos/README.md |
| Stitch drafts | 105 WebP + HTML/PDF, 35.2 MB in docs/design/stitch/ | one-off manual export 2026-11-11, scripts/stitch_download.py | design comparison, gap ledger; no product captures |
| E2E artifacts | nothing committed | pytest-playwright; tracing only with `NARRE_E2E_TRACE=1`, screenshots on every failure (recipes `_e2e.yml:123-127`) | CI upload only on failure, retention 7 days |
| Brand assets | 3 SVG + PNGs, web/public favicons | scripts/brand_assets.py from glyphs.json | web/index.html:7-10 (favicons), deploy/unraid/narrare.xml:26 (icon), social OG (uploaded manually in GitHub) |

All 26 screens shown exist as routes (spot check via web/router.tsx and the capability `routes.tsx`). No JPG/GIF/WebM/MOV/AVIF committed, no JS Playwright, no playwright.config, no visual-regression tooling — the latter is a standing decision and is not overturned by the findings (the asset tests even pin the absence of a pixel comparison).

## Method finding per pipeline

**Screenshots — keep.** Determinism is built in earnest: bundled pinned fonts with SHA-256 contracts (`app/kernel/tests/test_screenshot_assets.py:515-530`), sRGB/character hints disabled, locale/time zone/clock fixed, animations off, pointer parked, caret hidden (scripts/screenshots.py:1201-1231). Storage via the manifest as a single source with a name regex, atomic publishing with rollback (scripts/screenshots_publish.py). Trigger: push to main via path decide (web/, capability web, i18n/, the two scripts), Sunday cron, manual; the result is an advisory PR, never a gate; self-triggering is prevented by the UI path filter of the decide step (the bot commit touches only `assets/` and `docs/`), the footers only act on force/suppress. Asset tests run in `just test`, not in `just check` — 48 passed in 1.45 s (own run 2026-12-12).

**Videos — keep, harden the process.** Recording via a postulated Playwright with overlay pointer/keycaps, paint alignment via marked frames with system ffmpeg, render via fixed Remotion argv, publish only after ffprobe validation (dimensions/fps/frames/duration), a failure leaves the old film in place. Captions of all 4 films within the manifest limits (titles ≤28 of 32, captions ≤67 of 90). `just video-check` checks only the renderer (pyright, biome, tsc, 37 vitest tests), never the committed films — run: exit 0, with a Biome schema warning (F13). System ffmpeg remains unpinned; Remotion is pinned via pnpm-lock.

**Stitch — keep as a design archive, not as a capture source.** SCREENSHOT-COMPARISON.md describes dead pairs; the live comparison is the tracked `scripts/side_by_side.py` (its artifact is uncommitted). `dc check` appears only in plans/gap docs, wired nowhere. A content review of the 105 drafts against today's UI did not take place (export 2026-11-11, folder self-declared non-authoritative) — recorded as a named gap, see F20.

**E2E artifacts — unchanged.** Tracing and screenshots only on failure, 7-day retention, no video. For the audit's two purposes this is inconsequential; it is evidence material, not presentation material.

## Findings

Severity is measured against the purposes (onboarding help, first impression), not against internal importance. Major = misleading or silently going stale for one of the two purposes.

| ID | Severity | Finding | Evidence |
|---|---|---|---|
| F1 | **major** | No regeneration trigger for demo videos: no path decide, no footer, no "when to re-record" rule. README.md:69-138 links the films permanently; UI/copy changes make them go stale silently. CONTRIBUTING.md documents only the screenshot contract. | .github/workflows/ without demo-video (0 hits); justfile:244-246; docs/demos/README.md without a re-record rule |
| F2 | minor | Fixture title drift: six different novel titles in the header area for the same demo plot (The Glass Harbor, The Signal, The Chained Bay, The Still Bay, The Planned Bay, The Staged Bay); the shelf shows Dead Signal/Winter House/The Salt Road. The README tells the gallery as one workflow. | 20/21/26/35/36 vs. 25 vs. 27 vs. 31–34/39/40 vs. 41/42 vs. 43/44; README.md:27-57 |
| F3 | minor | "Ctrl+3 · AI Assistant — NOT AVAILABLE YET" pill in 20, 21, 35, 36 — visible in the README hero (visible at w=800, readable only on HiDPI) and in the writing-continuation film in the footer, while the film demonstrates AI continuation. Honest, but a blemish in the first impression. | assets/screenshots/20,21,35,36; assets/video/writing-continuation.mp4 from 0:32 |
| F4 | minor (borderline major for onboarding) | Welcome import card (24, guide) promises automatic extraction with dropzone and format chips, directly below it "Not available yet." The disclaimer stands next to it in the image, but comes only after the promise. | assets/screenshots/24-welcome-setup.png; docs/user/guide.md:42 |
| F5 | minor | Seven of eight hero frames render with width=400; 30-prompts and 33-entity-interview then fall below readability, 22-zen looks almost empty. Not an image but a presentation decision. | README.md:35-47 |
| F6 | minor | 10 screens light only, without a dark twin — among them four hero images (25, 27, 28, 30). Pairs exist for 8 screens; none dark-only. | manifest comparison 20–45 |
| F7 | minor | 30-prompts: variable chips use German quotation marks „…". (The panel text „Override template (Jinja2)" is correct — Jinja2 is the template engine; an audit draft read it wrongly, corrected in review.) With English as the target language, a consistency error in the chip texts. | assets/screenshots/30-prompts.png |
| F8 | minor | Date/version markers in the image that age: "Causality engine v2.4 active", "Writing year 2026 · Edition Prima" (24, 45 — both guide images). | 24/45 in the image |
| F9 | minor | Planning table title drifts in the image: "Storyboard" (27, 41) vs. "Storyboard & story structure" (43), tab order also differs — possible capture age, in-image evidence. | 27/41 vs. 43 |
| F10 | **major** (HEAD film; the newly framed version sits uncommitted in the tree and is not audited) | first-start.mp4 (HEAD): left edge cropped ("RARY CONFIGURATION", "amaturgic framework"), CAPTION promises "a demo or a blank book", but the blank path ("Open a new work") is cut out of frame in the held frame; chapter counter 04/05 visibly diverges from the assistant step 3/5. | assets/video/first-start.mp4 0:10-0:26; docs/demos/packages/first_start.py:28-50 |
| F11 | minor | plot film: causality caption covers the left part of the card it describes ("idling" comes from the caption, not the frame). entity film: fourth interview question "Where did it begin?" remains unanswered before saving. | keep-the-plot-honest.mp4 0:40-0:46; entity-interview.mp4 0:33-0:45 |
| F12 | minor | Intro cards fixed at 4 s with a 42-character eyebrow plus title — under the 15-characters/s rule ~4.8–5.3 s would be needed. Documented card design, no gate violation; observation. | docs/demos/README.md:158; video/src/copy.ts; scripts/demo_video_manifest.py:40,61 |
| F13 | minor | Version drift: docs say Remotion 4.0.540, installed is 4.0.548; Biome config schema 2.6.6 vs. CLI 2.6.8 (own run of just video-check, exit 0 with warning). | docs/demos/README.md:67; video/package.json; video-check output |
| F14 | minor | SCREENSHOT-COMPARISON.md references pairs that no tool in the tree produces; the live side_by_side.py is not mentioned. Only minor because the document declares its own suspended state — unlike a silently dead link. | SCREENSHOT-COMPARISON.md:48-54, :9-30 |
| F15 | minor | .agents/skills/remotion describes a foreign method (Stitch MCP → npm walkthrough, assets/screens/ does not exist) — for an agent that loads "remotion", the only available skill and factually wrong. The recording-demo-videos skill planned in two specs does not exist. | .agents/skills/remotion/SKILL.md:13-30,64,152,161,371; .agents/skills/ without recording-demo-videos |
| F16 | minor | Review sheets: a fresh mkdtemp per run, predecessors are never deleted (spec 2026-11-27 §A8 promised the opposite); no archive, no reference to the last run. | scripts/demo_video_cli.py:513-528 |
| F17 | struck | Earlier version: intro subtitle contradiction. Refuted in review against HEAD — `introSubtitle` exists only in the uncommitted tree, which updates the documentation at the same time. Finding removed; baseline see above. | — |
| F18 | minor | No owner for assets: CODEOWNERS covers only .github/; regeneration PRs get no automatic reviewer; film and Stitch changes have no review trail at all. | .github/CODEOWNERS:1-2; screenshots.yml:153 |
| F19 | minor | Guide captions are hand-written prose without a pin and without a trigger: decide covers i18n/, not docs/; README alt texts are pinned, guide texts are not. A text change in the guide can decouple from the image without a test or workflow noticing. | screenshots_decide.py:40-43; test_screenshot_assets.py:143-149 |
| F20 | minor | Stitch folder: one export from 2026-11-11, no staleness signal; dc check wired nowhere. Cushioned by the self-declaration as non-authoritative. | docs/design/stitch/README.md:3-7 |
| F21 | minor | social-og.png shows only the brand (icon + wordmark), no product message and no claim — clean as a brand image, a wasted outward surface compared with the hero promise "Local-first, AI-assisted writing. Bring your own model." | assets/logo/social-og.png; README claim |

Positive evidence: English throughout in all 26 frames and 4 films (German proper names in the demo universe are world content, not UI language); no secrets, keys or real people; FAKE/stand-in labelling is visible in the image and disclosed in the consumers — image and disclosure agree; film captions throughout within the manifest limits; all film links and demo tables agree with the files; suggestions.json without credentials.

## Target process (Gate 2 draft)

**Keep:** Python Playwright capture with manifest and atomic publish; advisory regeneration PR for screenshots; Playwright+Remotion film track with ffprobe validation; storage locations and naming conventions; asset tests; the decision against visual regression (the findings show content drift that a content audit maintains — no pixel comparison would catch F2/F5/F10).

**Content:** Measure the hero selection by readability at 400 px (F5); add dark frames for the four hero screens without a dark twin or deliberately keep the gallery light (F6); one fixture novel title per narrative strand or explicitly declare several novels (F2); clean up seed data rather than editing the image — English quotation marks in chip texts, remove version/year markers from seed texts or accept them as ephemeral (F7, F8); do not retouch away the "NOT AVAILABLE YET" pill, but weigh frames/screens without the pill or a deliberate point of honesty in the review of the regeneration PR (F3, F4); check the social OG via `scripts/brand_assets.py` (gate `just check-brand`, not by hand) for a product claim against the hero claim (F21).

**Capture specification (binding for every new capture):** language `en-US`; theme policy — hero screens with a light and dark twin, guide screens light at minimum; viewport 1600×1000, scale 1, <1 MB; fixture with one novel title per narrative strand, without version/year seed texts and without test proper names; the state must be reachable via a real route (mock only at the model boundary); hero frames readable at their README width (400/800 px), guide frames complete for the task; new frames exclusively via manifest and regeneration PR, never as a hand-made image.

**Films:** Correct the first-start framing to full-frame focus blocks (F10); renegotiate the causality caption position for the plot film (F11); either answer the unanswered interview question or mark the cut (F11). Document the intro card length as a deliberate exception or align it to reading_frames (F12).

**Triggers/gates:** Close gap F1 without breaking the advisory philosophy: a decide logic for film paths (web/, capability web, i18n/, demo_video packages/manifest, video/ renderer) analogous to screenshots_decide.py, which opens an advisory PR with a newly rendered film plus review sheets as an attached artifact; at least one documented re-record rule in docs/demos/README.md and CONTRIBUTING.md. Version ffmpeg: check a minimum version and record it in the runbook or move it into a pinned environment (see method finding videos above). Replace review sheets per recipe as promised in the spec and make the last run linkable (F16).

**Order:** Add CODEOWNERS for assets/ and docs/demos/ (F18); add guide captions to a pinned test or to PR review (F19); fix drift points individually — Remotion version, Biome schema (F13); point SCREENSHOT-COMPARISON.md at the living side_by_side.py or mark it as suspended until revival (F14); mark .agents/skills/remotion as a non-repo method or finally write the planned recording-demo-videos skill from the specs, or supersede the spec stages (F15); keep Stitch freshness as a date line in the README without a gate (F20).

**Greenfield order, should Gate 1 ever tip:** 1) deactivate generation (stop just commands and workflows, keep committed assets readable), 2) switch consumers (README, guide, demo page, index, social OG), 3) replace and only then delete (scripts, manifests, workflows, binary files; supersede affected specs instead of editing them). The brand pipeline stays out.

## Open owner decisions

1. Gate 1: accept the recommendation *keep and harden* or order greenfield (with the order above).
2. Gate 2: approve, trim or discard the target process as above.
3. F1 trigger: build an advisory film PR analogous to the screenshot workflow or deliberately leave it at a manual rule.
4. Social OG: keep the brand image or include the product claim (F21).