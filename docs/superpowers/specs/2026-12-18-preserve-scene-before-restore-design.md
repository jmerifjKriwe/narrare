# Preserve the saved scene before restoring a version

Writers must be able to recover the last autosave B after restoring a manual
version A. The clean editor currently offers no extra snapshot step, so B can
disappear even when saving succeeded.

## Approaches

The approved approach protects every caller inside the existing restore
transaction. A separate client snapshot would leave a race and could persist
after a failed restore. Saving every predecessor unconditionally would duplicate
the latest snapshot when the user already saved it.

## Contract

Keep the existing editor lock, flushed version stamp, conflict response and no-op behavior.
Use the existing user-scoped version history and one request transaction.
No new API, schema, version kind, UI control or dependency. Use isolated synthetic data only.

Under the book lock, use the refreshed scene after target and stamp validation.
If content changes, snapshot the outgoing body using the existing manual snapshot
path unless the newest version already matches. Preserve the target's restore
event and provenance as the newest row. A failure after preservation rolls back
both history and scene. Equal content and conflicts must add no rows.

Use the existing history UI to get from A through autosaved B back to A and
then B. Retain the pending-restore navigation regression from 6fe119c88.
Parallel save handling outside restore is a separate change.
