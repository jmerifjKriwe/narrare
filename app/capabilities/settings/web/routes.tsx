import { createRoute, redirect } from "@tanstack/react-router";
import { lazy } from "react";

import { queryClient } from "@shell/lib/query";
import { setupStatusQueryOptions } from "@shell/lib/setupStatus";
import { rootRoute } from "@shell/routes/__root";

// React.lazy keeps the face out of the shell's bundle: it loads as its own
// chunk when the route opens, and the shell root's Suspense boundary covers
// the gap.
const SettingsPage = lazy(async () => {
  const page = await import("./SettingsPage");
  return { default: page.SettingsPage };
});
const AiRulesPage = lazy(async () => {
  const page = await import("./ai-rules/AiRulesPage");
  return { default: page.AiRulesPage };
});
const UsagePage = lazy(async () => {
  const page = await import("./UsagePage");
  return { default: page.UsagePage };
});

/**
 * The setup gate the settings surface shares with the shelf, the workspace,
 * the knowledge and the planning pages: an unconfigured instance is handed
 * to `/setup` before the page mounts. The check is the shell's
 * `setupStatusQueryOptions` — the route imports the shell, never another
 * capability (rule 1) — and its `["setup", "status"]` key is the seam the
 * provisioning write invalidates, so this route and setup's inverse gate read
 * one answer. `staleTime: Infinity` keeps a remount on the cached answer; a
 * fresh load asks anew. A non-ok answer throws to the root's error screen.
 */

/**
 * The Allgemein surface (W7 Task 3) — the settings capability's first
 * addressable page, global by the capability's own facts (`path: /settings`,
* `nav: false` — a control in the shell, not a destination): parented at the
 * shell root beside the app root, never under a book. The chrome stays; the
 * gear door in the rail and the user-block menu's Einstellungen row are the
 * drafted doors onto it.
 */
const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: SettingsPage,
});

/**
 * The AI-Regeln surface (W8 Task 9) — the hub's second page at
 * `/settings/ai-regeln`, the same global facts and the same setup gate as
 * the Allgemein route: a child shape beside it under the shell root, never
 * under a book.
 */
const aiRulesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings/ai-regeln",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: AiRulesPage,
});

/**
 * The Usage surface (contract 2.8) — the hub's fourth page at
 * `/settings/usage`, the same global facts and the same setup gate as the
 * routes above: a child shape beside them under the shell root, never
 * under a book.
 */
const usageRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings/usage",
  beforeLoad: async () => {
    const complete = await queryClient.ensureQueryData(setupStatusQueryOptions);
    if (!complete) throw redirect({ to: "/setup" });
  },
  component: UsagePage,
});

// The capability route contract: every route this capability mounts under
// the shell root, as a const tuple. The route consts stand on their own
// on purpose: a contextual type here degrades createRoute's inference to
// `any` paths, and with it the router's checked `to=` props.
export const routes = [settingsRoute, aiRulesRoute, usageRoute] as const;
