# Demo film quality fixes — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the writing-continuation, entity-interview and first-start films honestly show their AI value without changing product behavior.

**Architecture:** One corrective branch from Stage 2 `08321261c`. Update only deterministic demo fixtures, capture packages, their tests and the three rendered assets. Perform one shared-stack capture session, then one focused independent review and one local commit.

**Tech Stack:** Python 3.14, Playwright capture, Remotion render, pytest, `just check`, `just video-check`.

**Spec:** `docs/superpowers/specs/2026-11-29-demo-film-quality-fixes-design.md`

## Global Constraints

- No product UI/API/schema/setup-flow change; canonical Dead Signal stays unchanged.
- Real browser/API/Postgres; deterministic stand-ins only at provider boundaries.
- English UI, 1080p, no voice-over, no invented UI; captions and proof follow the existing recording contract.
- One shared stack at a time. Get cross-lead slot confirmation before services/captures; record it. Never use global `pkill`/`killall`; clean only this run's processes/containers.
- Demo tooling owes unit/integration tests and real capture proof, never product E2E.
- Every implementation and review dispatch explicitly uses `opencode-go/hungerg-free`; no fallback.
- Nothing is committed before the focused review is green. Local only: no push, PR, merge, rebase, force, stash, clean or restore.
- Agent commits use a conventional subject, a real `User-visible:` line when applicable, and `--trailer "Assisted-by: OpenCode (opencode-go/hungerg-free)"`.

## Review Focus

1. **A richer continuation becomes a product/canonical claim.** Pin it as a deterministic demo fixture, keep the stand-in disclosure, and never edit the canonical Dead Signal package. — Task 1 tests.
2. **B's final proof hides the generated content again.** Assert the dossier stays open and the saved chapter is ready/focused on it. — Task 2 test.
3. **C cuts real setup work or narrates navigation.** Keep all required choices/provisioning real; only move Continue/back navigation outside rendered chapters. — Task 3 test and sheets.
4. **A new film violates pace, hold or proof framing.** Read each timing table, every sheet and each MP4 once. — Task 4.
5. **Evidence or assets drift from the reviewed tree.** Review the exact final diff and hashes; remove exercise artifacts by exact path. — Task 4.

---

### Task 1: Give writing continuation a meaningful deterministic result

**Files:**
- Modify: `app/kernel/llm/fake.py:362-405`
- Modify: `scripts/demo_video/packages/writing_continuation.py:19-47`
- Test: `app/kernel/tests/test_fake_provider.py:764-793`
- Test: `app/kernel/tests/test_demo_video_writing_continuation.py:69-94`
- Modify: `docs/demos/README.md:159-162`

**Interfaces:**
- Consumes: existing exact-match demo continuation branch and writing-continuation capture.
- Produces: a three-sentence first-person ghost using the relay/Lila hook; unchanged ghost → Tab → autosave flow.

- [ ] **Step 1: Change the existing exact-output tests first**

Set the expected continuation to:

> Somewhere behind the console a relay clicked, once. I held my breath, waiting for Lila to answer. Her voice came through a heartbeat later, thin with static.

Update the package's quoted ghost/word-count assertions and README quotation to the same text.

- [ ] **Step 2: Run the two owning tests and verify RED**

Run: `just test-file app/kernel/tests/test_fake_provider.py` and `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`

Expected: the exact-output/package assertions fail on the old one-sentence fixture.

- [ ] **Step 3: Update the fixture and package copy**

Change `_DEMO_CONTINUATION_TEXT` and the package's expected ghost text to the approved three sentences. Keep the same instruction trigger, streaming path, Tab acceptance and persistence checks.

- [ ] **Step 4: Run the two owning tests and verify GREEN**

Run the same two test files. Expected: all pass with the richer deterministic output.

### Task 2: Keep the generated entity dossier as the final proof

**Files:**
- Modify: `scripts/demo_video/packages/entity_interview.py:261-277`
- Test: `app/kernel/tests/test_demo_video_entity_interview.py`

**Interfaces:**
- Consumes: existing save flow and `entity-dossier`.
- Produces: after `entity-create-save`, the dossier remains open; the `saved` chapter is ready on and focused on the dossier.

- [ ] **Step 1: Update the package test first**

Assert that capture does not click `Close dossier` or `reset-view` after save, and that the saved chapter's ready/focus target is `entity-dossier`.

- [ ] **Step 2: Run the test and verify RED**

Run: `just test-file app/kernel/tests/test_demo_video_entity_interview.py`

Expected: fail because the current package closes the dossier and returns to the graph.

- [ ] **Step 3: Remove the close/reset actions and retarget the saved chapter**

Keep the real save. Leave `entity-dossier` open and make it the final held proof so the full description and relation remain visible.

- [ ] **Step 4: Run the test and verify GREEN**

Run the same test file. Expected: all pass.

### Task 3: Tighten first setup without removing real setup work

**Files:**
- Modify: `scripts/demo_video/packages/first_start.py:32-64,105-117,150-163,179-197,224-249`
- Modify: `docs/demos/first-start.json:11-13`
- Test: `app/kernel/tests/test_demo_video_first_start.py:412-438`

**Interfaces:**
- Consumes: existing four-chapter setup capture and hidden basis/provisioning transitions.
- Produces: shorter middle chapters, real Continue clicks outside rendered chapters, concrete titles and a non-repeated outro.

- [ ] **Step 1: Update the package test first**

Pin the new titles (`Start here`, `Plotter + three-act`, `Silent fact-checker`), the shorter structure/AI holds, and the fact that both Continue clicks occur after their rendered chapter closes. Keep the five-second library proof and all real setup calls.

- [ ] **Step 2: Run the test and verify RED**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`

Expected: fail on the old titles, holds or in-chapter Continue actions.

- [ ] **Step 3: Tighten holds and move navigation tails**

Reduce the welcome pre-click dwell and the two middle holds toward their reading/action minima. Perform the real structure/AI Continue clicks in the unrendered tails. Keep basis validation, provisioning and Back to Library hidden. Update the stale 7.1-second comment.

- [ ] **Step 4: Update recipe copy**

Set the first-start outro to `Begin with Dead Signal.` Keep the stand-in disclosure.

- [ ] **Step 5: Run the test and verify GREEN**

Run the same test file. Expected: all pass.

### Task 4: Capture, verify, review and commit once

**Files:**
- Modify: `assets/video/writing-continuation.mp4`, `assets/video/writing-continuation.suggestions.json`
- Modify: `assets/video/entity-interview.mp4`, `assets/video/entity-interview.suggestions.json`
- Modify: `assets/video/first-start.mp4`, `assets/video/first-start.suggestions.json`
- Evidence: session-stable `.superpowers/sdd/2026-11-29-demo-film-quality-fixes/`

**Interfaces:**
- Consumes: Tasks 1-3 and one explicit cross-lead stack slot.
- Produces: three reviewed films, green tool gates, clean tree and one local corrective commit.

- [ ] **Step 1: Run static and scoped test gates**

Run `just check`, `just video-check`, and the three owning demo test files plus `test_fake_provider.py`. Read every output.

- [ ] **Step 2: Claim the shared stack slot**

Record the other lead's confirmation and configured ports. Start only this worktree's services.

- [ ] **Step 3: Re-record all three films once each**

Run `just demo-video --recipe docs/demos/writing-continuation.json`, then `entity-interview.json`, then `first-start.json`, writing the delivered assets. Save each timing table, overview, chapter/action/boundary sheets and MP4 evidence.

- [ ] **Step 4: Judge the films**

Read every timing table, open every sheet and watch each MP4 once. Verify A's richer ghost is readable and accepted, B's full dossier/relation is the final proof, C is tighter without repeated bookends, and all existing pace/hold/framing constraints remain green.

- [ ] **Step 5: Scoped cleanup and slot release**

Remove only temporary exercise/capture paths. Stop only this run's containers/processes. Fresh-check the configured ports and tell the other lead immediately, even if review continues.

- [ ] **Step 6: One focused independent review**

A fresh read-only reviewer on `opencode-go/hungerg-free` reads the whole diff against `08321261c`, the design/plan, all gate logs and all three films/sheets. Fix every Important and Nit in one consolidated round; re-run only the gates/captures the fixes require.

- [ ] **Step 7: Commit the reviewed result**

Stage only the design, plan, intended source/tests/docs and three rendered asset pairs. Use one conventional `fix(demos)` commit with a real `User-visible:` line and the required Assisted-by trailer. Verify a clean tree. No push/PR/merge.
