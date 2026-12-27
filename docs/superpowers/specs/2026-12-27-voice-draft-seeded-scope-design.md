# Voice draft seeded scope design (issue #1569)

## Intent

`useVoiceDraft` seeds form fields from a server row in a passive effect. A seed effect from an older render can flush after `beginScope()` cleared the seed refs and re-seed the old scope's row; separately, inputs can be enabled for one render after a new read lands but before its passive seed effect commits. Fix both so stale seeds are ignored and controls stay disabled until the addressed scope has been seeded.

## Goals

- `beginScope()` invalidates every seed effect captured by an earlier render; such an effect returns without touching refs or state.
- `useVoiceDraft` returns `seeded: boolean`: true only when fields for the current `seedKey` have been seeded or reseeded. `beginScope()` makes it false; changing `seedKey` without `beginScope()` makes it false until the new seed commits. A same-scope background refetch stays seeded and keeps the existing merge behavior.
- Both consumers (`AuthorVoiceProfileForm` and `VoiceProfileCard`) gate controls and actions on `seeded`.
- Existing pre-save echo, stamp and dirty-merge behavior is unchanged.

## Non-goals

- No synchronous render derivation or merge-logic rewrite.
- No UI copy or layout change.
- No route, endpoint, schema or migration change.

## Constraints

- React 19 with StrictMode; Biome `correctness.useExhaustiveDependencies` is an error.
- `web/lib/voiceDraft.ts` is shared shell code used by `settings` and `knowledge`, so the change is Lane A.
- Deliberate Biome dependency suppressions are inline with a reason, per `.bestpractices.json`.

## Approaches considered

1. **Generation guard + explicit readiness (chosen).** Guard the seed effect by a scope generation bumped in `beginScope()`, and return a `seeded` boolean from the hook so consumers keep controls disabled until the seed lands. Explicit and testable; touches the shared hook and both consumers.
2. **Layout-effect seeding.** Move the seed and ref-sync effects to `useLayoutEffect` with a generation guard. Library-only, but relies on pre-paint timing and leaves an enabled-input commit the browser never paints; less explicit and harder to assert.
3. **Synchronous render derivation.** Remove the seed effect and compute fields during render. Removes the window, but rewrites subtle pre-save echo, stamp and dirty-merge logic for a minor race; rejected as disproportionate.

## Chosen design

- Add a `scopeGeneration` ref in `web/lib/voiceDraft.ts`, incremented only by `beginScope()`. Each render captures its generation; the seed effect returns immediately when the captured generation no longer matches. The capture is intentionally not a dependency because adding it would re-run the seed immediately after a standalone `beginScope()`; use the repo's inline `biome-ignore lint/correctness/useExhaustiveDependencies: <reason>` convention.
- Add `seededKey` state, set to the current `seedKey` whenever a seed or `reseed` commits and cleared by `beginScope()`. Return `seeded: seededKey !== null && seededKey === seedKey`. A missing (404) row counts as seeded; pending and failed reads do not.
- `AuthorVoiceProfileForm`: include `!seeded` in input `disabled`, the `save()` guard, the discard handler/button, and the submit button. The scope select keeps its existing `busy || loading || dirty` guard so a failed read can still switch to another scope.
- `VoiceProfileCard`: include `!draft.seeded` in `disabled` and its save guard.

## Verification

- Hook tests cover the unseeded render before the seed commit, scope-key change, `beginScope()` clearing, `reseed` staying seeded while the source catches up, missing vs failed rows, and a layout-effect `beginScope()` proving a pending seed from the same commit does not land.
- Component tests preserve the per-book save flow and update the #1566 note that assumed stale default seeding could stand in the loading form.
- A new settings E2E leg holds `GET /api/settings/voice-profile?novel_id=…` while switching scope, releases it, checks controls become enabled with the book's seeded values, makes the first edit and saves.

## Open questions

None.
