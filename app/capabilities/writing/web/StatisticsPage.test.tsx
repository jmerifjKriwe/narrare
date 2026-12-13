// @vitest-environment jsdom
/**
 * The statistics page (#1037): the window switch asks the reading for its
 * window, the strip reads the window's own series beside the reading's
 * current figures, the chart carries one column per day, and a book
 * choice narrows the chart without touching the strip. Only the API
 * client is mocked; the page's model runs unmocked.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";

// Full-suite load: renders RouterProvider; see WorkspacePage.test.tsx.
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

import type { Activity, ActivityNovel, ActivityPoint } from "@shell/lib/api/client";
import { formatDay, formatNumber } from "@shell/lib/format";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";
import { rootRoute } from "@shell/routes/__root";

import { StatisticsPage } from "./StatisticsPage";

/** A test-only mount under the real shell root, as the shelf's harness
 *  mounts it — the route gate is routes.test's business. */
const statisticsTestRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/statistics",
  component: StatisticsPage,
});

const api = apiMock();

function points(words: number[]): ActivityPoint[] {
  return words.map((count, index) => ({
    date: `2026-12-${String(index + 1).padStart(2, "0")}`,
    words: count,
  }));
}

function novel(id: string, title: string, words: number[]): ActivityNovel {
  return { novel_id: id, title, points: points(words) };
}

function row(
  series: ActivityPoint[],
  novels: ActivityNovel[],
  goal: number | null,
  weeklyAverage = 128.6,
): Activity {
  const today = series.at(-1)?.words ?? 0;
  return {
    points: series,
    novels,
    streak_days: 3,
    weekly_average: weeklyAverage,
    today_words: today,
    daily_goal_words: goal,
    goal_met: goal !== null && today >= goal,
    goal_remaining: goal !== null ? Math.max(0, goal - today) : 0,
  };
}

function zeros(days: number, words = 0): number[] {
  return Array<number>(days).fill(words);
}

function deferred() {
  let resolve!: (value: Activity) => void;
  const promise = new Promise<Activity>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

const WEEK = points([0, 300, -100, 0, 450, 50, 200]);
const DEAD = novel("11111111-1111-4111-8111-111111111111", "Dead Signal", [600, 0, 0, 0, 0, 0, 0]);
const DEAD30 = novel(
  "11111111-1111-4111-8111-111111111111",
  "Dead Signal",
  Array<number>(30).fill(0),
);

let answers: Record<number, Activity>;
let held: Record<number, Promise<Activity>>;
let refused: number[];
let late: ReturnType<typeof deferred>;

function failed() {
  return reply.get("/api/writing/activity", 422, {
    detail: [{ loc: ["query", "days"], msg: "unavailable", type: "value_error" }],
  });
}

function renderPage() {
  const router = createRouter({
    routeTree: rootRoute.addChildren([statisticsTestRoute]),
    history: createMemoryHistory({ initialEntries: ["/statistics"] }),
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

type WindowKey = `writing.statistics.window.${7 | 30 | 90 | 365}`;

async function pick(days: number) {
  fireEvent.click(
    await screen.findByRole("button", { name: catalogText(de, `writing.statistics.window.${days}` as WindowKey) }),
  );
}

const strip = () => document.querySelector("[data-atelier-strip]") as HTMLElement;
const chart = () => document.querySelector("[data-statistics-chart]") as HTMLElement;
const readout = () => document.querySelector("[data-readout]") as HTMLElement;
const dayColumns = () => document.querySelectorAll("[data-day]");
const column = (day: string) => document.querySelector(`[data-day='${day}']`) as HTMLElement;
const table = () => screen.getByRole("table", { name: catalogText(de, "writing.statistics.books.label") });

function figure(label: string): string {
  const dt = [...(strip()?.querySelectorAll("dt") ?? [])].find((node) => node.textContent === label);
  return dt?.nextElementSibling?.textContent ?? "";
}

async function shows(label: string, value: string) {
  await waitFor(() => expect(figure(label)).toBe(value));
}

beforeEach(() => {
  answers = { 30: row(points(zeros(30)), [], null) };
  held = {};
  refused = [];
  late = deferred();
  api.GET.mockImplementation(async (path: string, init?: { params?: { query?: { days?: number } } }) => {
    if (path === "/api/settings") return reply.get("/api/settings", 200, settings());
    if (path !== "/api/writing/activity") throw new Error(`unexpected request: ${path}`);
    const asked = init?.params?.query?.days ?? 30;
    if (refused.includes(asked)) return failed();
    const waiting = held[asked];
    if (waiting !== undefined) return reply.get("/api/writing/activity", 200, await waiting);
    const answer = answers[asked];
    if (answer === undefined) throw new Error(`no answer scripted for days=${asked}`);
    return reply.get("/api/writing/activity", 200, answer);
  });
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  applyLocale("de");
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the statistics page", () => {
  it("asks for the window the reader picks", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.statistics.title") });
    await pick(7);
    await waitFor(() =>
      expect(api.GET).toHaveBeenCalledWith("/api/writing/activity", {
        params: { query: { days: 7 } },
      }),
    );
  });

  it("the strip reads the window's series and the reading's current figures", async () => {
    answers = { 7: row(WEEK, [DEAD], 200) };
    renderPage();
    await pick(7);
    await shows(catalogText(de, "writing.statistics.strip.total"), "900");
    expect(figure(catalogText(de, "writing.statistics.strip.meanPerDay"))).toBe("128,6");
    expect(figure(catalogText(de, "writing.statistics.strip.activeDays"))).toBe("5");
    expect(figure(catalogText(de, "writing.statistics.strip.goalMetDays"))).toBe("3");
    expect(figure(catalogText(de, "writing.statistics.strip.streak"))).toBe("3");
    expect(figure(catalogText(de, "writing.statistics.strip.bestDay"))).toContain(
      formatDay("2026-12-05", { day: "numeric", month: "long" }),
    );
    expect(strip().textContent).toContain(catalogText(de, "writing.shelf.banner.dailyMet"));
    expect(strip().textContent).toContain("unabhängig vom Zeitraum");
  });

  it("the chart names its window, marks today, keeps a zero day visible and a negative day below the line", async () => {
    answers = { 7: row(WEEK, [DEAD], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    expect(chart().getAttribute("aria-label")).toBe(t("writing.statistics.chart.label", { days: 7 }));
    expect(column("2026-12-07").getAttribute("data-today")).toBe("true");
    expect(column("2026-12-03").getAttribute("data-words")).toBe("-100");
    expect(Number(column("2026-12-01").querySelector("rect")?.getAttribute("height"))).toBeGreaterThan(0);
    expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(1);
  });

  it("the chart is a slider whose value follows focus, keys and hover", async () => {
    answers = { 7: row(WEEK, [], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    expect(chart().getAttribute("role")).toBe("slider");
    expect(chart().getAttribute("aria-valuemin")).toBe("0");
    expect(chart().getAttribute("aria-valuemax")).toBe("6");
    expect(chart().getAttribute("aria-valuenow")).toBe("6");
    expect(chart().getAttribute("aria-valuetext")).toBe(readout().textContent);
    expect(readout().textContent).toContain(formatDay("2026-12-07", { day: "numeric", month: "long" }));
    fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(chart().getAttribute("aria-valuenow")).toBe("5");
    expect(chart().getAttribute("aria-valuetext")).toBe(readout().textContent);
    fireEvent.keyDown(chart(), { key: "ArrowUp" });
    expect(chart().getAttribute("aria-valuenow")).toBe("6");
    fireEvent.keyDown(chart(), { key: "ArrowUp" });
    expect(chart().getAttribute("aria-valuenow")).toBe("6");
    fireEvent.keyDown(chart(), { key: "ArrowDown" });
    expect(chart().getAttribute("aria-valuenow")).toBe("5");
    fireEvent.mouseOver(column("2026-12-03"));
    expect(chart().getAttribute("aria-valuenow")).toBe("2");
    expect(chart().getAttribute("aria-valuetext")).toBe(readout().textContent);
    expect(readout().textContent).toContain(formatDay("2026-12-03", { day: "numeric", month: "long" }));
  });

  it("without a goal the goal figures are absent, not zero", async () => {
    answers = { 7: row(WEEK, [], null) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    expect(strip().textContent).not.toContain(catalogText(de, "writing.statistics.strip.goalMetDays"));
    expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0);
  });

  it("a window's figures never wear another window's label, and the streak does not move", async () => {
    answers = { 30: row(points(zeros(30)), [], 200), 90: row(points(zeros(90, 11)), [], 200) };
    renderPage();
    await pick(90);
    await shows(catalogText(de, "writing.statistics.strip.total"), "990");
    expect(dayColumns()).toHaveLength(90);
    expect(figure(catalogText(de, "writing.statistics.strip.streak"))).toBe("3");
  });

  it("the thirty-day mean is the reading's weekly average", async () => {
    answers = {
      30: row(points(zeros(30).map((_, index) => (index === 29 ? 100 : 0))), [], null, 3.3),
    };
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.meanPerDay"), "3,3");
  });

  it("a late answer for an earlier window never replaces the newer one", async () => {
    answers = { 30: row(points(zeros(30)), [], 200), 90: row(points(zeros(90, 11)), [], 200) };
    held = { 7: late.promise };
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.total"), "0");
    await pick(7);
    await pick(90);
    late.resolve(row(WEEK, [], 200));
    await shows(catalogText(de, "writing.statistics.strip.total"), "990");
    expect(dayColumns()).toHaveLength(90);
  });

  it("a failed window switch shows the error face and retries the same window", async () => {
    answers = { 30: row(points(zeros(30)), [], null), 7: row(WEEK, [], null) };
    refused = [7];
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.total"), "0");
    await pick(7);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.shelf.banner.error.title"))).toBeTruthy();
    expect(dayColumns()).toHaveLength(0);
    refused = [];
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
  });

  it("selecting a book narrows the chart and not the strip", async () => {
    answers = { 7: row(WEEK, [DEAD], 200) };
    renderPage();
    await pick(7);
    await shows(catalogText(de, "writing.statistics.strip.total"), "900");
    fireEvent.change(screen.getByRole("combobox", { name: catalogText(de, "writing.statistics.books.pick") }), {
      target: { value: DEAD.novel_id },
    });
    await waitFor(() => expect(column("2026-12-07").getAttribute("data-words")).toBe("0"));
    expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0);
    expect(table().textContent).toContain("600");
    expect(figure(catalogText(de, "writing.statistics.strip.total"))).toBe("900");
  });

  it("a window change returns to all books", async () => {
    answers = {
      7: row(WEEK, [DEAD], 200),
      30: row(points(zeros(30).map((_, i) => (i === 29 ? 40 : 0))), [DEAD30], 200),
    };
    renderPage();
    await pick(7);
    await shows(catalogText(de, "writing.statistics.strip.total"), "900");
    fireEvent.change(screen.getByRole("combobox", { name: catalogText(de, "writing.statistics.books.pick") }), {
      target: { value: DEAD.novel_id },
    });
    await waitFor(() => expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0));
    await pick(30);
    await waitFor(() => expect(dayColumns()).toHaveLength(30));
    expect(column("2026-12-30").getAttribute("data-words")).toBe("40");
    expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(1);
  });

  it("the readout names the focused and the hovered day", async () => {
    answers = { 7: row(WEEK, [], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(readout().textContent).toContain(
      formatDay("2026-12-06", { day: "numeric", month: "long" }),
    );
    expect(readout().textContent).toContain("50");
    // The slider announces its own value changes; a live region would speak twice.
    expect(readout().getAttribute("aria-live")).toBeNull();
    expect(chart().contains(readout())).toBe(false);
    fireEvent.mouseOver(column("2026-12-03"));
    expect(readout().textContent).toContain(
      formatDay("2026-12-03", { day: "numeric", month: "long" }),
    );
    expect(readout().textContent).toContain(formatNumber(-100));
  });


  it("a selected book that vanishes from the reading returns to all books", async () => {
    const series = points(zeros(30).map((_, i) => (i === 29 ? 40 : 0)));
    answers = { 30: row(series, [DEAD30], 200) };
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.total"), "40");
    fireEvent.change(screen.getByRole("combobox", { name: catalogText(de, "writing.statistics.books.pick") }), {
      target: { value: DEAD.novel_id },
    });
    await waitFor(() => expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0));
    answers = { 30: row(series, [], 200) };
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["activity", { days: 30 }] });
    });
    await waitFor(() => expect(dayColumns()).toHaveLength(30));
    expect(column("2026-12-30").getAttribute("data-words")).toBe("40");
    expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(1);
  });
  it("keyboard navigation takes precedence over a stationary hover", async () => {
    answers = { 7: row(WEEK, [], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    fireEvent.mouseOver(column("2026-12-03"));
    expect(readout().textContent).toContain(formatDay("2026-12-03", { day: "numeric", month: "long" }));
    fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(readout().textContent).toContain(formatDay("2026-12-06", { day: "numeric", month: "long" }));
  });

  it("keyboard navigation scrolls the focused day into view", async () => {
    answers = { 7: row(WEEK, [], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    const scroller = chart().parentElement?.parentElement as HTMLElement;
    Object.defineProperties(scroller, {
      clientWidth: { value: 300, configurable: true },
      scrollWidth: { value: 730, configurable: true },
    });
    fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(scroller.scrollLeft).toBeGreaterThan(0);
  });

  it("hovering a bar does not reset manual chart scrolling", async () => {
    answers = { 7: row(WEEK, [], 200) };
    renderPage();
    await pick(7);
    await waitFor(() => expect(dayColumns()).toHaveLength(7));
    const scroller = chart().parentElement?.parentElement as HTMLElement;
    Object.defineProperties(scroller, {
      clientWidth: { value: 300, configurable: true },
      scrollWidth: { value: 730, configurable: true },
    });
    fireEvent.keyDown(chart(), { key: "ArrowLeft" });
    expect(scroller.scrollLeft).toBeGreaterThan(0);
    scroller.scrollLeft = 0;
    fireEvent.mouseOver(column("2026-12-03"));
    expect(scroller.scrollLeft).toBe(0);
  });

  it("the strip links to the settings where the goal is set", async () => {
    answers = { 30: row(points(zeros(30)), [], 200) };
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.total"), "0");
    expect(
      screen.getByRole("link", { name: catalogText(de, "writing.statistics.strip.adjustGoal") }).getAttribute("href"),
    ).toBe("/settings");
  });

  it("the loading face shows no figure", async () => {
    held = { 30: new Promise<Activity>(() => {}) };
    renderPage();
    await act(async () => {});
    expect(document.querySelector("[data-atelier-strip]")).toBeNull();
    expect(dayColumns()).toHaveLength(0);
  });

  it("a fresh atelier shows an honest zero window", async () => {
    answers = { 30: row(points(zeros(30)), [], null) };
    renderPage();
    await shows(catalogText(de, "writing.statistics.strip.total"), "0");
    expect(screen.getByText(catalogText(de, "writing.statistics.books.empty"))).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});