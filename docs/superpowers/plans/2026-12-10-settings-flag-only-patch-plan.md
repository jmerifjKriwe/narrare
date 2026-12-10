# Settings Flag-Only PATCH Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the AI master switch PATCH `{ ai_disabled }` alone, so a language change in another tab can no longer be overwritten by the switch's read-then-write (issue #1221).

**Architecture:** One seam, one task. `SettingsUpdate.locale` becomes optional (absent = keep stored value, explicit `null` = follow-browser, `{}` refused), the service write guards `locale` with `model_fields_set` like every sibling field, `useSetAiDisabled` drops its GET and sends the flag only, clients are regenerated, and the existing settings E2E gains the flag-only-preserves-locale leg.

**Tech Stack:** Python 3.14, Pydantic v2, FastAPI; React + React Query + openapi-fetch (generated TS client); pytest, vitest, Playwright E2E via `just`.

**Spec:** `docs/superpowers/specs/2026-12-10-settings-flag-only-patch-design.md`

## Global Constraints

- Read `docs/_shared/CONSTRAINTS.md` and the spec before touching code.
- English in code, tests, comments (CONSTRAINTS rule 5).
- One capability folder: all hand edits stay under `app/capabilities/settings/`
  except generated files under `web/lib/api/`. `web/lib/query.ts` and every
  other locale-carrying caller stay untouched.
- Generated files are never hand-edited; they come from `just generate` only.
- No `--no-verify`, no force push. The task commit ends with trailer
  `Assisted-by: OpenCode (glm-5.3-flash)`, added via
  `git commit --trailer`. Commit subject carries no issue number; the body
  carries `Closes #1221`.
- TSX tests run via vitest, never `just test-file` (that recipe is pytest-only):
  `pnpm --dir web exec vitest run <path>`.
- A failing test is never skipped or re-rolled; root-cause it or report it.

## Review Focus

- Flag-only PATCH when the stored locale is `None` (browser-follow): stays `None`, never resurrected.
- PATCH carrying both explicit `locale: null` and `ai_disabled`: clears the locale AND sets the flag (both `model_fields_set` paths fire).
- `{}` and `{ "ai_disabled": null }` are both refused 422 and the stored row is untouched.
- Cross-tab shape: locale written first (the other tab), then flag-only PATCH (this tab) — language standing at the end is the newer choice. Simulated as two sequential PATCHes in E2E; the unit test pins the same ordering at the API.
- Other callers still carrying locale (language switch, profile save) behave exactly as before — existing `language.test.tsx` / `SettingsPage.test.tsx` suites stay green untouched.

---

### Task 1: Flag-only settings PATCH (backend + frontend + generated + E2E)

**Files:**

- Modify: `app/capabilities/settings/schemas.py` (`locale` field :88, law comment :83-87, add empty-body `model_validator`; follow the pattern at `app/capabilities/chat/schemas.py:65-70`)
- Modify: `app/capabilities/settings/service.py` (guard :51 with `model_fields_set`; fix comment :37-38)
- Modify: `app/capabilities/settings/router.py` (PATCH docstring :398-404 only)
- Modify: `app/capabilities/settings/web/aiRulesQuery.ts` (`useSetAiDisabled` :237-265)
- Test: `app/capabilities/settings/tests/test_settings.py` (`test_an_omitted_locale_is_refused` :169, keep `test_null_returns_the_choice_to_the_browser` :178 and `test_the_ai_switch_round_trips_and_a_carried_null_is_refused` :368 passing)
- Test: `app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx` (`describe("the switch's two directions")` :116; body assertions :131, :190, :232; refusal :235)
- Test: `app/capabilities/settings/e2e/test_settings_e2e.py` (`test_the_writes_never_wipe_a_standing_sibling` :458, `test_the_refusals_keep_every_answer` :414)
- Modify (docstring wording only): `app/capabilities/settings/e2e/conftest.py:109-111` (`seed_settings` docstring)
- Generated (by `just generate`, never hand-edited): `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

**Interfaces:**

- Consumes: `PATCH /api/settings` with `SettingsUpdate` body; generated client `client.PATCH("/api/settings", …)` from `@shell/lib/api/client`.
- Produces: `SettingsUpdate.locale` optional — absent keeps, carried `null` clears to browser-follow, carried value validates/stores as today; `{}` refused 422. `useSetAiDisabled(): UseMutationResult<void, WireError, { ai_disabled: boolean }>` — signature unchanged, so `diagnoseSection.tsx` needs no edit. Generated `SettingsUpdate` request type has `locale?: string | null`.

- [ ] **Step 1: Write the failing backend tests** in `test_settings.py`

Replace `test_an_omitted_locale_is_refused` (:169-175) with two tests, following the assertion style of `test_the_ai_switch_round_trips_and_a_carried_null_is_refused` (:368-390):

```python
async def test_a_flag_only_patch_keeps_the_stored_locale() -> None:
    # seed locale "de" standing; PATCH {"ai_disabled": True}
    # expect 200, locale still "de", ai_disabled True
    # then seed locale None (browser-follow); PATCH {"ai_disabled": False}
    # expect locale still None — a flag-only patch never resurrects a choice

async def test_a_carried_null_locale_and_the_flag_apply_together() -> None:
    # seed locale "de"; PATCH {"locale": None, "ai_disabled": True}
    # expect locale None AND ai_disabled True (both model_fields_set paths fire)

async def test_an_empty_patch_is_refused() -> None:
    # PATCH {} -> 422; stored row unchanged
```

- [ ] **Step 2: Run the new tests, verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_settings.py -k "flag_only or empty_patch"`
Expected: FAIL — flag-only PATCH is refused 422 today (locale required).

- [ ] **Step 3: Make `locale` optional and refuse `{}` in `schemas.py`**

`locale: str | None = Field(default=None, max_length=LANGUAGE_TAG_MAX_LENGTH)`; add a `model_validator(mode="after")` (import per `chat/schemas.py:7,65-70`) raising when `not self.model_fields_set`. Rewrite the law comment (:83-87): absent locale keeps the stored answer, carried null hands back to the browser, `{}` is a client bug.

- [ ] **Step 4: Guard the locale write in `service.py`**

Move :51 behind `if "locale" in update.model_fields_set:` to match :52-79. Correct the "locale is always carried" comment (:37-38).

- [ ] **Step 5: Restate the law in the router docstring** (`router.py:398-404`): locale optional/absent-keeps, explicit null clears, other fields partial as before.

- [ ] **Step 6: Run the backend tests, verify they pass**

Run: `just test-file app/capabilities/settings/tests/test_settings.py`
Expected: PASS (whole file, including the unchanged null-clears and AI round-trip tests).

- [ ] **Step 7: Write the failing frontend tests** in `diagnoseSection.test.tsx`

In `describe("the switch's two directions")`: the off→on body assertion (:131) and on→off assertion (:190) become exactly `{ ai_disabled: false }` / `{ ai_disabled: true }` with no `locale` key; replace the `a null stored locale rides as null` test (:225-234) with the same flag-only assertion (there is no stored-locale read to ride). Assert the mutation path performs no GET before the PATCH (the scripted transport at :40-57 records requests; restructure the script only as needed for these tests — other describes using the GET script stay untouched). The refused-write test (:235) stays as is.

Run: `pnpm --dir web exec vitest run ../app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx`
Expected: FAIL — bodies still carry `locale`, GET still happens.

- [ ] **Step 8: Simplify `useSetAiDisabled`** in `aiRulesQuery.ts:237-265`

Delete the GET (:252), its error gate (:253-255), and `locale` from the PATCH body (:257); PATCH body is `{ ai_disabled }`. Keep the `enrich(..., "AI switch")` error path (:259) and the success invalidation (:261-263) unchanged. Rewrite the docblock (:237-248): the flag moves alone; drop the "same door that carries locale and theme" claim (theme has its own endpoint, `router.py:412`).

- [ ] **Step 9: Run the frontend tests, verify they pass**

Run: `pnpm --dir web exec vitest run ../app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx`
Expected: PASS.

- [ ] **Step 10: Regenerate the clients**

Run: `just generate`
Then: `git status --porcelain -- web/lib/api/`
Expected: only `web/lib/api/openapi.json` and `web/lib/api/schema.d.ts` changed (`locale` leaves `required`; `locale?: string | null`). Any other generated drift means stop and report to the coordinator, do not commit it.

- [ ] **Step 11: Extend the E2E leg** in `test_settings_e2e.py`

In `test_the_writes_never_wipe_a_standing_sibling` (:458, seeds `locale="en"` at :464): add a flag-only `patch_settings({"ai_disabled": True})` and assert `read_settings()` still reports `locale == "en"` with the flag set — this is the cross-tab shape (other tab's locale write, then this tab's flag-only write). In `test_the_refusals_keep_every_answer` (:414): add `patch_settings({})` → 422 with every stored answer kept. Fix the stale `seed_settings` docstring (`e2e/conftest.py:109-111`); its `{"locale": None}` payload is unchanged.

- [ ] **Step 12: Run the gates and read the output**

Run: `just test-e2e-file app/capabilities/settings/e2e/test_settings_e2e.py`
Expected: PASS.
Run: `just check-generated`
Expected: clean (no stale-generated output).
Run: `just check`
Expected: PASS.
Run: `pnpm --dir web exec vitest run ../web/lib/language.test.tsx ../app/capabilities/settings/web/SettingsPage.test.tsx`
Expected: PASS, untouched (Review Focus: existing locale callers unaffected).

- [ ] **Step 13: Commit the seam**

```bash
git add app/capabilities/settings web/lib/api/openapi.json web/lib/api/schema.d.ts
git commit -m "fix(settings): patch the AI flag without carrying the locale" \
  -m "User-visible: Toggling the AI master switch no longer reverts a language choice made in another tab." \
  -m "Closes #1221" \
  --trailer "Assisted-by: OpenCode (glm-5.3-flash)"
```

Expected: hook passes (commit through the pipe would hide hook failure — check the exit code, do not pipe through `tail`).
