/**
 * The Usage surface's query seam (contract 2.8): the one model-call summary
 * read, capability-local like the AI-Regeln precedent — only this surface
 * reads it, so it does not join the shell's shared seam, and its key stands
 * OUTSIDE the ["settings"] prefix on purpose: a profile write never moves
 * the audit aggregate.
 * Model calls elsewhere in the app change the summary, so a remount
 * re-reads it even within the shared 30-second freshness window.
 *
 * The read is strict: a refusal or an outage throws, and the page answers
 * with its error face — never dressed-up nulls. A failed background refetch
 * keeps the standing table on the data it retained.
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { client } from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";

export type UsageSummary = components["schemas"]["UsageSummary"];

/** The TS mirror of the server's period vocabulary; the Python `UsageDays`
 *  never appears in TS. */
export type UsageDaysFilter = 0 | 7 | 30 | 90;

export function useUsageQuery(days: UsageDaysFilter): UseQueryResult<UsageSummary> {
  return useQuery({
    queryKey: ["settings-usage", days],
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/llm-calls/summary", {
        params: { query: { days } },
      });
      if (!response.ok || !data) throw new Error(`usage unavailable: ${response.status}`);
      return data;
    },
  });
}
