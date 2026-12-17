# Prompt override revision history: compare and restore (design)

> **Status:** Draft 2026-12-15 — design only, no implementation until the
> owner approves this document and a separate implementation plan exists.
> **Date:** 2026-12-15.
> **Type:** **Lane A** (`AGENTS.md`, Frontend & UI / two lanes): a new table,
> a schema change, new API endpoints and a new user-visible surface in the
> prompts capability. This document is the design doc; the plan follows in
> `docs/superpowers/plans/` after approval. One implementer and one reviewer
> per task, one whole-branch review, a new E2E leg, and a Stitch round for
> the settings surface (section 8) are part of the lane, not options.
> **Origin:** issue #1416 — prompt override revision history. Decided here
> by the owner on 2026-12-15: approach A (section 4).
> **Authority:** `docs/_shared/CONSTRAINTS.md` (nine standing rules; rules
> 1, 4 and 5 bind this change directly), the v2 architecture spec section
> on capabilities, and the v1 feature
> `docs/archive/v1/features/ai-ux/CR-AUFG-07-19-prompt-history.md` as the
> origin of the behavior, narrowed by #1416 and by decision A below.
> **Depends on:** contract 2.1
> (`docs/superpowers/specs/2026-12-12-uniform-run-contract-design.md`),
> which shipped run-level prompt identity (`prompt_key` +
> `prompt_version` fingerprint) and explicitly deferred text-level revision
> history to this prompts-capability Lane A change (its decision D3).
> **Verified:** 2026-12-15 against `c63df3b0e` (branch
> `feat/prompts/1416-revision-history`): `app/kernel/prompts/models.py`,
> `fingerprint.py`, `app/capabilities/prompts/` (router, service, schemas,
> web), existing tests and the prompts E2E leg; current Alembic head
> `b9108c98649d` (`add_run_read_indexes`).

## 1. Intent and why

Contract 2.1 made fingerprint changes over time visible: every run names
its prompt key and the SHA-256 `prompt_version` of the prompt closure it
ran under. What it cannot answer is the natural follow-up — *which text*
did a prompt override have last month, how does it differ from today's,
and can I get it back? Today it cannot, because a save replaces the
override row in place: `PromptTemplateRepository.save()`
(`app/kernel/prompts/models.py:131-175`) upserts one row per
(user, novel scope, prompt key) and destroys the previous content. There
is no hash column and no history table.

This change stores that text history: one append-only revision per save,
listable, comparable and restorable. Restoring never rewrites history —
it creates a new revision — so the record of what was effective when
stays complete.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — Every save of a prompt override stores an immutable revision
  (content, content hash, scope, timestamp, provenance) in the same
  transaction as the override upsert.
- G2 — Revisions are listable per prompt key and scope (global or one
  novel), readable with summaries that allow identifying an entry
  without downloading every full text.
- G3 — Any two revisions of the same key and scope can be compared
  text-to-text in the settings editor.
- G4 — Any revision can be restored: the override takes that content
  again through the normal save validation, and the restore itself
  becomes a new revision recording where it came from. History is
  never mutated.
- G5 — Pre-existing overrides survive the update as a baseline revision,
  so the text that is current at migration time is not lost on the
  first save afterwards.
- G6 — History survives resetting (deleting) the override: after a
  reset the bundled or other-tier prompt applies, but the revision list
  remains and a revision can still be restored.
- G7 — A green E2E leg drives save → save → compare → restore through
  the real editor, API and database.

**Non-goals**

- Clearing or pruning history. No retention limit, no delete endpoint,
  no auto-deletion (decision A, section 4).
- Matching a revision against past runs by fingerprint. The
  `prompt_version` on a run is a closure fingerprint over the whole
  include chain (`fingerprint.py:154-183`), not a hash of one override
  text; a restored single text therefore cannot be proven equal to a
  past run from the revision alone. The revision's content hash
  identifies that text; it does not resurrect run identity. #1416's
  closing sentence overpromises here and this design does not build
  the run-matching surface it implies.
- Bundled-template revisions. The existing `GET /{key}/diff` (bundled
  vs current override) stays as it is; revision compare compares
  revisions with revisions.
- Change summaries, rename/branch/tag of revisions, or editing a
  revision's content. Live-test and preview output is never stored
  (unchanged).
- A revision for the reset itself. Reset removes the override; it is
  not a text that could be restored. The gap is visible in the list as
  missing active state, not as a pseudo-entry.

**Anti-goals**

- An audit log or file-based history beside the table (rejected in the
  v1 spec and in #1416): one table, one scoped repository, no second
  truth.
- Mutating or deleting a stored revision from any code path added
  here, including through cascade from the override row: revisions are
  keyed by scope values, not by a foreign key to `prompt_templates`,
  precisely so deleting the override cannot take the history with it.

## 3. Current state (verified 2026-12-15)

- `prompt_templates` (`models.py:43-76`): `id`, `novel_id` (nullable =
  global tier), `prompt_key`, `content`, `created_at`, `updated_at`.
  No hash column. `save()` upserts in place (`:131-175`); `delete()`
  hard-deletes the scope row (`:177-184`); `effective()` resolves
  novel → global → bundled (`:107-129`).
- Fingerprint (`fingerprint.py:154-183`): SHA-256 over canonical JSON
  of sorted `(key, effective source)` pairs of the include closure.
  Recorded on runs as `prompt_version` (`evidence.py:221-222`).
- API (`app/capabilities/prompts/router.py`, prefix `/api/prompts`):
  list, detail, PUT save, DELETE reset, `GET /{key}/diff` (bundled vs
  override only), preview, live-test. Service validates before save
  (`service.py:216-257` validate gate) and refuses with named reasons.
- Editor (`web/PromptEditor.tsx` under the capability):
  `/settings/prompts`, save via PUT `{content, novel_id}`, reset via
  DELETE, two-pane whole-text diff fed by `/diff` (`:444-479`).
  No history surface exists; no Stitch screen for prompt history
  exists yet.
- Tests: API (`test_prompts_api.py`, incl. diff and atomic-save race),
  kernel repository (`test_prompts_repository.py`, incl. an
  exact-column pin), editor component tests, and a six-leg prompts
  E2E suite whose legs cover chips/diff/save/reset/preview/live-test.
  No leg covers history.

## 4. Approaches considered

The owner picked **A** on 2026-12-15.

**A — Issue core plus provenance safeguards (chosen).** Append-only
revision table keyed by scope values; one revision per effective save;
migration backfills each existing override as the baseline revision
(`source=backfill`); `source` ∈ {save, restore, backfill} plus
`restored_from` record provenance; restore runs the same validation as
save and creates a new revision; identical-content saves and restores
are no-ops for history; reset creates no revision and preserves
history. No clear, no retention. *Tradeoff:* history grows without a
bound — accepted because prompt texts are small, saves are manual,
human-paced events in a local-first tool, and silent pruning would
break the trust this feature exists to create.

**B — Full v1 spec.** Everything in A plus retention (latest 100 per
prompt/scope), explicit history clearing, and stored change summaries.
*Rejected:* retention contradicts the append-only promise users will
rely on when restoring old text; clearing is a destructive new surface
with its own confirmation and E2E burden; a stored summary duplicates
what the compare view already shows. None of it is asked for by #1416.

**C — Literal minimum.** Revision per save only, foreign key to the
override row, no backfill, no provenance. *Rejected:* resetting the
override (a normal, everyday action) would cascade-delete exactly the
history the feature exists to keep, and the first save after the
update would destroy the text current at upgrade time unerased. The
main use case — restore last month's prompt, including after a reset —
fails on both counts.

## 5. Data model and migration

New table `prompt_revisions` in `app/kernel/prompts/models.py`, owned
by the kernel like `prompt_templates`, with a scoped repository
(CONSTRAINTS rule 4: every row carries `user_id`; every read/write
goes through the user-scoped repository).

| Column | Shape | Notes |
| --- | --- | --- |
| `id` | UUID PK | |
| `user_id` | FK `users.id` ON DELETE CASCADE | scope (rule 4) |
| `novel_id` | FK `novels.id` ON DELETE CASCADE, nullable | NULL = global tier; scope value, not a link to the override row |
| `prompt_key` | String(80) | matches `prompt_templates.prompt_key` |
| `content` | Text | full prompt text of this revision |
| `content_hash` | String(64) | SHA-256 hex of the UTF-8 encoding of `content` **only** — deliberately not the closure fingerprint (section 2) |
| `source` | String | `save` \| `restore` \| `backfill` |
| `restored_from` | FK `prompt_revisions.id` ON DELETE SET NULL, nullable | set only when `source = restore` |
| `created_at` | timestamp | revision time; for backfill, the override row's `updated_at` |

Index on `(user_id, prompt_key, novel_id, created_at)` for the list
read. No foreign key to `prompt_templates` — by design (G6, section 2
anti-goals). Deleting a novel cascades its scope's revisions with it,
like its overrides; that is the novel's history ending with the novel.

**Migration:** one additive Alembic revision, `down_revision =
"b9108c98649d"` at design time (re-verify the head when implementing;
parallel branches move it). Model and migration land in the same
commit (models-vs-history gate). `upgrade()` creates the table and
backfills one `backfill` revision per existing `prompt_templates` row:
content and scope copied, `created_at = updated_at`, hash computed
over the same UTF-8 bytes the Python code hashes (builder picks SQL
`sha256(convert_to(...))` or a Python-side insert; a test pins that a
backfilled hash equals `hashlib.sha256(content.encode()).hexdigest()`).
`downgrade()` raises `RuntimeError` per the ADR-103 precedent
(`9d3b71c4ae52`): restoring the pre-migration dump is the rollback.

## 6. Save, restore and reset semantics

All writes happen inside the existing request transaction (rule 3: no
side effect beyond it) — override upsert and revision insert commit
or fail together. `save()` additionally snapshots a revision when,
and only when, the new content differs from the content currently
stored for that exact scope row; a save writing identical content
updates the row as today but adds no revision (history records
changes, not keystrokes of intent). The snapshot is taken in the
kernel repository so every caller of `save()` gets it, including the
restore path below.

- **Save (PUT):** existing validation gate → upsert → revision with
  `source=save` if content changed.
- **Restore (POST, section 7):** load the revision scoped to the user;
  take its scope from the revision itself (target scope is never a
  client-supplied second truth); run the stored content through the
  *same* validate gate as a save — a restored text that no longer
  validates is refused with the same named reasons, and nothing
  changes. Upsert the override in that scope; insert a revision with
  `source=restore`, `restored_from` = the restored revision's id —
  unless the override already holds identical content, in which case
  restore is an idempotent no-op returning the current detail.
- **Reset (DELETE):** unchanged. No revision; history remains listed
  and restorable (G6). Resetting the global tier while a novel
  override exists leaves the novel tier — and both histories —
  untouched, as today.
- **Active marker:** in the list response a revision is marked active
  only if it is the newest revision of its scope *and* its content
  equals the current override content. An older revision with
  coincidentally identical text is not "the active one".
- **Ordering:** newest first by `created_at`; ties (rapid saves,
  backfill) break deterministically by `id`. Timestamps are
  microsecond-resolution; no sequence column — a builder-call, noted
  here so the plan does not relitigate it.
- **Scoping:** a revision addressed under another user, or under a
  different key/scope than its own, reads as not found. No existence
  leaks across scopes.

## 7. API

Under the existing `/api/prompts` tree, following the established
router/service/schema split and error vocabulary of the capability
(builder mirrors `REFUSAL_REASONS` naming for any new refusal instead
of inventing a parallel one):

- `GET /{key}/revisions?novel_id=<uuid>` — summaries, newest first,
  no content: `id`, `prompt_key`, `novel_id`, `content_hash`,
  `source`, `restored_from`, `created_at`, `is_active`. Works whether
  or not an override currently exists for the scope (G6); empty list
  when the scope has never been saved.
- `GET /{key}/revisions/compare?from=<revision_id>&to=<revision_id>`
  — both revisions with full content plus their summary fields.
  Refuses when either id is unknown, belongs to another user, or the
  two revisions differ in key or scope. Scope comes from the
  revisions; no `novel_id` parameter (unlike the v1 draft, a second
  scope source could only disagree).
- `POST /{key}/revisions/{revision_id}/restore` — no body; response
  is the same `PromptDetail` a save returns, so the editor's existing
  cache handling applies unchanged.

Schemas live in `app/capabilities/prompts/schemas.py`; the generated
client is regenerated (`just generate`) in the same change.

## 8. Frontend and the Stitch round

The editor at `/settings/prompts` gains a history panel beside the
existing editor and diff toggle: a revision list (timestamp,
source/restored-from provenance, short hash, active marker), a
two-revision compare reusing the existing two-pane whole-text
presentation, and restore behind a confirmation dialog that states a
new revision will be created. The panel must be reachable when no
override exists (after reset) and must show an honest empty state
when a scope has never been saved.

Stitch is the sole design authority for this surface (`AGENTS.md`):
**before frontend implementation**, screens are produced in Stitch
for the list, compare, restore-confirmation, empty and after-reset
states, following the current `PromptEditor` design, and the owner
picks the direction. The implementation plan names this as the first
frontend task's precondition; backend tasks do not wait on it.

Hooks land in `promptsQuery.ts` beside the existing save/reset/diff
hooks (`usePromptRevisions`, compare read, `useRestorePrompt`
following the `useSavePrompt` cache pattern: set detail cache,
invalidate the prompts family). All user-visible text goes through
the capability i18n catalogs (`prompts.history.*`, en/de/fr key
parity, sorted — CONSTRAINTS rule 5).

## 9. Tests and gates

- **Kernel:** revision inserted on change, none on identical save,
  atomicity with the upsert under the existing race test's shapes;
  exact-column pin extended to the new table.
- **API:** list summaries and ordering; user/scope isolation (another
  user's revision is not found, not leaked); compare happy path plus
  cross-key/cross-scope refusal; restore creates a new revision with
  `restored_from`, restores after reset, refuses content that fails
  validation, no-ops on identical content; reset preserves history;
  migration backfill count and hash correctness.
- **Frontend:** list rendering incl. provenance and active marker,
  empty state, two-selection compare panes, restore confirmation
  calls the hook and updates the editor, history still listed after
  reset.
- **E2E (new leg):** save text A, change to B, open history, compare
  A against B, restore A, assert the editor shows A and the history
  gained a restored-from entry; reset the override and assert
  history remains restorable. Real UI, API and DB; fake providers
  only (rule 2).
- **Gates:** the suites above via `just test-file` in the inner loop
  and `just verify` for the prompts capability; heavy gates only via
  `heavy-slot run` per `AGENTS.md`. Generated-client drift is caught
  by `just check`.

## 10. Decisions and builder's calls

Settled above (owner-approved approach A plus these coordinator
calls, open to correction at approval): no clear/retention (A);
revisions keyed by scope values, not by override FK (G6); content
hash over the single text, not the closure fingerprint (section 2);
backfill in the migration with `RuntimeError` downgrade; identical
save/restore creates no revision; reset creates none; active =
newest-and-equal; compare takes scope from the revisions; restore
takes scope from the revision and reuses the save validation and the
save response shape.

Left to the builder, deliberately: exact refusal-reason names for
compare failures (mirror the capability's existing vocabulary);
whether backfill computes hashes in SQL or in Python (test pins the
result either way); repository method placement inside
`app/kernel/prompts/`; panel component structure inside the editor
file/module following existing patterns; confirm-dialog component
choice from what the app already uses.

## 11. Risks

- **Alembic head moves** between design and implementation (parallel
  Phase-2 branches): re-verify `down_revision` at implementation
  time; the design pins the *pattern*, not the literal parent.
- **Save/restore races:** two concurrent saves can interleave upsert
  and revision insert; both revisions are stored, timestamps order
  them, and the final row matches one of them. The existing
  atomic-race test is extended, not assumed away.
- **Restoring invalid old text:** a revision saved under older
  validation rules may no longer validate (e.g. a since-renamed
  variable). Restore refusing with the named reason is the honest
  behavior; silently bypassing validation would let a dead prompt
  back into production runs.
- **Hash confusion:** two different hashes will exist near each other
  (per-text `content_hash`, per-closure run `prompt_version`). Naming
  and section 2 exist so nobody wires the wrong one into a future
  "matches a run" claim.