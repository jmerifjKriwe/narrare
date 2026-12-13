/**
 * Query invalidation doors, split out of query.ts: chapter-scene and
 * manuscript-planning cache invalidation.
 */

import { queryClient } from "./queryCore";


/** The chapter-scene key the fan-out caches under and the save invalidates. */
export function chapterScenesKey(chapterId: string): readonly unknown[] {
  return ["planning", "scenes", chapterId];
}


/**
 * Invalidate one chapter's scene aggregate — the seam the aggregate save
 * writes through (W6 Task 4's drill-in): a saved aggregate settles and
 * the chapter's own key goes stale, exactly the chapter the write touched
 * and none of its siblings. The timeline's counters and the causality
 * strip refetch through their own standing queries.
 */
export function invalidateChapterScenes(chapterId: string): void {
  void queryClient.invalidateQueries({ queryKey: chapterScenesKey(chapterId) });
}


/**
 * Invalidate the planning reads a manuscript edit moves: the touched
 * chapter's scene aggregate and the novel's storyboard. Writing's workspace
 * owns its own `["scenes", chapterId]` keys; the planning aggregate and the
 * board live under the shell's planning keys (`["planning", "scenes",
 * chapterId]`, `["planning", "storyboard", novelId]`), so this seam is the
 * one place a capability may name them (rule 1: the key is the coordination,
 * never an import). Every manuscript write that adds, removes, reorders or
 * retitles a chapter or scene calls it, so returning to planning never serves
 * an aggregate from before the edit. A chapter the write did not name (a new
 * chapter, a chapter order move) refreshes the board alone.
 */
export function invalidateManuscriptPlanningReads(
  novelId: string,
  chapterId?: string,
): void {
  if (chapterId !== undefined) invalidateChapterScenes(chapterId);
  void queryClient.invalidateQueries({ queryKey: ["planning", "storyboard", novelId] });
}


/** D8's canon rule, seen from the shelf: every knowledge write that
 *  changes what the export archive carries advances the novel's
 *  `updated_at` on the server, and the shelf's last-touched hero and the
 *  export warning read that column — through this cache's 30 s
 *  staleTime unless the canon-writing mutations invalidate the key
 *  themselves, which would leave the rule unobservable for half a
 *  minute. The `["novels"]` prefix also covers `["novels", id]`, so the
 *  workbench's own novel row refreshes with the shelf.
 *
 *  The atelier's activity aggregate rides the same family (Task 10): a
 *  chapter write moves the day's words, and the banner must not wait out
 *  the staleTime to show it — the workspace wave's save hook joins this
 *  door. Every shelf write asks both keys; the writes that cannot move
 *  words (archive, export, a knowledge edit) pay one small extra GET so
 *  the family stays one seam instead of a rule scattered per mutation. */
export function invalidateNovelShelf(): void {
  void queryClient.invalidateQueries({ queryKey: ["novels"] });
  void queryClient.invalidateQueries({ queryKey: ["activity"] });
}
