/**
 * The Einbettung section's query seam (PR 2b Task 4): the catalog listing,
 * the profile rows, the corpus's embedding state and their writes — one
 * file beside the ai-rules, tasks and driver seams, the capability-local
 * precedent: only this surface reads them, so they do not join the shell's
 * shared seam.
 *
 * Every key stands OUTSIDE the `["settings"]` prefix on purpose, exactly
 * like the other AI-rules seams. The three reads are the section's own
 * family, and every write invalidates all three plus the driver read — an
 * activation or a delete moves which generation serves, the stale count
 * and the stamp live on their own reads, and the corpus's state read
 * answers what the section's stale and job faces render.
 *
 * Reads are strict: a refusal or an outage throws, and the section answers
 * with its own pending/retry faces — never dressed-up nulls. Writes
 * enrich the failure with the wire's status and detail, so the faces can
 * name the refusal families the backend answers with (the count guard's
 * coded 409, the active guard's plain one, the activation probe's 422).
 */
import { useMutation, useQuery, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";

import { client } from "@shell/lib/api/client";
import { formatNumber } from "@shell/lib/format";
import { queryClient } from "@shell/lib/query";
import type { components, operations } from "@shell/lib/api/schema";

export type CatalogEntry = components["schemas"]["CatalogEntryRead"];
export type EmbeddingProfile = components["schemas"]["EmbeddingProfileRead"];
export type EmbeddingTestResult = components["schemas"]["EmbeddingTestResult"];
export type EmbeddingActivationResult = components["schemas"]["EmbeddingActivationResult"];
export type EmbeddingState = components["schemas"]["EmbeddingStateRead"];
export type EmbeddingProfileBody = components["schemas"]["EmbeddingProfileCreate"];
// The probe request is a discriminated union on the wire (the endpoint form's
// fields, or a catalogue entry's id), so the generated schema carries no
// `EmbeddingProbeRequest` name — the body type is the operation's own
// requestBody, the two branch schemas beside it.
export type EmbeddingProbeBody =
  operations["probe_embedding_endpoint_api_settings_embedding_profiles_probe_post"]["requestBody"]["content"]["application/json"];
export type DownloadJob = components["schemas"]["JobRead"];

/** The wire's failure, enriched for the faces: the status picks the copy
 *  family, the detail carries the backend's own facts (the guard's count,
 *  the probe's sentence) — the same enricher shape the ai-rules seam uses. */
export type WireError = Error & { status?: number; detail?: unknown };

function enrich(cause: unknown, what: string): WireError {
  const failure = cause as { response?: Response; error?: { detail?: unknown } };
  const response = failure?.response;
  const detail = failure?.error?.detail;
  return Object.assign(new Error(`${what} refused: ${response?.status ?? "unknown"}`), {
    // Under exactOptionalPropertyTypes an unknown status or detail omits the
    // key instead of carrying undefined into the enriched failure.
    ...(response?.status !== undefined ? { status: response.status } : {}),
    ...(detail !== undefined ? { detail } : {}),
  });
}

function invalidate(keys: string[][]): void {
  for (const key of keys) void queryClient.invalidateQueries({ queryKey: key });
}

/** The embedding family: every key the section's writes move. The driver
 *  read rides along — an activation changes which embedding generation
 *  serves, the same truth the driver's resolution answers beside the LLM
 *  cascade. */
export const EMBEDDING_KEYS: string[][] = [
  ["settings-embedding-catalog"],
  ["settings-embedding-profiles"],
  ["knowledge-embedding-state"],
  ["settings-driver"],
];

export function useEmbeddingCatalog(): UseQueryResult<CatalogEntry[]> {
  return useQuery({
    queryKey: ["settings-embedding-catalog"],
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/settings/embedding-catalog");
      if (!response.ok || !data) throw new Error(`embedding catalog unavailable: ${response.status}`);
      return data;
    },
  });
}

export function useEmbeddingProfiles(): UseQueryResult<EmbeddingProfile[]> {
  return useQuery({
    queryKey: ["settings-embedding-profiles"],
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/settings/embedding-profiles");
      if (!response.ok || !data) throw new Error(`embedding profiles unavailable: ${response.status}`);
      return data;
    },
  });
}

export function useEmbeddingState(): UseQueryResult<EmbeddingState> {
  return useQuery({
    queryKey: ["knowledge-embedding-state"],
    refetchOnWindowFocus: false,
    // A queued or running re-embed row is still provisional — the poll
    // answers a second while the job moves and stops the moment it settles,
    // so the running face progresses and the done/stopped faces arrive in
    // place (the download poll's own shape, `useJobQuery`'s callback form).
    refetchInterval: (query) => {
      const status = query.state.data?.job?.status;
      return status === "queued" || status === "running" ? 1000 : false;
    },
    queryFn: async () => {
      const { data, response } = await client.GET("/api/knowledge/embedding");
      if (!response.ok || !data) throw new Error(`embedding state unavailable: ${response.status}`);
      return data;
    },
  });
}

/** The download's poll: the one job read any UI may ask, alive only while
 *  the section tracks its own download ask (the key carries the job id, so
 *  two entries' polls cannot cross). */
export function useEmbeddingDownloadJob(jobId: string | null): UseQueryResult<DownloadJob> {
  return useQuery({
    queryKey: ["settings-embedding-download", jobId],
    enabled: jobId !== null,
    refetchInterval: 500,
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/jobs/{job_id}", {
        params: { path: { job_id: jobId as string } },
      });
      if (!response.ok || !data) throw new Error(`download job unavailable: ${response.status}`);
      return data;
    },
  });
}

/** Enqueue the download of one catalog entry: 202 and the job to poll —
 *  the request only enqueues, the download runs in the job lane. The whole
 *  family is re-asked on SETTLING: a landed ask changes the disk the
 *  catalog listing reads and the state read's own counts ride beside it. */
export function useEmbeddingDownload(): UseMutationResult<
  { job_id: string },
  WireError,
  { entryId: string; acceptLicense: boolean }
> {
  return useMutation({
    mutationFn: async ({ entryId, acceptLicense }) => {
      const { data, error, response } = await client.POST("/api/settings/embedding-catalog/{entry_id}/download", {
        params: { path: { entry_id: entryId } },
        body: { accept_license: acceptLicense },
      });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding download");
      return data;
    },
    onSettled: () => {
      invalidate(EMBEDDING_KEYS);
    },
  });
}

/** The card's one-click activation: create-or-reuse, probe, flip — never a
 *  job. On success the whole family re-asks: the rows, the state (its
 *  stale count is the face the section shows), the driver beside them —
 *  and the corpus's own caches (the documents list carries the rows' stale
 *  flags and the passages are the corpus the cached search answers were
 *  drawn from; a flip moves the generation both follow). */
export function useEmbeddingActivateEntry(): UseMutationResult<
  EmbeddingActivationResult,
  WireError,
  { entryId: string; name: string }
> {
  return useMutation({
    mutationFn: async ({ entryId, name }) => {
      const { data, error, response } = await client.POST("/api/settings/embedding-catalog/{entry_id}/activate", {
        params: { path: { entry_id: entryId } },
        body: { name },
      });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding activation");
      return data;
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
      invalidate([["knowledge", "documents"], ["knowledge", "passages"]]);
    },
  });
}

/** The form's probe: by value, stores nothing — no row, no stamp, no
 *  invalidation. The probe's own failure is the 200 that carries it. */
export function useEmbeddingProbe(): UseMutationResult<EmbeddingTestResult, WireError, EmbeddingProbeBody> {
  return useMutation({
    mutationFn: async (body) => {
      const { data, error, response } = await client.POST("/api/settings/embedding-profiles/probe", { body });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding probe");
      return data;
    },
  });
}

/** Store one endpoint profile. The create moves the rows, the state and
 *  the driver read beside them. */
export function useCreateEmbeddingProfile(): UseMutationResult<EmbeddingProfile, WireError, EmbeddingProfileBody> {
  return useMutation({
    mutationFn: async (body) => {
      const { data, error, response } = await client.POST("/api/settings/embedding-profiles", { body });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding profile create");
      return data;
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
    },
  });
}

/** One short probe through a stored profile's configuration, stamped in
 *  the answer's transaction — the stamp lives on the profiles read, and the
 *  whole family re-asks (the state read's per-profile counts ride it). */
export function useTestEmbeddingProfile(): UseMutationResult<EmbeddingTestResult, WireError, { id: string }> {
  return useMutation({
    mutationFn: async ({ id }) => {
      const { data, error, response } = await client.POST("/api/settings/embedding-profiles/{profile_id}/test", {
        params: { path: { profile_id: id } },
      });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding profile test");
      return data;
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
    },
  });
}

/** Flip a profile row active — the stamp stays whatever the last test
 *  wrote. The whole family re-asks: the flip moves the generation. */
export function useActivateEmbeddingProfile(): UseMutationResult<EmbeddingProfile, WireError, { id: string }> {
  return useMutation({
    mutationFn: async ({ id }) => {
      const { data, error, response } = await client.PATCH("/api/settings/embedding-profiles/{profile_id}", {
        params: { path: { profile_id: id } },
        // The body carries the activity change ONLY: an explicitly carried
        // non-empty api_key would ride model_fields_set onto the wire, and
        // an onnx profile refuses a carried key field. The field's omission
        // (or null, or empty) is the wire's own "keep the stored one".
        body: { is_active: true },
      });
      if (!response.ok || !data) throw enrich({ response, error }, "embedding activation");
      return data;
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
      // The flip moves the generation: the documents list's stale flags and
      // the passages the cached search answers were drawn from follow it,
      // exactly as the card activation's own success does.
      invalidate([["knowledge", "documents"], ["knowledge", "passages"]]);
    },
  });
}

/** Delete a profile that is neither active nor embedding documents. The
 *  guards' 409s are the refusal faces' own families — the count's number
 *  rides the coded detail. The family re-asks on success. */
export function useDeleteEmbeddingProfile(): UseMutationResult<void, WireError, { id: string }> {
  return useMutation({
    mutationFn: async ({ id }) => {
      const { error, response } = await client.DELETE("/api/settings/embedding-profiles/{profile_id}", {
        params: { path: { profile_id: id } },
      });
      if (!response.ok) throw enrich({ response, error }, "embedding profile delete");
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
    },
  });
}

/** Enqueue the corpus's move into the active generation — the same POST
 *  the sources page asks. The whole family re-asks: the job face lives on
 *  the state read, and the rows' embedded counts are computed live per
 *  read, so they go stale without the family's re-ask. */
export function useReembed(): UseMutationResult<{ job_id: string }, WireError> {
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await client.POST("/api/knowledge/reembed");
      if (!response.ok || !data) throw enrich({ response, error }, "re-embed");
      return data;
    },
    onSuccess: () => {
      invalidate(EMBEDDING_KEYS);
    },
  });
}

/** A byte size on the decimal ladder the sources' formatBytes speaks
 *  (KB = 1000), GB added and at most one fraction digit — the plan's own
 *  examples: 330 MB, 599 MB, 1,1 GB, 2,4 GB. The reader's regional number
 *  format, the shell's own seam. */
export function formatSize(bytes: number): string {
  if (bytes < 1000) return `${formatNumber(bytes)} B`;
  if (bytes < 1_000_000) return `${formatNumber(bytes / 1000, { maximumFractionDigits: 1 })} KB`;
  if (bytes < 1_000_000_000) return `${formatNumber(Math.round(bytes / 1_000_000))} MB`;
  return `${formatNumber(bytes / 1_000_000_000, { maximumFractionDigits: 1 })} GB`;
}
