# Offline draft recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read and export a local scene draft after a tab crash with the server still offline.

**Architecture:** A writing-owned transactional repository and bounded capture clock back both editor and independent static reader. Activate only with the complete recovery flow.

**Tech Stack:** TypeScript, IndexedDB, Vite, FastAPI, Playwright.

**Spec:** docs/superpowers/specs/2026-12-18-offline-draft-recovery-design.md

## Global Constraints

No manuscript text in metadata, URLs, telemetry or errors.
No network dependency at rescue startup. No application or API response cache.
English developer text; all visible text in sorted catalogs. No cross-capability imports.
Review before local commit; no publication.

## Review Focus

- Server success before first local commit must not resurrect old content.
- Discard or disable during an in-flight write must survive re-enable.
- One failed tab must not erase a sibling tab's text.
- Interrupted upgrades must leave the previous reader working.
- Reconnection during comparison must not silently overwrite another revision.

### Task 1: Transactional drafts and bounded capture

**Files:** Create `app/capabilities/writing/web/draftStore.ts`, `draftCapture.ts`, `draftCapture.test.ts` alongside it and a browser contract test in `app/capabilities/writing/e2e/test_editor_e2e.py`. Keep tests on the real browser repository (load via the existing development server without a production test hook). No runtime activation, UI, new dependencies or book changes.

**Interfaces:** Export typed `openDraftSession(bookId: string, sceneId: string)`, `writeDraft(snapshot)`, `acknowledgeDraft(snapshot)`, `discardDraft(snapshot)`, `listDrafts()`, `purgeBookDrafts(bookId: string)`, `setDraftProtection(enabled: boolean)`, policy read and storage probe. Export `createDraftCapture` with change, acknowledge, discard, flush and teardown methods and a protection status callback. Document exact TypeScript types in the report. Consume no editor UI.

- [ ] Write failing tests first. In the timer test check `expect(writes).toHaveLength(1)` at 500 ms after continuous edits every 100 ms; unconfirmed first edit at 1000 ms must report degraded even under fresh edits. Test single key, errors, late success, unchanged UTF-8 and empty text. Browser test: assert only B and newer A survive old A success; success before write, discard before delayed write, stale discard, purge with another book, disable/re-enable with a delayed old writer and duplicate tabs. Exercise real IndexedDB across page connections. Check no text remains after purge.
- [ ] Run `pnpm --dir web exec vitest run draftCapture.test.ts` and focused `just test-e2e-file app/capabilities/writing/e2e/test_editor_e2e.py::<new node>`; record RED with actual failing assertions. Use minimal contract scaffolding after the failing test if needed to reach behavior.
- [ ] Implement the local transaction and capture sections of the spec. Preserve exact scene text, base revision, time, installation, book, scene, session and monotone sequence. Gate cleanup by transaction completion; retain independent session identities. Keep metadata bounded where possible. Do not rely on unloading to satisfy timing.
- [ ] Run the same focused checks green, inspect results and report evidence. Controller reviews the full uncommitted diff before committing with integration.

### Task 2: Editor and independently available recovery reader

**Files:** Integrate in `app/capabilities/writing/web/{useAutosave.ts,WorkspacePage.tsx,WorkspaceStates.tsx,ShelfStates.tsx,writingQuery.ts}`, adjacent tests, writing catalogs and reader entry, `web/vite.config.ts`, static assets, `app/api/static_delivery.py` and `app/api/test_spa.py` as required, `docs/user/reverse-proxy.md` and both writing E2E files `test_editor_e2e.py`, `test_workspace_e2e.py`.

**Interfaces:** Consume Task 1's exports. Serve the standalone reader at `/recovery/` with its own narrow worker. Require approved local Stitch references before touching UI.

- [ ] Write failing tests for the entry, status, editor session changes, matching save/delete, conflict comparison, offline reading and non-consuming export. Reproduce the failed restart on the baseline. In the browser assert `download.path().read_bytes() == recovered.encode("utf-8")` and a typed prefix missing at most the last second. Include every scenario in the spec evidence section and both upgrade and reconnect races.
- [ ] Run focused Vitest, `just test-file app/api/test_spa.py` and targeted `just test-e2e-file` nodes; record RED.
- [ ] Connect capture to the exact sent save, preserve explicit discard semantics and hook confirmed book deletion. Prepare the versioned static reader on startup, validate readiness, protect shared devices and wire the approved user actions. Document trusted deployment and limits.
- [ ] Run changed modules, both real browser files, built delivery checks and `heavy-slot run "04 check" -- just check`. Expect zero failures. Stop on slot timeout.
- [ ] Independent task and whole-branch review of all files, fix and re-review, then local conventional commit with user-visible and assistance trailers.
