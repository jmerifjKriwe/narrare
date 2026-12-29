/**
 * The workspace's read/write seam (W4 Tasks 11/13/16): the queries the three
 * columns share, the pure helpers that turn their answers into the tree,
 * the active-scene marker and the tension card's real labels — and the
 * structure writes the tree's CRUD doors ask through (create, rename,
 * metadata, delete, reorder), each invalidating the read family its server
 * write moves, so the tree's counts go live without a reload. Task 16 adds
 * the continuation stream: the ghost text's lifecycle on the scene continue
 * endpoint's SSE door (the ask, the phase machine, the dismissal — the
 * editor owns the Tab insertion and the autosave handoff). Task 18 adds
 * the zen seam: the Satz-Fokus's sentence geometry, the session-only
 * pomodoro and the session word delta — the draft's frontend-real pieces
 * (D6), pure and hook-shaped beside the reads.
 *
 * One rule owns the active scene: the last-edited one, by the server's
 * `updated_at` — the same rule the shelf hero's door resumes (gap row 3).
 * Compared as parsed instants, strict comparison, ties keep the first entry
 * in position order, so the choice is deterministic and the door and the
 * marker can never disagree.
 *
 * The storyboard is planning's HTTP surface, read through the typed client
 * (read-only composition — a capability never imports another, rule 1). Its
 * stage title keys resolve against the merged catalog; a key the catalog
 * does not carry keeps the neutral, never a raw key on the page.
 */

import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import {
  client,
  type Entity,
  type Novel,
  type NovelChanges,
  type PromptDetail,
  type Series,
  type SeriesChanges,
  type SeriesDetail,
} from "@shell/lib/api/client";
import { ApiError } from "@shell/lib/api/errors";
import { queryClient } from "@shell/lib/query";
import { refused } from "./structure";

export { sceneTitle, orderedSceneEntries, lastEditedEntry, sceneCodeNumbers, tensionCodes, stageTitleKey } from "./sceneTree";
export type { SceneEntry, TensionCode } from "./sceneTree";
export { useChapterScenes, invalidateStructureReads, invalidateSceneReads, invalidateSceneVersionReads, useStoryboardQuery, scenesByChapterFrom, movedIds, rowsInOrder, useCreateChapter, useCreateScene, useUpdateChapter, useUpdateScene, useDeleteChapter, useDeleteScene, useSplitScene, useUndoSplit, splitScenesInCache, undoSplitScenesInCache, useReorderChapters, useReorderScenes, useDisplacedScenesQuery } from "./structure";
export type { TreeNotice, SceneChanges, SplitSceneInput, UndoSplitInput } from "./structure";
export { PROMPT_MAX_LENGTH, promptWithinBound, useContinuation, useProseSink } from "./continuation";
export type { ContinuationPhase, Continuation, SinkController } from "./continuation";
export { POMODORO_SECONDS, formatClock, sentenceSpans, activeSentence, useZenTimer, useSessionWords, requestDeskFocus, takeDeskFocus, clearDeskFocus, requestEditorFocus, takeEditorFocus, clearEditorFocus } from "./zenTimer";
export type { ZenFocusMode, ZenTimer, SessionWords } from "./zenTimer";


// --- The settings writes (W4 Task 19) --------------------------------------
//
// The book-settings dialog's doors: the novel PATCH (only the carried
// fields change — the client builds the diff, a carried null clears), the
// series create/list the select rides, and the atelier's profile write
// through the settings capability's HTTP door (read-only composition's
// write sibling — the shell's language switcher PATCHes the same row).
// Success alone invalidates the family the server write moves.

/** The canon blockers a refused write's error carries, summed the way the
 *  canvas delete names them: the 409 body lists volumes with a count each;
 *  a bare detail (the duplicate-volume 409) carries none and counts zero. */
export function canonBlockerCount(error: unknown): number {
  const carrier = error as { extra?: { blockers?: unknown }; blockers?: unknown } | null | undefined;
  const raw = carrier?.extra?.blockers ?? carrier?.blockers;
  if (!Array.isArray(raw)) return 0;
  return raw.reduce((sum, row) => {
    const count = (row as { count?: unknown } | null | undefined)?.count;
    return sum + (typeof count === "number" ? count : 0);
  }, 0);
}

/** The user's series, alphabetical — the book-settings select's list.
 *  The key carries the writing prefix; the create invalidates it. */
export function useSeriesQuery(): UseQueryResult<Series[]> {
  return useQuery({
    queryKey: ["series"],
    queryFn: async () => {
      const { data, response } = await client.GET("/api/writing/series");
      if (!response.ok) throw new Error(`series unavailable: ${response.status}`);
      return data ?? [];
    },
  });
}


/** Creating a series inline (the draft's „Neue Reihe anlegen"): the row
 *  exists once the POST lands — the select offers it at once, and the
 *  book's link rides the novel PATCH on Speichern. */
export function useCreateSeries(): UseMutationResult<Series, Error, { title: string }> {
  return useMutation({
    mutationFn: async ({ title }: { title: string }) => {
      const { data, response } = await client.POST("/api/writing/series", { body: { title } });
      if (!response.ok || !data) throw refused("series create refused", response.status);
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["series"] });
    },
  });
}


/** One series with its volumes (Contract 2.6 Task 1): the canvas read.
 *  The key carries the series' own id so two canvases never share a
 *  cache row; the writes below invalidate it beside the list. The
 *  trailing deleted flag gates the read while the canvas deletes the
 *  series, so a still-mounted observer never refetches the gone row. */
export function useSeriesDetailQuery(
  seriesId: string,
  deleted = false,
): UseQueryResult<SeriesDetail> {
  return useQuery({
    queryKey: ["series", seriesId],
    enabled: seriesId !== "" && !deleted,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/writing/series/{series_id}", {
        params: { path: { series_id: seriesId } },
      });
      if (!response.ok || !data) throw refused("series detail refused", response.status);
      return data;
    },
  });
}


/** The series' shared canon rows (Contract 2.6 Task 3): the canvas's
 *  canon summary reads the knowledge door through the typed client -
 *  never an import from the knowledge capability (Rule 1). The key
 *  hangs beside the series detail; the canon moves below invalidate
 *  through the detail's own family. */
export function useSeriesCanonQuery(
  seriesId: string,
  deleted = false,
): UseQueryResult<Entity[]> {
  return useQuery({
    queryKey: ["series", seriesId, "canon"],
    enabled: seriesId !== "" && !deleted,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/knowledge/series/{series_id}/entities", {
        params: { path: { series_id: seriesId } },
      });
      if (!response.ok) throw refused("series canon refused", response.status);
      return data ?? [];
    },
  });
}

/** The series prompt override (Contract 2.6 Task 5): the
 *  ``writing.continuation`` detail read at the series scope — the
 *  canvas's voice panel rides it through the typed client, never an
 *  import from the prompts capability (Rule 1). The key hangs beside
 *  the series detail like the canon read. */
export function useSeriesPromptQuery(
  seriesId: string,
  deleted = false,
): UseQueryResult<PromptDetail> {
  return useQuery({
    queryKey: ["series", seriesId, "prompt"],
    enabled: seriesId !== "" && !deleted,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/prompts/{key}", {
        params: { path: { key: "writing.continuation" }, query: { series_id: seriesId } },
      });
      if (!response.ok || !data) throw refused("series prompt refused", response.status);
      return data;
    },
  });
}

/** Saving the series prompt override: the gate's refusal (422) throws
 *  with its status — the panel shows its honest error line and keeps
 *  the draft. Success refetches the panel's read. */
export function useSaveSeriesPrompt(): UseMutationResult<
  PromptDetail,
  Error,
  { seriesId: string; content: string }
> {
  return useMutation({
    mutationFn: async ({ seriesId, content }: { seriesId: string; content: string }) => {
      const { data, response } = await client.PUT("/api/prompts/{key}", {
        params: { path: { key: "writing.continuation" } },
        body: { content, series_id: seriesId },
      });
      if (!response.ok || !data) throw refused("series prompt save refused", response.status);
      return data;
    },
    onSuccess: (data, variables) => {
      // Seed the panel's read from the PUT answer at once: clearing the
      // draft then shows the saved text, never an empty flash while the
      // refetch lands (M-4).
      queryClient.setQueryData<PromptDetail>(["series", variables.seriesId, "prompt"], data);
      void queryClient.invalidateQueries({ queryKey: ["series", variables.seriesId, "prompt"] });
      void queryClient.invalidateQueries({ queryKey: ["prompts"] });
    },
  });
}

/** Resetting the series prompt override: volumes fall back to their
 *  own row, then the global tier. Success refetches the panel's read. */
export function useResetSeriesPrompt(): UseMutationResult<
  void,
  Error,
  { seriesId: string }
> {
  return useMutation({
    mutationFn: async ({ seriesId }: { seriesId: string }) => {
      const { response } = await client.DELETE("/api/prompts/{key}", {
        params: { path: { key: "writing.continuation" }, query: { series_id: seriesId } },
      });
      if (!response.ok) throw refused("series prompt reset refused", response.status);
    },
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: ["series", variables.seriesId, "prompt"] });
      void queryClient.invalidateQueries({ queryKey: ["prompts"] });
    },
  });
}

/** The series PATCH: only the carried fields change (a carried null
 *  description clears). The list, this series' detail and the novels
 *  family refetch — the shelf's series lines read the changed row. */
export function useUpdateSeries(): UseMutationResult<
  Series,
  Error,
  { seriesId: string; title?: string; description?: string | null }
> {
  return useMutation({
    mutationFn: async ({ seriesId, title, description }) => {
      const body: SeriesChanges = {};
      if (title !== undefined) body.title = title;
      if (description !== undefined) body.description = description;
      const { data, response } = await client.PATCH("/api/writing/series/{series_id}", {
        params: { path: { series_id: seriesId } },
        body,
      });
      if (!response.ok || !data) throw refused("series update refused", response.status);
      return data;
    },
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: ["series"] });
      void queryClient.invalidateQueries({ queryKey: ["series", variables.seriesId] });
      void queryClient.invalidateQueries({ queryKey: ["novels"] });
    },
  });
}


/** The series DELETE: the canon choice rides the body only when the
 *  caller names one (Task 1's canvas deletes the canon-free series
 *  bare). Success invalidates the series list and the novels — the
 *  books stand standalone again on the next shelf read. */
export function useDeleteSeries(): UseMutationResult<
  void,
  Error,
  { seriesId: string; canonAction?: "demote" | "delete"; demoteToNovelId?: string }
> {
  return useMutation({
    mutationFn: async ({ seriesId, canonAction, demoteToNovelId }) => {
      const carriesChoice = canonAction !== undefined || demoteToNovelId !== undefined;
      const { error, response } = await client.DELETE("/api/writing/series/{series_id}", {
        params: { path: { series_id: seriesId } },
        ...(carriesChoice
          ? {
              body: {
                canon_action: canonAction ?? null,
                demote_to_novel_id: demoteToNovelId ?? null,
              },
            }
          : {}),
      });
      if (!response.ok) {
        // The 409's blockers ride the throw: the canvas names the
        // referencing volumes' count instead of a generic failure.
        const body = error as
          | { blockers?: { novel_id?: string; count: number }[]; canon_count?: number }
          | null;
        throw Object.assign(refused("series delete refused", response.status), {
          blockers: body?.blockers ?? [],
          canonCount: body?.canon_count ?? 0,
        });
      }
    },
    onSuccess: (_data, variables) => {
      // Remove this series' cached reads before the list refetch: a kept
      // detail row would flash its 404 face on the shelves' next read.
      queryClient.removeQueries({ queryKey: ["series", variables.seriesId] });
      void queryClient.invalidateQueries({ queryKey: ["series"] });
      void queryClient.invalidateQueries({ queryKey: ["novels"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
    },
  });
}


/** The novel PATCH: the carried fields alone are the change (the server's
 *  model_fields_set contract). The novels family refetches — the shelf's
 *  pills, the hero's series line, the identity card and the running head
 *  all read the changed row. A canon-blocked unlink answers its 409 body
 *  (blockers and canon_count) in the throw's extra, like the knowledge
 *  delete door; the duplicate-volume 409's bare detail carries neither,
 *  so surfaces tell the two refusals apart by shape, never by status. */
export function useUpdateNovel(novelId: string): UseMutationResult<Novel, Error, NovelChanges> {
  return useMutation({
    mutationFn: async (changes: NovelChanges) => {
      const { data, error, response } = await client.PATCH("/api/writing/novels/{novel_id}", {
        params: { path: { novel_id: novelId } },
        body: changes,
      });
      if (!response.ok || !data) {
        const body = error as { blockers?: unknown; canon_count?: unknown } | null;
        throw new ApiError("novel update refused", {
          status: response.status,
          detail: (error as { detail?: unknown } | null | undefined)?.detail,
          extra: { blockers: body?.blockers, canonCount: body?.canon_count },
        });
      }
      return data;
    },
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: ["novels"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      // A membership change moves the series canvas too: its detail and
      // canon reads ride the ["series"] family (HeyDeer H5) — a carried
      // series_id/series_volume (a clear rides both) stales them, a
      // plain metadata edit never reaches the canvas.
      if ("series_id" in variables || "series_volume" in variables) {
        void queryClient.invalidateQueries({ queryKey: ["series"] });
      }
    },
  });
}


/** The atelier's profile write (the settings capability's row): the locale
 *  is ALWAYS carried — the hook's own parameter contract, not an API rule,
 *  kept deliberately for the #933 callers — so the caller hands the stored
 *  one through unchanged; the profile fields ride only when carried (a
 *  carried null clears). The settings row and the activity aggregate
 *  refetch: the chrome's user block reads the name, the ring and the banner
 *  read the goal. */
export function useUpdateSettings(): UseMutationResult<
  void,
  Error,
  { locale: string | null; authorName?: string | null; dailyGoalWords?: number | null }
> {
  return useMutation({
    mutationFn: async ({ locale, authorName, dailyGoalWords }) => {
      const body: { locale: string | null; author_name?: string | null; daily_goal_words?: number | null } = { locale };
      if (authorName !== undefined) body.author_name = authorName;
      if (dailyGoalWords !== undefined) body.daily_goal_words = dailyGoalWords;
      const { response } = await client.PATCH("/api/settings", { body });
      if (!response.ok) throw refused("settings update refused", response.status);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
    },
  });
}
