/**
 * Manuscript structure reads and writes, split out of workspace.ts:
 * chapters/scenes queries, chapter/scene CRUD, split/undo and reorder
 * mutations with their cache plumbing. The facade in workspace.ts
 * re-exports these, so existing imports stand.
 */

import {
  useMutation,
  useQueries,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { client, type Chapter, type Scene, type Storyboard } from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";
import {
  invalidateManuscriptPlanningReads,
  queryClient,
  refused as refusedRequest,
} from "@shell/lib/query";


/**
 * One chapter's scenes question — the key and the ask in one home, so the
 * per-chapter list below and any future single-chapter reader cannot drift.
 * The tree and the editor read the same answer; the save seam
 * (`invalidateSceneReads`) invalidates the key when a scene's prose lands.
 * An answer that is not ok throws, so the cache holds either the list or the
 * failure — never a half-current list.
 */
function scenesQueryOptions(chapterId: string) {
  return {
    queryKey: ["scenes", chapterId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/chapters/{chapter_id}/scenes",
        { params: { path: { chapter_id: chapterId } } },
      );
      if (!response.ok) throw refusedRequest("scenes unavailable", response, error);
      return data ?? [];
    },
  };
}


/**
 * Every chapter's scenes, one question per chapter, aligned with the
 * chapters list (the API lists scenes per chapter — there is no novel-level
 * scene list). The results keep the list's order, so the page can zip them
 * without a second lookup.
 */
export function useChapterScenes(chapters: readonly Chapter[]): UseQueryResult<Scene[]>[] {
  return useQueries({
    queries: chapters.map((chapter) => scenesQueryOptions(chapter.id)),
  });
}


/**
 * The read family a chapter-shape write refreshes (W4 Task 13): the
 * chapters list (the derived Σ and scene_count), the novels family (the
 * book's own count and timestamp — the hero's order, the topbar chip) and
 * the activity aggregate (the day's words the ring shows). A create, a
 * rename or a delete moves these on the server, so they ask again. Success
 * only — a refused write changed nothing and asks for nothing.
 */
export function invalidateStructureReads(novelId: string, chapterId?: string): void {
  void queryClient.invalidateQueries({ queryKey: ["chapters", novelId] });
  void queryClient.invalidateQueries({ queryKey: ["novels"] });
  void queryClient.invalidateQueries({ queryKey: ["activity"] });
  // Planning reads the same manuscript: a chapter shape change is visible on
  // the board, and a named chapter's aggregate moves with it. The shell seam
  // owns those keys (rule 1), so the write never reaches into planning.
  invalidateManuscriptPlanningReads(novelId, chapterId);
}


/**
 * The read family a landed scene save refreshes (W4 Task 12) — one home for
 * the autosave hook's invalidation, so the shelf's hero door and the
 * workspace can never disagree (PR 2's carry-note). The scene's own list
 * (`["scenes", chapterId]`) carries the new body, word count and
 * `updated_at` — the last-edited rule the hero door resumes reads it; the
 * structure family beside it (Task 13's seam) carries the chapter Σ, the
 * book's count and the day's words. A body write moves all four on the
 * server (`service.update_scene`), so all four ask again. Success only — a
 * refused write changed nothing and asks for nothing. The tree's CRUD
 * writes that touch a scene's row ask through this same door, so the live
 * counts reconcile with the autosave's without a second rule.
 */
export function invalidateSceneReads(chapterId: string, novelId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["scenes", chapterId] });
  invalidateStructureReads(novelId, chapterId);
}


/**
 * Replace one scene's row in its chapter's cached scene list with the
 * landed server row: the target row becomes the committed truth (body,
 * word count, stamp) and every sibling row stays byte-identical. A chapter
 * list not in the cache is left absent — there is no stale row to repair,
 * and the next reader fetches the committed state from the server.
 */
export function writeSceneRowInCache(chapterId: string, scene: Scene): void {
  queryClient.setQueryData<Scene[]>(["scenes", chapterId], (rows) =>
    rows === undefined ? rows : rows.map((row) => (row.id === scene.id ? scene : row)),
  );
}


/**
 * The novel's storyboard — planning's read-only HTTP surface (the tension
 * card's stage label). The key carries the planning prefix so a later
 * planning wave's writes invalidate it without reaching into writing's
 * keys. A refusal throws; the card keeps its neutral label, the page stands.
 */
export function useStoryboardQuery(novelId: string): UseQueryResult<Storyboard> {
  return useQuery({
    queryKey: ["planning", "storyboard", novelId],
    queryFn: async () => {
      const { data, response } = await client.GET("/api/planning/novels/{novel_id}/storyboard", {
        params: { path: { novel_id: novelId } },
      });
      if (!response.ok || !data) throw new Error(`storyboard unavailable: ${response.status}`);
      return data;
    },
  });
}


/** The per-chapter answers as the map the pure helpers read. A chapter whose
 *  ask has not answered contributes no scenes yet — the tree shows its
 *  skeleton, never an invented empty list. */
export function scenesByChapterFrom(
  chapters: readonly Chapter[],
  results: readonly UseQueryResult<Scene[]>[],
): Map<string, readonly Scene[]> {
  const map = new Map<string, readonly Scene[]>();
  chapters.forEach((chapter, at) => {
    const data = results[at]?.data;
    if (data !== undefined) map.set(chapter.id, data);
  });
  return map;
}


// --- The tree's order (W4 Task 13) -----------------------------------------

/**
 * The whole order one drag asks for: the dragged id lifted out and set
 * before or after the target — the permutation the order PUT carries. A
 * drop on itself, or an id the order does not hold, keeps the order as it
 * stands (no write owed, nothing invented). The keyboard's one-step move
 * is the same helper: up is „before the predecessor", down „after the
 * successor".
 */
export function movedIds(
  ids: readonly string[],
  draggedId: string,
  targetId: string,
  before: boolean,
): string[] {
  if (draggedId === targetId || !ids.includes(draggedId) || !ids.includes(targetId)) {
    return [...ids];
  }
  const next = ids.filter((id) => id !== draggedId);
  const at = next.indexOf(targetId);
  next.splice(before ? at : at + 1, 0, draggedId);
  return next;
}


/**
 * The rows in the order the ids name, positions renumbered from the level's
 * base (chapters 0, scenes 1 — the position IS the scene's ordinal). Every
 * other field rides untouched: an arrangement is not a write (D8). `null`
 * when the ids name a row the cache lacks — a second tab's addition the
 * client cannot invent; the caller refetches the truth instead.
 */
export function rowsInOrder<T extends { id: string; position: number }>(
  rows: readonly T[],
  ids: readonly string[],
  positionBase: number,
): T[] | null {
  // The whole set or nothing — an arrangement is a permutation of the rows
  // the cache holds, never a subset (the order PUT's own contract).
  if (ids.length !== rows.length) return null;
  const byId = new Map(rows.map((row) => [row.id, row]));
  const ordered: T[] = [];
  for (const [at, id] of ids.entries()) {
    const row = byId.get(id);
    if (row === undefined) return null;
    ordered.push({ ...row, position: positionBase + at });
  }
  return ordered;
}


/**
 * The tree's honest notice after a write that did not land as asked — the
 * shelf quick menu's gentle error line, re-owned under the tree. A create
 * refusal retries the very create; a reorder refusal retries the very
 * arrangement; a reorder CONFLICT (the 409's stored ids) has already
 * reverted the tree to the server's truth — its retry asks that truth
 * again, never re-sends the stale arrangement.
 */
export type TreeNotice =
  | { kind: "createChapterFailed" }
  | { kind: "createSceneFailed"; chapterId: string }
  | { kind: "reorderConflict" }
  | { kind: "reorderFailed"; level: "chapters" | "scenes"; chapterId: string | null; ids: string[] };


// --- The structure writes (W4 Task 13) -------------------------------------
//
// The query.ts convention, one home beside the reads: the mutation carries
// the request, success alone invalidates the family the server write moves,
// and a refusal throws with its status (the machine-readable fact the page
// answers by name). The reorder pair carries the 409's stored ids beside
// the status — the arrangement the client reverts to.

/** A refusal with its status — the accept-suggestion precedent. */
export function refused(message: string, status: number): Error {
  return Object.assign(new Error(`${message}: ${status}`), { status });
}


/** Creating a chapter: the honest empty title, zero scenes (D16 — the
 *  empty-chapter face is the canonical new-chapter experience, no
 *  auto-create). The structure family refetches; the new chapter's scene
 *  list is asked when the tree renders it. */
export function useCreateChapter(novelId: string): UseMutationResult<Chapter, Error, void> {
  return useMutation({
    mutationFn: async () => {
      const { data, response } = await client.POST("/api/writing/novels/{novel_id}/chapters", {
        params: { path: { novel_id: novelId } },
        body: { title: "" },
      });
      if (!response.ok || !data) throw refused("chapter create refused", response.status);
      return data;
    },
    onSuccess: () => invalidateStructureReads(novelId),
  });
}


/** Creating a scene under a chapter: born empty, position allocated by the
 *  server under the book's lock. The scene family refetches — the tree's
 *  counts and the last-edited rule read the new row. */
export function useCreateScene(novelId: string): UseMutationResult<Scene, Error, { chapterId: string }> {
  return useMutation({
    mutationFn: async ({ chapterId }: { chapterId: string }) => {
      const { data, response } = await client.POST("/api/writing/chapters/{chapter_id}/scenes", {
        params: { path: { chapter_id: chapterId } },
        // The honest empty defaults, carried explicitly (the schema's own).
        body: { title: "", body: "" },
      });
      if (!response.ok || !data) throw refused("scene create refused", response.status);
      return data;
    },
    onSuccess: (_data, { chapterId }) => invalidateSceneReads(chapterId, novelId),
  });
}


/** Renaming a chapter and setting its word goal (W4 Task 19): the title
 *  and the goal ride the one PUT door, each only when carried — `""` after
 *  the service's trim is the honest unnamed (the placeholder a rendering,
 *  not a value); a carried `null` goal clears back to the honest unset, an
 *  absent one keeps the stored goal. */
export function useUpdateChapter(
  novelId: string,
): UseMutationResult<Chapter, Error, { chapterId: string; title?: string; targetWords?: number | null }> {
  return useMutation({
    mutationFn: async ({ chapterId, title, targetWords }: { chapterId: string; title?: string; targetWords?: number | null }) => {
      const body: { title?: string; target_words?: number | null } = {};
      if (title !== undefined) body.title = title;
      if (targetWords !== undefined) body.target_words = targetWords;
      const { data, response } = await client.PUT("/api/writing/chapters/{chapter_id}", {
        params: { path: { chapter_id: chapterId } },
        body,
      });
      if (!response.ok || !data) throw refused("chapter update refused", response.status);
      return data;
    },
    onSuccess: (_data, { chapterId }) => invalidateStructureReads(novelId, chapterId),
  });
}


/** The fields a scene edit may carry: only these reach the PUT body — the
 *  client's mirror of the server's `model_fields_set` contract. The two
 *  labels are present-and-nullable: a carried `null` clears the label back
 *  to the honest unset; the body is never a field this door carries (the
 *  autosave owns it). */
export type SceneChanges = {
  title?: string;
  setting?: string | null;
  story_time?: string | null;
};


/** Editing a scene's metadata (title, setting, story_time). The scene
 *  family refetches: the tree's label, the editor's overline and the
 *  last-edited rule all read the changed row. */
export function useUpdateScene(
  novelId: string,
): UseMutationResult<Scene, Error, { sceneId: string; chapterId: string; changes: SceneChanges }> {
  return useMutation({
    mutationFn: async ({ sceneId, changes }: { sceneId: string; chapterId: string; changes: SceneChanges }) => {
      const { data, response } = await client.PUT("/api/writing/scenes/{scene_id}", {
        params: { path: { scene_id: sceneId } },
        body: changes,
      });
      if (!response.ok || !data) throw refused("scene update refused", response.status);
      return data;
    },
    onSuccess: (_data, { chapterId, sceneId }) => {
      invalidateSceneReads(chapterId, novelId);
      invalidateSceneVersionReads(sceneId);
    },
  });
}


/** Deleting a chapter: the scenes cascade, the survivors renumber, the
 *  novel's timestamp advances. The structure family refetches and the dead
 *  chapter's scene list is retired from the cache — no view may read a
 *  list whose chapter no longer exists. */
export function useDeleteChapter(novelId: string): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (chapterId: string) => {
      const { response } = await client.DELETE("/api/writing/chapters/{chapter_id}", {
        params: { path: { chapter_id: chapterId } },
      });
      if (!response.ok) throw refused("chapter delete refused", response.status);
    },
    onSuccess: (_data, chapterId) => {
      invalidateStructureReads(novelId, chapterId);
      queryClient.removeQueries({ queryKey: ["scenes", chapterId] });
    },
  });
}


/** Deleting a scene: ALWAYS allowed — the last scene leaves the chapter
 *  empty (D16), the survivors close the gap. The scene family refetches;
 *  the chapter reads honestly at zero. */
export function useDeleteScene(
  novelId: string,
): UseMutationResult<void, Error, { sceneId: string; chapterId: string }> {
  return useMutation({
    mutationFn: async ({ sceneId }: { sceneId: string; chapterId: string }) => {
      const { response } = await client.DELETE("/api/writing/scenes/{scene_id}", {
        params: { path: { scene_id: sceneId } },
      });
      if (!response.ok) throw refused("scene delete refused", response.status);
    },
    onSuccess: (_data, { chapterId }) => invalidateSceneReads(chapterId, novelId),
  });
}


// --- The confirmed split (the scene-prose/2 change) ------------------------
//
// The editor computes the canonical slices at the caret; the page discards
// the pending autosave draft first, then makes ONE request. The server's
// answer carries both halves, so the cache is written from the truth rather
// than a second PUT chain (the plan's atomicity rule). Undo is the second
// one-shot request: it restores the original body and removes the created
// row only when its carried stamps still match.

/** The split request: the old scene, its chapter (the cache key), the two
 *  canonical slices, the new title and the prose stamp the document was
 *  written from. */
export interface SplitSceneInput {
  sceneId: string;
  chapterId: string;
  title: string;
  before: string;
  after: string;
  expectedVersion: string | null;
}


/** The undo request: the original body, the scene the split created, and
 *  both post-split stamps (the compare-and-swap guard). */
export interface UndoSplitInput {
  sceneId: string;
  chapterId: string;
  body: string;
  nextSceneId: string;
  expectedVersion: string | null;
  nextExpectedVersion: string | null;
}


/** Split a scene at the writer's line: one POST, both halves back. The
 *  structure family refetches (word counts, the book's totals, the day's
 *  words); the scene list is written by the page from the returned pair,
 *  never by a second save chain. */
export function useSplitScene(
  novelId: string,
): UseMutationResult<components["schemas"]["SceneSplitRead"], Error, SplitSceneInput> {
  return useMutation({
    mutationFn: async ({
      sceneId,
      title,
      before,
      after,
      expectedVersion,
    }: SplitSceneInput) => {
      const { data, response } = await client.POST("/api/writing/scenes/{scene_id}/split", {
        params: { path: { scene_id: sceneId } },
        body: {
          title,
          before,
          after,
          ...(expectedVersion !== null ? { expected_version: expectedVersion } : {}),
        },
      });
      if (!response.ok || !data) {
        throw Object.assign(refused("scene split refused", response.status), {
          status: response.status,
        });
      }
      return data;
    },
    onSuccess: (_data, input) => {
      invalidateStructureReads(novelId, input.chapterId);
      invalidateSceneVersionReads(input.sceneId);
    },
  });
}


/** Undo one split: the restored body returns, the created scene goes. The
 *  structure family refetches; the page rewrites the scene list from the
 *  answer and removes the created row. */
export function useUndoSplit(
  novelId: string,
): UseMutationResult<Scene, Error, UndoSplitInput> {
  return useMutation({
    mutationFn: async ({
      sceneId,
      body,
      nextSceneId,
      expectedVersion,
      nextExpectedVersion,
    }: UndoSplitInput) => {
      const { data, response } = await client.POST(
        "/api/writing/scenes/{scene_id}/split/undo",
        {
          params: { path: { scene_id: sceneId } },
          body: {
            body,
            next_scene_id: nextSceneId,
            ...(expectedVersion !== null ? { expected_version: expectedVersion } : {}),
            ...(nextExpectedVersion !== null
              ? { next_expected_version: nextExpectedVersion }
              : {}),
          },
        },
      );
      if (!response.ok || !data) {
        throw Object.assign(refused("scene split undo refused", response.status), {
          status: response.status,
        });
      }
      return data;
    },
    onSuccess: (_data, input) => {
      invalidateStructureReads(novelId, input.chapterId);
      invalidateSceneVersionReads(input.sceneId);
      invalidateSceneVersionReads(input.nextSceneId);
    },
  });
}


/** The scene list after a split, written from the server's pair. A refetch
 *  that already reconciled the list is left untouched (the created row is
 *  present); otherwise the pair replaces its own rows, the rows at and after
 *  the new position close the gap the insertion opened. Never double-shifts. */
export function splitScenesInCache(
  rows: readonly Scene[],
  scene: Scene,
  created: Scene,
): Scene[] {
  if (rows.some((row) => row.id === created.id)) return [...rows];
  const others = rows
    .filter((row) => row.id !== scene.id && row.id !== created.id)
    .map((row) => (row.position >= created.position ? { ...row, position: row.position + 1 } : row));
  return [...others, scene, created].sort((a, b) => a.position - b.position);
}


/** The scene list after an undo: the restored old row replaces its
 *  post-split copy, the created row goes, and the survivors close the gap.
 *  A refetch that already removed the created row is left untouched —
 *  shifting again would move the survivors twice. */
export function undoSplitScenesInCache(
  rows: readonly Scene[],
  restored: Scene,
  removedId: string,
): Scene[] {
  const removed = rows.find((row) => row.id === removedId);
  if (removed === undefined) return [...rows];
  const others = rows
    .filter((row) => row.id !== removedId && row.id !== restored.id)
    .map((row) =>
      row.position > removed.position ? { ...row, position: row.position - 1 } : row,
    );
  return [...others, restored].sort((a, b) => a.position - b.position);
}


/** The 409's stored ids, when the refusal is the order mismatch — the
 *  arrangement the client reverts to. Any other refusal carries none. */
function storedIdsFrom(error: unknown, field: "chapter_ids" | "scene_ids"): string[] | null {
  const detail = (error as { detail?: { code?: string } & Record<string, unknown> } | null | undefined)?.detail;
  if (detail?.code !== "order_mismatch") return null;
  const ids = detail[field];
  return Array.isArray(ids) ? (ids as string[]) : null;
}


/** What an arrangement advances: the novel's `updated_at` (D8 — the shelf's
 *  hero order and the topbar chip read it) and the activity family's one
 *  small extra GET (the shelf's one-seam discipline). NEVER the ordered
 *  lists: the optimistic order is what the 204 acknowledged, and a refetch
 *  mid-unsaved-body is the state the save-side rule guards against. */
function invalidateArrangement(novelId: string, chapterId?: string): void {
  void queryClient.invalidateQueries({ queryKey: ["novels"] });
  void queryClient.invalidateQueries({ queryKey: ["activity"] });
  // The planning surface orders by the same positions: a chapter order move
  // moves the board, a scene order move the chapter's aggregate as well.
  invalidateManuscriptPlanningReads(novelId, chapterId);
}


/** Reordering the chapters: the PUT chapter-order write, the whole rail in
 *  its new order. The caller writes the arrangement into the cache
 *  optimistically first; a 409 carries the stored ids (the second tab's
 *  truth) beside the status, every other refusal its status alone. */
export function useReorderChapters(novelId: string): UseMutationResult<void, Error, string[]> {
  return useMutation({
    mutationFn: async (chapterIds: string[]) => {
      const { error, response } = await client.PUT("/api/writing/novels/{novel_id}/chapter-order", {
        params: { path: { novel_id: novelId } },
        body: { chapter_ids: chapterIds },
      });
      if (!response.ok) {
        throw Object.assign(refused("chapter reorder refused", response.status), {
          storedIds: response.status === 409 ? storedIdsFrom(error, "chapter_ids") : null,
        });
      }
    },
    onSuccess: () => invalidateArrangement(novelId),
  });
}


/** Reordering a chapter's scenes: the PUT scene-order write, the whole
 *  chapter in its new order — the chapters' contract one level down. */
export function useReorderScenes(
  novelId: string,
): UseMutationResult<void, Error, { chapterId: string; ids: string[] }> {
  return useMutation({
    mutationFn: async ({ chapterId, ids }: { chapterId: string; ids: string[] }) => {
      const { error, response } = await client.PUT("/api/writing/chapters/{chapter_id}/scene-order", {
        params: { path: { chapter_id: chapterId } },
        body: { ids },
      });
      if (!response.ok) {
        throw Object.assign(refused("scene reorder refused", response.status), {
          storedIds: response.status === 409 ? storedIdsFrom(error, "scene_ids") : null,
        });
      }
    },
    onSuccess: (_data, { chapterId }) => invalidateArrangement(novelId, chapterId),
  });
}


// --- Scene versions (2.4 Task 2) -------------------------------------------
//
// The history face's three asks share one key per scene: the list reads
// metadata newest-first, a snapshot posts the live body (the flush gate
// lives in the face, beside the autosave that owns it), and a restore
// posts the flushed stamp -- its 409 carries the stored scene beside
// the status, the split's own refusal shape.

/** One version's history metadata, as the list reads it. */
export type SceneVersion = components["schemas"]["SceneVersionRead"];

/** The versions key one scene's history reads and invalidates under. */
export function sceneVersionsKey(sceneId: string): readonly string[] {
  return ["writing", "scene-versions", sceneId];
}

/** A scene's version history, newest first. An answer that is not ok
 *  throws, so the face holds either the server's rows or the failure --
 *  never an invented empty list. */
export function useSceneVersionsQuery(
  sceneId: string | undefined,
): UseQueryResult<SceneVersion[]> {
  return useQuery({
    queryKey: sceneVersionsKey(sceneId ?? ""),
    enabled: sceneId !== undefined,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/writing/scenes/{scene_id}/versions", {
        params: { path: { scene_id: sceneId as string } },
      });
      if (!response.ok) throw refusedRequest("scene versions unavailable", response, error);
      return data ?? [];
    },
  });
}

/** Snapshotting the live body: the POST answers the (possibly
 *  deduplicated) row; the history key refetches so the list shows the
 *  moment that just landed. */
export function useSnapshotSceneVersion(
  sceneId: string,
): UseMutationResult<SceneVersion, Error, { label?: string | null }> {
  return useMutation({
    mutationFn: async ({ label }) => {
      const { data, response } = await client.POST(
        "/api/writing/scenes/{scene_id}/versions",
        {
          params: { path: { scene_id: sceneId } },
          body: label ? { label } : {},
        },
      );
      if (!response.ok || !data) {
        throw refused("scene version snapshot refused", response.status);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: sceneVersionsKey(sceneId) });
      void queryClient.invalidateQueries({ queryKey: sceneDiffKeyPrefix(sceneId) });
    },
  });
}

/** The 409's stored scene, when a restore refusal is the scene conflict
 *  -- the other tab's copy the face names. Any other refusal carries none. */
function storedSceneFrom(error: unknown): Scene | null {
  const detail = (error as { detail?: { code?: string; scene?: Scene } } | null | undefined)
    ?.detail;
  if (detail?.code !== "scene_conflict") return null;
  return detail.scene ?? null;
}

/** Restoring one version whole: the POST answers the live scene (the
 *  restored body and stamp). Success refetches the history and the
 *  scene family -- the editor reads the restored row from that cache. A
 *  409 throws with the stored scene beside its status. */
export function useRestoreSceneVersion(
  sceneId: string,
  chapterId?: string,
  novelId?: string,
): UseMutationResult<Scene, Error, { versionId: string; expectedVersion: string | null }> {
  return useMutation({
    mutationFn: async ({ versionId, expectedVersion }) => {
      const { data, error, response } = await client.POST(
        "/api/writing/scenes/{scene_id}/versions/{version_id}/restore",
        {
          params: { path: { scene_id: sceneId, version_id: versionId } },
          body: expectedVersion !== null ? { expected_version: expectedVersion } : {},
        },
      );
      if (!response.ok || !data) {
        throw Object.assign(refused("scene version restore refused", response.status), {
          storedScene: response.status === 409 ? storedSceneFrom(error) : null,
        });
      }
      return data;
    },
    onSuccess: () => {
      invalidateSceneVersionReads(sceneId);
      if (chapterId !== undefined && novelId !== undefined) {
        invalidateSceneReads(chapterId, novelId);
      }
    },
  });
}

/** One version's derived diff against another text (2.4 Task 3): the
 * hunk list plus the added/removed paragraph counts, or the too-large
 * refusal (no hunks, null counts) when a side is over the cap. */
export type SceneDiff = components["schemas"]["SceneDiffRead"];

/** One derived paragraph hunk, as the diff face renders it. */
export type DiffHunk = components["schemas"]["DiffHunkRead"];

/** The diff family prefix one scene's comparisons read under: a
 * snapshot or restore moves the live text a ``live`` comparison reads,
 * and both writes invalidate the whole family so no answered diff
 * stands stale against the new saved body. */
export function sceneDiffKeyPrefix(sceneId: string): readonly string[] {
  return ["writing", "scene-diff", sceneId];
}

/** The diff key one comparison reads under: subject, scene and the
 * compared text (a version id or ``live``) all name the answer. */
export function sceneVersionDiffKey(
  sceneId: string,
  versionId: string,
  against: string,
): readonly string[] {
  return [...sceneDiffKeyPrefix(sceneId), versionId, against];
}

/** The derived diff of one version against ``against`` (another version
 * id, or ``live`` for the saved body). An answer that is not ok throws,
 * so the face holds either the server's hunks or the failure -- never
 * an invented empty comparison. */
export function useSceneVersionDiffQuery(
  sceneId: string | undefined,
  versionId: string | undefined,
  against: string | undefined,
): UseQueryResult<SceneDiff> {
  return useQuery({
    queryKey: sceneVersionDiffKey(sceneId ?? "", versionId ?? "", against ?? ""),
    enabled: sceneId !== undefined && versionId !== undefined && against !== undefined,
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/scenes/{scene_id}/versions/{version_id}/diff",
        {
          params: {
            path: { scene_id: sceneId as string, version_id: versionId as string },
            query: { against: against as string },
          },
        },
      );
      if (!response.ok || !data) {
        throw refusedRequest("scene version diff unavailable", response, error);
      }
      return data;
    },
  });
}

// --- Scene comments (2.4 Task 4) -------------------------------------------
//
// One scene's comments share one key: the list reads both state axes, a
// create posts the remark with its passage quote/context (the flush gate
// lives in the panel, beside the autosave that owns it), and resolve /
// reopen / patch / delete touch only their own columns -- a refusal
// carries its status and detail, so the 422s (not in saved text,
// ambiguous with its candidate count) reach the face that names them.

/** One scene comment as the panel reads it: both state axes plus the
 *  derived ``scene_moved`` for scene-level notes. */
export type SceneComment = components["schemas"]["SceneCommentRead"];

/** The comments key one scene's remarks read and invalidate under. */
export function sceneCommentsKey(sceneId: string): readonly string[] {
  return ["writing", "scene-comments", sceneId];
}

/** Every 2.4 read family for one scene -- history, diffs and comments --
 *  asked again after a landed body write moved the text they were
 *  answered against: a save re-resolves anchors server-side, so the
 *  panel, the decorations and the is_live flags must refetch or they
 *  keep showing the pre-save verdicts (PR #1435 F1). */
export function invalidateSceneVersionReads(sceneId: string): void {
  void queryClient.invalidateQueries({ queryKey: sceneVersionsKey(sceneId) });
  void queryClient.invalidateQueries({ queryKey: sceneDiffKeyPrefix(sceneId) });
  void queryClient.invalidateQueries({ queryKey: sceneCommentsKey(sceneId) });
}

/** A scene's comments in creation order. An answer that is not ok
 *  throws, so the face holds either the server's rows or the failure --
 *  never an invented empty list. */
export function useSceneCommentsQuery(
  sceneId: string | undefined,
): UseQueryResult<SceneComment[]> {
  return useQuery({
    queryKey: sceneCommentsKey(sceneId ?? ""),
    enabled: sceneId !== undefined,
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/scenes/{scene_id}/comments",
        { params: { path: { scene_id: sceneId as string } } },
      );
      if (!response.ok) throw refusedRequest("scene comments unavailable", response, error);
      return data ?? [];
    },
  });
}

/** What a create may carry: the remark, and for a passage comment the
 *  selected plain text with its surrounding context (disambiguation
 *  inputs only -- never stored truth). */
export interface CreateSceneCommentInput {
  body: string;
  quote?: string | null;
  contextBefore?: string | null;
  contextAfter?: string | null;
}

/** Creating a comment: the POST answers the stored row (cited version,
 *  server-cut anchor). A 422 throws with its detail beside the status --
 *  the ambiguous refusal carries its candidate count there. */
export function useCreateSceneComment(
  sceneId: string,
): UseMutationResult<SceneComment, Error, CreateSceneCommentInput> {
  return useMutation({
    mutationFn: async (input: CreateSceneCommentInput) => {
      const { data, error, response } = await client.POST(
        "/api/writing/scenes/{scene_id}/comments",
        {
          params: { path: { scene_id: sceneId } },
          body: {
            body: input.body,
            ...(input.quote != null && input.quote !== ""
              ? {
                  quote: input.quote,
                  context_before: input.contextBefore ?? null,
                  context_after: input.contextAfter ?? null,
                }
              : {}),
          },
        },
      );
      if (!response.ok || !data) {
        throw refusedRequest("scene comment create refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateSceneVersionReads(sceneId);
    },
  });
}

/** Flipping only the editorial state: resolve posts ``resolved``,
 *  reopen posts ``open`` -- the anchor verdict never rides here. */
export function useSetSceneCommentState(
  sceneId: string,
): UseMutationResult<SceneComment, Error, { commentId: string; state: "open" | "resolved" }> {
  return useMutation({
    mutationFn: async (input: { commentId: string; state: "open" | "resolved" }) => {
      const { data, error, response } = await client.POST(
        input.state === "resolved"
          ? "/api/writing/scenes/{scene_id}/comments/{comment_id}/resolve"
          : "/api/writing/scenes/{scene_id}/comments/{comment_id}/reopen",
        { params: { path: { scene_id: sceneId, comment_id: input.commentId } } },
      );
      if (!response.ok || !data) {
        throw refusedRequest("scene comment state refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: sceneCommentsKey(sceneId) });
    },
  });
}

/** Deleting a comment: the row goes, its cited version stands (the
 *  server's own rule -- no version family rides this invalidation). */
export function useDeleteSceneComment(
  sceneId: string,
): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (commentId: string) => {
      const { error, response } = await client.DELETE(
        "/api/writing/scenes/{scene_id}/comments/{comment_id}",
        { params: { path: { scene_id: sceneId, comment_id: commentId } } },
      );
      if (!response.ok) throw refusedRequest("scene comment delete refused", response, error);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: sceneCommentsKey(sceneId) });
    },
  });
}

// --- Replaced scenes --------------------------------------------------------
//
// The novel's rescue rows are read only on the workspace; the detail text
// loads when an entry is selected. A restore appends a new scene through
// the normal scene-read family, so success invalidates the same family the
// create path does.

/** One rescue row's metadata, as the replaced-scenes list reads it. */
export type DisplacedScene = components["schemas"]["DisplacedSceneRead"];

/** One rescue row with its stored body, as the preview reads it. */
type DisplacedSceneDetail = components["schemas"]["DisplacedSceneDetailRead"];

/** The replaced-scenes list key one novel reads and invalidates under. */
function displacedScenesKey(novelId: string): readonly string[] {
  return ["writing", "displaced-scenes", novelId];
}

/** The detail key one rescue row's preview reads under. */
function displacedSceneDetailKey(novelId: string, versionId: string): readonly string[] {
  return ["writing", "displaced-scene-detail", novelId, versionId];
}

/** A novel's rescue rows, newest import first. An answer that is not ok
 *  throws, so the face holds either the server's rows or the failure --
 *  never an invented empty list. */
export function useDisplacedScenesQuery(
  novelId: string,
): UseQueryResult<DisplacedScene[]> {
  return useQuery({
    queryKey: displacedScenesKey(novelId),
    enabled: novelId !== "",
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/novels/{novel_id}/displaced-scenes",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok) throw refusedRequest("displaced scenes unavailable", response, error);
      return data ?? [];
    },
  });
}

/** One rescue row's stored text, loaded only for the selected entry. */
export function useDisplacedSceneDetailQuery(
  novelId: string,
  versionId: string | null | undefined,
): UseQueryResult<DisplacedSceneDetail> {
  return useQuery({
    queryKey: displacedSceneDetailKey(novelId, versionId ?? ""),
    enabled: novelId !== "" && versionId !== null && versionId !== undefined && versionId !== "",
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}",
        {
          params: {
            path: { novel_id: novelId, version_id: versionId as string },
          },
        },
      );
      if (!response.ok || !data) {
        throw refusedRequest("displaced scene unavailable", response, error);
      }
      return data;
    },
  });
}

/** Restoring one rescue row as a new scene in the chosen chapter. The
 *  POST answers the created scene; success invalidates the scenes, chapter,
 *  novel and activity family the server write moves. */
export function useRestoreDisplacedScene(
  novelId: string,
): UseMutationResult<Scene, Error, { versionId: string; chapterId: string }> {
  return useMutation({
    mutationFn: async ({ versionId, chapterId }: { versionId: string; chapterId: string }) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}/restore",
        {
          params: { path: { novel_id: novelId, version_id: versionId } },
          body: { chapter_id: chapterId },
        },
      );
      if (!response.ok || !data) {
        throw refusedRequest("displaced scene restore refused", response, error);
      }
      return data;
    },
    onSuccess: (_scene, { chapterId }) => {
      invalidateSceneReads(chapterId, novelId);
    },
  });
}