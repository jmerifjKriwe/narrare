import {
  keepPreviousData,
  QueryClient,
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { useCallback } from "react";
import {
  client,
  type AssistantSession,
  type AssistantSessionCreate,
  type AssistantSessionRead,
  type AssistantSessionSummary,
  type AssistantTurnCreate,
  type AssistantTurnReadback,
  type Chapter,
  type Entity,
  type Finding,
  type Hit,
  type KnowledgeDocument,
  type Novel,
  type Relation,
} from "./api/client";
import { ApiError, wireCode } from "./api/errors";
import { applyTheme, type Theme } from "./theme";
/**
 * The one query client. `retry: false` because the backend is a local
 * service: it is either up or the page reports the outage itself, and a
 * retry only delays that report. `staleTime: 30_000` because an answer is
 * recent enough for half a minute, so a remount reads the cache instead of
 * asking again.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: 30_000,
    },
  },
});

/**
 * One request refusal, whichever call met it: the response's status, the
 * body's stable code and its detail, so a face can name the failure in the
 * reader's language instead of echoing the wire's English.
 */
export function refused(what: string, response: Response, error?: unknown): ApiError {
  return new ApiError(what, {
    status: response.status,
    code: wireCode(error),
    detail: (error as { detail?: unknown } | null | undefined)?.detail,
  });
}

/**
 * The wire's settings payload, as both reads see it. One shape for the
 * tolerant chrome read, the strict settings read and the floor's direct ask,
 * so a field added to the row is added here once.
 */
export type SettingsPayload = {
  locale?: string | null;
  theme?: string | null;
  author_name?: string | null;
  daily_goal_words?: number | null;
  update_check_interval_days?: number | null;
  email?: string | null;
  author_typology?: string | null;
  dramatic_form?: string | null;
  ai_role?: string | null;
  canon_strictness?: number | null;
};

/**
 * The stored settings row, as `{ locale, theme, author_name, daily_goal_words,
 * email, author_typology, dramatic_form, ai_role, canon_strictness }` — the
 * same contract the boot effect in the
 * shell used to own: an answer carries the row's choices, an unreachable
 * service resolves to `null`s, and the browser's language and the system's
 * colour scheme decide from there. The outage is an answer, not an error
 * state, so no consumer needs a fallback branch of its own. The profile's
 * fields (W4 Tasks 10/19) ride the same read: the chrome's user block
 * names `author_name`, falling back to the row's `email` label, and the
 * book-settings atelier section edits the name and the daily goal — the
 * settings capability owns the user row. The atelier's four wizard
 * defaults (#905) ride the same row: they are user scope, the explicit
 * source a new book inherits from, and `null` is the honest unset.
 */
export type SettingsRow = {
  locale: string | null;
  theme: string | null;
  author_name: string | null;
  daily_goal_words: number | null;
  email: string | null;
  author_typology: string | null;
  dramatic_form: string | null;
  ai_role: string | null;
  canon_strictness: number | null;
};

/** The settings surface's row: the chrome's fields plus the update check. */
export type SettingsReadRow = SettingsRow & {
  update_check_interval_days: number | null;
};

/** The outage's answer: the nulls the boot gate opens on. */
function emptySettingsRow(): SettingsRow {
  return {
    locale: null,
    theme: null,
    author_name: null,
    daily_goal_words: null,
    email: null,
    author_typology: null,
    dramatic_form: null,
    ai_role: null,
    canon_strictness: null,
  };
}

/** The tolerant read's success shape, from any settings payload. */
export function settingsRow(data: SettingsPayload | undefined): SettingsRow {
  return {
    locale: data?.locale ?? null,
    theme: data?.theme ?? null,
    author_name: data?.author_name ?? null,
    daily_goal_words: data?.daily_goal_words ?? null,
    email: data?.email ?? null,
    author_typology: data?.author_typology ?? null,
    dramatic_form: data?.dramatic_form ?? null,
    ai_role: data?.ai_role ?? null,
    canon_strictness: data?.canon_strictness ?? null,
  };
}

/** The strict read's success shape — the tolerant one plus the update check. */
export function settingsReadRow(data: SettingsPayload): SettingsReadRow {
  return {
    ...settingsRow(data),
    update_check_interval_days: data.update_check_interval_days ?? null,
  };
}

export function useSettingsQuery(): UseQueryResult<SettingsRow> {
  return useQuery({
    queryKey: ["settings"],
    // No refetch on window focus: a focus refetch while the service is down
    // would erase the values adopted at boot. The row changes only through
    // the switchers, which invalidate this key themselves.
    refetchOnWindowFocus: false,
    queryFn: async () => {
      // A refetch that fails may not erase the row the boot already adopted:
      // the outage's nulls are the answer only when nothing is cached. A
      // landed write's invalidation is the path that would otherwise turn the
      // page to the browser.
      const cached = queryClient.getQueryData<SettingsRow>(["settings"]);
      try {
        const { data, response } = await client.GET("/api/settings");
        if (!response.ok || !data) return cached ?? emptySettingsRow();
        return settingsRow(data);
      } catch {
        return cached ?? emptySettingsRow();
      }
    },
  });
}

/**
 * The settings surface's own read (W7 Task 3): the strict one. The chrome's
 * `useSettingsQuery` above answers an outage with nulls so the boot gate can
 * open — the right contract for the shell, and the wrong one for a settings
 * page, whose whole job is showing the row's truth: dressed-up nulls would
 * render the outage as an empty profile. This hook demands the answer — a
 * refusal or a dead service is an error, and the page answers with the
 * outage face and its retry. The key sits under the `["settings"]` prefix,
 * so every write's invalidation (the language contract's, the theme door's,
 * `useUpdateSettings`'s) refetches both reads together. `refetchOnWindowFocus`
 * rides the chrome read's reason: a focus refetch while the service is down
 * would erase the answers the form holds.
 */
export function useSettings(): UseQueryResult<SettingsReadRow> {
  return useQuery({
    queryKey: ["settings", "read"],
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/settings");
      if (!response.ok || !data) throw refused("settings unavailable", response, error);
      return settingsReadRow(data);
    },
  });
}

/**
 * The one theme write (W7 Task 3) — the rail's tri-state toggle and the
 * settings page's three appearance cards share this seam, so there is no
 * second mechanism: the choice paints at once (`applyTheme`, the mirror
 * its cache), PATCHes the theme's own door, and a refusal restores the prior
 * appearance — the exact discipline the rail's inline toggle rode before
 * the page needed the write too. The theme rides the chrome's tolerant read:
 * on an outage the chrome keeps its appearance and the toggle still answers.
 */
export function useTheme(): {
  theme: string | null;
  setTheme: (next: Theme | null) => Promise<void>;
} {
  const settings = useSettingsQuery();
  const theme = settings.data?.theme ?? null;
  const setTheme = useCallback(async (next: Theme | null) => {
    const previous = theme;
    applyTheme(next);
    try {
      const { error, response } = await client.PATCH("/api/settings/theme", {
        body: { theme: next },
      });
      if (!response.ok) throw refused("refused", response, error);
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    } catch {
      applyTheme(previous === "light" || previous === "dark" ? previous : null);
    }
  }, [theme]);
  return { theme, setTheme };
}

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

/**
 * The server-side filters of the entity list: an absent field is no
 * parameter, an empty search box means no `q`.
 */
export type EntityFilters = { type?: string; tag?: string; q?: string };

/**
 * The entity list's placeholder patience: the previous answer stays on
 * screen only while the ask is still the same novel's. A narrowed filter
 * must not blank the list it narrows, but a switch to another novel must
 * not carry the previous novel's rows across — they are selectable rows
 * with merge, edit and delete offered on them, so showing them for a
 * story they do not belong to is a lie the next click would carry out.
 * The key's third slot is the novel id
 * (`["knowledge", "entities", novelId, filters]`).
 */
export function sameNovelPlaceholder(novelId: string) {
  return <T>(
    previous: T | undefined,
    previousQuery: { queryKey: readonly unknown[] } | undefined,
  ): T | undefined => (previousQuery?.queryKey[2] === novelId ? previous : undefined);
}

/**
 * The novel's entities under the knowledge capability's key, narrowed by
 * the server's `type`/`tag`/`q` filters (the `q` tier is the trigram
 * search — a misspelt name still finds its row). The key carries the
 * filters, so every view of the list is cached under the question that
 * produced it; a caller keeping the unfiltered list beside a narrowed one
 * shares the cache when no filter is set, because the empty filters and
 * no filters are the same question. While a narrowed ask is in flight the
 * previous answer stays on screen — but only the same novel's (see
 * `sameNovelPlaceholder`). An answer that is not ok throws, so the cache
 * holds either the list or the failure — never a half-current list.
 */
export function useEntitiesQuery(
  novelId: string,
  filters: EntityFilters = {},
): UseQueryResult<Entity[]> {
  return useQuery({
    queryKey: ["knowledge", "entities", novelId, filters],
    placeholderData: sameNovelPlaceholder(novelId),
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/novels/{novel_id}/entities",
        {
          params: {
            path: { novel_id: novelId },
            query: {
              type: filters.type || undefined,
              tag: filters.tag || undefined,
              q: filters.q || undefined,
            },
          },
        },
      );
      if (!response.ok) throw refused("entities unavailable", response, error);
      return data ?? [];
    },
  });
}

/**
 * The novel's whole edge set, both directions, oldest first — the graph
 * canvas's read of the relations. The key carries the novel beside the
 * per-entity `["knowledge", "relations", entityId]` keys, so the edge
 * mutations' `["knowledge", "relations"]` prefix invalidation keeps this
 * cache honest too — an edge always has two ends, and the canvas holds
 * them all. No existing hook fits: the per-entity read would ask once
 * per node (N+1) where this endpoint answers once.
 */
export function useNovelRelationsQuery(novelId: string): UseQueryResult<Relation[]> {
  return useQuery({
    queryKey: ["knowledge", "relations", "novel", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/novels/{novel_id}/relations",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok) throw refused("novel relations unavailable", response, error);
      return data ?? [];
    },
  });
}

/**
 * The corpus's semantic search, one ask both doors share — today only the
 * sources archive's submitted box is wired (the dock's live box is still
 * undrawn); when it lands it will POST the same endpoint the same way, so
 * the ask already lives in one place. A refusal throws the ENRICHED shape —
 * status and detail ride the throw — because the doors share one cache
 * family (`["knowledge", "passages", …]`): an error one surface cached
 * replays on the other, and the 409 embedding-mismatch must name itself
 * there too, not wear the generic outage face.
 */
export async function searchCorpus(query: string): Promise<Hit[]> {
  const limit = 5; // the server's own default, pinned here by the request type
  const { data, error, response } = await client.POST("/api/knowledge/search", {
    body: { query, limit },
  });
  if (!response.ok) {
    throw refused("search unavailable", response, error);
  }
  return data ?? [];
}

/**
 * The library's documents (W5 Task 6), cached under `["knowledge",
 * "documents"]` — the key the delete mutation below invalidates, so the
 * sources archive's list refetches the server's truth after a delete.
 * Documents are the library's, never canon (D8): no novel id rides the
 * key, and no novel key goes stale on their account. An answer that is
 * not ok throws, so the cache holds either the list or the failure —
 * never a half-current archive.
 */
export function useDocumentsQuery(): UseQueryResult<KnowledgeDocument[]> {
  return useQuery({
    queryKey: ["knowledge", "documents"],
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/knowledge/documents");
      if (!response.ok) throw refused("documents unavailable", response, error);
      return data ?? [];
    },
  });
}

/** The pending findings queue: the contradictions the check filed, waiting
 *  for a decision. */
export function useFindingsQuery(novelId: string): UseQueryResult<Finding[]> {
  return useQuery({
    queryKey: ["knowledge", "findings", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/novels/{novel_id}/findings",
        { params: { path: { novel_id: novelId }, query: { status: "pending" } } },
      );
      if (!response.ok) throw refused("findings unavailable", response, error);
      return data ?? [];
    },
  });
}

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

// --- The assistant interview (W9 Task 10) ---------------------------------
//
// The knowledge graph page hosts the first assistant session; chat owns the
// wire. The key prefix is `["chat", …]`, so every read and every write of the
// substrate shares one family: the list (`["chat", "sessions", novelId, mode]`), one
// session's transcript and draft (`["chat", "session", sessionId]`), and the
// three mutations, each invalidating both on settle so a panel that was hidden
// while the model answered reads the reply when it returns.

/** The session read's coded refusal (`{"detail": {"code", "detail"}}`) as the
 *  panel names it. A transport failure has no HTTP answer and is the one
 *  provider failure the panel can only describe, never inspect. */
function assistantFailure(cause: unknown): ApiError {
  const failure = cause as {
    response?: Response;
    error?: { detail?: { code?: string; detail?: string } };
  };
  const response = failure?.response;
  if (response === undefined) {
    return new ApiError("assistant session failed", { code: "provider-error" });
  }
  const detail = failure?.error?.detail;
  return new ApiError("assistant session failed", {
    status: response.status,
    code: detail?.code ?? (response.status === 404 ? "not-found" : undefined),
    detail: detail?.detail,
  });
}

function invalidateAssistantSessions(): void {
  void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
  void queryClient.invalidateQueries({ queryKey: ["chat", "session"] });
}

/**
 * The novel's sessions of one mode: open first, then closed, newest first in
 * each state. The mode is required and rides the key and the wire alike, so
 * the interview's consumers (`knowledge.entity`) and the conversations list
 * (`chat.free`) never share a cache entry — the server filters, not the
 * face. A row carries the draft's name, never the proposal — opening a
 * session reads the transcript and the draft; a free conversation's row
 * carries its first question instead. The graph's door counts the open rows
 * here, and the panel's list groups them by the same `closed_at`.
 */
export function useAssistantSessionsQuery(
  novelId: string,
  mode: string,
): UseQueryResult<AssistantSessionSummary[]> {
  return useQuery({
    queryKey: ["chat", "sessions", novelId, mode],
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/chat/sessions", {
        params: { query: { novel_id: novelId, mode } },
      });
      if (!response.ok || !data) throw assistantFailure({ response, error });
      return data.items;
    },
  });
}

/**
 * One session with its transcript (oldest first) and its proposal. `null`
 * reads nothing — the chooser has no session yet. A 404 is the coded
 * `not-found` the panel hands back to the door; a closed row still reads, so
 * an ended interview keeps its transcript and its savable draft.
 */
export function useAssistantSessionQuery(
  sessionId: string | null,
): UseQueryResult<AssistantSession> {
  return useQuery({
    queryKey: ["chat", "session", sessionId],
    enabled: sessionId !== null,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/chat/sessions/{session_id}", {
        params: { path: { session_id: sessionId ?? "" } },
      });
      if (!response.ok || !data) throw assistantFailure({ response, error });
      return data;
    },
  });
}

/** Open one interview: the panel always sends its mode and the chosen type. */
export function useOpenAssistantSession(): UseMutationResult<
  AssistantSessionRead,
  ApiError,
  AssistantSessionCreate
> {
  return useMutation({
    mutationFn: async (body: AssistantSessionCreate) => {
      const result = await client
        .POST("/api/chat/sessions", { body })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}

/** One writer turn: the answer, the merged proposal and any suggestion. The
 *  panel's text lives in its own state, so a failed turn has lost nothing. */
export function useAssistantTurn(): UseMutationResult<
  AssistantTurnReadback,
  ApiError,
  { sessionId: string; body: AssistantTurnCreate }
> {
  return useMutation({
    mutationFn: async ({ sessionId, body }) => {
      const result = await client
        .POST("/api/chat/sessions/{session_id}/turns", {
          params: { path: { session_id: sessionId } },
          body,
        })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}

/** End an interview: idempotent, explicit and irreversible. The transcript
 *  stays readable and the proposal stays savable; only the door's count loses
 *  the row from the open group. */
export function useCloseAssistantSession(): UseMutationResult<
  AssistantSessionRead,
  ApiError,
  string
> {
  return useMutation({
    mutationFn: async (sessionId: string) => {
      const result = await client
        .POST("/api/chat/sessions/{session_id}/close", {
          params: { path: { session_id: sessionId } },
        })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}
