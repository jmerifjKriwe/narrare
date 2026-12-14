# Justfile Audit Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement every audit proposal P-01…P-21 (primary paths) from `docs/superpowers/reports/2026-12-12-justfile-audit.md` section 7, with P-19 replaced by the owner's budget decision (no fixed numeric cap), reviewed per task, committed per task, never pushed without owner instruction.

**Architecture:** Fifteen sequential seam tasks, each implementing one or two proposals that share files or a dependency edge, each ending with the proposal's own proof gate. New logic leaves the justfile for stdlib Python modules under `scripts/` with unit tests in `scripts/tests/`; CI references single-sourced recipes instead of replicating them; the spec's recipe budget becomes a justification criterion instead of the number 24. Accepts A-01…A-04 implement nothing; their constraints (notably A-02 cwd anchoring: no `--no-cd`) bind Tasks 4, 5 and 8.

**Tech Stack:** just (local pin via mise `.mise.toml` to CI's 1.58.0), uv/pytest, pnpm (web/video), GitHub Actions workflows, pre-commit, Biome, Markdown spec/docs. No new runner; no runner installs.

**Spec:** `docs/superpowers/reports/2026-12-12-justfile-audit.md` section 7 (P-01…P-21, lines 2404–3623 at audit HEAD `6bc5418`), read with sections 2–6 for findings F-01…F-32. Each task below names its proposal line range; that text is the exact-change authority for the task. Where this plan and a proposal differ, this plan governs only where Global Constraints say so (P-19 budget, model assignments, commit handling).

## Global Constraints

- Implement every proposal P-01…P-21 on its primary path. Nothing is omitted, deferred or silently forked: if a verification gate fails or a proposal cannot be implemented as written, the implementer stops with `NEEDS_CONTEXT` and the coordinator asks the owner before any fallback is taken.
- Owner-flagged forks are approved by the owner's blanket implement-all instruction: P-02's CI reporting sacrifice (one `just check` step), P-08's `format` deletion, P-15's `.mise.toml` pinning mechanism, P-16's public `brand-assets` wrapper (not the document fallback), P-11's coverage merge (not the keep-both fork).
- P-19 is replaced by the owner's budget decision (2026-12-13): there is no real justification for a fixed cap of 24. The spec's numeric budget is replaced by the section 6 criterion — a public recipe exists only where it names a failure the compiler cannot catch (or a justified tool entry point), recorded in the same change; internal-only legs are `[private]` for discoverability, never to hit a number. Expected end count is therefore 29 (38 −5 P-07 −4 P-08 −1 P-11 +1 P-16), computed live at Task 15, not asserted. P-19's spec-list removal (phantom `callers`, lead-in sentence) happens as part of Task 15 regardless of count.
- Models on every dispatch, named explicitly: implementer `opencode-go/muse-ember-1.1-free`; reviewer `zai-coding-plan/glm-5.4`; an `explore` dispatch, if the controller needs one, uses `opencode/hy4-flash-free` with fallback to the implementer model. Implementers never dispatch subagents and never commit; the controller stages, reviews, and commits after a green task review with trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)`.
- Commits are hidden types only (`chore`, `refactor`, `ci`, `test` — tooling/CI/tests/docs work no user observes; no `User-visible:` line). No `--no-verify`, no force push, no push at all without owner instruction.
- Every task runs its proposal's proof gate exactly as written in section 7 (plus this plan's steps) and the output is read and recorded in the task report. A red gate is a finding to report, never a licence to weaken the gate.
- E2E-touching tasks (4, and 11 for CI shape) additionally run the proposal's named E2E leg (`just test-e2e settings` / one `test-e2e-file` node) before review; heavy probes follow the session heavy-job guidance.
- Anchors in section 7 were verified at audit HEAD; two known line drifts to correct in passing: P-18's `check-generated` bullet is `TESTING.md:73-75` (not :95-97), P-14's `generate` header is `justfile:292` (not :295).

## Review Focus

- **`db-reset` confirmation paths**: declined prompt, piped EOF, and `--yes` must be distinguishable; proof uses piped stdin on a scratch invocation only — never a real database (Task 6).
- **`[private]` on pinned just 1.58.0**: direct name invocation, dependency composition and `just --summary` hiding must be probed on the 1.58.0 binary before any privatisation lands; failure stops Task 9 for an owner decision (Tasks 1, 9).
- **Portability extraction thresholds**: missing memory/CPU data degrades to the conservative 1 worker, never aborts and never silently serialises a machine that has memory; arguments with spaces survive `test-e2e-file`/`screenshots` as single argv entries (Tasks 2–4).
- **CI docs-only path**: token check still runs exactly once, lint/typecheck/brand still absent, code path runs tokens exactly once — the `_lint.yml` guards and the contract test must agree (Task 11).
- **Clean-tree proofs**: `check-generated` and the brand writer leave `git status` as they found it; the E2E rename-aside preserves previous traces under a gitignored sibling name (Tasks 4, 8, 13).

---

## File structure

- Create: `.mise.toml`, `scripts/worker_count.py`, `scripts/e2e_run.py`, `scripts/dev_stack.py`, `scripts/check_generated.py` and their unit tests under `scripts/tests/`.
- Modify: `justfile` (most tasks, sequential regions), `.github/workflows/_lint.yml`, `.github/workflows/ci.yml`, `.github/workflows/nightly.yml`, `.github/workflows/screenshots.yml`, `.github/actions/setup/action.yml`, `scripts/check_pins.py`, `.pre-commit-config.yaml`, `biome.json`, `.gitignore`, `TESTING.md`, `docs/dev/QUICKSTART.md`, `docs/demos/README.md`, `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`, `app/kernel/tests/test_ci_contracts.py`.
- Unchanged: application code under `app/` (except the CI contract test), `web/` and `video/` sources (Biome config may gain the one conditional exclusion P-14 names), `scripts/sonar.py` (recipe deleted, script stays).

### Task 1: Pin local just to CI 1.58.0 (P-15)

**Files:** Create `.mise.toml`; Modify `.github/workflows/ci.yml:58`, `.github/workflows/nightly.yml:149`, `.github/workflows/_lint.yml:24-27,74`, `.github/actions/setup/action.yml:21`, `scripts/check_pins.py` (add `just` Pin), `docs/dev/QUICKSTART.md:22`
**Interfaces:** Produces the pinned 1.58.0 binary path/mechanism Task 9's probe uses; `check_pins` gains a `just` entry later tasks must not duplicate.

- [ ] **Step 1:** Read report lines 3218–3293 (P-15 exact change + proof gate) — they are the specification.
- [ ] **Step 2:** Write/extend the failing check: run the existing check_pins tests and show the `just` pin is absent (`grep -n '"just"' scripts/check_pins.py` exits 1).
- [ ] **Step 3:** Implement P-15 exactly: `.mise.toml` pins just 1.58.0; single-source the version string (setup action default becomes the only copy; ci/nightly/_lint stop carrying their own); add the `Pin(name="just", …)`; QUICKSTART states the pin + how to obtain it.
- [ ] **Step 4:** Run proof gate: `mise install` in a scratch dir (or the pin's documented equivalent) yields `just --version` = 1.58.0; `just check`; check_pins tests incl. a one-sided-edit `PinError` case you add.
- [ ] **Step 5:** Commit after review: `ci(tooling): pin local just to the CI version and single-source it`

### Task 2: Quoting and real recipe dependencies (P-09, P-10)

**Files:** Modify `justfile` (:92, :147, :214, :241-246, :315; `check`/`verify` headers :66-70/:87-92)
**Interfaces:** Produces quoted interpolation everywhere and `verify scope` passed as `(test-e2e scope)`; Tasks 4 and 10 write new bodies in this quoted form. `check-generated`'s mid-body call deliberately excluded (Task 8 owns it).

- [ ] **Step 1:** Read report lines 2933–3029 (P-09, P-10).
- [ ] **Step 2:** Record failing dry-runs: `just --dry-run test-file "app/x.py::test a"` and `just --dry-run screenshots "a b"` showing today's unquoted forms.
- [ ] **Step 3:** Implement P-09 then P-10 exactly (quoted `{{…}}` sites, `[positional-arguments]` + `"$@"` for the variadic pair, dependency-form `check`/`verify`).
- [ ] **Step 4:** Run proof gates: the three dry-runs print single-argv forms; `just --dry-run verify all` reaches the E2E leg with `all`; `just check` green; one real `just test-file` on a single file green; one deliberately failing leg aborts `just check` (then revert the sabotage).
- [ ] **Step 5:** Commit after review: `refactor(gates): quote interpolated parameters and declare check/verify dependencies`

### Task 3: Extract portable worker sizing (P-03)

**Files:** Create `scripts/worker_count.py`, `scripts/tests/test_worker_count.py`; Modify `justfile` `test` recipe (:125-143)
**Interfaces:** Produces the worker-sizing helper Task 4 imports via `scripts/e2e_run.py`. Thresholds/bypass (`NARRE_E2E_ATTACH`, explicit `workers` arg) preserved verbatim; missing memory → conservative 1. Guards: `hasattr(os, "sysconf")`/`sysconf_names`, `cpu_count() is None` → no cap, both tested.

- [ ] **Step 1:** Read report lines 2533–2617.
- [ ] **Step 2:** Write failing tests in `scripts/tests/test_worker_count.py` covering: explicit arg wins, attach-mode serial, threshold table (1/2/4), missing-memory fallback, no-sysconf host, cpu_count None.
- [ ] **Step 3:** Run `just test-file scripts/tests/test_worker_count.py` — Expected: FAIL (module absent).
- [ ] **Step 4:** Implement `scripts/worker_count.py` per P-03 (`SC_AVPHYS_PAGES * SC_PAGE_SIZE`, membership-gated); slim the `test` recipe to the one-line form.
- [ ] **Step 5:** Run proof gate: test-file green; `just --dry-run test 2` / `just --dry-run test` print new forms; one real single-file `just test` shows the old worker count.
- [ ] **Step 6:** Commit after review: `refactor(testing): extract portable worker sizing into scripts/worker_count.py`

### Task 4: Extract E2E entry logic, preserve traces (P-04)

**Files:** Create `scripts/e2e_run.py`, `scripts/tests/test_e2e_run.py`; Modify `justfile` `test-e2e`/`test-e2e-file` (:167-207), `.gitignore:70` (add `test-results.prev-*/`)
**Interfaces:** Consumes Task 3's `worker_count` helper and Task 2's quoted forms. Produces `scripts/e2e_run.py` entry used by both E2E recipes; CI invocation forms (`_e2e.yml:126`, `release-gates.yml`) unchanged. A-02: no `--no-cd` anywhere.

- [ ] **Step 1:** Read report lines 2619–2689.
- [ ] **Step 2:** Write failing tests for the rename-aside, scope selection passthrough and trace-flag handling.
- [ ] **Step 3:** Run the new test file — Expected: FAIL.
- [ ] **Step 4:** Implement `scripts/e2e_run.py` + slim recipes + `.gitignore` companion line, exactly as P-04 specifies.
- [ ] **Step 5:** Run proof gate: test-file green; `just test-e2e settings`; `just test-e2e-file` on one node; deliberate second run leaves `test-results.prev-*` intact and `git check-ignore` matches it; `git status` clean.
- [ ] **Step 6:** Commit after review: `refactor(e2e): extract E2E entry logic and preserve previous traces`

### Task 5: Extract dev supervision (P-05)

**Files:** Create `scripts/dev_stack.py`, `scripts/tests/test_dev_stack.py`; Modify `justfile` `dev` (:39-46), `dev-api` (:26-31)
**Interfaces:** Consumes nothing; A-02 cwd anchoring binds (script resolves paths from the justfile directory). Task 9's dev privatisation composes with whatever names remain public.

- [ ] **Step 1:** Read report lines 2691–2739.
- [ ] **Step 2:** Write failing supervisor test (terminate-on-exit: children killed on parent exit/SIGINT path).
- [ ] **Step 3:** Run it — Expected: FAIL.
- [ ] **Step 4:** Implement `scripts/dev_stack.py` per P-05 (stdlib only, trap/wait semantics preserved, port env knobs preserved).
- [ ] **Step 5:** Run proof gate: supervisor test green; `just dev` smoke (up on default ports, Ctrl+C stops both, no listener left on :8000/:3100); `just check` green.
- [ ] **Step 6:** Commit after review: `refactor(dev): extract dev stack supervision to scripts/dev_stack.py`

### Task 6: db-reset confirmation and .env seeding (P-01, P-13)

**Files:** Modify `justfile` (`db-reset` :270-277, `dev-setup` :49-63)
**Interfaces:** Independent small justfile behaviours; proof for P-01 uses piped stdin only.

- [ ] **Step 1:** Read report lines 2404–2451 (P-01) and 3126–3166 (P-13).
- [ ] **Step 2:** Record today's unguarded form: `just --show db-reset` (never run it).
- [ ] **Step 3:** Implement P-01 (`[confirm("Drop narrare_v2_dev and recreate it?")]`, remove `sleep 3`) and P-13 (seed `.env` before `uv sync` in `dev-setup`).
- [ ] **Step 4:** Run proof gates: `just --dump` shows the attribute; piped-decline refuses, `--yes` proceeds (scratch invocation only, no real DB drop); scratch-copy `.env` seeding creates/leaves `.env` correctly; `just check` green.
- [ ] **Step 5:** Commit after review: `chore(gates): confirm db-reset and seed .env in dev-setup`

### Task 7: Delete dead wrappers (P-08)

**Files:** Modify `justfile` (delete `dev-services-stop`, `format`, `db-shell`, `sonar` recipes)
**Interfaces:** −4 public count. Commit message must state the direct command replacements (per P-08). `scripts/sonar.py` stays.

- [ ] **Step 1:** Read report lines 2881–2932. Owner flag for `format` deletion is approved by the implement-all instruction.
- [ ] **Step 2:** Re-run section 2's exact-token counts for the four names — Expected: still zero outside history (record output).
- [ ] **Step 3:** Delete the four recipes exactly as specified; nothing else.
- [ ] **Step 4:** Run proof gate: counts still zero for the names (excluding the justfile), `just --summary | wc -w` dropped by four vs Task 6 state, `just check` green.
- [ ] **Step 5:** Commit after review: `chore(gates): delete four unreferenced just recipes` (body lists direct replacements: pre-commit/ruff format, docker exec psql, `uv run python -m scripts.sonar`, docker compose down)

### Task 8: Guarded check-generated entry (P-06)

**Files:** Create `scripts/check_generated.py`, `scripts/tests/test_check_generated.py`; Modify `justfile` `check-generated` (:300-311)
**Interfaces:** A-02 cwd anchoring; `_lint.yml:93` and `release-gates.yml:86` invocations unchanged; invokes `just generate` by name as subprocess by design.

- [ ] **Step 1:** Read report lines 2741–2789.
- [ ] **Step 2:** Write failing tests for the three branches (clean, dirty-without-regenerate, status-list scope).
- [ ] **Step 3:** Run them — Expected: FAIL.
- [ ] **Step 4:** Implement `scripts/check_generated.py` and slim the recipe per P-06.
- [ ] **Step 5:** Run proof gate: test-file green (three branches); `just check-generated` exits 0 clean / 1 on a deliberately dirtied generated path without regenerating (status before/after recorded, dirt reverted).
- [ ] **Step 6:** Commit after review: `refactor(gates): move check-generated logic into a guarded Python entry`

### Task 9: Privatise internal legs after 1.58.0 verification (P-07)

**Files:** Modify `justfile` (`[private]` on `dev-services`, `dev-api`, `dev-web`, `check-brand`, `check-design-tokens`; reword :240 comment), `docs/demos/README.md:42`
**Interfaces:** Gate task: Step 2 must pass before Step 3. −5 public count on the confirmed path. Fallback on verification failure is NOT pre-approved: stop with NEEDS_CONTEXT for an owner decision.

- [ ] **Step 1:** Read report lines 2791–2879 (incl. fallback tree — for awareness; do not take it without owner say-so).
- [ ] **Step 2:** Verification probe on the 1.58.0 binary from Task 1's pin (scratch install only): direct name invocation of a `[private]` recipe, dependency composition, `--summary` hiding, `--confirm`/`--yes` unaffected. Record verbatim output.
- [ ] **Step 3:** Only if Step 2 passes on all forms: apply the five `[private]` attributes + README reword exactly as P-07 specifies.
- [ ] **Step 4:** Run proof gate: `--summary` no longer lists the five; `just --dry-run check` and `just --dry-run dev-setup` compose; `just check` green; `_lint.yml` legs run by name unchanged.
- [ ] **Step 5:** Commit after review: `refactor(gates): privatise five internal composition legs after 1.58.0 verification`

### Task 10: Merge coverage recipes (P-11)

**Files:** Modify `justfile` (delete `test-frontend-cov`, `test-video-cov`; add `test-package-cov project="web"`), `.github/workflows/ci.yml:497,619`
**Interfaces:** Consumes Task 2's quoted form and `uv run` invocation (F-07 fix rides along). −1 public count. Primary merged path is approved; the keep-both fork is not taken without owner say-so.

- [ ] **Step 1:** Read report lines 3031–3080.
- [ ] **Step 2:** Record today's dry-run (`uv run` absent in one body).
- [ ] **Step 3:** Implement the parametrised recipe + both CI job changes exactly as specified.
- [ ] **Step 4:** Run proof gate: both CI job invocations run green locally (produce `web/coverage/lcov.info` / `video/coverage/lcov.info`, SF paths repo-root-relative, normaliser asserts no duplicate SF); `just --dry-run test-package-cov video` prints the `uv run` form; `just check` green.
- [ ] **Step 5:** Commit after review: `refactor(ci): merge frontend/video coverage recipes into test-package-cov`

### Task 11: Single-source the fast gate in CI (P-02)

**Files:** Modify `.github/workflows/_lint.yml` (header, steps :75/:77/:84 → one `just check` under `!docs_only`, token step :88 → `if: ${{ inputs.docs_only }}`), `app/kernel/tests/test_ci_contracts.py:419`
**Interfaces:** Owner-approved reporting sacrifice (failure leg named in log body, not step title). Docs-only path must show tokens via the standalone step and no lint/typecheck/brand steps. Task 9 already privatised nothing here — names called are `check`/direct legs as P-02 corrected in final review.

- [ ] **Step 1:** Read report lines 2453–2531 *as corrected by the final fix wave* (only :75/:77/:84 replaced; :88 kept separate).
- [ ] **Step 2:** Update/extend the contract test first — Expected: FAIL against today's workflow text.
- [ ] **Step 3:** Run `just test-file app/kernel/tests/test_ci_contracts.py` — record the failure.
- [ ] **Step 4:** Implement the `_lint.yml` change exactly.
- [ ] **Step 5:** Run proof gate: contract test green; workflow text greps prove the guards; a real PR run is CI-side evidence only the owner/CI can supply — state that in the task report instead of claiming it.
- [ ] **Step 6:** Commit after review: `ci: single-source the fast gate in _lint.yml via just check`

### Task 12: Config single-sourcing (P-12, P-14)

**Files:** Modify `.pre-commit-config.yaml:54`, `biome.json:2` (+ conditional `web/lib/api/schema.d.ts` exclusion in Biome config per P-14)
**Interfaces:** Independent one-line-scale fixes, separate proof gates. P-14 changes no justfile/workflow/lockfile.

- [ ] **Step 1:** Read report lines 3082–3124 (P-12) and 3168–3216 (P-14). Note P-14 anchor: `generate` header is `justfile:292`.
- [ ] **Step 2:** P-12 proof first: `pre-commit run web` (or staged web change) runs `pnpm --dir web typecheck` then the recipe's vitest; temporary recipe-body change is picked up without hook edits (verify, revert).
- [ ] **Step 3:** Implement P-12 hook entry exactly (`bash -c 'pnpm --dir web typecheck && just test-frontend-changed'`, language/filter/order kept).
- [ ] **Step 4:** Implement P-14: schema 2.6.6 → 2.6.8 via pinned `pnpm exec biome migrate`; conditional `!!` exclusion only if the diagnostic persists after migration.
- [ ] **Step 5:** Run proof gates: `just lint`/`just check` exit 0 with no schema-mismatch segment; seeded-error check fails as expected; `git diff` on `biome.json` is the declaration line (+ at most the exclusion).
- [ ] **Step 6:** Commit after review: `chore(tooling): single-source pre-commit web hook and fix stale Biome schema`

### Task 13: Brand writer recipe and screenshots-in-CI (P-16, P-17)

**Files:** Modify `justfile` (new public `brand-assets` beside `check-brand`), `.github/workflows/screenshots.yml:97`
**Interfaces:** P-16 is +1 public count (primary path approved over document fallback). P-17 relies on Task 2's `"$@"` passthrough.

- [ ] **Step 1:** Read report lines 3295–3337 (P-16) and 3339–3380 (P-17).
- [ ] **Step 2:** Implement `brand-assets` (`uv run python -m scripts.brand_assets`, purpose-first comment) exactly as specified.
- [ ] **Step 3:** Run its proof gate: `just brand-assets` clean-tree exit 0 with clean `git status` for brand paths; `just check-brand` passes.
- [ ] **Step 4:** Change `screenshots.yml:97` to `just screenshots --out assets/screenshots --index docs/screenshots/README.md`; no doc edits (docs already claim this).
- [ ] **Step 5:** Run P-17 proof as far as locally possible (workflow text + recipe invocation dry-run) and state plainly that a manual workflow dispatch is CI-side evidence for the owner.
- [ ] **Step 6:** Commit after review: `chore(gates): add brand-assets recipe and run screenshots via its recipe in CI`

### Task 14: Documentation corrections (P-18, P-21)

**Files:** Modify `TESTING.md` (:72, :90-92, :101, new `test-docs` bullet), `docs/dev/QUICKSTART.md` (:62 and ~:49-50 sentence), `docs/demos/README.md:41-50`

- [ ] **Step 1:** Read report lines 3382–3446 (P-18, with anchors corrected: check-generated bullet `TESTING.md:73-75`) and 3586–3623 (P-21). Sequenced after Task 11 so TESTING's CI description matches the live form.
- [ ] **Step 2:** Rewrite the TESTING.md gate descriptions exactly per P-18 (four legs of `check`; `test-e2e-file` positional-arguments truth; `:101` matching new `_lint.yml`; `test-docs` bullet with its `verify` exclusion rationale).
- [ ] **Step 3:** Add the P-21 sentences (`pnpm --dir web start` beside `just dev` in QUICKSTART; `pnpm --dir video dev` beside the demo run block).
- [ ] **Step 4:** Run proof gate: `just test-docs` green; every rewritten claim greps to its cited line at implementation time (list them in the task report).
- [ ] **Step 5:** Commit after review: `chore(docs): correct TESTING.md gate descriptions and document unwrapped entry points`

### Task 15: Spec budget criterion and --list polish (P-19 modified, P-20)

**Files:** Modify `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` (§2 counters entry, §6 budget paragraph + 24-name list block incl. lead-in and phantom `callers`), `justfile` (purpose-first comments, `[group]`/`[doc]` attributes)
**Interfaces:** Final count computed live at start of task (`just --summary | wc -w`, expected 29 = 38 −5 −4 −1 +1, assuming Task 9 confirmed path; if Task 9 took a fallback the number differs and this task records the actual). No `lint`/`typecheck` privatisation in this task.

- [ ] **Step 1:** Read report lines 3448–3537 (P-19) and 3539–3584 (P-20) — P-19's count-closure mechanics are superseded by Global Constraints; its spec-edit scope (remove list + lead-in, §2 counters) stands.
- [ ] **Step 2:** Record live public count and recipe list.
- [ ] **Step 3:** Edit the spec: replace the numeric 24-budget in §2/§6 with the criterion (public recipe ⟺ §6 gate-justification recorded in the same change; internal legs `[private]`; live count is `just --summary`, currently N); remove the 24-name list block and its lead-in sentence entirely (phantom `callers` goes with it); touch no other spec text.
- [ ] **Step 4:** Polish justfile presentation per P-20: purpose sentence last in each comment block, `[doc(…)]` where the fragment problem needs it, exact `[group(…)]` names for the families — only on recipes still public after Tasks 7/9/10/13.
- [ ] **Step 5:** Run proof gate: `just --list` shows a purpose sentence for every listed recipe (eight still-public F-03 recipes spot-checked) under group headings; `just --dump` shows no body diff beyond comments/attributes vs Task 14 state; phantom `callers` greps to zero in spec §6; `just check` and `just test-docs` green.
- [ ] **Step 6:** Commit after review: `chore(docs): replace numeric recipe budget with justification criterion and polish --list`