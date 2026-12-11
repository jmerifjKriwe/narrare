# SPA static delivery out of main.py, capability start-up hooks — design

Status: approved in chat by the product owner on 2026-12-11 (approach and
the stock-mechanism decision below). Artifact location: ~/.opencode/plan;
the build session moves this document to docs/superpowers/specs/ and its
implementation plan to docs/superpowers/plans/ and commits both.
Issues: #1260 (extract the SPA static delivery from app/api/main.py) and
#1257 (a declared start/stop hook per capability). Note: #1256 is the
typed-errors issue; an earlier #1260 body text miscited it for start-up
hooks. Branch: refactor/1260-spa-delivery. One PR, two commits.

## 1. Intent and why

app/api/main.py (286 lines) is the composition root: it builds the app,
enumerates capabilities by convention (jobs, routers), runs the lifespan
and the registry cross-check, and also carries the whole static delivery
of the built SPA (_serve_shell, _not_modified, NARRE_WEB_DIST). Every
change to how the built SPA is served — most recently root fonts and
favicons in #727 — lands in the file that also builds the app.

#1260 moves the static delivery into a module of its own. #1257 gives a
capability a declared place for start-up work that is neither a router
nor a job handler (opening a resource, warming a cache, starting a
background loop), so main.py stops learning capability names in its
lifespan. The owner decided on 2026-12-11 to land the two together in
one PR with two commits: first the behaviour-neutral extraction, then
the hook convention. The hook lands as an explicitly approved stock
mechanism (section 6), with no production consumer in this PR.

## 2. Goals, non-goals, anti-goals

Goals:
- Static delivery lives in its own module; main.py keeps the factory and
  the enumeration conventions.
- One declared start/stop hook per capability, inside the lifespan,
  enumerated over the generated registry; main.py names no capability.
- Commit 1 is behaviour-neutral and revertible on its own; commit 2 is
  reviewable on its own. Pushed after each green commit.

Non-goals:
- No production consumer of the hook in this PR (no cache warming, no
  loop). The mechanism is proven by tests only.
- No change to capability manifests, the capabilities generator, or the
  generated registry shape.
- No ordering/dependency DSL between hooks; registry order decides,
  stop runs in reverse.
- The interview panel is out of scope: its placement is already decided
  (docs/superpowers/specs/2026-11-20-assistant-sessions-design.md:220-231;
  mounted in app/capabilities/knowledge/web/LoreGraphPage.tsx) and it is
  a frontend ownership question, not a lifespan concern.
- The "knowledge-ownership wave" / bind_ports() sequencing named in the
  #1260 body: no such wave, issue, or symbol exists in the repo today.
  Out of scope; if it later materialises it lands on the restructured
  file. No dependency is taken on it.

Anti-goals (a failure even if it "works"):
- Any behaviour change in commit 1 (headers, ETag/304, traversal,
  fallbacks) — test_spa.py must pass unchanged.
- A hook that silently does not start, or a start failure that leaves
  earlier hooks running.
- Capabilities gaining a dependency on app.api internals (e.g. receiving
  the FastAPI app).

## 3. Constraints

- Import direction api -> capabilities -> kernel
  (docs/_shared/CONSTRAINTS.md:75-77). Capabilities never import app.api.
- Governance budget (CONSTRAINTS.md:101-106; architecture spec section 8):
  adding a hook/registry/check requires NEEDS-APPROVAL with three
  statements. Section 6 records them and the owner's approval. A pure
  move (commit 1) triggers none of this.
- Generated views are never hand-edited (CONSTRAINTS.md:69-71); manifests
  are facts-only and a field must be read by at least two generated
  views. Therefore the hook declaration is the presence of a module, not
  a capability.yaml field, and the generator does not change.
- Lifespan start errors propagate by design (app/api/main.py:117-125;
  pinned by app/api/test_main.py:101-188). Shutdown drains in a finally
  with warnings, not exceptions (app/kernel/jobs/runtime.py:83-126).
- Lane routing (coordinator call, recorded here): the combined change is
  routed Lane A — #1257 adds a new capability-facing convention under an
  explicit governance approval, so the full protocol applies (this
  design, an implementation plan, one implementer and one reviewer per
  task, whole-branch review). No new route, endpoint, schema or
  user-visible surface is created; the existing E2E legs of the touched
  areas must run green.
- Commits: conventional subjects without issue numbers; hidden types
  (refactor) because neither commit is user-observable;
  Assisted-by trailer per repo rules. PR title is plain language, body
  carries Closes #1260 / Closes #1257 and references to this design.

## 4. Approaches considered

1. One design, two separate PRs. Cleanest review boundaries, but two
   full gate cycles and main.py touched twice across merges.
2. One design, one PR, two commits (CHOSEN by the owner). Same content
   and commit boundary as 1; one merge. Trade-off accepted: the reviewer
   sees move + convention in one PR, mitigated by the commit split.
3. One fused diff (rejected): mixes a provably neutral move with a new
   convention; failures become unattributable and the governance
   justification blurs.

For the hook shape, side-effect registration at import time (the prompts
pattern, app/kernel/prompts/registry.py:236-267) was rejected: it
swallows import failures, registers before the database is ready, and
conflates registration with invocation. A manifest flag was rejected
per section 3. The chosen shape mirrors jobs: a named module convention
collected in main.py, executed by a kernel runner.

## 5. Chosen design

### 5.1 Commit 1 (#1260): extract the static delivery

New module app/api/static_delivery.py (neighbour precedent:
app/api/origin_guard.py with its test). It receives, verbatim:
_not_modified (main.py:138-156), _serve_shell (main.py:159-233),
DEFAULT_DIST (main.py:42), and the NARRE_WEB_DIST resolution currently
at main.py:261. It exposes one public entry point the factory calls,
e.g. mount(app, dist) — exact name is a builder-clear minor — which
resolves the dist (explicit argument, else $NARRE_WEB_DIST, else
DEFAULT_DIST) and registers the shell exactly as today.

create_app keeps its signature create_app(dist=None); the lines
main.py:261-263 become the single mount call. Static-only imports move
with the code (parsedate, environ, isfile/realpath/sep, HTTPException,
Request, FileResponse, Response as used). The module-level app,
uvicorn entrypoints (Dockerfile, justfile, app/kernel/testing/stack.py)
and all 54 importers of app.api.main:app are untouched.

Proof of neutrality: app/api/test_spa.py passes unchanged (it reaches
delivery only through create_app(dist=...), test_spa.py:23,39-40), as do
test_main.py and test_origin_guard.py. Living documentation that names
main.py as the delivery site is updated in this commit (at minimum the
architecture spec section 14, spec lines 613-621; check SECURITY.md:67
and any other living reference; historical specs/plans stay untouched).

### 5.2 Commit 2 (#1257): capability start-up hooks

Declaration: a capability may add app/capabilities/<id>/startup.py
exporting async start(ctx) and/or async stop(ctx); at least one must be
present. Presence of the module is the declaration — no manifest field,
no generator change, generated registry unchanged.

Enumeration (app/api/main.py, beside _job_handlers): _startup_hooks()
walks CAPABILITIES from the generated registry in order, probes
app.capabilities.<id>.startup with importlib.util.find_spec (no import
side effects), imports present modules, and collects kernel StartupHook
values. A startup.py defining neither function, or non-callable
symbols, is a RuntimeError naming the capability — fail fast at
collection, consistent with the registry cross-check (main.py:267-276),
which itself is unchanged.

Execution (new app/kernel/startup.py, pure and unit-testable):
- StartupContext: frozen dataclass, initially only the async session
  factory (app/kernel/db/session.py:26). Hooks receive this, never the
  FastAPI app. New fields may be added later; no consumer exists yet to
  break.
- StartupHook: capability id plus optional start/stop callables typed
  Callable[[StartupContext], Awaitable[None]].
- start_hooks(hooks, ctx): runs starts in registry order and, on
  success, returns the started hooks in start order. On failure it
  stops the already-started hooks in reverse order (stop failures are
  logged and unwinding continues) and re-raises — the lifespan
  precedent (propagate) plus correct unwinding.
  This deliberately differs from the prompt registry's
  warn-and-skip (registry.py:248-258): a silently unstarted resource or
  loop is worse than a failed boot.
- stop_hooks(hooks, ctx): runs stops in reverse order; each failure is
  logged and the remaining stops still run (stop_worker precedent).
  Cancellation is deferred until cleanup completes: external cancellation
  during a start or stop still unwinds/runs the remaining hooks shielded
  before the original exception (or a deferred CancelledError from
  stop_hooks) propagates, while a hook raising CancelledError on its own
  (task.cancelling() == 0) counts as that hook's ordinary failure.

Lifespan structure (corrected after builder check): the try opens
before hook start — not after start_worker returns, as today
(main.py:124-135). With started = [] initialised before the try:
prepare_database, validate_configuration and _job_handlers()
collection run first, then started = await start_hooks(hooks, ctx),
then start_worker(...), then yield. If start_hooks fails, it has
already unwound internally and started is still [], so the finally
stops nothing twice; if start_worker fails, the finally stops the
returned started hooks. The finally is nested — stop_worker in a try
whose finally runs stop_hooks(started, ctx) — so a raising stop_worker
cannot skip hook stops; the worker still drains first because jobs may
use hooked resources. main.py names no capability anywhere in this.

Proof: new unit tests for the kernel runner (start order; failure at
hook k unwinds k-1..1 in reverse and propagates; stop runs all stops in
reverse and continues past failures), a collection test (module with
neither function raises), and a lifespan integration test in
app/api/test_main.py style proving hooks start inside the lifespan and
stop after the worker, that a start_worker failure stops
already-started hooks in reverse, and that a raising stop_worker does
not skip hook stops. No production startup.py is added anywhere.

### 5.3 Verification per commit

- Commit 1: just test-file app/api/test_spa.py (unchanged), plus
  test_main.py and test_origin_guard.py; just check before committing.
- Commit 2: the new kernel startup tests, test_main.py lifespan tests,
  test_spa.py again; just check; just check-generated is unaffected
  (no generated file changes). Accepted proof for the built SPA
  (owner decision 2026-12-11, after builder check): test_spa.py
  unchanged — it pins every behaviour of the moved code at ASGI level —
  plus the existing E2E legs, which all run because app/api/ is SHARED
  (scripts/affected.py:43). No new E2E leg or stack mode is owed: no
  existing leg boots web/dist through the API (browser suites use the
  Vite dev server), and this PR creates no new surface for a leg to
  reach.
- Push after each green commit; whole-branch review before merge.

## 6. Governance approval record (CONSTRAINTS.md:101-106)

- Failure prevented: the first capability that needs genuine start-up
  work would otherwise force a name-specific edit in main.py's lifespan
  plus improvised stop semantics, growing the composition root per
  capability. (No runtime failure exists today; this is architectural.)
- Effort per future change: a capability with start-up work adds one
  startup.py and its tests; reviewers check the runner semantics once,
  here, not per capability.
- Cheaper alternative: hand-editing the lifespan per future need. It is
  cheaper until the second consumer; the owner explicitly chose the
  stock mechanism on 2026-12-11 knowing this, so the approval is
  recorded rather than re-argued.
- Owner approval: given in chat 2026-12-11 ("Vorrats-mechanismus" after
  the cheaper-alternative warning). Implementation of the hook is
  therefore approved under spec section 8.

## 7. Left to the builder (minor, recorded as such)

- Exact public function name in static_delivery.py and whether
  _serve_shell keeps its name minus the underscore.
- Whether StartupContext's first field is named session_factory or
  sessions to match kernel db naming at implementation time.
- Test placement details (app/kernel/tests/ vs app/api/test_main.py
  extension) following existing patterns.
- Whether .agents/checks/capability-isolation.md:39 needs a wording
  update for the new _startup_hooks() enumeration; check, update only
  if the check's text becomes false.

## 8. Risks

- Commit 1 neutrality: mitigated by unchanged test_spa.py; any needed
  test change means the move was not neutral and must be split out.
- Commit 2 dead mechanism: accepted deliberately (section 6). If no
  consumer appears, removal cost is one module plus its enumeration.
- Partial-start unwinding is new semantics with no precedent; covered
  by dedicated unit tests before any consumer relies on it.