# Atelier settings: explicit inheritance source — plan

- Design: `docs/superpowers/specs/2026-12-01-atelier-settings-inheritance-design.md`
- Issue: #905
- Lane: A
- Branch: `feat/905-atelier-settings`
- Stitch authority: project `15314899202287259920`, screen
  `Atelier-Einstellungen — Atelier-Standard (Entwurf) — Narrare`

Each task is a seam: the behavior, its tests and the surface that proves it land
together. The implementer runs the task's gates and reports the exact commands
and output; the reviewer reads the task diff before the next task starts. The
whole-branch review runs once at the end.

## Task 1 — Atelier storage, migration and setup write

**Seam:** the four wizard answers have a user-scoped home, existing installs
are backfilled, and setup writes the row.

**Files**

- `app/kernel/contracts/user.py` — four nullable columns.
- `app/kernel/db/migrations/versions/<new>_users_carry_atelier_answers.py` —
  add columns, backfill from the oldest novel per user, downgrade raises the
  house refusal (ADR-103:197-199; `CONTRIBUTING.md:162-163`).
- `app/capabilities/setup/service.py` — write the four answers to `User` as
  well as the novel.
- `app/capabilities/setup/tests/test_setup.py` — assert both rows carry the
  answers, including the demo path.
- `app/kernel/db/tests/test_migrations.py` — replay test: upgrade to the
  predecessor, seed two users with differently aged novels, upgrade to head,
  assert each user's oldest book supplied its answers.
- `app/capabilities/setup/e2e/test_setup_e2e.py` — the setup DB assertions
  read the user row too.

**Steps**

1. Add the columns with the same shapes as `novels`
   (`app/kernel/contracts/novel.py:52-57`).
2. Backfill with `DISTINCT ON (user_id) ... ORDER BY user_id, created_at ASC`;
   archived books count, matching `NovelRepository.oldest()`.
3. In `SetupService.complete`, set the four user fields before the commit.
4. Keep the novel write unchanged: the setup book still carries its own
   answers.

**Gates**

- `just test-file app/capabilities/setup/tests/test_setup.py`
- `just test-file app/kernel/db/tests/test_migrations.py`
- `just test-file app/capabilities/setup/e2e/test_setup_e2e.py`
- `just check`

## Task 2 — Writing inherits from the user row

**Seam:** `create_novel` reads the atelier row; the oldest-book path and its
tests are gone.

**Files**

- `app/capabilities/writing/service.py` — copy the four fields from the
  already-read `user`; remove the `oldest()` call and the stale docblock.
- `app/capabilities/writing/repository.py` — remove `oldest()` if Task 2's
  search confirms no other caller.
- `app/capabilities/writing/tests/test_novel_inheritance.py` — seed the user
  row instead of the oldest novel; add the critical case: editing a
  non-oldest book does not change the atelier answers a new book inherits.
- `app/capabilities/writing/e2e/conftest.py` — update the
  `installed_with_atelier` fixture and the no-source helpers to the user-row
  source.

**Steps**

1. `create_novel` uses `user.author_typology` etc.; one read, no source novel.
2. Keep column-by-column NULL copying; no guessed defaults.
3. Delete `NovelRepository.oldest()` and its tests only after `rg "oldest\\("`
   shows no caller outside the removed path.
4. Update the module docstrings that name the oldest book as the source.

**Gates**

- `just test-file app/capabilities/writing/tests/test_novel_inheritance.py`
- `just check`
- `rg -n "oldest\\(" app/capabilities/writing` (no surviving source use)

## Task 3 — Settings API carries the atelier fields

**Seam:** `/api/settings` reads and writes the four fields with kernel
validation; generated types follow.

**Files**

- `app/capabilities/settings/schemas.py` — add the four fields to
  `SettingsRead`; add them to `SettingsUpdate` with the kernel validators.
- `app/capabilities/settings/service.py` — apply the four fields under
  `model_fields_set`.
- `app/capabilities/settings/router.py` — map the fields in `_settings()`.
- `app/capabilities/settings/tests/test_settings.py` (or the existing settings
  API test file) — read/write/partial/validation cases.
- Generated: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts` via
  `just generate`.

**Steps**

1. Reuse the value vocabulary and bounds from `app/kernel/contracts/novel.py`;
   do not import setup or writing.
2. `SettingsUpdate` stays partial: absent means untouched; `null` means clear.
3. Keep `locale` always carried by the PATCH contract.
4. Regenerate and commit the generated files with the input change.

**Gates**

- `just test-file app/capabilities/settings/tests/test_settings.py`
- `just generate`
- `CI=true just check-generated`
- `just check`

## Task 4 — `/settings` Atelier-Standard form

**Seam:** the Stitch section is live on `/settings`, with its own dirty state
and explicit save.

**Files**

- `app/capabilities/settings/web/AtelierDefaultsForm.tsx` (new).
- `app/capabilities/settings/web/SettingsPage.tsx` — mount the section in the
  Stitch draft's position; update the page docblock from one dirty form to two
  independent forms.
- `app/capabilities/settings/web/i18n/{de,en,fr}.json` — section, fields,
  options, notes, save/refusal copy.
- `app/capabilities/settings/web/SettingsPage.test.tsx` or a new
  `AtelierDefaultsForm.test.tsx` — dirty/diff-only save, null answers, refusal
  restore, accessibility names.
- `web/lib/query.ts` — only if the manual `SettingsChanges` type needs the four
  fields; prefer the generated schema.

**Steps**

1. Build the four controls in the draft's geometry: typology cards, dramatic
   form select, AI-role cards, canon slider with named stops.
2. Labels are settings-local (no writing import); values/bounds come from the
   kernel constants.
3. The save is diff-only and carries `locale`; a refusal restores the stored
   row.
4. The section is reachable and labelled; the existing loading/outage faces
   cover it because it reads the same `useSettings` row.
5. Update the page contract comment: two dirty forms, each independent.

**Gates**

- `CI=true pnpm --dir web exec vitest run ../app/capabilities/settings/web/SettingsPage.test.tsx ../app/capabilities/settings/web/AtelierDefaultsForm.test.tsx`
- `just check`
- `just build`

## Task 5 — Inheritance copy and per-book scope

**Seam:** both notes tell the truth: per-book overrides vs atelier defaults.

**Files**

- `app/capabilities/writing/web/i18n/{de,en,fr}.json`:
  - `writing.settings.inheritance` becomes "applies to this book; new books
    inherit the atelier standard".
  - `writing.shelf.dialog.inheritance` names all four answers, including the
    author typology.
- `app/capabilities/writing/web/BookSettings.tsx` — the stale header comment
  that says the note is already true is updated.
- `app/capabilities/writing/web/BookSettings.test.tsx` and
  `app/capabilities/writing/e2e/test_shelf_e2e.py` — the literal wording
  assertions follow the new copy.

**Steps**

1. Keep the new-book note's atelier claim; it becomes true after Task 1–3.
2. Name all four answers in the note; do not name the oldest book.
3. State the per-book override in the book-settings footer.

**Gates**

- `CI=true pnpm --dir web exec vitest run ../app/capabilities/writing/web/BookSettings.test.tsx`
- `just test-e2e-file app/capabilities/writing/e2e/test_shelf_e2e.py -k new_book`
- `just test-e2e-file app/capabilities/writing/e2e/test_shelf_e2e.py -k empty_shelf`
  (or the whole file). No test name contains `inheritance`, and
  `just test-e2e-file` flattens a quoted `-k "a or b"` expression, so the two
  note-carrying legs run as two invocations.
- `just check`

## Task 6 — E2E leg, ledger and close-out

**Seam:** the browser proves the atelier save and the two-scope inheritance;
the gap ledger and the issue close from the same change.

**Files**

- `app/capabilities/settings/e2e/test_settings_e2e.py` — set the four atelier
  values on `/settings`, reload, assert persistence and the dirty/save faces.
- `app/capabilities/writing/e2e/test_shelf_e2e.py` — seed the atelier answers
  through the settings PATCH; create a book; assert the stored four answers;
  edit a non-oldest book; create another book; assert the atelier values still
  win.
- `app/capabilities/writing/e2e/conftest.py` — helpers for the atelier write
  and the new-book read if the existing ones no longer fit.
- `docs/design/stitch/gaps/2026-11-16-w4.md` — row 24 moves to resolved with
  the commit/PR reference.
- `docs/superpowers/follow-ups.md` — #905 closes with the PR; the W4 index row
  stays open until its other children close.

**The coverage split (deliberate).** The settings suite drives the
Atelier-Standard form and proves the browser save; the writing suite seeds the
atelier answers through the settings PATCH and proves the inheritance through
the real API. There is no cross-capability browser import.

**Steps**

1. Add the settings E2E leg; use the real API and the real settings row.
2. Add the writing two-scope leg; the no-source case becomes "user row has no
   answers", not "no oldest novel".
3. Update the gap ledger row and the follow-ups page in the same change.
4. Run the affected E2E files and the whole-branch review.
5. Close #905 from the merge commit (`Closes #905`); #865 stays open.

**Gates**

- `just test-e2e-file app/capabilities/settings/e2e/test_settings_e2e.py`
- `just test-e2e-file app/capabilities/writing/e2e/test_shelf_e2e.py`
- `just verify affected`
- `just check-generated`

## Whole-branch review

After Task 6: one independent reviewer reads the whole diff from `main`,
including the design doc and plan, the migration and the E2E leg. One fix round
answers every `Important`/`Nit` finding; the scoped re-review reads only the
fix diff. Nothing merges before that review is green.

## Commit grammar

- Task 1: `refactor(writing): give the atelier an explicit inheritance home`
  (hidden type; the storage lands before any surface reads it).
- Task 2: `refactor(writing): inherit the atelier answers from the user row`
  (hidden type; no user-visible change on its own).
- Task 3: `refactor(settings): expose the atelier answers on the settings API`
  (hidden type; landed as `d57f109d3` — no surface read the fields yet, so no
  user can observe it and no `User-visible:` line applies).
- Task 4: `feat(settings): add the Atelier-Standard section`
  with a real `User-visible:` line.
- Task 5: `fix(writing): name the atelier and per-book scopes honestly`
  with a real `User-visible:` line.
- Task 6: `test(e2e): prove atelier inheritance from the settings surface`
  (hidden type) plus the ledger update where it belongs.

Every agent commit ends with
`Assisted-by: OpenCode (<model>)`; author and committer stay the human. No
`--no-verify`, no force push.
