# Enable exactOptionalPropertyTypes in the Web TypeScript Config — Design

Date: 2026-12-14. Issue: #1385. Lane: A (one change, tasks per folder, flag last).
Precedent: #1347 (noUncheckedIndexedAccess), closed 2026-12-13 via PRs #1357, #1361, #1365, #1370, #1375, #1380.

## Intent

Enable `"exactOptionalPropertyTypes": true` in `web/tsconfig.json` and clear the 78 errors it surfaces, with no runtime behavior change. With the flag, an optional property declared `prop?: T` rejects an explicit `{ prop: undefined }` value; only an absent key is accepted. Absent and explicitly-undefined stop being interchangeable by accident.

## Evidence (measured 2026-12-14 on branch head c6f8ea7f3, which is remote main)

`pnpm --dir web exec tsc --noEmit --exactOptionalPropertyTypes` reports **78 errors**: TS2375 x42, TS2379 x26, TS2322 x5, TS2345 x3, TS2412 x1, TS2719 x1. Split: 63 production, 15 test. By folder: writing 26, knowledge 24, planning 11, shell (`web/`) 7, setup 5, settings 3, prompts 2, chat 0. The single typecheck config is `web/tsconfig.json` (includes `web/**` and `app/capabilities/*/web/**`); `just check` -> `just typecheck` -> `pnpm --dir web typecheck` (`tsc --noEmit`) is the existing enforcement path. No new gate is added.

## Decision (owner, 2026-12-14)

1. **Dedicated campaign now**, overriding the issue trigger ("start when a folder is next touched"). The flag still lands only when the count reaches zero.
2. **One Lane A change on one branch**, tasks per folder in the issue order (smallest first), flag flip as the final commit. Not seven per-folder PRs: at 78 errors the wave ceremony of #1347 (3,769 errors) costs more than it saves.
3. **Strict per-site rule**: keep declarations strict (`prop?: T`, no `| undefined` widening) and fix call sites with conditional spreads / key omission, so a future smuggled `undefined` still fails the build. Exception — widen only where explicit `undefined` is the signal the receiver acts on, so omission would change behavior:
   - `web/components/markdownComponents.tsx` `MarkdownImage` props (`alt`, `src`): React's `ImgHTMLAttributes` always supplies these as `string | undefined`; there is no call site of ours to spread.
   - `app/capabilities/setup/web/connectionSecrets.ts` `setSecrets` patch type: the store applies `{...store, ...patch}` and callers write `undefined` deliberately to clear a field; omission would keep the old value.
   - `app/capabilities/knowledge/web/entityCreate.ts` `EntityRelationRow.chosenId`: `updateRelation` writes explicit `undefined` to clear a stale pick when the target changes; omission would preserve it.
4. **Generated schema is never hand-edited.** `web/lib/api/schema.d.ts` targets are fixed at call sites by conditional spreads. Where the schema distinguishes absent from carried `null`/value, absence must be produced, not `undefined`: `RelationPatch.note` (`model_fields_set`: carried null = cleared, absent = untouched — `RelationChanges.note` is `string | null`; `relationType` is `string | undefined` only), `SceneAggregateUpdate.expected_version` (absent = explicit overwrite / last-writer-wins), the setup/probe bodies (mutually exclusive fields, `ai_disabled` rides on `connection === undefined`), router search params (clearing a URL key requires deletion).

## Approaches considered

- **Dedicated campaign, one change** (chosen): predictable, one PR, one CI cycle; risk is a large diff, mitigated by per-folder tasks each with its own review and E2E leg.
- **Folder waves as #1347 ran them**: faithful to the issue trigger and order, but seven PR ceremonies for a change whose largest folder is 26 errors; rejected by the owner in favor of the campaign.
- **Widen-everywhere** (add `| undefined` to every rejecting declaration): smallest diff, but blurs absent vs undefined everywhere and weakens the flag's purpose; rejected in favor of strict call sites with the three exceptions above.
- **Wait for the trigger**: rejected; the owner chose the campaign, and 78 is small enough to burn down deliberately.

## Tasks (order is cumulative; counts derive from one captured tsc output per task)

1. Prompts (2 -> total 76), 2. Settings (3 -> 73), 3. Setup (5 -> 68), 4. Shell/web (7 -> 61), 5. Planning (11 -> 50), 6. Knowledge (24 -> 26), 7. Writing (26 -> 0), 8. Flag flip in `web/tsconfig.json` (plain typecheck, build and `just check` green under the flag; PR closes #1385).

Each folder task: capture baseline count once, fix only that folder's sites (conditional spread / omission; the three widening exceptions only where listed), confirm the folder reports zero under the CLI flag and the repo total dropped by exactly that folder's count, run the folder's targeted vitest files, `just check`, and the folder's E2E leg. No `as`/`any`/`@ts-expect-error` silencing; pre-existing casts stay.

## Non-goals

No behavior change. No wire-payload change: absent stays absent, `null` stays `null`, carried values unchanged. No other strictness flags in the same pass. No per-folder tsconfig split. No new gate, script, or CI job. Nothing lands with errors remaining.

## Risks

- Knowledge carries 24 errors (22 production) and the deliberate-clear cases; it is the task that can surprise.
- Writing's router-params fix (`InspectorDock`) changes code shape (delete the `scene` key instead of setting `undefined`); the reviewer must confirm search-param clearing still works.
- Conditional-spread chains repeat along the `refusal` path (page -> dialog primitive -> `useModalKeys`); each hop must omit, not forward `undefined`, and must preserve legible JSX.