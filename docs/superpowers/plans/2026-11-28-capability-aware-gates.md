# Capability-Aware Gates and Attach-Safe Chat E2E Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the E2E resolver distinguish known capabilities from capabilities that own a suite, make attached runs serial, add one attach-safe chat E2E proving the image shell retrieves and streams a sourced answer, and correct the worker/coverage/timing documentation drift — delivered as one atomic commit.

**Architecture:** `scripts/affected.py` classifies changed paths into harness, tooling, shared, known-capability, inert and unknown classes; `capability.yaml` decides capability identity and `e2e/` decides whether that capability owes a suite. `just test-e2e` forces `-n 0` only when `NARRE_E2E_ATTACH` is set. The chat E2E either attaches to the running image with one seeded user and no reset/spawn, or spawns a clean stack with one reset and an API setup POST; both paths run the same browser/API/SSE/DB assertions.

**Tech Stack:** Python 3.14, pytest, pytest-asyncio, pytest-playwright, pytest-xdist, httpx, Playwright, FastAPI, SQLAlchemy async, PostgreSQL + pgvector, Alembic, just, GitHub Actions, Docker.

**Spec:** [docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md](docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md) — Change 2, dependent on Change 1's app-versus-tooling definition.

## Spec (approved design inline)

### Identity: known capability versus suite

- A capability is **known** when `app/capabilities/<name>/capability.yaml` exists. The E2E directory no longer defines capability identity.
- A known capability with `app/capabilities/<name>/e2e/` owes that suite. A known capability without `e2e/` owes the `settings` smoke suite so shared startup stays covered; without a smoke suite it fails open.
- `--all`, `--paths all`, `--json --all`, and the nightly's derived matrix name only known capabilities that own a suite.
- An unknown changed path still owes every suite: `app/capabilities/nope/...` and `newdir/...` remain `Resolution(None, ...)`.
- An explicit scope that names no known capability, e.g. `--paths chatt`, is a **usage error**: exit `2`, argparse usage on stderr. This is distinct from an unknown changed path.
- `web/scripts/**` and `web/lib/test/**` are narrow tooling exceptions, checked **before** the shared `web/` surface. Alone they owe nothing; beside `web/components/...`, `web/vite.config.ts`, etc., the shared surface wins and every suite is owed.
- `app/kernel/testing/**` remains shared through `app/kernel/`; no special rule.

### Resolver interfaces

- `known_capabilities() -> set[str]`: names with `capability.yaml`.
- `suite_capabilities(known: set[str] | None = None) -> set[str]`: known names with `e2e/`.
- `resolve(paths, *, known=None, suites=None, release=False) -> Resolution`:
  - `known` is the known capability set;
  - `suites` is its suite-owning subset;
  - when `known` is supplied without `suites`, treat `known` as the suite set to preserve the mapping tests' older contract;
  - the CLI always passes both sets explicitly.
- `TOOLING: tuple[str, ...] = ("web/scripts/", "web/lib/test/")`.

### Attached E2E is serial

- `just test-e2e` sets `workers=0` whenever `NARRE_E2E_ATTACH` is set, regardless of the second argument or the memory heuristic.
- Without `NARRE_E2E_ATTACH`, behavior is: explicit second argument, else the memory-based one/two worker heuristic. There is **no** `NARRE_E2E_WORKERS` environment variable.
- `_e2e.yml` passes `2` as the recipe's second argument and removes the ignored `NARRE_E2E_WORKERS` env entry.

### Chat E2E: exact API contract

**Setup request** — exact JSON, no omitted-field guessing:

```json
{"novel_title": "Das Chat-Buch"}
```

`POST /api/setup` returns `201`; attach mode does not call it. Spawn mode calls it after one `reset(DATABASE)` with `seed_user=False`.

**Upload request** — multipart field `file` only; the filename is the title:

```python
files={"file": (title, passage.encode("utf-8"), "text/plain")}
```

`POST /api/knowledge/documents` returns `201` with exactly the `DocumentRead` fields:

```text
id, title, created_at, byte_size, chunk_count
```

Pin `document["id"]` as the document ID, `document["byte_size"] == len(passage.encode("utf-8"))`, and `document["chunk_count"] == 1` (one paragraph, `chunk_text`'s one chunk).

**Actual tables** — assert only named columns:

- `documents`: `user_id`, `id`, `title`, `embedding_width`, `byte_size`, `created_at`.
- `chunks`: `user_id`, `id`, `document_id`, `position`, `text`, `embedding`, `created_at`.

**Driver response** — exact form:

```json
{"kind": "fake"}
```

**SSE frames** — exact field names from `app/capabilities/chat/router.py`:

- first data frame:
  ```json
  {"sources": [{"chunk_id": "<uuid string>", "document_title": "<title>", "text": "<passage>"}]}
  ```
- content frames:
  ```json
  {"delta": "<text>"}
  ```
- terminal text: `event: done\ndata: {}\n\n`.
- no `event: error`.

**SSE call method** — existing `page.evaluate` browser method with async `fetch`; no new helper and no new payload shape:

```python
wire: dict[str, object] = page.evaluate(
    """async (question) => {
      const response = await fetch("/api/chat/ask", {
        method: "POST",
        headers: {"content-type": "application/json", "accept": "text/event-stream"},
        body: JSON.stringify({question}),
      });
      return {
        status: response.status,
        contentType: response.headers.get("content-type") ?? "",
        body: await response.text(),
      };
    }""",
    question,
)
```

The body is exactly `ChatRequest`: `{"question": question}`; `limit` keeps its schema default. The call runs on the shell's origin, so attach uses the image's one origin and spawn uses Vite's `/api` proxy.

### Audit timing: the immediate SELECT is safe

The audit write is synchronous with the stream's terminal frame, not a later background write:

- `audited_stream` (`app/kernel/llm/audit.py:171-196`) commits its `llm_calls` row in its `finally` after the provider's terminal `Done`.
- `_events` (`app/capabilities/chat/router.py:99-117`) only yields `DONE_FRAME` after the `async for event in events` loop has ended, i.e. after `audited_stream` has resumed past its final `yield`, committed, and closed.
- The browser's `await response.text()` returns only after `DONE_FRAME` is on the wire.

Therefore the single immediate `SELECT ... FROM llm_calls WHERE task_key = 'chat.ask' ORDER BY created_at DESC LIMIT 1` after the SSE call is guaranteed to see the row. No polling is needed; add a short comment in the test naming this order.

### Persistence boundary

Persistence means the existing `llm_calls` audit row with `response_text`, plus the existing `documents`/`chunks` rows. No new chat/message table, route or product function is added.

### Chat E2E mode contract

- `DATABASE = testsupport.test_database()`; in attach mode this resolves to the image's own database.
- Module fixture `stack`: `acquire_stack("chat", database=DATABASE, seed_user=ATTACH)`.
- Attach: `seed_user=True`; no reset, no API/Vite spawn, no `stop_api`/`start_api`.
- Spawn: `seed_user=False`; one `reset(DATABASE)`; `POST /api/setup` with the exact JSON above.
- One test, `test_the_image_shell_retrieves_and_streams_a_sourced_answer`, marked `pytest.mark.e2e` and `pytest.mark.timeout(120)`.
- No removed `/chat` UI flow, no `Frage`/`Fragen` locators, no source chips.
- Hashed-asset proof is attach-only: served HTML contains `/assets/` and not `/main.tsx`. Spawn uses Vite; every other assertion is identical.
- `assert_accessible(page)` at the end, consistent with the existing E2E suites.

### Container startup

`container-e2e` keeps `just test-e2e chat`. The image's `docker run` adds only keys that exist in the current code:

- `NARRE_LLM_PROVIDER=fake` — `app/kernel/llm/resolution.py:203`
- `NARRE_EMBEDDING_PROVIDER=fake` — `app/kernel/embeddings/__init__.py:35`

Existing keys stay: `NARRE_UPDATE_CHECK_URL=off`, `NARRE_SECRET_KEY`, `NARRE_DB_*`; `NARRE_KEYRING=off` is baked into the Dockerfile. The startup log line `providers llm=fake embedding=fake` is captured as evidence.

### Coverage and documentation

- Keep `_test.yml` behavior untouched and keep `ci.yml`'s `with: coverage: true` on every PR; Sonar needs the artifact. Correct only the comments that claim PRs run the plain suite.
- Correct stale suite counts/timings in `scripts/affected.py` and `docs/architecture/github.md`: the tree carries seven suites (`chat`, `knowledge`, `planning`, `prompts`, `settings`, `setup`, `writing`). The old PR #594 timing ranking predates the rebuild and must not read as a current table.
- Correct `TESTING.md`: chat's E2E is the built-shell/SSE/retrieval leg, not a chat screen; all capability suites are back; attached runs are serial; worker selection is the second argument or memory heuristic, never an env variable.
- Correct `_e2e.yml`: the matrix passes `2` explicitly and does not set `NARRE_E2E_WORKERS`.

### Delivery, review and evidence

- Work starts in an isolated worktree from merged `narrare/main`, never in the dirty main checkout.
- Change 2 is **one commit** with hidden type `ci(gates)`, no `User-visible:` line, and the `Assisted-by` trailer.
- Spec and plan are committed in that same commit.
- First review is a full review of Tree A.
- One consolidated fix round, covering tests only, then Tree B.
- Exactly one scoped re-review of `Diff A→B` against Tree A's reviewed hash.
- Reviewer is read-only and returns text; the coordinator saves it.
- No commit before the scoped re-review is green.
- Evidence lives under `.superpowers/sdd/2026-11-28-capability-aware-gates/` and is never committed.

### Non-goals

No new product route, API endpoint, schema, migration, chat screen, message table, fake provider, or worker environment variable.

## Global Constraints

- All implementation commands run from `/home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates`.
- Never build or stage from `/home/kiesow/projects/narrare`; its dirty kernel edits are out of scope.
- The implementation creates the spec and plan documents as its first execution step.
- Exactly one commit: hidden `ci(gates)`, all Change 2 files, spec and plan included.
- Do not stage `app/kernel/db/migrate.py` or `app/kernel/db/tests/test_migrations.py`.
- No new route, endpoint, schema, migration, table, env variable, or user-visible surface.
- One E2E test only; no removed chat UI.
- Attach mode must not reset, spawn, stop, or start the API/Vite.
- Unknown changed paths stay fail-open; explicit unknown scopes exit 2.
- Preserve the non-attach worker behavior exactly: second argument, else memory heuristic.
- No `--no-verify`, no force push, no agent author/committer.
- Every agent commit ends with `Assisted-by: OpenCode (<actual executor model>)`; this native run uses `opencode-go/hungerg-free`.
- Evidence stays under `.superpowers/sdd/2026-11-28-capability-aware-gates/` and is not committed.
- Reviewer never edits, stages, commits, or pushes; the coordinator saves the review text.
- No commit before the scoped re-review is green.
- Every `tee` pipeline starts with `set -o pipefail`; Docker cleanup is guaranteed by an `EXIT` trap.
- After review, execute only the test files/nodes that cover accepted findings; never run both suites automatically.

## Review Focus

1. **Known capability without a suite** — a notes path owes the `settings` smoke suite, never a nonexistent suite path; an unknown capability directory still owes every suite. Pinned in Task 1.
2. **Explicit unknown scope** — `--paths chatt` must exit 2 and must not silently expand to all suites. Pinned in Task 1.
3. **Tooling versus shared web** — `web/scripts/**` and `web/lib/test/**` must owe nothing alone, but must not shield a shared `web/**` path beside them. Pinned in Task 1.
4. **Attach safety and worker drift** — attach must not spawn/reset/restart and must use `-n 0`; normal runs must use the second argument or memory heuristic, with no `NARRE_E2E_WORKERS`. Pinned in Task 2 and Task 5.
5. **Real SSE and persistence** — the test must prove `text/event-stream`, at least two delta frames, a source chunk ID that exists, and the `llm_calls` audit row; a one-frame or mocked stream must fail. Pinned in Task 3.

---

## Task 0: Create the isolated Change 2 worktree

**Files:** none.

- [ ] **Step 1: Fetch the merged base and create the worktree**

From the main checkout:

```bash
git -C /home/kiesow/projects/narrare fetch narrare main
git -C /home/kiesow/projects/narrare worktree add \
  /home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates \
  -b ci/capability-aware-gates \
  narrare/main
```

- [ ] **Step 2: Confirm the worktree is the isolated base**

```bash
cd /home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates
git rev-parse --show-toplevel
git branch --show-current
git log --oneline -5 narrare/main
git status --porcelain=v1
```

Expected: toplevel is `/home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates`; branch is `ci/capability-aware-gates`; base log contains Change 1's merge; status is empty.

- [ ] **Step 3: Install the worktree's toolchain and services**

```bash
uv sync
pnpm install --frozen-lockfile
uv run playwright install chromium
just dev-services
```

Expected: each command exits `0`; the browser is already cached or installs; Postgres is available at the test port.

- [ ] **Step 4: Re-confirm a clean worktree**

```bash
git status --porcelain=v1
```

Expected: empty. If anything from the main checkout appears, stop.

---

## Task 1: Create the spec/plan documents and teach the resolver known capabilities, suites, tooling and usage errors

**Files:**
- Create: `docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md`
- Create: `docs/superpowers/plans/2026-11-28-capability-aware-gates.md`
- Modify: `scripts/affected.py`
- Test: `app/kernel/tests/test_affected.py`

**Interfaces:**
- `known_capabilities() -> set[str]`
- `suite_capabilities(known: set[str] | None = None) -> set[str]`
- `resolve(paths, *, known=None, suites=None, release=False) -> Resolution`
- `TOOLING: tuple[str, ...] = ("web/scripts/", "web/lib/test/")`

- [ ] **Step 1: Create the design document**

Write `docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md` with the approved design from the “Spec (approved design inline)” section: identity by `capability.yaml`, suite by `e2e/`, tooling exceptions, explicit-scope usage error, attach serialization, chat E2E attach/spawn contract, exact API/SSE contract, audit timing, persistence boundary, coverage/docs drift, evidence and review process, and non-goals.

- [ ] **Step 2: Create the implementation plan document**

Write `docs/superpowers/plans/2026-11-28-capability-aware-gates.md` with this plan verbatim, including the header, spec, constraints, review focus and tasks. Do not create either document during plan mode.

- [ ] **Step 3: Verify the documents exist and are non-empty**

```bash
test -s docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md
test -s docs/superpowers/plans/2026-11-28-capability-aware-gates.md
git status --short docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md docs/superpowers/plans/2026-11-28-capability-aware-gates.md
```

Expected: both `test` commands succeed; both files show as untracked.

- [ ] **Step 4: Update the resolver test fixture**

In `app/kernel/tests/test_affected.py`:
- write `capability.yaml` for `chat`, `settings`, `writing`;
- add `notes/capability.yaml` and `notes/tests/`, with no `e2e/`;
- keep `notes` out of `FIXTURE_CAPABILITIES` (that tuple is the suite set);
- update `_make_repo` to write `capability.yaml` for its three capability dirs;
- **delete** the old exact-six real-checkout test. Task 3 adds the explicit seven-suite test; until then, no test may assert a suite count.

- [ ] **Step 5: Write the failing resolver tests**

Add or update:
- `test_a_known_capability_without_e2e_owes_the_smoke_suite`
  - `resolve(["app/capabilities/notes/x.py"]).capabilities == ["settings"]`
  - reason contains `known capability without an e2e suite: smoke suite only`
- `test_a_suite_less_capability_without_a_smoke_suite_fails_open`
  - a known suite-less capability with no `settings` suite resolves to `None`
- `test_a_known_capability_without_an_e2e_suite_is_not_expanded_by_all`
  - `run(["--all", "--json"])` equals `sorted(suite_capabilities())`; never includes `notes`
- `test_web_tooling_paths_owe_nothing`
  - `web/scripts/generate-notices.mjs`, `web/scripts/generate-notices.test.ts`, `web/lib/test/setup.ts`, `web/lib/test/catalogs.ts` -> `[]`
- `test_web_tooling_beside_a_shared_web_path_owes_every_suite`
  - `["web/scripts/generate-notices.mjs", "web/vite.config.ts"]` -> `None`
- `test_an_explicit_unknown_scope_is_a_usage_error`
  - `run_status(["--paths", "chatt"])` returns `2`
  - stdout empty; stderr contains `not a known capability`
- `test_paths_a_known_capability_without_a_suite_prints_the_smoke_suite`
  - `run(["--paths", "notes"])` prints `app/capabilities/settings/e2e/`
  - stderr contains `known capability without an e2e suite: smoke suite only`
- `test_a_known_capability_without_a_suite_keeps_its_sibling_suite`
  - `resolve(["app/capabilities/notes/x", "app/capabilities/writing/y"]).capabilities == ["settings", "writing"]`
- Update `test_json_all_expands_to_every_capability` to use `suite_capabilities()`.
- Remove the `unknown-scope-fail-open` case from the interim parametrization; keep `--all --json`.
- Add a suite-less interim test: `_make_suiteless_repo` with `app/capabilities/notes/capability.yaml` touched still returns `[]` and the interim reason.
- Keep `test_an_unknown_path_owes_every_suite` and `test_an_unknown_capability_dir_owes_every_suite` unchanged as fail-open pins.

- [ ] **Step 6: Run the failing tests**

```bash
just test-file app/kernel/tests/test_affected.py
```

Expected: FAIL on the new known-capability/tooling/scope tests against the current resolver.

- [ ] **Step 7: Implement the resolver**

In `scripts/affected.py`:
- add `CAPABILITY_MARKER = "capability.yaml"` and a shared `_capabilities_root()`;
- change `known_capabilities()` to check `capability.yaml`;
- add `suite_capabilities(known=None)` checking `e2e/`;
- add `TOOLING` and check it after `HARNESS`, before `SHARED`;
- in `resolve`, unknown capability names still fail open; known/suite-less names add the `settings` smoke suite, or fail open when no smoke suite exists;
- harness smoke uses `SMOKE in suite_names`;
- in `main`, compute `known` and `suites`; validate explicit scope against `known` before the interim branch; use `suites` for `--all`, `--paths all`, and fallback expansion;
- explicit unknown scope: `parser.error(f"scope {scope!r} is not a known capability")`.

- [ ] **Step 8: Run the resolver tests again**

```bash
just test-file app/kernel/tests/test_affected.py
```

Expected: PASS; no test asserts a suite count yet.

- [ ] **Step 9: Do not commit yet**

The single commit happens only after Task 6's scoped re-review.

---

## Task 2: Make attached runs serial and correct the worker drift

**Files:**
- Modify: `justfile`
- Modify: `.github/workflows/_e2e.yml`
- Modify: `TESTING.md` (worker bullet only)

**Interfaces:**
- `just test-e2e scope workers`
  - `NARRE_E2E_ATTACH` non-empty -> `workers=0`;
  - otherwise explicit second argument, else memory heuristic.
- `_e2e.yml` calls `just test-e2e "$CAPABILITY" 2`.

- [ ] **Step 1: Correct the justfile comment and add the attach branch**

In `justfile`:
- replace “Workers: the second argument, else NARRE_E2E_WORKERS, else two…” with “Workers: the second argument, else two when the machine has 6 GB…”;
- after the empty `paths` check, add:
  - if `NARRE_E2E_ATTACH` is non-empty, set `workers=0` and print one line naming the attach URL and `-n 0`;
  - otherwise keep the existing `if [ -z "${workers}" ]` memory block unchanged.

- [ ] **Step 2: Correct `_e2e.yml`**

Remove `NARRE_E2E_WORKERS: "2"` from the E2E step env. Change the run line to:

```yaml
run: just test-e2e "$CAPABILITY" 2
```

Update the nearby comment: the matrix names two workers as the recipe's second argument; the recipe has no worker env.

- [ ] **Step 3: Correct the TESTING worker bullet**

In `TESTING.md`, replace the `NARRE_E2E_WORKERS` claim with: two workers when the machine has 6 GB available, one below that; the second argument overrides; an attached run always uses `-n 0`.

- [ ] **Step 4: Verify the drift is gone**

```bash
set -o pipefail
rg -n "NARRE_E2E_WORKERS" justfile TESTING.md .github/workflows/_e2e.yml
rg -n "workers=0|just test-e2e \"\$CAPABILITY\" 2|second argument" justfile .github/workflows/_e2e.yml TESTING.md
git diff --check
```

Expected: the first `rg` returns no matches; the second finds the new statements; `git diff --check` is silent.

- [ ] **Step 5: Do not commit yet**

---

## Task 3: Add the attach-safe chat E2E and the explicit seven-suite discovery

**Files:**
- Create: `app/capabilities/chat/e2e/__init__.py`
- Create: `app/capabilities/chat/e2e/conftest.py`
- Create: `app/capabilities/chat/e2e/test_chat_e2e.py`
- Modify: `app/kernel/tests/test_affected.py` (explicit seven-suite test)

**Interfaces:**
- `DATABASE = testsupport.test_database()`
- Module fixture `stack() -> Iterator[Stack]`
- Module fixture `installed(stack: Stack) -> Stack`
- `test_the_image_shell_retrieves_and_streams_a_sourced_answer(page, installed, stack)`
- Imports confirmed from the tree:
  - `from app.kernel.db import testsupport`
  - `from app.kernel.testing.db_rows import reset, rows`
  - `from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack, acquire_stack`
  - `from app.kernel.db.migrate import head_revision`
  - `from app.kernel.embeddings.fake import WIDTH as FAKE_EMBEDDING_WIDTH`
  - `from app.kernel.testing.a11y import assert_accessible`

- [ ] **Step 1: Create the package marker**

Create `app/capabilities/chat/e2e/__init__.py` as an empty file.

- [ ] **Step 2: Create the conftest**

Create `app/capabilities/chat/e2e/conftest.py` with:
- a module docstring explaining attach versus spawn;
- exact setup JSON: `SETUP_ANSWERS: dict[str, str] = {"novel_title": "Das Chat-Buch"}`;
- `DATABASE = testsupport.test_database()`;
- `stack()` returning `acquire_stack("chat", database=DATABASE, seed_user=ATTACH)`;
- `installed()`:
  - under `ATTACH`, return the stack immediately;
  - otherwise `reset(DATABASE)`, `POST /api/setup` with `json=SETUP_ANSWERS` through `httpx.Client(base_url=API_URL, timeout=30.0)`, assert `status_code == 201`, `raise_for_status()`, return the stack.

- [ ] **Step 3: Create the single test**

Set:

```python
pytestmark = [pytest.mark.e2e, pytest.mark.timeout(120)]
```

Implement `test_the_image_shell_retrieves_and_streams_a_sourced_answer`:

- [ ] Collect `pageerror`:

```python
errors: list[str] = []
page.on("pageerror", lambda error: errors.append(str(error)))
```

- [ ] `page.goto(WEB_URL)`; assert `#root` and `main#main` visible; assert `errors == []`.
- [ ] Under `ATTACH`, assert `stack.api is None and stack.web is None`.
- [ ] Under `ATTACH`, fetch `/` and assert the HTML contains `/assets/` and not `/main.tsx`.
- [ ] Fetch `/openapi.json`; assert status `200` and JSON content type.
- [ ] Assert `SELECT version_num FROM alembic_version` equals `[(head_revision(),)]`.
- [ ] Assert `GET /api/settings/driver` returns exactly `{"kind": "fake"}`.
- [ ] Upload a unique passage:
  - `token = uuid4().hex[:8]`;
  - `title = f"Quelle-{token}.md"`;
  - `passage = f"Der Leuchtturmwärter zählte {token} Boote im Hafen."`;
  - `POST /api/knowledge/documents` with `files={"file": (title, passage.encode("utf-8"), "text/plain")}`;
  - assert status `201`.
- [ ] Pin the upload response fields:

```python
assert set(document) == {"id", "title", "created_at", "byte_size", "chunk_count"}
assert document["title"] == title
assert document["byte_size"] == len(passage.encode("utf-8"))
assert document["chunk_count"] == 1
document_id = str(document["id"])
```

- [ ] Assert the actual `documents` columns selected explicitly:

```python
assert rows(
    DATABASE,
    "SELECT title, embedding_width, byte_size FROM documents WHERE id = :id",
    {"id": document_id},
) == [(title, FAKE_EMBEDDING_WIDTH, len(passage.encode("utf-8")))]
```

- [ ] Read the chunk and assert the actual `chunks` columns:

```python
chunk_id = rows(
    DATABASE,
    "SELECT id::text FROM chunks WHERE document_id = :id",
    {"id": document_id},
)[0][0]
assert rows(
    DATABASE,
    "SELECT document_id::text, position, text FROM chunks WHERE id = :id",
    {"id": chunk_id},
) == [(document_id, 0, passage)]
```

- [ ] Ask through the built shell with the exact `page.evaluate` method in the Spec section:
  - question: `f"Wo zählte der Leuchtturmwärter die {token} Boote?"`;
  - assert `wire["status"] == 200`;
  - assert `wire["contentType"].startswith("text/event-stream")`.
- [ ] Parse `data: ` frames with `json.loads`; assert exactly:

```python
frames = [
    json.loads(line[len("data: ") :])
    for line in body.splitlines()
    if line.startswith("data: ")
]
sources = frames[0]["sources"]
assert {"chunk_id": chunk_id, "document_title": title, "text": passage} in sources
answer_text = sources[0]["text"]
deltas = [frame["delta"] for frame in frames if "delta" in frame]
assert len(deltas) >= 2
assert "".join(deltas) == answer_text
assert "event: done\ndata: {}\n\n" in body
assert "event: error" not in body
```

- [ ] Assert persistence. The audit commit is synchronous with the terminal frame (see Spec): `audited_stream` commits before `_events` yields `DONE_FRAME`, and `response.text()` returns only after that frame. No polling is needed:

```python
# audited_stream commits before _events yields DONE_FRAME; the body is complete here.
status, response_text = rows(
    DATABASE,
    "SELECT status, response_text FROM llm_calls "
    "WHERE task_key = 'chat.ask' ORDER BY created_at DESC LIMIT 1",
)[0]
assert status == "ok"
assert response_text == answer_text
```

- [ ] Assert `errors == []` again.
- [ ] End with `assert_accessible(page)`.

- [ ] **Step 4: Make chat the explicit seventh suite**

Add to `app/kernel/tests/test_affected.py`:

```python
def test_the_real_checkout_discovers_all_seven_suites(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    expected = {
        "chat",
        "knowledge",
        "planning",
        "prompts",
        "settings",
        "setup",
        "writing",
    }
    # More suite-less capabilities may legitimately exist; only the suite set
    # is exact. The synthetic notes test pins the known-without-suite branch.
    assert expected <= known_capabilities()
    assert suite_capabilities() == expected
```

- [ ] **Step 5: Run the resolver test**

```bash
just test-file app/kernel/tests/test_affected.py
```

Expected: PASS; chat is the seventh suite; additional known-only capabilities do not fail the test.

- [ ] **Step 6: Run the chat E2E in spawn mode**

```bash
just test-e2e-file app/capabilities/chat/e2e/test_chat_e2e.py
```

Expected: `1 passed`; the fixture starts a clean test DB, resets once, installs through `/api/setup`, and runs Vite.

- [ ] **Step 7: Run the normal `test-e2e` path**

```bash
just test-e2e chat
```

Expected: `1 passed`; normal worker line (`1` or `2`), not the attach line.

- [ ] **Step 8: Do not commit yet**

---

## Task 4: Correct the comments and documentation drift

**Files:**
- Modify: `scripts/affected.py` (docstrings/comments only)
- Modify: `.github/workflows/_test.yml` (comments only)
- Modify: `docs/architecture/github.md`
- Modify: `TESTING.md` (chat description and interim text)

- [ ] **Step 1: Correct `scripts/affected.py` comments**

- Update the module docstring: identity by `capability.yaml`, known capability without suite owes the settings smoke, tooling exceptions, explicit unknown scope exit 2.
- Replace the W0-specific interim wording with “a checkout that holds no capability e2e suite.”
- Replace the `SMOKE` comment's stale “six suites / 1m33s / chat 1m58s / prompts 13m12s” text with: settings was the fastest in the pre-rebuild PR #594 measurement; the tree now carries seven suites; the old per-suite times are history, not a current table.

- [ ] **Step 2: Correct `_test.yml` comments**

- Replace the comment that says a PR keeps `just test`.
- State: CI's caller passes `coverage: true` on every event because Sonar imports the artifact; the reusable default remains the plain suite for callers that do not scan.

- [ ] **Step 3: Correct `docs/architecture/github.md`**

- HARNESS row: name the seven current suites; remove the stale timing table and say the PR #594 measurement predates the rebuild.
- SHARED row: keep `web/` but state the `web/scripts/` and `web/lib/test/` exceptions point to the new `TOOLING` row.
- Add `TOOLING` row: those two prefixes owe nothing, checked before `SHARED`.
- Capability row: path under `app/capabilities/<name>/` owes that suite only when `<name>` has `capability.yaml` and `e2e/`; a known capability without `e2e/` owes the `settings` smoke suite; an unknown marker owes every suite.
- Add one sentence: explicit unknown `--paths` scope exits 2; unknown changed paths still fail open.

- [ ] **Step 4: Correct `TESTING.md`**

- “What is tested where”: change chat from a generic user flow to its actual leg — built shell, upload, retrieval and SSE answer through the real API/Postgres.
- Replace the W0 interim paragraph: all capability suites are back, chat included; chat's suite is not a chat screen; the zero-suite interim remains only for a checkout with none.
- Update the E2E fixture paragraph: each capability conftest owns its database; chat can attach to a running image through `NARRE_E2E_ATTACH`.
- The worker bullet was already corrected in Task 2; leave it consistent with the second argument/memory heuristic and attach `-n 0`.

- [ ] **Step 5: Verify no stale strings remain**

```bash
set -o pipefail
rg -n "chat 1m58|1m33|six suites|A PR keeps .just test|setup's is the first one back|NARRE_E2E_WORKERS" \
  scripts/affected.py docs/architecture/github.md .github/workflows/_test.yml \
  .github/workflows/_e2e.yml justfile TESTING.md
rg -n "seven suites|chat, knowledge, planning, prompts, settings, setup, writing|NARRE_E2E_ATTACH" \
  scripts/affected.py docs/architecture/github.md TESTING.md
git diff --check
```

Expected: the first `rg` returns no matches; the second finds the new statements; `git diff --check` is silent.

- [ ] **Step 6: Do not commit yet**

---

## Task 5: Pre-review verification and Tree A evidence

**Files:** none; evidence under `.superpowers/sdd/2026-11-28-capability-aware-gates/`.

- [ ] **Step 1: Create the evidence directory and record the clean worktree**

```bash
set -o pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
mkdir -p "$EVID/logs" "$EVID/reviews"
git status --porcelain=v1 | tee "$EVID/status-before.txt"
```

Expected: only Task 1–4 files appear; the main checkout's kernel edits are absent.

- [ ] **Step 2: Run the full local gate**

```bash
set -o pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
just verify all 2>&1 | tee "$EVID/logs/verify-all.log"
```

Expected: exit `0`; check, backend tests, frontend tests, production build, and all seven E2E suites pass.

- [ ] **Step 3: Build and run the image from this worktree only, with guaranteed cleanup**

```bash
set -euo pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
test "$(git rev-parse --show-toplevel)" = "/home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates"

cleanup() {
  docker logs change2-app > "$EVID/logs/docker-app-final.log" 2>&1 || true
  docker rm -f change2-app change2-pg >/dev/null 2>&1 || true
  docker network rm change2-e2e >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker network rm change2-e2e >/dev/null 2>&1 || true
docker build -t narrare:candidate . 2>&1 | tee "$EVID/logs/docker-build.log"
docker network create change2-e2e
docker run -d --name change2-pg --network change2-e2e -p 5439:5432 \
  -e POSTGRES_USER=narrare -e POSTGRES_PASSWORD=narrare -e POSTGRES_DB=narrare \
  pgvector/pgvector@sha256:7d0a41464797aeb9862dfdc0bbf1526b82cfd324cdd8036df19e3545f4a9ccb8
for _ in $(seq 1 60); do
  docker exec change2-pg pg_isready -U narrare -d narrare && break
  sleep 1
done

key=$(docker run --rm --entrypoint .venv/bin/python narrare:candidate \
  -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
docker run -d --name change2-app --network change2-e2e -p 8080:8000 \
  -e NARRE_DB_HOST=change2-pg -e NARRE_DB_NAME=narrare -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD=narrare -e NARRE_SECRET_KEY="$key" \
  -e NARRE_UPDATE_CHECK_URL=off \
  -e NARRE_LLM_PROVIDER=fake \
  -e NARRE_EMBEDDING_PROVIDER=fake \
  narrare:candidate
for _ in $(seq 1 90); do
  curl -sf -o /dev/null http://127.0.0.1:8080/ && break
  sleep 1
done
docker logs change2-app 2>&1 | tee "$EVID/logs/provider.log"

NARRE_E2E_ATTACH=http://127.0.0.1:8080 \
NARRE_DATABASE_URL=postgresql+asyncpg://narrare:narrare@127.0.0.1:5439/narrare \
just test-e2e chat 2>&1 | tee "$EVID/logs/attach-chat.log"
```

Expected:

- build runs from `/home/kiesow/.local/share/opencode/worktree/3e7abe4e892d779ef964e6da88d52f8213976240/capability-aware-gates`;
- `provider.log` contains `providers llm=fake embedding=fake`;
- `attach-chat.log` says the run is attached and uses `-n 0`;
- `1 passed`;
- no xdist worker error;
- the `EXIT` trap removes both containers and the network even on failure.

- [ ] **Step 4: Check the workflow surface**

```bash
set -o pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
docker run --rm -v "$PWD:/repo:ro" -w /repo \
  rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 \
  -color 2>&1 | tee "$EVID/logs/actionlint.log"
uv run python - <<'PY' 2>&1 | tee "$EVID/logs/yaml.log"
from pathlib import Path
import yaml
for path in sorted(Path(".github").rglob("*.yml")):
    yaml.safe_load(path.read_text(encoding="utf-8"))
print("yaml ok")
PY
```

Expected: actionlint clean; `yaml ok`.

If zizmor 1.32.0 is available locally, run it with the workflow's offline baseline and save `logs/zizmor.log`; otherwise record that CI's `workflow-lint` job is the authoritative zizmor gate and do not claim a local zizmor pass.

- [ ] **Step 5: Compute Tree A from Change 2 files only**

```bash
set -o pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
SCOPED=(
  docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md
  docs/superpowers/plans/2026-11-28-capability-aware-gates.md
  scripts/affected.py
  app/kernel/tests/test_affected.py
  justfile
  .github/workflows/_e2e.yml
  .github/workflows/_test.yml
  docs/architecture/github.md
  TESTING.md
  app/capabilities/chat/e2e/__init__.py
  app/capabilities/chat/e2e/conftest.py
  app/capabilities/chat/e2e/test_chat_e2e.py
  .github/workflows/ci.yml
)
tmp_index=$(mktemp)
GIT_INDEX_FILE="$tmp_index" git read-tree HEAD
GIT_INDEX_FILE="$tmp_index" git add -- "${SCOPED[@]}"
GIT_INDEX_FILE="$tmp_index" git write-tree | tee "$EVID/tree-a.txt"
rm -f "$tmp_index"

git diff --name-only HEAD "$(cat "$EVID/tree-a.txt")" | sort > "$EVID/changed-a.txt"
printf '%s\n' "${SCOPED[@]}" | sort > "$EVID/scoped.txt"
diff -u "$EVID/scoped.txt" "$EVID/changed-a.txt"
```

Expected: Tree A hash written; `diff` is empty, proving Tree A's changes are exclusively the Change 2 files.

- [ ] **Step 6: Do not commit yet**

---

## Task 6: Full review, one consolidated fix round, one scoped re-review, then the single commit

**Files:** accepted review fixes only, within the Change 2 scope.

**Interfaces:**
- Tree A: `tree-a.txt`.
- Tree B: final reviewed tree after the single fix round.
- Diff A→B: `git diff <tree-a> <tree-b>`.

- [ ] **Step 1: Dispatch the full review of Tree A**

Provide the reviewer:
- Tree A hash;
- the scoped patch;
- the spec and plan paths;
- the Global Constraints and Review Focus;
- the evidence directory.

The reviewer is read-only, cannot edit/stage/commit/push, and returns review text. The coordinator saves it as:

```bash
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
# coordinator writes the returned review text to:
$EVID/reviews/first-review.md
```

- [ ] **Step 2: Consolidate accepted findings into exactly one fix round**

If the first review has findings:
- accept or reject each finding once;
- implement **one** consolidated fix round;
- do not split into multiple review/fix cycles;
- keep the fix inside the Change 2 scope.

- [ ] **Step 3: Run only the covering tests for accepted findings**

The commands are examples, not a checklist. Run only the file or node that covers an accepted finding:
- resolver finding -> `just test-file app/kernel/tests/test_affected.py`
- chat E2E finding -> `just test-e2e-file app/capabilities/chat/e2e/test_chat_e2e.py`
- docs/comment-only finding -> `git diff --check` and the relevant stale-string `rg`
- a narrower accepted finding -> the exact `-k` node or file, e.g. `just test-file app/kernel/tests/test_affected.py -k "known_capability"`

Do not run both suites after every review, and do not repeat `just verify all`.

- [ ] **Step 4: Compute Tree B, re-defining the scoped array in this task**

```bash
set -o pipefail
EVID=.superpowers/sdd/2026-11-28-capability-aware-gates
SCOPED=(
  docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md
  docs/superpowers/plans/2026-11-28-capability-aware-gates.md
  scripts/affected.py
  app/kernel/tests/test_affected.py
  justfile
  .github/workflows/_e2e.yml
  .github/workflows/_test.yml
  docs/architecture/github.md
  TESTING.md
  app/capabilities/chat/e2e/__init__.py
  app/capabilities/chat/e2e/conftest.py
  app/capabilities/chat/e2e/test_chat_e2e.py
  .github/workflows/ci.yml
)
tmp_index=$(mktemp)
GIT_INDEX_FILE="$tmp_index" git read-tree HEAD
GIT_INDEX_FILE="$tmp_index" git add -- "${SCOPED[@]}"
GIT_INDEX_FILE="$tmp_index" git write-tree | tee "$EVID/tree-b.txt"
rm -f "$tmp_index"

git diff --name-only HEAD "$(cat "$EVID/tree-b.txt")" | sort > "$EVID/changed-b.txt"
printf '%s\n' "${SCOPED[@]}" | sort > "$EVID/scoped.txt"
diff -u "$EVID/scoped.txt" "$EVID/changed-b.txt"
git diff "$(cat "$EVID/tree-a.txt")" "$(cat "$EVID/tree-b.txt")" > "$EVID/diff-a-to-b.patch"
```

Expected: Tree B changes are exclusively the Change 2 files; `diff-a-to-b.patch` is empty if no fixes were needed.

- [ ] **Step 5: Run exactly one scoped re-review**

Provide:
- Tree A reviewed hash;
- Tree B hash;
- `diff-a-to-b.patch`;
- the original findings verbatim;
- the covering-test outputs.

The reviewer remains read-only and returns text. The coordinator saves it as:

```bash
$EVID/reviews/scoped-re-review.md
```

- [ ] **Step 6: Stop if the scoped re-review is not green**

No commit. Report the unresolved finding and ask for a ruling. Do not start another review cycle without an explicit decision.

- [ ] **Step 7: Stage and create the single commit**

Stage exactly:

```bash
git add \
  docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md \
  docs/superpowers/plans/2026-11-28-capability-aware-gates.md \
  scripts/affected.py \
  app/kernel/tests/test_affected.py \
  justfile \
  .github/workflows/_e2e.yml \
  .github/workflows/_test.yml \
  docs/architecture/github.md \
  TESTING.md \
  app/capabilities/chat/e2e/__init__.py \
  app/capabilities/chat/e2e/conftest.py \
  app/capabilities/chat/e2e/test_chat_e2e.py \
  .github/workflows/ci.yml

git commit \
  -m "ci(gates): resolve known capability suites and stream a sourced chat answer" \
  -m "The resolver recognizes a capability by capability.yaml, so a known capability without an e2e suite owes the settings smoke. web/scripts and web/lib/test are tooling exceptions before the shared web surface, explicit unknown scopes are usage errors, unknown changed paths still fail open, and attached E2E runs use -n 0 while normal runs keep the second-argument or memory behavior. The chat suite attaches to the running image with no reset or spawn, or spawns a clean stack and installs through /api/setup; it proves the built shell, the seven-suite discovery, the fake providers, the sourced SSE answer, and the persisted llm_calls/documents/chunks rows. The spec and plan travel in the same commit." \
  --trailer "Assisted-by: OpenCode (opencode-go/hungerg-free)"
```

- [ ] **Step 8: Verify the commit is exactly Tree B**

```bash
test "$(git rev-parse HEAD^{tree})" = "$(cat "$EVID/tree-b.txt")"
git show --stat --oneline HEAD
git status --porcelain=v1
```

Expected: tree equality passes; one commit contains every Change 2 file including spec and plan; status is empty (evidence is ignored).

- [ ] **Step 9: Push and open the PR**

Branch: `ci/capability-aware-gates`. Remote: `narrare`.

```bash
git push narrare ci/capability-aware-gates
```

Write `/tmp/opencode/change2-pr-body.md` with:

```markdown
Design: docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md
Plan: docs/superpowers/plans/2026-11-28-capability-aware-gates.md

Known capabilities are recognized by capability.yaml; only those with an e2e/
suite owe a browser suite. Explicit unknown scopes are usage errors, unknown
changed paths still fail open, and web/scripts + web/lib/test are tooling
exceptions before the shared web surface. Attached E2E runs are serial (-n 0);
normal runs keep the second-argument or memory worker behavior, with no worker
env variable. The chat E2E attaches to the image without reset/spawn, or spawns
a clean stack and installs through /api/setup, then proves the built shell, the
seven-suite discovery, the fake LLM and embedding providers, the sourced SSE
answer, and the persisted llm_calls/documents/chunks rows.

Evidence: .superpowers/sdd/2026-11-28-capability-aware-gates/
```

Open the PR with a plain, non-conventional title:

```bash
gh pr create \
  --repo jmerifjKriwe/narrare \
  --base main \
  --head ci/capability-aware-gates \
  --title "Capability-aware E2E gates and an attach-safe chat suite" \
  --body-file /tmp/opencode/change2-pr-body.md
```

- [ ] **Step 10: Do not merge**

Leave the PR for the owner. No force push.

---

## Evidence bundle contents

`.superpowers/sdd/2026-11-28-capability-aware-gates/` (git-ignored) contains:

- `tree-a.txt` — pre-review candidate tree;
- `tree-b.txt` — final reviewed tree;
- `diff-a-to-b.patch` — the consolidated fix diff;
- `changed-a.txt`, `changed-b.txt`, `scoped.txt` — exclusivity proofs;
- `status-before.txt` — clean worktree status before the gate;
- `logs/verify-all.log` — first full-gate attempt, 19 Vite connection-refused failures; retained with the investigation, not counted as green;
- `logs/verify-all-rerun.log` — green full gate: 1930 backend + 4 subtests, 1758 frontend, build, 149 E2E;
- `logs/knowledge-serial.log` — failed serial reproduction of the Vite outage;
- `logs/knowledge-strace.log` — instrumented Knowledge suite, 43/43 green; the signal trace showed normal teardown only;
- `logs/docker-build.log`;
- `logs/provider.log` — `providers llm=fake embedding=fake`;
- `logs/attach-chat.log` — attach line with `-n 0` and `1 passed`;
- `logs/attach-repeat-second.log` — reproduced pre-fix second-run failure with an existing source;
- `logs/attach-repeat-fixed-first.log`, `logs/attach-repeat-fixed-second.log` — both idempotent attach runs green;
- `logs/docker-app-final.log` — trap-captured app log;
- `logs/actionlint-final.log`;
- `logs/yaml-final.log`;
- `logs/zizmor.log`, when available;
- `reviews/first-review.md`;
- `reviews/scoped-re-review.md`.

Nothing under `.superpowers/sdd/2026-11-28-capability-aware-gates/` is staged or committed.

## Blocking questions

None. Nothing important left.
