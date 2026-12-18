# Keep the scene editor locked through a restore

[#1447](https://github.com/jmerifjKriwe/narrare/issues/1447) · approved direction, 2026-12-17

## Intent

Returning to a scene while a version is still restoring must not let a writer type text that can disappear or overwrite the restored version. Today the write lock belongs to the mounted scene editor; switching scenes destroys it while the restore request continues. PR #1448 already protects an unrelated scene's draft when the restore lands.

## Approaches

- **Workspace-owned lock per scene (chosen).** The restore keeps its lock across editor remounts. The writer can navigate and work on another scene while it runs.
- **Pause navigation.** Keeps the original editor mounted, but prevents the writer from moving to another scene even though that scene is safe to edit.
- **Stamp drafts when typed.** Can prevent a stale autosave from overwriting the restored version, but cannot preserve keystrokes that the landing handler discards before autosave runs.

## Behavior

- Acquire the lock before flushing pending changes. Keep it through the restore request and successful landing, including installation of the restored body and version in any active editor.
- Restrict editing and Zen entry for the restoring scene. Navigation and editing of other scenes remain available.
- The operation that acquired the lock releases it on success or failure. Closing the history panel or leaving the scene does not release it. Keep existing failure reporting.
- Retain the current scene-scoped autosave discard and document reset. A restore landing on an inactive scene must leave the active scene's draft intact.

This is a writing workspace change; the restore endpoint, version checks, and autosave conflict behavior stay as they are. Add a deterministic browser regression in the existing version-history suite: hold the response, leave and return, verify that typing cannot change the pending document, release the response, and verify that the restored text is shown and subsequent edits save. Keep the existing cross-scene draft regression.
