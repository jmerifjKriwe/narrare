/**
 * Knowledge's query hooks, split out of the shell hub along the capability
 * boundary (#1261): relations, suggestions, sources, findings writes and
 * the entity CRUD this capability's surfaces mount. The shell module
 * (`web/lib/query.ts`) keeps the query client, `refused`, the corpus
 * search seam and the reads more than one capability mounts.
 */

import { useEffect } from "react";
import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import type { components } from "@shell/lib/api/schema";
import {
  client,
  type Accept,
  type Entity,
  type EntityCreate,
  type Finding,
  type Hit,
  type Job,
  type KnowledgeDocument,
  type Relation,
  type Run,
  type RunDetail,
  type Suggestion,
  type VoiceProfile,
} from "@shell/lib/api/client";
import { ApiError, TransportError } from "@shell/lib/api/errors";
import { queryClient, refused, searchCorpus, invalidateNovelShelf } from "@shell/lib/query";
import type { OperationId } from "@shell/lib/operations";

/**
 * A durable job's row (spec §9 D10): the UI polls the state, never a
 * connection to the work. The poll lives here as the one place that knows a
 * queued or running row is still provisional — `refetchInterval` answers a
 * second while the work is outstanding and `false` on done or failed, so
 * the polling stops exactly when the row stops moving. No timer outlives
 * the answer, whatever surface mounted this query.
 *
 * `null` disables the query: a dock with no job enqueued asks nothing.
 */
export function useJobQuery(jobId: string | null): UseQueryResult<Job> {
  return useQuery({
    queryKey: ["jobs", jobId],
    enabled: jobId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 1000 : false;
    },
    queryFn: async () => {
      if (jobId === null) throw new ApiError("no job to poll");
      const { data, error, response } = await client.GET("/api/jobs/{job_id}", {
        params: { path: { job_id: jobId } },
      });
      if (!response.ok || !data) {
        // The status rides the throw (the novel read's precedent): a
        // 404 is the one poll failure a lane answers by clearing itself
        // — the job row was destroyed elsewhere — so the
        // machine-readable fact must survive the query boundary. A
        // network failure throws before this line and carries no
        // status, which is its own honest answer.
        throw refused("job unavailable", response, error);
      }
      return data;
    },
  });
}


export type OperationAvailability = components["schemas"]["AvailabilityRead"];

export function operationAvailabilityKey(operationId: OperationId, novelId: string) {
  return ["operations", operationId, "availability", novelId] as const;
}

/**
 * Whether an operation can run for the open novel, asked before the click
 * (U2): one read-only route over the generated registry, the mounted binding
 * and the user-scoped novel. The key carries the novel and operation, so a
 * late answer for the previous novel never reaches the next one; the query
 * asks again on mount, on window focus and whenever the AI switch's
 * invalidation reaches the ["operations"] family.
 */
export function useOperationAvailability(operationId: OperationId, novelId: string) {
  const query = useQuery({
    queryKey: operationAvailabilityKey(operationId, novelId),
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/operations/{operation_id}/availability",
        {
          params: {
            path: { operation_id: operationId },
            query: { novel_id: novelId },
          },
        },
      );
      if (!response.ok || !data) {
        throw refused("availability unavailable", response, error);
      }
      return data;
    },
    refetchOnMount: "always",
    refetchOnWindowFocus: "always",
  });
  const { refetch } = query;
  useEffect(() => {
    const onFocus = () => {
      void refetch();
    };
    window.addEventListener("focus", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
    };
  }, [refetch]);
  return query;
}

/**
 * One entity's relations, both directions, oldest first — the card's and
 * the edit dialog's shared view of the edges. The key carries the entity,
 * so the two surfaces read one cache and a change invalidates both.
 */
export function useEntityRelationsQuery(entityId: string): UseQueryResult<Relation[]> {
  return useQuery({
    queryKey: ["knowledge", "relations", entityId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/entities/{entity_id}/relations",
        { params: { path: { entity_id: entityId } } },
      );
      if (!response.ok) throw refused("relations unavailable", response, error);
      return data ?? [];
    },
  });
}

/** The input of a relation add: the edge's end, its type, an optional note.
 *  A `null` note is the no-note state — an empty or whitespace note is
 *  dropped before the create (the field is sent absent), never stored as a
 *  note called "". */
export type RelationInput = {
  entityId: string;
  toEntityId: string;
  relationType: string;
  note?: string | null;
};

/** The fields a relation edit may carry: the ends are immutable. */
export type RelationChanges = { relationType?: string; note?: string | null };

/**
 * The three edge changes. Each invalidates the whole relations prefix on
 * settling — not only on success: a 404 means the edge is already gone
 * (another correction won the race), and the refetch is what makes the
 * rows follow a list that no longer holds it. The prefix, not the
 * mutating end's key, because an edge always has two ends: the other
 * end's card reads the same cache and must not wear the old graph until
 * its answer's freshness runs out.
 */
export function useAddRelation(): UseMutationResult<Relation, Error, RelationInput> {
  return useMutation({
    mutationFn: async (input: RelationInput) => {
      const note = input.note?.trim() ? input.note : undefined;
      const { data, error, response } = await client.POST(
        "/api/knowledge/entities/{entity_id}/relations",
        {
          params: { path: { entity_id: input.entityId } },
          body: {
            to_entity_id: input.toEntityId,
            relation_type: input.relationType,
            ...(note !== undefined ? { note } : {}),
          },
        },
      );
      if (!response.ok || !data) {
        // The refusal's status rides the throw (the accept path's carry):
        // a 409 is a duplicate the dialog names in its own words, not an
        // outage, so the machine-readable status must survive the mutation
        // boundary.
        throw refused("add relation refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

export function useUpdateRelation(): UseMutationResult<
  Relation,
  Error,
  { relationId: string } & RelationChanges
> {
  return useMutation({
    mutationFn: async (input: { relationId: string } & RelationChanges) => {
      const relationType = input.relationType;
      const note = input.note;
      const { data, error, response } = await client.PATCH(
        "/api/knowledge/relations/{relation_id}",
        {
          params: { path: { relation_id: input.relationId } },
          body: {
            ...(relationType !== undefined ? { relation_type: relationType } : {}),
            ...(note !== undefined ? { note } : {}),
          },
        },
      );
      if (!response.ok || !data) {
        // The add path's carry: the status rides the throw, so a 409 can
        // be named as the duplicate it is, not as an outage.
        throw refused("relation update refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

export function useDeleteRelation(): UseMutationResult<void, Error, { relationId: string }> {
  return useMutation({
    mutationFn: async (input: { relationId: string }) => {
      const { error, response } = await client.DELETE("/api/knowledge/relations/{relation_id}", {
        params: { path: { relation_id: input.relationId } },
      });
      if (!response.ok) throw refused("relation delete refused", response, error);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

/** The pending review queue: the suggestions waiting for a decision. */
export function usePendingSuggestionsQuery(novelId: string): UseQueryResult<Suggestion[]> {
  return useQuery({
    queryKey: ["knowledge", "suggestions", novelId],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/novels/{novel_id}/suggestions",
        { params: { path: { novel_id: novelId }, query: { status: "pending" } } },
      );
      if (!response.ok) throw refused("suggestions unavailable", response, error);
      return data ?? [];
    },
  });
}

/**
 * The analysis kinds the run history filters by: the literals the runs
 * were recorded under (prompts.py's CONSISTENCY_KEY / EXTRACTION_KEY).
 * `all` sends no analysis parameter — the unfiltered list.
 */
export const RUN_ANALYSES = {
  all: null,
  check: "knowledge.check-consistency",
  extraction: "knowledge.extract-entities",
} as const;

/** One analysis's computed preview plan: calls, retry frame, cost and slices. */
export type AnalysisPlan = components["schemas"]["AnalysisPlanRead"];

/**
 * The consistency check's read-only preview. The dock keeps it click-driven
 * (``enabled: false`` and a manual ``refetch``) so a trigger asks the
 * preview before enqueueing; the hook still disables when the novel is
 * absent. The key lives under the shared ``["knowledge", "plan", …]`` family.
 */
export function useConsistencyPlanQuery(
  novelId: string | null,
  enabled = true,
): UseQueryResult<AnalysisPlan> {
  return useQuery({
    queryKey: ["knowledge", "plan", "consistency", novelId],
    enabled: novelId !== null && enabled,
    queryFn: async () => {
      if (novelId === null) throw new ApiError("no novel selected");
      const { data, error, response } = await client.GET(
        "/api/knowledge/consistency/{novel_id}/plan",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok || !data) throw refused("consistency plan unavailable", response, error);
      return data;
    },
  });
}

function extractionPlanKey(novelId: string, chapterId: string) {
  return ["knowledge", "plan", "extraction", novelId, chapterId] as const;
}

async function requestExtractionPlan(novelId: string, chapterId: string): Promise<AnalysisPlan> {
  const { data, error, response } = await client.GET(
    "/api/knowledge/extraction/{novel_id}/plan",
    {
      params: { path: { novel_id: novelId }, query: { chapter_id: chapterId } },
    },
  );
  if (!response.ok || !data) throw refused("extraction plan unavailable", response, error);
  return data;
}

/**
 * One chapter's explicit fresh extraction preview: the stale-confirmation
 * retry's replacement plan is bound to the chapter the writer confirmed, not
 * whatever chapter happens to be active now. `staleTime: 0` forces the read
 * instead of replaying a cached plan.
 */
export async function fetchExtractionPlan(
  novelId: string,
  chapterId: string,
): Promise<AnalysisPlan> {
  return queryClient.fetchQuery({
    queryKey: extractionPlanKey(novelId, chapterId),
    queryFn: () => requestExtractionPlan(novelId, chapterId),
    staleTime: 0,
  });
}

/**
 * One chapter's read-only extraction preview; disabled until both targets
 * exist (the chapter absent is the dock's no-trigger state). The dock calls
 * it click-driven like the check's preview.
 */
export function useExtractionPlanQuery(
  novelId: string | null,
  chapterId: string | null,
  enabled = true,
): UseQueryResult<AnalysisPlan> {
  return useQuery({
    queryKey: ["knowledge", "plan", "extraction", novelId, chapterId],
    enabled: novelId !== null && chapterId !== null && enabled,
    queryFn: async () => {
      if (novelId === null || chapterId === null) {
        throw new ApiError("no chapter selected");
      }
      return requestExtractionPlan(novelId, chapterId);
    },
  });
}

/**
 * A novel's runs, newest first, capped at the endpoint's 200 — the
 * history section's one read. No polling: runs are historical records,
 * and the job lanes already refetch what settles beside them.
 */
export function useRunsQuery(
  novelId: string,
  analysis: string | null,
): UseQueryResult<Run[]> {
  return useQuery({
    queryKey: ["knowledge", "runs", novelId, analysis],
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/novels/{novel_id}/runs",
        {
          params: {
            path: { novel_id: novelId },
            query: { limit: 200, ...(analysis ? { analysis } : {}) },
          },
        },
      );
      if (!response.ok) throw refused("runs unavailable", response, error);
      return data ?? [];
    },
  });
}

/**
 * One run's detail by id — fetched independently of the history list, so
 * a finding card's door opens its run wherever the list stands (outside
 * the cap, behind the filter, or while the list itself is down).
 * `null` disables the query: no selection, no ask.
 */
export function useRunDetailQuery(runId: string | null): UseQueryResult<RunDetail> {
  return useQuery({
    queryKey: ["knowledge", "run", runId],
    enabled: runId !== null,
    queryFn: async () => {
      if (runId === null) throw new ApiError("no run selected");
      const { data, error, response } = await client.GET("/api/knowledge/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refused("run unavailable", response, error);
      return data;
    },
  });
}

/**
 * The sources archive's explicit search (W5 Task 6): the box's text asked
 * of the semantic search when the writer SUBMITS — the draft's button is
 * the pause, so no debounce sits between the click and the ask (the dock's
 * `usePassageSearch` debounces its live box instead). The key is the same
 * `["knowledge", "passages", text]` family: the same question is the same
 * cache entry, whichever surface asked it. An empty query asks nothing
 * (`enabled`). The refusal carries its status and detail — the 409
 * embedding-mismatch is a named condition with a fix, not an outage.
 */
export function useSourceSearch(query: string): UseQueryResult<Hit[]> {
  return useQuery({
    queryKey: ["knowledge", "passages", query],
    enabled: query.trim() !== "",
    queryFn: () => searchCorpus(query),
  });
}

/**
 * An explicit submit is an explicit re-ask: the sources archive's submit
 * retires the submitted words' cached answer before it stands submitted
 * again, so the POST goes out even within the `staleTime` that would
 * otherwise replay the first answer (the same string is the same key, so
 * nothing else fires). A changed string is a fresh key that fetches on
 * its own; invalidating an entry that never stood is a no-op. The dock's
 * debounced `usePassageSearch` is untouched — its asks are implicit, so
 * the cache serves them exactly as designed.
 */
export function invalidateSourceSearch(query: string): void {
  void queryClient.invalidateQueries({ queryKey: ["knowledge", "passages", query] });
}

/**
 * Uploading a document (W5 Task 6): the real multipart endpoint, the file
 * in the API's own `file` field. The schema types the multipart body's
 * file as a string; the wire carries FormData — one cast at the boundary
 * (the export blob's precedent). openapi-typesafe-fetch passes FormData through
 * untouched and lets the browser set the multipart boundary. The title is
 * the file's own name (the server resolves it when no form title rides
 * along). The write invalidates the documents list on SETTLING — not only
 * on success, the delete family's discipline: a refusal may mean the
 * server changed underneath (another tab's write won the race), and the
 * refetch is what makes the list follow the rows that stand. The passages
 * family is invalidated on the same settle — the upload changes the corpus
 * every cached search answer was drawn from. The embedding-state key rides
 * that settle too: the archive's banner and re-embed button read the total
 * (and stale) document count from it, so an upload must not leave them on
 * the count before the row stood. A refusal carries its status
 * and detail — 413 the size bound, 422 the empty document, 409 the
 * embedding mismatch — so the page names each refusal in its own words.
 */
export function useUploadDocument(): UseMutationResult<KnowledgeDocument, Error, File> {
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      const { data, error, response } = await client.POST("/api/knowledge/documents", {
        body: form as unknown as { file: string },
      });
      if (!response.ok || !data) {
        throw refused("upload refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "documents"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "passages"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge-embedding-state"] });
    },
  });
}

/**
 * Deleting a document: its chunks' foreign key cascades, so the passages
 * leave the corpus with the row. The write invalidates the documents list
 * key on SETTLING — not only on success: a 404 means the document is
 * already gone (another tab's delete won the race), and the refetch is
 * what removes the row a second delete would have acted on. The passages
 * family rides the same settle — a just-deleted document's chunks must
 * not survive in a same-string resubmitted search. The writing
 * scene-passages family settles beside them: the chunk cascade empties
 * every dock list naming the document's passages, and a cached list
 * would keep showing chips for rows the delete just took. The sources
 * archive's `useDocumentsQuery` reads that same key, so the
 * invalidation IS the list's refetch. The embedding-state key settles
 * with them: the archive's stale count and re-embed button read it, and
 * a deleted stale document must not keep the banner claiming it is
 * there. Documents are the library's, never canon (D8), so no novel key
 * may go stale on their account.
 */
export function useDeleteDocument(): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (documentId: string) => {
      const { error, response } = await client.DELETE(
        "/api/knowledge/documents/{document_id}",
        { params: { path: { document_id: documentId } } },
      );
      if (!response.ok) throw refused("document delete refused", response, error);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "documents"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "passages"] });
      void queryClient.invalidateQueries({ queryKey: ["writing", "scene-passages"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge-embedding-state"] });
    },
  });
}

/** Enqueue extraction for a chapter: 202 and the job id to poll. The write
 *  invalidates the job key so every cached job row is asked for again —
 *  a new job makes the old answers history. */
export function useEnqueueExtraction(
  novelId: string,
): UseMutationResult<{ job_id: string }, Error, { chapterId: string; plan_digest: string }> {
  return useMutation({
    mutationFn: async (input: { chapterId: string; plan_digest: string }) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/extraction/{novel_id}",
        {
          params: { path: { novel_id: novelId } },
          body: { chapter_id: input.chapterId, plan_digest: input.plan_digest },
        },
      );
      if (!response.ok || !data) throw refused("extraction refused", response, error);
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

/** Enqueue the whole-novel consistency check: 202 and the job id to poll.
 *  The write invalidates the job key so every cached job row is asked for
 *  again — a new job makes the old answers history. */
export function useEnqueueCheck(
  novelId: string,
): UseMutationResult<{ job_id: string }, Error, { plan_digest: string }> {
  return useMutation({
    mutationFn: async (input: { plan_digest: string }) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/consistency/{novel_id}",
        {
          params: { path: { novel_id: novelId } },
          body: { plan_digest: input.plan_digest },
        },
      );
      if (!response.ok || !data) throw refused("check refused", response, error);
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

/**
 * The findings queue's two review decisions. Both invalidate the pending
 * queue on settling — not only on success: a 409 means another reviewer (or
 * an earlier click of the same one) consumed the finding first, and the
 * refetch is what removes the card a second decision would have acted on.
 */
export function useAcknowledgeFinding(
  novelId: string,
): UseMutationResult<Finding, Error, string> {
  return useMutation({
    mutationFn: async (findingId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/findings/{finding_id}/acknowledge",
        { params: { path: { finding_id: findingId } } },
      );
      if (!response.ok || !data) throw refused("acknowledge refused", response, error);
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "findings", novelId] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "run"] });
    },
  });
}

/** Dismiss a finding and invalidate the novel's pending queue on success or failure. */
export function useDismissFinding(
  novelId: string,
): UseMutationResult<Finding, Error, string> {
  return useMutation({
    mutationFn: async (findingId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/findings/{finding_id}/dismiss",
        { params: { path: { finding_id: findingId } } },
      );
      if (!response.ok || !data) throw refused("dismiss refused", response, error);
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "findings", novelId] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "run"] });
    },
  });
}

/**
 * The two review decisions. Both invalidate the entity list and the pending
 * queue on settling — not only on success: a 409 means another reviewer (or
 * an earlier click of the same one) consumed the suggestion first, and the
 * refetch is what removes the card a second decision would have acted on.
 */
export function useAcceptSuggestion(
  novelId: string,
): UseMutationResult<Accept, Error, string> {
  return useMutation({
    mutationFn: async (suggestionId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/suggestions/{suggestion_id}/accept",
        { params: { path: { suggestion_id: suggestionId } } },
      );
      if (!response.ok || !data) {
        // The refusal's detail rides the throw: one failure here has a fix
        // the UI can name (the embedding model changed, the re-embed is
        // owed first), so the machine-readable code must survive the
        // mutation boundary.
        throw refused("accept refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void invalidateKnowledge(novelId);
      void invalidateNovelShelf();
    },
  });
}

/** Discard a suggestion and invalidate the novel's entities and queue on success or failure. */
export function useDiscardSuggestion(
  novelId: string,
): UseMutationResult<Suggestion, Error, string> {
  return useMutation({
    mutationFn: async (suggestionId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/suggestions/{suggestion_id}/discard",
        { params: { path: { suggestion_id: suggestionId } } },
      );
      if (!response.ok || !data) throw refused("discard refused", response, error);
      return data;
    },
    onSettled: () => {
      void invalidateKnowledge(novelId);
    },
  });
}

/** The fields a correction may carry: only these reach the PATCH body.
 *  Content is present-and-nullable — a carried `null` clears the body, the
 *  EntityUpdate contract's own distinction (an absent field leaves it). */
export type EntityChanges = Partial<Pick<Entity, "name" | "type" | "aliases" | "tags">> & {
  content?: string | null;
};

/**
 * The corrections of the detail view. Each invalidates the entity list
 * (every filtered view of it included — the invalidation is the key's
 * prefix) on settling — not only on success: a 404 means the row is
 * already gone (another correction won the race), and the refetch is what
 * makes the detail follow a list that no longer holds the row it shows.
 */
export function useUpdateEntity(
  novelId: string,
): UseMutationResult<Entity, Error, { entityId: string; changes: EntityChanges }> {
  return useMutation({
    mutationFn: async (input: { entityId: string; changes: EntityChanges }) => {
      const { data, error, response } = await client.PATCH(
        "/api/knowledge/entities/{entity_id}",
        {
          params: { path: { entity_id: input.entityId } },
          body: input.changes,
        },
      );
      if (!response.ok || !data) throw refused("update refused", response, error);
      return data;
    },
    onSettled: (data, _error, input) => {
      // A canon-row correction moves every member volume (IMPORTANT 1:
      // family-wide on the series tier, per-novel otherwise; the family
      // width subsumes the per-novel invalidation the voice profile rode).
      invalidateCanonWrite(novelId, isSeriesTier(data));
      // A retype may have deleted the profile: its read must re-ask.
      void queryClient.invalidateQueries({
        queryKey: ["knowledge", "voice-profile", input.entityId],
      });
      void invalidateNovelShelf();
    },
  });
}

/** Delete an entity and invalidate on success or failure: the novel's
 *  list, family-wide when the row stood in the series tier (its other
 *  volumes showed it too). The typed 409's blockers ride the throw, so
 *  the delete dialog names what still references a canon row. */
export function useDeleteEntity(novelId: string): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (entityId: string) => {
      const { error, response } = await client.DELETE("/api/knowledge/entities/{entity_id}", {
        params: { path: { entity_id: entityId } },
      });
      if (!response.ok) {
        const body = error as { blockers?: unknown; canon_count?: unknown } | null;
        throw new ApiError("delete refused", {
          status: response.status,
          detail: (error as { detail?: unknown } | null | undefined)?.detail,
          extra: { blockers: body?.blockers, canonCount: body?.canon_count },
        });
      }
    },
    onSettled: (_data, _error, entityId) => {
      invalidateCanonWrite(novelId, cachedRowIsSeriesTier(entityId));
      // The deleted row's edges cascade: every card that showed one of
      // them must ask again, whoever's end it stood on.
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

/** Merge the source into the returned target and invalidate entities on success or failure. */
export function useMergeEntities(
  novelId: string,
): UseMutationResult<Entity, Error, { sourceId: string; targetId: string }> {
  return useMutation({
    mutationFn: async (input: { sourceId: string; targetId: string }) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/entities/{entity_id}/merge",
        { params: { path: { entity_id: input.sourceId } }, body: { target_id: input.targetId } },
      );
      if (!response.ok || !data) throw refused("merge refused", response, error);
      return data;
    },
    onSettled: (data, _error, input) => {
      invalidateCanonWrite(
        novelId,
        isSeriesTier(data) || cachedRowIsSeriesTier(input.sourceId),
      );
      // The merge re-points the source's edges to the target: cards on
      // either end of a moved edge must ask again.
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      // The source's profile folds onto the target (or drops with a
      // non-character survivor): both ends' reads must re-ask.
      void queryClient.invalidateQueries({
        queryKey: ["knowledge", "voice-profile", input.sourceId],
      });
      void queryClient.invalidateQueries({
        queryKey: ["knowledge", "voice-profile", input.targetId],
      });
      void invalidateNovelShelf();
    },
  });
}

/**
 * Promote a volume entity into its novel's series canon (Contract 2.6).
 * The settle invalidates the entity and relation families plus the
 * shelf — the row changes tier in every member volume's effective
 * canon, so no surface may keep reading the volume face. A 409 (the
 * novel stands alone, the row is canon or an overlay) rides the throw.
 */
export function usePromoteEntity(
  novelId: string,
): UseMutationResult<Entity, Error, string> {
  return useMutation({
    mutationFn: async (entityId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/entities/{entity_id}/promote",
        { params: { path: { entity_id: entityId } } },
      );
      if (!response.ok || !data) throw refused("promote refused", response, error);
      return data;
    },
    onSettled: () => {
      // Promote is series-tier by definition: family-wide, so a sibling
      // volume never reads its pre-promote face from cache.
      invalidateCanonWrite(novelId, true);
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

/**
 * Demote a series canon row into this volume (Contract 2.6). The 409
 * conflict body — blockers per volume — rides the throw in its extra
 * facts (blockers and canonCount beside the status), not in detail,
 * so the dossier names what still references the canon instead
 * of a generic failure.
 */
export function useDemoteEntity(
  novelId: string,
): UseMutationResult<Entity, Error, string> {
  return useMutation({
    mutationFn: async (entityId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/entities/{entity_id}/demote",
        {
          params: { path: { entity_id: entityId } },
          body: { target_novel_id: novelId },
        },
      );
      if (!response.ok || !data) {
        // The 409's blockers ride the throw as facts: the dossier names
        // the referencing volumes' count instead of a generic failure.
        const body = error as { blockers?: unknown; canon_count?: unknown } | null;
        throw new ApiError("demote refused", {
          status: response.status,
          detail: (error as { detail?: unknown } | null | undefined)?.detail,
          extra: { blockers: body?.blockers, canonCount: body?.canon_count },
        });
      }
      return data;
    },
    onSettled: () => {
      // Demote leaves every member volume's effective canon: family-wide.
      invalidateCanonWrite(novelId, true);
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}

/**
 * Customize series canon for this volume: create the overlay shadowing
 * the canon row (Contract 2.6). The overlay starts as a copy of the
 * canon; the dossier selects it on success so the writer edits the
 * volume's own text from there.
 */
export function useCreateOverlay(
  novelId: string,
): UseMutationResult<Entity, Error, string> {
  return useMutation({
    mutationFn: async (canonEntityId: string) => {
      const { data, error, response } = await client.POST(
        "/api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override",
        {
          params: { path: { novel_id: novelId, canon_entity_id: canonEntityId } },
          body: {},
        },
      );
      if (!response.ok || !data) throw refused("customize refused", response, error);
      return data;
    },
    onSettled: () => {
      void invalidateEntities(novelId);
      // The overlay hides the canon row in this volume, so the novel's
      // graph edges into that row must re-read too (HeyDeer H6): the
      // exact novel-relations key useNovelRelationsQuery reads under,
      // beside the shelf — dossiers stop showing the hidden canon.
      void queryClient.invalidateQueries({
        queryKey: ["knowledge", "relations", "novel", novelId],
      });
      void invalidateNovelShelf();
    },
  });
}

/** The create's failure, enriched for the dialog: the status picks the copy
 *  family, `code` and `detail` carry the backend's coded refusal, and `row`
 *  names the visible row the dialog marks; `field` rides along for a
 *  field-level marking the dialog does not do. A request that never reached
 *  the server keeps its own recognisable shape (`TransportError`). */
function createEntityFailure(cause: unknown): ApiError {
  const failure = cause as {
    response?: Response;
    error?: { detail?: { code?: string; detail?: string; row?: number; field?: string } };
  };
  const response = failure?.response;
  if (response === undefined) {
    // A transport failure carries no HTTP answer: the browser's own
    // «Failed to fetch» is English and names no cause a writer can act on,
    // so the dialog renders the catalog's sentence instead.
    return new TransportError("create refused", cause);
  }
  const detail = failure?.error?.detail;
  return new ApiError("create refused", {
    status: response.status,
    code: detail?.code,
    detail: detail?.detail,
    extra: { row: detail?.row, field: detail?.field },
  });
}

/**
 * Create an entity by hand, with its relation lines, in one transaction.
 * The settle invalidates the whole entity and relation families — the graph
 * and the dossiers refetch the server's truth, never an optimistic row — and
 * the shelf's canon rule follows, because a birth is a write to the book.
 */
export function useCreateEntity(): UseMutationResult<Entity, ApiError, EntityCreate> {
  return useMutation({
    mutationFn: async (body: EntityCreate) => {
      const result = await client.POST("/api/knowledge/entities", { body }).catch((cause: unknown) => {
        throw createEntityFailure(cause);
      });
      if (!result.response.ok || !result.data) throw createEntityFailure(result);
      return result.data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
      void invalidateNovelShelf();
    },
  });
}


/** One character's voice profile (contract 2.3): 404 is the honest empty,
 *  so the query carries the status and the card renders the blank form on
 *  it — the refusal rides the throw, never a fabricated row. */
export function useVoiceProfileQuery(
  entityId: string | null,
): UseQueryResult<VoiceProfile> {
  return useQuery({
    queryKey: ["knowledge", "voice-profile", entityId],
    enabled: entityId !== null,
    queryFn: async () => {
      if (entityId === null) throw new ApiError("no voice profile to read");
      const { data, error, response } = await client.GET(
        "/api/knowledge/entities/{entity_id}/voice-profile",
        { params: { path: { entity_id: entityId } } },
      );
      if (!response.ok || !data) {
        throw refused("voice profile unavailable", response, error);
      }
      return data;
    },
  });
}

/** The editable voice-profile fields: exactly the PATCH body's shape. */
export type VoiceProfileChanges = {
  diction?: string | null;
  syntax_habits?: string | null;
  rhythm_cadence?: string | null;
  speech_habits?: string | null;
  address_forms?: string | null;
  catchphrases?: string[];
  taboo_words?: string[];
  example_lines?: string[];
  want?: string | null;
  need?: string | null;
  lie?: string | null;
};

/** Upsert the character's voice profile. On settling the read re-asks, so
 *  the form re-renders from the server's row (normalised lists included),
 *  never from an optimistic guess. */
export function useUpdateVoiceProfile(): UseMutationResult<
  VoiceProfile,
  Error,
  { entityId: string; changes: VoiceProfileChanges }
> {
  return useMutation({
    mutationFn: async (input: { entityId: string; changes: VoiceProfileChanges }) => {
      const { data, error, response } = await client.PATCH(
        "/api/knowledge/entities/{entity_id}/voice-profile",
        {
          params: { path: { entity_id: input.entityId } },
          body: input.changes,
        },
      );
      if (!response.ok || !data) throw refused("voice profile update refused", response, error);
      return data;
    },
    onSettled: (_data, _error, input) => {
      void queryClient.invalidateQueries({
        queryKey: ["knowledge", "voice-profile", input.entityId],
      });
      // touch_novel advanced the book's updated_at (D8): the shelf
      // follows, as beside every neighbour mutation.
      void invalidateNovelShelf();
    },
  });
}

/** The entity list is the detail view's data too: the selected row is read
 *  out of it, so one invalidation refreshes both. */
function invalidateEntities(novelId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities", novelId] });
}

/** Whether a row stands in the series tier: canon rows carry scope
 *  "series" (and a series_id) on every read since Contract 2.6. */
function isSeriesTier(row: Entity | undefined): boolean {
  return row != null && (row.scope === "series" || row.series_id != null);
}

/** The tier of a cached row across every novel's entity list - the
 *  delete door's only tier read, its 204 carrying no body (fix round 1,
 *  IMPORTANT 1): a series-tier delete must reach the other volumes
 *  whose caches still show the row. */
function cachedRowIsSeriesTier(entityId: string): boolean {
  const lists = queryClient.getQueriesData<Entity[]>({ queryKey: ["knowledge", "entities"] });
  return lists.some(([, rows]) =>
    (rows ?? []).some((row) => row.id === entityId && isSeriesTier(row)),
  );
}

/** Invalidate a canon write at its family's width (fix round 1,
 *  IMPORTANT 1): a series-tier mutation moves every member volume's
 *  effective canon, so the whole entities family (per-novel keys) and
 *  the series family (the canvas's canon list rides it) go stale
 *  together - a per-novel key would leave a sibling volume reading its
 *  pre-promote face for the cache's staleTime. A volume-tier write
 *  stays per-novel. */
function invalidateCanonWrite(novelId: string, seriesTier: boolean): void {
  if (seriesTier) {
    void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities"] });
    void queryClient.invalidateQueries({ queryKey: ["series"] });
  } else {
    invalidateEntities(novelId);
  }
}

/** The three knowledge views of a novel go stale together: a review
 *  decision moves the queue and (on accept) the list and — the placed
 *  relations — the edges, in one request. */
function invalidateKnowledge(novelId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["knowledge", "entities", novelId] });
  void queryClient.invalidateQueries({ queryKey: ["knowledge", "suggestions", novelId] });
  void queryClient.invalidateQueries({ queryKey: ["knowledge", "relations"] });
}
