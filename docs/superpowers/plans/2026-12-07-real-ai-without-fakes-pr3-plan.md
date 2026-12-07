# PR 3 — The wizard connects the AI; no AI is an explicit exception (Implementation Plan)

**Date:** 2026-12-07. Confirmed by the owner the same day — all five Fragen
decided as recommended (Frage 1 A, Frage 2 A, Frage 3 A, Frage 4 a, Frage 5 A:
the four-PR cut, 3a first).

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking. One implementer and one independent
> reviewer per task; the reviewer does not edit, stage, commit or push. One
> whole-branch review per PR of the cut (Frage 5), then that PR's merge gate.

**Goal:** The wizard gains a fifth step, `/setup/connection`, between AI rules
and provisioning: it picks a language model (preset or typed endpoint), picks
and downloads an embedding model from the catalogue (EmbeddingGemma int8
preselected, its Gemma licence accepted first), probes both by value, and a
green probe on both is required for "Weiter" — or the writer chooses "Ohne KI
fortfahren" behind one confirmation, and every AI action then answers
`409 ai-disabled`. Provisioning stores the whole connection in the one commit;
AI rules gains the "KI ist ausgeschaltet" face with the switch back.

**Architecture:** Creation logic lives in the kernel — `app/kernel/llm/provision.py`
(new) and `app/kernel/embeddings/provision.py` (extended) — so `setup` imports
no capability (rule 1) and the settings services call the same functions. The
`ai-disabled` state is one column (`users.ai_disabled`) read by both resolvers,
which return a sentinel no call site can silently ignore; the wire code rides
PR 1's existing `NotConfiguredError` machinery. The wizard's download runs as
the existing `embedding-download` job, which moves into the kernel and gains
the one allowed ownerless shape (`jobs.user_id` nullable for exactly that
kind — Frage 1, decided 2026-12-07 as recommended: the ownerless installation
job). Keys never touch the URL: they live in a
module-scope in-memory store that survives the step change and dies on reload.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2 async, Alembic, PostgreSQL +
pgvector, pytest; React + TanStack Router + TanStack Query + Tailwind; the
kernel job lane; Playwright + axe for E2E; the stand-ins in
`app/kernel/testing/vendor.py` (`ChatVendor`, `FilesVendor`) and
`app/kernel/testing/catalog.py` (the four pinned test entries).

**Spec:** `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md`
§5.2 (the honest states), §5.6 (the wizard's connection step), §6 PR 3, §7
(the wizard, no-AI and key rows), §8 D1/D4, calls 7, 9, 14. The binding build
facts and corrections of 2026-12-07 are in
`~/.opencode/plan/2026-12-07-pr3-spec-amendment.md`; applied to the spec on
2026-12-07 in PR 3a's docs commit. Owner questions:
`~/.opencode/plan/2026-12-07-pr3-plan-questions.md` — **decided by the owner
on 2026-12-07, each as recommended** (Frage 1 A — the ownerless installation
job; Frage 2 A — provisioning re-proves the probe; Frage 3 A — the profile
name rides the request, fallback the entry id; Frage 4 a — the embedding
probe's `catalog_id` branch; Frage 5 A — the four-PR cut).

**Depends on (merged into `narrare/main`):** #1211 (PR 2a: catalogue,
download job, ONNX adapter), #1214 (PR 2b-a: profiles, activation, probe),
#1215 (PR 2b-b: the embedding section UI, state read, sources faces), plus
#1213 (the 360 px overflow fix). The proof stand for line numbers is
`narrare/main` at `3a50fed54`. Re-read every line number in the working tree
at implementation.

---

## Global Constraints

- **Lane A** (`AGENTS.md`): one implementer and one reviewer per task, one
  whole-branch review **per PR of the cut** (Frage 5), a new E2E leg for the
  touched surface. Nothing is
  committed before the task's review is green; `--no-verify` and force push
  are forbidden. Nothing outside this PR's scope (PR 2b follow-ups, Ollama,
  model discovery) is built here.
- **Rule 1 seam:** `app/capabilities/setup/` imports kernel modules only. The
  wizard's *frontend* may call `/api/settings/*` reads and probes (the
  provisioning step already `PATCH`es `/api/settings` for the locale mirror);
  the setup **backend** never imports settings. Where a rule is written twice
  today (the endpoint gate, the private-host predicate), the kernel gets it
  and both capabilities call it.
- **Secrets:** the wizard keeps every key in component/module memory only.
  `WizardState` (`app/capabilities/setup/web/wizardState.ts:35-44`) gains no
  secret field; no `sessionStorage`, no `localStorage`. The E2E asserts
  `location.search` never contains a key, including after a reload.
- **The flag is a master switch:** with `users.ai_disabled` true, LLM *and*
  embedding resolution refuse. Search and ingest stop with it; the
  "Ohne KI" confirmation says so (spec §5.6). Turning AI on again is the
  settings switch, without a confirmation; turning it off goes through the
  same confirmation as the wizard.
- **Schema:** one migration per task that needs one (Tasks 2 and 6 — two
  linear migrations in this work), each drafted after the head that holds at
  implementation: `just db-revision "<message>"`; the head at the plan's
  stand is `016e692f6b3d` (nothing descends from it). The migration test
  (`app/kernel/db/tests/test_migrations.py:211-243`) proves empty-database
  migrated equals the models.
- **Generated files:** `just generate` after every OpenAPI/schema change;
  commit `app/generated/*`, `web/lib/generated/*` (`errorCodes.ts` gains
  `ai-disabled`), `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`,
  `docs/user/INDEX.md`, `docs/user/help-coverage.md`. CI runs
  `check-generated`; the task gates say `just generate` plus a clean
  `git status` on those paths.
- **Commands:** `just check` · `just test-file <path>` · `just test-e2e-file
  <path>` · `just test-e2e setup` / `settings` · `just verify` · `just verify
  all` · `just test-docs` for docs-only commits · web units via
  `pnpm --dir web vitest run <path>` (not `just test-file`). One E2E stack at
  a time — the 9-GB machine dies with two (`verify`'s frontend leg dies under
  foreign load; run it alone). In the shared checkout, pnpm checks need
  `CI=true`. A gate counts only when its output was read.
- **i18n (rule 5):** every new key exists in `de`, `en` and `fr`, sorted, same
  keys, plural categories per language. The wizard's copy comes from Task 1's
  approved boards; where a board has none, the spec §5.6 sentence is the
  German copy, mirrored into en/fr. The shared confirmation's text lives in
  the shared catalogs `i18n/{de,en,fr}.json` (one text, two surfaces); no
  German string hard-coded in TSX.
- **UI authority:** Stitch is the sole design authority and only the owner
  decides UI (standing decision). Task 1's approved boards are the only
  visual source for Tasks 8–10; no hand-written layout the boards do not
  show. There is no approved wizard-connection design today — the only
  existing canvas is `narrare-embedding-settings` (PR 2b).
- **The installation job is the one ownerless job:** `jobs.user_id` becomes
  nullable **only** so the wizard's model download can run before the user
  exists; a table CHECK pins "no owner ⇒ kind is the download kind" and the
  setup download routes refuse once a user exists (Frage 1, decided
  2026-12-07 as recommended: the ownerless installation job).
- **Probes store nothing.** The by-value probes answer `{ok, …, error}` and
  write no row; provisioning is what writes. `POST /api/settings/providers/probe`
  does not exist yet — Task 4 builds it; the catalogue by-value door for the
  wizard's green embedding face is decided (Frage 4, 2026-12-07, recommendation a) — Task 5 builds the
  recommendation (a `catalog_id` branch on the embedding probe, the
  activation's own check by value).
- **Build budget:** each task fits implementation + review in about an hour;
  two to three tasks per Z.ai window with implementer and reviewer pipelined.
  No task needs two parallel subagents. Tasks 2–7 may run while Task 1's
  design round is open; Tasks 8–13 wait for Task 1.
- **Commits:** conventional; `feat`/`fix`/`perf`/`docs` carry a real
  `User-visible:` line; hidden types (`chore`, `refactor`, `test`, `build`)
  do not. Each commit ends with `Assisted-by: OpenCode (<model>)` via
  `git commit --trailer`. The merge commit is the owner's; the PR title is a
  plain sentence, never conventional.
- **Evidence** stays out of the commit: `.superpowers/sdd/pr3/<task>/` holds
  tree hashes, diffs, commands and their output. Delete it before merge.

## Review Focus

1. **Setup imports no capability.** `grep -rn "app.capabilities" app/capabilities/setup`
   returns only `app.capabilities.setup`; the kernel provision modules are the
   only new seam. Pinned in Task 7 (an import-lint style test or a reviewed
   grep in the evidence).
2. **A green probe is the gate, the server re-proves it.** The wizard disables
   "Weiter" without two green probes; provisioning re-runs the catalog probe
   before it writes, so a bypassed client cannot mint an active, stamped
   profile (Frage 2, decided 2026-12-07 as recommended: the server re-proves
   it). Pinned in Tasks 5 and 7
   (`test_the_probe_precedes_every_write`,
   `test_provisioning_reprobes_a_ready_entry`).
3. **Keys never leave memory.** No secret in `WizardState`, the URL, storage
   or a query param; the in-memory store dies on reload and the provisioning
   step returns to the connection step to re-ask. Pinned in Tasks 8, 9 and
   the E2E (`test_location_search_never_carries_a_key`,
   `test_a_reload_asks_for_the_key_again`).
4. **The one commit.** User, provider + default profile, embedding profile
   (active), flag and novel land in `complete()`'s single commit; a failure
   after `save_key` erases the stored key; a vanished key store is the 503.
   Pinned in Task 7 (`test_a_failed_commit_erases_the_stored_key`,
   `test_a_missing_key_store_is_the_503`).
5. **`ai-disabled` cannot be ignored.** The sentinel is not `None` and not a
   provider: every call site maps it — 409 for the JSON doors, the coded SSE
   frame for the stream — and no door still answers `llm-not-configured`
   while the flag is set. Pinned in Task 2
   (`test_every_call_site_answers_ai_disabled`).
6. **The ownerless job is fenced.** Only the download kind may be ownerless
   (table CHECK), only the setup routes create and read one, and both refuse
   once a user exists. Pinned in Task 6
   (`test_an_ownerless_job_is_exactly_the_download_kind`,
   `test_the_setup_download_refuses_after_setup`).
7. **The licence comes first, twice.** The wizard's checkbox gates the
   download button, and provisioning refuses a ready, gated entry whose
   manifest carries no acceptance. Pinned in Tasks 5, 9 and 11.
8. **No invented surface.** No page-level save, no model discovery (the model
   is typed — no user exists to discover for), no second confirmation text,
   no AI-off face outside AI rules and the wizard. Pinned in Tasks 8–10.
9. **Rule 5 floor.** Sorted, parallel catalogs; a missing key is a build
   error; `just generate` is clean. Pinned in every UI task's gate.
10. **The phone and accessibility floor.** The new step and the changed
    diagnose card fit 360 px without horizontal overflow (`assert_page_fits`,
    `app/kernel/testing/viewport.py:141`), AA contrast, axe clean on every new
    face. Pinned in Task 12.
11. **Docs say what the code does.** The wizard counts five steps
    (`docs/features/INDEX.md:52`), the user docs describe the connection step
    and the "ohne KI" way, and the dated spec amendment is applied in place.
    Pinned in Task 13.

---

## Task 1: The Stitch round — the connection step and the AI-off state (owner-run)

**Files:**
- Create: Design Chamber canvas for the wizard's connection step (new folder
  under `/home/kiesow/Documents/Designs/`, owner's slug — suggestion
  `narrare-connection-step`), following the project's design system
  (`docs/design/system/DESIGN.md`, `web/globals.css` tokens).
- Create: `docs/design/stitch/gaps/2026-12-07-connection-setup.md` — the gap
  document (pattern: `docs/design/stitch/gaps/2026-11-22-settings-ai-rules.md`).

**No code.** This task blocks Tasks 8, 9 and 10; Tasks 2–7 run while it is
open. Owner-run (the owner decides UI); no implementer/reviewer dispatch.

**Faces and states the round must show** (each light **and** dark, DESKTOP,
plus the 360 px behavior as a decision):

1. `/setup/connection`, empty: the wizard header with five steps (step 4
   active), the language-model half (preset list or "Eigener Endpunkt" with
   kind, base URL, key, model — typed, not discovered), the embedding half
   with the two catalogue cards (EmbeddingGemma int8 preselected, Granite),
   each card with name, languages, download size, dimensions, one licence
   line with its link, and the disk-space line.
2. The Gemma acceptance checkbox before the download button enables.
3. Download running: progress, the state the listing answers (`partial`).
4. Download done + green embedding probe: dimension, latency.
5. Green LLM probe (latency) — both green, "Weiter" enabled.
6. Probe red: the error inline, "Erneut prüfen", and the „Ohne KI fortfahren"
   link at the bottom.
7. "Eigener Endpunkt" (embedding): base URL, optional key, model, optional
   dimensions, the container hint for a server on the user's machine.
8. „Ohne KI fortfahren" confirmation: the warning sentence (spec §5.6: no
   language model ⇒ continuation, extraction, consistency check and interview
   do not work; no embedding model ⇒ source search does not; Narrare is then
   a writing, planning and knowledge tool only), the way back (AI rules), one
   acknowledging checkbox, "Weiter".
9. AI rules, diagnose card, "KI ist ausgeschaltet" + the switch (the same
   confirmation opens when switching off).

**Steps:**
- [ ] Generate the boards (pattern: plan 2b Task 1; asset, GEMINI_3_8_FLASH,
      reference headers kept, no invented chrome).
- [ ] `dc check` the canvas; fix findings with regeneration (Stitch
      corrections and dark mode are new generations, never edits).
- [ ] Write the gap document: screen inventory (canvas file ↔ Stitch screen
      id), every placeholder and deliberate omission, the 360 px decision,
      and the owner's decisions taken in the round.
- [x] Record the owner's answers — decided by the owner on 2026-12-07 outside
      the round, each as recommended (the plan's Spec paragraph and the
      amendment carry them dated); nothing left to take in the round.

**Gate:** `just test-docs` (the gap doc's paths), `dc check` green.

**Commit:** `chore(docs): record the connection step's design round and its gaps`

---

## Task 2: The kernel's "AI is off" state — column, wire code, sentinel, call sites

**Files:**
- Modify: `app/kernel/contracts/user.py` (add `ai_disabled: Mapped[bool]`,
  `default=False`, `server_default=text("false")`), one migration
  (`just db-revision "users can switch AI off"`).
- Modify: `app/kernel/errors.py` — `ErrorCode` gains `AI_DISABLED =
  "ai-disabled"` (beside `LLM_NOT_CONFIGURED` at `:34`,
  `EMBEDDING_NOT_CONFIGURED` at `:27`).
- Modify: `app/kernel/llm/resolution.py` — a frozen `AiDisabled` sentinel
  (`AI_DISABLED`); `resolve_provider()` (`:168-217`) reads the flag first
  (`session.get(User, user_id)`) and returns the sentinel; `require_provider()`
  (`:220-233`) raises `NotConfiguredError(AI_DISABLED)` on it, keeping
  `LLM_NOT_CONFIGURED` for `None`.
- Modify: `app/kernel/embeddings/__init__.py` — the same sentinel and mapping
  in `resolve_embedding_provider()` (`:115-141`) / `require_embedding_provider()`
  (`:144-156`); `app/kernel/embeddings/dependency.py:39-68` keeps returning the
  resolver's value (its type widens; consumers go through `require_*`).
- Modify the seven direct call sites so the sentinel is mapped, never
  consumed as a provider and never treated as `None`:
  `app/capabilities/chat/interviews.py:841`, `app/capabilities/chat/router.py:163`,
  `app/capabilities/prompts/service.py:415`, `app/capabilities/writing/router.py:817`
  (the stream answers `error_events(ErrorCode.AI_DISABLED)`),
  `app/capabilities/knowledge/jobs.py:883`, `app/capabilities/knowledge/service.py:310,343`
  and `app/kernel/embeddings/dependency.py`. The knowledge **enqueue**
  pre-checks (`knowledge/service.py:434,789` via `require_provider`) already
  ride `require_provider` and need no change beyond the new code.
- Test: `app/kernel/tests/test_llm_resolution.py`,
  `app/kernel/tests/test_embedding_profiles.py` (the disabled cases),
  `app/capabilities/settings/tests/test_driver.py` stays green.

**Interfaces:**
- Consumes: PR 1's `NotConfiguredError`/`ErrorCode` machinery and the routers'
  `error.payload()` mapping (no router mapping changes needed for JSON doors).
- Produces: `AI_DISABLED = "ai-disabled"` in the generated
  `web/lib/generated/errorCodes.ts` (via `just generate`); the sentinel type
  `ResolvedProvider | AiDisabled | None` and
  `EmbeddingProvider | AiDisabled | None`.

**Steps:**
- [ ] Write the failing tests first: a seeded user with `ai_disabled=True`
      resolves the sentinel for both providers; `require_*` raises
      `NotConfiguredError(AI_DISABLED)`; a disabled user's tasks read answers
      `kind="none"` (that read is Task 3's file but the kernel shape is
      pinned here).
- [ ] Add the column + migration; run `just test-file
      app/kernel/db/tests/test_migrations.py`.
- [ ] Add the code and the sentinel; update the seven call sites (JSON doors
      raise the coded 409 through the existing mapping; the stream sends the
      coded frame).
- [ ] `just generate`; commit the generated files.
- [ ] Run: `just test-file app/kernel/tests/test_llm_resolution.py`,
      `just test-file app/kernel/tests/test_embedding_profiles.py`,
      `just test-file app/capabilities/writing/tests/test_continuation.py`
      (the coded SSE frame for a disabled user), `just check`.
- [ ] Commit after the review is green:
      `chore(llm): resolution answers ai-disabled for a switched-off user`
      (hidden type — no surface reads the flag yet).

---

## Task 3: Settings exposes the flag — read, patch, driver, web mapping

**Files:**
- Modify: `app/capabilities/settings/schemas.py` — `SettingsUpdate` gains
  `ai_disabled: bool | None = None` (present-and-nullable is not needed: a
  carried `null` is refused 422, the flag is a boolean), `SettingsRead`
  returns it; `DriverRead.kind` (`:487-504`) becomes
  `Literal["fake", "configured", "unconfigured", "disabled"]`.
- Modify: `app/capabilities/settings/models_service.py` — `driver()`
  (`:577-592`) returns `"disabled"` while the flag is set (read the user row
  before reducing the cascade); `tasks()` (`:546`) maps the sentinel to
  `kind="none"`.
- Modify: `app/capabilities/settings/service.py` + `router.py` (`PATCH /api/settings`,
  `:387-400`) apply and return the flag.
- Modify: `web/lib/api/errors.ts` — `CODE_KEY` (`:91-125`; the
  `Record<ErrorCode, MessageKey>` annotation at `:91` is the compiler-level
  exhaustive pin) gains `"ai-disabled"`; `aiSetupPath()` (`:130-134`) maps it
  to `/settings/ai-regeln`. Shared catalogs `i18n/{de,en,fr}.json` gain
  `errors.aiDisabled` (+ the alert text with the remedy).
- Test: `app/capabilities/settings/tests/test_settings.py` (the PATCH
  roundtrip), `app/capabilities/settings/tests/test_driver.py`
  (`disabled`), `web/lib/api/errors.test.ts` (the code's key and path — the
  "every code a sentence" loop at `:81`).

**Steps:**
- [ ] Failing tests first: `PATCH {"ai_disabled": true}` → the read carries
      it; `GET /api/settings/driver` → `"disabled"`; a carried `null` is 422.
- [ ] Implement; run `just generate` (the schema changed).
- [ ] Web mapping + the shared key; run
      `pnpm --dir web vitest run lib/api/errors.test.ts lib/i18n.test.ts`.
- [ ] Run: `just test-file app/capabilities/settings/tests/test_driver.py`,
      `just test-file app/capabilities/settings/tests/test_settings.py`,
      `just check`.
- [ ] Commit: `feat(settings): AI rules can switch AI off, and the driver says so`
      with `User-visible: In den KI-Regeln lässt sich KI ausschalten; jede KI-Aktion meldet dann ai-disabled statt „nicht eingerichtet".`
      (The user-visible sentence becomes fully true with Task 10's switch
      face; until then the flag is settable and honest at the API.)

---

## Task 4: The kernel's LLM provision module and the by-value provider probe

**Files:**
- Create: `app/kernel/llm/provision.py` — the endpoint gate moved here
  (`REMOTE_KINDS`, the cleartext/private rules with
  `_is_private_endpoint`/`_missing_field`/`_cleartext_message` lifted from
  `app/capabilities/settings/providers_service.py:79-131,453-495`), the
  refusal class (`ProviderProvisionRefusedError` with `fields`,
  `field_messages`, `cleartext_fields` — the shape the settings router
  already translates), `async def create_provider(session, user_id, *, name,
  kind, base_url, models_url, vendor, api_key) -> LLMProvider` (flush, no
  commit; `save_key` before the row is visible, returns the provider),
  `async def create_default_profile(session, user_id, provider, *, name,
  model) -> ProviderProfile` (`is_default=True`; the partial unique index is
  the race guard), and `def erase_provisioned_key(provider_id)`.
- Create: `app/kernel/tests/test_llm_provision.py`.
- Modify: `app/capabilities/settings/providers_service.py` — `create()`
  (`:233-270`) delegates to the kernel functions and keeps the commit +
  `erase_key` ordering; the local gate and its helpers are deleted.
- Modify: `app/kernel/secrets.py` — add `def can_store_key() -> bool`
  (`_keyring_usable() or _fernet() is not None`; `:53-80` are the pieces).
- Create: the by-value probe — kernel `probe_provider(*, kind, base_url,
  api_key, model) -> ProbeOutcome(ok, latency_ms, error)` in
  `app/kernel/llm/provision.py`: the gate runs first; a carried key with
  `not can_store_key()` is a **probe problem** naming the remedy (keychain or
  `NARRE_SECRET_KEY`), not a 503; then one short completion through the
  adapter built from the values (no rows, no audit row — a probe stores
  nothing). The adapter construction is the `from_profile` branches
  (`resolution.py:315-336`) factored so both build identically.
- Modify: `app/capabilities/settings/schemas.py` (`ProviderProbeRequest`:
  `name?, kind, base_url?, api_key?, model`), `app/capabilities/settings/router.py`
  (`POST /api/settings/providers/probe` → 200 with the outcome; the gate's
  422s keep the existing field detail; stores nothing).
- Test: `app/capabilities/settings/tests/test_providers.py` (the probe: green
  against the kernel `ChatVendor`, red against a dead endpoint, the key-store
  problem, nothing stored).

**Interfaces:**
- Consumes: `app/kernel/vendor.py:needs_api_key`, the presets
  (`app/kernel/llm/presets.py`) — the wizard fills the form from
  `GET /api/settings/presets` (`settings/router.py:463-473`) client-side; no
  preset handling server-side.
- Produces: the functions Task 7's `complete()` calls.

**Steps:**
- [ ] Kernel tests first (the gate's refusals; create + default profile; the
      key ordering; the probe's outcomes; `test_a_probe_stores_no_rows`).
- [ ] Move the gate; make `providers_service.create()` delegate; the
      settings provider tests must stay green unchanged except imports.
- [ ] Add `can_store_key()` and the probe endpoint; `just generate`.
- [ ] Run: `just test-file app/kernel/tests/test_llm_provision.py`,
      `just test-file app/capabilities/settings/tests/test_providers.py`,
      `just check`.
- [ ] Commit (feat: the probe endpoint is a reachable door, the generated
      schema changes with it):
      `feat(settings): probe a language-model endpoint by value`
      with `User-visible: Sprachmodell-Endpunkte lassen sich vor dem Speichern wertweise prüfen; ein fehlender Schlüsselspeicher meldet sich bei der Probe.`

---

## Task 5: The kernel's embedding provision — the catalog activation core moves

**Files:**
- Modify: `app/kernel/embeddings/provision.py` (exists since PR 2b:
  `configuration_hash`, `create_profile`, `profile_for_hash`, `activate`,
  `active_generation`) — add, moved verbatim in behaviour from
  `app/capabilities/settings/embedding_service.py`: `entry_values(entry, name)`
  (`:693-713`), `async def probe_catalog_entry(entry, directory)` (`:715-729`),
  `async def provision_catalog_profile(session, user_id, entry_id, *, name) ->
  ProvisionOutcome(profile, stale_documents, embedded_documents)` — the
  `activate_entry` core (`:616-691`): unknown/unpinned/licence/ready refusals,
  the probe **before** every write, create-or-reuse by hash, the acceptance
  copy, the stamp, the flip, **no commit**; and
  `async def provision_endpoint_profile(session, user_id, values) -> EmbeddingProfile`
  (gate → `create_profile` → `activate`, no commit). The endpoint gate
  (`embedding_service.py:118-158,286-…`) and the refusal classes move to the
  kernel (`EmbeddingProvisionRefusedError` with the same `fields`/
  `cleartext_fields` shape; `EmbeddingEntryRefusedError`,
  `EmbeddingLicenseMissingError`, `EmbeddingModelNotReadyError`,
  `EmbeddingProbeFailedError` move with their reasons).
- Modify: `app/kernel/embeddings/catalog.py` — `manifest_license_accepted_at`
  moves here from `app/capabilities/settings/catalog_service.py:52-78`
  (the kernel read both consumers share); `_downloaded_bytes` (`:81-101`)
  moves beside it.
- Modify: `app/capabilities/settings/embedding_service.py` +
  `catalog_service.py` — thin wrappers; the routers' error vocabulary is
  unchanged (the classes move, the imports follow).
- Modify: `app/capabilities/settings/schemas.py` + `router.py` — the
  catalogue door of Frage 4 (decided 2026-12-07, recommendation a):
  `EmbeddingProbeRequest` (`:577-584`) becomes a discriminated request —
  the endpoint fields as today, **or** `{"catalog_id": str}` — and
  `POST /api/settings/embedding-profiles/probe` (`router.py:732-751`)
  dispatches a `catalog_id` body to the kernel `probe_catalog_entry`: the
  activation's own refusals and its load-and-embed of one text, **by value,
  nothing stored** — for a catalogue model the probe is the check the
  activation performs anyway, so the rule is written once. `just generate`
  after the schema change.
- Test: `app/kernel/tests/test_embedding_provision.py` (new) — port the
  activation tests' core assertions;
  `app/capabilities/settings/tests/test_embedding_profiles.py` stays green;
  the probe route gains the catalogue cases (a `ready` entry answers
  `ok` + dimension; an unpinned/unknown entry keeps its 404/422; nothing is
  written).

**Interfaces:**
- Produces: `provision_catalog_profile` / `provision_endpoint_profile` are
  what Task 7's `complete()` calls; the settings one-click activation calls
  the same function and commits — the rule written once. The catalogue
  by-value probe is the green door Task 9's step calls (Frage 4, decided
  2026-12-07, recommendation a).

**Steps:**
- [ ] Kernel tests first: a ready + accepted entry provisions and activates;
      a gated entry without acceptance refuses; the probe precedes every
      write (a broken graph leaves no row); a pin change is another snapshot;
      the endpoint branch honours the gate.
- [ ] Move; run the settings suite.
- [ ] Run: `just test-file app/kernel/tests/test_embedding_provision.py`,
      `just test-file app/capabilities/settings/tests/test_embedding_profiles.py`,
      `just check`.
- [ ] Commit 1 (the pure move — behaviour identical, the settings suites are
      its pin): `refactor(embeddings): the catalog activation core lives in
      the kernel`. Commit 2 (the door — reachable endpoint, generated
      schema changes, cleanly separable from the move so the reviewer can
      diff the move at zero behaviour change):
      `feat(settings): probe a catalogue embedding model by value`
      with `User-visible: Katalog-Einbettungsmodelle lassen sich vor der Einrichtung wertweise prüfen — Dimension und Latenz, ohne dass etwas gespeichert wird.`

---

## Task 6: The download job becomes the kernel's — and can run before a user exists

**Files:**
- Create: `app/kernel/embeddings/jobs.py` — `KIND = "embedding-download"` and
  the handler moved verbatim from `app/capabilities/settings/jobs.py`
  (`download_model`, `handlers`); the module docstring moves with it.
- Delete: `app/capabilities/settings/jobs.py`.
- Modify: `app/capabilities/settings/catalog_service.py:18` imports `KIND`
  from the kernel; `app/capabilities/settings/tests/test_embedding_catalog.py:27`
  and `test_embedding_profiles.py:30` follow the import.
- Modify: `app/api/main.py:72-100` — `_job_handlers()` registers the kernel's
  handlers first, then the capabilities', with the duplicate-kind warning
  unchanged in wording.
- Modify: `app/kernel/jobs/models.py` — `Job` stops inheriting `UserOwned`
  and declares `user_id: Mapped[UUID | None]` with the same FK
  (`users.id`, `ondelete="CASCADE"`, indexed) plus the table CHECK
  `ck_jobs_ownerless_is_download` (`user_id IS NOT NULL OR kind =
  'embedding-download'`; the kind is a kernel constant since this task).
  `enqueue()` keeps `user_id: UUID`; add `enqueue_installation_once(session,
  kind, payload, *, lane, subjects) -> Job` beside `enqueue_once`
  (`:136-169`) — the same lane lock, a `NULL` owner, one commit either way.
  One migration: `alter_column` nullable + the CHECK
  (`just db-revision "jobs can be installation work"`).
- Create: `app/kernel/tests/test_jobs_installation.py`.
- Create: `app/capabilities/setup/download.py` (the service piece) +
  modify `app/capabilities/setup/schemas.py` (`DownloadAsk {accept_license:
  bool}`, `DownloadJobRead {id, kind, status, progress, error, result}`),
  `app/capabilities/setup/router.py`:
  - `POST /api/setup/embeddings/{entry_id}/download` → 202 `{job_id}` — the
    same refusals in the same order as
    `CatalogService.enqueue_download` (`catalog_service.py:136-182`):
    unknown → 404, licence → 422, unpinned → 422 naming
    `NARRE_EMBEDDING_CATALOG`, a busy lane → the coded 409; **409
    `setup already complete` when a user row exists** (the settings download
    is the door then); enqueues with a `NULL` owner, lane
    `embedding-download:installation:{entry_id}`.
  - `GET /api/setup/embeddings/downloads/{job_id}` → the row's state; 404
    unless the row is ownerless and of the download kind.
- Test: `app/capabilities/setup/tests/test_download.py` — against the kernel
  test catalog and a `files_vendor` (`app/kernel/testing/catalog.py:17,45`,
  `app/kernel/testing/vendor.py:781,954`), **with no user row**.

**Interfaces:**
- Consumes: PR 2a's `download_entry` (`app/kernel/embeddings/download.py`),
  `entry_state`/`model_dir` (`catalog.py:400-407`), the lane's claim/retry/
  heartbeat (unchanged — `app/kernel/jobs/worker.py` never reads `user_id`).
- Produces: the endpoints Task 9's step calls; the kind Task 9's progress
  polls.

**Steps:**
- [ ] Kernel tests first: an ownerless job enqueues, claims, runs the
      download handler to `done`; the CHECK refuses an ownerless non-download
      kind; `active_job` still scopes by user.
- [ ] Move the handler; the settings catalog E2E must stay green:
      `just test-e2e-file app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`.
- [ ] Setup routes + tests (fresh instance, no user row): enqueue → poll →
      `ready`; the refusals; both routes 409 once a user exists; a foreign
      (owned) job id is 404; and the generic job read
      (`GET /api/jobs/{job_id}`, `app/kernel/jobs/router.py:42-48`) never
      answers an ownerless row — `user_id == LOCAL_USER_ID` cannot match
      `NULL`, pinned by a test, not assumed.
- [ ] Run: `just test-file app/kernel/tests/test_jobs_installation.py`,
      `just test-file app/kernel/tests/test_jobs.py` (the model changed),
      `just test-file app/capabilities/setup/tests/test_download.py`,
      `just test-file app/kernel/db/tests/test_migrations.py`, `just check`.
- [ ] Commit (feat: the two setup routes are reachable doors, the generated
      schema changes with them):
      `feat(setup): download a catalogue model before any user exists`
      with `User-visible: Der Assistent lädt Einbettungsmodelle schon vor der Einrichtung als Installations-Job herunter und zeigt den Fortschritt.`

---

## Task 7: Provisioning writes the connection in the one commit

**Files:**
- Modify: `app/capabilities/setup/schemas.py` (`SetupRequest` `:23-68` is
  flat today) — add, nested and closed:
  - `ConnectionLLM {preset_id?: str, name?: str, kind: Literal["openai-chat",
    "anthropic"], base_url?: str, api_key: str = "", models_url?: str,
    vendor?: str, model: str}` (the model is typed, never discovered; an
    absent `name` falls back to the preset's label, else the typed model
    string — `create_provider` needs a display name, and a raw preset id
    would be exactly the raw-id text Frage 3 excludes);
  - `ConnectionEmbedding = EmbeddingCatalog {catalog_id: str, name?: str} |
     EmbeddingEndpoint {name?: str, base_url: str, api_key: str = "", model:
     str, dimensions?: int}` (discriminated on the presence of `catalog_id`);
  - `ConnectionRequest {llm: ConnectionLLM, embedding: ConnectionEmbedding}`;
  - `SetupRequest` gains `connection: ConnectionRequest | None = None` and
    `ai_disabled: bool = False`, with the model validator: **exactly one of
    them** — neither, or both, is a 422 naming the field ("no AI is an
    explicit exception").
- Modify: `app/capabilities/setup/service.py` — `complete()` (`:29-96`):
  1. refuse when already set up (unchanged);
  2. with a connection: validate + **re-prove** — for a catalog id the
     kernel `provision_catalog_profile`'s refusals and probe run before any
     write (Frage 2, decided 2026-12-07: the server re-proves the entry); for
     an endpoint the kernel gate + a
     probe; for the LLM the kernel gate + `probe_provider`;
  3. create `User(id=LOCAL_USER_ID, ai_disabled=…)`, flush (the existing
     order, `service.py:43-47`);
  4. the LLM: `create_provider` + `create_default_profile` (tier 3 of the
     cascade serves every task);
  5. the embedding: `provision_catalog_profile` (the file is already in
     `model_dir()` — there is no move; see the amendment's build fact B2) or
     `provision_endpoint_profile`;
  6. the novel/demo path and the four defaults, unchanged;
  7. one commit (`:85`); on any failure after `save_key`:
     rollback + `erase_provisioned_key`, re-raise.
- Modify: `app/capabilities/setup/router.py` — map `NoKeyStoreError` to the
  **503** with the remedy (the race guard the probe cannot replace, call 14;
  the same shape as `POST /api/settings/providers`), the provision refusals
  to 422 naming their field/code, the catalog refusals to their 404/409/422
  (the settings download's own order).
- Test: `app/capabilities/setup/tests/test_setup_connection.py` (new;
  fixtures: the kernel test catalog staged + a `files_vendor`, a
  `ChatVendor`, `NARRE_KEYRING=off`, the existing `tests/conftest.py:12-29`).

**Interfaces:**
- Consumes: Tasks 4, 5, 6.
- Produces: the request shape Task 9's `ProvisioningStep` posts
  (`ProvisioningStep.tsx:210-227` extends).

**Steps:**
- [ ] Failing tests first, one per Review Focus item 4: the happy catalog
      path (user + default provider profile + active embedding profile with
      the entry's `model_revision` + the flag false + the novel, **one
      commit**), the endpoint path, the `ai_disabled` path (no provider, no
      profile, the flag true), neither/both → 422, a gated entry without
      acceptance → 422, a missing key store → 503 and **no rows**, a commit
      failure → the key erased.
- [ ] Implement; run `just generate` (the request schema changed).
- [ ] Run: `just test-file app/capabilities/setup/tests/test_setup_connection.py`,
      `just test-file app/capabilities/setup/tests/test_setup.py`,
      `just check`.
- [ ] Commit: `feat(setup): provisioning stores the AI connection in one commit`
      with `User-visible: Der Assistent verbindet Sprach- und Einbettungsmodell bei der Einrichtung; „Ohne KI fortfahren" ist die ausdrückliche Ausnahme.`

---

## Task 8: The wizard's fifth step — frame, state, and the language-model face

**Files:**
- Modify: `app/capabilities/setup/web/routes.tsx` — the `/setup/connection`
  route between ai-rules and provisioning (`:55-93`), the tuple `:103-109`,
  the lazy chunk `:11-30`, `redirectIfSetUp` unchanged.
- Modify: `app/capabilities/setup/web/wizardState.ts` — `WizardStepPath`
  (`:195-199`) gains the path; **non-secret** fields only: `catalog` (the
  chosen entry id, default the first catalogue entry), `embedMode`
  (`catalog` | `endpoint`), `preset` (id or `custom`), `llmKind`, `llmUrl`,
  `llmModel`, `endpoint`-fields for the embedding (`embedUrl`, `embedModel`);
  search-param names and the step union updated; `wizardSearch()` drops
  defaults as today.
- Create: `app/capabilities/setup/web/connectionSecrets.ts` — the module-scope
  in-memory store `{llmKey?: string, embedKey?: string, ready: boolean}` with
  `set`, `take` (read-and-clear on successful provisioning), `reset`; never
  exported into state, never persisted. **This is the mechanism the spec's
  "component memory only" sentence means** (the step and the provisioning
  step are different routes; see the amendment's build fact B5).
- Modify: `app/capabilities/setup/web/WizardHeader.tsx` — `STEPS` (`:48-53`)
  becomes five, `activeStep: 1|2|3|4|5` (`:56-63`; the type line is `:59`).
- Modify: `app/capabilities/setup/web/steps/AiRulesStep.tsx:420-434` —
  continue → `/setup/connection`.
- Create: `app/capabilities/setup/web/steps/ConnectionStep.tsx` +
  `app/capabilities/setup/web/steps/connection/LlmFace.tsx`
  (the preset select filled from `GET /api/settings/presets`, "Eigener
  Endpunkt", the typed model, the key field, "Verbindung prüfen" posting
  `POST /api/settings/providers/probe`, the latency/green face, the red face
  with "Erneut prüfen").
- Modify: `app/capabilities/setup/web/i18n/{de,en,fr}.json` —
  `setup.wizard.step4`/`step5` (five steps; provisioning becomes step 5),
  `setup.connection.*` (the copy from Task 1's boards).
- Test: `app/capabilities/setup/web/steps/ConnectionStep.test.tsx`,
  `app/capabilities/setup/web/wizardState.test.ts`,
  `app/capabilities/setup/web/routes.test.tsx` (five steps, the inverse gate
  on the new path), the WizardHeader test.

**Interfaces:**
- Consumes: Task 1's boards; `GET /api/settings/presets`; Task 4's probe.
- Produces: the state Task 9's embedding face and Task 7's body read.

**Steps:**
- [ ] Port the boards' frame + LLM face; the key field writes only into
      `connectionSecrets`; every other answer goes through `useWizardState`.
- [ ] "Weiter" is disabled until the LLM probe is green **and** the embedding
      face is green (Task 9 supplies that half; until then the step's own
      test stubs it).
- [ ] Run: `pnpm --dir web vitest run app/capabilities/setup/web`,
      `just test-frontend` once at the end of Tasks 8+9, `just generate`,
      `just check`.
- [ ] Commit: `feat(setup): the wizard's connection step asks for the language model`
      with `User-visible: Der Assistent hat einen fünften Schritt, der Sprachmodell und Endpunkt abfragt und vor dem Weitergehen prüft.`

---

## Task 9: The connection step's embedding face and the "without AI" way

**Files:**
- Create: `app/capabilities/setup/web/steps/connection/EmbeddingFace.tsx` (the
  two catalogue cards from `GET /api/settings/embedding-catalog` —
  `CatalogEntryRead` already carries `label_key`, `languages`, `bytes`,
  `dimensions`, `license_id`, `license_url`, `license_requires_acceptance`,
  `state`, `downloaded_bytes`, `min_ram_mb`, `min_disk_mb`; the preselected
  card is the catalogue's first), the acceptance checkbox gating the download
  button, the download started with
  `POST /api/setup/embeddings/{entry_id}/download` and the progress polled
  from `GET /api/setup/embeddings/downloads/{job_id}`, the green probe via
  the catalogue door of Frage 4 (decided 2026-12-07, recommendation a): the
  by-value
  `POST /api/settings/embedding-profiles/probe` gains the `catalog_id`
  branch (Task 5) and the card's green face is exactly the check the
  activation performs anyway, dimension and latency included, nothing
  stored — "Erneut versuchen"/"Erneut prüfen" as the boards show.
- Create: `web/ui/aiOffDialog.tsx` (the shared confirmation — the shell tree,
  `@shell/ui/…`, used by Task 10's switch too; the text from the shared
  catalogs, see below), wired to „Ohne KI fortfahren" at the step's bottom:
  one checkbox, then "Weiter" navigates to `/setup/provisioning` with
  `ai_disabled` recorded in `connectionSecrets.ready=false` + a URL flag the
  provisioning step reads (`ohne-ki=1`).
- Modify: `app/capabilities/setup/web/steps/ProvisioningStep.tsx` — the POST
  body (`:210-227`) gains `connection`/`ai_disabled` from the wizard state +
  the secrets store; the arrival guard (`:293-301`) returns to
  `/setup/connection` when the store is not `ready` and the URL says a keyed
  connection was chosen (a reload asks for keys again, not for the model).
- Modify: shared catalogs `i18n/{de,en,fr}.json` — the confirmation's text
  (one text, both surfaces).
- Modify: `app/capabilities/setup/web/i18n/{de,en,fr}.json` —
  `setup.connection.*` for the embedding face.
- Test: `app/capabilities/setup/web/steps/ConnectionStep.test.tsx` (the
  licence gate, the download progress, the probe faces, the dialog),
  `app/capabilities/setup/web/steps/ProvisioningStep.test.tsx` (the body
  carries the connection; the reload guard), the shared-dialog test.

**Steps:**
- [ ] Port the embedding face; assert in the component test that no key
      value reaches the URL or the state.
- [ ] Wire the dialog and the provisioning body; the reload guard.
- [ ] Run: `pnpm --dir web vitest run app/capabilities/setup/web`,
      `just test-frontend`, `just generate`, `just check`.
- [ ] Commit: `feat(setup): the wizard downloads the embedding model and offers continuing without AI`
      with `User-visible: Der Assistent lädt das Einbettungsmodell mit Lizenz-Zustimmung herunter und erlaubt ausdrücklich „Ohne KI fortfahren".`

---

## Task 10: AI rules — the "off" face, the switch, the five alerts' text

**Files:**
- Modify: `app/capabilities/settings/web/ai-rules/diagnoseSection.tsx`
  (`:27-93`) — the `disabled` face: "KI ist ausgeschaltet" + the switch;
  switching on PATCHes `{"ai_disabled": false}`; switching off opens the
  shared `@shell/ui/aiOffDialog` and PATCHes `{"ai_disabled": true}`; after
  switching on without a provider the card falls back to the existing
  `unconfigured` face with its link.
- Modify: the five alert surfaces get `ai-disabled` through the existing
  `failureKey`/`CODE_KEY` mapping (Task 3) — verify each renders the text
  and the link: `PromptBar.tsx:148`, `KnowledgeDock.tsx:440-485`,
  `EntityInterview.tsx:296,356` (via `useInterview.ts:168-202`),
  `SourcesPage.tsx:84,345`; their tests gain the code.
- Modify: `app/capabilities/settings/web/i18n/{de,en,fr}.json` — the
  diagnose strings.
- Test: `diagnoseSection.test.tsx`, the touched surfaces' tests,
  `web/lib/api/errors.test.ts` (already pinned in Task 3).

**Steps:**
- [ ] Port the boards' diagnose state; the switch's two directions.
- [ ] Run: `pnpm --dir web vitest run app/capabilities/settings/web`,
      `just test-frontend`, `just check`.
- [ ] Commit: `feat(settings): the AI rules diagnose card shows the switched-off state and its switch`
      with `User-visible: Die Diagnose in den KI-Regeln zeigt „KI ist ausgeschaltet" und schaltet mit einer Bestätigung wieder ein.`

---

## Task 11: E2E — the wizard connects a real provider

**Files:**
- Modify: `app/capabilities/setup/e2e/conftest.py` (`:19-31` — `seed_user=False`
  stays) — a `connection_stack` fixture: a distinct `acquire_stack` key,
  `NARRE_EMBEDDING_PROVIDER=""`/`NARRE_EMBEDDING_MODEL=""`,
  `NARRE_EMBEDDING_CATALOG=TEST_CATALOG`,
  `NARRE_EMBEDDING_MODEL_SOURCE=files_vendor.base_url`,
  `NARRE_MODEL_DIR=<session tmp>`, `NARRE_KEYRING=off`, the `files_vendor`
  and `chat_vendor` fixtures in this conftest (the settings conftest's
  `catalog_*` shape at `:404-480`, lifted; `seed_user=False`).
- Create: `app/capabilities/setup/e2e/test_connection_e2e.py`.

**The leg proves (spec §7 rows "The wizard ends in real providers" and "Keys
stay out of the URL"):**
- [ ] `/` → `/setup`; walk basis → structure → ai-rules → connection.
- [ ] The LLM half: a preset filled from the vendor (`chat_vendor`'s
      `http://127.0.0.1:…` is private, so a key is allowed), the model typed,
      "Verbindung prüfen" green.
- [ ] The embedding half: the first entry preselected; switch to
      `tiny-licensed-test` — the download button is disabled until the
      licence checkbox; download → progress → `ready`; probe green
      (dimension).
- [ ] "Weiter" → provisioning → the shelf; `GET /api/settings/driver` →
      `configured`; the default provider profile and the active embedding
      profile exist (via the settings API reads); the wizard's E2E never
      restarts the API (profiles serve without env).
- [ ] `test_location_search_never_carries_a_key`: after typing the key and
      navigating on, `page.url` has no key substring; reload at
      `/setup/provisioning` returns to the connection step asking for the
      key (`test_a_reload_asks_for_the_key_again`).
- [ ] `assert_accessible` (axe WCAG A/AA, `app/kernel/testing/a11y.py:82`) on
      every new face.

**Gate:** `just test-e2e-file app/capabilities/setup/e2e/test_connection_e2e.py`,
then `just test-e2e setup` (alone — one stack).

**Commit:** `test(e2e): the wizard connects a provider and a downloaded model end to end`

---

## Task 12: E2E — no AI is explicit, and the new faces fit

**Files:**
- Modify: `app/capabilities/setup/e2e/test_connection_e2e.py` (or a sibling
  `test_no_ai_e2e.py` if the file grows past a readable size).

**The leg proves (spec §7 rows "No AI is explicit" and the phone floor):**
- [ ] The same walk; a red probe (a dead endpoint) — the confirmation is the
      only way past it; one checkbox; provisioning ends with `ai_disabled`.
- [ ] Every door answers `ai-disabled`: the driver read answers `disabled`
      (`GET /api/settings/driver`); the 409 doors are
      `POST /api/knowledge/documents` (`knowledge/router.py:108`),
      `POST /api/knowledge/reembed` (`:157`), `POST /api/knowledge/search`
      (`:185`), `POST /api/knowledge/extraction/{novel_id}` (`:208`),
      `POST /api/knowledge/consistency/{novel_id}` (`:334`) and the prompts
      live test (`prompts/router.py:266`) — all with `code: "ai-disabled"`;
      the writing continuation (`writing/router.py:817`) AND the chat ask
      (`chat/router.py:107`) answer the coded SSE error frame (HTTP 200).
      The prompts **preview** (`prompts/router.py:180`) is provider-free
      and stays out of the door list. (2026-12-07, HeyDeer review of PR 3a:
      preview and chat ask corrected here.)
- [ ] AI rules: the diagnose card shows "KI ist ausgeschaltet"; the switch
      turns AI on → `driver` = `unconfigured` with the provider-form link;
      switching off re-opens the confirmation.
- [ ] `assert_page_fits` at 360 px over the connection step and the changed
      diagnose card (`app/kernel/testing/viewport.py:141`); the dark AI rules
      keep the axe floor (the pattern of
      `settings/e2e/test_ai_rules_e2e.py:438`).

**Gate:** `just test-e2e setup` (alone).

**Commit:** `test(e2e): without AI every door answers ai-disabled and the new faces fit 360 px`

---

## Task 13: Docs — the user documentation

*(2026-12-07, leader's ruling: the docs commit comes first — Lane A puts the
specification before the build (the pattern of #1214). The dated amendment is
applied to the spec and this plan is moved into the repo in PR 3a's docs
commit; Task 13 keeps only the user docs.)*

**Files:**
- Modify: `docs/features/INDEX.md:52` — "Five steps: starting point,
  dramatic structure, AI rules, connection, provisioning".
- Modify: `README.md` (the quick start's fresh-install paragraph), 
  `docs/user/install.md` (the wizard's connection step beside the
  Settings → AI rules path at `:290-300`; `NARRE_SECRET_KEY` named where a
  key is stored), `docs/user/guide.md`, `docs/user/troubleshooting.md`
  (the `ai-disabled` remedy and the switch).
- Modify: `docs/design/stitch/gaps/2026-12-07-connection-setup.md` rows whose
  triggers landed (the living-document rule).

**Steps:**
- [ ] Re-read every user-doc paragraph against the code.
- [ ] Run: `just test-docs`, `just check` (lint covers the prose files'
      links), `just verify all` before PR 3d's merge (run it alone).
- [ ] Commit: `docs: the setup wizard's fifth step and the switched-off AI in the user docs`
      with `User-visible: Die Benutzerdoku beschreibt den Verbindungsschritt, den Modell-Download und das Weitermachen ohne KI.`
      (The spec amendment is already in the tree from PR 3a's docs commit.)

---

## The PR cut (Frage 5, decided 2026-12-07 — the four-PR cut this plan builds)

Four pull requests, no task split at a seam; each PR ends green and holds
alone. The order and the dependencies:

1. **PR 3a — Tasks 2+3** (the flag, the sentinel, the call sites, the
   `disabled` driver, the PATCH, the web error mapping). No new surface —
   its E2E proof is every existing leg green plus the settings smoke suite,
   the precedent of PR 1's E2E line in the spec §6. Depends on nothing
   unmerged. Task 1's design round may run in parallel.
2. **PR 3b — Tasks 4+5+6+7** (the kernel provision modules, the two probe
   doors, the installation job, provisioning's one commit). Depends on 3a
   (the kernel provision calls read the flag; the probe doors and the
   generated schema build on 3a's code). Proof: the kernel tests, the
   settings suites unchanged green (the moved rules behave identically),
   the setup download tests without a user row, the migration test, the
   settings `embedding_catalog` E2E green. Fallback when a window runs
   short: 3b splits cleanly into (4+5) and (6+7).
3. **PR 3c — Tasks 1+8+9+11** (the design round, the connection step as one
   surface, the wizard's browser leg). Task 1 runs while 3a/3b build; the
   new E2E leg lands with the surface it proves — rule 2's seam. Depends on
   3b (the doors, the request shape, the download routes).
4. **PR 3d — Tasks 10+12+13** (the AI-off face with its switch, the
   "every door" leg with the 360 px proof, docs and the dated spec
   amendment). Depends on 3c (the step exists; the switch's dialog is the
   shared component Task 9 built).

Each PR carries its own whole-branch review and its own `just verify all`
before merge — four runs is the price that decouples the Z.ai windows and
keeps every stand individually load-bearing. Robust window stops are the PR
boundaries: after 3a (the flag end-to-end by API), after 3b (the backend
complete), after 3c (the wizard complete), after 3d (everything). Task 8
alone is *not* a window stop (a green tree, but half a surface with a stub) —
keep 8+9 in one window.

## Reviews and the merge gates

- One independent reviewer reads each PR's whole diff against `main`: the
  Review Focus list is the checklist, restricted to what the PR touches;
  every `Important` and `Nit` finding is answered in one consolidated fix
  round, re-reviewed once (diff A→B + the findings), then only the gates a
  fix touched re-run.
- **Individually shippable:** every task's commit leaves the tree green and
  leaves no half-migration, no unreachable route and no key in any persisted
  place. Each PR of the cut holds alone on `main`: 3a changes behaviour only
  for a flag nothing sets yet; 3b adds doors nothing calls yet and moves
  rules whose behaviour the settings suites pin unchanged; 3c's surface is
  complete within it (Tasks 8+9 are one surface split across two commits —
  the PR, not each commit, is the shippable unit there); 3d completes the
  faces, the proof and the docs. No task depends on a later one to be
  *correct*; only the wizard's end-to-end promise needs the whole cut.
- **Merge gate, per PR:** `just verify all` green (alone, on the quiet
  machine), the whole-branch review green, the evidence directories
  deleted, the PR title a plain sentence naming that PR's change, the merge
  is the owner's.
- **PR 3d is the design's last PR:** after its merge, the Weg-C epic closes
  with its last child (`docs/superpowers/follow-ups.md`).
- **Review of this plan (2026-12-07):** see the section at the end.

---

## Review 2026-12-07 — the consolidated fix round

One line per finding of the independent review ("Needs fixes"), each with
its outcome:

- **I1 (step files in the wrong tree):** fixed — every wizard file path in
  Tasks 8 and 9 corrected against the tree at `3a50fed54`
  (`app/capabilities/setup/web/steps/…`, `WizardHeader.tsx` directly under
  `web/`, no `components/`; `wizardState.test.ts`/`routes.test.tsx` under
  `web/`; step tests beside the steps). `web/ui/aiOffDialog.tsx` stays —
  the shell is the shared UI's home (`@shell/ui`), not a stray capability
  file.
- **I2 (no endpoint for the catalogue branch's green probe):** confirmed at
  the code — `EmbeddingProbeRequest` carries only `kind:
  "openai-compatible"` (`settings/schemas.py:559-584`), and the activation
  writes, so no existing door probes a catalogue entry by value. Added as
  **Frage 4** in the questions file with recommendation (a) — the
  `catalog_id` branch on the embedding probe, which is exactly the check
  the activation performs anyway (the owner's 2026-12-06 guideline); Task 5
  builds the door, Task 9 calls it, the amendment gains **B14**.
- **M1 (stale anchor):** fixed — Task 12 cites `writing/router.py:817`
  (`:739` verified as `undo_scene_split`'s docstring).
- **M2 (migration head list misleading):** fixed — the Global Constraints
  name the real head `016e692f6b3d` (verified: nothing descends from it)
  and drop the five non-head files.
- **M3 (hidden commit types over reachable endpoints):** fixed — Task 4 and
  Task 6 commit as `feat` with real `User-visible:` lines naming the new
  doors; the kernel moves ride inside them.
- **M4 (LLM profile name unset):** fixed — Task 7's `ConnectionLLM` states
  the fallback (preset label, else the typed model string); Frage 3 in the
  questions file carries the same half-sentence.
- **Nit 1 (Task 3's User-visible ahead of its face):** fixed — the commit
  step notes the sentence becomes fully true with Task 10.
- **Nit 2 (one migration vs two):** fixed — the Global Constraints say one
  migration per task that needs one (Tasks 2 and 6), each behind the
  then-current head.
- **Nit 3 (errors.ts citations):** fixed — `CODE_KEY` cited as `:91-125`
  with the `Record<ErrorCode, MessageKey>` annotation as the exhaustive
  pin, the sentence loop at `errors.test.ts:81`.
- **Nit 4 (generic job read untested for ownerless rows):** fixed — Task 6
  pins a test that `GET /api/jobs/{job_id}` never answers an ownerless row
  (`jobs/router.py:42-48`); the amendment's B3 carries the half-sentence.
- **Missing question (the cut):** added as **Frage 5** in the questions
  file — the four-PR cut above is the recommendation the owner decides at
  confirmation; the plan builds it.
- **B14 (the catalogue probe door):** added to the amendment, dated, tied
  to Frage 4's recommendation.
- **Nach-Review 2026-12-07, Minor (Task 5's commit type):** fixed — the
  door is cleanly separable from the kernel move, so Task 5 commits twice:
  the move as `refactor(embeddings)` (behaviour identical, the settings
  suites are its pin), the door as `feat(settings)` with a real
  `User-visible:` line; the reason for the split is named in the commit
  step.
- **Nach-Review 2026-12-07, Nit (typo):** fixed — „Widpricht" →
  „Widerspricht" in the questions file, Frage 4, option C.
