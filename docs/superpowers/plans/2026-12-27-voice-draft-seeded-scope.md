# Voice Draft Seeded Scope Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop a stale `voiceDraft` seed effect from re-seeding after `beginScope()`, and keep the voice forms disabled until the addressed scope has been seeded.

**Architecture:** `useVoiceDraft` gets a per-render scope generation that `beginScope()` bumps, so effects captured by an older render return immediately, plus a `seededKey` state that makes the hook return `seeded: boolean`. `AuthorVoiceProfileForm` and `VoiceProfileCard` include `!seeded` in their disabled/action guards. A new settings E2E leg holds the per-book profile read and proves the scope switch cannot edit an unseeded form.

**Tech Stack:** React 19, TypeScript, Vitest + Testing Library, TanStack Query, Playwright + pytest, Biome.

**Spec:** `docs/superpowers/specs/2026-12-27-voice-draft-seeded-scope-design.md`

## Global Constraints

- `web/lib/voiceDraft.ts` is shared shell code used by `settings` and `knowledge`; the change is Lane A.
- React 19 StrictMode; Biome `correctness.useExhaustiveDependencies` is an error.
- No change to merge, pre-save echo, stamp or 404 semantics.
- No new route, endpoint, schema or user-visible copy.
- Nothing is committed before task review is green; commit trailers follow the repo rules (`User-visible:` line for `fix`, `Assisted-by: OpenCode (<model>)`).

## Review Focus

- A book with no override resolves to the default row (404/default path) and still counts as seeded.
- A same-scope background refetch stays seeded and keeps dirty-merge behavior.
- `beginScope()` followed immediately by an already-available `ok` read must not enable controls before the new seed renders.
- `reseed` after a save keeps the same scope enabled while the old source version is still present.
- A failed profile read never enables controls, regardless of prior seeding.

---

### Task 1: Hook generation guard and `seeded` readiness

**Files:**
- Modify: `web/lib/voiceDraft.ts`
- Test: `web/lib/voiceDraft.test.ts`

**Interfaces:**
- Consumes: existing `VoiceDraftSource<Row>`, `VoiceDraftConfig<Row, F>`.
- Produces: `useVoiceDraft(...)` return gains `seeded: boolean`. `seeded` is true only when the current `seedKey` has been seeded or reseeded; `beginScope()` clears it; changing `seedKey` without `beginScope()` makes it false until the new seed commits.

- [ ] **Step 1: Write failing tests in `web/lib/voiceDraft.test.ts`**

Extend `setup()` to record each hook render, or use a probe component for the render-sequence checks. Add these tests:

```ts
it("reports seeded only after the addressed scope's seed lands", () => {
  const { renders, hook } = setup({ status: "ok", row: V1, version: "v1" });
  expect(renders[0]).toMatchObject({ seeded: false, fields: EMPTY });
  expect(renders.at(-1)).toMatchObject({ seeded: true, fields: toFields(V1) });
  expect(hook.result.current.seeded).toBe(true);
});

it("a scope key change reports unseeded until the new seed commits", () => {
  const { switchScope, update, hook } = setup({ status: "ok", row: V1, version: "v1" });
  switchScope("scope-2", { status: "pending" });
  expect(hook.result.current.seeded).toBe(false);
  update({ status: "ok", row: V2, version: "v1" });
  expect(hook.result.current.seeded).toBe(true);
  expect(hook.result.current.fields).toEqual(toFields(V2));
});

it("beginScope blanks and clears seeded; the next row restores it", () => {
  const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
  act(() => hook.result.current.beginScope());
  expect(hook.result.current.fields).toEqual(EMPTY);
  expect(hook.result.current.seeded).toBe(false);
  update({ status: "ok", row: V2, version: "v2" });
  expect(hook.result.current.seeded).toBe(true);
});

it("reseed marks the current scope seeded before the source catches up", () => {
  const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
  act(() => hook.result.current.reseed(toFields(V2), "v2"));
  expect(hook.result.current.seeded).toBe(true);
  update({ status: "pending" });
  expect(hook.result.current.seeded).toBe(true);
  update({ status: "ok", row: V2, version: "v2" });
  expect(hook.result.current.seeded).toBe(true);
});

it("a missing row counts as seeded and a failed row does not", () => {
  const missing = setup({ status: "missing" });
  expect(missing.hook.result.current.seeded).toBe(true);
  cleanup();
  const failed = setup({ status: "failed" });
  expect(failed.hook.result.current.seeded).toBe(false);
});
```

Add the deterministic re-entrancy test with a component that calls `beginScope()` in a layout effect before the passive seed effect can flush:

```tsx
it("beginScope in a layout effect stops the same commit's pending seed", () => {
  let latest: ReturnType<typeof useVoiceDraft<Row, F>> | null = null;
  function Probe() {
    const draft = useVoiceDraft<Row, F>({
      seedKey: "scope-1",
      source: { status: "ok", row: V1, version: "v1" },
      empty: EMPTY,
      textKeys: TEXT_KEYS,
      listKeys: LIST_KEYS,
      toFields,
    });
    latest = draft;
    useLayoutEffect(() => draft.beginScope(), [draft.beginScope]);
    return null;
  }
  render(<Probe />);
  expect(latest?.fields).toEqual(EMPTY);
  expect(latest?.seeded).toBe(false);
});
```

- [ ] **Step 2: Run the tests to verify red**

Run: `pnpm --dir web exec vitest run lib/voiceDraft.test.ts`
Expected: FAIL — `seeded` is undefined, and the layout-`beginScope` probe ends with `V1` fields instead of `EMPTY`.

- [ ] **Step 3: Implement in `web/lib/voiceDraft.ts`**

Add beside the existing state/refs:

```ts
const [seededKey, setSeededKey] = useState<string | null>(null);
const scopeGenerationRef = useRef(0);
const renderGeneration = scopeGenerationRef.current;
```

At the top of the seed effect, before any status check:

```ts
if (renderGeneration !== scopeGenerationRef.current) return;
```

Add an inline suppression with the repo's convention and this reason: `renderGeneration is the generation captured for this render; adding it to deps would re-run the seed after a standalone beginScope and re-seed the blanked scope.`

When a seed is accepted (after the refs are advanced and before the `scopeSwitch` branch), add:

```ts
setSeededKey(seedKey);
```

In `beginScope()`, in addition to the existing ref resets and empty states:

```ts
scopeGenerationRef.current += 1;
setSeededKey(null);
```

In `reseed(next, version)`, set `seededKey` to the same seed key that `reseed` records in `seedKeyRef.current`. In the return object add:

```ts
seeded: seededKey !== null && seededKey === seedKey,
```

Do not add `renderGeneration` to the effect dependency list; keep same-scope version changes keeping `seeded` true so background merges continue.

- [ ] **Step 4: Run the tests to verify green**

Run: `pnpm --dir web exec vitest run lib/voiceDraft.test.ts`
Expected: PASS for all existing and new hook tests.

- [ ] **Step 5: Commit after task review is green**

```bash
git add web/lib/voiceDraft.ts web/lib/voiceDraft.test.ts
git commit -m "fix(web): guard voice draft seeding across scope switches"
```

---

### Task 2: Gate both voice forms on `seeded`

**Files:**
- Modify: `app/capabilities/settings/web/AuthorVoiceProfileForm.tsx`
- Modify: `app/capabilities/knowledge/web/VoiceProfileCard.tsx`
- Modify: `app/capabilities/settings/web/AuthorVoiceProfileForm.test.tsx` (comment and regression flow)
- Test: `app/capabilities/settings/web/AuthorVoiceProfileForm.test.tsx`, `app/capabilities/knowledge/web/VoiceProfileCard.test.tsx`

**Interfaces:**
- Consumes: `draft.seeded: boolean` from Task 1.
- Produces: both forms keep draft inputs and save/discard/submit disabled while the current scope is unseeded; the scope selector retains its independent guard so a failed read can be left.

- [ ] **Step 1: Update `AuthorVoiceProfileForm.tsx` guards**

Read `seeded` from the draft destructuring and include `!seeded` in:

- input `disabled` (currently `busy || loading || readFailed || scopeUnavailable`);
- the `save()` early return;
- the discard button `disabled` and a discard no-op guard;
- the submit button `disabled`; leave the scope select's existing `busy || loading || dirty` guard unchanged so a failed profile read can still switch scope.

- [ ] **Step 2: Update `VoiceProfileCard.tsx` guards**

Include `!draft.seeded` in `disabled` (currently `busy || profile.isPending || readFailed`). Since `saveDisabled = disabled || !draft.dirty`, the save button follows; ensure the `save()` handler also returns while `disabled` or `saveDisabled` (add the guard if it is not already present).

- [ ] **Step 3: Update the component test note and flow**

In `AuthorVoiceProfileForm.test.tsx:280-284`, replace the comment that says a stale default seed can still stand in the loading form with one stating that controls stay disabled until the addressed scope is seeded. Keep the per-book save test waiting for the addressed scope, editable controls and book values, then immediately editing and saving; no assertion should depend on the old stale-seed behavior. Keep the failed-profile-read test asserting the scope picker stays enabled while the inputs rest.

- [ ] **Step 4: Run the component tests**

Run:
- `pnpm --dir web exec vitest run ../app/capabilities/settings/web/AuthorVoiceProfileForm.test.tsx`
- `pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/VoiceProfileCard.test.tsx`

Expected: PASS for both files, including the per-book save flow and the existing knowledge-card save/merge/404 tests.

- [ ] **Step 5: Commit after task review is green**

```bash
git add app/capabilities/settings/web/AuthorVoiceProfileForm.tsx \
        app/capabilities/knowledge/web/VoiceProfileCard.tsx \
        app/capabilities/settings/web/AuthorVoiceProfileForm.test.tsx
git commit -m "fix(web): keep voice forms disabled until their scope is seeded"
```

---

### Task 3: E2E leg for a held per-book profile read

**Files:**
- Modify: `app/capabilities/settings/e2e/test_author_voice_profile_e2e.py`

**Interfaces:**
- Consumes: existing helpers in `test_author_voice_profile_e2e.py` (`_scope`, `_await_profile`, novel creation) and the route-hold pattern from `test_settings_e2e.py:172-200`.

- [ ] **Step 1: Add the new E2E test**

Add a test that:
1. Seeds the default voice profile and two novels, opens `/settings`, and confirms the default form is editable.
2. Registers `page.route("**/api/settings/voice-profile*", handler)` before switching scope. The handler holds only the `GET` whose query carries the book's `novel_id`, appending the `Route` to a `held` list; all other requests call `route.continue_()`.
3. Selects the book scope, waits for the held request with a bounded `page.wait_for_timeout(50)` loop (keeping Playwright's synchronous dispatcher pumping), and asserts the profile input is disabled while the read is in flight.
4. Releases the held route with `route.continue_()` inside `page.expect_response(...)`, unroutes in `finally` with suppressed cleanup, and asserts the input becomes enabled only with the book's seeded value.
5. Immediately enters a distinct first edit, saves, and asserts the book's profile API row carries it while the default row is unchanged.

- [ ] **Step 2: Run the E2E file**

Run: `just test-e2e-file app/capabilities/settings/e2e/test_author_voice_profile_e2e.py`
Expected: PASS for the existing scope round-trip and the new held-GET leg.

- [ ] **Step 3: Commit after task review is green**

```bash
git add app/capabilities/settings/e2e/test_author_voice_profile_e2e.py
git commit -m "test(e2e): hold the voice profile read across a scope switch"
```

---

### Final verification

- [ ] Run `pnpm --dir web exec vitest run lib/voiceDraft.test.ts`
- [ ] Run `pnpm --dir web exec vitest run ../app/capabilities/settings/web/AuthorVoiceProfileForm.test.tsx`
- [ ] Run `pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/VoiceProfileCard.test.tsx`
- [ ] Run `just test-e2e-file app/capabilities/settings/e2e/test_author_voice_profile_e2e.py`
- [ ] Run the gated check: `heavy-slot run "issue-1569 check" -- just check`
