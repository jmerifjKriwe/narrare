// @vitest-environment jsdom
/**
 * The boot's catalog gate: the first paint waits for the row's catalog and
 * speaks it, and a catalog that cannot be fetched opens the page in the
 * source language instead of a half-translated shell. Driven through the
 * real root route over a memory history, with the client mocked at its
 * module boundary (the settings row is the only wire answer) — the same
 * scaffolding as `__root.test.tsx`.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";

// Full-suite load: renders RouterProvider; see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("../lib/api/client", () => ({
  client: {
    GET: vi.fn(),
    POST: vi.fn(),
    PATCH: vi.fn(),
    PUT: vi.fn(),
    DELETE: vi.fn(),
  },
}));

import { isLoaded, resetCatalogs, setCatalog } from "../lib/catalog";
import { catalogLoaders } from "../lib/generated/catalogs";
import { useTranslation } from "../lib/i18n";
import { LanguageSwitcher, useLanguageChoice } from "../lib/language";
import { activeLocale, applyLocale, chosenLocale, subscribeLocale } from "../lib/locale";
import { readPreSetupLocale, storePreSetupLocale } from "../lib/preSetupLocale";
import { queryClient, useSettings, useTheme } from "../lib/query";
import { apiMock, reply, strictReply } from "../lib/test/api";
import { catalogText, de, en, fr, merged, preloadCatalogs } from "../lib/test/catalogs";
import { settings } from "../lib/test/fixtures";
import { ToastProvider } from "../ui/toast";
import { rootRoute } from "./__root";

const api = apiMock();

const realLoaders = { ...catalogLoaders };

/** The settings QUERIES' fetches — not the floor's direct ask, a bare client
 *  GET outside the query cache. */
function watchSettingsFetches() {
  const fetches: string[] = [];
  const unsubscribe = queryClient.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    if (event.action.type !== "fetch") return;
    if (event.query.queryKey[0] === "settings") fetches.push("fetch");
  });
  return { fetches, unsubscribe };
}

/** The shell root's settings read answers the row the case scripts. */
function scriptSettings(locale: string | null): void {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
}

// A home route so the tree has somewhere real to go; the cases live on a
// path it does not carry.
const home = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: () => <p>home</p>,
});

/** A parameterized key, so a stale formatter cache would show: the sentence
 *  is built once per language and must never be served under another's key. */
function Counter() {
  const t = useTranslation();
  return <p data-testid="step">{t("setup.structure.stepOf", { step: 2, total: 4 })}</p>;
}

const counter = createRoute({
  getParentRoute: () => rootRoute,
  path: "/counter",
  component: Counter,
});

/** The switcher's own choose seam, mounted under the real boot. */
const switcher = createRoute({
  getParentRoute: () => rootRoute,
  path: "/switcher",
  component: () => <LanguageSwitcher variant="welcome" />,
});

/** „Dem Browser folgen“ — the settings face's null choice, under the real boot. */
function FollowProbe() {
  const { choose } = useLanguageChoice();
  return (
    <button type="button" onClick={() => void choose(null)}>
      follow
    </button>
  );
}

const follow = createRoute({
  getParentRoute: () => rootRoute,
  path: "/follow",
  component: FollowProbe,
});

/** The appearance seam's optimistic choice, under the real boot. */
function ThemeProbe() {
  const { setTheme } = useTheme();
  return (
    <button type="button" onClick={() => void setTheme("dark")}>
      make-dark
    </button>
  );
}

const themeProbe = createRoute({
  getParentRoute: () => rootRoute,
  path: "/theme",
  component: ThemeProbe,
});

/** The switcher beside the settings page's strict read: the ruling's case
 *  needs both cache entries to hold the boot's row. */
function StrictProbe() {
  useSettings();
  return null;
}

const strictSwitcher = createRoute({
  getParentRoute: () => rootRoute,
  path: "/strict-switcher",
  component: () => (
    <>
      <StrictProbe />
      <LanguageSwitcher variant="welcome" />
    </>
  ),
});

function renderTree(routes: Parameters<typeof rootRoute.addChildren>[0], path: string) {
  const router = createRouter({
    routeTree: rootRoute.addChildren(routes),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  queryClient.clear();
  preloadCatalogs();
});

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
  queryClient.clear();
  vi.clearAllMocks();
  vi.restoreAllMocks();
  api.PATCH.mockReset();
  Object.assign(catalogLoaders, realLoaders);
  resetCatalogs();
  preloadCatalogs();
  localStorage.clear();
});

it("the first paint waits for the catalog and speaks the row's language", async () => {
  resetCatalogs();
  scriptSettings("fr");
  renderTree([home], "/nowhere");

  const heading = await screen.findByRole("heading", { name: catalogText(merged.fr, "shell.notFound") });
  expect(heading).toBeTruthy();
  expect(activeLocale()).toBe("fr");
  expect(isLoaded("fr")).toBe(true);
});

it("the boot's wait is a named loading shell, not a blank root (#1034)", async () => {
  resetCatalogs();
  // A settings read that never answers — the trigger the audit names. The
  // page must speak its wait and hold a live region for the reader.
  api.GET.mockImplementation(() => new Promise(() => {}));
  applyLocale("en");
  renderTree([home], "/");

  const boot = await screen.findByTestId("shell-boot");
  expect(boot.textContent).toContain(catalogText(merged.en, "shell.loading"));
  // The hidden region fills after mount, so the wait is announced too.
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe(catalogText(merged.en, "shell.loading")));
});

it("the French boot's wait reads its apostrophe, never an ICU escape (#1034)", async () => {
  // The catalog is held (the beforeEach preload); the settings read never
  // answers, so the boot speaks the active language's own sentence.
  api.GET.mockImplementation(() => new Promise(() => {}));
  applyLocale("fr");
  renderTree([home], "/");

  // `t()` renders a parameterless message verbatim, so the French sentence
  // must carry a plain apostrophe; a doubled one would reach the reader.
  const boot = await screen.findByTestId("shell-boot");
  expect(boot.textContent).toContain("L'atelier se charge …");
  expect(boot.textContent).not.toContain("''");
});

it("a catalog that cannot be fetched opens the page in the source language", async () => {
  resetCatalogs();
  catalogLoaders.fr = () => Promise.reject(new Error("chunk"));
  // The fallback is expected to be loud; the assertion below reads the spy.
  vi.spyOn(console, "error").mockImplementation(() => {});
  scriptSettings("fr");
  renderTree([home], "/nowhere");

  const heading = await screen.findByRole("heading", { name: catalogText(merged.en, "shell.notFound") });
  expect(heading).toBeTruthy();
  expect(activeLocale()).toBe("en");
  expect(isLoaded("fr")).toBe(false);
  expect(console.error).toHaveBeenCalled();
});

it("the first paint stays closed until the row's catalog is here", async () => {
  resetCatalogs();
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    await gate;
    return realFr();
  };
  scriptSettings("fr");
  renderTree([home], "/nowhere");

  // A flush is all the boot gets while the chunk is out: the ready gate
  // paints neither the source nor a half-translated page — but the wait
  // itself is a named face, never a blank root (#1034).
  await act(async () => {});
  await act(async () => {});
  expect(screen.queryByRole("heading", { name: catalogText(merged.en, "shell.notFound") })).toBeNull();
  expect(screen.queryByRole("heading", { name: catalogText(merged.fr, "shell.notFound") })).toBeNull();
  expect(screen.getByTestId("shell-boot")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe(catalogText(merged.en, "shell.loading"));

  release();
  expect(await screen.findByRole("heading", { name: catalogText(merged.fr, "shell.notFound") })).toBeTruthy();
  expect(isLoaded("fr")).toBe(true);
});

it("a settings refetch to an uncached language holds the face it has until that catalog lands", async () => {
  resetCatalogs();
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  applyLocale("fr");
  let row: string | null = "fr";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });

  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const realDe = catalogLoaders.de;
  catalogLoaders.de = async () => {
    await gate;
    return realDe();
  };

  renderTree([home, counter], "/counter");
  await screen.findByTestId("step");
  expect(document.documentElement.lang).toBe("fr");
  expect(screen.getByTestId("step").textContent).toBe(
    catalogText(fr, "setup.structure.stepOf").replace("{step}", "2").replace("{total}", "4"),
  );

  // The row now names a language this session never loaded. The face keeps
  // the French it speaks — never the English source under a `de` tag, never
  // a formatter built from the English message under the `de` cache key.
  row = "de";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {});
  expect(document.documentElement.lang).toBe("fr");
  expect(screen.getByTestId("step").textContent).toBe(
    catalogText(fr, "setup.structure.stepOf").replace("{step}", "2").replace("{total}", "4"),
  );

  release();
  await waitFor(() => expect(document.documentElement.lang).toBe("de"));
  expect(screen.getByTestId("step").textContent).toBe(
    catalogText(de, "setup.structure.stepOf").replace("{step}", "2").replace("{total}", "4"),
  );
  // A further, real render must read German too: no formatter was cached from
  // the English source under `de` while the row's catalog was on its way.
  // Switching away and back changes the snapshot `useTranslation` reads, so
  // the tree genuinely re-renders — `applyLocale("de")` on an already active
  // `de` would bail out and prove nothing.
  act(() => applyLocale("en"));
  await waitFor(() => expect(document.documentElement.lang).toBe("en"));
  expect(screen.getByTestId("step").textContent).toBe(
    en["setup.structure.stepOf"].replace("{step}", "2").replace("{total}", "4"),
  );
  act(() => applyLocale("de"));
  await waitFor(() => expect(document.documentElement.lang).toBe("de"));
  expect(screen.getByTestId("step").textContent).toBe(
    catalogText(de, "setup.structure.stepOf").replace("{step}", "2").replace("{total}", "4"),
  );
});

it("a stale hydration does not land over a newer, already-held target", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  let row: string | null = "fr";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });

  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    await gate;
    return realFr();
  };

  renderTree([home], "/nowhere");
  await act(async () => {});

  // The row turns to a language the store already holds while the first
  // hydration is still out: that newer target is the face, and the older
  // chunk's late landing must not repaint it.
  row = "de";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  expect(await screen.findByRole("heading", { name: catalogText(merged.de, "shell.notFound") })).toBeTruthy();

  release();
  await act(async () => {});
  expect(activeLocale()).toBe("de");
  expect(screen.getByRole("heading", { name: catalogText(merged.de, "shell.notFound") })).toBeTruthy();
});

it("a settings change that changes nothing does not supersede a language choice in flight", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let storedLocale: string | null = "de";
  let theme: string | null = null;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: storedLocale, theme }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "fr", theme })), {
    body: { locale: "fr" },
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    storedLocale = "fr";
    return answer;
  });

  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    await gate;
    return realFr();
  };

  renderTree([home, switcher], "/switcher");
  await screen.findByRole("radio", { name: "Français" });

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  expect(activeLocale()).toBe("de"); // the chunk is the only thing missing

  // The row's data changes while nothing of its language does: the boot's
  // hydration of the active catalog takes no number, so the click stands.
  theme = "light";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {});
  expect(activeLocale()).toBe("de");

  release();
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  await waitFor(() =>
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "fr" } }),
  );
  expect(storedLocale).toBe("fr");
});

it("a stored row choice wins over a leftover pre-setup mirror", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  storePreSetupLocale("fr");
  scriptSettings("de");
  renderTree([home], "/nowhere");

  // Let the boot's read and hydration settle; the row's German is the face,
  // never the mirror's French a refused carry-over left behind.
  await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
  await act(async () => {});
  expect(activeLocale()).toBe("de");
  expect(await screen.findByRole("heading", { name: catalogText(merged.de, "shell.notFound") })).toBeTruthy();
});

it("the mirror is hydrated when the row holds no choice", async () => {
  resetCatalogs();
  storePreSetupLocale("fr");
  scriptSettings(null);
  renderTree([home], "/nowhere");

  const heading = await screen.findByRole("heading", { name: catalogText(merged.fr, "shell.notFound") });
  expect(heading).toBeTruthy();
  expect(activeLocale()).toBe("fr");
});

it("the click's patch does not let the boot's re-run supersede the choice", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "fr", theme: null })), {
    body: { locale: "fr" },
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    row = "fr";
    return answer;
  });

  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    await gate;
    return realFr();
  };

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  // The click patched the settings row at once, so the boot effect re-runs
  // while the French catalog is still on its way. Its hydration must not
  // take the number the choice owns.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(activeLocale()).toBe("de");
  expect(api.PATCH).not.toHaveBeenCalled();

  release();
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  await waitFor(() =>
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "fr" } }),
  );
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");

  // The invalidation's refetch lands the same row; the choice stands.
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  expect(activeLocale()).toBe("fr");
  expect(document.documentElement.lang).toBe("fr");
});

it("a plain failed write asks once and leaves the floor when the ask is offline", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  applyLocale("de");
  const row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation(
    strictReply(reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }), { body: { locale: "fr" } }),
  );
  const reads = () => api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );
  const before = reads();
  const { fetches, unsubscribe } = watchSettingsFetches();
  api.GET.mockRejectedValue(new Error("offline"));

  // A cached language whose PATCH fails, the settings read offline: the ask is
  // the one direct GET, it fails, so no settings query is refetched and the
  // floor stands.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  expect(reads()).toBe(before + 1);
  expect(fetches).toHaveLength(0);
  expect(activeLocale()).toBe("de");
  expect(document.documentElement.lang).toBe("de");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
  expect(chosenLocale()).toBe("de");
  expect(api.PATCH.mock.results[0]?.type).toBe("return");
  expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  expect(screen.queryByTestId("toast")).toBeNull();
  unsubscribe();
});

it("a plain failed switch asks once and leaves the floor when the ask is offline", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  const row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  catalogLoaders.fr = async () => {
    await frGate;
    throw new Error("chunk");
  };
  const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
  const reads = () => api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );
  const before = reads();
  const { fetches, unsubscribe } = watchSettingsFetches();
  api.GET.mockRejectedValue(new Error("offline"));

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await act(async () => {
    releaseFr();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // The ask failed: no settings query refetched, so an outage cannot dress the
  // row as nulls and move the page off the floor's language.
  expect(reads()).toBe(before + 1);
  expect(fetches).toHaveLength(0);
  expect(activeLocale()).toBe("de");
  expect(document.documentElement.lang).toBe("de");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
  expect(chosenLocale()).toBe("de");
  expect(screen.getAllByTestId("toast")).toHaveLength(1);
  unsubscribe();
  quiet.mockRestore();
});

it("overlapping choices reconcile the floor to the row a save landed", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseB!: () => void;
  const strict = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "en" } },
  );
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
      releaseB = () => resolve(answer);
    });
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  let frCalls = 0;
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    frCalls += 1;
    if (frCalls === 1) {
      await frGate;
      throw new Error("chunk");
    }
    return realFr();
  };

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );

  // French is chosen while its chunk is held; the save's refetch lands it.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {});
  row = "fr";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // English is chosen from the store, French's chunk fails (superseded), and
  // English's write is refused: the floor is the German before French, while
  // the server holds French.
  fireEvent.click(screen.getByRole("radio", { name: "English" }));
  await waitFor(() => expect(activeLocale()).toBe("en"));
  await act(async () => {
    releaseFr();
  });
  await act(async () => {});
  // French is superseded; now English's write is refused.
  expect(api.PATCH).toHaveBeenCalledTimes(1);
  await act(async () => {
    releaseB();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // The floor's ask answers French; the reconciliation follows it.
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  expect(chosenLocale()).toBe("fr");
  expect(document.documentElement.lang).toBe("fr");
  expect(api.PATCH).toHaveBeenCalledTimes(1);
  expect(api.PATCH.mock.results[0]?.type).toBe("return");
  expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
});

it("a lost write answer still reconciles the floor to the committed row", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  applyLocale("de");
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  // The server commits the write, then its answer is lost: a transport error.
  api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
    if (path !== "/api/settings" || init?.body?.locale !== "fr") {
      throw new Error(`unexpected PATCH: ${path}`);
    }
    row = "fr";
    throw new Error("response lost");
  });

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await waitFor(() => expect(activeLocale()).toBe("fr"));

  // The catch settles the floor, whose ask reads the committed row.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  expect(chosenLocale()).toBe("fr");
  expect(document.documentElement.lang).toBe("fr");
  expect(screen.queryByTestId("toast")).toBeNull();
});

it("a save that took the pending language follows the row after the switch fails", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  let frCalls = 0;
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    frCalls += 1;
    if (frCalls === 1) {
      await frGate;
      throw new Error("chunk");
    }
    return realFr();
  };

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );

  // The click patches both entries to `fr` while its chunk is still out.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {});

  // A profile save in the window reads the pending `fr` and stores it; its
  // refetch lands the row's `fr` while the click's activation still holds it.
  row = "fr";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(activeLocale()).toBe("de");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");

  // The chunk fails. The floor is revealed, and the reconciliation follows
  // the row once more — its catalog now loads on the boot's retry.
  await act(async () => {
    releaseFr();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  expect(chosenLocale()).toBe("fr");
  expect(document.documentElement.lang).toBe("fr");
  expect(screen.getAllByTestId("toast")).toHaveLength(1);
  expect(api.PATCH).not.toHaveBeenCalled();
});

it("a save that took the pending language follows the row when its catalog cannot load", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  catalogLoaders.fr = async () => {
    await frGate;
    throw new Error("chunk");
  };
  const quiet = vi.spyOn(console, "error").mockImplementation(() => {});

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
  );

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {});
  row = "fr";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  await act(async () => {
    releaseFr();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // The row is the truth; its catalog cannot load, so the boot's own policy
  // answers the source, as for any stored language that cannot load.
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  expect(chosenLocale()).toBe("fr");
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(screen.getAllByTestId("toast")).toHaveLength(1);
  quiet.mockRestore();
});

it("a failed write after another client's row lands leaves the server's row", async () => {
  resetCatalogs();
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  applyLocale("en");
  let row: string | null = "en";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseWrite!: () => void;
  const strict = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "fr" } },
  );
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
      releaseWrite = () => resolve(answer);
    });
  });

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en"),
  );

  // L (fr) applies; its write is in flight.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));

  // Another client's row lands under the live layer.
  row = "de";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(activeLocale()).toBe("de");

  // L's write is refused: the floor is revealed at once, and the refetch
  // corrects the page to the row the server holds.
  await act(async () => {
    releaseWrite();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
  expect(chosenLocale()).toBe("de");
  expect(activeLocale()).toBe("de");
  expect(document.documentElement.lang).toBe("de");
  expect(screen.queryByTestId("toast")).toBeNull();
  expect(api.PATCH).toHaveBeenCalledTimes(1);
  expect(api.PATCH.mock.results[0]?.type).toBe("return");
  expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
});

it("a hydration that supersedes a click leaves the refetched row — no toast, no write", async () => {
  resetCatalogs();
  applyLocale("en");
  let row: string | null = "en";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  catalogLoaders.fr = async () => {
    await frGate;
    throw new Error("chunk");
  };

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });
  await waitFor(() =>
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en"),
  );

  // A click whose catalog is still on its way.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // Another client's write lands a changed row; the boot adopts it and its
  // hydration takes the only other activation number.
  row = "de";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(activeLocale()).toBe("de");

  // The superseded click's loader now fails: nothing is revealed, no toast.
  await act(async () => {
    releaseFr();
  });
  await act(async () => {});
  expect(screen.queryByTestId("toast")).toBeNull();
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
  expect(chosenLocale()).toBe("de");
  expect(activeLocale()).toBe("de");
  expect(document.documentElement.lang).toBe("de");
  expect(api.PATCH).not.toHaveBeenCalled();
});

it("a superseded write's refetch does not bring the superseded language back", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  const enCatalog = merged.en;
  if (enCatalog === undefined) throw new Error("missing catalog: en");
  setCatalog("en", enCatalog);
  applyLocale("de");
  let row: string | null = "de";
  let releaseFr!: () => void;
  let releaseEn!: () => void;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strictFr = strictReply(reply.patch("/api/settings", 200, settings({ locale: "fr", theme: null })), {
    body: { locale: "fr" },
  });
  const strictEn = strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
    body: { locale: "en" },
  });
  api.PATCH.mockImplementation((path: string, init?: { body?: { locale?: string | null } }) => {
    const wanted = init?.body?.locale ?? null;
    const answer = (wanted === "fr" ? strictFr : strictEn)(path, init);
    return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>(
      (resolve) => {
        const settle = () => {
          row = wanted;
          resolve(answer);
        };
        if (wanted === "fr") releaseFr = settle;
        else releaseEn = settle;
      },
    );
  });

  renderTree([home, switcher], "/switcher");
  await screen.findByRole("radio", { name: "Français" });

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  fireEvent.click(screen.getByRole("radio", { name: "English" }));
  await waitFor(() => expect(activeLocale()).toBe("en"));

  // The first write lands while the second is still queued behind it: its own
  // refetch would bring the server's older row and the boot would hydrate the
  // superseded French back. The newest choice owns the face until its write.
  await act(async () => {
    releaseFr();
  });
  await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(chosenLocale()).toBe("en");

  // The second write lands; its own invalidation brings the final row.
  await act(async () => {
    releaseEn();
  });
  await waitFor(() => expect(row).toBe("en"));
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {});
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(chosenLocale()).toBe("en");
});

it("two failed writes leave the page on the state before the first click", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  const frCatalog = merged.fr;
  if (frCatalog === undefined) throw new Error("missing catalog: fr");
  setCatalog("fr", frCatalog);
  applyLocale("en");
  const row: string | null = "en";
  let releaseFr!: () => void;
  let releaseDe!: () => void;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strictFr = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "fr" } },
  );
  const strictEn = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "en" } },
  );
  api.PATCH.mockImplementation((path: string, init?: { body?: { locale?: string | null } }) => {
    const wanted = init?.body?.locale ?? null;
    const answer = (wanted === "fr" ? strictFr : strictEn)(path, init);
    return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
      const settle = () => resolve(answer);
      if (wanted === "fr") releaseFr = settle;
      else releaseDe = settle;
    });
  });

  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });

  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await waitFor(() => expect(activeLocale()).toBe("fr"));
  fireEvent.click(screen.getByRole("radio", { name: "English" }));
  await waitFor(() => expect(activeLocale()).toBe("en"));

  await act(async () => {
    releaseFr();
  });
  await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
  await act(async () => {
    releaseDe();
  });
  await act(async () => {});

  // Both writes failed: neither row was written, so the page returns to the
  // state before the first click — never a row no write backs.
  for (const result of api.PATCH.mock.results) {
    expect(result.type).toBe("return");
    expect(((await result.value) as { response: Response }).response.status).toBe(422);
  }
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(chosenLocale()).toBe("en");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
});

it("an unwind after a fold speaks the floor's choice, not the abandoned one", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("en");
  const row: string | null = "en";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  let releaseWrite!: () => void;
  const strictFr = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "fr" } },
  );
  const strictDe = strictReply(
    reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
    { body: { locale: "de" } },
  );
  api.PATCH.mockImplementation((path: string, init?: { body?: { locale?: string | null } }) => {
    const wanted = init?.body?.locale ?? null;
    const answer = (wanted === "fr" ? strictFr : strictDe)(path, init);
    return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
      releaseWrite = () => resolve(answer);
    });
  });
  let releaseFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    await frGate;
    return realFr();
  };

  const seen: Array<{ active: string; chosen: string | null }> = [];
  const unsubscribe = subscribeLocale(() => {
    seen.push({ active: activeLocale(), chosen: chosenLocale() });
  });
  renderTree([home, strictSwitcher], "/strict-switcher");
  await screen.findByRole("radio", { name: "Français" });

  // A: French, its loader held. The click's patch re-runs the boot, which
  // adopts `fr` as chosen although it cannot speak it yet.
  fireEvent.click(screen.getByRole("radio", { name: "Français" }));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  // B: German, loaded; its write will be refused.
  fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
  await waitFor(() => expect(activeLocale()).toBe("de"));

  // A settles superseded with French now loaded, then B's write is refused.
  await act(async () => {
    releaseFr();
  });
  await waitFor(() => expect(isLoaded("fr")).toBe(true));
  await act(async () => {});
  const mark = seen.length;
  await act(async () => {
    releaseWrite();
  });
  await act(async () => {});
  const refused = api.PATCH.mock.results.at(-1);
  expect(refused?.type).toBe("return");
  expect(((await refused?.value) as { response?: Response } | undefined)?.response?.status).toBe(422);
  unsubscribe();

  // The unwind returns to the floor's choice (`en`); no announcement after
  // B's refusal may name the abandoned French.
  expect(seen.slice(mark).some((entry) => entry.active === "fr" || entry.chosen === "fr")).toBe(false);
  expect(chosenLocale()).toBe("en");
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
  expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
  expect(row).toBe("en");
});

it("a stored browser-follow choice does not revert to a leftover mirror on the refetch", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  storePreSetupLocale("fr");
  vi.stubGlobal("navigator", { language: "en-US", languages: ["en-US"] });
  let row: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: row, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: null, theme: null })), {
    body: { locale: null },
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    row = null;
    return answer;
  });

  renderTree([home, follow], "/follow");
  const button = await screen.findByRole("button", { name: "follow" });
  expect(activeLocale()).toBe("de");

  fireEvent.click(button);
  await waitFor(() =>
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: null } }),
  );
  await waitFor(() => expect(row).toBeNull());

  // The landed write spent the mirror; the refetch's row null turns the page
  // to the English browser, never back to the mirror's French.
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {});
  expect(activeLocale()).toBe("en");
  expect(document.documentElement.lang).toBe("en");
  expect(readPreSetupLocale()).toBeNull();
});

it("a normal boot adopts the server's stored theme once the catalog is ready", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de", theme: "dark" }));
    }
    throw new Error(`unexpected request: ${path}`);
  });

  renderTree([home], "/nowhere");
  expect(await screen.findByRole("heading", { name: catalogText(merged.de, "shell.notFound") })).toBeTruthy();
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark"));
});

it("an optimistic theme choice survives a stale boot hydration landing after it", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let localeRow: string | null = "de";
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: localeRow, theme: "light" }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  // The write stays open so the assertion sees the boot's stale hydration
  // alone, not a landed refetch that would confirm the new row.
  const strict = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
    body: { theme: "dark" },
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    strict(path, init);
    return new Promise(() => {});
  });

  let releaseFr!: () => void;
  let startedFr!: () => void;
  const frGate = new Promise<void>((resolve) => {
    releaseFr = resolve;
  });
  const frStarted = new Promise<void>((resolve) => {
    startedFr = resolve;
  });
  const realFr = catalogLoaders.fr;
  catalogLoaders.fr = async () => {
    startedFr();
    await frGate;
    return realFr();
  };

  renderTree([home, themeProbe], "/theme");
  const button = await screen.findByRole("button", { name: "make-dark" });
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));

  // The row turns to French while its catalog is still out; the boot effect
  // waits on that hydration with the old `light` row in its closure.
  localeRow = "fr";
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["settings"] });
  });
  await act(async () => {
    await frStarted;
  });

  // The reader chooses dark optimistically while the hydration is in flight.
  fireEvent.click(button);
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });

  // The delayed hydration settles; the stale row must not overwrite the
  // choice that landed meanwhile.
  await act(async () => {
    releaseFr();
  });
  await waitFor(() => expect(document.documentElement.lang).toBe("fr"));
  await act(async () => {});
  expect(document.documentElement.dataset.theme).toBe("dark");
  // The optimistic cache patch in useTheme also keeps this scenario green on
  // its own; the revision guard is pinned in isolation in theme.test.ts.
});

it("a settings refetch carrying the old theme during a pending write keeps the optimistic choice", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let serverTheme: string | null = "light";
  let authorName: string | null = null;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de", theme: serverTheme, author_name: authorName }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strict = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
    body: { theme: "dark" },
  });
  let settle!: () => void;
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    return new Promise((resolve) => {
      settle = () => resolve(answer);
    });
  });

  renderTree([home, themeProbe], "/theme");
  const button = await screen.findByRole("button", { name: "make-dark" });
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  fireEvent.click(button);
  expect(document.documentElement.dataset.theme).toBe("dark");

  // A write elsewhere refetches the row while the theme PATCH is still out:
  // the server answers the old theme, while the unrelated author field updates.
  authorName = "Fresh Author";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
  });
  expect(
    queryClient.getQueryData<{ author_name: string | null }>(["settings"])?.author_name,
  ).toBe("Fresh Author");
  expect(document.documentElement.dataset.theme).toBe("dark");

  serverTheme = "dark";
  await act(async () => {
    settle();
  });
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark"));
});

it("a refused pending theme write after a stale settings refetch restores the confirmed theme", async () => {
  resetCatalogs();
  const deCatalog = merged.de;
  if (deCatalog === undefined) throw new Error("missing catalog: de");
  setCatalog("de", deCatalog);
  applyLocale("de");
  let authorName: string | null = null;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de", theme: "light", author_name: authorName }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  const strict = strictReply(
    reply.patch("/api/settings/theme", 409, { detail: "refused" }),
    { body: { theme: "dark" } },
  );
  let settle!: () => void;
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    const answer = strict(path, init);
    return new Promise((resolve) => {
      settle = () => resolve(answer);
    });
  });

  renderTree([home, themeProbe], "/theme");
  const button = await screen.findByRole("button", { name: "make-dark" });
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  fireEvent.click(button);
  expect(document.documentElement.dataset.theme).toBe("dark");

  authorName = "Fresh Author";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
  });
  expect(document.documentElement.dataset.theme).toBe("dark");

  await act(async () => {
    settle();
  });
  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  expect(api.PATCH.mock.results[0]?.type).toBe("return");
  expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(409);
  expect(
    queryClient.getQueryData<{ author_name: string | null; theme: string | null }>(["settings"]),
  ).toMatchObject({ author_name: "Fresh Author", theme: "light" });
});
