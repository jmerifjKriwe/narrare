# Preserve the saved scene before restore Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recover autosaved prose through version history after restore.

**Architecture:** Capture the outgoing body under the existing lock before replacement. Reuse snapshot deduplication and the restore commit.

**Tech Stack:** Python 3.14, PostgreSQL, Playwright.

**Spec:** [Restore safety](../specs/2026-12-18-preserve-scene-before-restore-design.md)

## Global Constraints

Keep the existing editor lock, flushed version stamp, conflict response and no-op behavior.
Use the existing user-scoped version history and one request transaction.
No new API, schema, version kind, UI control or dependency. Use isolated synthetic data only.

## Review Focus

- Unsnapshotted B must be recoverable from a fresh read.
- A latest snapshot of B must not be duplicated.
- Restoring equal content must preserve history.
- A stale stamp must not write a predecessor.
- Failure after insertion must leave neither a partial history nor a changed scene.

---

### Task 1: Preserve and recover the last autosave

**Files:** Under `app/capabilities/writing/`, modify `scenes.py`,
`tests/test_versions.py` and `e2e/test_versions_e2e.py`. Check
`web/VersionHistory.tsx` for the real clean confirmation path.

**Interfaces:** Keep the restore and list signatures. Consume the locked,
refreshed body and existing snapshot helper; produce newest-first history.

- [ ] In `test_restore_preserves_autosaved_text`, snapshot A, autosave B,
  restore A, read A afresh, find B by body and restore its ID, then read B afresh.
  Assert the first history is restore A, manual B, manual A, with source preserved.
- [ ] Run `just test-file app/capabilities/writing/tests/test_versions.py`;
  verify failure because B is absent. Record output before production edits.
- [ ] Pin already-saved B, equal content, stale stamp and rollback after a
  real predecessor insert. Compare persisted bodies and history before and after
  failure. Update obsolete two-row expectations without weakening provenance.
- [ ] Extend the real browser flow to wait for autosaved B without snapshotting
  it, restore A, then select and restore B through history. Verify editor text
  after each landing and persisted B. Keep diff coverage and the existing
  pending-restore navigation test from 6fe119c88 intact.
- [ ] In the restore service snapshot the fresh outgoing scene after guards and
  before replacing it. Deduplicate only against the latest content. Keep one
  commit and preserve order, source, stamp checks and anchor updates.
- [ ] Require green `just test-file app/capabilities/writing/tests/test_versions.py`,
  `just test-e2e-file app/capabilities/writing/e2e/test_versions_e2e.py`,
  `just test-docs` and `heavy-slot run "restore safety" -- just check`.
- [ ] Controller: review the complete diff independently before local commit
  `fix(writing): preserve the saved scene before restoring a version`.
