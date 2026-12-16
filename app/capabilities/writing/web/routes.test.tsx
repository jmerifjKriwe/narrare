// @vitest-environment jsdom
/**
 * The writing capability's `/` gate — the shelf's door after the W3 handover.
 * Driven through a real router over the real root route with the generated
 * capability table (the app's own composition), so the gate's redirect lands
 * on setup's real `/setup` door, not a harness stub. A fresh entry is the
 * browser-refresh shape: the gate must answer from the status it asks, never
 * from a remembered variant. The shelf itself is mocked at its module boundary
 * so the gate's choice is what this file pins (the shelf's own contract lives
 * in ShelfPage.test); the welcome it redirects to renders for real. The API
 * client is mocked at its module boundary — the request's truth is the
 * backend's and the E2E's.
 */
import { Suspense, type ComponentType, type ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, render, screen, waitFor } from "@testing-library/react";

// Full-suite load: renders RouterProvider; see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: {
    GET: vi.fn(),
    POST: vi.fn(),
    PATCH: vi.fn(),
    PUT: vi.fn(),
    DELETE: vi.fn(),
  },
}));

// The shelf's own face, mocked so the gate's choice is observable here; the
// shelf's contract lives in ShelfPage.test and the E2E pins it on the real stack.
vi.mock("./ShelfPage", () => ({ ShelfPage: () => <p>shelf placeholder</p> }));
// The workspace's face, mocked for the same reason (W4 Task 11): this file
// pins the gate, WorkspacePage.test pins the page.
vi.mock("./WorkspacePage", () => ({ WorkspacePage: () => <p>workspace placeholder</p> }));
// The dock faces, mocked at their module boundaries for the same reason:
// the factories' lazy loaders resolve to these modules, so rendering a
// factory route's component proves which face it mounts without loading
// the real docks (their contracts live in their own test files).
vi.mock("./LoreGraphDock", () => ({ LoreGraphDock: () => <p>lore dock face</p> }));
vi.mock("./chat/ChatDock", () => ({
  ChatDock: () => <p>chat dock face</p>,
  ChatHost: ({ children }: { children?: ReactNode }) => <>{children}</>,
}));
// The statistics page's face, mocked for the same reason (Task 4):
// this file pins the gate, StatisticsPage.test pins the page.
vi.mock("./StatisticsPage", () => ({ StatisticsPage: () => <p>statistics placeholder</p> }));
// The series canvas's face, mocked for the same reason (Contract 2.6
// Task 1): this file pins the gate, SeriesCanvasPage.test pins the page.
vi.mock("./SeriesCanvasPage", () => ({
  SeriesCanvasPage: () => <p>series canvas placeholder</p>,
}));

import { capabilityRoutes } from "@shell/lib/generated/routes";
import { dockRoutes, workspaceRoute } from "./routes";
import { t } from "@shell/lib/i18n";
import { queryClient } from "@shell/lib/query";
import { rootRoute } from "@shell/routes/__root";
import { apiMock, reply } from "@shell/lib/test/api";
import { settings } from "@shell/lib/test/fixtures";

const api = apiMock();

type StatusAnswer = ReturnType<typeof reply.get<"/api/setup/status", 200>>;

/** The shell root's settings read always answers (the pre-paint gate opens
 *  on it); the gate's status read answers what the case scripts. */
function scriptStatus(answer: () => Promise<StatusAnswer>) {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings());
    }
    if (path === "/api/setup/status") return answer();
    throw new Error(`unexpected request: ${path}`);
  });
}

function renderTree(path: string) {
  const router = createRouter({
    routeTree: rootRoute.addChildren([...capabilityRoutes]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the / shelf gate", () => {
  it("redirects an unconfigured instance to the welcome at /setup", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: false }));
    const router = renderTree("/");

    // The gate hands the unconfigured instance to setup's door, and the real
    // welcome answers there — not a not-found, not a shelf.
    expect(
      await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") }),
    ).toBeTruthy();
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.queryByText("shelf placeholder")).toBeNull();
    expect(api.GET).toHaveBeenCalledWith("/api/setup/status");
  });

  it("shows the shelf once setup is complete — a fresh load of /", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: true }));
    const router = renderTree("/");

    expect(await screen.findByText("shelf placeholder")).toBeTruthy();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.queryByText(t("setup.welcome.heroTitle"))).toBeNull();
  });

  it("suspends while the status is in flight — nothing invented", async () => {
    let resolveStatus!: (answer: StatusAnswer) => void;
    scriptStatus(
      () =>
        new Promise<StatusAnswer>((resolve) => {
          resolveStatus = resolve;
        }),
    );
    renderTree("/");

    // The status ask goes out as the route loads, and neither the shelf nor
    // a redirect is on screen while the one fact is outstanding.
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/setup/status"));
    expect(screen.queryByText("shelf placeholder")).toBeNull();
    expect(screen.queryByText(t("setup.welcome.heroTitle"))).toBeNull();

    resolveStatus(reply.get("/api/setup/status", 200, { complete: true }));
    expect(await screen.findByText("shelf placeholder")).toBeTruthy();
  });

});

describe("the /novels/$novelId workspace gate (W4 Task 11)", () => {
  it("shows the workspace once setup is complete", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: true }));
    const router = renderTree("/novels/11111111-1111-1111-1111-111111111111");

    expect(await screen.findByText("workspace placeholder")).toBeTruthy();
    expect(router.state.location.pathname).toBe("/novels/11111111-1111-1111-1111-111111111111");
    expect(screen.queryByText("shelf placeholder")).toBeNull();
  });

  it("hands an unconfigured instance to the welcome — the same gate as the shelf", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: false }));
    const router = renderTree("/novels/11111111-1111-1111-1111-111111111111");

    expect(
      await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") }),
    ).toBeTruthy();
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.queryByText("workspace placeholder")).toBeNull();
  });
});

describe("the workspace dock factories", () => {
  it("the lore factory mounts at lore under the workspace route and keeps a named entity selection", async () => {
    const route = dockRoutes[0](workspaceRoute);
    const options = route.options as unknown as {
      path: string;
      getParentRoute: () => unknown;
      component: ComponentType;
      validateSearch?: (search: Record<string, unknown>) => unknown;
    };
    expect(options.path).toBe("lore");
    expect(options.getParentRoute()).toBe(workspaceRoute);
    // The component is a React.lazy wrapper (routes.tsx), never the inner
    // component itself — identity is proven by resolving it through
    // Suspense to the mocked LoreGraphDock face.
    const LoreFace = options.component;
    render(
      <Suspense fallback={<p>loading dock face</p>}>
        <LoreFace />
      </Suspense>,
    );
    expect(await screen.findByText("lore dock face")).toBeTruthy();
    const validateSearch = options.validateSearch;
    expect(validateSearch?.({ entity: "Mira" })).toEqual({ entity: "Mira" });
    expect(validateSearch?.({ entity: "" })).toEqual({});
    expect(validateSearch?.({ entity: 42 })).toEqual({});
    expect(validateSearch?.({})).toEqual({});
  });

  it("the narratrix factory mounts the free chat at narratrix under the workspace route", async () => {
    const route = dockRoutes[1](workspaceRoute);
    const options = route.options as unknown as {
      path: string;
      getParentRoute: () => unknown;
      component: ComponentType;
    };
    expect(options.path).toBe("narratrix");
    expect(options.getParentRoute()).toBe(workspaceRoute);
    const ChatFace = options.component;
    render(
      <Suspense fallback={<p>loading dock face</p>}>
        <ChatFace />
      </Suspense>,
    );
    expect(await screen.findByText("chat dock face")).toBeTruthy();
  });
});
describe("the /statistics gate", () => {
  it("redirects an unconfigured instance to the welcome at /setup", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: false }));
    const router = renderTree("/statistics");

    expect(
      await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") }),
    ).toBeTruthy();
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.queryByText("statistics placeholder")).toBeNull();
  });

  it("shows the statistics page once setup is complete", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: true }));
    renderTree("/statistics");

    expect(await screen.findByText("statistics placeholder")).toBeTruthy();
  });
});

describe("the /series/$seriesId canvas gate (Contract 2.6 Task 1)", () => {
  it("shows the canvas once setup is complete", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: true }));
    renderTree("/series/se1");

    expect(await screen.findByText("series canvas placeholder")).toBeTruthy();
    expect(screen.queryByText("shelf placeholder")).toBeNull();
  });

  it("hands an unconfigured instance to the welcome — the same gate as the shelf", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: false }));
    const router = renderTree("/series/se1");

    expect(
      await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") }),
    ).toBeTruthy();
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.queryByText("series canvas placeholder")).toBeNull();
  });
});
