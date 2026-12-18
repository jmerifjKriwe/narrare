# Scene Restore Lock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep a scene read-only throughout an in-flight version restore, even when the writer leaves and returns to it.

**Architecture:** The workspace owns restore operations by scene ID. The history panel runs a restore within that ownership interval; the desk editor and the Zen entry guard consult the active scene's lock. The current landing handler continues to update the scene cache and retire only the restored scene's draft.

**Tech Stack:** Narrare writing workspace, TypeScript, React, Vitest, Python browser tests.

**Spec:** [Keep the scene editor locked through a restore](../specs/2026-12-17-scene-restore-lock-design.md)

## Global Constraints

- Keep work in the writing capability, with no new product surface, route, endpoint, dependency, or schema change.
- Use Lane A: the existing browser tests do not cover the scene bounce. Ship the new browser regression with the fix, with independent task review and whole-branch review.
- Preserve the scene-specific landing from #1448 and the server's existing version check. No real-time sleeps in the race regression.
- Read `docs/_shared/CONSTRAINTS.md`, `TESTING.md#local-feedback`, and the repository review guidance before implementation.

## Review Focus

- A restore holder remains live when the history panel closes or the source editor unmounts.
- Restoring A does not block navigation or editing B, and landing A does not drop B's pending draft.
- Entering Zen is blocked for A while its restore is pending; the same shortcut still works for B.
- A second restore request for the same scene cannot start or unlock the first operation. Operations for different scenes release independently.
- Success releases the editor with the restored body and version; failure releases it without replacing the body or suppressing the existing error.

## Task 1: Own the restore lock for the lifetime of the workspace operation

**Files:**
- `app/capabilities/writing/web/WorkspacePage.tsx` — own the per-scene locks and guard Zen entry; keep the existing scene-scoped landing.
- `app/capabilities/writing/web/EditorColumn.tsx` — propagate the active scene lock to the keyed editor and history panel; remove the paper-local lock.
- `app/capabilities/writing/web/VersionHistory.tsx` — run the existing flush/snapshot/restore/landing sequence inside the workspace-owned interval; remove the unmount unlock.
- `app/capabilities/writing/web/WorkspacePage.test.tsx`, `VersionHistory.test.tsx`, and `EditorColumn.test.tsx` in the same folder — assert the lock lifetime and update the seam's existing tests as needed.
- `app/capabilities/writing/e2e/test_versions_e2e.py` — add the browser regression.

**Interfaces:** `WorkspacePage` exposes an internal `runSceneRestore(sceneId: string, restore: () => Promise<void>): Promise<void>` callback. `EditorColumn` binds it to the originating scene before passing `runRestore(restore: () => Promise<void>): Promise<void>` to `VersionHistory`. Pass `restoreBusy: boolean` derived from the active scene ID down to the desk editor and history controls. Keep the existing landing callback and API request shape.

- [ ] **Claim the approved issue.** Recheck #1447 is open and unclaimed, then record the claim per `secure-issue-work` before editing the writing capability.
- [ ] **Write the browser regression** `test_scene_restore_stays_locked_after_switching_away_and_back`. Open A's version history, confirm a restore, and hold its POST using the route capture-and-release pattern in `app/capabilities/writing/e2e/test_mobile_e2e.py`. Wait for the route to be captured. Navigate to B and assert B is editable; return to A, assert the editor is read-only, attempt keyboard input, and assert the text did not change. Check that the Zen shortcut leaves A in the desk. Release the restore and assert the editor shows the restored version and is editable again. Make a new edit and confirm persistence. Release the held request and unregister the handler in cleanup on assertion failure.
- [ ] **Prove the browser test is red for the race.** Run `just test-e2e-file app/capabilities/writing/e2e/test_versions_e2e.py::test_scene_restore_stays_locked_after_switching_away_and_back`. The unmodified app must reach the return to A and fail because A is editable during the held restore.
- [ ] **Write focused runtime tests.** Assert workspace ownership is established before flush, stays live on unmount, rejects a duplicate restore for A, and releases A and B independently when both are held. Assert the Zen guard uses the selected scene, including permitting entry on B during A's restore. Exercise a rejected restore while its panel is mounted: existing failure feedback is shown, the editor unlocks, and the old body is retained. Retain the existing #1448 regression proving B's pending draft saves when A's restore lands.
- [ ] **Implement ownership in the workspace.** Use a synchronous per-scene acquisition guard before the first await and a render-visible lock derived from the same lifecycle. Only the acquiring call releases its lock, in `finally`. Consult the synchronous guard at the common Zen entry point so a stale render cannot accept the shortcut. Keep navigation through the existing flush-first path. Verify that success lands the new body/version and advances the active editor's epoch before an unlocked editor can accept input.
- [ ] **Wire the editor and history panel.** Replace the paper-local busy flag and unmount cleanup with the workspace signal. Feed the lock through `SceneEditor`'s existing editability input so split and proposal guards that read the editor's editability see the same lock. Gate the history restore action on that signal as well. Keep confirm, flush, snapshot, POST, landing and failure handling on the existing path. Do not remove the scene-ID check in the landing handler.
- [ ] **Run the focused checks.** Run `just test-frontend-changed`, then `just test-e2e-file app/capabilities/writing/e2e/test_versions_e2e.py`. The frontend checks and all version-history browser cases must pass, including the formerly red regression. The implementer records exit codes and the relevant failing/passing assertions.
- [ ] **Review and verify the assembled change.** Obtain independent task review and whole-branch review. Check lock ownership and release ordering, the unchanged B draft path, and the red/green browser evidence. Run `heavy-slot run "scene restore lock check" -- just check` and read the output; exit 75 is blocked. Run the required targeted checks again if review changes the code under test.
- [ ] **Commit and submit after review and gates pass.** Include the spec, plan, fix and regression together. Use `fix(writing): keep the scene editor locked during restore`, a `User-visible:` line explaining that returning to a restoring scene keeps it read-only until the restore finishes, `Closes #1447`, and the repository's `Assisted-by:` trailer. Open a PR titled “Keep a scene read-only until its version restore finishes” with the red/green and gate evidence. Leave merge to the owner.
