// @vitest-environment jsdom
/**
 * The Usage page (contract 2.8) — rendered in isolation over the mocked API
 * client, the query real.
 *
 * The pins: the populated payload renders the by-task row, the by-model
 * rows and the totals row (calls, errors, input/output tokens, cost and
 * the unpriced count) with the cost-coverage footnote; switching the
 * period to 7 days refetches with `days=7`; returning refreshes the default
 * summary and switching back refreshes the cached period; the empty payload
 * renders the empty-state text with no error face.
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
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { components } from "@shell/lib/api/schema";
import { formatNumber } from "@shell/lib/format";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { UsagePage } from "./UsagePage";

const api = apiMock();

type UsageSummary = components["schemas"]["UsageSummary"];

configure({ asyncUtilTimeout: 5000 });

const populated: UsageSummary = {
  period_days: 30,
  totals: {
    calls: 4,
    errors: 1,
    input_tokens: 61000,
    output_tokens: 40500,
    cost_usd: 0.9,
    priced_calls: 3,
    unpriced_calls: 1,
  },
  by_task: [
    {
      task_key: "writing.continuation",
      calls: 3,
      errors: 1,
      input_tokens: 31000,
      output_tokens: 20500,
      cost_usd: 0.6,
      priced_calls: 2,
      unpriced_calls: 1,
    },
    {
      task_key: "chat.ask",
      calls: 1,
      errors: 0,
      input_tokens: 30000,
      output_tokens: 20000,
      cost_usd: 0.3,
      priced_calls: 1,
      unpriced_calls: 0,
    },
  ],
  by_model: [
    {
      model: "model-alpha",
      provider_kind: "fake",
      calls: 2,
      errors: 0,
      input_tokens: 31000,
      output_tokens: 20500,
      cost_usd: 0.6,
      priced_calls: 2,
      unpriced_calls: 0,
    },
    {
      model: "model-beta",
      provider_kind: "openai",
      calls: 2,
      errors: 1,
      input_tokens: 30000,
      output_tokens: 20000,
      cost_usd: 0.3,
      priced_calls: 1,
      unpriced_calls: 1,
    },
  ],
};

const empty: UsageSummary = {
  period_days: 30,
  totals: {
    calls: 0,
    errors: 0,
    input_tokens: null,
    output_tokens: null,
    cost_usd: null,
    priced_calls: 0,
    unpriced_calls: 0,
  },
  by_task: [],
  by_model: [],
};

/** One group whose calls reported neither tokens nor cost: every figure
 *  is NULL on the wire and must read as the dash, never as zero. */
const unreported: UsageSummary = {
  period_days: 30,
  totals: {
    calls: 2,
    errors: 2,
    input_tokens: null,
    output_tokens: null,
    cost_usd: null,
    priced_calls: 0,
    unpriced_calls: 2,
  },
  by_task: [
    {
      task_key: "chat.ask",
      calls: 2,
      errors: 2,
      input_tokens: null,
      output_tokens: null,
      cost_usd: null,
      priced_calls: 0,
      unpriced_calls: 2,
    },
  ],
  by_model: [
    {
      model: "model-alpha",
      provider_kind: "fake",
      calls: 2,
      errors: 2,
      input_tokens: null,
      output_tokens: null,
      cost_usd: null,
      priced_calls: 0,
      unpriced_calls: 2,
    },
  ],
};

let payload: UsageSummary;

function summaryCalls(): Array<[string, { params?: { query?: { days?: number } } } | undefined]> {
  return api.GET.mock.calls as unknown as Array<
    [string, { params?: { query?: { days?: number } } } | undefined]
  >;
}

const testRoot = createRootRoute({ component: () => <Outlet /> });
const usageRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/usage",
  component: UsagePage,
});

function renderPage() {
  const router = createRouter({
    routeTree: testRoot.addChildren([usageRoute]),
    history: createMemoryHistory({ initialEntries: ["/settings/usage"] }),
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

function cellsOf(row: HTMLElement): string[] {
  return Array.from(row.querySelectorAll("th, td")).map((cell) => cell.textContent ?? "");
}

const cost = (value: number) =>
  formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 6 });

beforeEach(() => {
  api.GET.mockReset();
  payload = populated;
  api.GET.mockImplementation(async (path: string, opts?: { params?: { query?: { days?: number } } }) => {
    if (path === "/api/llm-calls/summary") {
      return reply.get("/api/llm-calls/summary", 200, {
        ...payload,
        period_days: opts?.params?.query?.days ?? 30,
      });
    }
    throw new Error(`unexpected GET: ${path}`);
  });
  localStorage.clear();
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  applyLocale(null);
});

describe("the populated page", () => {
  it("renders the by-task row, the by-model rows, the totals row with its unpriced count, and the cost footnote", async () => {
    renderPage();

    const taskRow = (await screen.findByText("writing.continuation")).closest("tr");
    expect(taskRow).not.toBeNull();
    expect(cellsOf(taskRow as HTMLElement)).toEqual([
      "writing.continuation",
      formatNumber(3),
      formatNumber(1),
      formatNumber(31000),
      formatNumber(20500),
      cost(0.6),
      formatNumber(1),
    ]);

    // Scoped by testid, not by the total's label: the German All-time
    // period wears the same word ("Gesamt") as the totals row.
    const totalRow = screen.getByTestId("usage-total-row");
    expect(cellsOf(totalRow)).toEqual([
      catalogText(de, "settings.usage.total"),
      formatNumber(4),
      formatNumber(1),
      formatNumber(61000),
      formatNumber(40500),
      cost(0.9),
      formatNumber(1),
    ]);

    expect(
      screen.getByRole("heading", { name: catalogText(de, "settings.usage.byModel") }),
    ).toBeTruthy();
    const modelRows = screen.getAllByTestId("usage-model-row");
    expect(modelRows).toHaveLength(2);
    expect(cellsOf(modelRows[0] as HTMLElement)).toEqual([
      "model-alpha",
      "fake",
      formatNumber(2),
      formatNumber(0),
      formatNumber(31000),
      formatNumber(20500),
      cost(0.6),
      formatNumber(0),
    ]);
    expect(cellsOf(modelRows[1] as HTMLElement)).toEqual([
      "model-beta",
      "openai",
      formatNumber(2),
      formatNumber(1),
      formatNumber(30000),
      formatNumber(20000),
      cost(0.3),
      formatNumber(1),
    ]);

    expect(screen.getByText(catalogText(de, "settings.usage.costNote"))).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders the dash — never a zero — for a group that reported no tokens or cost", async () => {
    payload = unreported;
    renderPage();

    const taskRow = (await screen.findByText("chat.ask")).closest("tr");
    expect(taskRow).not.toBeNull();
    expect(cellsOf(taskRow as HTMLElement)).toEqual([
      "chat.ask",
      formatNumber(2),
      formatNumber(2),
      "—",
      "—",
      "—",
      formatNumber(2),
    ]);

    const totalRow = screen.getByTestId("usage-total-row");
    expect(cellsOf(totalRow)).toEqual([
      catalogText(de, "settings.usage.total"),
      formatNumber(2),
      formatNumber(2),
      "—",
      "—",
      "—",
      formatNumber(2),
    ]);

    const modelRows = screen.getAllByTestId("usage-model-row");
    expect(modelRows).toHaveLength(1);
    expect(cellsOf(modelRows[0] as HTMLElement)).toEqual([
      "model-alpha",
      "fake",
      formatNumber(2),
      formatNumber(2),
      "—",
      "—",
      "—",
      formatNumber(2),
    ]);
  });
  it("switching the period to 7 days refetches with days=7", async () => {
    renderPage();
    await screen.findByText("writing.continuation");

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.usage.last7") }));

    await waitFor(() =>
      expect(
        summaryCalls().some(
          ([path, opts]) => path === "/api/llm-calls/summary" && opts?.params?.query?.days === 7,
        ),
      ).toBe(true),
    );
  });

  it("refreshes the default and cached 7-day summaries after returning to Usage", async () => {
    const requestedDays = () => summaryCalls().map(([, opts]) => opts?.params?.query?.days);
    const last7 = () => screen.getByRole("button", { name: catalogText(de, "settings.usage.last7") });
    const emptyText = catalogText(de, "settings.usage.empty");
    const first = renderPage();
    await screen.findByText("writing.continuation");

    fireEvent.click(last7());
    await screen.findByText("writing.continuation");
    expect(requestedDays()).toEqual([30, 7]);
    first.unmount();

    payload = empty;
    renderPage();

    expect(await screen.findByText(emptyText)).toBeTruthy();
    expect(screen.getByTestId("usage-period-30").getAttribute("aria-pressed")).toBe("true");
    expect(requestedDays()).toEqual([30, 7, 30]);

    fireEvent.click(last7());
    expect(screen.getByText("writing.continuation")).toBeTruthy();
    await waitFor(
      () => expect(requestedDays()).toEqual([30, 7, 30, 7]),
      { timeout: 2000 },
    );
    expect(await screen.findByText(emptyText)).toBeTruthy();
  });
});

describe("the empty page", () => {
  it("renders the empty-state text and no error face", async () => {
    payload = empty;
    renderPage();

    expect(await screen.findByText(catalogText(de, "settings.usage.empty"))).toBeTruthy();
    expect(screen.queryByTestId("usage-model-row")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(catalogText(de, "settings.usage.error"))).toBeNull();
  });
});

describe("the refused read", () => {
  it("names the outage and offers the retry — no table, no empty text", async () => {
    api.GET.mockImplementation(async (_path: string) =>
      reply.get("/api/llm-calls/summary", 422, {
        detail: [{ loc: ["query", "days"], msg: "down", type: "value_error" }],
      }),
    );
    renderPage();

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "settings.usage.error"));
    expect(screen.getByRole("button", { name: catalogText(de, "settings.retry") })).toBeTruthy();
    expect(screen.queryByTestId("usage-task-row")).toBeNull();
    expect(screen.queryByTestId("usage-model-row")).toBeNull();
    expect(screen.queryByText(catalogText(de, "settings.usage.empty"))).toBeNull();
  });
});
