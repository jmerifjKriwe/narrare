/**
 * The novel and chapter queries, split out of query.ts.
 */

import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { client, type Chapter, type Novel } from "./api/client";
import { refused } from "./queryCore";


/**
 * The chrome's active book (W4 Task 10): the latest-edited unarchived novel
 * — the shelf hero's own rule, read here because the shell owns the chrome
 * and a capability's module never crosses into it (rule 1). The two homes
 * state the same rule: parsed instants, strict comparison, ties keep the
 * first row, archived books never lead. The workspace route (Task 11) will
 * resolve the active book from its own param; until it lands, the rail's
 * switcher and the topbar read this choice.
 */
export function activeNovelFallback(novels: readonly Novel[]): Novel | null {
  let active: Novel | null = null;
  for (const novel of novels) {
    if (novel.archived_at != null) continue;
    if (active === null || Date.parse(novel.updated_at) > Date.parse(active.updated_at)) {
      active = novel;
    }
  }
  return active;
}


/**
 * The library list, cached under the writing capability's `["novels"]`
 * prefix with the archive question in the key: the shelf's „Archiv
 * einbeziehen" toggle is a real refetch (`include_archived`), not a client
 * hide — the default ask keeps its bare shape (false is the server's own
 * default), the widened ask carries the parameter. The writes' prefix
 * invalidation reaches both answers. While the toggle's ask is in flight
 * the previous list stands (`keepPreviousData`) — widening or narrowing
 * the population never flashes the skeleton over the shelf it changes.
 * An answer that is not ok throws, so the cache holds either the list or
 * the failure — never a half-current list.
 */
export function useNovelsQuery(includeArchived = false): UseQueryResult<Novel[]> {
  return useQuery({
    queryKey: ["novels", { include_archived: includeArchived }],
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const { data, error, response } = includeArchived
        ? await client.GET("/api/writing/novels", {
            params: { query: { include_archived: true } },
          })
        : await client.GET("/api/writing/novels");
      if (!response.ok) throw refused("novels unavailable", response, error);
      return data ?? [];
    },
  });
}


/**
 * One novel's row, cached under `["novels", novelId]` beside the shelf's
 * list: the workbench's heading reads the row, and the write paths
 * invalidate the `["novels"]` prefix — one invalidation keeps the row and
 * the list honest together. An answer that is not ok throws, so the cache
 * holds either the row or the failure — a 404 is never an empty book.
 */
export function useNovelQuery(novelId: string): UseQueryResult<Novel> {
  return useQuery({
    queryKey: ["novels", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/writing/novels/{novel_id}", {
        params: { path: { novel_id: novelId } },
      });
      if (!response.ok || !data) {
        // The status rides the throw (the accept-suggestion precedent): a
        // 404 is the one failure the workbench answers with a navigation —
        // the book was deleted elsewhere — so the machine-readable fact
        // must survive the query boundary.
        throw refused("novel unavailable", response, error);
      }
      return data;
    },
  });
}


/**
 * A novel's chapters in position order, cached under `["chapters", novelId]`.
 * The workbench's rail and editor read the list here, and the write paths
 * refresh the key: a created chapter invalidates it outright; a settled save
 * patches the saved body into the cached array first, then asks the key to
 * refetch — the patch holds the page's ground while the ask is outstanding,
 * and every view of the key still refetches from the rows that changed. An
 * answer that is not ok throws, so the cache holds either the list or the
 * failure — never a half-current list.
 */
export function useChaptersQuery(novelId: string): UseQueryResult<Chapter[]> {
  return useQuery({
    queryKey: ["chapters", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/novels/{novel_id}/chapters",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok) throw refused("chapters unavailable", response, error);
      return data ?? [];
    },
  });
}


/**
 * The chapter last written in, by the server's `updated_at` — the
 * workbench's param-less choice and the dock panels' fallback, read from
 * one cached list so both surfaces answer the same question. Compared as
 * parsed instants, because two ISO strings with different timezone offsets
 * do not order as their moments do. Strict comparison: on equal instants
 * the first row keeps the lead, and the list is in position order, so the
 * choice stays deterministic even when two chapters tie.
 */
export function activeChapterFallback(chapters: Chapter[]): string | null {
  return (
    chapters.reduce<Chapter | null>(
      (best, chapter) =>
        best === null || Date.parse(chapter.updated_at) > Date.parse(best.updated_at)
          ? chapter
          : best,
      null,
    )?.id ?? null
  );
}
