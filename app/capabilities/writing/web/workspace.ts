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
import { client, type Novel, type NovelChanges, type Series } from "@shell/lib/api/client";
import { queryClient } from "@shell/lib/query";
import { refused } from "./structure";

export { sceneTitle, orderedSceneEntries, lastEditedEntry, sceneCodeNumbers, tensionCodes, stageTitleKey } from "./sceneTree";
export type { SceneEntry, TensionCode } from "./sceneTree";
export { useChapterScenes, invalidateStructureReads, invalidateSceneReads, invalidateSceneVersionReads, useStoryboardQuery, scenesByChapterFrom, movedIds, rowsInOrder, useCreateChapter, useCreateScene, useUpdateChapter, useUpdateScene, useDeleteChapter, useDeleteScene, useSplitScene, useUndoSplit, splitScenesInCache, undoSplitScenesInCache, useReorderChapters, useReorderScenes } from "./structure";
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


/** The novel PATCH: the carried fields alone are the change (the server's
 *  `model_fields_set` contract). The novels family refetches — the shelf's
 *  pills, the hero's series line, the identity card and the running head
 *  all read the changed row. */
export function useUpdateNovel(novelId: string): UseMutationResult<Novel, Error, NovelChanges> {
  return useMutation({
    mutationFn: async (changes: NovelChanges) => {
      const { data, response } = await client.PATCH("/api/writing/novels/{novel_id}", {
        params: { path: { novel_id: novelId } },
        body: changes,
      });
      if (!response.ok || !data) throw refused("novel update refused", response.status);
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["novels"] });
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
