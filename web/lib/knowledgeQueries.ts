/**
 * The knowledge queries, split out of query.ts: entities, relations,
 * corpus search, documents and findings.
 */

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import {
  client,
  type Entity,
  type Finding,
  type Hit,
  type KnowledgeDocument,
  type Relation,
} from "./api/client";
import { refused } from "./queryCore";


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
              ...(filters.type ? { type: filters.type } : {}),
              ...(filters.tag ? { tag: filters.tag } : {}),
              ...(filters.q ? { q: filters.q } : {}),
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
