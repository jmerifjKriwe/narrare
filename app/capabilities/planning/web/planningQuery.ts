/**
 * Planning's query hooks, split out of the shell hub along the capability
 * boundary (#1261): the timeline and storyboard reads and writes and the
 * chapter-scene aggregate save this capability's surfaces mount. The shell
 * module (`web/lib/query.ts`) keeps the chapter-scene key and its
 * invalidation seams, which writing's manuscript writes cross.
 */

import {
  useMutation,
  useQueries,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import {
  client,
  type Chapter,
  type RemapRead,
  type SceneAggregate,
  type SceneUpsert,
  type Storyboard,
  type StoryboardChapter,
  type TimelineEvent,
  type TimelineEventCreate,
  type TimelineEventUpdate,
} from "@shell/lib/api/client";
import { queryClient, refused, chapterScenesKey, invalidateChapterScenes } from "@shell/lib/query";

// --- The planning reads and writes (W6 Task 3) -----------------------------

/**
 * The novel's timeline events in the server's manual order — positioned
 * rows first, unordered (null position) last, creation order breaking
 * ties — cached under the planning capability's own key. The chronology
 * page is the reader; the write family below invalidates the key on
 * settling, so the page refetches the server's truth after every write.
 * An answer that is not ok throws, so the cache holds either the list or
 * the failure — never an invented empty timeline.
 */
export function useTimelineEvents(novelId: string): UseQueryResult<TimelineEvent[]> {
  return useQuery({
    queryKey: ["planning", "timeline", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/planning/novels/{novel_id}/timeline-events",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok) throw refused("timeline events unavailable", response, error);
      return data ?? [];
    },
  });
}

/** The fields an event edit may carry: only these reach the PUT body, and
 *  only the ones the writer dirtied — the client's mirror of the server's
 *  `model_fields_set` contract. `chapter_id` and `position` are
 *  present-and-nullable: a carried `null` clears the link or the order,
 *  an absent field leaves the stored row alone. */
export type TimelineEventChanges = {
  title?: string;
  description?: string;
  date_label?: string;
  character_names?: string[];
  chapter_id?: string | null;
  position?: number | null;
};

/** Invalidate the novel's timeline list — the three writes' shared settle. */
function invalidateTimeline(novelId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["planning", "timeline", novelId] });
}

/**
 * Creating an event: the POST body carries the whole row's writer fields,
 * no timestamps (those are the server's own). A refusal carries status
 * and detail — a 422 names the blank title or the chapter link the novel
 * does not hold, and the dialog shows those words on the field it owns.
 * Settling (not only success) invalidates the list key: a refused write
 * leaves the page holding the server's truth, whatever raced it.
 */
export function useCreateTimelineEvent(
  novelId: string,
): UseMutationResult<TimelineEvent, Error, TimelineEventCreate> {
  return useMutation({
    mutationFn: async (input: TimelineEventCreate) => {
      const { data, error, response } = await client.POST(
        "/api/planning/novels/{novel_id}/timeline-events",
        { params: { path: { novel_id: novelId } }, body: input },
      );
      if (!response.ok || !data) {
        throw refused("event create refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateTimeline(novelId);
    },
  });
}

/**
 * Editing an event: only the carried fields are the change (the partial-
 * update contract — see `TimelineEventChanges`), so the caller sends only
 * what the writer dirtied. The body crosses the generated type's boundary
 * with one cast: openapi-typesafe types the schema's defaulted fields
 * (description, date_label, character_names) as required, while the
 * server's `exclude_unset` honors their absence — the same one-cast rule
 * the export blob and the upload form carry. A refusal carries status
 * and detail (the blank title, the unknown chapter link).
 */
export function useUpdateTimelineEvent(
  novelId: string,
): UseMutationResult<TimelineEvent, Error, { eventId: string; changes: TimelineEventChanges }> {
  return useMutation({
    mutationFn: async (input: { eventId: string; changes: TimelineEventChanges }) => {
      const { data, error, response } = await client.PUT(
        "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
        {
          params: { path: { novel_id: novelId, event_id: input.eventId } },
          body: input.changes as TimelineEventUpdate,
        },
      );
      if (!response.ok || !data) {
        throw refused("event update refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateTimeline(novelId);
    },
  });
}

/**
 * Deleting an event: the 204 route, nothing to return. Settling (not only
 * success) invalidates the list key — a 404 means the row is already gone
 * (another tab's delete won the race), and the refetch is what removes the
 * card a second delete would have acted on.
 */
export function useDeleteTimelineEvent(
  novelId: string,
): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (eventId: string) => {
      const { error, response } = await client.DELETE(
        "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
        { params: { path: { novel_id: novelId, event_id: eventId } } },
      );
      if (!response.ok) throw refused("event delete refused", response, error);
    },
    onSettled: () => {
      invalidateTimeline(novelId);
    },
  });
}

/**
 * The novel's scenes, one chapter at a time (W6's fan-out ruling): there
 * is no bulk endpoint and none is built, so the hook reads each chapter's
 * aggregate through the query seam — parallel `useQueries`, each cached
 * under its own per-chapter key so the aggregate save's invalidation
 * reaches exactly the chapter it touched. A novel's chapter count
 * (dozens, local-first single user) makes this honest. The combined
 * answer is the whole fan or nothing: `data` stands only when every
 * chapter answered, `isError` when any one failed — the timeline's
 * status counters never sum a half-current novel. The combined shape is
 * the plan-pinned `UseQueryResult<SceneAggregate[]>` (one documented
 * boundary cast — `combine` returns the caller's own fields, not
 * TanStack's per-query object).
 */
export function useNovelScenes(
  chapters: readonly Chapter[],
): UseQueryResult<SceneAggregate[]> {
  return useQueries({
    queries: chapters.map((chapter) => ({
      queryKey: chapterScenesKey(chapter.id),
      queryFn: async () => {
        const { data, error, response } = await client.GET(
          "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
          {
            params: { path: { novel_id: chapter.novel_id, chapter_id: chapter.id } },
          },
        );
        if (!response.ok || !data) {
          throw refused("scenes unavailable", response, error);
        }
        return data;
      },
    })),
    combine: (results) =>
      ({
        data: results.every((result) => result.data !== undefined)
          ? results.map((result) => result.data)
          : undefined,
        error: results.find((result) => result.isError)?.error ?? null,
        isError: results.some((result) => result.isError),
        isPending: results.some((result) => result.isPending),
        isSuccess: results.every((result) => result.isSuccess),
        refetch: () => Promise.all(results.map((result) => result.refetch())),
      }) as unknown as UseQueryResult<SceneAggregate[]>,
  });
}

// --- The storyboard reads and writes (W6 Task 4) ----------------------------

/**
 * The novel's storyboard — the same read the writing capability's tension
 * card makes through its own hook, on the SAME key (`["planning",
 * "storyboard", novelId]`), so the two surfaces share one cache entry and
 * every write below refreshes both (rule 1: the coordination is the key,
 * never an import). An answer that is not ok throws, so the cache holds
 * either the board or the failure — never an invented empty storyboard.
 */
export function useStoryboard(novelId: string): UseQueryResult<Storyboard> {
  return useQuery({
    queryKey: ["planning", "storyboard", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/planning/novels/{novel_id}/storyboard",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok || !data) throw refused("storyboard unavailable", response, error);
      return data;
    },
  });
}

/** Invalidate the novel's board — the storyboard writes' shared settle. */
function invalidateStoryboard(novelId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["planning", "storyboard", novelId] });
}

/**
 * Moving one chapter to a stage of the current structure. The PUT answers
 * the assignment; a refusal carries status and detail — a 422 names the
 * unknown chapter or the stage key outside the structure, and the board's
 * refetch (the settle) is what returns the card to its true column.
 */
export function useSetChapterStage(
  novelId: string,
): UseMutationResult<StoryboardChapter, Error, { chapterId: string; stageKey: string }> {
  return useMutation({
    mutationFn: async (input: { chapterId: string; stageKey: string }) => {
      const { data, error, response } = await client.PUT(
        "/api/planning/novels/{novel_id}/chapters/{chapter_id}/stage",
        {
          params: { path: { novel_id: novelId, chapter_id: input.chapterId } },
          body: { stage_key: input.stageKey },
        },
      );
      if (!response.ok || !data) {
        throw refused("stage assignment refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateStoryboard(novelId);
    },
  });
}

/**
 * The remap, both steps of the server's own contract: `confirm: false`
 * previews the mapping without writing a row, `confirm: true` writes the
 * assignments plus the novel setting in one transaction — exactly the
 * previewed mapping. A preview settles without invalidating anything
 * (nothing moved); a confirm invalidates the board. A refusal carries
 * status and detail — a 422 names the structure id the registry does not
 * know (`unknown structure: …`), the face Review Focus 2 pins.
 */
export function useRemapStoryboard(
  novelId: string,
): UseMutationResult<RemapRead, Error, { structureId: string; confirm: boolean }> {
  return useMutation({
    mutationFn: async (input: { structureId: string; confirm: boolean }) => {
      const { data, error, response } = await client.POST("/api/planning/novels/{novel_id}/remap", {
        params: { path: { novel_id: novelId } },
        body: { structure_id: input.structureId, confirm: input.confirm },
      });
      if (!response.ok || !data) {
        throw refused("remap refused", response, error);
      }
      return data;
    },
    onSuccess: (_data, input) => {
      if (input.confirm) invalidateStoryboard(novelId);
    },
  });
}

/**
 * The stale-aggregate answer: the save carries the editor's snapshot as the
 * PUT's `expected_version`, so the server refuses a moved stamp with a 409
 * carrying its current copy — the compare-and-swap the residual GET→PUT
 * window needs (#930). The client still re-reads first, so the face usually
 * stands before any PUT crosses; a write that lands between the pre-read
 * and the PUT meets the server's own compare and answers this same error.
 * The face offers the fresh load or the honest overwrite; `overwrite: true`
 * on the retry is the writer naming last-writer-wins with open eyes, and it
 * sends no `expected_version`.
 */
export class SceneVersionConflict extends Error {
  constructor(readonly server: SceneAggregate) {
    super("the chapter's scenes changed elsewhere");
  }
}

/** The fields of one scene the aggregate PUT carries: the whole list, in
 *  its new order — ids the client mints for new scenes, positions implied
 *  by the array (the server renumbers 1..N). The beats are the editor's
 *  own guarantee (the schema's generated optional reads as the server's
 *  default empty list; the working copy never carries `undefined`). */
export type SceneDraft = Omit<SceneUpsert, "beats"> & { beats: string[] };

/**
 * Saving a chapter's whole scene list. The mutation is the version-stamp
 * contract's one door: unless `overwrite`, the chapter is re-read first
 * and a pre-read that cannot answer (an outage, an unusable body)
 * refuses the save as the loss-free error it is — no PUT may cross on a
 * version check that never ran. A stamp that moved under the editor's
 * snapshot refuses as `SceneVersionConflict`, and the server's fresh
 * copy seeds the chapter's standing entry at once — the dock reads the
 * truth behind the face without waiting for the settle's refetch, the
 * same seeding the PUT's own answer performs. The PUT carries the same
 * snapshot as `expected_version`; a write that lands in the window between
 * the pre-read and the PUT answers 409 with the server's own copy, which
 * seeds the entry the same way. The PUT answers the persisted aggregate.
 * Settling invalidates the chapter's own scenes key (the fan's entry — the
 * plan's named seam), the board (the sync statuses derive from the scenes)
 * and the chapters list (the save advances the chapter's stamp, and the
 * workspace's last-edited rule reads it). A refusal carries status and
 * detail — a 422 names the doubled id, the doubled scene link, the id owned
 * elsewhere, the unknown written scene id, the scene already planned in
 * another chapter, or the status outside the lifecycle.
 */
export function useSaveChapterScenes(
  novelId: string,
): UseMutationResult<
  SceneAggregate,
  Error,
  { chapterId: string; scenes: readonly SceneDraft[]; expectedVersion: string; overwrite?: boolean }
> {
  return useMutation({
    mutationFn: async (input: {
      chapterId: string;
      scenes: readonly SceneDraft[];
      expectedVersion: string;
      overwrite?: boolean;
    }) => {
      if (!input.overwrite) {
        const { data, error, response } = await client.GET(
          "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
          { params: { path: { novel_id: novelId, chapter_id: input.chapterId } } },
        );
        // The pre-read must ANSWER before any PUT crosses: falling
        // through on a broken read would name last-writer-wins for a
        // writer who never chose it.
        if (!response.ok || data === undefined) {
          throw refused("scene aggregate pre-read refused", response, error);
        }
        if (data.version_updated_at !== input.expectedVersion) {
          // The server's copy is the answer the conflict face shows — and
          // it seeds the fan's entry at once, so the dock reads the fresh
          // rows behind the face without waiting for the settle's
          // refetch; the standing entry still re-asks to confirm.
          queryClient.setQueryData(chapterScenesKey(input.chapterId), data);
          invalidateChapterScenes(input.chapterId);
          throw new SceneVersionConflict(data);
        }
      }
      const { data, error, response } = await client.PUT(
        "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
        {
          params: { path: { novel_id: novelId, chapter_id: input.chapterId } },
          body: {
            scenes: [...input.scenes],
            // The overwrite names last-writer-wins by sending no stamp; the
            // guarded save carries the snapshot the pre-read just proved.
            ...(input.overwrite ? {} : { expected_version: input.expectedVersion }),
          },
        },
      );
      if (response.status === 409 && typeof error === "object" && error !== null && "aggregate" in error && error.aggregate) {
        // The write landed between the pre-read and the PUT: the server's
        // own compare refused it, and its copy is the answer the face shows.
        const aggregate = error.aggregate;
        queryClient.setQueryData(chapterScenesKey(input.chapterId), aggregate);
        invalidateChapterScenes(input.chapterId);
        throw new SceneVersionConflict(aggregate);
      }
      if (!response.ok || !data) {
        throw refused("scene aggregate refused", response, error);
      }
      return data;
    },
    onSuccess: (answer, input) => {
      // The PUT's own answer seeds the fan's entry at once: without it the
      // snapshot could re-pin the pre-save stamp in the window before the
      // settle's refetch lands, and an immediate second save would refuse
      // as a conflict the write itself caused.
      queryClient.setQueryData(chapterScenesKey(input.chapterId), answer);
    },
    onSettled: (_data, _error, input) => {
      invalidateChapterScenes(input.chapterId);
      invalidateStoryboard(novelId);
      void queryClient.invalidateQueries({ queryKey: ["chapters", novelId] });
    },
  });
}
