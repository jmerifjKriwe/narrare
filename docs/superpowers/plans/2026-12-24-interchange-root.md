# Interchange root — implementation plan

**Design:** docs/superpowers/specs/2026-12-24-interchange-root-design.md
**Finding:** 19 medium, Section C (2026-12-18).
**Lane:** A (narrow): two tasks, each with an implementer (opencode-go/deepseek-v4.1-flash) and an
independent reviewer (fresh DeepSeek session; glm-5.4 only from 20 % remaining z.ai quota),
followed by a whole-branch review and E2E proof.

**Global constraints:** read docs/_shared/CONSTRAINTS.md and TESTING.md; synthetic test
text only; no new route, schema, surface or i18n change; ZIP/upload/demo/setup behavior
unchanged; no `shutil.rmtree(path)`/`Path.resolve()` on request paths; gates via
heavy-slot where required; hooks, no --no-verify/no-force; one PR against main.

## Task 1 — Root configuration, rooted path binding and unit/API tests

Files: `app/kernel/configuration.py`, new rooted interchange helper under
`app/kernel/interchange/`, `app/kernel/interchange/tree.py` (only if shared
format pieces move without changing direct callers),
`app/capabilities/writing/interchange.py`,
`app/capabilities/writing/interchange_routes.py` (only contract text if needed),
new/changed tests in `app/kernel/tests/test_configuration.py`,
`app/kernel/tests/test_interchange_format.py`,
`app/capabilities/writing/tests/test_interchange_api.py`; generated OpenAPI
files only if route schema text changes.

- [ ] Red proof first: add tests for root validation (unset/valid/relative/
  `..`/NUL/`/`), path mode disabled 422 when unset, absolute/relative in-root
  success, outside-root/prefix-lookalike/`..`/root-itself refusal, symlink
  refusals (target, parent, format files, export target) with external test
  files unchanged, and a swapped-component race/binding test; run them red,
  save logs.
- [ ] Implement `NARRE_INTERCHANGE_ROOT` validation in startup configuration
  (non-empty must be absolute, no NUL, no `..`, not `/`); keep unset valid.
- [ ] Implement a dirfd-bound rooted helper: open root once, walk components
  with `O_NOFOLLOW|O_DIRECTORY|O_CLOEXEC`, create missing export parents via
  mkdirat+O_NOFOLLOW, open/read format files with openat+fstat regular-file
  checks, write export staging/files/rename/cleanup via dirfd, reject symlinks
  at/below the requested path and never use pathname-based resolve/rmtree on
  request paths. Share the format surface and caps with existing import code;
  keep demos/setup and direct tree callers unchanged.
- [ ] Wire path import/export in `interchange.py` to the rooted helper:
  disabled/unconfigured 422, safe fixed refusal message for root/symlink
  violations, existing in-root error messages/409/413 contracts preserved,
  receipt path without post-write resolve, ZIP/upload branches unchanged.
- [ ] Run changed test files 3x green, lint, coverage of new production lines
  >=80 %, `heavy-slot run "lane6-19-t1" -- just check`; logs in
  `.superpowers/sdd/lane6-etappe-c2/lane-a-19/`. Reviewer task 1 checks the
  diff and evidence before Task 2 starts.

## Task 2 — E2E proof, container/Unraid wiring and migration docs

Files: `app/capabilities/writing/e2e/test_editor_e2e.py` (path export/import
proof) and `app/kernel/testing/stack.py` (run-owned root env if needed),
`Dockerfile`, `docker-compose.release.yml`, `deploy/unraid/narrare.xml`,
`.env.example`, `docs/user/import-export.md`, `docs/user/install.md`,
`docs/user/troubleshooting.md`, artifact tests
`app/kernel/tests/test_unraid_template.py` (and any other pinned artifact test
the change requires), plus this design/plan.

- [ ] E2E: configure the E2E server's `NARRE_INTERCHANGE_ROOT` to a run-owned
  temporary directory; keep/extend the editor path export success inside that
  root and add an API E2E refusal for a path outside the root (and a symlink
  refusal if practical) through the running server. Run the affected writing
  E2E nodes via `just test-e2e-local` (exit 3 = guard busy, wait/retry).
- [ ] Container: Dockerfile creates `/archives` (99:100), sets
  `NARRE_INTERCHANGE_ROOT=/archives`, declares `VOLUME /archives`; Compose adds
  the named `archives` volume at `/archives` and passes the variable with
  default `/archives`; Unraid template adds the `Archives` path and variable;
  update artifact pin tests.
- [ ] Docs: rewrite `import-export.md` server paths for the root and volumes,
  include the migration notice for existing custom mounts/native paths;
  document the variable in `.env.example`, `install.md` volume lists and
  `troubleshooting.md` startup validation. Run `just test-docs` and affected
  artifact tests; `just lint`; `heavy-slot run "lane6-19-t2" -- just check`.
- [ ] Reviewer task 2 checks diff/evidence; then whole-branch review of both
  tasks (fresh session), fix round if needed, re-review; then commit(s) with
  hooks/conventional messages/trailer, push, PR (body notes pending
  architecture feedback), CI/threads at the end.
