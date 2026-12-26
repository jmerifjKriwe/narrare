# Displaced scenes — implementation plan

**Design:** docs/superpowers/specs/2026-12-25-displaced-scenes-design.md
**Finding:** 12 medium, Section D (2026-12-18).
**Lane:** A. Two tasks, each with implementer and an independent fresh reviewer
(opencode-go/deepseek-v4.1-flash; z.ai is empty). Then one whole-branch review,
E2E proof, gates, commit(s), push and PR. No merge, release or tag.

**Global constraints:** read docs/_shared/CONSTRAINTS.md and TESTING.md; synthetic
text only; code/tests/docs in English, UI text in de/en/fr catalogs; no kernel LLM,
prompt or task-key changes; no new mandatory gate; gates via heavy-slot where
required; hooks, no --no-verify/no-force.

## Task 1 — Schema, rescue snapshot, API and backend proof

Files: `app/capabilities/writing/models.py`,
`app/kernel/db/migrations/versions/<new>_scene_version_rescue.py`,
`app/capabilities/writing/scene_repository.py`, `app/capabilities/writing/scenes.py`,
`app/capabilities/writing/schemas.py`, `app/capabilities/writing/scenes_routes.py`,
`app/capabilities/writing/tests/test_versions.py`,
`app/capabilities/writing/tests/test_interchange_api.py`,
`app/capabilities/writing/tests/test_comments.py`,
`docs/user/import-export.md`, generated OpenAPI/TypeScript client files
(`web/lib/api/openapi.json`, `web/lib/api/schema.d.ts` via the repo generator),
and this design/plan.

- [ ] Red proof first: add backend tests for the rescue rows (fresh autosave B +
  second scene C without versions; details and restore exact paragraphs/title into
  a chosen chapter; imported new scene unchanged), identical unassigned snapshot
  reuse vs one new row, unique constraint, rollback after first rescue, error
  leaving originals untouched, both lock orders with two DB sessions (pre-lock
  save B is rescued; post-commit save on displaced id is 404), cross-book/foreign
  404, novel deletion removing rescue rows while 05 usage rows remain, and ZIP
  export excluding rescue/version/comment data. Run them red and save the logs.
- [ ] Extend `SceneVersion` with nullable `import_id`, `source_title`,
  `source_chapter_id`, `source_chapter_title`, `source_position` and the unique
  constraint; add migration from head `b7e4c1a9f203`; keep model diff clean.
- [ ] Repository/service: fresh chapter scene read under lock; one `import_id` per
  import call; assign/reuse or create one rescue row per displaced scene; atomic
  with replace; scoped metadata list, detail and restore-as-new-scene (same-book
  chapter validation, next position, words/novel touch, one commit, 404 matrix).
- [ ] Routes/schemas for list/detail/restore exactly as the design; regenerate
  OpenAPI/TS schema; update `docs/user/import-export.md` with the replacement,
  rescue, deletion and ZIP-scope notes. Keep existing comment re-homing behavior.
- [ ] Run changed pytest modules 3x green, `just lint`, coverage of new production
  lines >=80 %, `just test-docs`, and `heavy-slot run "lane7-12-t1" -- just check`;
  save logs. Fresh reviewer verifies the task diff and evidence.

## Task 2 — Workspace dialog, frontend tests and E2E proof

Files: `app/capabilities/writing/web/structure.ts`, new
`app/capabilities/writing/web/DisplacedScenesDialog.tsx` (or equivalent clear
name), `app/capabilities/writing/web/WorkspacePage.tsx` and/or
`ExplorerColumn.tsx` for the entry, new
`app/capabilities/writing/web/DisplacedScenesDialog.test.tsx`,
`app/capabilities/writing/web/useAutosave.test.tsx` (404 keeps the local draft
and shows failure), `app/capabilities/writing/web/i18n/{de,en,fr}.json`, new
`app/capabilities/writing/e2e/test_displaced_scenes_e2e.py` (or a new leg in
`test_versions_e2e.py`), and the i18n/user-doc keys touched by the surface.

- [ ] Red proof first: frontend unit tests for the list/detail/restore hooks and
  dialog (only shown when entries exist, preview text preserves paragraphs, chapter
  choice required, pending/error/success states, keyboard/focus semantics) and an
  autosave test that a 404 failure keeps the local draft and reports failure; run
  red and save logs.
- [ ] Implement query hooks/invalidation and the dialog surface using shared
  dialog/select primitives; place the entry in the workspace header/explorer only
  when the metadata list is non-empty; after restore invalidate reads and select
  the new scene. Add de/en/fr keys in sorted parity and keep Web Interface
  Guidelines (labels, aria-live status, focus trap/return, keyboard operable).
- [ ] E2E leg through the real UI/backend/DB: seed a replacing import with an
  autosaved displaced scene and a second unversioned scene, open the workspace,
  open the dialog, verify entry list and preview, choose a chapter, restore, verify
  the new scene's exact text and that the imported scene is unchanged; verify Tab
  order/focus trap/Esc return and axe floor in the existing light/dark pattern.
  Run the affected E2E node(s) via `just test-e2e-local ...` (exit 3 = guard
  busy, retry; never touch foreign processes), plus existing writing unit/E2E
  legs touched by the change.
- [ ] Run `just lint`, changed frontend tests via `just test-frontend-changed`,
  rerun affected E2E nodes, and `heavy-slot run "lane7-12-t2" -- just check`;
  save logs. Fresh reviewer verifies task 2.

## Whole-branch review and landing

- [ ] Fresh whole-branch reviewer reads the full diff, CONSTRAINTS.md, test
  catalogs and evidence; fix round goes back to the implementer, then re-review
  in the same reviewer session.
- [ ] After green review: commit(s) with hooks, conventional hidden/visible type
  and real `User-visible:` line for the user-facing fix, Assisted-by trailer
  (`opencode-go/deepseek-v4.1-flash`), push the branch, open a PR against main
  with a plain non-conventional English title and a body naming finding 12,
  design/plan paths and test evidence; link it; report head only after CI green,
  zero unresolved threads, zero red checks and rollup SUCCESS.
