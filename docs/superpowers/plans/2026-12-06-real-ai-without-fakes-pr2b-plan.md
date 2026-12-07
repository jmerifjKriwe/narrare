# PR 2b — The embedding profile is an in-app setting with generations (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking. One implementer and one independent
> reviewer per task; the reviewer does not edit, stage, commit or push. One
> whole-branch review after the last task, then the merge gate.

**Goal:** A real embedding profile becomes a user setting: the settings screen
downloads one of two catalogue models (or takes an endpoint), tests it,
activates it in one click, and the knowledge base moves to the new generation
through a per-document background job — while the environment stays the
bootstrap tier and no vector of two models ever shares a searched column.

**Architecture:** `embedding_profiles` is a kernel table (a snapshot with a
`configuration_hash` and one active row per user); `documents.embedding_profile_id`
names the generation that embedded a document, `NULL` for the environment.
Resolution is per request: active profile → complete environment → nothing.
Retrieval filters to exactly one generation before the width guard. A downloads
job already exists (PR 2a); this PR adds the profile API, the one-click
activation, the last-check stamp, the knowledge state read and a
`knowledge-reembed` job that commits per document. The settings section and the
sources faces come from the approved Stitch screens.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2 async, Alembic, PostgreSQL +
pgvector, pytest; React + TanStack Router + TanStack Query + Tailwind; the
kernel job lane; Playwright + axe for E2E; the `http.server` stand-ins in
`app/kernel/testing/vendor.py`.

**Spec:** `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md`
§5.4 (profile, resolution, screen), §5.5 (generations, re-embed job, faces),
§5.7 (catalogue, download, licence, loading, minimums), §6 PR 2b, §7, §8 D2,
calls 5–7, 10, 13–15, 18–21. The binding corrections and owner decisions of
2026-12-06 are in `~/.opencode/plan/2026-12-06-pr2b-spec-amendment.md`; the
build session applies that amendment to the spec in this PR's docs commit.

---

## Global Constraints

- **Lane A** (`AGENTS.md`): one implementer and one reviewer per task, one
  whole-branch review, a new E2E leg per touched surface. Nothing is committed
  before the task's review is green; `--no-verify` and force push are
  forbidden. PR 3 (wizard connection step, provisioning, `ai_disabled`) is out
  of scope.
- **Worktree first** (`using-git-worktrees`). The shared checkout
  `/home/kiesow/projects/narrare` is not edited; the proof stand for line
  numbers is the read-only export at
  `/tmp/opencode/narrare-main-pr2b` (`narrare/main` = `2960fb906`). Re-read
  every line number in the working tree at implementation.
- **Schema:** one revision after the head at implementation. The export has one
  head, `a2a1bab7a298`; the spec's `708f7c779277` is stale. `just db-revision
  "<message>"` drafts it, and the migration test
  (`app/kernel/db/tests/test_migrations.py:211-243`) proves empty-database
  migrated equals the models.
- **Commands:** `just check` · `just test-file <path>` · `just test-e2e-file
  <path>` · `just verify` · `just verify all` · `just generate` after schema
  or API changes · `pnpm vitest run <path>` for web units. One E2E stack at a
  time (the 9-GB machine dies with two). A gate counts only when its output was
  read.
- **Generated files:** `just generate` after every OpenAPI/schema change;
  commit `app/generated/*`, `web/lib/generated/*`,
  `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`,
  `docs/user/INDEX.md`, `docs/user/help-coverage.md`.
- **i18n (rule 5):** every new key exists in `de`, `en` and `fr`, sorted, same
  keys. A missing key is a build error. No German string hard-coded in TSX.
  The German text list is in Task 4 and Task 7.
- **UI authority:** Stitch. Task 1's approved screens are the only visual
  source; no hand-written layout that the screens do not show. The port keeps
  the W8 AI-rules header authority and the app's own tokens, not the draft's
  invented chrome.
- **No page-level draft state:** no „Verwerfen", no „Änderungen speichern";
  each control (download, activate, probe, create, delete, inline edit save)
  writes its own request (amendment A4).
- **One collective re-embed action:** „Neu einbetten (n)"; no per-document
  buttons, no „Aktuell" chip, no per-document „eingebettet vor …" (A5).
- **Owner answers (2026-12-06, binding):** Frage 1 responsive fold in the
  port, no new phone screens · 2 environment row always visible, read-only,
  greyed, „Nicht in Benutzung" · 3 the per-profile document count shows ·
  4 one stamp per check, failure overwrites · 6 the derived minimums stand ·
  7 no visible way back to the environment in PR 2b · 8 two PRs on the
  decided cut (see Size and split) · 5 activation stays **synchronous with a
  busy state** (owner answer 5; the activation-as-job variant was weighed and
  not chosen). No question is open; `OPEN (Frage n)` markers are all
  resolved.
- **Execution order:** `0 → 2 → 3 → 5` (PR 2b-a), then `1 → 4 → 7 → 6`
  (PR 2b-b). Task numbers keep their names; Task 5 runs before Task 4 because
  the section consumes Task 5's endpoints, and no task depends on a later
  one.
- **PR split (owner decision 8, the K1 cut):** **PR 2b-a** = Tasks 0, 2, 3, 5
  — kernel, settings API, and the whole knowledge backend (guard, job, state
  read), **no new surface and no reachable activation path without its
  repair**: nothing calls the new endpoints from a screen yet, the shipped
  sources page has no re-embed caller, so no search hit can be lost and no
  two generations can mix in a searched column. **PR 2b-b** = Tasks 1, 4, 7,
  6 — the design round, both surfaces, both browser E2E legs, docs and
  deploy. Each PR gets its own whole-branch review at its cut.
- **Values (from Task 0):** EmbeddingGemma int8 entry `bytes` 329,781,810 (330
  MB), Granite 1,121,495,276 (1.12 GB); `min_ram_mb` 2304 and 2560, `min_disk_mb`
  571 and 1326 — both in MiB, rendered through the decimal byte formatter (2,4
  GB / 599 MB; 2,7 GB / 1,4 GB). `batch_size` 4 for both (D4 Act 3b). The card
  states the entry's total bytes, not the weights file's.
- **Commits:** conventional; `feat`/`fix`/`perf`/`docs` carry a real
  `User-visible:` line; hidden types (`chore`, `refactor`, `test`, `build`) do
  not. Each commit ends with `Assisted-by: OpenCode (<model>)` via `git commit
  --trailer`. The merge commit is the owner's; the PR title is a plain
  sentence, never conventional.
- **Evidence** stays out of the commit: `.superpowers/sdd/pr2b/<task>/` holds
  tree hashes, diffs, commands and their output. Delete it before merge.

## Review Focus

1. **A failed probe never becomes active.** One-click activation loads and
   probes before the flip; a broken file, missing file or wrong graph output
   answers 422, the previously active profile stays active, and nothing is
   stamped. Pinned in Task 3
   (`test_a_failed_catalog_activation_leaves_the_previous_profile_active`).
2. **A profile is a snapshot.** Hashed columns are immutable at the write gate;
   two profiles of the same width never mix in search; a catalog pin change
   invalidates an onnx profile by name. Pinned in Tasks 2, 3 and 5
   (`test_a_changed_catalog_pin_is_a_named_problem`,
   `test_a_snapshot_column_cannot_change`,
   `test_two_profiles_of_one_width_do_not_mix`).
3. **Activation never starts the job.** The answer carries `stale_documents`
   and nothing runs; the job is a separate click. Pinned in Task 3
   (`test_activation_answers_the_stale_count_and_starts_no_job`); Task 5's
   API-level E2E relies on it — the re-embed job exists only after its own
   POST.
4. **The generation guard is exact.** Search sees one generation; env `NULL`
   documents vanish from search and chat the moment a profile activates and are
   counted; ingest stamps the active generation; widths are compared only
   inside a generation. Pinned in Task 5
   (`test_activation_excludes_and_counts_the_environment_corpus`,
   `test_ingest_stamps_the_active_generation`,
   `test_search_sees_one_generation_only`).
5. **The re-embed job commits per document and survives.** Progress is
   documents moved; a failure leaves moved documents moved and names the
   document; „Erneut starten" resumes by moving the rest; a generation switch
   mid-job ends it as failed naming both profiles. Pinned in Task 5
   (`test_the_job_moves_only_the_other_generation`,
   `test_a_failed_job_leaves_moved_documents_moved_and_resumes`,
   `test_a_generation_switch_mid_job_fails_naming_both`) and Task 7's browser
   leg (`test_a_switch_marks_counts_and_reembeds`).
6. **Deletion is guarded twice.** The service refuses with the count and the
   database's RESTRICT is the last word; deleting the active profile is
   refused while documents embed; deactivating with documents is refused (A3).
   Pinned in Task 2 (`test_the_database_refuses_the_delete_of_a_profile_with_documents`,
   the direct FK delete) and Task 3 (the service refusals with the count).
7. **Licence acceptance travels.** Download payload → manifest →
   `license_accepted_at` on the profile; a ready entry without acceptance is
   refused at activation; the acceptance is not invented by the UI. Pinned in
   Task 2 and Task 3.
8. **The last-check stamp is honest.** Failure overwrites an older success with
   its time; a never-checked row answers null; the environment row has none; the
   stamp is never a health badge. Pinned in Task 3 and Task 4.
9. **No invented surface.** No page-level save, no per-document re-embed, no
   „Aktuell" chip, no per-document embedded-at time, no header chrome, no delete
   on the environment row. Pinned in Task 4 and Task 7 web tests and the E2E.
10. **The phone and accessibility floor.** The new section and the changed
    sources faces fit 360 px without horizontal overflow, have AA contrast, and
    the sources search keeps its existing label; axe is clean. Pinned in the
    Task 4 and Task 7 E2E with
    `assert_page_fits` (`app/kernel/testing/viewport.py:69`).
11. **The container reaches a host endpoint.** Compose has the host-gateway
    mapping, the Unraid template has the equivalent, and the template test pins
    it. Pinned in Task 6.
12. **Docs say what the code does.** No paragraph still names
    `POST /api/knowledge/reembed` as a synchronous re-embed, and the RAM/disk
    minimum and model directory appear where the spec says. Pinned in Task 6.

## Size and split — decided (owner answer 8, 2026-12-06)

The measured scope: seven task seams plus the design round; roughly 2,800–3,800
changed lines across kernel, settings, knowledge, web, i18n, tests, E2E, docs
and deploy. Two PRs, on the cut that satisfies the owner's condition (the
first PR ships alone: no lost search hits, no mixed generations in a searched
column). Two candidates were weighed:

- **K1 — backend first (chosen).** PR 2b-a = Tasks 0, 2, 3, 5: the kernel
  revision, the settings profile API, and the whole knowledge backend
  (generation guard, stale flags, 202 re-embed job, state read) land before
  any screen can reach them. Deliverable because the shipped web has no
  re-embed caller and no new UI routes the new endpoints — activation is
  reachable only through the API, and by then the guard and the job (the
  repair path) already exist, so a switched generation can neither mix into a
  searched column nor strand a corpus without its move. PR 2b-b = Tasks 1, 4,
  7, 6: the design round, both surfaces, both browser E2E legs, docs, deploy.
  Both reviews are balanced (~half the diff each) and each is one coherent
  seam story.
- **K2 — the inert kernel first (rejected).** PR 2b-a = Tasks 0 + 2 only
  (an unused table, resolution that falls back to the environment, licence
  manifest); PR 2b-b would carry Tasks 1, 3, 5, 4, 6 — roughly three
  quarters of the diff in one review. Deliverable trivially, but the second
  review is exactly the mega-review the owner's split rule exists to avoid.

K1 wins on review readability at equal deliverability. Task 5's faces live in
Task 7 so no seam is cut in half; the API-level leg proves PR 2b-a, the two
browser legs prove PR 2b-b.

---

### Task 0: The measured minimums and the catalog's display fields

**Files:**
- Modify `app/kernel/embeddings/catalog.py` (`CatalogEntry`, `from_mapping`),
  `app/kernel/embeddings/catalog.json`
- Create `docs/superpowers/reports/embedding-eval/minimums.md`
- Test `app/kernel/tests/test_catalog.py`

**Interfaces:**
- Adds to `CatalogEntry`: `label_key: str | None = None`,
  `languages_key: str | None = None`, `variant: str | None = None` (the
  technical quantisation label, `int8` / `fp32` — never translated),
  `license_key: str | None = None`,
  `license_url: str | None = None`, `min_ram_mb: int | None = None`,
  `min_disk_mb: int | None = None`.
- Validation: a present key/url/variant is a non-empty string; a present
  minimum is a whole number ≥ 1; absent stays `None`. The test catalogue's rows
  stay valid unchanged.
- The shipped rows gain the keys listed in Task 4's i18n table, the Gemma terms
  URL (`https://ai.google.dev/gemma/terms`) and the Apache URL
  (`https://www.apache.org/licenses/LICENSE-2.0`), plus `2304`/`571` and
  `2560`/`1326`.

- [ ] **Step 1: Write the failing tests**

In `app/kernel/tests/test_catalog.py`:

```python
def test_the_shipped_entries_name_their_keys_and_minimums():
    entries = load_catalog().entries
    assert [entry.id for entry in entries] == ["embeddinggemma-300m", "granite-embedding-278m"]
    gemma, granite = entries
    assert gemma.label_key == "settings.ai.embedding.catalog.embeddinggemma.name"
    assert gemma.variant == "int8" and granite.variant == "fp32"
    assert gemma.min_ram_mb == 2304 and gemma.min_disk_mb == 571
    assert granite.min_ram_mb == 2560 and granite.min_disk_mb == 1326
    assert gemma.bytes == 329_781_810 and granite.bytes == 1_121_495_276

def test_a_blank_label_key_refuses_by_field_and_entry():
    raw = _entry({"label_key": "  "})
    with pytest.raises(RuntimeError, match="tiny-embedder-test: label_key"):
        CatalogEntry.from_mapping(raw)
```

Use the file's existing `_entry(...)` helper for the minimal valid row; add the
same one-line refusals for a blank `license_url` and a `min_ram_mb = 0`. Add
`test_a_row_without_the_display_fields_still_loads` over the test catalogue.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_catalog.py`
Expected: FAIL — `CatalogEntry` has no `label_key`, the shipped JSON has none.

- [ ] **Step 3: Implement and measure**

Extend the dataclass and `from_mapping` with the six optional fields and their
refusals. Pin the shipped values above. Derive the minimums exactly as the
amendment's A1 says and write `minimums.md` with: the record paths
(`docs/superpowers/reports/embedding-eval/runs/2026-12-05-1523-embeddinggemma-300m-int8-b4.peak.txt`
and
`docs/superpowers/reports/embedding-eval/runs/2026-12-05-1523-granite-embedding-278m-b4.peak.txt`,
`peak_rss_mb=1590` / `=1940`), the formula (next 256 MiB after `peak + 512`,
disk = entry bytes + 256 MiB), the resulting numbers in MiB, the batch size 4
and the image growth without a model. The catalog fields are MiB integers; the
cards render them through the same decimal byte formatter as the entry size
(Task 4) — `2304` MiB reads „2,4 GB", `571` MiB reads „599 MB". Record that
conversion in `minimums.md` so the card copy and the field cannot drift.
For the image growth, read the published image sizes of the two release tags
that bracket PR 2a (`docker manifest inspect
ghcr.io/jmerifjkriwe/narrare:<tag>` per tag and sum the layer sizes; pick the
tags with `git tag --sort=-creatordate` around PR 2a's merge). When the
registry is unreachable, record the local image's `docker image inspect` size
with its tag and commit instead. Do not add the minimums to `RESULTS.md` — it
is generated by the bench.

- [ ] **Step 4: Run the tests and the fast gate**

Run: `just test-file app/kernel/tests/test_catalog.py` then `just check`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings/catalog.py app/kernel/embeddings/catalog.json \
  app/kernel/tests/test_catalog.py \
  docs/superpowers/reports/embedding-eval/minimums.md
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "chore(embeddings): the catalog names its display keys and minimums"
```

No `User-visible:` line: no surface reads these fields yet.

---

### Task 1: The Stitch correction round (F1, F2, F3 and the six decisions)

**Blocked on:** Task 0 (its values are the F3 line's numbers).

**Files (outside the repository, the owner's design folder):**
- `/home/kiesow/Documents/Designs/narrare-embedding-settings/` — `design.json`,
  `screens/*.html`, `DESIGN.md`
- The Stitch project `narrare` (`projects/15314899202287259920`) and its two
  assets (light Literary Modernism, dark Midnight Ink)
- Evidence: a short `ROUND-2026-12-06.md` in the design folder (what was
  regenerated, the `dc check` output, the owner's approval)

**Sub-skill:** load `design-chamber` before the first tool call; its rules for
the design folder, `design.json` and `design_check` are binding. The two
Stitch memories are binding too: corrections and dark variants only as a new
generation, and screen names only from the generation answer. Regenerate in
Stitch; never hand-edit exported HTML (the packaging localisation is the only
documented exception).

- [ ] **Step 1: Read the stand and carry the owner's answers**

`design_read` (or the `dc` CLI) for the canvas; open all ten screens and the
gap document `~/.opencode/plan/2026-12-06-pr2b-stitch-gaps.md`. All eight
questions are answered (2026-12-06, see the questions file): the port
folds responsively — no new phone screens (1); the environment row stays, grey
and unused (2); the document count shows (3); one stamp per check (4);
activation is synchronous with a busy state (5); the
derived minimums stand (6); no visible way back to the environment (7); two
PRs on the decided cut (8). The one remaining ask to the owner at this step is
the **D6 confirmation** (the three
retry faces „Erneut versuchen", „Erneut prüfen", „Erneut starten").

- [ ] **Step 2: Regenerate the round in Stitch (light and dark)**

One generation round, named screens only from the generation answer (never a
guessed name), covering:

1. **F1 — the empty and environment faces** of the section: a fresh install
   with no profile (`source = none`, „Noch kein Einbettungsmodell
   eingerichtet.") and the env-served state as the active card
   („Aus der Umgebung", read-only). Two new screens, light + dark.
2. **F2 — the adoption success card** in the catalogue: hand-placed files
   verified against the pins, manifest written, state `ready`, zero requests.
3. **F3 — the minimum line** on both cards, using Task 0's values as the
   decimal formatter renders them („Arbeitsspeicher ab 2,4 GB · Plattenplatz ab
   599 MB" for Gemma; Granite 2,7 GB / 1,4 GB).
4. **Decision 1** — EmbeddingGemma int8 first and preselected, 330 MB; Granite
   second, 1.12 GB. The licence checkbox and notice before Gemma's download.
5. **Decision 2** — „3. Einbettung"; tasks „4. …", diagnose „5. …".
6. **Decision 3** — „Aktivieren" on a verified card, every state: enabled,
   busy („Wird aktiviert …"), active („Aktiv", disabled), failure (error, card
   unchanged, previous profile active). No pre-switch „Korpus umstellen"
   confirmation; the still-stale state shows the count and the job face instead.
7. **Decision 4** — no „Verwerfen", no „Änderungen speichern"; each control
   stands on its own.
8. **Decision 5** — one collective „Neu einbetten (n)" in the sources alert;
   rows carry only the „Auf altem Stand" mark; no per-document button, no
   „Aktuell" chip, no „eingebettet vor 3 Tagen".
9. **Decision 6** — the profile row's stamp variants: „geprüft vor 2 Minuten",
   „Nicht erreicht · vor 2 Minuten", „Noch nicht geprüft", and the absolute
   form after 24 h. Never a health badge.
10. **Draft corrections** — strip the invented theme toggle and globe (D2);
    footer „Ablichtung" → „Momentaufnahme" and the download card's file line
    wraps at a boundary, not mid-filename (D9); follow the W8 AI-rules header
    authority, not the round's three header variants (D8); raise the
    meta-chip contrast to AA (light ≥ `#5C594F`-class, dark ≥ `#A8A59D`-class;
    13 dc findings); label the sources search input in the draft (the port's
    sr-only label already exists). The drafts stay desktop designs: their
    phone-overflow findings are accepted, not regenerated away — the port
    folds per owner decision 1 and the 360-px E2E legs are the proof.
11. **Phone** — owner decision 1: the responsive fold of the same screens in
    the port, following the folding patterns of today's settings pages
    (header row, alert, cards). No new 360×800 Stitch screens; Task 4's and
    Task 7's 360-px E2E tests are the proof. The `dc check` phone pass still
    runs, its remaining draft findings are recorded as accepted.

- [ ] **Step 3: Check the renders**

Run: `sh '/home/kiesow/Documents/Designs/.chamber/bin/dc' check narrare-embedding-settings`
(or `design_check` with the slug). Every screen at laptop and phone; zero
blocking findings. Fix in a new generation, not by editing HTML. Record the
remaining findings and why they are accepted.

- [ ] **Step 4: Owner checkpoint**

Present the regenerated light/dark pairs and the states boards. The owner
approves or sends one correction list. **No porting starts before the
approval**; Tasks 4 and 7 are blocked on this step (Task 5's backend runs
independently of it).

- [ ] **Step 5: Record the round**

Write `ROUND-2026-12-06.md` in the design folder with the screen ids, the
`dc check` result and the approval. Update `design.json`'s `updated` and screen
titles. No repository commit — the design record is the folder, and the spec
amendment is applied in Task 6.

---

### Task 2: The kernel foundation — profile, generation, resolution, licence

**Files:**
- Create `app/kernel/embeddings/models.py`, `app/kernel/embeddings/provision.py`
- Create the Alembic revision under `app/kernel/db/migrations/versions/`
  (`just db-revision "embedding profiles and document generations"`)
- Modify `app/kernel/contracts/knowledge.py:186-204` (`Document`),
  `app/kernel/embeddings/__init__.py` (resolution),
  `app/kernel/embeddings/openai_compat.py` (`from_profile`),
  `app/kernel/embeddings/onnx.py` (`from_profile`, pin check),
  `app/kernel/embeddings/download.py` (`DownloadResult`, `download_entry`,
  `write_manifest`), `app/capabilities/settings/jobs.py` (payload → download),
  `app/capabilities/settings/catalog_service.py` (payload acceptance)
- Create `app/kernel/embeddings/dependency.py` (the FastAPI door)
- Test `app/kernel/tests/test_embedding_profiles.py` (new),
  `app/kernel/tests/test_download.py`

This task does **not** touch retrieval or the knowledge service: the
generation guard (repository filter, ingest stamp, search pass) is one seam
and lives wholly in Task 5, so this task's gate is reachable on its own — the
signature change here would break the callers that Task 5 fixes.

**Interfaces:**
- `class EmbeddingProfile(UserOwned)` — table `embedding_profiles`, columns
  exactly as amendment A6 plus `normalisation: String(40)`,
  `prefix_rules: String(500)` (canonical JSON), `language_range: String(60)`,
  `configuration_hash: String(64)`, `license_accepted_at: DateTime(tz)`,
  `batch_size: Integer | None`, `is_active: bool`, `last_checked_at`,
  `last_check_ok`; the table CHECK
  `(last_checked_at IS NULL) = (last_check_ok IS NULL)`; partial unique index
  `uq_embedding_profiles_one_active_per_user` on `user_id` where `is_active`.
- `Document.embedding_profile_id: UUID | None`, FK
  `embedding_profiles.id ON DELETE RESTRICT`, indexed.
- `provision.configuration_hash(*, kind, model, model_revision, dimensions,
  normalisation, prefix_rules, language_range) -> str` — sha256 over the
  canonical JSON in that order.
- `provision.create_profile(session, user_id, values) -> EmbeddingProfile`
  (flush, no commit) and `provision.activate(session, user_id, profile) ->
  int` (old-false, new-true, returns the stale count; no commit).
- `async resolve_embedding_provider(session, user_id) -> EmbeddingProvider |
  None` — active profile (`onnx` / `openai-compatible`), else the environment
  builder, else `None`; a stored `fake` or unknown kind serves `None`.
- `async active_generation(session, user_id) -> UUID | None`.
- `get_embedding_provider` remains the name the three routers `Depends` on; it
  is the thin dependency in `dependency.py` over `resolve_embedding_provider`.
- `OnnxEmbeddingProvider.from_profile(profile)` and
  `OpenAICompatibleEmbeddingProvider.from_profile(profile)`.
- `DownloadResult.license_accepted_at: str | None`;
  `download_entry(..., license_accepted_at: str | None = None)`;
  `write_manifest` writes the key when present.

The retrieval guard is **not** an interface of this task:
`PassageRepository.stored_width(generation)` /
`search(vector, limit, generation)` and the document stamp arrive in Task 5
with the service that calls them.

- [ ] **Step 1: Write the failing tests**

`test_embedding_profiles.py`:

```python
async def test_resolution_prefers_the_active_profile(session, user, profile):
    profile.is_active = True
    await session.commit()
    provider = await resolve_embedding_provider(session, user.id)
    assert provider.describe().startswith("onnx model=")

async def test_a_stored_fake_profile_serves_nothing(session, user, profile):
    profile.kind = "fake"
    profile.is_active = True
    await session.commit()
    assert await resolve_embedding_provider(session, user.id) is None

async def test_a_changed_catalog_pin_is_a_named_problem(session, user, profile, monkeypatch):
    profile.model_revision = "0" * 64
    profile.is_active = True
    await session.commit()
    with pytest.raises(NotConfiguredError, match="model_revision"):
        require_embedding_provider(await resolve_embedding_provider(session, user.id))

async def test_the_database_refuses_the_delete_of_a_profile_with_documents(
        session, user, profile, document):
    profile.is_active = True
    await session.commit()
    with pytest.raises(IntegrityError):
        await session.delete(profile)
        await session.flush()
```

The last test is the DB-level word of the RESTRICT foreign key: it deletes the
row directly through the session, below any service, and the flush must raise.

`test_download.py`: `test_the_accepted_licence_lands_in_the_manifest` — a run
with `license_accepted_at="2026-12-06T12:00:00+00:00"` writes the key, and
`manifest_pins` still reads only the file records.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_embedding_profiles.py` and
`just test-file app/kernel/tests/test_download.py`. Expected: FAIL — no table,
no resolver.

- [ ] **Step 3: Implement**

Model + migration: generate, read the revision by eye for the partial index, the
RESTRICT FK and the last-check CHECK, then run the migration test. Resolution: the active row query,
the pin check (`profile.model_revision` against the entry's `model_file`
sha256), the environment fallback through the existing builder (rename the
current `get_embedding_provider` body to `get_embedding_provider_from_environment`
and keep the public dependency in `dependency.py`).
Licence: thread `license_accepted_at` from `enqueue_download`'s payload through
`download_model` into `download_entry` → `DownloadResult` → `write_manifest`.

- [ ] **Step 4: Run the tests and the kernel suites**

Run: the two test files, then `just test-file
app/kernel/db/tests/test_migrations.py`, then `just check`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings app/kernel/contracts/knowledge.py \
  app/kernel/db/migrations/versions \
  app/capabilities/settings/jobs.py app/capabilities/settings/catalog_service.py \
  app/kernel/tests/test_embedding_profiles.py app/kernel/tests/test_download.py
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "chore(embeddings): profiles carry a generation and a licence record"
```

---

### Task 3: The settings profile API and the kernel provisioning helpers

**Blocked on:** Task 2 (its model, provisioning helpers and licence manifest).

**Files:**
- Create `app/capabilities/settings/embedding_service.py`
- Modify `app/capabilities/settings/router.py` (routes at `:514-571`),
  `app/capabilities/settings/schemas.py` (`CatalogEntryRead:507`,
  `DownloadRequest:530`), `app/capabilities/settings/catalog_service.py`
- Modify `app/kernel/embeddings/provision.py` (the activation + stale helpers)
- Test `app/capabilities/settings/tests/test_embedding_profiles.py` (new),
  `app/capabilities/settings/tests/test_embedding_catalog.py`

**Interfaces:**
- `GET /api/settings/embedding-profiles` → `list[EmbeddingProfileRead]` with
  `id, name, kind, base_url, model, model_revision, dimensions,
  normalisation, language_range, batch_size, is_active, license_accepted_at,
  last_checked_at, last_check_ok, embedded_documents, has_key, api_key_hint`.
- `POST /api/settings/embedding-profiles` → 201 `EmbeddingProfileRead`; body
  `name, kind="openai-compatible", base_url, api_key="", model,
  dimensions=None`. An endpoint profile only; `onnx` is born by activation.
- `PATCH /api/settings/embedding-profiles/{id}` → `EmbeddingProfileRead`;
  body `name`, `base_url`, `api_key` (empty keeps), `is_active`. A hashed
  column in the body is 422 naming the field; `is_active: true` flips,
  `false` with documents is 409 with the count.
- `DELETE /api/settings/embedding-profiles/{id}` → 204; 409 with the count
  while documents embed; 409 while the profile is active.
- `POST /api/settings/embedding-profiles/{id}/test` →
  `EmbeddingTestResult {ok, dimension, latency_ms, error}` and stores
  `last_checked_at` / `last_check_ok`.
- `POST /api/settings/embedding-profiles/probe` → the same result, by value,
  stores nothing, `openai-compatible` only.
- `POST /api/settings/embedding-catalog/{entry_id}/activate` → 200
  `EmbeddingActivationResult {profile, stale_documents}`; body `name=None`.
- `GET /api/settings/embedding-catalog` gains `label_key, languages_key,
  variant, license_key, license_url, min_ram_mb, min_disk_mb,
  license_accepted_at`.
- Service errors: `EmbeddingProfileRefusedError(fields, message)` 422,
  `EmbeddingProfileNotFoundError` 404, `EmbeddingProfileInUseError(count)` 409,
  `EmbeddingProfileActiveError` 409, `EmbeddingModelNotReadyError(problems)`
  409, `EmbeddingLicenseMissingError(license_id)` 422,
  `EmbeddingProbeFailedError(message)` 422.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_list_counts_embedded_documents(client, profile, document):
    body = (await client.get("/api/settings/embedding-profiles")).json()
    assert body[0]["embedded_documents"] == 1

async def test_a_snapshot_column_cannot_change(client, profile):
    response = await client.patch(f"/api/settings/embedding-profiles/{profile.id}",
                                  json={"model": "another"})
    assert response.status_code == 422 and response.json()["detail"]["field"] == "model"

async def test_activation_answers_the_stale_count_and_starts_no_job(client, profile):
    body = (await client.patch(f"/api/settings/embedding-profiles/{profile.id}",
                               json={"is_active": True})).json()
    assert body["is_active"] is True
    assert (await client.get("/api/jobs")).json() == []

async def test_a_failed_catalog_activation_leaves_the_previous_profile_active(
        client, catalog_stack, active_profile):
    response = await client.post("/api/settings/embedding-catalog/tiny-embedder-test/activate", json={})
    assert response.status_code == 422
    assert (await client.get("/api/settings/embedding-profiles")).json()[0]["is_active"] is True
```

Add the named test for the licence refusal, the not-ready refusal (naming the
missing file), the delete count, the active-delete refusal, the failed test
stamp, the by-value probe storing nothing, and the catalog list carrying the
minimums/keys/acceptance.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_embedding_profiles.py`
Expected: FAIL — no routes.

- [ ] **Step 3: Implement**

The service owns the gates: kind, URL locality rules copied from the provider
service (`needs_api_key`, the cleartext rule), the keyring write ordering
(`save_key` on the flushed row, `erase_key` on a failed commit), the snapshot
immutability list (`kind`, `model`, `model_revision`, `dimensions`,
`normalisation`, `prefix_rules`, `language_range`, `configuration_hash`), the
activation flip (old-false before new-true), the stale count
(`Document.embedding_profile_id IS DISTINCT FROM profile.id`), and the
delete/deactivate guards. Catalog activation: the refusals in A3's order, the
manifest acceptance read, create-or-reuse by hash, `OnnxEmbeddingProvider`
built and probed with one short text, then flip and stamp `true` in one
transaction. `POST /{id}/test` catches the provider's exception as data and
always stores the two fields. The router only translates; `just generate`
afterwards.

- [ ] **Step 4: Run the tests and the fast gate**

Run: `just test-file app/capabilities/settings/tests/test_embedding_profiles.py`,
`just test-file app/capabilities/settings/tests/test_embedding_catalog.py`, then
`just generate && just check && git status --short` (generated files are
committed with the task).
Expected: PASS, generated files current.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/settings/embedding_service.py \
  app/capabilities/settings/router.py app/capabilities/settings/schemas.py \
  app/capabilities/settings/catalog_service.py \
  app/capabilities/settings/tests/test_embedding_profiles.py \
  app/capabilities/settings/tests/test_embedding_catalog.py \
  app/kernel/embeddings/provision.py app/generated web/lib/generated \
  web/lib/api/openapi.json web/lib/api/schema.d.ts docs/user/INDEX.md \
  docs/user/help-coverage.md
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "chore(settings): the embedding profile API and its activation"
```

---

### Task 4: The „3. Einbettung" section and the settings E2E leg

**Blocked on:** Task 1's owner approval, Task 3 and Task 5 (the section's
stale/job face reads Task 5's state read and calls its 202 re-embed). A UI
task: the UI Agent
implements, the Reviewer reviews.

**Files:**
- Create `app/capabilities/settings/web/ai-rules/embeddingSection.tsx`,
  `app/capabilities/settings/web/embeddingQuery.ts`,
  `app/capabilities/settings/e2e/test_embedding_profiles_e2e.py`
- Modify `app/capabilities/settings/web/ai-rules/AiRulesPage.tsx:36-58,
  183-219`, `app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx`,
  `app/capabilities/settings/web/i18n/{de,en,fr}.json`,
  `app/capabilities/settings/e2e/conftest.py`,
  `app/kernel/testing/assets/test-catalog.json` (a third, licensed tiny entry),
  and the shared catalogue staging helper (modify
  `app/kernel/testing/catalog.py`, which Task 5 created)
- Modify `docs/design/...`? No — the design folder stays outside the repo.

**Interfaces:**
- `useEmbeddingProfiles()`, `useEmbeddingCatalog()`,
  `useEmbeddingState()` (the latter reads `GET /api/knowledge/embedding`, key
  `["knowledge-embedding-state"]`), and the mutation helpers; every write
  invalidates the three keys plus `["settings-driver"]`.
- `formatSize(bytes: number): string` in `embeddingQuery.ts` (or a small
  `format.ts`): the app's decimal ladder as `sources.formatBytes` uses it, with
  GB added and at most one fraction digit (330 MB, 1,1 GB, 599 MB, 2,4 GB).
  The catalog card calls it with `entry.bytes`; the minimum line calls it with
  `min_ram_mb * 1024 * 1024` and `min_disk_mb * 1024 * 1024`.
- `EmbeddingSection` takes no props and owns its queries and their retry
  invalidations: it reads its own three keys and gates its own rendering on
  them, so the page's existing `reads` conjunction for the four shipped
  sections stays untouched — the new section never delays the old ones. It is
  inserted as `<EmbeddingSection />` between `<ModelsSection … />` and
  `<TasksSection … />`. `AiRulesPage` gains the nav link
  `<a href="#sektion-einbettung">{t("settings.ai.nav.embedding")}</a>` and the
  section id `sektion-einbettung`.

**Section content (from the approved Task 1 screens):**
1. **Active profile card** — name, model, dimensions, source chip („Aus der
   App", „Aus der Umgebung", „Endpunkt"), licence date for app profiles,
   „Verbindung prüfen" + the stamp, and the no-profile empty face.
2. **Modell-Katalog** — two cards in catalogue order; each states
   quantization/size/dimensions, languages, the licence notice link, the RAM
   and disk minimum, and its state: not downloaded → licence checkbox (Gemma)
   + „Herunterladen"; downloading → percent, MB and the current file; no space →
   free/needed/reserve; failed → „Fehlgeschlagen" + „Erneut versuchen";
   verified → „Verifiziert · 330 MB" + „Aktivieren"; partial → „Unvollständig
   (von Hand gelegt)" + the download/adoption button; adopted → the F2 success
   card.
3. **Profile list** — the active row and the others (name, source, model,
   dimensions, `embedded_documents` shown — owner decision 3, stamp per A6,
   „Aktivieren" for
   a non-active row, „Löschen" behind `DeleteConfirmDialog` with the refusal
   text), and the environment row: always visible, read-only, greyed with
   „Nicht in Benutzung" once a profile is active, no delete (owner decision 2).
4. **Endpoint form** — name, base URL, optional key, model, optional
   dimensions, the container hint (`host.docker.internal` / `127.0.0.1`),
   „Verbindung prüfen" (by value, stores nothing) and „Profil anlegen"
   (immediate create).
5. **Stale/job face** — when `stale_documents > 0`: „Das Einbettungsprofil hat
   gewechselt." + count + „Neu einbetten (n)"; the job face running/stopped/
   done with „Erneut starten". The section calls the same `POST
   /api/knowledge/reembed` as the sources page; the job is one lane.

- [ ] **Step 1: Write the failing web tests**

`AiRulesPage.test.tsx` / a new `embeddingSection.test.tsx`: the five section
headings in order; the nav link exists; the catalogue card's download button is
disabled until the licence checkbox for a licence-accepting entry; the verified
card shows „Aktivieren"; a failed test renders „Nicht erreicht" with its time;
a never-checked row renders „Noch nicht geprüft"; no „Verwerfen"/„Speichern"
exists; no per-document button is rendered; the form's probe does not POST a
profile; a create posts once and invalidates.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pnpm vitest run app/capabilities/settings/web/ai-rules`
Expected: FAIL — no section.

- [ ] **Step 3: Implement the section and the i18n keys**

Add the German texts below (and their `en`/`fr` translations, same keys,
sorted). Count keys are ICU plurals — `{count, plural, one {…} other {…}}` —
after rule 5; the existing `knowledge.sources.hitCount` is the pattern. The
licence notices and the model names/languages are keys the
catalogue rows name; the section resolves them with `t()`.

| Key (settings capability) | German |
| --- | --- |
| `settings.ai.nav.embedding` | Einbettung |
| `settings.ai.section.embedding` | 3. Einbettung |
| `settings.ai.section.tasks` (reword) | 4. Kaskadierte Modell-Zuweisung nach Aufgaben |
| `settings.ai.section.diagnose` (reword) | 5. System-Diagnose & Reale Fehlertoleranz |
| `settings.ai.embedding.subtitle` | Sprachverständnis für Suche und Wissen — wähle ein Modell aus dem Katalog oder richte einen eigenen Endpunkt ein. |
| `settings.ai.embedding.active.title` | Aktives Profil |
| `settings.ai.embedding.active.sourceApp` | Aus der App |
| `settings.ai.embedding.active.sourceEnvironment` | Aus der Umgebung |
| `settings.ai.embedding.active.sourceEndpoint` | Endpunkt |
| `settings.ai.embedding.active.dimensions` | {count} Dimensionen |
| `settings.ai.embedding.active.licenseAccepted` | Lizenz am {date} akzeptiert |
| `settings.ai.embedding.active.none` | Noch kein Einbettungsmodell eingerichtet. |
| `settings.ai.embedding.active.noneBody` | Suche und Aufnahme warten darauf. |
| `settings.ai.embedding.active.environmentNote` | Die Einbettung kommt aus der Umgebung. Ein eigenes Profil ersetzt sie. |
| `settings.ai.embedding.catalog.title` | Modell-Katalog |
| `settings.ai.embedding.catalog.subtitle` | Modelle werden erst geladen, wenn du sie brauchst. Der Download läuft mit Prüfsumme und braucht Plattenplatz. |
| `settings.ai.embedding.catalog.recommended` | Empfohlen |
| `settings.ai.embedding.catalog.meta` | {variant} · {size} · {count} Dimensionen |
| `settings.ai.embedding.catalog.minimums` | Arbeitsspeicher ab {ram} · Plattenplatz ab {disk} |
| `settings.ai.embedding.catalog.embeddinggemma.name` | EmbeddingGemma 300M |
| `settings.ai.embedding.catalog.embeddinggemma.languages` | 100+ Sprachen, darunter Deutsch, Englisch, Französisch |
| `settings.ai.embedding.catalog.granite.name` | Granite Embedding 278M |
| `settings.ai.embedding.catalog.granite.languages` | 12 Sprachen, darunter Deutsch, Englisch, Französisch |
| `settings.ai.embedding.license.gemma` | Gemma-Nutzungsbedingungen — Hinweis ansehen |
| `settings.ai.embedding.license.apache` | Apache-2.0 — Hinweis ansehen |
| `settings.ai.embedding.catalog.acceptLicense` | Ich akzeptiere die Gemma-Nutzungsbedingungen |
| `settings.ai.embedding.catalog.download` | Herunterladen |
| `settings.ai.embedding.catalog.downloading` | Download läuft … |
| `settings.ai.embedding.catalog.progress` | {percent} % · {done} von {total} MB |
| `settings.ai.embedding.catalog.currentFile` | Aktuelle Datei: {file} |
| `settings.ai.embedding.catalog.noSpace` | Zu wenig Plattenplatz: {free} frei, {needed} nötig, {reserve} Reserve. |
| `settings.ai.embedding.catalog.failed` | Fehlgeschlagen |
| `settings.ai.embedding.catalog.retry` | Erneut versuchen |
| `settings.ai.embedding.catalog.verified` | Verifiziert · {size} |
| `settings.ai.embedding.catalog.notDownloaded` | Noch nicht heruntergeladen |
| `settings.ai.embedding.catalog.partial` | Unvollständig (von Hand gelegt) |
| `settings.ai.embedding.catalog.licenseMissing` | Lizenz unbestätigt |
| `settings.ai.embedding.catalog.licenseAccepted` | Lizenz bestätigt |
| `settings.ai.embedding.catalog.adopted` | Von Hand gelegte Dateien geprüft und übernommen. |
| `settings.ai.embedding.catalog.activate` | Aktivieren |
| `settings.ai.embedding.catalog.activating` | Wird aktiviert … |
| `settings.ai.embedding.catalog.active` | Aktiv |
| `settings.ai.embedding.profiles.title` | Profile |
| `settings.ai.embedding.profiles.active` | Aktiv |
| `settings.ai.embedding.profiles.embeddedCount` | eingebettet: {count, plural, one {# Dokument} other {# Dokumente}} |
| `settings.ai.embedding.profiles.environment` | Umgebung (Systemstart) |
| `settings.ai.embedding.profiles.environmentNote` | Umgebung · vor der Einrichtung aktiv · ohne Profil |
| `settings.ai.embedding.profiles.environmentUnused` | Nicht in Benutzung |
| `settings.ai.embedding.profiles.activate` | Aktivieren |
| `settings.ai.embedding.profiles.delete` | Löschen |
| `settings.ai.embedding.profiles.deleteTitle` | Profil löschen? |
| `settings.ai.embedding.profiles.deleteBody` | „{name}" wird gelöscht. |
| `settings.ai.embedding.profiles.deleteRefused` | Löschen abgelehnt — an diesem Profil hängen noch {count, plural, one {# eingebettetes Dokument} other {# eingebettete Dokumente}}. Stelle den Korpus zuerst auf ein anderes Profil um. |
| `settings.ai.embedding.profiles.deleteActive` | Löschen abgelehnt — das Profil ist aktiv. Aktiviere zuerst ein anderes Profil. |
| `settings.ai.embedding.profiles.snapshotNote` | Ein Profil ist eine Momentaufnahme: Modell, Abmessungen und Regeln bleiben unveränderlich. Name und Schlüssel lassen sich später ändern. |
| `settings.ai.embedding.profiles.test` | Verbindung prüfen |
| `settings.ai.embedding.profiles.testing` | Wird geprüft … |
| `settings.ai.embedding.profiles.reached` | Erreicht |
| `settings.ai.embedding.profiles.unreachable` | Nicht erreicht |
| `settings.ai.embedding.profiles.retest` | Erneut prüfen |
| `settings.ai.embedding.profiles.lastChecked` | geprüft vor {time} |
| `settings.ai.embedding.profiles.lastCheckFailed` | Nicht erreicht · vor {time} |
| `settings.ai.embedding.profiles.lastCheckedAt` | geprüft am {date} |
| `settings.ai.embedding.profiles.neverChecked` | Noch nicht geprüft |
| `settings.ai.embedding.endpoint.title` | Endpunkt-Profil anlegen |
| `settings.ai.embedding.endpoint.subtitle` | Ollama, llama.cpp, vLLM oder ein Cloud-Endpunkt. |
| `settings.ai.embedding.endpoint.name` | Name |
| `settings.ai.embedding.endpoint.baseUrl` | Basis-Endpunkt-URL |
| `settings.ai.embedding.endpoint.apiKey` | API-Schlüssel |
| `settings.ai.embedding.endpoint.apiKeyHint` | Optional bei lokalen Endpunkten |
| `settings.ai.embedding.endpoint.model` | Modell-ID |
| `settings.ai.embedding.endpoint.dimensions` | Dimensionen (optional) |
| `settings.ai.embedding.endpoint.containerHint` | Im Container erreichst du einen Dienst auf dieser Maschine unter http://host.docker.internal:11434/v1, außerhalb unter http://127.0.0.1:11434/v1. |
| `settings.ai.embedding.endpoint.submit` | Profil anlegen |
| `settings.ai.embedding.stale.title` | Das Einbettungsprofil hat gewechselt. |
| `settings.ai.embedding.stale.body` | {count, plural, one {# Dokument steht auf dem alten Stand und wird von Suche und Chat ausgeschlossen.} other {# Dokumente stehen auf dem alten Stand und werden von Suche und Chat ausgeschlossen.}} |
| `settings.ai.embedding.stale.action` | Neu einbetten ({count}) |
| `settings.ai.embedding.job.running` | Neu einbetten läuft — {moved, plural, one {# von {total} Dokument} other {# von {total} Dokumenten}} |
| `settings.ai.embedding.job.runningBody` | Umgestellte Dokumente sind sofort durchsuchbar. |
| `settings.ai.embedding.job.done` | Neu einbetten abgeschlossen |
| `settings.ai.embedding.job.doneBody` | {total, plural, one {# von # Dokument ist} other {# von # Dokumenten sind}} auf dem neuen Stand. |
| `settings.ai.embedding.job.stopped` | Neu einbetten gestoppt |
| `settings.ai.embedding.job.stoppedBody` | {moved, plural, one {Stopp bei „{title}". Das umgestellte Dokument bleibt umgestellt; der Rest wartet.} other {Stopp bei „{title}". Die # umgestellten Dokumente bleiben umgestellt; der Rest wartet.}} |
| `settings.ai.embedding.job.restart` | Erneut starten |
| `settings.ai.embedding.errors.activation` | Aktivieren fehlgeschlagen: {error} |
| `settings.ai.embedding.errors.deactivate` | Deaktivieren abgelehnt — an diesem Profil hängen noch {count, plural, one {# eingebettetes Dokument} other {# eingebettete Dokumente}}. |

Use the draft's texts verbatim where a row above matches the draft; the
snapshot note fixes the draft's „Ablichtung" to „Momentaufnahme".

- [ ] **Step 4: Add the settings E2E leg**

In `settings/e2e/conftest.py`, add a third entry to
`app/kernel/testing/assets/test-catalog.json` (`tiny-licensed-test`, repo
`test/tiny-licensed-embedder`, the two tiny files, `license_id: "test-terms"`,
`license_requires_acceptance: true`, dimensions 8) and stage its repo in the
vendor fixture — by extending `app/kernel/testing/catalog.py`, which Task 5
already extracted from this conftest; nothing new is created here.

`test_embedding_profiles_e2e.py`:

1. `test_the_licence_gate_holds_and_a_downloaded_model_activates` — open AI
   rules, go to the section, the licensed card's download is disabled until
   the checkbox; download; wait for „Verifiziert"; „Aktivieren"; the active
   card and the profile row appear; the section reads the stale face (0); no
   page-level save exists.
2. `test_an_endpoint_profile_is_created_probed_and_deleted` — start an
   `embeddings_vendor`, fill the form, probe („Erreicht"), create, test
   (stamp „geprüft vor …"), activate, then delete with the count refusal and
   the fixed confirmation. The vendor sees the probe and test requests.
3. `test_the_phone_face_fits` — the section at 360 × 800: `assert_page_fits`,
   no horizontal overflow, axe clean, the search/labels present (owner
   decision 1: the port folds; this test is the proof).

Every test starts on the catalog stack's fresh install; one stack at a time.

- [ ] **Step 5: Run the gates**

Run: `pnpm vitest run app/capabilities/settings/web/ai-rules`, then
`just test-e2e-file app/capabilities/settings/e2e/test_embedding_profiles_e2e.py`,
then `just check` and `just build`.
Expected: PASS, read output.

- [ ] **Step 6: Commit (after the task review is green)**

```bash
git add app/capabilities/settings/web app/capabilities/settings/e2e \
  app/kernel/testing app/generated web/lib/generated web/lib/api docs/user/INDEX.md \
  docs/user/help-coverage.md
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "feat(settings): configure the embedding model in AI rules"
```

Commit body carries `User-visible: AI rules gain an Einbettung section: download
a catalogue model or add an endpoint, test it, and activate it in one click.`

---

### Task 5: Generations in knowledge — the guard, the job, the state read (backend seam, PR 2b-a)

**Blocked on:** Task 2 and Task 3 (the E2E activates profiles through Task 3's
API; it runs after Task 3). A backend task: the implementer implements, the
reviewer reviews — no Stitch dependency, so PR 2b-a does not wait on the
design round. This task owns the **whole generation
guard** in one seam: repository filter, ingest stamp, search pass, job.

**Files:**
- Create `app/kernel/embeddings/state.py`,
  `app/capabilities/knowledge/e2e/test_embedding_generation_api_e2e.py`
- Modify `app/kernel/retrieval.py:23-88` (`PassageRepository.stored_width`,
  `search`, `EmbeddingMismatchError`'s message),
  `app/capabilities/knowledge/service.py:283-352` (ingest, search,
  reembed), `app/capabilities/knowledge/router.py:66-145`,
  `app/capabilities/knowledge/schemas.py`,
  `app/capabilities/knowledge/jobs.py` (the new handler + `handlers`),
  `app/capabilities/knowledge/repository.py`,
  `app/capabilities/knowledge/e2e/conftest.py` (the module-scoped catalogue
  stack; Task 7 reuses it),
  `app/capabilities/settings/e2e/conftest.py` (its constants now import from
  the helper)
- Create `app/kernel/testing/catalog.py`: the asset constants and the repo
  staging move here out of the shipped PR-2a settings conftest (which then
  imports them), because Task 5 needs the helper before Task 4 runs; Task 4
  extends it with the third entry
- Test `app/capabilities/knowledge/tests/test_knowledge.py` (the guard)

Backend seam only — no web file changes here. The shipped sources page calls
no re-embed endpoint today (no web caller of `POST /api/knowledge/reembed` in
the export), so the 200→202 contract change breaks no live surface; its faces
are Task 7. Nothing user-observable changes in this task, which is why its
commit is a hidden type.

**Interfaces:**
- `app/kernel/embeddings/state.py`: `REEMBED_JOB_KIND = "knowledge-reembed"`;
  `async embedding_state(session, user_id) -> EmbeddingState` with
  `source: Literal["profile","environment","none"]`, `profile_id`,
  `profile_name`, `generation: UUID | None`, `stale_documents`,
  `total_documents`, `job: EmbeddingJob | None` (`id, status, progress, error,
  total_documents` from the last job of the kind).
- `GET /api/knowledge/embedding` → `EmbeddingStateRead` (same fields).
- `DocumentRead` gains `stale: bool`; `DocumentRead.of(row, chunk_count, stale)`.
- `POST /api/knowledge/reembed` → 202 `{job_id}`; 409 when no document is
  stale. `ReembedAccepted` replaces `ReembedResult`.
- Job payload `{profile_id: str | null, total_documents: int}`; lane
  `knowledge-reembed:{user_id}`, subjects `{}` (one job per user); handler
  `reembed_documents`.
- `PassageRepository.stored_width(generation)` and
  `PassageRepository.search(vector, limit, generation)` — the repository
  filters `Document.embedding_profile_id` (`== generation`, `IS NULL` for the
  environment) before any width comparison; `EmbeddingMismatchError` keeps its
  width meaning inside a generation and its message names the re-embed action.
- `KnowledgeService.ingest` stamps `active_generation`; `search` passes the
  generation; `embedding_state` and `enqueue_reembed` are new service methods.

- [ ] **Step 1: Write the failing tests**

`app/capabilities/knowledge/tests/test_knowledge.py`:

```python
async def test_activation_excludes_and_counts_the_environment_corpus(service, env_docs, profile):
    before = await service.embedding_state()
    assert before.source == "environment" and before.stale_documents == 0
    await activate(profile)
    after = await service.embedding_state()
    assert after.source == "profile" and after.stale_documents == len(env_docs)
    assert await service.search("eins zwei drei", limit=5) == []

async def test_ingest_stamps_the_active_generation(service, profile):
    document = await service.ingest("neu", "eins zwei drei")
    assert document.embedding_profile_id == profile.id

async def test_the_job_moves_only_the_other_generation(service, profile, env_docs):
    job = await service.enqueue_reembed()
    await run_job(job)  # the lane's real handler
    state = await service.embedding_state()
    assert state.stale_documents == 0 and job.status == "done"
```

Add `test_two_profiles_of_one_width_do_not_mix` (two profiles of the same
width; activating the second makes the first's documents stale — the guard
compares ids before widths), `test_a_generation_switch_mid_job_fails_naming_both`
(activate another
profile inside the handler's loop via a hook or a second session),
`test_a_failed_job_leaves_moved_documents_moved_and_resumes` (fail one
document, „Erneut starten" enqueues again, the moved ones stay moved, the run
finishes the rest), and `test_search_sees_one_generation_only` with two
same-width profiles.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/knowledge/tests/test_knowledge.py`
Expected: FAIL — no generation in search, no state read, no job.

- [ ] **Step 3: Implement**

`embedding_state` reads the active profile, the environment provider's
presence, the document totals (one grouped query per generation), and the last
job of the kind; it never builds a provider. `ingest` reads
`active_generation`, guards the width against that generation only, and stores
the id. `search` passes the generation. The handler walks the documents whose
generation differs, embeds the stored chunk texts with role `passage`, writes
chunks, `embedding_width` and `embedding_profile_id`, commits per document and
reports `100 * moved / total`; a generation change re-read per document ends it
as `JobFailed` naming both. Enqueue computes the stale count, refuses 0,
`enqueue_once` under the user's lane. Update the mismatch message and
`DocumentRead`'s builders.

- [ ] **Step 4: Add the API-level E2E leg**

Browserless: the leg drives the stack's HTTP API only (the settings catalog
endpoints and the knowledge endpoints), so it runs before any screen exists.

`app/capabilities/knowledge/e2e/conftest.py`: the module-scoped catalogue
stack (key `knowledge-catalog`, `NARRE_ALLOW_FAKE=1` for the env tier, the
test catalogue, the files vendor, the model dir) plus the thin fixtures over
`app/kernel/testing/catalog.py` — the same shape Task 7's browser leg reuses.

`test_embedding_generation_api_e2e.py`:

1. `test_a_switch_marks_counts_and_the_job_moves` — install, upload two
   documents through the API under the fake env, download and activate
   `tiny-embedder-test` through the API: the state read answers
   `source: "profile"`, `stale_documents: 2`, both documents `stale: true`;
   `POST /api/knowledge/reembed` answers 202, the job reaches `done`, the
   state read answers `stale_documents: 0`, the documents `stale: false`.
2. `test_a_second_profile_of_the_same_width_does_not_mix` — activate
   `tiny-sentence-test` (also 8 dimensions) through the API: both documents
   stale again, the state read counts 2, the job moves them.

- [ ] **Step 5: Run the gates**

Run: `just test-file app/capabilities/knowledge/tests/test_knowledge.py`,
`just test-e2e-file
app/capabilities/knowledge/e2e/test_embedding_generation_api_e2e.py`,
`just generate`, `just check`.
Expected: PASS, output read.

- [ ] **Step 6: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings app/kernel/retrieval.py \
  app/capabilities/knowledge app/kernel/testing app/generated \
  web/lib/generated web/lib/api docs/user/INDEX.md docs/user/help-coverage.md
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "refactor(knowledge): the corpus guards one generation and re-embeds as a job"
```

Hidden type, no `User-visible:` line: no shipped surface consumes the state
read or the job yet — PR 2b-a is deliverable precisely because of that, and
the faces that make it visible are Task 7.

---

### Task 7: The sources faces — the browser seam (PR 2b-b)

**Blocked on:** Task 1's approval and Task 5 (its state read, `stale` flag and
job are this task's data). Independent of Task 4. A UI task: the UI Agent
implements, the Reviewer reviews.

**Files:**
- Modify `app/capabilities/knowledge/web/SourcesPage.tsx:313, 359-365,
  442-490`, `app/capabilities/knowledge/web/SourcesPage.test.tsx`,
  `app/capabilities/knowledge/web/i18n/{de,en,fr}.json`
- Create `app/capabilities/knowledge/e2e/test_embedding_generation_e2e.py`
  (the browser leg; it reuses Task 5's `knowledge-catalog` stack)

- [ ] **Step 1: Write the failing web tests**

`SourcesPage.test.tsx`: the mismatch alert renders the new title/body with the
ICU plural (one document singular) and the one „Neu einbetten (n)" button; a
stale row carries the „Auf altem Stand" chip and no per-document button, no
„Aktuell" chip, no embedded-at meta; the running/stopped faces render from the
state key with „Erneut starten"; the not-configured alert links the catalogue;
no „Verwerfen"/„Speichern" exists.

- [ ] **Step 2: Implement the faces and the i18n keys**

`SourcesPage`: replace the mismatch alert's sentence with the new title/body
and the one „Neu einbetten (n)" button; add the not-configured alert with the
catalogue link; render running/stopped/done from the state read (poll the state
key, not a timer); mark stale rows with the „Auf altem Stand" chip and remove
the per-document button/„Aktuell"/embedded-at meta; keep the existing delete
confirmation unchanged — the draft's sentence about embedded documents keeping
their state is not ported, and the profile guard stays in settings. The search
input keeps its existing sr-only label (`knowledge.sources.searchTitle`,
`SourcesPage.tsx:313`) — no new key; the dc finding was about the draft, which
gets its label in Task 1's regeneration. German keys (knowledge capability;
count keys are ICU plurals after rule 5, the `hitCount` pattern):

| Key | German |
| --- | --- |
| `knowledge.sources.embedding.mismatchTitle` | Das Einbettungsprofil hat gewechselt. |
| `knowledge.sources.embedding.mismatchBody` | {count, plural, one {# Dokument steht auf dem alten Stand und wird von Suche und Chat ausgeschlossen.} other {# Dokumente stehen auf dem alten Stand und werden von Suche und Chat ausgeschlossen.}} |
| `knowledge.sources.embedding.reembed` | Neu einbetten ({count}) |
| `knowledge.sources.embedding.notConfiguredTitle` | Es ist kein Einbettungsmodell eingerichtet. |
| `knowledge.sources.embedding.notConfiguredBody` | Suche und Aufnahme warten darauf. |
| `knowledge.sources.embedding.chooseModel` | Modell im Katalog wählen |
| `knowledge.sources.embedding.running` | Neu einbetten läuft — {moved, plural, one {# von {total} Dokument} other {# von {total} Dokumenten}} |
| `knowledge.sources.embedding.runningBody` | Umgestellte Dokumente sind sofort wieder durchsuchbar. |
| `knowledge.sources.embedding.stopped` | {moved, plural, one {Gestoppt bei „{title}" — # Dokument ist umgestellt und bleibt es.} other {Gestoppt bei „{title}" — # Dokumente sind umgestellt und bleiben es.}} |
| `knowledge.sources.embedding.restart` | Erneut starten |
| `knowledge.sources.embedding.stale` | Auf altem Stand |
| `knowledge.sources.embedding.stateUnavailable` | Bei der Abfrage des Einbettungs-Zustands ist etwas schiefgegangen. Die Zeilen bleiben sichtbar. *(2026-12-07, owner decision: outage face added; job-state claim dropped 2026-12-07 — a failed state read does not stop a running job.)* |

The existing `knowledge.sources.deleteBody` already says only that the document
and its chunks are deleted; the draft's sentence about embedded documents
keeping their state is not ported and no delete key changes. The refusal while
a profile embeds documents stays the settings profile's rule (Task 3), not the
sources page's.

- [ ] **Step 3: Add the browser E2E leg**

`test_embedding_generation_e2e.py` (on Task 5's `knowledge-catalog` stack):

1. `test_a_switch_marks_counts_and_reembeds` — install, upload two documents
   through the API under the fake env, download and activate
   `tiny-embedder-test` through the API, open Quellen: the alert names 2 and
   the stale chips show; search returns nothing; click „Neu einbetten (2)",
   wait for done, the chips clear, the search finds a passage again.
2. `test_a_second_profile_of_the_same_width_does_not_mix` — activate
   `tiny-sentence-test` (also 8 dimensions) through the API, open Quellen:
   both documents stale again, search empty, re-embed, search returns.
3. `test_the_phone_face_fits` — Quellen at 360 × 800 with the alert and the
   job face: `assert_page_fits`, axe clean (owner decision 1: the port folds;
   this test is the proof, no new Stitch phone screens).

- [ ] **Step 4: Run the gates**

Run: `pnpm vitest run app/capabilities/knowledge/web`,
`just test-e2e-file app/capabilities/knowledge/e2e/test_embedding_generation_e2e.py`,
`just generate`, `just check`.
Expected: PASS, output read.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/knowledge/web app/capabilities/knowledge/e2e \
  app/generated web/lib/generated web/lib/api docs/user/INDEX.md \
  docs/user/help-coverage.md
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "feat(knowledge): mark and re-embed the stale corpus in the sources list"
```

Commit body carries `User-visible: The sources list marks documents on the old
embedding stand, counts them, and re-embeds them in the background with
progress and a restart.`

---

### Task 6: Artifacts, docs and the amendment's application

**Blocked on:** Task 4 and Task 7 (it documents and gates what they built).

**Files:**
- Modify `docker-compose.release.yml` (the service's `extra_hosts`),
  `deploy/unraid/narrare.xml` (`ExtraParams`), `app/kernel/tests/test_unraid_template.py`,
  `README.md:152-160`, `docs/user/install.md`, `docs/user/troubleshooting.md`,
  `docs/features/INDEX.md:102, :180`, `ROADMAP.md:86`,
  `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md` (apply
  the amendment), and the AI-quality spec's two notes
  (`docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md:141-142`
  names the catalogue; the §10.3 BGE-M3 line at `:537` gains its dated
  amendment row).
- Use `docs/superpowers/reports/embedding-eval/minimums.md` from Task 0.

- [ ] **Step 1: Compose and Unraid**

Add `extra_hosts: ["host.docker.internal:host-gateway"]` to the app service in
`docker-compose.release.yml` and
`--add-host=host.docker.internal:host-gateway` to the template's `ExtraParams`;
extend the existing template test to assert both. The endpoint form's hint
(Task 4) is the UI half.

- [ ] **Step 2: Docs**

README gains the per-entry RAM/disk minimum and the model directory line;
`install.md` and `troubleshooting.md` lose the synchronous re-embed paragraph
and name the profile screen and the job; `INDEX.md`'s Re-embed door row
(`:102`) becomes `live` and names the profile; the settings row (`:180`) gains
the Einbettung section; `ROADMAP.md:86`'s loose door closes; the AI-quality
note at `:141-142` names the catalogue and §10.3's BGE-M3 line (`:537`) gains
its dated amendment row. The wizard row (`INDEX.md:52`) is **not** touched —
the wizard's connection step is PR 3 (spec §5.6), and its "four steps" line
changes there. The commit split follows the user-visible/docs rule:
README.md and `docs/user/` are user-readable documentation — one
`docs(user)` commit with a real `User-visible:` line; INDEX.md, ROADMAP.md
and the two specs are development documentation — one `chore(docs)` commit.

- [ ] **Step 3: Apply the spec amendment**

Edit the spec with the amendment's exact insertions (A1–A6, the build facts,
the corrections). The dated notes stay; no sentence is silently rewritten. The
result must read as one document, not as a patch.

- [ ] **Step 4: Run the gates**

Run: `just test-file app/kernel/tests/test_unraid_template.py`, `just check`,
`just test-docs`.
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add docker-compose.release.yml deploy/unraid/narrare.xml \
  app/kernel/tests/test_unraid_template.py
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "build(deploy): the container reaches a host embedding endpoint"

git add README.md docs/user
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "docs(user): set up the embedding model in the app

User-visible: The README and the user docs name the embedding profiles, the
catalogue's per-entry RAM and disk minimums and the background re-embed."

git add docs/features/INDEX.md ROADMAP.md docs/superpowers/specs
git commit --trailer "Assisted-by: OpenCode (<model>)" \
  -m "chore(docs): the feature and roadmap rows follow the embedding profiles"
```

The first has no `User-visible:` line (deployment plumbing, hidden type
`build`); the second is user documentation, `docs(user)` with the line; the
third is development documentation, `chore(docs)`.

---

### Whole-branch review and the merge gates

- [ ] **Step 1: Whole-branch review, per PR**

The reviewer reads each PR's complete diff against `main` at its cut — PR 2b-a
after Task 5, PR 2b-b after Task 6 — with the spec, this plan, the amendment
and the owner's answers as the criteria. One review per PR, findings by
severity; no finding is deferred — the fix round answers
every `Important` and `Nit`, and the re-review reads only the fix diff and the
findings it answered. PR 2b-a lands only after its own review and gate are
green; PR 2b-b builds on the landed base.

- [ ] **Step 2: The full gate, per PR**

Run at each cut: `just verify all` (one E2E run, no parallel stack). Read
every output. Expected: green. PR 2b-a adds the knowledge API-level leg; the
shipped settings legs stay green on it. PR 2b-b adds the two browser legs.
PR 2b-a runs
`just verify all` before it lands, so the shipped state never carries a
backend the gate has not seen.

- [ ] **Step 3: Evidence and the PRs**

Store `.superpowers/sdd/pr2b/` evidence (tree hashes, diffs, commands, review,
fix round, re-review), delete it before merge, push after each green task
group. Each PR title is a plain sentence (for example "Embedding models
become a setting with generations" for 2b-b, "The embedding kernel: profiles,
licence record, generation guard" for 2b-a), not conventional; the body
references this plan, the amendment and the owner's answers. The owner
merges.

## Self-review

- **Spec coverage:** §5.4 (profile table, snapshot, resolution, API, screen,
  section number, activation, stamp), §5.5 (generation invariant, job, state
  read, faces, matching rule), §5.7 (catalogue order/sizes, licence manifest,
  loading minimums), §6 PR 2b (schema, kernel, settings, knowledge, compose,
  docs, E2E), §7 rows (profile snapshot, generation switch, licence,
  container), D2 (steps 3/5 out), calls 5–7, 10, 13–15, 18–21. PR 3 is
  explicitly out.
- **Placeholder scan:** no `TBD`, no “similar to Task N”, no unnamed test. Every
  task names files, interfaces, the failing tests and its gate.
- **Type consistency:** `Document.embedding_profile_id` is always the
  document's generation; `active_generation` returns the profile id or `None`;
  `stale_documents` is the same predicate in the API, the service and the job;
  `last_checked_at`/`last_check_ok` are written together; `min_ram_mb`/
  `min_disk_mb` are the same numbers in Task 0, the cards and the docs.
- **Review Focus tests:** each of the twelve focus points names at least one
  test or E2E leg; none is an assertion without a proof.
- **Proportion:** seven seams, each with its own E2E or unit proof; the design
  round is separate and owner-gated; the split is decided (owner answer 8) and
  carries the two-PR cut with its deliverability argument.
- **Dependencies:** the execution order `0 → 2 → 3 → 5 → 1 → 4 → 7 → 6` lets
  no task wait on a later one; Task 4 and Task 7 consume only tasks before
  them; each PR's gate is reachable at its own cut.
- **Line numbers:** all from the `2960fb906` export; the plan says to re-read
  them at implementation, and the migration head is checked then, not trusted
  from the spec.
