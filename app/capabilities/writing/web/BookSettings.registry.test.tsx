// @vitest-environment jsdom
/**
 * The manuscript segment reads the registry, not a list of its own: a
 * language the generated module adds appears in the segment's order without a
 * code change. The `vi.mock` below is one file-wide hoisted mock, so
 * `BookSettings` and the test bed both resolve the fabricated registry; no
 * module-registry reset is needed.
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
import { render, screen, within } from "@testing-library/react";
import { useCallback, useState, type ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

vi.mock("@shell/lib/generated/catalogs", async (importOriginal) => {
  const real = await importOriginal<typeof import("@shell/lib/generated/catalogs")>();
  return {
    ...real,
    localeOrder: [...real.localeOrder, "pt-BR"],
  };
});

import type { Novel, Series } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { BookSettings } from "./BookSettings";

const api = apiMock();

const NOVEL: Novel = {
  id: "11111111-1111-1111-1111-111111111111",
  title: "Dead Signal",
  genre: null,
  blurb: null,
  author: null,
  language: "de",
  chapter_count: 0,
  word_count: 0,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-14T10:00:00Z",
  last_exported_at: null,
  status: null,
  series_title: null,
  series_volume: null,
  inherit_series_voice: true,
  archived_at: null,
  target_words: null,
  author_typology: null,
  dramatic_form: null,
  ai_role: null,
  canon_strictness: null,
};

const SERIES: Series[] = [];

function renderWithOpener(makeUi: (openerId: string, onClose: () => void) => ReactNode) {
  function Harness() {
    const [open, setOpen] = useState(true);
    const close = useCallback(() => setOpen(false), []);
    return (
      <div>
        <button type="button" id="opener">
          opener
        </button>
        {open && makeUi("opener", close)}
      </div>
    );
  }
  const rootRoute = createRootRoute({
    component: () => (
      <>
        <Harness />
        <Outlet />
      </>
    ),
  });
  const settingsRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/settings",
    component: () => <p>settings</p>,
  });
  const router = createRouter({
    routeTree: rootRoute.addChildren([settingsRoute]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/writing/series") return reply.get("/api/writing/series", 200, SERIES);
    throw new Error(`unexpected GET: ${path}`);
  });
});

afterEach(() => {
  queryClient.clear();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

it("offers a language the registry adds, in the registry's order, without a code change", async () => {
  renderWithOpener((openerId, onClose) => (
    <BookSettings novel={NOVEL} openerId={openerId} onClose={onClose} />
  ));
  const segment = await screen.findByRole("radiogroup", {
    name: catalogText(de, "writing.settings.languageLabel"),
  });
  const options = within(segment).getAllByRole("radio");
  expect(options.map((option) => option.closest("label")?.textContent)).toEqual(["DE", "EN", "FR", "PT-BR"]);
});
