// @vitest-environment jsdom
/**
 * The knowledge capability's setup gate wiring: an unconfigured instance is
 * handed to `/setup` before the page mounts, and the gate's status read is the
 * request that answers. What the gate throws is the shell test's
 * (`web/lib/setupStatus.test.ts`); this file proves the route still loads it.
 * Driven through a real router over the real root route with the generated
 * capability table; the page is mocked at its boundary.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, render, screen } from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
import { afterEach, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

vi.mock("./LoreGraphPage", () => ({ LoreGraphPage: () => <p>lore graph placeholder</p> }));

import { capabilityRoutes } from "@shell/lib/generated/routes";
import { t } from "@shell/lib/i18n";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply } from "@shell/lib/test/api";
import { settings } from "@shell/lib/test/fixtures";
import { rootRoute } from "@shell/routes/__root";

const api = apiMock();

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

it("hands an unconfigured instance to the welcome at /setup", async () => {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") return reply.get("/api/settings", 200, settings());
    if (path === "/api/setup/status") return reply.get("/api/setup/status", 200, { complete: false });
    throw new Error(`unexpected request: ${path}`);
  });
  const router = createRouter({
    routeTree: rootRoute.addChildren([...capabilityRoutes]),
    history: createMemoryHistory({ initialEntries: ["/novels/11111111-1111-1111-1111-111111111111/knowledge/graph"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );

  expect(
    await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") }),
  ).toBeTruthy();
  expect(router.state.location.pathname).toBe("/setup");
  expect(screen.queryByText("lore graph placeholder")).toBeNull();
  expect(api.GET).toHaveBeenCalledWith("/api/setup/status");
});
