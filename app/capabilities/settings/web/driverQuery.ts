/**
 * The driver read (W8 Task 5): the instance's driver kind as one backend
 * word — `unconfigured` while nothing serves, `fake` while every assignable
 * task's serving tier is the local fake adapter, `configured` once any
 * provider adapter answers. It also carries `fakeAllowed`, the development
 * switch's own answer. The settings surface's offline card and the AI
 * rules' diagnose card read it for the backend's own truth instead of
 * inferring across the task cascade: the card stands only on an answer, a
 * refusal or an outage throws — the page hides the card rather than claim
 * a driver it could not see.
 *
 * Capability-local (the shell's `setupStatus` gate precedent, the tasks
 * seam's twin): only this surface reads it, so it does not join the
 * shell's shared seam. The key stands OUTSIDE the `["settings"]` prefix on
 * purpose — the profile row's writes invalidate that prefix, and a name or
 * goal change never moves the cascade.
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { client, type Driver } from "@shell/lib/api/client";

export function useDriver(): UseQueryResult<Driver> {
  return useQuery({
    queryKey: ["settings-driver"],
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, response } = await client.GET("/api/settings/driver");
      if (!response.ok || !data) throw new Error(`driver unavailable: ${response.status}`);
      return data;
    },
  });
}
