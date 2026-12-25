# Displaced scenes — design

**Finding:** 12 medium, Section D of the overall report plan (2026-12-18).
**Goal:** A replacing import never loses the current text of a scene it deletes.
Under the book lock it saves every displaced scene's actual stored body (including an
autosave that has no version row), associates that copy with the import and the
original scene, and lets the user preview and restore it as a new scene in any chapter
of the same book. The ZIP format stays manuscript and knowledge only; book deletion
still removes the rescue copies while keeping anonymous usage totals from finding 05.

## Data model

- `scene_versions` gains nullable rescue columns:
  `import_id: UUID | None`, `source_title: str | None` (200),
  `source_chapter_id: UUID | None`, `source_chapter_title: str | None` (200),
  `source_position: int | None`. `scene_id` stays the original scene id (a plain
  value); `novel_id` and `user_id` already exist and scope the row.
- Unique constraint `uq_scene_versions_import_scene` on
  `(user_id, novel_id, import_id, scene_id)`; PostgreSQL treats NULL `import_id` as
  distinct, so existing rows are unaffected.
- Migration: new Alembic head after `b7e4c1a9f203` adding the columns and the
  unique constraint. Deleting a book cascades `scene_versions` (including rescue
  rows) through the existing `novel_id` FK; `llm_usage_daily` and
  `llm_attempt_keys` stay untouched, matching finding 05.

## Snapshot rules (one import, one transaction)

- The import hooks generate one `import_id` per import call (shared by all
  chapters of that import, including a merged multi-chapter archive).
- `before_replace` runs under the existing book lock. It re-reads the chapter's
  scenes with `populate_existing` so a committed concurrent autosave is the body
  that is saved, never a pre-lock identity-map copy.
- For each displaced scene in position order, the service looks up an existing
  `import-replace` snapshot of the same novel and scene with the same
  `content_hash` that is not yet assigned to an import (`import_id IS NULL`).
  If exactly such a row exists, it is assigned this `import_id` and the source
  metadata instead of creating a duplicate. Otherwise exactly one new
  `import-replace` row is created with the full current body and metadata.
  An existing row already assigned to an earlier import is never stolen or
  duplicated within the same import; the unique constraint enforces one rescue
  row per displaced scene per import.
- Rescue write and scene replacement stay inside the import's single transaction:
  an error after the first snapshot rolls back both originals, both rescue rows and
  the chapter replacement. No partial state is committed.

## API

Novel-scoped under the writing router:

- `GET /api/writing/novels/{novel_id}/displaced-scenes` → 200
  `list[DisplacedSceneRead]`, newest import first, source position order inside
  an import. Metadata only: `id` (version row id), `import_id`,
  `source_scene_id`, `title`, `chapter_id`, `chapter_title`, `position`,
  `char_count`, `content_hash`, `created_at`. 404 when the novel is absent or
  not the user's.
- `GET .../displaced-scenes/{version_id}` → `DisplacedSceneDetailRead`
  (`DisplacedSceneRead` + `text`). 404 for another user's novel, a version of
  another book, or a row without an `import_id`; only assigned rescue rows are
  reachable.
- `POST .../displaced-scenes/{version_id}/restore` with
  `{"chapter_id": UUID}` → 201 `SceneRead`. Under the book lock it proves the
  version belongs to that novel/user and the target chapter belongs to the same
  novel; anything else is 404. It creates a new scene at the chosen chapter's next
  position with the source title and the stored body (canonical profile is
  idempotent on stored scene text), counts daily words and touches the novel like
  `create_scene`. The imported new scene and the rescue row remain unchanged;
  the rescue row stays until book deletion.

## UI

- Entry: a button in the book workspace (header/explorer, only rendered when the
  metadata list is non-empty) opens the **Replaced scenes** dialog
  (`Ersetzte Szenen`, French catalog too). It is a real dialog surface using the
  shared dialog primitive (focus trap, Esc, opener focus return, initial focus).
- Content: rescue entries grouped by import (time and count), each showing title,
  source chapter, position, character count and import time; selecting an entry
  loads its detail text and shows it in a paragraph-preserving preview. A target
  chapter selector offers the book's current chapters (default active/first);
  restore is disabled until a valid chapter and entry are chosen and shows a
  pending state. Success invalidates scene/chapter/novel/activity queries, selects
  the new scene in the chosen chapter and keeps errors visible/announced.
- i18n: keys added to `app/capabilities/writing/web/i18n/{de,en,fr}.json` with the
  same sorted key set. Text states that the ZIP holds manuscript and knowledge
  only, not versions or comments, and that rescue copies remain until the book is
  deleted.

## Documentation and compatibility

- `docs/user/import-export.md`: the merging import replaces chapters' scenes with
  new scene ids; the current text of each replaced scene is kept as a rescue copy
  in the book and can be restored from the Replaced scenes dialog; the ZIP still
  contains only manuscript and knowledge (no versions, comments or rescue copies);
  deleting the book removes rescue copies too.
- ZIP export/import format, bytes, limits and existing archives are unchanged.

## Acceptance

1. Manual A, autosave B (no version row) and second scene C without versions: a
   replacing import removes both old ids; B and C are listed and restore exactly
   (title, paragraphs, bytes) as new scenes in a chosen chapter; imported new
   scenes remain unchanged.
2. Error after the first rescue leaves both original scenes, their bodies and ids
   untouched and writes no rescue row.
3. Two DB sessions in both lock orders: an autosave committed before the import
   wins the lock is the rescue snapshot; a save that arrives on the removed id
   after the import commits fails visibly with 404 and the local browser draft is
   not acknowledged.
4. Existing identical `import-replace` snapshot without import assignment is
   reused (assigned uniquely); otherwise exactly one rescue row is written per
   displaced scene per import.
5. Cross-book and foreign-user list/detail/restore answers 404; book deletion
   removes rescue rows and keeps anonymous 05 usage totals; ZIP export remains
   unchanged and excludes versions, comments and rescue data.
6. New E2E leg proves list, preview, chapter selection, restore, keyboard/focus
   order and axe floor through the real UI, backend and database; existing writing
   unit and E2E legs stay green.

## Non-goals

No import UI button, no change to ZIP format, comment re-homing, restore of a
displaced scene over an existing scene (always a new scene), no setting/story-time
archive beyond text/title/chapter/position, no change to finding 05 tables or to
kernel LLM/prompt/task-key paths.
