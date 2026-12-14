// @vitest-environment jsdom
/**
 * The topbar — the W4 chrome draft's semantic bar (56px) on the shell's
 * tokens: the breadcrumb (the shelf face per tile 7, the book face per the
 * live stage — light wins), the interim save chip, the real word chip, the
 * language chip as the real switcher (D17) and the honestly disabled
 * search chip (#882) with the platform's own shortcut (#1023). Driven over a bare router with the API client mocked
 * at its module boundary; the queries and the locale store are real.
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

import { type Novel } from "@shell/lib/api/client";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { setSaveStatus } from "@shell/lib/saveStatus";
import { apiMock, reply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";
import { PageTitleProvider, usePageTitle } from "@shell/lib/pageTitle";
import { TopBar } from "./TopBar";

const api = apiMock();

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
  series_title: "Tiefsee-Chroniken",
  series_volume: 1,
  updated_at: "2026-11-14T10:00:00Z",
});
const WINTERHAUS = novelRow({
  id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
  title: "Winterhaus",
  word_count: 1200,
  updated_at: "2026-11-10T10:00:00Z",
});
const ARCHIVED = novelRow({
  id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
  title: "Archivbuch",
  word_count: 9000,
  archived_at: "2026-11-12T08:00:00Z",
  updated_at: "2026-11-15T10:00:00Z",
});
const ROWS = [DEAD_SIGNAL, WINTERHAUS, ARCHIVED];

let novelsAnswer: () => Promise<
  ReturnType<typeof reply.get<"/api/writing/novels", 200>> | ReturnType<typeof reply.get<"/api/writing/novels", 422>>
>;
let settingsRow: {
  locale: string | null;
  theme: string | null;
  author_name: string | null;
  daily_goal_words: number | null;
  email: string | null;
};

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ ...settingsRow }));
    }
    if (path === "/api/writing/novels") return novelsAnswer();
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string } }) => {
    if (path === "/api/settings") {
      settingsRow = { ...settingsRow, locale: init?.body?.locale ?? null };
      return reply.patch("/api/settings", 200, settings({ ...settingsRow }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
}

const testRoot = createRootRoute({ component: () => <Outlet /> });
const homeRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/",
  component: () => <TopBar />,
});
const bookRoute = createRoute({
  getParentRoute: () => testRoot,
  // The real workspace route's id (W4 Task 11): the chrome resolves the
  // active book from this route's novelId param via the generated leaf.
  path: "/novels/$novelId",
  component: () => <TopBar />,
});
/** The settings surface's harness face (W7 Task 3): the user-block menu's
 *  doors land here — the marker makes the landing observable. */
const settingsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings",
  component: () => (
    <>
      <p>settings</p>
      <TopBar />
    </>
  ),
});
/** The hub's two subpages (#981): the settings capability's own routes — the
 *  crumb must keep naming the settings location on them too, never fall back
 *  to the shelf face. */
const aiRulesRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/ai-regeln",
  component: () => (
    <>
      <p>ai-rules</p>
      <TopBar />
    </>
  ),
});
const promptsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/prompts",
  component: () => (
    <>
      <p>prompts</p>
      <TopBar />
    </>
  ),
});

/** The statistics page (#1037): the crumb names it, never the shelf. */
const statisticsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/statistics",
  component: () => (
    <>
      <p>statistics</p>
      <TopBar />
    </>
  ),
});

/** A page that publishes its own name the way the real pages do — the
 * provider stands over the bar and the page alike, as in the shell. */
function Publisher({ title }: { title: string }) {
  usePageTitle(title);
  return null;
}
const publishedShelfRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/published-shelf",
  component: () => (
    <PageTitleProvider>
      <TopBar />
      <Publisher title="Veröffentlichter Regalname" />
    </PageTitleProvider>
  ),
});
const publishedSettingsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/published",
  component: () => (
    <PageTitleProvider>
      <TopBar />
      <Publisher title="KI-Regeln" />
    </PageTitleProvider>
  ),
});

function renderTopBar(path = "/") {
  const router = createRouter({
    routeTree: testRoot.addChildren([
      homeRoute,
      bookRoute,
      settingsRoute,
      aiRulesRoute,
      promptsRoute,
      statisticsRoute,
      publishedShelfRoute,
      publishedSettingsRoute,
    ]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  novelsAnswer = async () => reply.get("/api/writing/novels", 200, ROWS);
  settingsRow = {
    locale: "de",
    theme: null,
    author_name: "H. Calder",
    daily_goal_words: 500,
    email: "h.calder@station7.de",
  };
  scriptApi();
  localStorage.clear();
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  applyLocale(null);
  localStorage.clear();
  setSaveStatus("idle");
});

describe("the topbar — the shelf face (tile 7)", () => {
  it("breadcrumbs Atelier / Das Bücherregal, the root linking home", async () => {
    renderTopBar("/");
    const root = await screen.findByRole("link", { name: catalogText(de, "shell.topbar.atelier") });
    expect(root.getAttribute("href")).toBe("/");
    // D3: the crumb link carries the 24px height floor (measured 38x17px).
    expect(root.className).toContain("min-h-6");
    expect(screen.getByText(catalogText(de, "shell.topbar.shelf"))).toBeTruthy();
  });

  it("the word chip is the real total over the active population — archived words stay out", async () => {
    renderTopBar("/");
    // 3.384 + 1.200 = 4.584; the archived 9.000 never joins the sum.
    expect(await screen.findByText(t("shell.topbar.wordsTotal", { count: 4584 }))).toBeTruthy();
  });

  it("an unreachable list answers the family's dash, never an invented zero", async () => {
    novelsAnswer = async () =>
      reply.get("/api/writing/novels", 422, {
        detail: [{ loc: ["query", "include_archived"], msg: "down", type: "value_error" }],
      });
    renderTopBar("/");
    expect(await screen.findByText("—")).toBeTruthy();
  });
});

describe("the topbar — the book face (the live stage)", () => {
  it("breadcrumbs Atelier / <active book> with the book's own word count (#1027)", async () => {
    renderTopBar("/novels/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa");
    // The brand link is the same door (`/`) on every face, so it keeps the
    // same name — the surface behind it changes, the destination does not.
    const root = await screen.findByRole("link", { name: catalogText(de, "shell.topbar.atelier") });
    expect(root.getAttribute("href")).toBe("/");
    // The retired second brand label never returns as a loose string.
    expect(screen.queryByText("Manuscripts")).toBeNull();
    expect(await screen.findByText("Dead Signal")).toBeTruthy();
    expect(screen.getByText(t("shell.topbar.words", { count: 3384 }))).toBeTruthy();
  });

  it("the volume chip stands only when the book belongs to a series with a volume", async () => {
    renderTopBar("/novels/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa");
    expect(await screen.findByText(t("shell.topbar.volume", { volume: 1 }))).toBeTruthy();
    cleanup();
    queryClient.clear();
    novelsAnswer = async () => reply.get("/api/writing/novels", 200, [WINTERHAUS]);
    renderTopBar("/novels/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb");
    await screen.findByText("Winterhaus");
    expect(screen.queryByText(/Band/)).toBeNull();
  });
});

describe("the topbar — the published page title (D1)", () => {
  it("reads the shelf crumb from usePageTitleValue when the page publishes", async () => {
    renderTopBar("/published-shelf");
    expect(await screen.findByText("Veröffentlichter Regalname")).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "shell.topbar.shelf"))).toBeNull();
  });

  it("reads a settings subpage crumb from its published name, not the generic settings face", async () => {
    renderTopBar("/settings/published");
    expect(await screen.findByText("KI-Regeln")).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "shell.nav.settings"))).toBeNull();
  });
});

describe("the topbar — save, search, language", () => {
  it("the save chip rests at Gespeichert — the idle/saved green face", async () => {
    renderTopBar("/");
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
  });

  it("the save chip speaks the live owner's three faces (tile 3)", async () => {
    renderTopBar("/");
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
    // Engaged: the amber face, the honest sub-label as the tooltip.
    act(() => setSaveStatus("saving"));
    expect(await screen.findByText(catalogText(de, "shell.rail.saving"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "shell.rail.saved"))).toBeNull();
    expect(screen.getByTitle(catalogText(de, "shell.rail.saving.note"))).toBeTruthy();
    // Refused: the red face.
    act(() => setSaveStatus("failed"));
    expect(await screen.findByText(catalogText(de, "shell.rail.failed"))).toBeTruthy();
    expect(screen.getByTitle(catalogText(de, "shell.rail.failed.note"))).toBeTruthy();
    // A landed write rests green again.
    act(() => setSaveStatus("saved"));
    expect(await screen.findByText(catalogText(de, "shell.rail.saved"))).toBeTruthy();
  });

  it("the search chip is honestly disabled with the palette note (#882)", async () => {
    renderTopBar("/");
    // Off Apple platforms the chip names the Ctrl key it actually asks for
    // (#1023): the accessible name carries the visible run verbatim.
    const label = `${catalogText(de, "shell.topbar.search")} Ctrl+K`;
    const search = await screen.findByRole("button", { name: label });
    expect(search.hasAttribute("disabled")).toBe(true);
    // WCAG 2.5.3: the visible text is a literal substring of the name.
    expect(search.getAttribute("aria-label")).toBe(label);
    expect(search.textContent).toBe(`${catalogText(de, "shell.topbar.search")} Ctrl+K`);
    expect(search.textContent).not.toContain("⌘");
    // The keycap carries the platform's modifier as bundled mono text — no
    // U+2318 and no SVG where the platform has no Command key.
    const keycap = search.querySelector("kbd") as HTMLElement | null;
    expect(keycap).not.toBeNull();
    expect(keycap?.querySelector("svg")).toBeNull();
    expect(keycap?.textContent).toBe("Ctrl+K");
    // The drafted tooltip names the reason, and the description carries it
    // to assistive tech even while the tooltip waits for hover.
    const noteId = search.getAttribute("aria-describedby");
    expect(noteId).toBeTruthy();
    expect(document.getElementById(noteId as string)?.textContent).toBe(
      catalogText(de, "shell.topbar.search.note"),
    );
  });

  it("the interim search chip folds away below sm — the bar fits phone widths (#911)", async () => {
    renderTopBar("/");
    const search = await screen.findByRole("button", {
      name: `${catalogText(de, "shell.topbar.search")} Ctrl+K`,
    });
    // jsdom lays out nothing, so the pin holds the mechanism — the chip is
    // display:none below the sm breakpoint and back at sm — while the live
    // capture at 390px is the behavioral proof of the width itself.
    const chip = search.closest("div") as HTMLElement;
    expect(chip.classList.contains("hidden")).toBe(true);
    expect(chip.classList.contains("sm:block")).toBe(true);
    // The word chip folds too (#1011): the shelf's metrics and the editor
    // foot carry the same live number, and the phone keeps the real controls
    // — the language switcher (code-only face there) and the user menu.
    const words = await screen.findByText(t("shell.topbar.wordsTotal", { count: 4584 }));
    const wordChip = words.closest("div") as HTMLElement;
    expect(wordChip.classList.contains("hidden")).toBe(true);
    expect(wordChip.classList.contains("md:flex")).toBe(true);
    const language = await screen.findByRole("button", { name: /Sprache/ });
    expect(language.classList.contains("hidden")).toBe(false);
  });

  it("on macOS the search chip keeps the command notation (#1023)", async () => {
    vi.stubGlobal("navigator", {
      language: "de-DE",
      languages: ["de-DE"],
      userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36",
    });
    renderTopBar("/");
    const search = await screen.findByRole("button", {
      name: `${catalogText(de, "shell.topbar.search")} K (⌘K)`,
    });
    // The keycap draws the command mark as the app's own SVG; the only text
    // it carries is the bundled mono K, and the name spells ⌘ out.
    const keycap = search.querySelector("kbd") as HTMLElement | null;
    expect(keycap).not.toBeNull();
    const command = keycap?.querySelector("svg");
    expect(command).toBeTruthy();
    expect(command?.getAttribute("aria-hidden")).toBe("true");
    expect(keycap?.textContent).toBe("K");
    expect(search.textContent).not.toContain("⌘");
  });

  it("the help chip opens the help centre dialog, and closing returns focus to the chip", async () => {
    renderTopBar("/");
    const chip = await screen.findByRole("button", { name: catalogText(de, "shell.help.button") });
    expect(chip.getAttribute("aria-haspopup")).toBe("dialog");
    expect(chip.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(chip);

    const dialog = await screen.findByRole("dialog", { name: catalogText(de, "shell.help.title") });
    expect(chip.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "shell.help.close") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(chip);
    expect(chip.getAttribute("aria-expanded")).toBe("false");
  });

  it("the language chip is the real switcher — a choice PATCHes the row and speaks it", async () => {
    renderTopBar("/");
    const chip = await screen.findByRole("button", { name: /Sprache/ });
    expect(chip.textContent).toContain("DE (Deutsch)");
    fireEvent.click(chip);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.language") });
    fireEvent.click(within(menu).getAllByRole("menuitemradio")[1]!);
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Language/ }).textContent).toContain("EN (English)"),
    );
  });
});

// --- The user block menu (W7 Task 3) — the drafted tile, wired --------------

describe("the topbar — the settings face (W7)", () => {
  it("reads Atelier / Einstellungen on the hub and on both subpages (#981)", async () => {
    const markers: Record<string, string> = {
      "/settings": "settings",
      "/settings/ai-regeln": "ai-rules",
      "/settings/prompts": "prompts",
    };
    for (const [path, marker] of Object.entries(markers)) {
      renderTopBar(path);
      // The route's own marker proves the harness face mounted, not the
      // shelf's.
      await screen.findByText(marker);
      expect(screen.getByText(catalogText(de, "shell.nav.settings"))).toBeTruthy();
      expect(screen.queryByText(catalogText(de, "shell.topbar.shelf"))).toBeNull();
      cleanup();
      queryClient.clear();
    }
    // And nowhere else: the shelf keeps its own face.
    renderTopBar("/");
    await screen.findByRole("link", { name: catalogText(de, "shell.topbar.atelier") });
    expect(screen.getByText(catalogText(de, "shell.topbar.shelf"))).toBeTruthy();
  });

  it("reads Atelier / Statistiken on the statistics page (#1037)", async () => {
    renderTopBar("/statistics");
    await screen.findByText("statistics");
    expect(screen.getByText(catalogText(de, "shell.topbar.statistics"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "shell.topbar.shelf"))).toBeNull();
  });

  it("keeps the settings crumb while the bar folds for phone widths (#911)", async () => {
    renderTopBar("/settings/prompts");
    expect(await screen.findByText(catalogText(de, "shell.nav.settings"))).toBeTruthy();
    // The narrow mechanism this leg pins is the search chip's. The settings
    // crumb stays; the language switcher stays mounted (its endonym folds
    // below sm and the code face remains — see the #1011 leg above).
    const search = await screen.findByRole("button", {
      name: `${catalogText(de, "shell.topbar.search")} Ctrl+K`,
    });
    const chip = search.closest("div") as HTMLElement;
    expect(chip.classList.contains("hidden")).toBe(true);
    expect((await screen.findByRole("button", { name: /Sprache/ })).classList.contains("hidden")).toBe(false);
  });
});

describe("the user block menu — the drafted tile, wired", () => {
  async function openMenu() {
    const trigger = await screen.findByRole("button", { name: /H\. Calder/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") });
    return { trigger, menu };
  }

  it("the trigger names the author with the initials avatar over the email fallback", async () => {
    renderTopBar("/");
    const trigger = await screen.findByRole("button", { name: /H\. Calder/ });
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(trigger.textContent).toContain("HC");
    // The row holds no name: the email answers as the block's label.
    settingsRow = { ...settingsRow, author_name: null };
    cleanup();
    queryClient.clear();
    renderTopBar("/");
    const fallback = await screen.findByRole("button", { name: /h\.calder@station7\.de/ });
    expect(fallback.textContent).toContain("HC");
  });

  it("the open menu carries the drafted rows with the row's own facts", async () => {
    renderTopBar("/");
    const { menu } = await openMenu();
    // The header: name and the mono email.
    expect(menu.textContent).toContain("H. Calder");
    expect(menu.textContent).toContain("h.calder@station7.de");
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining(catalogText(de, "shell.menu.authorName")),
      expect.stringContaining(catalogText(de, "shell.menu.goal")),
      expect.stringContaining(catalogText(de, "shell.menu.settings")),
    ]);
    // The metas: the draft's Profil mark and the REAL goal, never a mock 500.
    expect(screen.getByText(catalogText(de, "shell.menu.profileMeta"))).toBeTruthy();
    expect(screen.getByText(t("shell.menu.goalMeta", { count: 500 }))).toBeTruthy();
    // Abmelden is honest: no menuitem role, the line-through label, the
    // LOKAL badge and its no-backend note.
    expect(within(menu).queryByRole("menuitem", { name: catalogText(de, "shell.menu.signOut") })).toBeNull();
    expect(menu.textContent).toContain(catalogText(de, "shell.menu.signOut"));
    expect(screen.getByText(catalogText(de, "shell.menu.localBadge"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "shell.menu.localNote"))).toBeTruthy();
  });

  it("the doors address the settings surface's sections — Autorenname first", async () => {
    const router = renderTopBar("/");
    await openMenu();
    // The row's accessible name carries its meta peek (name-from-content).
    fireEvent.click(screen.getByRole("menuitem", { name: /Autorenname bearbeiten/ }));
    await waitFor(() => expect(screen.getByText("settings")).toBeTruthy());
    expect(router.state.location.pathname).toBe("/settings");
    expect(router.state.location.hash).toBe("profil-sektion");
  });

  it("the goal door lands on the goal field's address", async () => {
    const router = renderTopBar("/");
    await openMenu();
    fireEvent.click(screen.getByRole("menuitem", { name: /Tagesziel festlegen/ }));
    await waitFor(() => expect(screen.getByText("settings")).toBeTruthy());
    expect(router.state.location.pathname).toBe("/settings");
    expect(router.state.location.hash).toBe("tagesziel-feld");
  });

  it("the Einstellungen row opens /settings and wears Aktiv on it", async () => {
    const router = renderTopBar("/");
    const { menu } = await openMenu();
    const item = within(menu).getByRole("menuitem", { name: catalogText(de, "shell.menu.settings") });
    expect(item.getAttribute("aria-current")).toBeNull();
    fireEvent.click(item);
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings"));

    // On the surface the row marks itself the draft's way — the Aktiv meta.
    cleanup();
    queryClient.clear();
    renderTopBar("/settings");
    await openMenu();
    const active = within(await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") })).getByRole(
      "menuitem",
      { name: /Einstellungen/ },
    );
    expect(active.getAttribute("aria-current")).toBe("true");
    expect(screen.getByText(catalogText(de, "shell.menu.settingsActive"))).toBeTruthy();
  });

  it("the Einstellungen row stays Aktiv on the hub's subpages (#981)", async () => {
    renderTopBar("/settings/prompts");
    await screen.findByText("prompts");
    await openMenu();
    const active = within(await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") })).getByRole(
      "menuitem",
      { name: /Einstellungen/ },
    );
    expect(active.getAttribute("aria-current")).toBe("true");
    expect(screen.getByText(catalogText(de, "shell.menu.settingsActive"))).toBeTruthy();
  });

  it("the goal meta answers the honest dash when no goal stands", async () => {
    settingsRow = { ...settingsRow, daily_goal_words: null };
    renderTopBar("/");
    await openMenu();
    expect(screen.getByText("—")).toBeTruthy();
    expect(screen.queryByText(t("shell.menu.goalMeta", { count: 0 }))).toBeNull();
  });

  it("Escape closes and returns the focus — the quick menu's discipline", async () => {
    renderTopBar("/");
    const { trigger } = await openMenu();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });
});
