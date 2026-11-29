import { createRoute, redirect } from "@tanstack/react-router";
import { lazy } from "react";

import { queryClient } from "@shell/lib/query";
import { setupStatusQueryOptions } from "@shell/lib/setupStatus";
import { rootRoute } from "@shell/routes/__root";

// React.lazy keeps the face out of the shell's bundle: it loads as its own
// chunk when the route opens, and the shell root's Suspense boundary covers
// the gap.
const PromptsPage = lazy(async () => {
  const page = await import("./PromptsPage");
  return { default: page.PromptsPage };
});

/**
 * The setup gate the settings area's surfaces share with the shelf, the
 * workspace, the knowledge and the planning pages: an unconfigured instance
 * is handed to `/setup` before the page mounts. The check is the shell's
 * `setupStatusQueryOptions` — the route imports the shell, never another
 * capability (rule 1) — and its `["setup", "status"]` key is the seam the
 * provisioning write invalidates, so this route and setup's inverse gate read
 * one answer. `staleTime: Infinity` keeps a remount on the cached answer; a
 * fresh load asks anew. A non-ok answer throws to the root's error screen.
 */

/**
 * The Prompts surface (W8 Task 12) — the settings area's third page at
 * `/settings/prompts` (the hub chrome's third door, mounted in the same
 * commit as the surface behind it). The same global facts and the same
 * setup gate as the Allgemein and AI-Regeln routes: parented at the shell
 * root beside them, never under a book.
 */
const promptsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings/prompts",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: PromptsPage,
});

// The capability route contract: every route this capability mounts under
// the shell root, as a const tuple. The route const stands on its own on
// purpose: a contextual type here degrades createRoute's inference to
// `any` paths, and with it the router's checked `to=` props.
export const routes = [promptsRoute] as const;
