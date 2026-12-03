# PR 1 — The fake providers serve only under the development switch (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No shipped configuration of Narrare produces fake output: the LLM and embedding fakes serve only when `NARRE_ALLOW_FAKE=1` is set, an installation without any AI configuration starts and says so on every AI surface, and the shipped artifacts, CI and scripts stop assuming the fake.

**Architecture:** One kernel function reads the switch; the LLM cascade and the embedding catalog return nothing instead of a fake without it; two new wire codes (`llm-not-configured`, `embedding-not-configured`) travel through the existing coded-error and SSE paths to the five AI surfaces, which show the text and a link to AI rules. Settings reads gain the `unconfigured` state. Shipped artifacts lose the fake defaults; tests, E2E, CI and demo scripts set the switch explicitly.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, pytest, pytest-asyncio; Vite + React + TanStack Router + Query, vitest, Playwright; GitHub Actions; Docker Compose, Unraid XML template.

**Spec:** `~/.opencode/plan/2026-12-02-real-ai-without-fakes-design.md` — sections 5.1, 5.2 (PR 1 parts), 5.3, 5.8, 5.9, D1, and the calls 1, 3, 4, 11, 12. The build session moves the spec and this plan into `docs/superpowers/`.

## Global Constraints

- Line numbers are those of the working tree read on 2026-12-02 (`main` at `573802303` plus 27 commits of drift); the batching PR shifts `.env.example`, `docker-compose.release.yml` and `docs/user/install.md` — **PR 1 opens only after the batching PR, #1180, has merged**, and keeps its `NARRE_EMBEDDING_BATCH_SIZE` passthrough in compose and the Unraid template.
- The switch: `NARRE_ALLOW_FAKE`, on only when its value `.strip()` equals `"1"`; read in exactly one function, `fakes_allowed()`. It is never set by compose, the Unraid template or the active lines of `.env.example`.
- New wire codes, exactly: `llm-not-configured`, `embedding-not-configured` (status 409 on JSON routes; an SSE error event on the streaming routes). New i18n keys, exactly: `errors.llmNotConfigured`, `errors.embeddingNotConfigured`, `settings.ai.diag.unconfiguredTitle`, `settings.ai.diag.unconfiguredBody`, `settings.ai.task.notConfigured` — in `de`, `en` and `fr`, sorted; "A missing key is a build error" (rule 5).
- `DriverRead.kind` becomes `Literal["fake", "configured", "unconfigured"]` and gains `fakeAllowed: bool`. `TaskEffectiveRead.kind` gains the value `"none"`.
- Lane A (AGENTS.md): one implementer and one reviewer per task, one whole-branch review at the end, a new E2E leg per touched capability. **Nothing is committed before the task's review is green.** `--no-verify` and force push are forbidden.
- Commits: Conventional commits; a commit made through an agent ends with the trailer `Assisted-by: OpenCode (<model>)`, added with `git commit --trailer`; author and committer stay the human. Types that reach the release notes (`feat`, `fix`, `perf`, `docs`) carry a real `User-visible:` line; everything a user cannot observe uses `chore`, `refactor`, `test`, `ci`, `build` or `style`.
- `from_profile` is not rebuilt: S8 (architecture review's plan) edits its openai-chat and anthropic branches (`resolution.py:258-279`); this plan edits only the fake branch (`:280-285`).
- Rule 3: resolution reads only, on the caller's session. Rule 4: no new table. Governance budget: the switch is an environment variable; no recipe, hook, check script or mandatory document is added. D1's rule change carries its `NEEDS-APPROVAL` paragraph (Task 6).
- Commands: `just check` · `just test-file <path>` · `just test-e2e-file <path>` · `just verify` · `just verify all` · `just generate` after `app/kernel/errors.py` changes · web units with `pnpm vitest run <path>` (not `just test-file`), `CI=true` in the shared checkout.
- The honest-state E2E legs run on a **bare stack** — started with `env={"NARRE_ALLOW_FAKE": "", "NARRE_EMBEDDING_PROVIDER": ""}` so the inherited suite environment is overridden and no provider remains. A `bare_stack` fixture mirrors the scope of the capability's existing stack fixture, so never two stacks are alive at once (the 9-GB machine dies with two).

## Review Focus

1. `NARRE_ALLOW_FAKE` set to any value other than `1` (`true`, `0`, `yes`, `1 ` after a strip) must leave the fakes refused — a user who types "true" into an Unraid field gets a named refusal, not a silent fake. Pinned in Task 1, Step 1 (`test_only_the_exact_switch_value_admits_the_fake`).
2. A job that passed the enqueue check and loses its provider before it runs ends as a failed, named job that names the missing model — never as a crashed runner or a job that hangs in the lane. Pinned in Task 2, Step 1 (`test_a_runner_without_a_provider_fails_the_job_by_name`).
3. A streaming route (continuation, chat) without a provider opens the stream and ends it with exactly one error event carrying the code — the client shows the notice instead of waiting forever. Pinned in Task 2, Step 1 (`test_a_continuation_without_a_provider_ends_the_stream_with_the_code`) and Task 3, Step 1 (`the wire code maps to the notice and the setup path`).
4. A user who writes `fake` into a passthrough variable of the shipped compose or the Unraid template, without the switch, gets a start that refuses by name and names the switch — not a container that restarts silently. Pinned in Task 1, Step 1 (`test_a_fake_without_the_switch_refuses_at_start_by_name`) and Task 5, Step 1 (`test_the_shipped_artifacts_never_set_the_switch`).
5. `GET /api/settings/driver` on an instance whose tasks read raises `KeyUnavailableError` still answers 502 and the diagnose card shows no card — the new face must not claim "unconfigured" over a lost key. Pinned in Task 4, Step 1 (`a lost key shows no card, unconfigured or otherwise`).

---

### Task 1: Kernel — the switch, and nothing instead of the fake

**Files:**
- Modify: `app/kernel/configuration.py:114-129`
- Modify: `app/kernel/llm/resolution.py:165-237` (`resolve_provider`, `environment_provider`) and `:280-285` (the fake branch of `from_profile`)
- Modify: `app/kernel/embeddings/__init__.py:38-57`
- Modify: `app/conftest.py:34-38`
- Test: `app/kernel/tests/test_llm_resolution.py:243-287`, `app/kernel/tests/test_configuration.py:24-87`, `app/kernel/tests/test_embeddings.py` (or the file that holds the catalog tests)

**Interfaces:**
- Consumes: nothing new.
- Produces: `fakes_allowed() -> bool` (`app/kernel/configuration.py`); `environment_provider() -> ResolvedProvider | None`; `resolve_provider(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider | None`; `get_embedding_provider() -> EmbeddingProvider | None`. `None` means: no tier serves, nothing is fake.

- [ ] **Step 1: Write the failing tests**

`app/kernel/tests/test_configuration.py`:

```python
@pytest.mark.parametrize("value", ["", "true", "0", "yes", " 1 "])
def test_only_the_exact_switch_value_admits_the_fake(monkeypatch, value):
    monkeypatch.setenv("NARRE_ALLOW_FAKE", value)
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "fake")
    if value.strip() == "1":
        assert environment_provider().kind == "fake"
    else:
        with pytest.raises(RuntimeError, match="NARRE_ALLOW_FAKE"):
            environment_provider()

def test_a_fresh_configuration_starts_without_providers(monkeypatch, caplog):
    for name in ("NARRE_LLM_PROVIDER", "NARRE_EMBEDDING_PROVIDER", "NARRE_ALLOW_FAKE"):
        monkeypatch.delenv(name, raising=False)
    validate_configuration()
    assert "llm=none" in caplog.text and "embedding=none" in caplog.text

def test_a_fake_without_the_switch_refuses_at_start_by_name(monkeypatch):
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "fake")
    with pytest.raises(RuntimeError, match="NARRE_LLM_PROVIDER.*NARRE_ALLOW_FAKE"):
        validate_configuration()

def test_a_fake_embedding_without_the_switch_refuses_at_start_by_name(monkeypatch):
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_PROVIDER.*NARRE_ALLOW_FAKE"):
        validate_configuration()
```

Keep `test_a_half_configured_real_provider_fails_fast`, `test_a_half_configured_real_embedding_provider_fails_fast`, `test_an_unknown_provider_fails_fast` and `test_the_active_providers_are_logged` (the last with `NARRE_ALLOW_FAKE=1` set; its assertion `llm=fake` / `embedding=fake` stays). Replace `test_a_fresh_configuration_refuses_a_silent_embedding_fake` with `test_a_fresh_configuration_starts_without_providers`.

`app/kernel/tests/test_llm_resolution.py` — replace `test_without_models_and_environment_the_fake_serves` and `test_an_empty_environment_name_answers_with_the_fake`:

```python
@pytest.mark.parametrize("name", [None, ""])
async def test_without_models_and_environment_nothing_serves(session, user, monkeypatch, name):
    if name is None:
        monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("NARRE_LLM_PROVIDER", name)
    assert await resolve_provider(session, user.id, "writing.continuation") is None
    assert environment_provider() is None

async def test_a_stored_fake_row_serves_only_under_the_switch(session, user, monkeypatch):
    provider = await create_provider(session, user.id, kind="fake")  # the suite's existing helper
    profile = await create_profile(session, user.id, provider_id=provider.id, is_default=True)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    assert await resolve_provider(session, user.id, "writing.continuation") is None
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    resolved = await resolve_provider(session, user.id, "writing.continuation")
    assert isinstance(resolved.provider, FakeProvider) and resolved.kind == "fake"

def test_the_switch_restores_the_fake_floor(monkeypatch):
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    resolved = environment_provider()
    assert isinstance(resolved.provider, FakeProvider) and (resolved.kind, resolved.model) == ("fake", "fake")
```

Use the suite's existing row-creating helpers and fixtures by their real names; the test names and assertions are what is pinned.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_configuration.py` and `just test-file app/kernel/tests/test_llm_resolution.py`
Expected: FAIL — `fakes_allowed` does not exist, `environment_provider()` returns the fake instead of `None`, the stored fake row serves without the switch.

- [ ] **Step 3: Implement**

In `app/kernel/configuration.py`: `def fakes_allowed() -> bool: return environ.get("NARRE_ALLOW_FAKE", "").strip() == "1"`. In `validate_configuration()`: `text = environment_provider()` and `embeddings = get_embedding_provider()` may be `None`; log `none` for a missing boundary, run `configuration_problems()` only on a present one.

In `app/kernel/llm/resolution.py`: `environment_provider()` returns `None` when the name is unset or empty; raises `RuntimeError` naming `NARRE_LLM_PROVIDER` and `NARRE_ALLOW_FAKE` when the name is `fake` and `not fakes_allowed()`; keeps the unknown-name refusal. `from_profile`'s fake branch (`:280-285`) stays as it is; in `resolve_provider`, when `from_profile` would answer with a fake and `not fakes_allowed()`, fall through to `environment_provider()` — implement by checking `provider.kind == "fake" and not fakes_allowed()` before the `from_profile` call at `:190`.

In `app/kernel/embeddings/__init__.py`: `get_embedding_provider()` returns `None` on an unset or blank name; raises `RuntimeError` naming `NARRE_EMBEDDING_PROVIDER` and `NARRE_ALLOW_FAKE` for `fake` without the switch; the unknown-name message stays.

In `app/conftest.py`, beside line 38: `os.environ["NARRE_ALLOW_FAKE"] = "1"` with a comment that the suites choose both fakes here, for the whole process and the E2E stacks, and that a stack without the switch is the honest-state leg (Task 2).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_configuration.py`, `just test-file app/kernel/tests/test_llm_resolution.py`, `just test-file app/kernel/tests/test_fake_provider.py`, `just test-file app/kernel/tests/test_llm_profiles.py`
Expected: PASS. Then `just test` — expected: every suite green, because the call sites still receive a provider wherever the switch is set; failures that show a call site receiving `None` on an unset environment belong to Task 2.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/configuration.py app/kernel/llm/resolution.py app/kernel/embeddings/__init__.py app/conftest.py app/kernel/tests/
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "fix(kernel): serve no fake without the development switch

User-visible: Without a configured model, AI tasks no longer answer with canned text; they report that no model is configured."
```

---

### Task 2: Every AI surface names the missing model

**Files:**
- Modify: `app/kernel/errors.py:13-45`
- Modify: `app/kernel/llm/resolution.py` (add `require_provider`), `app/kernel/embeddings/__init__.py` (add `require_embedding_provider`)
- Modify: `app/capabilities/writing/router.py:738-746`, `app/capabilities/chat/router.py:30-57, 148-160`, `app/capabilities/chat/interviews.py:840-843` and its router's error mapping, `app/capabilities/prompts/service.py:410`, `app/capabilities/prompts/router.py:296-315`, `app/capabilities/knowledge/router.py:47-57, 92-97, 127-131, 144, 259`, `app/capabilities/knowledge/jobs.py:361, 493`
- Test: `app/capabilities/writing/tests/test_continuation.py`, `app/capabilities/chat/tests/test_chat.py`, `app/capabilities/chat/tests/test_interviews.py`, `app/capabilities/prompts/tests/test_prompts_preview_live.py`, `app/capabilities/knowledge/tests/` (the router and jobs tests)

**Interfaces:**
- Consumes: Task 1's `resolve_provider -> ResolvedProvider | None`, `get_embedding_provider -> EmbeddingProvider | None`.
- Produces: `ErrorCode.LLM_NOT_CONFIGURED = "llm-not-configured"`, `ErrorCode.EMBEDDING_NOT_CONFIGURED = "embedding-not-configured"`; `class NotConfiguredError(Exception)` with `code: ErrorCode` in `app/kernel/errors.py`; `async def require_provider(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider` raising `NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)` in `app/kernel/llm/resolution.py`; `def require_embedding_provider(provider: EmbeddingProvider | None) -> EmbeddingProvider` raising `NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED)` in `app/kernel/embeddings/__init__.py`.

- [ ] **Step 1: Write the failing tests**

`app/capabilities/writing/tests/test_continuation.py`:

```python
async def test_a_continuation_without_a_provider_ends_the_stream_with_the_code(client, scene, monkeypatch):
    monkeypatch.setattr("app.kernel.llm.resolution.resolve_provider", _resolving(None))
    response = await client.post(f"/api/writing/scenes/{scene.id}/continuation", json={"instruction": "weiter"})
    assert response.status_code == 200
    events = sse_events(response)
    assert [e["code"] for e in events if e["type"] == "error"] == ["llm-not-configured"]
```

Use the suite's existing SSE helper and resolver-stub helpers (`_resolving` is the name the transcript shows in `test_continuation.py:330-1462`); the stub now yields `None`.

`app/capabilities/knowledge/tests/test_jobs.py` (or the file that holds the runner tests):

```python
async def test_a_runner_without_a_provider_fails_the_job_by_name(session, job, monkeypatch):
    monkeypatch.setattr("app.kernel.llm.resolution.require_provider", _raising(NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)))
    await run_extraction(session, job)
    assert job.status == "failed" and "llm-not-configured" in job.error
```

`app/capabilities/knowledge/tests/test_router.py`:

```python
async def test_enqueueing_an_extraction_without_a_provider_answers_409_and_creates_no_job(client, novel, monkeypatch):
    monkeypatch.setattr("app.kernel.llm.resolution.resolve_provider", _resolving(None))
    response = await client.post(f"/api/knowledge/extraction/{novel.id}")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "llm-not-configured"
    assert await count_jobs(novel.id) == 0
```

The same shape for `/api/knowledge/consistency/{novel_id}` (409 `llm-not-configured`), for `POST /api/knowledge/documents`, `POST /api/knowledge/search` and `POST /api/knowledge/reembed` with `get_embedding_provider` stubbed to `None` (409 `embedding-not-configured`; the detail is the existing `coded()` payload), for `POST /api/chat/ask` (an SSE error event with `llm-not-configured`), for the interview's turn route (409 `llm-not-configured`, not `provider-unavailable`), and for the prompts live test (409 `llm-not-configured`).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/writing/tests/test_continuation.py -k without_a_provider` (and the same for the other files)
Expected: FAIL — the routes answer `provider-unavailable` or raise on `None`.

- [ ] **Step 3: Implement**

`app/kernel/errors.py`: the two enum members and `NotConfiguredError`. Run `just generate`.

The JSON routes: replace `resolve_provider(...)` with `await require_provider(...)` and `get_embedding_provider()` results with `require_embedding_provider(...)`; in each router that already maps coded errors, add `except NotConfiguredError as error: raise HTTPException(status_code=409, detail=coded(error.code)) from None`. The two streaming routes (`writing/router.py:739`, `chat/router.py:153`) keep calling `resolve_provider` and, on `None`, return `FinalizingStreamingResponse(error_events(ErrorCode.LLM_NOT_CONFIGURED), media_type="text/event-stream", headers=SSE_HEADERS)`. `chat/interviews.py:840-843`: catch `NotConfiguredError` before the generic `except Exception` and re-raise it, so the router maps it; the runners (`jobs.py:361, 493`) call `require_provider`, and the job system's existing failure path records the message.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/capabilities/writing/tests/test_continuation.py`, `just test-file app/capabilities/chat/tests/test_chat.py`, `just test-file app/capabilities/chat/tests/test_interviews.py`, `just test-file app/capabilities/prompts/tests/test_prompts_preview_live.py`, `just test-file app/capabilities/knowledge/tests`
Expected: PASS. Then `just check` and `just generate` — expected: `web/lib/generated/errorCodes.ts` lists the two codes; `just check-generated` clean.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/errors.py app/kernel/llm/resolution.py app/kernel/embeddings/__init__.py app/capabilities/ web/lib/generated/
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(api): name the missing model on every AI route

User-visible: Every AI action on an instance without a model answers that no language model or embedding model is configured, instead of failing generically."
```

---

### Task 3: The five surfaces show the notice and the way to AI rules

**Files:**
- Modify: `web/lib/api/errors.ts:91-123`, `i18n/{de,en,fr}.json:16-38`
- Modify: `app/capabilities/knowledge/web/interview/useInterview.ts:197-205`, `app/capabilities/knowledge/web/interview/EntityInterview.tsx:294-300, 355-359`, `app/capabilities/knowledge/web/KnowledgeDock.tsx:433-443`, `app/capabilities/knowledge/web/SourcesPage.tsx:80-86, 338-346`, `app/capabilities/writing/web/PromptBar.tsx:147-151` and the continuation hook that feeds its alert
- Create: `app/capabilities/writing/e2e/test_unconfigured_e2e.py`, `app/capabilities/knowledge/e2e/test_unconfigured_e2e.py`; Modify: both capabilities' `e2e/conftest.py` (the `bare_stack` fixture)
- Test: `web/lib/api/errors.test.ts` (or the file that tests `CODE_KEY`), the surfaces' `*.test.tsx`, the two new E2E files

**Interfaces:**
- Consumes: Task 2's codes.
- Produces: `CODE_KEY` entries `"llm-not-configured": "errors.llmNotConfigured"` and `"embedding-not-configured": "errors.embeddingNotConfigured"`; `export function aiSetupPath(code: ErrorCode): string | null` returning `"/settings/ai-regeln"` for the two codes and `null` otherwise (`web/lib/api/errors.ts`); the `bare_stack` fixture in the writing and knowledge E2E conftests.

- [ ] **Step 1: Write the failing tests**

`web/lib/api/errors.test.ts`:

```ts
it("the wire code maps to the notice and the setup path", () => {
  expect(CODE_KEY["llm-not-configured"]).toBe("errors.llmNotConfigured");
  expect(CODE_KEY["embedding-not-configured"]).toBe("errors.embeddingNotConfigured");
  expect(aiSetupPath("llm-not-configured")).toBe("/settings/ai-regeln");
  expect(aiSetupPath("embedding-not-configured")).toBe("/settings/ai-regeln");
  expect(aiSetupPath("provider-unavailable")).toBeNull();
});
```

One test per surface, in each surface's test file, each asserting the text and the link:

```ts
it("a refused enqueue for a missing model shows the notice and the way to the AI rules", async () => {
  /* enqueue error code llm-not-configured → text errors.llmNotConfigured, an <a href="/settings/ai-regeln"> */
});
it("a search without an embedding model shows the notice and the way to the AI rules", async () => {
  /* search error code embedding-not-configured → text errors.embeddingNotConfigured, the link; an upload refusal with that code classifies as notConfigured */
});
it("a turn refused for a missing model keeps its code and shows the notice", async () => {
  /* wire code llm-not-configured → isTurnFailure passes it through; the alert shows the notice and the link */
});
it("a continuation refused for a missing model shows the notice and the way to the AI rules", async () => {
  /* the stream ends with the error event llm-not-configured → the prompt bar's alert shows the notice and the link */
});
```

E2E — `app/capabilities/writing/e2e/test_unconfigured_e2e.py`:

```python
def test_a_continuation_on_a_bare_instance_shows_the_notice(bare_stack, page, scene):
    page.goto(f"/writing/{scene.novel_id}")
    page.get_by_role("button", name=CONTINUE_LABEL).click()
    expect(page.get_by_role("alert")).to_contain_text(LLM_NOT_CONFIGURED_TEXT)
    expect(page.get_by_role("alert").get_by_role("link")).to_have_attribute("href", "/settings/ai-regeln")
```

`app/capabilities/knowledge/e2e/test_unconfigured_e2e.py`:

```python
def test_an_upload_and_an_extraction_on_a_bare_instance_show_the_notice(bare_stack, page, novel):
    page.goto(f"/knowledge/{novel.id}/sources")
    upload(page, "notiz.txt")
    expect(page.get_by_role("alert")).to_contain_text(EMBEDDING_NOT_CONFIGURED_TEXT)
    expect(page.get_by_role("alert").get_by_role("link")).to_have_attribute("href", "/settings/ai-regeln")
    enqueue_extraction(page, novel)
    expect(page.get_by_test_id("knowledge-dock").get_by_role("alert")).to_contain_text(LLM_NOT_CONFIGURED_TEXT)
```

The text constants come from the `de` catalog the E2E contexts use (`de-DE`, per the suites' existing constants); use the suite's existing helpers for the upload and the enqueue.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pnpm vitest run web/lib/api/errors.test.ts` (then the surface files)
Expected: FAIL — the codes are unknown to `CODE_KEY` (a type error) and no link renders.

- [ ] **Step 3: Implement**

`errors.ts`: the two `CODE_KEY` entries and `aiSetupPath`. The three catalogs: `errors.llmNotConfigured` and `errors.embeddingNotConfigured` — one sentence each that names what is missing and says the way is Settings → AI rules (the link sits next to it). `useInterview.ts`: `isTurnFailure` passes the two codes through unchanged. Each alert renders the message and, when `aiSetupPath(code)` is non-null, a `Link` with that path and the anchor text `errors.aiSetup` (new key `errors.aiSetup`, three catalogs: "Open AI rules" / "KI-Regeln öffnen" / "Ouvrir les règles IA"). `SourcesPage.classifyUpload`: `if (codeOf(error) === "embedding-not-configured") return "notConfigured";` with its own copy.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pnpm vitest run web/lib/api/errors.test.ts app/capabilities/knowledge/web app/capabilities/writing/web`, `just build`, then the two legs: `just test-e2e-file app/capabilities/writing/e2e/test_unconfigured_e2e.py` and `just test-e2e-file app/capabilities/knowledge/e2e/test_unconfigured_e2e.py`
Expected: PASS; the build proves the three catalogs carry the same keys; the legs prove the user-reachable path on a bare instance.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add web/lib/api/errors.ts i18n/ app/capabilities/knowledge/web app/capabilities/writing/web app/capabilities/knowledge/e2e app/capabilities/writing/e2e
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(web): say when no model is configured and link to AI rules

User-visible: When no model is configured, the continuation, the knowledge dock, the interview and the source search say so and link to the AI rules instead of showing a generic failure."
```

---

### Task 4: Settings — the unconfigured state and the refused fake

**Files:**
- Modify: `app/capabilities/settings/schemas.py:257-278, 450-490`, `app/capabilities/settings/models_service.py:497-555`, `app/capabilities/settings/router.py:474-489`
- Modify: `app/capabilities/settings/web/ai-rules/diagnoseSection.tsx:26-71`, `app/capabilities/settings/web/ai-rules/tasksSection.tsx:240, 462-494`, `app/capabilities/settings/web/i18n/{de,en,fr}.json`
- Modify: `app/capabilities/chat/e2e/test_chat_e2e.py:55`, `app/capabilities/settings/e2e/test_settings_e2e.py:395-403`
- Create: `app/capabilities/settings/e2e/test_unconfigured_e2e.py`; Modify: `app/capabilities/settings/e2e/conftest.py` (the `bare_stack` fixture)
- Test: `app/capabilities/settings/tests/test_driver.py`, `test_tasks.py`, `test_providers.py`, `app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx`, the new E2E file

**Interfaces:**
- Consumes: Task 1's `fakes_allowed()`, Task 2's `NotConfiguredError` is not used here.
- Produces: `GET /api/settings/driver` → `{"kind": "fake" | "configured" | "unconfigured", "fakeAllowed": bool}`; `TaskEffectiveRead.kind` may be `"none"`; `ProviderCreate.kind == "fake"` without the switch → 422 with a message naming `NARRE_ALLOW_FAKE`.

- [ ] **Step 1: Write the failing tests**

`app/capabilities/settings/tests/test_driver.py`:

```python
async def test_the_unconfigured_instance_answers_unconfigured(service, monkeypatch):
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    assert await service.driver() == "unconfigured"
    assert {(row.task_key, row.kind) for row in await service.tasks() if row.assignable} == {
        (key, "none") for key in KNOWN_TASK_KEYS if key not in AUDIT_ONLY_TASK_KEYS
    }

async def test_the_driver_read_names_whether_fakes_are_allowed(client, monkeypatch):
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    assert client.get("/api/settings/driver").json() == {"kind": "unconfigured", "fakeAllowed": False}
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    assert client.get("/api/settings/driver").json()["fakeAllowed"] is True
```

`app/capabilities/settings/tests/test_providers.py`:

```python
async def test_a_fake_provider_is_refused_without_the_switch(client, monkeypatch):
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    response = await client.post("/api/settings/providers", json={"name": "Lokal", "kind": "fake"})
    assert response.status_code == 422 and "NARRE_ALLOW_FAKE" in response.text

async def test_the_preset_list_offers_no_fake_without_the_switch(client, monkeypatch):
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    presets = (await client.get("/api/settings/presets")).json()
    assert not [preset for preset in presets if preset["kind"] == "fake"]
```

The second test pins a fact: the provider form takes its kind from a preset (`providersSection.tsx:173-177, 239-245`) and never types one; if the preset list carries a `fake` entry today, the endpoint omits it without the switch — the test decides which of the two the implementer finds.

Keep `test_a_fake_provider_needs_no_endpoint_and_discovery_is_refused` and `test_a_fake_provider_still_answers_fake` with the switch set. `app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx`:

```ts
it("unconfigured: the card says so and links to the providers; a task without a model reads not configured", async () => { /* driver {kind: "unconfigured", fakeAllowed: false}; expect the card title settings.ai.diag.unconfiguredTitle, an href "#sektion-provider", and the chip settings.ai.task.notConfigured on an unassigned task */ });
it("a lost key shows no card, unconfigured or otherwise", async () => { /* driver read answers 502; expect no [data-testid="driver-card"] */ });
```

E2E — `app/capabilities/settings/e2e/test_unconfigured_e2e.py` (with a `bare_stack` fixture in the settings E2E conftest, same scope as its stack fixture):

```python
def test_the_ai_rules_say_the_instance_is_unconfigured(bare_stack, page):
    assert read_driver() == {"kind": "unconfigured", "fakeAllowed": False}
    goto_ai_rules(page)
    expect(page.get_by_test_id("driver-card")).to_have_attribute("data-driver-kind", "unconfigured")
    expect(page.get_by_test_id("driver-card")).to_contain_text(UNCONFIGURED_TITLE)
    expect(page.get_by_test_id("driver-card").get_by_role("link")).to_have_attribute("href", "#sektion-provider")

def test_a_fake_provider_is_refused_on_a_bare_instance(bare_stack):
    with _client() as client:
        response = client.post("/api/settings/providers", json={"name": "Lokal", "kind": "fake"})
    assert response.status_code == 422
```

In `test_settings_e2e.py:399` and `test_chat_e2e.py:55` the fake assertion becomes `read_driver() == {"kind": "fake", "fakeAllowed": True}`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_driver.py`, `pnpm vitest run app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx`
Expected: FAIL — the driver answers `fake`, `fakeAllowed` is missing, the fake is accepted.

- [ ] **Step 3: Implement**

`schemas.py`: `DriverRead.kind: Literal["fake", "configured", "unconfigured"]`, `fakeAllowed: bool`; `ProviderCreate._kind_is_in_the_vocabulary` raises `ValueError(f"provider kind 'fake' is a development tool; set NARRE_ALLOW_FAKE=1 to use it")` when `value == "fake" and not fakes_allowed()`; `TaskEffectiveRead`'s docstring names `"none"`. `models_service.tasks()`: on `None`, append `TaskEffective(task_key=…, profile_id=None, profile_name=None, kind="none", assignable=True, output_profile=None, resolved_output_tokens=None)`. `models_service.driver()`: `"unconfigured" if kinds <= {"none"} else "fake" if kinds <= {"fake", "none"} else "configured"`. `router.get_driver`: `DriverRead(kind=kind, fakeAllowed=fakes_allowed())`.

Web: `diagnoseSection.tsx` renders the unconfigured face (`settings.ai.diag.unconfiguredTitle`, `…Body`, a link to `#sektion-provider`) when `driver.data.kind === "unconfigured"`; `tasksSection.tsx` shows the `settings.ai.task.notConfigured` chip and `—` for the effective number when `task.kind === "none"`. Five keys in each of the three settings catalogs, sorted.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/capabilities/settings/tests`, `pnpm vitest run app/capabilities/settings/web`, `just build`, `just test-e2e-file app/capabilities/settings/e2e/test_unconfigured_e2e.py app/capabilities/settings/e2e/test_settings_e2e.py app/capabilities/chat/e2e/test_chat_e2e.py`
Expected: PASS, including the new leg on a bare stack.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/settings/ app/capabilities/chat/e2e/test_chat_e2e.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(settings): show an unconfigured instance and refuse a fake without the switch

User-visible: The AI rules say when no model is configured and link to the provider form; a task without a model reads not configured instead of offline."
```

---

### Task 5: Shipped artifacts, CI and scripts stop assuming the fake

**Files:**
- Modify: `.env.example:41-68`, `docker-compose.release.yml:32, 42`, `deploy/unraid/narrare.xml:61-62, 77-79`, `justfile:4-6`
- Modify: `.github/workflows/publish.yml:214-215`, `.github/workflows/release-gates.yml:194-195`, `.github/actions/container-smoke/action.yml:40-47`
- Modify: `scripts/demo_video_cli.py:343-344`, `scripts/screenshots.py:1201-1202`, `scripts/embedding_eval/__main__.py` (docstring at `:443-448`)
- Test: `app/kernel/tests/test_unraid_template.py:92-100, 137-142, 162-186`, `app/kernel/tests/test_release_pipeline.py` (around `:411`)

**Interfaces:**
- Consumes: Task 4's driver shape for the smoke assertion.
- Produces: none.

- [ ] **Step 1: Write the failing tests**

`app/kernel/tests/test_unraid_template.py` — replace `test_the_embedding_provider_has_no_silent_default`, `test_the_compose_install_requires_the_embedding_provider` and `test_the_template_keeps_the_offline_chat_default`:

```python
def test_the_shipped_artifacts_never_set_the_switch():
    compose = _compose_env()
    template = _configs()
    assert "NARRE_ALLOW_FAKE" not in compose
    assert "NARRE_ALLOW_FAKE" not in template
    assert "NARRE_ALLOW_FAKE" not in Path(".env.example").read_text().split("# Development")[0]

def test_the_shipped_artifacts_forward_both_providers_without_a_default():
    compose = _compose_env()
    assert compose["NARRE_EMBEDDING_PROVIDER"] == "${NARRE_EMBEDDING_PROVIDER:-}"
    assert compose["NARRE_LLM_PROVIDER"] == "${NARRE_LLM_PROVIDER:-}"
    assert "NARRE_EMBEDDING_BATCH_SIZE" in compose            # the batching PR's passthrough stays
    llm, embedding = _configs()["NARRE_LLM_PROVIDER"], _configs()["NARRE_EMBEDDING_PROVIDER"]
    assert llm["Required"] == "false" and llm["Default"] == ""
    assert embedding["Required"] == "false" and embedding["Default"] == ""
```

`test_release_pipeline.py`: both workflows' fake legs carry `-e NARRE_ALLOW_FAKE=1`, and the smoke action has one run with no `NARRE_*PROVIDER` variable at all whose assertion expects `"kind": "unconfigured"`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_unraid_template.py app/kernel/tests/test_release_pipeline.py`
Expected: FAIL — the defaults and the required flag are still there.

- [ ] **Step 3: Implement**

`.env.example`: both provider sections say "optional — a live tier while the app has no configuration of its own"; the `fake` lines and `NARRE_ALLOW_FAKE=1` move into a commented block under `# Development` with one sentence that the shipped artifacts never set them. `docker-compose.release.yml`: `NARRE_EMBEDDING_PROVIDER: ${NARRE_EMBEDDING_PROVIDER:-}` and `NARRE_LLM_PROVIDER: ${NARRE_LLM_PROVIDER:-}`; the comments say so. `deploy/unraid/narrare.xml`: both fields `Required="false"`, `Default=""`, descriptions without the fake sentence. `justfile:4-6`: the comment states that a start without AI configuration is valid. The two workflows: `-e NARRE_ALLOW_FAKE=1 \` beside the two fake variables. The smoke action: its fake run adds `-e NARRE_ALLOW_FAKE=1 -e NARRE_LLM_PROVIDER=fake`; a second run starts the candidate image with no `NARRE_*PROVIDER` and no switch and asserts `curl /api/settings/driver` is `{"kind":"unconfigured","fakeAllowed":false}`. The two scripts add `"NARRE_ALLOW_FAKE": "1"` to their stack env; the bench's docstring names the switch for its `fake` baseline.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_unraid_template.py app/kernel/tests/test_release_pipeline.py`, `just check`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add .env.example docker-compose.release.yml deploy/unraid/narrare.xml justfile .github/ scripts/
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "fix(setup): ship no fake default and prove a bare start

User-visible: A fresh container starts without AI settings and says so; the fake answers only with the development switch NARRE_ALLOW_FAKE=1."
```

---

### Task 6: The rule, the testing guide and the user docs

**Files:**
- Modify: `docs/_shared/CONSTRAINTS.md:17-20` (rule 2), `TESTING.md:50-56, 82-95, 155`
- Modify: `docs/user/install.md` (the lines that say the API refuses to start without `NARRE_EMBEDDING_PROVIDER`), `docs/user/troubleshooting.md:44`, `README.md:152-178`, `docs/features/INDEX.md:180`
- Modify: `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md:141-142`
- Test: none — prose; the static checks of `just check` and the docs gate.

**Interfaces:**
- Consumes: nothing.
- Produces: none.

- [ ] **Step 1: Write the change to the authority first**

`CONSTRAINTS.md` rule 2, the fake sentence becomes: "The only permitted fakes are the two providers at their boundaries — LLM and embeddings — of kind `fake`, chosen by configuration under the development switch `NARRE_ALLOW_FAKE=1`, never a test branch, never a default." Below the rule, the `NEEDS-APPROVAL` paragraph (D1): the failure prevented — E2E and unit suites that cannot run offline; the effort — none per change, the sentence changes once; the cheaper alternative weighed and not taken — deleting the embedding fake and starting the HTTP stand-in vendor from `conftest.py:38` and every ingesting stack. Mark it `NEEDS-APPROVAL` in the PR body, not only in the file.

- [ ] **Step 2: Bring the guides in line**

`TESTING.md`: name the switch where the fakes are chosen (the suite paragraph and the checklist line); state that a stack without the switch is the honest-state leg. `docs/user/install.md`, `troubleshooting.md`, `README.md`: a start without AI configuration is valid; every AI action then says that no model is configured and links to the AI rules; env stays optional; the fake appears nowhere in user docs except as "a development tool". `docs/features/INDEX.md:180`: the AI rules card gains "unconfigured face". The spec's starting point (`:141-142`) gets a dated note: "Closed on 2026-12-02 by PR 1 of the real-AI design: the default is none, the fake a development switch."

- [ ] **Step 3: Verify**

Run: `just check`
Expected: PASS (lint, typecheck, brand — the static checks that cover prose).

- [ ] **Step 4: Commit (after the task review is green)**

Two commits: `docs(user): describe a start without AI settings` with `User-visible: The installation guide no longer tells users to set a fake embedding provider; it describes the start without AI settings and where to configure models.` and `chore(docs): amend rule 2 for the embedding fake and name the switch in TESTING` — the second carries `NEEDS-APPROVAL` in its body.

---

### Whole-branch review and the gate

- [ ] One reviewer reads the whole diff against `main`: the switch is read in one function; no shipped artifact sets it; every AI route answers the two codes; no catalog key missing in any language; `from_profile` untouched except by fall-through in `resolve_provider`.
- [ ] `just verify` for the affected scope, then `just verify all` before the PR opens. The E2E legs owed: `writing`, `knowledge`, `chat`, `prompts`, `settings` — the existing legs under the switch, and the three `test_unconfigured_e2e.py` legs (writing, knowledge, settings) on a bare stack — plus the smoke suite `settings` for the CI change (rule 2's clause).
- [ ] The PR title is a plain sentence, not a commit: "The fake providers serve only under the development switch; an instance without AI settings says so." The body names the spec, the plan, D1's `NEEDS-APPROVAL`, and the follow-ups for the other sessions: the foundation design's dated reference at `:727-730` (the Techstack lead's).
