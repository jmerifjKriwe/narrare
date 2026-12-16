import { createRoute, redirect } from "@tanstack/react-router";
import { lazy } from "react";

import { queryClient } from "@shell/lib/query";
import { setupStatusQueryOptions } from "@shell/lib/setupStatus";
import { rootRoute } from "@shell/routes/__root";

// React.lazy keeps the face out of the shell's bundle: it loads as its
// own chunk when the route opens, and the shell root's Suspense
// boundary covers the gap.
const NotesPage = lazy(async () => {
  const page = await import("./NotesPage");
  return { default: page.NotesPage };
});

/**
 * The scratchpad's one address (2.7): a global page parented at the shell
 * root, not a child of any novel workspace — notes belong to no book, so
 * no route of theirs carries a novel id. The setup gate is the same one
 * every planning/knowledge surface shares: an unconfigured instance is
 * handed to `/setup` before the page mounts.
 */
const notesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/notes",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: NotesPage,
});

// The capability route contract: every route this capability mounts under
// the shell root, as a const tuple. The route const stands on its own
// on purpose: a contextual type here degrades createRoute's inference to
// `any` paths, and with it the router's checked `to=` props.
export const routes = [notesRoute] as const;