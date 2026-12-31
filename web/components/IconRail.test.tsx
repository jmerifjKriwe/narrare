// @vitest-environment jsdom
/**
 * The icon rail — the W4 chrome draft (chrome-rail-topbar, light face wins)
 * ported onto the shell's tokens: the brand head, the book switcher with
 * its real novels menu, the nav (Bücherregal live, the four later-wave
 * doors honestly disabled), and the foot (interim sync dot, the real
 * tri-state theme toggle, the user block with its author_name → email
 * fallback and no tier). Driven over a bare router with the API client
 * mocked at its module boundary — the queries, the theme module and the
 * locale store are real.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: {
    GET: vi.fn(),
    POST: vi.fn(),
    PATCH: vi.fn(),
    PUT: vi.fn(),
    DELETE: vi.fn(),
  },
}));

import type { Novel } from "@shell/lib/api/client";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { setSaveStatus } from "@shell/lib/saveStatus";
import { ShellOverlayProvider, useShellOverlaysOpen } from "@shell/lib/shellOverlays";
import { applyTheme } from "@shell/lib/theme";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";
import { FOCUS, SERIF } from "@shell/ui/card";
import { IconRail } from "./IconRail";

const api = apiMock();

/** A novel row as the API answers it. */
function novelRow(overrides: Partial<Novel> & { id: string; title: string }): Novel {
  return {
    genre: null,
    blurb: null,
    author: null,
    language: null,
    chapter_count: 0,
    word_count: 0,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-10T10:00:00Z",
    last_exported_at: null,
    status: null,
    series_title: null,
    series_volume: null,
    inherit_series_voice: true,
    archived_at: null,
    target_words: null,
    ...overrides,
  };
}

const DEAD_SIGNAL = novelRow({
  id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  title: "Dead Signal",
  genre: "Science Fiction",
  word_count: 3384,
  chapter_count: 3,
  target_words: 65000,
  status: "draft",
  series_title: "Tiefsee-Chroniken",
  series_volume: 1,
  inherit_series_voice: true,
  updated_at: "2026-11-14T10:00:00Z",
});
const WINTERHAUS = novelRow({
  id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
  title: "Winterhaus",
  word_count: 1200,
  chapter_count: 2,
  updated_at: "2026-11-10T10:00:00Z",
});
const ARCHIVED = novelRow({
  id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
  title: "Archivbuch",
  archived_at: "2026-11-12T08:00:00Z",
  updated_at: "2026-11-15T10:00:00Z",
});
const ROWS = [DEAD_SIGNAL, WINTERHAUS, ARCHIVED];

let novelsAnswer: () => Promise<
  ReturnType<typeof reply.get<"/api/writing/novels", 200>> | ReturnType<typeof reply.get<"/api/writing/novels", 422>>
>;
let authorName: string | null;
let email: string | null;
let storedTheme: string | null;

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get(
        "/api/settings",
        200,
        settings({ locale: "de", theme: storedTheme, author_name: authorName, email }),
      );
    }
    if (path === "/api/writing/novels") return novelsAnswer();
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation((path: string) => {
    throw new Error(`unexpected PATCH: ${path}`);
  });
}

/** A strict 200 theme write that records the server's stored choice. */
function themeWrite(theme: string | null) {
  const answer = reply.patch("/api/settings/theme", 200, { theme });
  const check = strictReply(answer, { body: { theme } });
  return (path: string, init?: unknown) => {
    const delivered = check(path, init);
    storedTheme = theme;
    return delivered;
  };
}

/** A bare router: the rail under test, a home route for its links, and no
 *  shell chrome around it — this file pins the rail itself. */
const testRoot = createRootRoute({ component: () => <Outlet /> });
const homeRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/",
  component: () => (
    <>
      <p>home</p>
      <IconRail />
    </>
  ),
});
const railRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/rail-test",
  component: () => <IconRail />,
});
/** The workspace route's harness face (W4 Task 11): the rail's editor door
 *  and switcher rows navigate here; the page itself is the capability's. */
const novelRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId",
  component: () => (
    <>
      <p>workspace</p>
      <IconRail />
    </>
  ),
});
/** The lore graph's harness face (W5 Task 3): the rail's Wissen door
 *  navigates here and wears its active face on this route. */
const graphRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/knowledge/graph",
  component: () => (
    <>
      <p>graph</p>
      <IconRail />
    </>
  ),
});
/** The dossiers' harness face (W5 Task 5): the Wissen area's second
 *  surface — the door keeps opening the graph, but wears its active face
 *  here too. */
const dossiersRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/knowledge/dossiers",
  component: () => (
    <>
      <p>dossiers</p>
      <IconRail />
    </>
  ),
});
/** The sources archive's harness face (W5 Task 6): the Wissen area's third
 *  surface — the same active-face rule, one area with three doors. */
const sourcesRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/knowledge/sources",
  component: () => (
    <>
      <p>sources</p>
      <IconRail />
    </>
  ),
});
/** The chronology's harness face (W6 Task 3): the rail's Planung door
 *  navigates here and wears its active face on this route. */
const timelineRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/planning/timeline",
  component: () => (
    <>
      <p>timeline</p>
      <IconRail />
    </>
  ),
});
/** The storyboard's harness face (W6 Task 4): the Planung area's second
 *  surface — the door keeps opening the timeline, but wears its active
 *  face here too. */
const storyboardRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/planning/storyboard",
  component: () => (
    <>
      <p>storyboard</p>
      <IconRail />
    </>
  ),
});
/** The causality strip's harness face (W6 Task 5): the Planung area's third
 *  surface — the same active-face rule. */
const causalityRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId/planning/causality",
  component: () => (
    <>
      <p>causality</p>
      <IconRail />
    </>
  ),
});

/** The settings surface's harness face (W7 Task 3): the gear door's target —
 *  the one global route (no book param), where the door wears its active face. */
const settingsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings",
  component: () => (
    <>
      <p>settings</p>
      <IconRail />
    </>
  ),
});
/** The hub's three subpages (#981; Usage joined with contract 2.8): the gear
 *  door marks the settings area, so its active face stands on them too —
 *  never the shelf's. */
const aiRulesRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/ai-regeln",
  component: () => (
    <>
      <p>ai-rules</p>
      <IconRail />
    </>
  ),
});
const promptsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/prompts",
  component: () => (
    <>
      <p>prompts</p>
      <IconRail />
    </>
  ),
});
const usageRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/usage",
  component: () => (
    <>
      <p>usage</p>
      <IconRail />
    </>
  ),
});

/** The statistics page (#1037): writing's second shelf surface — the
 *  shelf door marks the writing area there, never a door of its own. */
const statisticsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/statistics",
  component: () => (
    <>
      <p>statistics</p>
      <IconRail />
    </>
  ),
});

/** The scratchpad page (#2.7): the notes door's global target — no book
 *  param, where the door wears its active face. */
const notesRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/notes",
  component: () => (
    <>
      <p>notes</p>
      <IconRail />
    </>
  ),
});

function renderRail(path = "/rail-test") {
  const router = createRouter({
    routeTree: testRoot.addChildren([
      homeRoute,
      railRoute,
      novelRoute,
      graphRoute,
      dossiersRoute,
      sourcesRoute,
      timelineRoute,
      storyboardRoute,
      causalityRoute,
      settingsRoute,
      aiRulesRoute,
      promptsRoute,
      usageRoute,
      statisticsRoute,
      notesRoute,
    ]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ShellOverlayProvider>
        <RouterProvider router={router} />
        <OverlayState />
      </ShellOverlayProvider>
    </QueryClientProvider>,
  );
  return router;
}

/** The shell's overlay flag, read beside the rail — the seam the writing page
 *  consumes (#1135). */
function OverlayState() {
  return (
    <output data-testid="overlay-state">{useShellOverlaysOpen() ? "open" : "closed"}</output>
  );
}

beforeEach(() => {
  novelsAnswer = async () => reply.get("/api/writing/novels", 200, ROWS);
  authorName = "H. Calder";
  email = "h.calder@station7.de";
  storedTheme = null;
  scriptApi();
  localStorage.clear();
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  applyLocale("de");
  applyTheme(null);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  applyLocale(null);
  applyTheme(null);
  localStorage.clear();
  setSaveStatus("idle");
});

describe("the rail — brand and book switcher", () => {
  it("the brand head names the atelier and links home", async () => {
    renderRail();
    const brand = await screen.findByRole("link", { name: catalogText(de, "app.title") });
    expect(brand.getAttribute("href")).toBe("/");
    expect(brand.textContent).toContain("N");
    expect(screen.getByText(catalogText(de, "shell.brand.tagline"))).toBeTruthy();
  });

  it("the switcher chip names the active book — the latest-edited unarchived", async () => {
    renderRail();
    // The archived row is the newest, but archived books never lead. The
    // cover monogram rides the name with the title (WCAG 2.5.3).
    const trigger = await screen.findByRole("button", {
      name: t("shell.rail.switcher.named", { title: "DS Dead Signal" }),
    });
    // The cover chip wears the cover system's monogram.
    expect(trigger.textContent).toContain("DS");
    expect(trigger.textContent).toContain("Dead Signal");
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
  });

  it("the menu lists the real novels with their facts, the count, and the new-book door", async () => {
    const router = renderRail();
    fireEvent.click(await screen.findByRole("button", { name: /Aktives Buch/ }));

    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.menu.title") });
    expect(within(menu).getByText(t("shell.rail.menu.count", { count: 2 }))).toBeTruthy();
    // The active book leads the menu's mark; every row opens its book's
    // workspace (W4 Task 11).
    const dead = within(menu).getByRole("menuitem", { name: /Dead Signal/ });
    expect(dead.getAttribute("aria-current")).toBe("true");
    expect(dead.textContent).toContain("Science Fiction");
    expect(dead.textContent).toContain("5 %");
    expect(dead.textContent).toContain(catalogText(de, "writing.shelf.status.draft"));
    const winter = within(menu).getByRole("menuitem", { name: /Winterhaus/ });
    expect(winter.getAttribute("aria-current")).toBeNull();
    expect(winter.textContent).toContain(t("writing.shelf.chapters", { count: 2 }));
    // The archived book is not a switchable work.
    expect(within(menu).queryByText("Archivbuch")).toBeNull();
    // The draft's new-book action stands; the shelf owns the create dialog.
    expect(within(menu).getByRole("menuitem", { name: catalogText(de, "shell.rail.newBook") })).toBeTruthy();
    fireEvent.click(winter);
    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/novels/${WINTERHAUS.id}`),
    );
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("the menu walks with the arrows, Escape closes and returns focus, an outside press closes", async () => {
    renderRail();
    const trigger = await screen.findByRole("button", { name: /Aktives Buch/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitem");
    expect(items[0]).toBeDefined();
    expect(items[1]).toBeDefined();
    expect(items[2]).toBeDefined();
    expect(document.activeElement).toBe(items[0]);

    fireEvent.keyDown(items[0]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[2]);
    // Wrap at the end.
    fireEvent.keyDown(items[2]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0]!, { key: "ArrowUp" });
    expect(document.activeElement).toBe(items[2]);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);

    // An outside press closes without stealing focus.
    fireEvent.click(trigger);
    await screen.findByRole("menu");
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("registers the open switcher as a shell overlay (#1135)", async () => {
    renderRail();
    const trigger = await screen.findByRole("button", { name: /Aktives Buch/ });
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");

    fireEvent.click(trigger);
    await screen.findByRole("menu");
    // The shell flag stands while the menu does, so the writing page's ghost
    // stands its capture-phase Escape down for this press.
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("closed"));
  });

  it("an unreachable list degrades honestly — no invented book", async () => {
    novelsAnswer = async () =>
      reply.get("/api/writing/novels", 422, {
        detail: [{ loc: ["query", "include_archived"], msg: "down", type: "value_error" }],
      });
    renderRail();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "shell.rail.switcher") });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText(catalogText(de, "shell.rail.menu.unavailable"))).toBeTruthy();
    expect(within(menu).queryByRole("menuitem", { name: /Dead Signal/ })).toBeNull();
  });

  it("an empty library answers the honest empty line and the new-book door", async () => {
    novelsAnswer = async () => reply.get("/api/writing/novels", 200, []);
    const router = renderRail();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "shell.rail.switcher") });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText(catalogText(de, "shell.rail.menu.empty"))).toBeTruthy();
    fireEvent.click(within(menu).getByRole("menuitem", { name: catalogText(de, "shell.rail.newBook") }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });
});

describe("the rail — nav", () => {
  it("Bücherregal links home and wears the active face on /", async () => {
    renderRail("/");
    const shelf = await screen.findByRole("link", { name: catalogText(de, "shell.nav.shelf") });
    expect(shelf.getAttribute("href")).toBe("/");
    expect(shelf.getAttribute("aria-current")).toBe("page");
  });

  it("Notizen links to /notes globally and wears the active face there (2.7)", async () => {
    renderRail("/notes");
    const notes = await screen.findByRole("link", { name: catalogText(de, "shell.nav.notes") });
    expect(notes.getAttribute("href")).toBe("/notes");
    expect(notes.getAttribute("aria-current")).toBe("page");
    cleanup();
    // Global like the gear: it opens with no book standing either.
    novelsAnswer = async () => reply.get("/api/writing/novels", 200, []);
    renderRail("/rail-test");
    const global = await screen.findByRole("link", { name: catalogText(de, "shell.nav.notes") });
    expect(global.getAttribute("href")).toBe("/notes");
    expect(global.getAttribute("aria-current")).toBeNull();
  });

  it("Bücherregal is not current away from home", async () => {
    renderRail("/rail-test");
    const shelf = await screen.findByRole("link", { name: catalogText(de, "shell.nav.shelf") });
    expect(shelf.getAttribute("aria-current")).toBeNull();
  });

  it("the editor door opens the active book's workspace — current on a workspace route", async () => {
    renderRail();
    const editor = await screen.findByRole("link", { name: catalogText(de, "shell.nav.editor") });
    expect(editor.getAttribute("href")).toBe(`/novels/${DEAD_SIGNAL.id}`);
    expect(editor.getAttribute("aria-current")).toBeNull();
    cleanup();
    renderRail(`/novels/${WINTERHAUS.id}`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.editor") });
    expect(current.getAttribute("aria-current")).toBe("page");
    // The switcher's active book is the route's own, not the hero rule's.
    expect(
      screen.getByRole("button", { name: t("shell.rail.switcher.named", { title: "W Winterhaus" }) }),
    ).toBeTruthy();
  });

  it("with no book standing the editor waits disabled — the two later-wave doors keep their notes", async () => {
    novelsAnswer = async () => reply.get("/api/writing/novels", 200, []);
    renderRail();
    const editor = await screen.findByRole("button", { name: catalogText(de, "shell.nav.editor") });
    expect(editor.hasAttribute("disabled")).toBe(true);
    expect(editor.getAttribute("title")).toBe(catalogText(de, "shell.nav.editor.note"));
    for (const [label, note] of [
      [catalogText(de, "shell.nav.knowledge"), catalogText(de, "shell.nav.knowledge.note")],
      [catalogText(de, "shell.nav.planning"), catalogText(de, "shell.nav.planning.note")],
    ] as const) {
      const button = screen.getByRole("button", { name: label });
      expect(button.hasAttribute("disabled")).toBe(true);
      expect(button.getAttribute("title")).toBe(note);
    }
    // Einstellungen is global — it opens with no book standing (W7 Task 3).
    const gear = screen.getByRole("link", { name: catalogText(de, "shell.nav.settings") });
    expect(gear.getAttribute("href")).toBe("/settings");
  });

  it("the Wissen door opens the active book's lore graph — current on the graph route (Task 3)", async () => {
    renderRail();
    // Once the books stand, Wissen is a live door to the active book's graph.
    const wissen = await screen.findByRole("link", { name: catalogText(de, "shell.nav.knowledge") });
    expect(wissen.getAttribute("href")).toBe(`/novels/${DEAD_SIGNAL.id}/knowledge/graph`);
    expect(wissen.getAttribute("aria-current")).toBeNull();
    cleanup();
    renderRail(`/novels/${WINTERHAUS.id}/knowledge/graph`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.knowledge") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/knowledge/graph`);
  });

  it("the Wissen door wears its active face on the dossiers route too — one area, two surfaces (Task 5)", async () => {
    // The door keeps opening the graph (the area's first surface); the
    // dossiers are reached through the surfaces' own sibling doors. The
    // active face marks the AREA, so it stands on both routes.
    renderRail(`/novels/${WINTERHAUS.id}/knowledge/dossiers`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.knowledge") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/knowledge/graph`);
  });

  it("the Wissen door wears its active face on the sources route too — one area, three surfaces (Task 6)", async () => {
    renderRail(`/novels/${WINTERHAUS.id}/knowledge/sources`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.knowledge") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/knowledge/graph`);
  });

  it("the Planung door opens the active book's chronology — current on the timeline route (W6 Task 3)", async () => {
    renderRail();
    // Once the books stand, Planung is a live door to the active book's
    // timeline — the planning capability's first surface.
    const planung = await screen.findByRole("link", { name: catalogText(de, "shell.nav.planning") });
    expect(planung.getAttribute("href")).toBe(`/novels/${DEAD_SIGNAL.id}/planning/timeline`);
    expect(planung.getAttribute("aria-current")).toBeNull();
    cleanup();
    renderRail(`/novels/${WINTERHAUS.id}/planning/timeline`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.planning") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/planning/timeline`);
  });

  it("the Planung door wears its active face on the storyboard route too — one area, two surfaces (W6 Task 4)", async () => {
    // The door keeps opening the timeline (the area's first surface); the
    // storyboard is reached through the surfaces' own sub-nav doors. The
    // active face marks the AREA, so it stands on both routes.
    renderRail(`/novels/${WINTERHAUS.id}/planning/storyboard`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.planning") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/planning/timeline`);
  });

  it("the Planung door wears its active face on the causality route too — one area, three surfaces (W6 Task 5)", async () => {
    renderRail(`/novels/${WINTERHAUS.id}/planning/causality`);
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.planning") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe(`/novels/${WINTERHAUS.id}/planning/timeline`);
  });

  it("the gear door goes live — it opens /settings and wears the active face there (W7 Task 3)", async () => {
    renderRail();
    // The last later-wave door is live: the settings capability's own route.
    const gear = await screen.findByRole("link", { name: catalogText(de, "shell.nav.settings") });
    expect(gear.getAttribute("href")).toBe("/settings");
    expect(gear.getAttribute("aria-current")).toBeNull();
    cleanup();
    renderRail("/settings");
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.settings") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe("/settings");
  });

  it("the gear door marks the settings area on the hub's subpages too (#981)", async () => {
    for (const path of ["/settings/ai-regeln", "/settings/prompts", "/settings/usage"]) {
      renderRail(path);
      const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.settings") });
      expect(current.getAttribute("aria-current")).toBe("page");
      // The door still opens the area's first surface; the shelf is not
      // current there.
      expect(current.getAttribute("href")).toBe("/settings");
      // The active face agrees with the mark — not the muted inactive one.
      expect(current.className).toContain("border-primary/20");
      expect(current.className).toContain("bg-primary/10");
      expect(current.className).toContain("text-primary");
      expect(
        screen.getByRole("link", { name: catalogText(de, "shell.nav.shelf") }).getAttribute("aria-current"),
      ).toBeNull();
      cleanup();
      queryClient.clear();
    }
  });

  it("the shelf door marks the statistics page as the writing area (#1037)", async () => {
    renderRail("/statistics");
    const current = await screen.findByRole("link", { name: catalogText(de, "shell.nav.shelf") });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe("/");
    expect(
      screen.getByRole("link", { name: catalogText(de, "shell.nav.settings") }).getAttribute("aria-current"),
    ).toBeNull();
  });
});

describe("the rail — foot: sync, theme, user", () => {
  it("the sync dot rests at Gespeichert — the idle/saved green face", async () => {
    renderRail();
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
  });

  it("the sync dot speaks the live owner's three faces — one state with the topbar", async () => {
    renderRail();
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
    act(() => setSaveStatus("saving"));
    expect(await screen.findByText(catalogText(de, "shell.rail.saving"))).toBeTruthy();
    expect(screen.getByTitle(catalogText(de, "shell.rail.saving.note"))).toBeTruthy();
    act(() => setSaveStatus("failed"));
    expect(await screen.findByText(catalogText(de, "shell.rail.failed"))).toBeTruthy();
    expect(screen.getByTitle(catalogText(de, "shell.rail.failed.note"))).toBeTruthy();
    act(() => setSaveStatus("saved"));
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
  });

  it("the theme toggle cycles system → light → dark, applying and PATCHing each step", async () => {
    renderRail();
    const toggle = await screen.findByRole("button", { name: /Erscheinungsbild/ });
    expect(toggle.getAttribute("aria-label")).toBe(
      t("shell.rail.theme", { current: catalogText(de, "shell.theme.system"), next: catalogText(de, "shell.theme.light") }),
    );

    api.PATCH.mockImplementationOnce(themeWrite("light"));
    fireEvent.click(toggle);
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "light" } });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Erscheinungsbild/ }).getAttribute("aria-label")).toBe(
        t("shell.rail.theme", { current: catalogText(de, "shell.theme.light"), next: catalogText(de, "shell.theme.dark") }),
      ),
    );

    api.PATCH.mockImplementationOnce(themeWrite("dark"));
    fireEvent.click(screen.getByRole("button", { name: /Erscheinungsbild/ }));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    // The row's answer drives the next step — wait for it before clicking.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Erscheinungsbild/ }).getAttribute("aria-label")).toBe(
        t("shell.rail.theme", { current: catalogText(de, "shell.theme.dark"), next: catalogText(de, "shell.theme.system") }),
      ),
    );

    // The third step hands the choice back to the system.
    api.PATCH.mockImplementationOnce(themeWrite(null));
    fireEvent.click(screen.getByRole("button", { name: /Erscheinungsbild/ }));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBeUndefined());
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: null } });
    expect(api.PATCH.mock.results.map((result) => result.type)).toEqual(["return", "return", "return"]);
    for (const result of api.PATCH.mock.results) {
      expect((result.value as { response?: Response }).response?.status).toBe(200);
    }
  });

  it("a refused theme write restores the prior appearance", async () => {
    renderRail();
    const toggle = await screen.findByRole("button", { name: /Erscheinungsbild/ });
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings/theme", 409, { detail: "refused" }), {
        body: { theme: "light" },
      }),
    );
    fireEvent.click(toggle);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    // The optimistic light gave way back to the system's own.
    await waitFor(() => expect(document.documentElement.dataset.theme).toBeUndefined());
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });

  it("the user block names author_name with its initials — no tier", async () => {
    renderRail();
    expect(await screen.findByText("H. Calder")).toBeTruthy();
    expect(screen.getByText("HC")).toBeTruthy();
    expect(screen.queryByText(/Pro|Free|Tier/)).toBeNull();
  });

  it("without an author name the email label answers, initials from the email", async () => {
    authorName = null;
    renderRail();
    expect(await screen.findByText("h.calder@station7.de")).toBeTruthy();
    expect(screen.getByText("HC")).toBeTruthy();
  });

  it("with neither name nor email the block stays an honest profile neutral", async () => {
    authorName = null;
    email = null;
    renderRail();
    expect(await screen.findByText(catalogText(de, "shell.rail.user"))).toBeTruthy();
    expect(screen.queryByText("HC")).toBeNull();
  });
});

describe("the book switcher menu — the migrated faces (Task 11 pins)", () => {
  const TRIGGER_FACE =
    `flex w-full flex-col items-center justify-center gap-0.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-low p-1 transition-colors hover:border-primary group-hover/rail:flex-row group-hover/rail:justify-between group-hover/rail:gap-1.5 group-hover/rail:p-1.5 pointer-coarse:flex-row pointer-coarse:justify-between pointer-coarse:gap-1.5 pointer-coarse:p-1.5 max-lg:flex-row max-lg:justify-between max-lg:gap-1.5 max-lg:p-1.5 ${FOCUS}`;
  const PANEL_FACE =
    "z-50 w-60 space-y-1.5 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-2.5 shadow-overlay";
  const bookFace = (activeBook: boolean) =>
    `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] border p-2 text-left transition-colors ${
      activeBook ? "border-primary/30 bg-primary/10" : "border-transparent hover:bg-surface-container-low"
    } ${FOCUS}`;
  const NEW_BOOK_FACE =
    `flex w-full items-center gap-2 rounded-[var(--radius-control)] px-2 py-1.5 text-meta font-semibold text-primary transition-colors hover:bg-primary/10 ${FOCUS}`;

  function rectOf(r: { top: number; bottom: number; left: number; right: number; width: number; height: number }): DOMRect {
    return { x: r.left, y: r.top, toJSON: () => ({}), ...r } as DOMRect;
  }

  it("the trigger, panel, title row and rows wear the drafted faces in both states", async () => {
    renderRail();
    const trigger = await screen.findByRole("button", { name: /Aktives Buch/ });
    expect(trigger.className).toBe(TRIGGER_FACE);
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    // The bespoke glyph rides the trigger content — no shared indicator chevron.
    expect(trigger.querySelector("svg")?.getAttribute("width")).toBe("14");

    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.menu.title") });
    expect(menu.className).toBe(PANEL_FACE);
    expect(trigger.getAttribute("aria-controls")).toBe(menu.id);
    expect(trigger.className).toBe(TRIGGER_FACE);
    // The title row and its count.
    const titleRow = menu.firstElementChild;
    expect(titleRow?.className).toBe(
      "flex items-center justify-between px-2 py-1 text-eyebrow font-bold uppercase tracking-wider text-muted",
    );
    expect(titleRow?.lastElementChild?.className).toBe("font-mono text-foreground");
    expect(titleRow?.lastElementChild?.textContent).toBe(t("shell.rail.menu.count", { count: 2 }));
    // The book rows: active first (spot + active face), then the inactive.
    const rows = within(menu).getAllByRole("menuitem");
    expect(rows.map((row) => row.className)).toEqual([bookFace(true), bookFace(false), NEW_BOOK_FACE]);
    // The row's inner faces: the serif title line, the meta line.
    expect(
      [...rows[0]!.querySelectorAll("span")].some(
        (span) => span.className === `${SERIF} flex items-center justify-between gap-1 truncate text-meta font-bold text-foreground`,
      ),
    ).toBe(true);
    expect(
      [...rows[0]!.querySelectorAll("span")].some(
        (span) => span.className === "block truncate text-eyebrow text-muted",
      ),
    ).toBe(true);
    // The hairline above the new-book door.
    expect(
      [...menu.querySelectorAll("div")].some((div) => div.className === "h-px bg-border"),
    ).toBe(true);
  });

  it("the book row's text container is a direct row child (min-w-0 flex-1 can shrink and grow)", async () => {
    renderRail();
    const trigger = await screen.findByRole("button", { name: /Aktives Buch/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.menu.title") });
    const rows = within(menu).getAllByRole("menuitem");
    for (const row of [rows[0]!, rows[1]!]) {
      const container = [...row.querySelectorAll("span")].find(
        (span) => span.className === "min-w-0 flex-1",
      );
      expect(container, "the row text container").toBeDefined();
      // BASE carried min-w-0 flex-1 as a direct row child — the fix renders
      // it through the Menu's meta slot, which lands there too. Nested
      // inside the Menu's plain label wrapper it can neither shrink (long
      // titles spill past the panel) nor grow (the active dot leaves the
      // row's right edge).
      expect(container?.parentElement).toBe(row);
    }
  });

  it("the portal docks 4px right of the trigger, clamped into the viewport, re-measured on resize", async () => {
    renderRail();
    const trigger = await screen.findByRole("button", { name: /Aktives Buch/ });
    let triggerRect = { top: 50, bottom: 90, left: 60, right: 100, width: 40, height: 40 };
    const viewport = { width: 1000, height: 600 };
    const prevWidth = Object.getOwnPropertyDescriptor(window, "innerWidth");
    const prevHeight = Object.getOwnPropertyDescriptor(window, "innerHeight");
    const prevOffsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight");
    Object.defineProperty(window, "innerWidth", { configurable: true, value: viewport.width });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: viewport.height });
    // The panel measures 240x120 however the surface reads it (the bespoke
    // menu reads offsetHeight with a hardcoded 240 width; the shared Menu
    // reads the panel rect) — one stubbed size, one geometry.
    Object.defineProperty(HTMLElement.prototype, "offsetHeight", {
      configurable: true,
      get(this: HTMLElement) {
        return this.getAttribute?.("role") === "menu" ? 120 : 0;
      },
    });
    const rectSpy = vi
      .spyOn(Element.prototype, "getBoundingClientRect")
      .mockImplementation(function (this: Element) {
        if (this === trigger) return rectOf(triggerRect);
        if (this.getAttribute?.("role") === "menu")
          return rectOf({ top: 0, bottom: 120, left: 0, right: 240, width: 240, height: 120 });
        return rectOf({ top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 });
      });
    try {
      fireEvent.click(trigger);
      const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.menu.title") });
      // Docked beside the chip: left = trigger.right + 4, top = trigger.top.
      expect(menu.style.position).toBe("fixed");
      expect(menu.style.left).toBe("104px");
      expect(menu.style.top).toBe("50px");

      // The right-edge clamp: left stops at viewport - 8 - panelWidth.
      triggerRect = { ...triggerRect, left: 860, right: 900 };
      window.dispatchEvent(new Event("resize"));
      await waitFor(() => expect(menu.style.left).toBe("752px"));

      // The bottom clamp: top stops at viewport - 8 - panelHeight.
      triggerRect = { top: 550, bottom: 590, left: 60, right: 100, width: 40, height: 40 };
      window.dispatchEvent(new Event("resize"));
      await waitFor(() => expect(menu.style.top).toBe("472px"));
      expect(menu.style.left).toBe("104px");
    } finally {
      rectSpy.mockRestore();
      if (prevOffsetHeight) Object.defineProperty(HTMLElement.prototype, "offsetHeight", prevOffsetHeight);
      else delete (HTMLElement.prototype as { offsetHeight?: unknown }).offsetHeight;
      if (prevWidth) Object.defineProperty(window, "innerWidth", prevWidth);
      if (prevHeight) Object.defineProperty(window, "innerHeight", prevHeight);
    }
  });

  it("a pending list answers the pulse body between the title row and the new-book door — items never empty", async () => {
    novelsAnswer = () => new Promise(() => {});
    renderRail();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "shell.rail.switcher") });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.menu.title") });
    // The title row's count pulse and the body's pulse hold their places.
    expect(menu.querySelector("span.block.h-3.w-12.animate-pulse")?.className).toBe(
      "block h-3 w-12 animate-pulse rounded-[var(--radius-sm)] bg-soft",
    );
    expect(menu.querySelector("span.block.h-8.animate-pulse")?.className).toBe(
      "block h-8 animate-pulse rounded-[var(--radius-sm)] bg-soft",
    );
    // The new-book door stands alone as the one walkable row, and opening
    // lands on it (the bespoke menu's itemRefs[0] in this state).
    const items = within(menu).getAllByRole("menuitem");
    expect(items).toHaveLength(1);
    expect(items[0]?.textContent).toContain(catalogText(de, "shell.rail.newBook"));
    expect(document.activeElement).toBe(items[0]);
  });

  it("the error and empty bodies keep the new-book door walkable and focused on open", async () => {
    novelsAnswer = async () =>
      reply.get("/api/writing/novels", 422, {
        detail: [{ loc: ["query", "include_archived"], msg: "down", type: "value_error" }],
      });
    renderRail();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "shell.rail.switcher") }),
    );
    const failedMenu = await screen.findByRole("menu");
    expect(within(failedMenu).getByText(catalogText(de, "shell.rail.menu.unavailable"))).toBeTruthy();
    const failedItems = within(failedMenu).getAllByRole("menuitem");
    expect(failedItems).toHaveLength(1);
    expect(document.activeElement).toBe(failedItems[0]);

    cleanup();
    queryClient.clear();
    novelsAnswer = async () => reply.get("/api/writing/novels", 200, []);
    renderRail();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "shell.rail.switcher") }),
    );
    const emptyMenu = await screen.findByRole("menu");
    expect(within(emptyMenu).getByText(catalogText(de, "shell.rail.menu.empty"))).toBeTruthy();
    const emptyItems = within(emptyMenu).getAllByRole("menuitem");
    expect(emptyItems).toHaveLength(1);
    expect(document.activeElement).toBe(emptyItems[0]);
  });
});

