# SPA Static Delivery and Capability Start-up Hooks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the SPA static delivery out of `app/api/main.py` into its own module (#1260, behaviour-neutral), then add a declared per-capability start/stop hook convention executed from the lifespan (#1257, stock mechanism, no production consumer), delivered as one PR with exactly these two code commits.

**Architecture:** Commit 1 is a verbatim relocation guarded by the unchanged `test_spa.py`. Commit 2 adds a pure kernel runner (`app/kernel/startup.py`: context, hook value, start/stop semantics) plus enumeration over the generated registry and a restructured lifespan try/finally in `main.py`; the two commits touch disjoint regions of `main.py` (static block vs. lifespan/collection).

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, pytest via `just test-file`, ruff/`just check`.

**Spec:** `docs/superpowers/specs/2026-12-11-spa-delivery-startup-hooks-design.md` (moves to `docs/superpowers/specs/2026-12-11-spa-delivery-startup-hooks-design.md` when the executor moves the artifacts, see File Structure). Executors read both documents.

## Global Constraints

- Task 1 changes no behaviour: `app/api/test_spa.py` passes **unchanged**. If any test must change, stop — the move was not neutral; split the change out instead of editing the test.
- Import direction `api -> capabilities -> kernel` (`docs/_shared/CONSTRAINTS.md:75-77`). Hooks receive `StartupContext` only, never the FastAPI app.
- No changes to `capability.yaml` files, `scripts/generate_capabilities.py`, or anything under `app/generated/` (generated views are never hand-edited).
- No production `startup.py` in any capability in this branch; the hook mechanism is proven by tests only.
- Start failures propagate (after reverse unwinding); stop failures are logged and unwinding continues. Never swallow a start failure.
- Commit subjects are conventional, carry no issue numbers, and use hidden types: `refactor(api): extract SPA static delivery into its own module` (body: `Closes #1260`), then `refactor(kernel): add capability startup hook convention` (body: `Closes #1257`). Add `--trailer 'Assisted-by: OpenCode (<implementer model>)'` to each. No `--no-verify`, no force push. Nothing is committed before its gates are green and their output has been read; push after each green commit.
- Gates are the repo's: `just test-file <path>` for the inner loop, `just check` before each commit, `just verify` for the touched suites before the PR is finished.

## Review Focus

1. `start_worker` raises after capability hooks started: already-started hooks are stopped in reverse order — no running hook leases a dead worker.
2. Hook *k* fails to start and an unwind-stop of hook *j<k* also raises: unwinding continues to hook 1 and the **original** start exception propagates, unmasked.
3. `stop_worker` raises during shutdown: `stop_hooks` still runs for every started hook, in reverse order.
4. A capability ships `startup.py` defining neither `start` nor `stop`, or a non-callable / non-coroutine symbol: collection raises `RuntimeError` naming the capability, before any hook has started.
5. A capability without `startup.py` (all seven today): `find_spec` returns `None`, enumeration skips it, boot is identical to today.

## File Structure

- Create: `app/api/static_delivery.py` — the moved static delivery (`_not_modified`, `_serve_shell`, `DEFAULT_DIST`, dist resolution) behind one public `mount(app, dist)` entry.
- Modify: `app/api/main.py` — Task 1 removes the static block/imports and calls the mount; Task 2 adds `_startup_hooks()` and restructures `lifespan`.
- Modify (Task 1, living docs only): `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` section 14 delivery reference (lines 613-621); check `SECURITY.md:67` and update only if it names `main.py` as the delivery site. Historical specs/plans are not touched.
- Create: `app/kernel/startup.py` — `StartupContext`, `StartupHook`, `start_hooks`, `stop_hooks`.
- Create: `app/kernel/tests/test_startup.py` — runner semantics tests.
- Modify: `app/api/test_main.py` — collection validation and lifespan integration tests.
- Check only: `.agents/checks/capability-isolation.md:39` — update its wording only if the new `_startup_hooks()` enumeration makes a statement in it false.

Preliminary step for the executor (coordinator): move the design doc and this plan from `~/.opencode/plan/` to `docs/superpowers/specs/2026-12-11-spa-delivery-startup-hooks-design.md` and `docs/superpowers/plans/2026-12-11-spa-delivery-startup-hooks-plan.md`, commit as `chore(docs): add design and plan for spa delivery and startup hooks`, and push. This commit is not one of the two feature commits.

---

### Task 1: Extract the SPA static delivery (#1260, commit 1)

**Files:**
- Create: `app/api/static_delivery.py`
- Modify: `app/api/main.py` (imports; `DEFAULT_DIST` line 42; `_not_modified` 138-156; `_serve_shell` 159-233; dist resolution and call at 261-263)
- Modify: `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md:613-621`; possibly `SECURITY.md:67`
- Test (unchanged): `app/api/test_spa.py`, `app/api/test_main.py`, `app/api/test_origin_guard.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `static_delivery.mount(app: FastAPI, dist: Path | None) -> None` — resolves dist (explicit argument, else `$NARRE_WEB_DIST`, else `DEFAULT_DIST`) and registers the shell exactly as `main.py:159-263` does today. `create_app(dist=None)` keeps its signature and forwards.

- [ ] **Step 1: Baseline — prove the current tests pass before touching anything**

Run: `just test-file app/api/test_spa.py`
Expected: PASS (record the count; this exact suite, unchanged, is the neutrality proof).

- [ ] **Step 2: Create `app/api/static_delivery.py` by verbatim move**

Move `_not_modified` and `_serve_shell` unchanged (same bodies, same private names), move `DEFAULT_DIST`, and add `mount`: resolve `dist` (argument → `environ.get("NARRE_WEB_DIST", str(DEFAULT_DIST))` → `Path`), then call `_serve_shell(app, resolved)`. Move the static-only imports with the code (`parsedate`, `environ`, `isfile`/`realpath`/`sep`, `HTTPException`, `Request`, `FileResponse`, `Response` — only those actually used). No logic edits: whitespace/import order only.

- [ ] **Step 3: Rewire `app/api/main.py`**

Delete the moved block and constants; drop now-unused imports (check each: `Path` stays — used elsewhere); replace lines 261-263 with `static_delivery.mount(app, dist)`. The module-level `app = create_app()` and every other behaviour stay put.

- [ ] **Step 4: Update the living-doc references**

Architecture spec section 14 (lines 613-621): the delivery now lives in `app/api/static_delivery.py`, registered from `create_app`. Check `SECURITY.md:67`; update only if it makes the same claim. Do not touch historical specs/plans.

- [ ] **Step 5: Verify neutrality**

Run: `just test-file app/api/test_spa.py && just test-file app/api/test_main.py && just test-file app/api/test_origin_guard.py`
Expected: all PASS, `test_spa.py` byte-unchanged (`git diff --stat` shows no test file). Any failure here means the move changed behaviour: stop and fix the move, never the test.
Then: `just check` — read the output; green required.

- [ ] **Step 6: Commit 1 and push**

```bash
git add app/api/static_delivery.py app/api/main.py docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md
git commit -m "refactor(api): extract SPA static delivery into its own module" -m "Closes #1260" --trailer "Assisted-by: OpenCode (<implementer model>)"
git push
```
(Add `SECURITY.md` to the add list only if Step 4 changed it.)

---

### Task 2: Capability start-up hooks (#1257, commit 2)

**Files:**
- Create: `app/kernel/startup.py`
- Create: `app/kernel/tests/test_startup.py`
- Modify: `app/api/main.py` (`_startup_hooks()` beside `_job_handlers()`; `lifespan` restructure)
- Modify: `app/api/test_main.py`
- Check only: `.agents/checks/capability-isolation.md:39`

**Interfaces:**
- Consumes: `CAPABILITIES` (generated registry, order = generation order) and `Session` (the async session factory, `app/kernel/db/session.py:26`) from Task 1's restructured `main.py`.
- Produces: `StartupContext(session_factory)`, `StartupHook(capability_id, start, stop)`, `async def start_hooks(hooks, ctx) -> list[StartupHook]`, `async def stop_hooks(hooks, ctx) -> None`, and `main._startup_hooks() -> list[StartupHook]`.

- [ ] **Step 1: Write the failing kernel runner tests**

In `app/kernel/tests/test_startup.py`, with a `fake_hook(capability_id, calls, fail_start=False, fail_stop=False)` helper building `StartupHook`s that append `"start:<id>"` / `"stop:<id>"` to `calls` and optionally raise:

```python
async def test_starts_in_registry_order_and_returns_started():
    calls = []
    started = await start_hooks([fake_hook("a", calls), fake_hook("b", calls)], ctx)
    assert calls == ["start:a", "start:b"]
    assert [h.capability_id for h in started] == ["a", "b"]

async def test_start_failure_unwinds_reverse_and_propagates():
    calls = []
    hooks = [fake_hook("a", calls), fake_hook("b", calls, fail_start=True), fake_hook("c", calls)]
    with pytest.raises(RuntimeError, match="b"):
        await start_hooks(hooks, ctx)
    assert calls == ["start:a", "stop:a"]

async def test_unwind_continues_when_a_stop_raises():
    calls = []
    hooks = [fake_hook("a", calls, fail_stop=True), fake_hook("b", calls, fail_start=True)]
    with pytest.raises(RuntimeError, match="b"):
        await start_hooks(hooks, ctx)
    assert calls == ["start:a", "stop:a"]

async def test_stop_hooks_reverse_order_and_continues_past_failures():
    calls = []
    hooks = [fake_hook("a", calls), fake_hook("b", calls, fail_stop=True), fake_hook("c", calls)]
    await stop_hooks(hooks, ctx)  # must not raise
    assert calls == ["stop:c", "stop:b", "stop:a"]
```
(`ctx` is a `StartupContext` over a throwaway session factory; the failure messages of the fakes name the capability id.)

- [ ] **Step 2: Run to verify failure**

Run: `just test-file app/kernel/tests/test_startup.py`
Expected: FAIL — import error, `app.kernel.startup` does not exist.

- [ ] **Step 3: Implement `app/kernel/startup.py`**

Exact public surface:

```python
@dataclasses.dataclass(frozen=True)
class StartupContext:
    session_factory: async_sessionmaker[AsyncSession]

HookFn = Callable[["StartupContext"], Awaitable[None]]

@dataclasses.dataclass(frozen=True)
class StartupHook:
    capability_id: str
    start: HookFn | None = None
    stop: HookFn | None = None

async def start_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> list[StartupHook]: ...
async def stop_hooks(hooks: Sequence[StartupHook], ctx: StartupContext) -> None: ...
```
Semantics (logger = `logging.getLogger(__name__)`): `start_hooks` awaits each non-`None` start in order, collecting successes; on a start exception it stops the collected hooks in reverse (a failing stop is logged and unwinding continues) and re-raises the original exception; on success it returns the collected list. `stop_hooks` awaits each non-`None` stop in reverse, logging failures and continuing; it never raises for a hook failure. Type-annotate the session factory with SQLAlchemy types; do not import `app.api` or the FastAPI app anywhere.

- [ ] **Step 4: Run the runner tests**

Run: `just test-file app/kernel/tests/test_startup.py`
Expected: PASS (all four).

- [ ] **Step 5: Write the failing collection and lifespan tests**

Append to `app/api/test_main.py` (mirror the existing lifespan/patch patterns at `test_main.py:101-227` and the `_job_handlers` reach at `test_job_handlers.py:49,52`):

```python
def test_startup_module_without_functions_is_rejected(monkeypatch): ...
    # _startup_hooks() with a fake app.capabilities.<id>.startup module
    # defining neither start nor stop raises RuntimeError naming <id>,
    # and so does a module whose start is not a coroutine function.

def test_capabilities_without_startup_module_are_skipped(): ...
    # on the real registry (no production startup.py exists) the
    # collection is empty: _startup_hooks() == [].

async def test_lifespan_starts_and_stops_capability_hooks(monkeypatch): ...
    # patch main._startup_hooks to return fake hooks recording events;
    # run the lifespan; assert starts happen before the worker serves
    # and stops run after yield, in reverse order.

async def test_lifespan_stops_started_hooks_when_worker_start_fails(monkeypatch): ...
    # patch start_worker to raise after hooks started; assert the
    # started hooks were stopped in reverse and the error propagates.

async def test_lifespan_runs_hook_stops_when_worker_stop_raises(monkeypatch): ...
    # patch stop_worker to raise on shutdown; assert hook stops still
    # ran, in reverse order.
```

- [ ] **Step 6: Run to verify failure**

Run: `just test-file app/api/test_main.py`
Expected: FAIL — `_startup_hooks` does not exist / hooks never called.

- [ ] **Step 7: Implement collection and the lifespan structure in `app/api/main.py`**

Add beside `_job_handlers()` (mirroring its folder/registry walk and `import_module` at line 101):

```python
def _startup_hooks() -> list[StartupHook]:
    hooks = []
    for capability in CAPABILITIES:
        if importlib.util.find_spec(f"app.capabilities.{capability.id}.startup") is None:
            continue
        module = importlib.import_module(f"app.capabilities.{capability.id}.startup")
        start = getattr(module, "start", None)
        stop = getattr(module, "stop", None)
        # RuntimeError naming capability.id if both are None, or if a
        # present symbol is not a coroutine function.
        hooks.append(StartupHook(capability.id, start, stop))
    return hooks
```

Restructure `lifespan` exactly as the design specifies: initialise `started: list[StartupHook] = []` **before** the `try` (the try opens before hook start, unlike today's after-`start_worker` placement at lines 124-135); inside, after `prepare_database`/`validate_configuration`/`_job_handlers()` collection, build `StartupContext(session_factory=Session)` and set `started = await start_hooks(_startup_hooks(), ctx)`, then `start_worker(...)`, then `yield`. The `finally` is nested:

```python
finally:
    try:
        stop_worker(...)  # existing call, unchanged arguments
    finally:
        await stop_hooks(started, ctx)
```
(If `start_hooks` itself raised, `started` is still `[]` — it already unwound internally — so nothing is stopped twice.)

- [ ] **Step 8: Verify Task 2**

Run: `just test-file app/kernel/tests/test_startup.py && just test-file app/api/test_main.py && just test-file app/api/test_spa.py`
Expected: all PASS. Then: `just check` — read the output; green required. Then run the suites the change touches: `just verify` — read the output; green required (the accepted SPA proof is the unchanged `test_spa.py` plus these existing legs; no new E2E leg, per design section 5.3).
Also confirm `.agents/checks/capability-isolation.md:39` is still true with `_startup_hooks()` present; edit it only if it became false, and include that edit in this commit.

- [ ] **Step 9: Commit 2 and push**

```bash
git add app/kernel/startup.py app/kernel/tests/test_startup.py app/api/main.py app/api/test_main.py
git commit -m "refactor(kernel): add capability startup hook convention" -m "Closes #1257" --trailer "Assisted-by: OpenCode (<implementer model>)"
git push
```
(Add `.agents/checks/capability-isolation.md` only if Step 8 changed it.)