import { createRoute, redirect, type AnyRoute } from "@tanstack/react-router";
import { lazy } from "react";

import { queryClient } from "@shell/lib/query";
import { setupStatusQueryOptions } from "@shell/lib/setupStatus";
import { rootRoute } from "@shell/routes/__root";

// React.lazy keeps the page out of the shell's bundle: it loads as its own
// chunk, and the shell root's Suspense boundary covers the gap.
const ShelfPage = lazy(async () => {
  const page = await import("./ShelfPage");
  return { default: page.ShelfPage };
});
const WorkspacePage = lazy(async () => {
  const page = await import("./WorkspacePage");
  return { default: page.WorkspacePage };
});
const ChatDock = lazy(async () => {
  const face = await import("./chat/ChatDock");
  return { default: face.ChatDock };
});
const StatisticsPage = lazy(async () => {
  const page = await import("./StatisticsPage");
  return { default: page.StatisticsPage };
});
const SeriesCanvasPage = lazy(async () => {
  const page = await import("./SeriesCanvasPage");
  return { default: page.SeriesCanvasPage };
});
const LoreGraphDock = lazy(async () => {
  const panel = await import("./LoreGraphDock");
  return { default: panel.LoreGraphDock };
});

/**
 * The one fact the shelf's door reads: whether this instance has been set
 * up. The check is the shell's `setupStatusQueryOptions` — the route imports
 * the shell, never another capability (rule 1) — and its `["setup",
 * "status"]` key is the seam the provisioning write invalidates when the
 * instance flips complete, so this gate and setup's inverse gate read one
 * answer. The state flips once per instance, so `staleTime: Infinity` keeps
 * a remount on the cached answer; a fresh page load asks anew (the cache is
 * empty), which is what makes a refresh after setup land on the shelf, never
 * on a remembered redirect. A non-ok answer throws to the root's error
 * screen — never a guessed shelf or welcome.
 */

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  // The `/` gate after the W3 handover: the shelf once the instance is set
  // up, a redirect to setup's welcome (`/setup`) while it is not. The check
  // lives in beforeLoad — the router's load-time redirect mechanism, the same
  // shape setup's inverse gate uses — so an unconfigured instance is handed
  // to `/setup` before the shelf ever mounts. The ask suspends the route
  // while its answer is in flight (the root boundary holds the gap, nothing
  // invented), and every fresh load asks anew.
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: ShelfPage,
});

/**
 * The read-only workspace (W4 Task 11): the scene-centric writing surface
 * at `/novels/$novelId`. The same setup gate as the shelf — an unconfigured
 * instance is handed to `/setup` before the workspace ever mounts; the
 * book's own reads (novel, chapters, scenes) answer inside the page.
 */
const novelRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/novels/$novelId",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: WorkspacePage,
});

/**
 * The writing statistics page (#1037): the shelf banner's door opens here.
 * The same setup gate as the shelf and the workspace — an unconfigured
 * instance is handed to `/setup` before the page ever mounts; the page's
 * own read (the activity aggregate) answers inside the page. A plain
 * route under the root, never the workspace leaf: the chrome resolves no
 * book from it.
 */
const statisticsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/statistics",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: StatisticsPage,
});

/**
 * The series canvas (Contract 2.6 Task 1): the shelf-adjacent overview at
 * `/series/$seriesId`. The same setup gate as the shelf — an
 * unconfigured instance is handed to `/setup` before the canvas ever
 * mounts; the series' own read answers inside the page. A plain route
 * under the root with NO nav rail entry (P10): the shelf's hero and
 * cards and the book settings' series section are its doors.
 */
const seriesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/series/$seriesId",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: SeriesCanvasPage,
});

// The dock convention (scripts/generate_capabilities.py): the host
// capability may itself export a dock — factories, never an import of the
// workspace route (rule 1); the generated table passes the workspace route
// in, the one place the two sides meet. Path "lore" mounts the Lore &
// Graph face in this workspace's own dock column (#870); path "narratrix"
// mounts the free chat beside it. The generated dock registry picks one
// row per factory up from this export alone, beside the knowledge
// capability's own dock. The `entity` search param is the lore face's
// selection — a neighbour chip rewrites it, nothing local does.
export const dockRoutes = [
  <Parent extends AnyRoute>(parent: Parent) =>
    createRoute({
      getParentRoute: () => parent,
      path: "lore",
      validateSearch: (search: Record<string, unknown>): { entity?: string; scene?: string } => {
        const entity = search.entity;
        const scene = search.scene;
        return {
          ...(typeof entity === "string" && entity !== "" ? { entity } : {}),
          ...(typeof scene === "string" && scene !== "" ? { scene } : {}),
        };
      },
      component: LoreGraphDock,
    }),
  <Parent extends AnyRoute>(parent: Parent) =>
    createRoute({
      getParentRoute: () => parent,
      path: "narratrix",
      component: ChatDock,
    }),
] as const;

// The capability route contract: every route this capability mounts under the
// shell root, as a const tuple. The generated table (web/lib/generated/
// routes.ts) imports this array; a capability without this file mounts
// nothing.
//
// The route consts stand on their own on purpose: a contextual type here
// (a `Route[]` annotation or satisfies) degrades createRoute's inference to
// `any` paths, and with it the router's checked `to=` props.
export const routes = [homeRoute, novelRoute, statisticsRoute, seriesRoute] as const;

// The workspace convention (scripts/generate_capabilities.py): the shell's
// chrome reads the route id from the generated leaf (web/lib/generated/
// workspace.ts) to resolve the active book from the route's own param —
// never a parsed pathname. The id is the route's full path under the root.
export const workspaceRoute = novelRoute;
export const workspaceRouteId = "/novels/$novelId";
