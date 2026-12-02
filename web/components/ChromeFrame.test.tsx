// @vitest-environment jsdom
/**
 * The shell's single Suspense boundary (#1034): a lazily loaded capability
 * chunk gets a named wait inside the one main landmark — never a blank
 * page. Standalone mode keeps the frame free of the router-dependent chrome
 * (the rail and the topbar are guarded out), so this file pins the boundary
 * and the landmark, not the chrome.
 *
 * The registry guard (#1135 review): the explicit registration list proved
 * fragile — a fourth menu (the language chip) was simply forgotten. This
 * test discovers every MENU trigger in the chrome by `aria-haspopup="menu"`,
 * opens each, and requires the shell overlay flag to turn on and off with
 * the menu. A menu added later without `useShellOverlay` turns this red
 * without anyone maintaining a list. Chrome DIALOGS are outside this
 * attribute by design; the release-notes dialog is pinned where it lives
 * (`UpdateBanner.test.tsx`).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { client } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { de } from "@shell/lib/test/catalogs";

import { useShellOverlaysOpen } from "../lib/shellOverlays";
import { ChromeFrame } from "./ChromeFrame";

/** The client's methods as plain mocks; the real client's generics stay out. */
const api = client as unknown as Record<
  "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
  ReturnType<typeof vi.fn>
>;

function ok(): Response {
  return new Response(null, { status: 200 });
}

/** A chunk that is still on the wire: a promise that never settles is the
 *  exact state the audit delayed. */
function Pending(): never {
  throw new Promise(() => {});
}

/** The shell's overlay flag, read inside the provider — the seam the writing
 *  page consumes (#1135). */
function OverlayState() {
  return (
    <output data-testid="overlay-state">{useShellOverlaysOpen() ? "open" : "closed"}</output>
  );
}

const testRoot = createRootRoute({ component: () => <Outlet /> });
const chromePage = () => (
  <ChromeFrame>
    <OverlayState />
  </ChromeFrame>
);
const homeRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/",
  component: chromePage,
});
/** The rail's settings door resolves against a real route; the guard never
 *  navigates, but a Link must be able to name its target. */
const settingsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings",
  component: chromePage,
});

function renderChrome() {
  const router = createRouter({
    routeTree: testRoot.addChildren([homeRoute, settingsRoute]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  // The chrome's reads degrade honestly; the guard is about the menus, not
  // the data behind them.
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return {
        data: { locale: "de", theme: null, author_name: null, daily_goal_words: 500, email: null },
        response: ok(),
      };
    }
    if (path === "/api/writing/series") return { data: [], response: ok() };
    if (path === "/api/writing/novels") return { data: [], response: ok() };
    return { data: undefined, response: new Response(null, { status: 503 }) };
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  applyLocale("en");
});

it("names the chunk's wait inside the one main landmark (#1034)", async () => {
  applyLocale("de");
  render(
    <ChromeFrame standalone>
      <Pending />
    </ChromeFrame>,
  );

  const wait = await screen.findByTestId("shell-route-loading");
  expect(wait.textContent).toContain(de["shell.loadingPage"]);
  // The wait is announced by a region that fills after mount; the empty
  // first markup that makes that a change is pinned in ShellStatus.test.tsx.
  await waitFor(() => expect(within(wait).getByRole("status").textContent).toBe(de["shell.loadingPage"]));
  // The page's landmark set never doubles while the chunk arrives.
  expect(screen.getAllByRole("main")).toHaveLength(1);
});

it("the rail drawer answers Escape and returns focus to its door (#1138)", async () => {
  applyLocale("de");
  renderChrome();
  const door = await screen.findByRole("button", { name: de["shell.nav.label"] });
  expect(door.getAttribute("aria-expanded")).toBe("false");
  // The door announces what it opens: a dialog, not a menu.
  expect(door.getAttribute("aria-haspopup")).toBe("dialog");

  fireEvent.click(door);
  const drawer = await screen.findByRole("dialog", { name: de["shell.nav.label"] });
  expect(door.getAttribute("aria-expanded")).toBe("true");
  // The covered chrome is inert: the landmark and the header behind the
  // sheet, so a screen reader cannot browse or activate them.
  const main = screen.getByRole("main");
  expect(main.hasAttribute("inert")).toBe(true);
  const header = document.querySelector("header");
  expect(header?.hasAttribute("inert")).toBe(true);
  // The drawer is a shell overlay like the menus: the page under it stands
  // its ghost and its own traps down while it stands (#1135).
  await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("open"));
  // Opening lands focus on the drawer's own close — its first control, so
  // Shift+Tab wraps inside the sheet instead of walking back to the page.
  expect(document.activeElement).toBe(
    within(drawer).getByRole("button", { name: de["shell.rail.close"] }),
  );

  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: de["shell.nav.label"] })).toBeNull(),
  );
  expect(door.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(door);
  expect(main.hasAttribute("inert")).toBe(false);
  expect(header?.hasAttribute("inert")).toBe(false);
  await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("closed"));
});

it("the drawer yields the first Escape to the switcher menu inside it (#1138)", async () => {
  applyLocale("de");
  renderChrome();
  const door = await screen.findByRole("button", { name: de["shell.nav.label"] });
  fireEvent.click(door);
  const drawer = await screen.findByRole("dialog", { name: de["shell.nav.label"] });
  // The book switcher is a menu inside the drawer; its Escape closes only
  // the menu, the drawer answers the next press — the page's drawer rule.
  fireEvent.click(within(drawer).getByRole("button", { name: de["shell.rail.switcher"] }));
  const menu = await screen.findByRole("menu");
  // The menu renders into <body>, outside the drawer's transform/overflow
  // clip (#1138 review) — fixed positioning inside the sheet was cut off.
  expect(menu.parentElement).toBe(document.body);
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  expect(screen.getByRole("dialog", { name: de["shell.nav.label"] })).toBeTruthy();
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: de["shell.nav.label"] })).toBeNull(),
  );
});

it("a window that reaches the desk breakpoint closes the drawer (#1138)", async () => {
  const listeners: Array<() => void> = [];
  const query = {
    matches: false,
    media: "(min-width: 64rem)",
    addEventListener: (_: string, callback: () => void) => listeners.push(callback),
    removeEventListener: () => {},
  };
  vi.stubGlobal("matchMedia", vi.fn(() => query));
  applyLocale("de");
  renderChrome();
  const door = await screen.findByRole("button", { name: de["shell.nav.label"] });
  fireEvent.click(door);
  const drawer = await screen.findByRole("dialog", { name: de["shell.nav.label"] });
  // The switcher's menu stands when the breakpoint arrives: it is portaled to
  // <body>, so a rail close that forgot it would leave it floating with no
  // trigger behind it.
  fireEvent.click(within(drawer).getByRole("button", { name: de["shell.rail.switcher"] }));
  expect(await screen.findByRole("menu")).toBeTruthy();
  // The header behind the sheet is inert too, not only the landmark.
  expect(document.querySelector("header")?.hasAttribute("inert")).toBe(true);
  act(() => {
    query.matches = true;
    for (const callback of listeners) callback();
  });
  expect(screen.queryByRole("dialog", { name: de["shell.nav.label"] })).toBeNull();
  expect(screen.queryByRole("menu")).toBeNull();
  // The door is hidden at the desk breakpoint; the keyboard goes to the main
  // landmark (the page's own programmatic focus target) instead of falling to
  // <body>.
  expect(document.activeElement).toBe(screen.getByRole("main"));
  // And that target stays out of the tab order: -1 is focusable, 0 is not
  // what a landmark should be (Sonar typescript:S6845).
  expect(screen.getByRole("main").getAttribute("tabindex")).toBe("-1");
});

it("every menu trigger in the chrome registers as a shell overlay (#1135 guard)", async () => {
  renderChrome();
  await screen.findByTestId("overlay-state");

  // Discover, never enumerate: a menu added later is covered the day it
  // renders, and one added without the hook turns this red.
  const triggers = await waitFor(() => {
    const found = Array.from(
      document.querySelectorAll<HTMLButtonElement>('[aria-haspopup="menu"]'),
    );
    expect(found.length).toBeGreaterThan(0);
    return found;
  });

  for (const trigger of triggers) {
    fireEvent.click(trigger);
    // The trigger opens a menu — the attribute is not lying.
    expect(await screen.findByRole("menu")).toBeTruthy();
    // The registry sees it while it stands.
    await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("open"));

    // The menu's own Escape closes it; the registry clears with it.
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("closed"));
  }
});
