# Atelier settings: explicit inheritance source — design

- Issue: #905 (W4 follow-up, `area: writing`, owner decision: path A)
- Date: 2026-12-01
- Lane: A (schema change + new user-visible settings surface)
- Stitch authority: `Atelier-Einstellungen — Atelier-Standard (Entwurf) — Narrare`,
  project `15314899202287259920` (generated 2026-12-01, owner-approved)
- Related: W4 design `docs/superpowers/specs/2026-11-16-frontend-rebuild-w4-design.md`,
  gap ledger row 24 `docs/design/stitch/gaps/2026-11-16-w4.md`

## Why

`create_novel` copies the four wizard answers (`author_typology`,
`dramatic_form`, `ai_role`, `canon_strictness`) from `NovelRepository.oldest()`
(`app/capabilities/writing/service.py:203`). The new-book dialog says the book
inherits them from the atelier (`writing.shelf.dialog.inheritance`). That is
only true while the oldest book is the setup book and nobody edits the four
answers on another book. W4 Task 19 made every book's answers editable
(`BookSettings.tsx:720-880`), so a non-oldest book can now diverge invisibly:
the user edits book B, creates a new book, and gets book A's answers.

The fix is an explicit atelier source, not a different book. The four answers
move to the user row, the settings surface owns them, and a new book inherits
them from there. Per-book answers remain per-book overrides.

## Goals

- New books inherit the four wizard answers from an explicit atelier row.
- The atelier row is editable on `/settings`, in a new "Atelier-Standard"
  section, with its own explicit save.
- Per-book edits on `BookSettings` keep working and do not mutate the atelier
  defaults.
- Existing installations keep their current inheritance answers: the migration
  backfills the new user columns from the oldest novel.
- The new-book note and the book-settings footer tell the truth about the two
  scopes.

## Non-goals

- No change to the per-book wizard controls or their PATCH contract.
- No atelier defaults for `author_name` / `daily_goal_words`; those already
  live on the user row.
- No new atelier concept for other capabilities.
- No retroactive rewrite of existing books when the atelier defaults change.

## Decisions

**D1 — Storage: four nullable columns on `users`.** The atelier is user scope,
like `author_name` and `daily_goal_words` (`app/kernel/contracts/user.py:29-32`).
A separate one-row table adds a join and a lifecycle without a second atelier
to serve. Nullable keeps the honest "no answer" state.

**D2 — Setup writes both rows.** The setup transaction already creates the
user and the setup novel together (`app/capabilities/setup/service.py:43-77`);
it writes the four answers to the user row as well as the novel row. The setup
novel remains that book's own answer; the user row becomes the atelier default.

**D3 — `create_novel` reads the user row.** `_require_user()` already returns
the user. The `oldest()` read and `NovelRepository.oldest()` become unused and
are removed. The copy stays column-by-column, with NULL meaning no answer.

**D4 — Settings API owns the atelier fields.** `SettingsRead` and
`SettingsUpdate` gain the four fields, validated against the kernel
vocabularies (`AUTHOR_TYPOLOGIES`, `AI_ROLES`, `CANON_STRICTNESS_MIN/MAX`,
`DRAMATIC_FORM_MAX_LENGTH`). The partial-update rule stays `model_fields_set`;
a save carries `locale` as the existing contract requires.

**D5 — The settings UI gets a second dirty form.** The Stitch draft adds a
section with its own save button. The page currently claims one dirty form
(`SettingsPage.tsx:15`); the contract becomes two explicit forms: the existing
`ProfileForm` and a new `AtelierDefaultsForm`. Each keeps its own dirty state
and diff-only save. The page docblock is updated.

**D6 — No cross-capability import.** Settings cannot import writing's field
components. The kernel already holds the value vocabularies; the settings
surface defines its own labels and form layout in the draft's geometry. This
matches writing's own precedent (`BookSettings.tsx:102-105`).

**D7 — Per-book vs atelier copy.** `BookSettings` keeps its four controls as
per-book overrides. Its footer note changes from "new books inherit these
answers" to "these answers apply to this book; new books inherit the atelier
standard". The new-book note names all four answers, including the author
typology it currently omits.

**D8 — Migration backfills from the oldest novel.** The new columns are
nullable; a data step copies the oldest novel's four columns per user, the
exact source `create_novel` uses today. Users without a novel keep NULLs, which
is the honest no-answer and matches today's behavior.

## Data model

`users` gains:

| Column | Type | Null |
|---|---|---|
| `author_typology` | `String(40)` | yes |
| `dramatic_form` | `String(80)` | yes |
| `ai_role` | `String(40)` | yes |
| `canon_strictness` | `Integer` | yes |

The column shapes mirror `novels` (`app/kernel/contracts/novel.py:52-57`).
No defaults: an unanswered atelier stays unanswered.

## Migration

New revision after the current head `25f1cd5a386a`:

1. `add_column` for the four nullable columns.
2. Backfill, one row per user, from the user's oldest novel:
   `DISTINCT ON (user_id) ... ORDER BY user_id, created_at ASC` (archived books
   count, as `oldest()` counts them today).
3. `downgrade` raises the house refusal; the pre-migration dump is the way back
   (ADR-103:197-199; `CONTRIBUTING.md:162-163`).

The backfill stays in the revision rather than a jobs-table job: it is
schema-coupled, a single statement that makes the new shape readable the moment
the schema lands, matching the provider step's precedent (`886b229dae90`).

A replay test upgrades to the predecessor, seeds two users with differently aged
novels, upgrades to head, and asserts each user got its own oldest book's
answers. This is the `test_migrations.py` data-replay pattern
(`app/kernel/db/tests/test_migrations.py:616`).

## API

- `GET /api/settings` returns the four values; `null` is the honest unset.
- `PATCH /api/settings` accepts any subset of the four, validated by the
  kernel constants; the existing `locale`-always-carried rule is unchanged.
- The generated OpenAPI and web types are regenerated with `just generate`;
  `just check-generated` is the gate.

## UI

New `AtelierDefaultsForm` under `app/capabilities/settings/web/`:

- Section heading "Atelier-Standard", subline naming the inheritance and the
  non-retroactive rule.
- Four fields in the Stitch draft's geometry:
  - Autorentyp: three selectable cards (Plotter/Pantser/Plantser).
  - Dramatische Form: select with the canonical forms.
  - KI-Rolle: four selectable cards (Archivar/Co-Autor/Lektor/Sparring).
  - Kanon-Strenge: 1–5 slider with the named stops.
- A muted note: per-book settings can override.
- One explicit primary "Atelier-Standard speichern", disabled while clean,
  with the existing refusal/locale-carried pattern.
- The page's loading/outage faces cover the new form because it reads the same
  `useSettings` row.

The Stitch draft is the geometry authority. The light face is the draft; the
dark face rides the shell's token ladder, like the rest of the settings page.

## Tests

- Migration replay: per-user backfill from the oldest novel.
- `test_novel_inheritance.py`: rewrite the source from oldest novel to user
  row; cover no answer, partial answer, copy-never-mutates-atelier, and the new
  critical case: editing a non-oldest book does not change what a new book
  inherits.
- Settings API tests: read/write the four fields, partial update, validation.
- `SettingsPage`/`AtelierDefaultsForm` unit tests: dirty state, diff-only
  PATCH, refusal restore, null answers.
- Settings E2E: drive the Atelier-Standard form, save, reload and prove
  persistence — the browser save on its own surface.
- Writing E2E: seed the atelier answers through the settings PATCH, create a
  book, assert the four stored answers; edit a non-oldest book, create another
  book, assert the atelier answers still win. The existing
  `installed_with_atelier` fixture and no-source cases are updated to the
  user-row source. The coverage split is deliberate: the settings suite proves
  the browser save; the writing suite proves the inheritance through the real
  API; there is no cross-capability browser import.

## Risks

- **Copy collision:** the new section and the book settings both edit the same
  four values. The design separates scope in the copy; a user who edits only
  the book will not change the atelier.
- **Migration backfill:** a user with several books gets the oldest book's
  answers, exactly today's source. The replay test pins this.
- **Second dirty form:** the page contract changes from one form to two. The
  forms are independent; a save in one must not discard the other's draft.
  The implementation keeps each form's state local to its component.
- **Label duplication:** settings and writing each carry the four labels. The
  values and bounds stay in the kernel; only the localized UI labels duplicate.

## Out of scope / follow-ups

- A dedicated atelier history or audit trail: not requested.
- Syncing existing books when atelier defaults change: explicitly not
  retroactive.
- Any change to the setup wizard's steps: setup writes the same answers to a
  second row, no new screen.
