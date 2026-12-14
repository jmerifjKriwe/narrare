import { createRouter } from "@tanstack/react-router";

import { ShellStatus } from "./components/ShellStatus";
import { capabilityRoutes } from "./lib/generated/routes";
import { useTranslation } from "./lib/i18n";
import { rootRoute } from "./routes/__root";

const routeTree = rootRoute.addChildren([
  // The generated capability route table: every route the app serves comes
  // from a capability's web/routes.tsx; the shell holds no hand-written
  // list of its own.
  ...capabilityRoutes,
]);

/** The router's pending face: while a route match is still loading, the
 * outlet would otherwise render nothing at all. A lazy chunk awaited in
 * the load phase (the hover intent-preload can start exactly that) never
 * reaches ChromeFrame's Suspense boundary, so this is the face that keeps
 * the wait named instead of blank (#1384). */
function RoutePending() {
  const t = useTranslation();
  return <ShellStatus testId="shell-route-loading" label={t("shell.loadingPage")} />;
}

export const router = createRouter({ routeTree, defaultPendingComponent: RoutePending });

// Registers the router's route types globally: `to="/novels/$id"` with
// `params` is checked here, not at runtime.
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
