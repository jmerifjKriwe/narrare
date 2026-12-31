// @vitest-environment jsdom
/**
 * The prompts surface (W8 Task 12) — the settings area's third page, driven
 * over a bare router with the API client mocked at its module boundary; the
 * queries and the query client are real. The live test's wire is `fetch` +
 * SSE (the writing continuation's transport), so that seam is stubbed on
 * `globalThis.fetch`.
 *
 * The pins hold the honest-state rules and the draft's authority: the
 * catalog's override marks on their real fields, the novel filter composing,
 * the editor's scope chips (the novel chip only where scopable), the
 * preview's POST round-trip with/without the draft (the browser-callable
 * seam Task 11 moved to POST), the contract diagnostic's three faces, the
 * 422 refusal family in its exact copy, and the live test whose warning
 * precedes the call — the SSE stream rendered live with the fake driver's
 * honest mark, the coded faces localized by code.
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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Novel, PromptDetail, PromptPreview, PromptRevisionSummary, PromptSummary } from "@shell/lib/api/client";
import type { Catalog } from "@shell/lib/generated/catalogs";
import { formatDate } from "@shell/lib/format";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { novel } from "@shell/lib/test/fixtures";

import { PromptsPage } from "./PromptsPage";

const api = apiMock();

configure({ asyncUtilTimeout: 15_000 });
vi.setConfig({ testTimeout: 25_000 });

const NOVEL_A = novel({ id: "novel-1", title: "Dead Signal", genre: null, archived_at: null, updated_at: "2026-11-20T10:00:00Z" });
const NOVEL_B = novel({ id: "novel-2", title: "Im Stillen Wald", genre: null, archived_at: null, updated_at: "2026-11-19T10:00:00Z" });

const BUNDLED =
  "# System-Direktive: Ghost-Writing\nDu bist ein literarischer Ghost-Writing-Assistent.\nKapitel: {{chapter_title}}\nManuskript-Ende:\n{{tail}}\n";

const VARIABLES = [
  { name: "chapter_title", example: "Kapitel 2 — Nevada Echoes" },
  { name: "tail", example: "Fließtext-Puffer" },
];

function summary(overrides: Partial<PromptSummary> = {}): PromptSummary {
  return {
    key: "writing.continuation",
    novel_scopable: true,
    series_inheritance: "inherit",
    override_global: false,
    override_novel: false,
    override_series: false,
    bundled_summary: "Ghost-Writing & dynamische Satzfortführung im Manuskript.",
    ...overrides,
  };
}

const baseSummaries = (): PromptSummary[] => [
  summary(),
  summary({ key: "chat.ask", novel_scopable: false, bundled_summary: "Dialogische Befragung der Lore und Manuskript-Zusammenhänge." }),
  summary({ key: "knowledge.extract-entities", series_inheritance: "unconditional", bundled_summary: "Erkennt Figuren, Orte, Artefakte und Relationen." }),
  summary({ key: "knowledge.check-consistency", series_inheritance: "unconditional", bundled_summary: "Kausalitäts-Audit gegen verankerte Figurenbiografien." }),
  summary({ key: "knowledge.entity-interview", bundled_summary: "Fragt passend zum Entitätstyp und sammelt Name, Aliasse, Schlagworte, Beschreibung und Beziehungen." }),
];

function detail(overrides: Partial<PromptDetail> = {}): PromptDetail {
  return {
    bundled_content: BUNDLED,
    variables: VARIABLES,
    override: null,
    effective_content: BUNDLED,
    ...overrides,
  };
}

/** The refusal face's localized headline for a known reason. */
function refusalHeadline(reason: string): string {
  return catalogText(de, "prompts.refusal.headline").replace("{reason}", catalogText(de, `prompts.refusal.reason.${reason}` as keyof Catalog));
}

let novelList: Novel[];
let summaries: PromptSummary[];
let details: Record<string, PromptDetail>;
let novelOverridePresent: boolean;
let revisionRows: PromptRevisionSummary[];

/** A controllable promise for the reset's in-flight network edges. */
function deferred<T>(): { promise: Promise<T>; resolve(value: T): void; reject(reason?: unknown): void } {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

/** The mock instance's reads. The list answers per novel_id; the detail per
 *  key and scope — the shapes mirror the wire. */
type GetMock = (
  path: string,
  init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } },
) => Promise<unknown>;

function scriptReads(): void {
  api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
    if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novelList);
    if (path === "/api/prompts") {
      const novelId = init?.params?.query?.novel_id;
      const seriesId = init?.params?.query?.series_id;
      if (novelId === undefined) return reply.get("/api/prompts", 200, summaries);
      // The novel-scope ask: override_novel answers per the seeded marks;
      // a series-carrying ask (fix round 1) marks the series face per
      // key by the production rule (Greptile F3): knowledge keys ride
      // the series tier unconditionally, the gated keys only while the
      // asked volume inherits the series voice.
      const askNovel = novelList.find((candidate) => candidate.id === novelId);
      // HeyDeer N3: the server mock derives the series face from the
      // row's declared policy, exactly as the prompts service does.
      const ridesSeries = (row: PromptSummary) =>
        seriesId !== undefined &&
        (row.series_inheritance === "unconditional" ||
          askNovel?.inherit_series_voice === true);
      return reply.get("/api/prompts", 200, summaries.map((row) => ({
        ...row,
        override_novel:
          row.key === "writing.continuation" && novelId === "novel-1" && novelOverridePresent,
        override_series: ridesSeries(row),
      })));
    }
    if (path === "/api/prompts/{key}") {
      const key = init?.params?.path?.key ?? "";
      const row = details[key];
      if (row === undefined) return reply.get("/api/prompts/{key}", 404, { detail: "no bundled prompt carries this key" });
      const seriesId = init?.params?.query?.series_id;
      if (seriesId !== undefined) {
        return reply.get("/api/prompts/{key}", 200, {
          ...row,
          override: { scope: "series" as const, content: "SERIES-DETAIL" },
          effective_content: "SERIES-DETAIL",
        });
      }
      return reply.get("/api/prompts/{key}", 200, row);
    }
    if (path === "/api/prompts/{key}/revisions") {
      return reply.get("/api/prompts/{key}/revisions", 200, revisionRows);
    }
    if (path === "/api/prompts/{key}/revisions/compare") {
      const query = (init?.params?.query ?? {}) as { from?: string; to?: string };
      const texts: Record<string, string> = {
        "rev-1": "Alter Text: {{tail}}",
        "rev-2": "Neuer Text: {{tail}}",
      };
      const byId = (id: string) => ({
        ...(revisionRows.find((row) => row.id === id) ?? revisionRows[0]!),
        content: texts[id] ?? "",
      });
      return reply.get("/api/prompts/{key}/revisions/compare", 200, {
        first: byId(query.from ?? ""),
        second: byId(query.to ?? ""),
      });
    }
    if (path === "/api/prompts/{key}/diff") {
      const key = init?.params?.path?.key ?? "";
      const row = details[key] ?? detail();
      return reply.get("/api/prompts/{key}/diff", 200, {
        bundled_content: row.bundled_content,
        override_content: row.override?.content ?? null,
      });
    }
    throw new Error(`unexpected GET: ${path}`);
  });
}

/** The bare test router the page mounts through: the hub chrome reads the
 *  router's own location state (the active face), so the render needs the
 *  router context — the AI-Regeln suite's pattern. */
const testRoot = createRootRoute({ component: () => <Outlet /> });
const promptsRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/prompts",
  component: PromptsPage,
});
const awayRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/elsewhere",
  component: () => <div data-testid="away">Elsewhere</div>,
});

function renderPage() {
  const router = createRouter({
    routeTree: testRoot.addChildren([promptsRoute, awayRoute]),
    history: createMemoryHistory({ initialEntries: ["/settings/prompts"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** Wait for the page's ready face: the catalog answered, the editor stood. */
async function readyEditor(): Promise<HTMLElement> {
  const cards = await screen.findAllByTestId("prompt-card");
  expect(cards.length).toBe(5);
  return await screen.findByTestId("prompts-editor");
}

beforeEach(() => {
  applyLocale("de");
  novelList = [NOVEL_A, NOVEL_B];
  summaries = baseSummaries();
  details = { "writing.continuation": detail(), "chat.ask": detail(), "knowledge.extract-entities": detail(), "knowledge.check-consistency": detail(), "knowledge.entity-interview": detail() };
  novelOverridePresent = true;
  revisionRows = [];
  scriptReads();
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the catalog with its override marks", () => {
  it("adds no second main landmark — the shell owns the one (#1019)", async () => {
    renderPage();
    const page = await screen.findByTestId("prompts-page");
    expect(page.tagName).toBe("DIV");
    expect(screen.queryAllByRole("main")).toHaveLength(0);
  });

  it("renders the five keys on the global scope, every card on the standard mark", async () => {
    renderPage();
    const cards = await screen.findAllByTestId("prompt-card");
    expect(cards.length).toBe(5);
    const continuation = within(cards[0]!);
    expect(continuation.getByText(catalogText(de, "prompts.key.writing.continuation"))).toBeTruthy();
    expect(continuation.getByText(catalogText(de, "prompts.catalog.globalStandard"))).toBeTruthy();
    // The global-only key carries its scope fact beside the mark.
    const chat = within(cards[1]!);
    expect(chat.getByText(catalogText(de, "prompts.catalog.globalStandard"))).toBeTruthy();
    expect(chat.getByText(catalogText(de, "prompts.catalog.globalOnly"))).toBeTruthy();
    // No novel badge on the global scope.
    expect(screen.queryByTestId("override-badge")).toBeNull();
  });

  it("a global override flips the mark on its key", async () => {
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    scriptReads();
    renderPage();
    const cards = await screen.findAllByTestId("prompt-card");
    expect(within(cards[0]!).getByText(catalogText(de, "prompts.catalog.globalOverride"))).toBeTruthy();
    expect(within(cards[1]!).getByText(catalogText(de, "prompts.catalog.globalStandard"))).toBeTruthy();
  });

  it("the novel filter composes: the list re-asks with the novel, the inherits mark and the badge stand", async () => {
    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts", expect.objectContaining({
      params: expect.objectContaining({ query: { novel_id: "novel-1" } }),
    })));
    const cards = await screen.findAllByTestId("prompt-card");
    expect(within(cards[0]!).getByText(catalogText(de, "prompts.catalog.novelOverride").replace("{novel}", "Dead Signal"))).toBeTruthy();
    expect(within(cards[1]!).getByText(catalogText(de, "prompts.catalog.globalOnly"))).toBeTruthy();
    const badge = screen.getByTestId("override-badge");
    expect(badge.textContent).toContain("1 roman-spezifischer Override aktiv");
    // Back to global: the badge goes, the global marks answer.
    fireEvent.change(select, { target: { value: "" } });
    await waitFor(() => expect(screen.queryByTestId("override-badge")).toBeNull());
  });
});

describe("the editor's scope chips", () => {
  it("mounts on the first key with the effective text and the variable legend", async () => {
    renderPage();
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe(BUNDLED);
    const legend = within(editor).getByTestId("variables-legend");
    expect(legend.textContent).toContain("chapter_title");
    expect(legend.textContent).toContain("tail");
    expect(within(editor).getByText(catalogText(de, "prompts.key.writing.continuation.desc"))).toBeTruthy();
  });

  it("a member volume that inherits the series voice reads the series tier (fix round 1)", async () => {
    novelList = [
      novel({ id: "novel-3", title: "Serienband", series_id: "se1", inherit_series_voice: true }),
    ];
    renderPage();
    await readyEditor();
    fireEvent.change(screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement, {
      target: { value: "novel-3" },
    });
    const cards = await screen.findAllByTestId("prompt-card");
    expect(
      within(cards[0]!).getByText(
        catalogText(de, "prompts.catalog.inheritsSeries").replace("{novel}", "Serienband"),
      ),
    ).toBeTruthy();
    const editor = await screen.findByTestId("prompts-editor");
    expect(
      await within(editor).findByText(catalogText(de, "prompts.editor.overrideActive.series")),
    ).toBeTruthy();
    expect(
      api.GET.mock.calls.some(
        ([p, i]) =>
          p === "/api/prompts/{key}" && i?.params?.query?.series_id === "se1",
      ),
    ).toBe(true);
  });

  it("a volume that opted out carries the series context for knowledge keys only (Greptile F3)", async () => {
    novelList = [
      novel({ id: "novel-3", title: "Serienband", series_id: "se1", inherit_series_voice: false }),
    ];
    renderPage();
    await readyEditor();
    fireEvent.change(screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement, {
      target: { value: "novel-3" },
    });
    const cards = await screen.findAllByTestId("prompt-card");
    // The gated writing key inherits plainly: no series face, and its
    // detail ask never carries the series context.
    expect(
      within(cards[0]!).getByText(
        catalogText(de, "prompts.catalog.inherits").replace("{novel}", "Serienband"),
      ),
    ).toBeTruthy();
    const editor = await screen.findByTestId("prompts-editor");
    expect(editor).toBeTruthy();
    await waitFor(() =>
      expect(
        api.GET.mock.calls.some(
          ([p, i]) => p === "/api/prompts/{key}" && i?.params?.path?.key === "writing.continuation",
        ),
      ).toBe(true),
    );
    expect(
      api.GET.mock.calls.filter(
        ([p, i]) =>
          p === "/api/prompts/{key}" &&
          i?.params?.path?.key === "writing.continuation" &&
          i?.params?.query?.series_id !== undefined,
      ),
    ).toEqual([]);
    // The unconditional knowledge key rides the series tier at its real
    // scope: the catalog marks the series face, the detail ask carries
    // the series, the editor shows the series state, and the preview
    // rides the same scope.
    const knowledgeCard = cards.find(
      (card) => card.getAttribute("data-key") === "knowledge.extract-entities",
    )!;
    expect(
      await within(knowledgeCard).findByText(
        catalogText(de, "prompts.catalog.inheritsSeries").replace("{novel}", "Serienband"),
      ),
    ).toBeTruthy();
    fireEvent.click(knowledgeCard);
    const knowledgeEditor = await screen.findByTestId("prompts-editor");
    expect(
      await within(knowledgeEditor).findByText(catalogText(de, "prompts.editor.overrideActive.series")),
    ).toBeTruthy();
    await waitFor(() =>
      expect(
        api.GET.mock.calls.some(
          ([p, i]) =>
            p === "/api/prompts/{key}" &&
            i?.params?.path?.key === "knowledge.extract-entities" &&
            i?.params?.query?.series_id === "se1",
        ),
      ).toBe(true),
    );
    fireEvent.click(within(knowledgeEditor).getByTestId("preview-button"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/prompts/{key}/preview",
        expect.objectContaining({
          params: expect.objectContaining({
            path: { key: "knowledge.extract-entities" },
            query: expect.objectContaining({ series_id: "se1" }),
          }),
        }),
      ),
    );
  });

  it("with a novel selected the novel chip stands and rides the novel scope; a chip switch re-asks", async () => {
    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    const editor = await screen.findByTestId("prompts-editor");
    const novelChip = within(editor).getByTestId("scope-chip-novel");
    expect(novelChip.textContent).toContain("Dieser Roman: Dead Signal");
    // The novel tier is the default editing scope: the detail re-asks with
    // the novel id.
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } }),
    })));
    // The chip switch flips the detail's scope ask.
    fireEvent.click(within(editor).getByTestId("scope-chip-global"));
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: {} }),
    })));
  });

  it("the global-only key wears the Global chip alone, on the global scope", async () => {
    renderPage();
    await readyEditor();
    const cards = await screen.findAllByTestId("prompt-card");
    fireEvent.click(cards[1]!);
    const editor = await screen.findByTestId("prompts-editor");
    expect(within(editor).queryByTestId("scope-chip-novel")).toBeNull();
    expect(within(editor).getByTestId("scope-chip-global")).toBeTruthy();
    // Even with a novel filtered, chat.ask stays on the global scope.
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "chat.ask" }, query: {} }),
    })));
  });
});

describe("the preview", () => {
  function previewAnswer(overrides: Partial<PromptPreview> = {}): PromptPreview {
    return {
      rendered: "Gerenderter Text mit gefülltem Tail.",
      variables: [
        { name: "chapter_title", value: "Kapitel 2 — Nevada Echoes", used: true },
        { name: "tail", value: "Fließtext-Puffer", used: false },
      ],
      diagnostics: { chars: 842, lines: 18, contract_ok: true },
      ...overrides,
    };
  }

  it("the pristine draft previews the saved effective: POST without a body", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, previewAnswer()), {
        params: { path: { key: "writing.continuation" }, query: {} },
        body: undefined,
      }),
    );
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("preview-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/prompts/{key}/preview", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: {} }),
      body: undefined,
    })));
    const card = await screen.findByTestId("preview-card");
    expect(within(card).getByTestId("preview-rendered").textContent).toContain("Gerenderter Text mit gefülltem Tail.");
    expect(within(card).getByText(catalogText(de, "prompts.preview.diagnostics"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "prompts.preview.chars").replace("{count}", "842"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "prompts.preview.lines").replace("{count}", "18"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "prompts.preview.contractOk"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "prompts.preview.used"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "prompts.preview.unused"))).toBeTruthy();
  });

  it("a dirty draft rides the POST body and the novel query", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, previewAnswer()), {
        params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } },
        body: { content: "# Mein Entwurf\n{{tail}}" },
      }),
    );
    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    const novelEditor = await screen.findByTestId("prompts-editor");
    const textarea = within(novelEditor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "# Mein Entwurf\n{{tail}}" } });
    fireEvent.click(within(novelEditor).getByTestId("preview-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/prompts/{key}/preview", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } }),
      body: { content: "# Mein Entwurf\n{{tail}}" },
    })));
  });

  it("a contract failure stands beside the text as its own face", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, previewAnswer({ diagnostics: { chars: 100, lines: 4, contract_ok: false } })), {
        params: { path: { key: "writing.continuation" }, query: {} },
        body: undefined,
      }),
    );
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("preview-button"));
    const card = await screen.findByTestId("preview-card");
    expect(within(card).getByTestId("preview-contract-fail").textContent).toBe(catalogText(de, "prompts.preview.contractFail"));
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a key without a contract says so", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, previewAnswer({ diagnostics: { chars: 100, lines: 4, contract_ok: null } })), {
        params: { path: { key: "writing.continuation" }, query: {} },
        body: undefined,
      }),
    );
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("preview-button"));
    const card = await screen.findByTestId("preview-card");
    expect(within(card).getByText(catalogText(de, "prompts.preview.contractNone"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a refused draft shows the refusal family without the wire's sentence", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 422, { detail: { reason: "syntax", detail: "unexpected 'endif' at line 3" } }), {
        params: { path: { key: "writing.continuation" }, query: {} },
        body: undefined,
      }),
    );
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("preview-button"));
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toContain(catalogText(de, "prompts.refusal.headline").replace("{reason}", catalogText(de, "prompts.refusal.reason.syntax")));
    expect(face.textContent).not.toContain("unexpected 'endif' at line 3");
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  });

  it("names its busy face while the render stands", async () => {
    api.POST.mockImplementation(() => new Promise(() => {}));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("preview-button"));
    expect(await screen.findByText(catalogText(de, "prompts.preview.busy"))).toBeTruthy();
  });
});

describe("the save gate's refusal family", () => {
  async function saveDraft(): Promise<void> {
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "# Umgestimmt\n{{tail}}" } });
    fireEvent.click(within(editor).getByTestId("save-button"));
  }

  it("saves the draft to the editor's scope and flips the page to the saved face", async () => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put(
          "/api/prompts/{key}",
          200,
          detail({ override: { scope: "global", content: "# Umgestimmt\n{{tail}}" } }),
        ),
        {
          params: { path: { key: "writing.continuation" } },
          body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
        },
      ),
    );
    renderPage();
    await saveDraft();
    await waitFor(() => expect(api.PUT).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" } }),
      body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
    })));
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    // The family re-asks: the list's mark moves with the landed write.
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts", expect.anything()));
  });

  it("keystrokes between the save-click and the landing refetch are never clobbered", async () => {
    // The save lands, the invalidation refetch answers with the saved
    // override — the baseline's BYTES change under the cursor. The draft
    // belongs to its author: the keystroke typed while the save was in
    // flight survives, the draft is not reset to the new baseline.
    const SAVED = "# Umgestimmt\n{{tail}}";
    // The PUT scripts the detail its invalidated read will answer, so the
    // landing refetch genuinely carries the saved override.
    const savedDetail = detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED });
    const strictPut = strictReply(reply.put("/api/prompts/{key}", 200, savedDetail), {
      params: { path: { key: "writing.continuation" } },
      body: { content: SAVED, novel_id: null },
    });
    api.PUT.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictPut(path, init);
      details["writing.continuation"] = savedDetail;
      return answer;
    });
    // The landing refetch is the second global detail read; the mount's own
    // read is the first.
    const reads = api.GET.getMockImplementation() as unknown as GetMock;
    let detailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.path?.key === "writing.continuation" && init?.params?.query?.novel_id === undefined) {
        detailReads += 1;
      }
      return reads(path, init);
    });
    renderPage();
    const editor = await readyEditor();
    expect(detailReads).toBe(1);
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(within(editor).getByTestId("save-button"));
    // The keystroke rides the in-flight save.
    fireEvent.change(textarea, { target: { value: `${SAVED} und ein Nachsatz.` } });
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: SAVED, novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    // The refetch landed (the detail now carries the override).
    await waitFor(() => expect(detailReads).toBe(2));
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the page.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(`${SAVED} und ein Nachsatz.`);
  });

  it("the novel scope rides the novel id", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 200, detail()), {
        params: { path: { key: "writing.continuation" } },
        body: { content: "# Roman-Override\n{{tail}}", novel_id: "novel-1" },
      }),
    );
    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    const novelEditor = await screen.findByTestId("prompts-editor");
    const textarea = within(novelEditor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "# Roman-Override\n{{tail}}" } });
    fireEvent.click(within(novelEditor).getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      body: { content: "# Roman-Override\n{{tail}}", novel_id: "novel-1" },
    })));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it.each([
    ["syntax", "Syntax"],
    ["undefined-variable", "Unbekannte Variable"],
    ["include-cycle", "Include-Zyklus"],
    ["contract", "Fehlender Marker"],
    ["dynamic-include", "Dynamisches Include"],
    ["novel-scope", "Scope-Regel"],
  ])("the %s refusal carries its exact copy family", async (reason, label) => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/prompts/{key}", 422, {
          detail: { reason, detail: "die ehrliche Detail-Sentence des Backends" },
        }),
        {
          params: { path: { key: "writing.continuation" } },
          body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
        },
      ),
    );
    renderPage();
    await saveDraft();
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toContain(catalogText(de, "prompts.refusal.headline").replace("{reason}", catalogText(de, `prompts.refusal.reason.${reason}` as keyof Catalog)));
    expect(face.textContent).toContain(label);
    expect(face.textContent).not.toContain("die ehrliche Detail-Sentence des Backends");
  });

  it("the framework's own 422 and every other failure answer generically, the draft kept", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 422, { detail: [{ loc: ["body"], msg: "bad", type: "value_error" }] }), {
        params: { path: { key: "writing.continuation" } },
        body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
      }),
    );
    renderPage();
    await saveDraft();
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toContain(catalogText(de, "prompts.errors.generic"));
    const textarea = screen.getByTestId("draft-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe("# Umgestimmt\n{{tail}}");
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  });

  it("a syntax refusal renders the place sentence with the engine's line", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 422, { detail: { reason: "syntax", detail: "unexpected end of template", line: 3 } }), {
        params: { path: { key: "writing.continuation" } },
        body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
      }),
    );
    renderPage();
    await saveDraft();
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toContain(refusalHeadline("syntax"));
    expect(face.textContent).toContain(catalogText(de, "prompts.refusal.place.syntax").replace("{line}", "3"));
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: "# Umgestimmt\n{{tail}}", novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  });

  it("an undefined-variable refusal names the unknown variable", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 422, { detail: { reason: "undefined-variable", detail: "'nope' is undefined", name: "nope" } }), {
        params: { path: { key: "writing.continuation" } },
        body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
      }),
    );
    renderPage();
    await saveDraft();
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toContain(refusalHeadline("undefined-variable"));
    expect(face.textContent).toContain(catalogText(de, "prompts.refusal.place.undefined-variable").replace("{name}", "nope"));
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: "# Umgestimmt\n{{tail}}", novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  });

  it("a refusal whose cause names nothing keeps the headline alone", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 422, { detail: { reason: "syntax", detail: "unexpected end of template" } }), {
        params: { path: { key: "writing.continuation" } },
        body: { content: "# Umgestimmt\n{{tail}}", novel_id: null },
      }),
    );
    renderPage();
    await saveDraft();
    const face = await screen.findByTestId("refusal-face");
    expect(face.textContent).toBe(refusalHeadline("syntax"));
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: "# Umgestimmt\n{{tail}}", novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
  });
});

describe("the reset", () => {
  it("asks once, then deletes the novel override and re-asks the family", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
        params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } },
      }),
    );
    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    const editor = await screen.findByTestId("prompts-editor");
    fireEvent.click(within(editor).getByTestId("reset-button"));
    // The one-time confirmation stands first; no delete has run.
    expect(within(editor).getByTestId("reset-confirm").textContent).toContain(catalogText(de, "prompts.editor.resetConfirm"));
    expect(api.DELETE).not.toHaveBeenCalled();
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } }),
    })));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
    await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/prompts", expect.anything()));
  });

  it("the global tier's reset is the override delete", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
        params: { path: { key: "writing.continuation" }, query: {} },
      }),
    );
    renderPage();
    const editor = await readyEditor();
    expect(within(editor).getByTestId("reset-button").textContent).toContain(catalogText(de, "prompts.editor.deleteOverride"));
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: {} }),
    })));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("locks editing and navigation until reset lands the inherited baseline", async () => {
    const OVERRIDE = "# Globaler Override\n{{tail}}";
    const INHERITED = "# Global-Standard\n{{tail}}";
    details["writing.continuation"] = detail({
      override: { scope: "global", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    let resolveDelete: () => void = () => {};
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      return new Promise((resolve) => { resolveDelete = () => resolve(answer); });
    });

    renderPage();
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe(OVERRIDE);
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });

    // Every editing door and both navigation doors are locked while the
    // shared reset mutation is pending. Typing cannot race the deletion.
    expect(textarea.disabled).toBe(true);
    for (const button of within(editor).getByTestId("variables-legend").querySelectorAll("button")) {
      expect((button as HTMLButtonElement).disabled).toBe(true);
    }
    for (const id of ["save-button", "preview-button", "live-button", "reset-button", "scope-chip-global"]) {
      expect((within(editor).getByTestId(id) as HTMLButtonElement).disabled).toBe(true);
    }
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    expect(select.disabled).toBe(true);
    for (const card of screen.getAllByTestId("prompt-card")) {
      expect((card as HTMLButtonElement).disabled).toBe(true);
    }
    fireEvent.change(textarea, { target: { value: "während des Resets getippt" } });
    expect(textarea.value).toBe(OVERRIDE);
    fireEvent.click(screen.getAllByTestId("prompt-card")[1]!);
    fireEvent.change(select, { target: { value: "novel-1" } });
    expect(within(editor).getByTestId("editor-key").textContent).toBe("writing.continuation");

    details["writing.continuation"] = detail({ override: null, effective_content: INHERITED });
    summaries = baseSummaries();
    resolveDelete();
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).disabled).toBe(false);
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);
  });

  it("a route remount during the fresh detail read never mounts the deleted draft", async () => {
    const OVERRIDE = "# Globaler Override\n{{tail}}";
    const INHERITED = "# Global-Standard\n{{tail}}";
    details["writing.continuation"] = detail({
      override: { scope: "global", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    const fresh = deferred<ReturnType<typeof reply.get<"/api/prompts/{key}", 200>>>();
    const originalGet = api.GET.getMockImplementation()! as GetMock;
    let detailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (
        path === "/api/prompts/{key}" &&
        init?.params?.path?.key === "writing.continuation" &&
        init?.params?.query?.novel_id === undefined
      ) {
        detailReads += 1;
        if (detailReads > 1) return fresh.promise;
      }
      return originalGet(path, init);
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    api.DELETE.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      details["writing.continuation"] = detail({ override: null, effective_content: INHERITED });
      summaries = baseSummaries();
      return answer;
    });

    const router = renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(detailReads).toBe(2));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);

    // The successful DELETE reset the exact cache entry and its active
    // observer. A remount can only see loading/fresh data, never OVERRIDE.
    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", null])).toBeUndefined();
    expect(screen.queryByTestId("prompts-editor")).toBeNull();
    await act(async () => { router.history.push("/elsewhere"); });
    expect(screen.getByTestId("away")).toBeTruthy();
    await act(async () => { router.history.push("/settings/prompts"); });
    expect(screen.queryByTestId("draft-textarea")).toBeNull();
    const remountedSelect = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    expect(remountedSelect.disabled).toBe(true);
    for (const card of screen.getAllByTestId("prompt-card")) {
      expect((card as HTMLButtonElement).disabled).toBe(true);
    }

    fresh.resolve(reply.get("/api/prompts/{key}", 200, details["writing.continuation"]!));
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    // One reset read, not a mutation GET plus an invalidation refetch.
    expect(detailReads).toBe(2);
  });

  it("a route remount before DELETE resolves still follows the shared completion revision", async () => {
    const OVERRIDE = "# Globaler Override\n{{tail}}";
    const INHERITED = "# Global-Standard\n{{tail}}";
    details["writing.continuation"] = detail({
      override: { scope: "global", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    let resolveDelete: () => void = () => {};
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      return new Promise((resolve) => { resolveDelete = () => resolve(answer); });
    });
    const originalGet = api.GET.getMockImplementation()! as GetMock;
    let deleteCommitted = false;
    let freshDetailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (
        path === "/api/prompts/{key}" &&
        init?.params?.path?.key === "writing.continuation" &&
        init?.params?.query?.novel_id === undefined &&
        deleteCommitted
      ) {
        freshDetailReads += 1;
      }
      return originalGet(path, init);
    });

    const router = renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });

    // Leave before the DELETE answers. The new page sees the shared pending
    // lock, but its detail cache still holds the not-yet-deleted override.
    await act(async () => { router.history.push("/elsewhere"); });
    await act(async () => { router.history.push("/settings/prompts"); });
    const remountedEditor = await screen.findByTestId("prompts-editor");
    const remountedTextarea = within(remountedEditor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    expect(remountedTextarea.value).toBe(OVERRIDE);
    expect(remountedTextarea.disabled).toBe(true);

    // DELETE commits and the fresh detail answers immediately. The original
    // page's per-call callback is gone; only shared mutation state can revise
    // this remounted editor's identity.
    deleteCommitted = true;
    details["writing.continuation"] = detail({ override: null, effective_content: INHERITED });
    summaries = baseSummaries();
    resolveDelete();

    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    expect(remountedTextarea.isConnected).toBe(false);
    expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).disabled).toBe(false);
    expect(freshDetailReads).toBe(1);
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);

    // Save now carries the inherited baseline, never the deleted override.
    api.PUT.mockImplementation(strictReply(reply.put("/api/prompts/{key}", 200, details["writing.continuation"]), { params: { path: { key: "writing.continuation" } }, body: { content: INHERITED, novel_id: null } }));
    fireEvent.click(screen.getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      body: { content: INHERITED, novel_id: null },
    })));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a global reset refreshes cached inheriting novel details", async () => {
    const OVERRIDE = "# Globaler Override\n{{tail}}";
    const INHERITED = "# Global-Standard\n{{tail}}";
    details["writing.continuation"] = detail({
      override: { scope: "global", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    const originalGet = api.GET.getMockImplementation()! as GetMock;
    let globalDeleted = false;
    let novelDetailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.path?.key === "writing.continuation" && init?.params?.query?.novel_id === "novel-1") {
        novelDetailReads += 1;
        const row = globalDeleted
          ? details["writing.continuation"]!
          : detail({ override: null, effective_content: OVERRIDE });
        return reply.get("/api/prompts/{key}", 200, row);
      }
      return originalGet(path, init);
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    api.DELETE.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      globalDeleted = true;
      details["writing.continuation"] = detail({ override: null, effective_content: INHERITED });
      summaries = baseSummaries();
      return answer;
    });

    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(OVERRIDE));
    expect(queryClient.getQueryData<Record<string, unknown>>(["prompts", "detail", "writing.continuation", "novel-1"])?.effective_content).toBe(OVERRIDE);

    fireEvent.change(select, { target: { value: "" } });
    await waitFor(() => expect((screen.getByTestId("scope-chip-global") as HTMLButtonElement).getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(screen.getByTestId("reset-button"));
    fireEvent.click(screen.getByTestId("reset-go"));
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);

    // The inactive novel entry inherited the deleted global source. A global
    // reset must unset it now, not wait for a catalog-wide cache expiry.
    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", "novel-1"])).toBeUndefined();
    expect(novelDetailReads).toBe(1);

    fireEvent.change(select, { target: { value: "novel-1" } });
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    expect(novelDetailReads).toBe(2);

    api.PUT.mockImplementation(strictReply(reply.put("/api/prompts/{key}", 200, details["writing.continuation"]), { params: { path: { key: "writing.continuation" } }, body: { content: INHERITED, novel_id: "novel-1" } }));
    fireEvent.click(screen.getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledWith("/api/prompts/{key}", expect.objectContaining({
      body: { content: INHERITED, novel_id: "novel-1" },
    })));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a novel reset leaves a sibling novel detail cached", async () => {
    const sibling = detail({
      override: { scope: "novel", content: "# Geschwister-Roman\n{{tail}}" },
      effective_content: "# Geschwister-Roman\n{{tail}}",
    });
    queryClient.setQueryData(["prompts", "detail", "writing.continuation", "novel-2"], sibling);
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
        params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } },
      }),
    );

    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    await screen.findByTestId("prompts-editor");
    fireEvent.click(screen.getByTestId("reset-button"));
    fireEvent.click(screen.getByTestId("reset-go"));
    await waitFor(() => expect((screen.getByTestId("reset-button") as HTMLButtonElement).disabled).toBe(false));

    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", "novel-2"])).toBe(sibling);
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("a successful save retires an earlier reset refusal", async () => {
    const RESET_REFUSAL = "Reset wurde abgelehnt.";
    const SAVED = "# Gespeichert\n{{tail}}";
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/prompts/{key}", 422, { detail: { reason: "runtime", detail: RESET_REFUSAL } }), {
        params: { path: { key: "writing.continuation" }, query: {} },
      }),
    );

    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    const refusal = await screen.findByTestId("refusal-face");
    expect(refusal.textContent).toContain(refusalHeadline("runtime"));
    expect(refusal.textContent).not.toContain(RESET_REFUSAL);
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(422);

    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 200, detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED })), {
        params: { path: { key: "writing.continuation" } },
        body: { content: SAVED, novel_id: null },
      }),
    );
    const textarea = screen.getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(screen.getByTestId("save-button"));

    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(screen.queryByTestId("refusal-face")).toBeNull();
    expect(screen.queryByText(RESET_REFUSAL)).toBeNull();
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: SAVED, novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a finishing save cannot detach a newer pending reset", async () => {
    const SAVED = "# Gespeichert\n{{tail}}";
    const RESET_REFUSAL = "Der neuere Reset wurde abgelehnt.";
    const savedDetail = detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED });
    const strictPut = strictReply(reply.put("/api/prompts/{key}", 200, savedDetail), {
      params: { path: { key: "writing.continuation" } },
      body: { content: SAVED, novel_id: null },
    });
    let resolveSave: () => void = () => {};
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPut(path, init);
      return new Promise((resolve) => { resolveSave = () => resolve(answer); });
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 422, { detail: { reason: "runtime", detail: RESET_REFUSAL } }), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    let resolveDelete: () => void = () => {};
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      return new Promise((resolve) => { resolveDelete = () => resolve(answer); });
    });

    renderPage();
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(within(editor).getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" } }, body: { content: SAVED, novel_id: null } });

    // Reset stays available while Save is in flight. This newer mutation
    // must keep its observer when the older Save lands first.
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });

    resolveSave();
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(((await api.PUT.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);

    resolveDelete();
    const refusal = await screen.findByTestId("refusal-face");
    expect(refusal.textContent).toContain(refusalHeadline("runtime"));
    expect(refusal.textContent).not.toContain(RESET_REFUSAL);
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
  });

  it("a save started with a reset error still leaves a newer reset observed", async () => {
    const OLD_REFUSAL = "Der erste Reset wurde abgelehnt.";
    const NEW_REFUSAL = "Der zweite Reset wurde abgelehnt.";
    const SAVED = "# Gespeichert\n{{tail}}";
    api.DELETE.mockImplementationOnce(
      strictReply(reply.delete("/api/prompts/{key}", 422, { detail: { reason: "runtime", detail: OLD_REFUSAL } }), {
        params: { path: { key: "writing.continuation" }, query: {} },
      }),
    );

    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    expect((await screen.findByTestId("refusal-face")).textContent).toContain(refusalHeadline("runtime"));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(422);

    const savedDetail = detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED });
    const strictPut = strictReply(reply.put("/api/prompts/{key}", 200, savedDetail), {
      params: { path: { key: "writing.continuation" } },
      body: { content: SAVED, novel_id: null },
    });
    let resolveSave: () => void = () => {};
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPut(path, init);
      return new Promise((resolve) => { resolveSave = () => resolve(answer); });
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 422, { detail: { reason: "syntax", detail: NEW_REFUSAL } }), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    let resolveDelete: () => void = () => {};
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      return new Promise((resolve) => { resolveDelete = () => resolve(answer); });
    });
    const textarea = screen.getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(screen.getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" } }, body: { content: SAVED, novel_id: null } });

    // Save captured the old error state. A newer reset replaces it with a
    // pending mutation before Save lands; completion must read the latest
    // reset state rather than that captured `isError: true`.
    fireEvent.click(screen.getByTestId("reset-button"));
    fireEvent.click(screen.getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(2));
    expect(api.DELETE.mock.results[1]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(2, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });

    resolveSave();
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(((await api.PUT.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);

    resolveDelete();
    const refusal = await screen.findByTestId("refusal-face");
    expect(refusal.textContent).toContain(refusalHeadline("syntax"));
    expect(refusal.textContent).not.toContain(NEW_REFUSAL);
    expect(((await api.DELETE.mock.results[1]!.value) as { response: Response }).response.status).toBe(422);
  });

  it("a reset that fails before Save finishes keeps its refusal", async () => {
    const SAVED = "# Gespeichert\n{{tail}}";
    const RESET_REFUSAL = "Der neuere Reset ist vor dem Save fehlgeschlagen.";
    const savedDetail = detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED });
    const strictPut = strictReply(reply.put("/api/prompts/{key}", 200, savedDetail), {
      params: { path: { key: "writing.continuation" } },
      body: { content: SAVED, novel_id: null },
    });
    let resolveSave: () => void = () => {};
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPut(path, init);
      return new Promise((resolve) => { resolveSave = () => resolve(answer); });
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 422, { detail: { reason: "runtime", detail: RESET_REFUSAL } }), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    let resolveDelete: () => void = () => {};
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      return new Promise((resolve) => { resolveDelete = () => resolve(answer); });
    });

    renderPage();
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(within(editor).getByTestId("save-button"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" } }, body: { content: SAVED, novel_id: null } });

    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/prompts/{key}", { params: { path: { key: "writing.continuation" }, query: {} } });

    // The newer reset settles as an error before the older Save lands. Save
    // completion must not retire a reset operation that began after it.
    resolveDelete();
    expect((await screen.findByTestId("refusal-face")).textContent).toContain(refusalHeadline("runtime"));

    resolveSave();
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(screen.getByTestId("refusal-face").textContent).toContain(refusalHeadline("runtime"));
    expect(screen.getByTestId("refusal-face").textContent).not.toContain(RESET_REFUSAL);
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
    expect(((await api.PUT.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });

  it("MutationCache GC cannot roll the reset revision back into an unsaved draft", async () => {
    const OVERRIDE = "# Globaler Override\n{{tail}}";
    const INHERITED = "# Global-Standard\n{{tail}}";
    const UNSAVED = `${INHERITED} und ein ungesicherter Entwurf.`;
    details["writing.continuation"] = detail({
      override: { scope: "global", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    summaries = [summary({ override_global: true }), ...baseSummaries().slice(1)];
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: {} },
    });
    api.DELETE.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      details["writing.continuation"] = detail({ override: null, effective_content: INHERITED });
      summaries = baseSummaries();
      return answer;
    });

    const router = renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));
    await waitFor(() => expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(INHERITED));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);

    await act(async () => { router.history.push("/elsewhere"); });
    await act(async () => { router.history.push("/settings/prompts"); });
    const remountedEditor = await screen.findByTestId("prompts-editor");
    const textarea = within(remountedEditor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe(INHERITED);
    fireEvent.change(textarea, { target: { value: UNSAVED } });
    expect(textarea.value).toBe(UNSAVED);

    // The MutationCache entry may be collected once its page is gone. The
    // reset revision must live elsewhere, or this clear rolls the editor key
    // backward and discards the unsaved draft.
    await act(async () => {
      queryClient.getMutationCache().clear();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(UNSAVED);
    expect(screen.getByTestId("prompts-editor")).toBe(remountedEditor);
  });

  it("a failed fresh detail read keeps the stale detail out and still refreshes catalog marks", async () => {
    const OVERRIDE = "# Roman-Override\n{{tail}}";
    details["writing.continuation"] = detail({
      override: { scope: "novel", content: OVERRIDE },
      effective_content: OVERRIDE,
    });
    const originalGet = api.GET.getMockImplementation()! as GetMock;
    let detailReads = 0;
    let novelListReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.query?.novel_id === "novel-1") {
        detailReads += 1;
        if (detailReads > 1) {
          // A declared failure stands in for any non-2xx read failure: the reads throw on !response.ok, so the outage face is the same.
          return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail unavailable", type: "value_error" }] });
        }
      }
      if (path === "/api/prompts" && init?.params?.query?.novel_id === "novel-1") novelListReads += 1;
      return originalGet(path, init);
    });
    const strictDelete = strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
      params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-1" } },
    });
    api.DELETE.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictDelete(path, init);
      // The DELETE committed. Only the follow-up detail read is down.
      novelOverridePresent = false;
      details["writing.continuation"] = detail({ override: null, effective_content: BUNDLED });
      return answer;
    });

    renderPage();
    await readyEditor();
    const select = screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "novel-1" } });
    const editor = await screen.findByTestId("prompts-editor");
    fireEvent.click(within(editor).getByTestId("reset-button"));
    fireEvent.click(within(editor).getByTestId("reset-go"));

    expect(await screen.findByTestId("prompts-outage")).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status).toBe(204);
    await waitFor(() => expect(novelListReads).toBeGreaterThanOrEqual(2));
    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", "novel-1"])).toBeUndefined();
    const marks = queryClient.getQueryData<Record<string, unknown>[]>(["prompts", "list", "novel-1"]);
    expect(marks?.find((row) => row.key === "writing.continuation")?.override_novel).toBe(false);
  });
});

describe("the diff", () => {
  it("opens the saved tiers side by side, the none face without an override", async () => {
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("diff-button"));
    const panel = await screen.findByTestId("diff-panel");
    const bundled = await within(panel).findByTestId("diff-bundled");
    expect(bundled.textContent).toContain(BUNDLED);
    expect(await within(panel).findByText(catalogText(de, "prompts.editor.diff.none"))).toBeTruthy();
  });

  it("with an override in force the override pane stands beside the bundled", async () => {
    details = {
      "writing.continuation": detail({ override: { scope: "global", content: "# Override-Stand" } }),
      "chat.ask": detail(),
      "knowledge.extract-entities": detail(),
      "knowledge.check-consistency": detail(),
      "knowledge.entity-interview": detail(),
    };
    scriptReads();
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("diff-button"));
    const panel = await screen.findByTestId("diff-panel");
    expect(await within(panel).findByTestId("diff-override").then((node) => node.textContent)).toContain("# Override-Stand");
  });
});

describe("the live test", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  /** A 200 SSE answer carrying the given frames. */
  function sse(frames: readonly string[]): Response {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const frame of frames) controller.enqueue(encoder.encode(frame));
        controller.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  }

  const contextFrame = (provider = "fake"): string =>
    `data: ${JSON.stringify({ context: { key: "writing.continuation", source: "draft", provider, novel_id: null, facts: { novel: "Dead Signal", chapter: "Nevada Echoes" } } })}\n\n`;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  it("the warning precedes the call: it stands while idle, the wire starts on the click", async () => {
    fetchMock.mockResolvedValue(sse([contextFrame(), "data: {\"delta\": \"Antwort\"}\n\n", "event: done\ndata: {}\n\n"]));
    renderPage();
    const editor = await readyEditor();
    const warning = within(editor).getByTestId("live-warning");
    expect(warning.textContent).toBe(catalogText(de, "prompts.live.warning"));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(within(editor).getByTestId("live-button"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/prompts/writing.continuation/live-test");
    expect(init.method).toBe("POST");
    // The pristine editor tests the saved effective: no content rides.
    expect(init.body).toBe(JSON.stringify({ content: null, novel_id: null }));
    expect(await within(editor).findByTestId("live-answer")).toBeTruthy();
    expect(within(editor).getByTestId("live-done").textContent).toContain(catalogText(de, "prompts.live.done"));
  });

  it("the fake provider wears its honest mark; a named driver its kind", async () => {
    fetchMock.mockResolvedValue(sse([contextFrame(), "data: {\"delta\": \"A\"}\n\n", "event: done\ndata: {}\n\n"]));
    renderPage();
    let editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const context = await within(editor).findByTestId("live-context");
    expect(context.textContent).toContain(catalogText(de, "prompts.live.provider.fake"));
    expect(context.textContent).toContain(catalogText(de, "prompts.live.provider.fakeNote"));
    expect(context.textContent).not.toContain("Kein Provider konfiguriert");
    expect(context.textContent).toContain("Roman: Dead Signal");
    expect(context.textContent).toContain("Kapitel: Nevada Echoes");

    cleanup();
    queryClient.clear();
    fetchMock.mockResolvedValue(sse([contextFrame("openai-chat"), "event: done\ndata: {}\n\n"]));
    scriptReads();
    renderPage();
    editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const named = await within(editor).findByTestId("live-context");
    expect(named.textContent).toContain(catalogText(de, "prompts.live.provider.kind").replace("{kind}", "openai-chat"));
    expect(named.textContent).not.toContain(catalogText(de, "prompts.live.provider.fakeNote"));
  });

  it("the knowledge facts wear the catalog's labels, never the raw key", async () => {
    fetchMock.mockResolvedValue(sse([
      `data: ${JSON.stringify({
        context: {
          key: "knowledge.check-consistency",
          source: "effective",
          provider: "fake",
          novel_id: null,
          facts: { chars: "120", chapters: "2", entities: "3" },
        },
      })}\n\n`,
      "event: done\ndata: {}\n\n",
    ]));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const context = await within(editor).findByTestId("live-context");
    expect(context.textContent).toContain(`${catalogText(de, "prompts.live.facts.chars")}: 120`);
    expect(context.textContent).toContain(`${catalogText(de, "prompts.live.facts.chapters")}: 2`);
    expect(context.textContent).toContain(`${catalogText(de, "prompts.live.facts.entities")}: 3`);
    // The raw backend keys never reach the face when a label exists.
    expect(context.textContent).not.toContain("chapters: 2");
  });

  it("the deltas arrive live and land in the answer region", async () => {
    const encoder = new TextEncoder();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    fetchMock.mockResolvedValue(new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(contextFrame()));
        controller.enqueue(encoder.encode("data: {\"delta\": \"Erste Zeile.\"}\n\n"));
        void gate.then(() => {
          controller.enqueue(encoder.encode("data: {\"delta\": \" Zweite Zeile.\"}\n\n"));
          controller.enqueue(encoder.encode("event: done\ndata: {}\n\n"));
          controller.close();
        });
      },
    }), { status: 200, headers: { "Content-Type": "text/event-stream" } }));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const answer = await within(editor).findByTestId("live-answer");
    await waitFor(() => expect(answer.textContent).toContain("Erste Zeile."));
    expect(answer.textContent).not.toContain("Zweite Zeile");
    release();
    await waitFor(() => expect(answer.textContent).toContain("Erste Zeile. Zweite Zeile."));
    expect(within(editor).getByTestId("live-done")).toBeTruthy();
  });

  it.each([
    [
      "rate-limited",
      429,
      (body: string) => new Response(body, { status: 429, headers: { "Retry-After": "14" } }),
      JSON.stringify({ detail: { code: "rate-limited", detail: "backend says" } }),
      catalogText(de, "prompts.live.error.rateLimited"),
      catalogText(de, "prompts.live.cooldown").replace("{count}", "14"),
    ],
    [
      "key-unavailable",
      503,
      (body: string) => new Response(body, { status: 503 }),
      JSON.stringify({ detail: { code: "key-unavailable", detail: "backend says" } }),
      catalogText(de, "prompts.live.error.keyUnavailable"),
      null,
    ],
    [
      "no-context",
      409,
      (body: string) => new Response(body, { status: 409 }),
      JSON.stringify({ detail: { code: "no-context", detail: "backend says" } }),
      catalogText(de, "prompts.live.error.noContext"),
      null,
    ],
    [
      "provider",
      502,
      (body: string) => new Response(body, { status: 502 }),
      JSON.stringify({ detail: { code: "model-not-found", detail: "backend says" } }),
      catalogText(de, "prompts.live.error.provider"),
      null,
    ],
  ])("the %s pre-stream face localizes by code", async (_name, _status, respond, payload, copy, extra) => {
    fetchMock.mockResolvedValue(respond(payload));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const face = await within(editor).findByTestId("live-error");
    expect(face.textContent).toContain(copy);
    if (extra !== null) expect(face.textContent).toContain(extra);
    expect(face.textContent).not.toContain("backend says");
  });

  it("a mid-stream error frame ends the face, not the page", async () => {
    fetchMock.mockResolvedValue(sse([contextFrame(), "event: error\ndata: {\"code\": \"provider-error\"}\n\n"]));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const face = await within(editor).findByTestId("live-error");
    expect(face.textContent).toContain(catalogText(de, "prompts.live.error.generic").replace("{code}", "provider-error"));
  });

  it("a stream that closes without a terminal frame is the interrupted face", async () => {
    fetchMock.mockResolvedValue(sse([contextFrame(), "data: {\"delta\": \"halb\"}\n\n"]));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const face = await within(editor).findByTestId("live-error");
    expect(face.textContent).toContain(catalogText(de, "prompts.live.error.interrupted"));
  });

  it("a draft the gate refuses shows the refusal family in the live card, not the wire's sentence", async () => {
    // The 422 body is the gate's refusal wrapped in FastAPI's `detail` —
    // the same shape the save's answer carries.
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: { reason: "budget", detail: "the assembled context exceeds the budget" } }), { status: 422 }));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    const face = await within(editor).findByTestId("refusal-face");
    expect(face.textContent).toContain(catalogText(de, "prompts.live.error.draftRefused"));
    expect(face.textContent).toContain(catalogText(de, "prompts.refusal.headline").replace("{reason}", catalogText(de, "prompts.refusal.reason.budget")));
    expect(face.textContent).not.toContain("the assembled context exceeds the budget");
  });

  it("the cancel retires the running face back to the trigger", async () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderPage();
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("live-button"));
    expect(within(editor).getByTestId("live-cancel")).toBeTruthy();
    fireEvent.click(within(editor).getByTestId("live-cancel"));
    await waitFor(() => expect(within(editor).getByTestId("live-button")).toBeTruthy());
  });
});

describe("the honest gates and the shared chrome", () => {
  it("the outage face names the failure and the retry re-asks", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novelList);
      if (path === "/api/prompts") return reply.get("/api/prompts", 422, { detail: [{ loc: ["query", "novel_id"], msg: "down", type: "value_error" }] });
      return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "down", type: "value_error" }] });
    });
    renderPage();
    const outage = await screen.findByTestId("prompts-outage");
    expect(outage.textContent).toContain(catalogText(de, "prompts.loadFailed"));
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novelList);
      if (path === "/api/prompts") return reply.get("/api/prompts", 200, summaries);
      const key = init?.params?.path?.key ?? "";
      return reply.get("/api/prompts/{key}", 200, details[key] ?? detail());
    });
    fireEvent.click(screen.getByTestId("prompts-retry"));
    expect(await screen.findByTestId("prompts-editor")).toBeTruthy();
  });

  it("a failed detail read is the outage face, never a perpetual loading card; the retry re-asks it", async () => {
    // The list and the novels answer; only the editor's detail read fails.
    api.GET.mockImplementation(async (path: string, _init?: { params?: { path?: Record<string, string> } }) => {
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novelList);
      if (path === "/api/prompts") return reply.get("/api/prompts", 200, summaries);
      return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail down", type: "value_error" }] });
    });
    renderPage();
    const outage = await screen.findByTestId("prompts-outage");
    expect(outage.textContent).toContain(catalogText(de, "prompts.loadFailed"));
    // No loading card stands in the editor's place — the page is one outage.
    expect(screen.queryByTestId("prompts-editor")).toBeNull();
    // The retry re-asks the detail: the editor stands.
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novelList);
      if (path === "/api/prompts") return reply.get("/api/prompts", 200, summaries);
      const key = init?.params?.path?.key ?? "";
      return reply.get("/api/prompts/{key}", 200, details[key] ?? detail());
    });
    fireEvent.click(screen.getByTestId("prompts-retry"));
    expect(await screen.findByTestId("prompts-editor")).toBeTruthy();
  });

  it("a failed background detail refetch keeps the editor and its dirty draft", async () => {
    renderPage();
    const editor = await readyEditor();
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "# Ungespeicherter Entwurf\n{{tail}}" } });

    // Only a background refresh goes down: the reads the page already
    // answered keep their cached data, the next detail ask refuses.
    const reads = api.GET.getMockImplementation() as unknown as GetMock;
    let detailDown = false;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (detailDown && path === "/api/prompts/{key}") {
        return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail down", type: "value_error" }] });
      }
      return reads(path, init);
    });
    detailDown = true;
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["prompts", "detail", "writing.continuation", null] });
    });
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the page.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // The read did fail with its data retained — the bug's premise — and the
    // surface must not swap: the editor stands, the unsaved draft stays, and
    // no outage face claims the page is down.
    expect(queryClient.getQueryState(["prompts", "detail", "writing.continuation", null])?.status).toBe("error");
    expect(screen.queryByTestId("prompts-outage")).toBeNull();
    const standing = screen.getByTestId("prompts-editor");
    expect((within(standing).getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe("# Ungespeicherter Entwurf\n{{tail}}");
  });

  it("a failed post-save detail refetch keeps the saved baseline and the draft pristine", async () => {
    const SAVED = "# Gespeichert\n{{tail}}";
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 200, detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED })), {
        params: { path: { key: "writing.continuation" } },
        body: { content: SAVED, novel_id: null },
      }),
    );

    // Only the save's invalidated detail refetch goes down: the mount read
    // answered the pre-save detail, every later read refuses.
    const reads = api.GET.getMockImplementation() as unknown as GetMock;
    let detailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.path?.key === "writing.continuation" && init?.params?.query?.novel_id === undefined) {
        detailReads += 1;
        if (detailReads > 1) {
          return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail down", type: "value_error" }] });
        }
      }
      return reads(path, init);
    });

    renderPage();
    const editor = await readyEditor();
    expect(detailReads).toBe(1);
    // A sibling novel entry stands in the cache under the same prompt key; a
    // global save must leave it untouched, never stamp it with global detail.
    const SIBLING = detail({ override: { scope: "novel", content: "# Roman" }, effective_content: "# Roman" });
    queryClient.setQueryData(["prompts", "detail", "writing.continuation", "novel-1"], SIBLING);
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(within(editor).getByTestId("save-button"));
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    await waitFor(() => expect(detailReads).toBe(2));
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: SAVED, novel_id: null });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the page.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // The refetch did fail with its data retained — the bug's premise — but
    // the PUT's fresh detail is what the cache kept: the editor's baseline is
    // the saved override, not the pre-save detail it replaced.
    expect(queryClient.getQueryState(["prompts", "detail", "writing.continuation", null])?.status).toBe("error");
    expect(screen.queryByTestId("prompts-outage")).toBeNull();
    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", null])).toMatchObject({
      override: { scope: "global", content: SAVED },
      effective_content: SAVED,
    });
    expect(queryClient.getQueryData(["prompts", "detail", "writing.continuation", "novel-1"])).toEqual(SIBLING);
    const state = screen.getByTestId("editor-state");
    expect(state.textContent).toContain(catalogText(de, "prompts.editor.overrideActive.global"));
    expect(state.textContent).not.toContain(catalogText(de, "prompts.sovereign.body"));

    // The pristine consequence: the saved draft no longer differs from its
    // baseline, so the preview asks for the saved effective, not the draft.
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, { rendered: "Gespeicherter Text.", variables: [], diagnostics: { chars: 18, lines: 1, contract_ok: true } }), {
        params: { path: { key: "writing.continuation" }, query: {} },
        body: undefined,
      }),
    );
    fireEvent.click(screen.getByTestId("preview-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/prompts/{key}/preview", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: {} }),
      body: undefined,
    })));
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a failed post-save detail refetch in a series context writes the active 5-segment entry and keeps the draft pristine", async () => {
    const SAVED = "# Gespeichert im Serienband\n{{tail}}";
    const SAVED_DETAIL = detail({ override: { scope: "series", content: SAVED }, effective_content: SAVED });
    novelList = [novel({ id: "novel-3", title: "Serienband", series_id: "se1", inherit_series_voice: true })];
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 200, SAVED_DETAIL), {
        params: { path: { key: "writing.continuation" } },
        body: { content: SAVED, novel_id: "novel-3" },
      }),
    );

    // Only the save's invalidated series detail refetch goes down: the mount
    // read answered the pre-save series detail, every later series read refuses.
    const reads = api.GET.getMockImplementation() as unknown as GetMock;
    let seriesDetailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.path?.key === "writing.continuation" && init?.params?.query?.series_id === "se1") {
        seriesDetailReads += 1;
        if (seriesDetailReads > 1) {
          return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail down", type: "value_error" }] });
        }
      }
      return reads(path, init);
    });

    renderPage();
    await readyEditor();
    fireEvent.change(screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement, {
      target: { value: "novel-3" },
    });
    const editor = await screen.findByTestId("prompts-editor");
    await waitFor(() => expect(seriesDetailReads).toBe(1));
    const textarea = within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement;
    await waitFor(() => expect(textarea.value).toBe("SERIES-DETAIL"));
    fireEvent.change(textarea, { target: { value: SAVED } });
    fireEvent.click(within(editor).getByTestId("save-button"));
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ content: SAVED, novel_id: "novel-3" });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await waitFor(() => expect(seriesDetailReads).toBe(2));
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the page.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // The active series entry — the 5-segment key the observer reads — kept
    // the PUT's fresh detail.
    const activeKey = ["prompts", "detail", "writing.continuation", "novel-3", "se1"] as const;
    expect(queryClient.getQueryState(activeKey)?.status).toBe("error");
    expect(queryClient.getQueryData(activeKey)).toMatchObject({
      override: { scope: "series", content: SAVED },
      effective_content: SAVED,
    });
    expect(screen.queryByTestId("prompts-outage")).toBeNull();
    const state = screen.getByTestId("editor-state");
    expect(state.textContent).toContain(catalogText(de, "prompts.editor.overrideActive.series"));

    // The pristine consequence: the saved draft no longer differs from its
    // baseline, so the preview asks for the saved effective, not the draft.
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, { rendered: "Gespeicherter Text.", variables: [], diagnostics: { chars: 18, lines: 1, contract_ok: true } }), {
        params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-3", series_id: "se1" } },
        body: undefined,
      }),
    );
    fireEvent.click(screen.getByTestId("preview-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/prompts/{key}/preview", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: { novel_id: "novel-3", series_id: "se1" } }),
      body: undefined,
    })));
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("the loading face stands while the reads ask", async () => {
    api.GET.mockImplementation(() => new Promise(() => {}));
    renderPage();
    expect(await screen.findByText(catalogText(de, "prompts.loading"))).toBeTruthy();
  });

  it("the hub chrome carries the four routes, the active face on Prompts", async () => {
    renderPage();
    await readyEditor();
    const nav = screen.getByRole("navigation", { name: catalogText(de, "shell.hub.label") });
    const links = Array.from(nav.querySelectorAll("a"));
    expect(links.map((link) => link.textContent)).toEqual([
      catalogText(de, "shell.hub.general"),
      catalogText(de, "shell.hub.aiRules"),
      catalogText(de, "shell.hub.prompts"),
      catalogText(de, "shell.hub.usage"),
    ]);
    expect(links[2]?.getAttribute("aria-current")).toBe("page");
  });

  it("the Ablehnungsgründe expander carries the drafted families", async () => {
    renderPage();
    const editor = await readyEditor();
    const expander = within(editor).getByTestId("refusal-reasons");
    expect(expander.textContent).toContain(catalogText(de, "prompts.reasons.syntax.title"));
    expect(expander.textContent).toContain(catalogText(de, "prompts.reasons.variable.title"));
    expect(expander.textContent).toContain(catalogText(de, "prompts.reasons.cycle.title"));
    expect(expander.textContent).toContain(catalogText(de, "prompts.reasons.marker.title"));
  });
});

describe("the reset revision observer", () => {
  it("stands as a real query, so the page and its family sweep log no missing-queryFn error", async () => {
    // Only the known missing-queryFn message is swallowed. Any other
    // console.error still reaches the original sink and fails the test below.
    const missingQueryFn: unknown[][] = [];
    const unexpected: unknown[][] = [];
    const originalError = console.error.bind(console);
    const error = vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
      if (args.map(String).join(" ").includes("No queryFn")) {
        missingQueryFn.push(args);
        return;
      }
      unexpected.push(args);
      originalError(...args);
    });
    const SAVED = "# Gespeichert\n{{tail}}";
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/prompts/{key}", 204, undefined), {
        params: { path: { key: "writing.continuation" }, query: {} },
      }),
    );
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/prompts/{key}", 200, detail({ override: { scope: "global", content: SAVED }, effective_content: SAVED })), {
        params: { path: { key: "writing.continuation" } },
        body: { content: SAVED, novel_id: null },
      }),
    );

    try {
      renderPage();
      const editor = await readyEditor();
      const revisionKey = ["prompts", "reset-revision", "writing.continuation", null] as const;
      expect(queryClient.getQueryData<number>(revisionKey)).toBe(0);

      fireEvent.click(within(editor).getByTestId("reset-button"));
      fireEvent.click(within(editor).getByTestId("reset-go"));
      await waitFor(() => expect(queryClient.getQueryData<number>(revisionKey)).toBe(1));

      // Save sweeps the whole `["prompts"]` family, the revision entry included.
      const remounted = await screen.findByTestId("prompts-editor");
      const textarea = within(remounted).getByTestId("draft-textarea") as HTMLTextAreaElement;
      fireEvent.change(textarea, { target: { value: SAVED } });
      fireEvent.click(screen.getByTestId("save-button"));
      await screen.findByTestId("saved-face");

      // The sweep reaches the entry (it is marked invalidated) but never rolls
      // its value back: the revision is the editor identity, not a default.
      await waitFor(() => expect(queryClient.getQueryState(revisionKey)?.isInvalidated).toBe(true));
      expect(queryClient.getQueryData<number>(revisionKey)).toBe(1);

      // If the entry is ever fetched explicitly, the declared function
      // supplies the cached counter instead of a cache default. In the normal
      // path `enabled: false` keeps it dormant. The state is pinned again right
      // before the fetch, so a reorder cannot degrade it to a cache read.
      expect(queryClient.getQueryState(revisionKey)?.isInvalidated).toBe(true);
      await expect(queryClient.fetchQuery<number>({ queryKey: revisionKey })).resolves.toBe(1);
      expect(queryClient.getQueryData<number>(revisionKey)).toBe(1);
      expect(missingQueryFn).toEqual([]);
      expect(unexpected).toEqual([]);
    } finally {
      error.mockRestore();
    }
  });
});

describe("Task 9 — D2 heading conformance and the scope row wrap", () => {
  it("the prompts heading is the one visible h1 on the shared size (D2)", async () => {
    renderPage();
    const h1 = await screen.findByRole("heading", { level: 1, name: catalogText(de, "prompts.title") });
    expect(h1.className).toContain("text-3xl");
    expect(h1.className).toContain("font-semibold");
    expect(h1.className).not.toContain("text-hero");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("the refusal-grounds disclosure carries a 24px hit area (D3)", async () => {
    renderPage();
    const summary = await screen.findByText(catalogText(de, "prompts.reasons.title"));
    expect(summary.className).toContain("min-h-6");
  });

  it("the scope row wraps instead of widening the page (overflow)", async () => {
    renderPage();
    const scope = await screen.findByTestId("scope-select");
    expect(scope.className).toContain("flex-wrap");
  });
});

describe("the revision history", () => {
  /** The two revisions the fixture scripts, newest first. */
  function historyRows(): PromptRevisionSummary[] {
    return [
      {
        id: "rev-2",
        prompt_key: "writing.continuation",
        novel_id: null,
        series_id: null,
        content_hash: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        source: "save",
        restored_from: null,
        created_at: "2026-11-14T09:41:00Z",
        is_active: true,
      },
      {
        id: "rev-1",
        prompt_key: "writing.continuation",
        novel_id: null,
        series_id: null,
        content_hash: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        source: "restore",
        restored_from: "rev-0",
        created_at: "2026-11-10T16:22:00Z",
        is_active: false,
      },
    ];
  }

  const TEXTS: Record<string, string> = {
    "rev-1": "Alter Text: {{tail}}",
    "rev-2": "Neuer Text: {{tail}}",
  };

  async function openHistory(): Promise<HTMLElement> {
    const editor = await readyEditor();
    fireEvent.click(within(editor).getByTestId("history-toggle"));
    return within(editor).getByTestId("history-panel");
  }

  it("lists the revisions with provenance, short hash and the active marker", async () => {
    revisionRows = historyRows();
    renderPage();
    const panel = await openHistory();
    const entries = await within(panel).findAllByTestId("history-entry");
    expect(entries).toHaveLength(2);
    const newest = entries[0]!;
    expect(newest.textContent).toContain(
      formatDate("2026-11-14T09:41:00Z", { dateStyle: "medium", timeStyle: "short" }),
    );
    expect(newest.textContent).toContain(catalogText(de, "prompts.history.source.save"));
    expect(newest.textContent).toContain(catalogText(de, "prompts.history.active"));
    expect(newest.textContent).toContain("#bbbbbbbb");
    const older = entries[1]!;
    expect(older.textContent).toContain(catalogText(de, "prompts.history.source.restore"));
    expect(older.textContent).not.toContain(catalogText(de, "prompts.history.active"));
    expect(within(older).getByTestId("history-restore-button")).toBeTruthy();
    expect(within(older).getByTestId("history-compare-button")).toBeTruthy();
    void TEXTS;
  });

  it("shows the honest empty state for a scope that was never saved", async () => {
    revisionRows = [];
    renderPage();
    const panel = await openHistory();
    const empty = await within(panel).findByTestId("history-empty");
    expect(empty.textContent).toBe(catalogText(de, "prompts.history.empty"));
  });

  it("compares the two selected revisions side by side in selection order", async () => {
    revisionRows = historyRows();
    renderPage();
    const panel = await openHistory();
    const entries = await within(panel).findAllByTestId("history-entry");
    // Select the older revision first, then the newer: the panes answer
    // in the order the reader asked.
    fireEvent.click(within(entries[1]!).getByTestId("history-compare-button"));
    fireEvent.click(within(entries[0]!).getByTestId("history-compare-button"));
    const comparePanel = await screen.findByTestId("revision-compare-panel");
    const firstPane = await within(comparePanel).findByTestId("revision-compare-first");
    expect(firstPane.textContent).toContain(TEXTS["rev-1"]);
    const secondPane = within(comparePanel).getByTestId("revision-compare-second");
    expect(secondPane.textContent).toContain(TEXTS["rev-2"]);
  });

  it("restores through the confirmation and lands the older text in the draft", async () => {
    revisionRows = historyRows();
    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/prompts/{key}/revisions/{revision_id}/restore",
          200,
          detail({
            override: { scope: "global", content: TEXTS["rev-1"]! },
            effective_content: TEXTS["rev-1"]!,
          }),
        ),
        {
          params: { path: { key: "writing.continuation", revision_id: "rev-1" } },
          body: undefined,
        },
      ),
    );
    renderPage();
    const panel = await openHistory();
    const entries = await within(panel).findAllByTestId("history-entry");
    fireEvent.click(within(entries[1]!).getByTestId("history-restore-button"));
    const dialog = await screen.findByTestId("history-restore-confirm");
    expect(dialog.textContent).toContain(catalogText(de, "prompts.history.restore.title"));
    fireEvent.click(within(dialog).getByTestId("history-restore-go"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/prompts/{key}/revisions/{revision_id}/restore",
        expect.objectContaining({
          params: expect.objectContaining({
            path: { key: "writing.continuation", revision_id: "rev-1" },
          }),
        }),
      ),
    );
    const textarea = await screen.findByTestId("draft-textarea");
    await waitFor(() => expect((textarea as HTMLTextAreaElement).value).toBe(TEXTS["rev-1"]));
  });

  function restoredDetail(content: string) {
    return detail({ override: { scope: "global", content }, effective_content: content });
  }

  function disabled(testid: string): boolean {
    const element = screen.getByTestId(testid) as HTMLButtonElement | HTMLTextAreaElement;
    return element.disabled;
  }

  async function confirmRestore(panel: HTMLElement, index: number) {
    const entries = await within(panel).findAllByTestId("history-entry");
    fireEvent.click(within(entries[index]!).getByTestId("history-restore-button"));
    fireEvent.click(
      within(await screen.findByTestId("history-restore-confirm")).getByTestId("history-restore-go"),
    );
  }

  it("locks the editor until the restore lands, then frees it with the restored text", async () => {
    // A restore in flight must not race the draft — no typing, no second
    // write — or its success would replace edits made after the click.
    revisionRows = historyRows();
    const strictRestore = strictReply(reply.post("/api/prompts/{key}/revisions/{revision_id}/restore", 200, restoredDetail(TEXTS["rev-1"]!)), {
      params: { path: { key: "writing.continuation", revision_id: "rev-1" } },
      body: undefined,
    });
    let resolveRestore: () => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const answer = strictRestore(path, init);
      return new Promise((resolve) => { resolveRestore = () => resolve(answer); });
    });
    renderPage();
    const panel = await openHistory();
    await confirmRestore(panel, 1);
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenNthCalledWith(1, "/api/prompts/{key}/revisions/{revision_id}/restore", { params: { path: { key: "writing.continuation", revision_id: "rev-1" } } });
    expect(disabled("draft-textarea")).toBe(true);
    expect(disabled("save-button")).toBe(true);
    expect(disabled("reset-button")).toBe(true);
    await act(async () => {
      resolveRestore();
    });
    await waitFor(() => expect(disabled("draft-textarea")).toBe(false));
    expect((screen.getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe(TEXTS["rev-1"]);
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });

  it("a failed post-restore detail refetch in a series context writes the active 5-segment entry and keeps the draft pristine", async () => {
    const RESTORED = "Alter Serientext: {{tail}}";
    const RESTORED_DETAIL = detail({ override: { scope: "series", content: RESTORED }, effective_content: RESTORED });
    novelList = [novel({ id: "novel-3", title: "Serienband", series_id: "se1", inherit_series_voice: true })];
    revisionRows = historyRows().map((row) => ({ ...row, novel_id: "novel-3" }));
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/revisions/{revision_id}/restore", 200, RESTORED_DETAIL), {
        params: { path: { key: "writing.continuation", revision_id: "rev-1" } },
        body: undefined,
      }),
    );

    // Only the restore's invalidated series detail refetch goes down.
    const reads = api.GET.getMockImplementation() as unknown as GetMock;
    let seriesDetailReads = 0;
    api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string>; query?: Record<string, unknown> } }) => {
      if (path === "/api/prompts/{key}" && init?.params?.path?.key === "writing.continuation" && init?.params?.query?.series_id === "se1") {
        seriesDetailReads += 1;
        if (seriesDetailReads > 1) {
          return reply.get("/api/prompts/{key}", 422, { detail: [{ loc: ["path", "key"], msg: "detail down", type: "value_error" }] });
        }
      }
      return reads(path, init);
    });

    renderPage();
    await readyEditor();
    fireEvent.change(screen.getByTestId("scope-select").querySelector("select") as HTMLSelectElement, {
      target: { value: "novel-3" },
    });
    const editor = await screen.findByTestId("prompts-editor");
    await waitFor(() => expect(seriesDetailReads).toBe(1));
    await waitFor(() => expect((within(editor).getByTestId("draft-textarea") as HTMLTextAreaElement).value).toBe("SERIES-DETAIL"));

    fireEvent.click(within(editor).getByTestId("history-toggle"));
    const panel = await within(editor).findByTestId("history-panel");
    await confirmRestore(panel, 1);
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    await waitFor(() => expect(seriesDetailReads).toBe(2));
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    const activeKey = ["prompts", "detail", "writing.continuation", "novel-3", "se1"] as const;
    expect(queryClient.getQueryState(activeKey)?.status).toBe("error");
    expect(queryClient.getQueryData(activeKey)).toMatchObject({
      override: { scope: "series", content: RESTORED },
      effective_content: RESTORED,
    });

    // The draft landed on the restored baseline: preview rides its absence.
    api.POST.mockImplementation(
      strictReply(reply.post("/api/prompts/{key}/preview", 200, { rendered: "Serientext.", variables: [], diagnostics: { chars: 10, lines: 1, contract_ok: true } }), {
        params: { path: { key: "writing.continuation" }, query: { novel_id: "novel-3", series_id: "se1" } },
        body: undefined,
      }),
    );
    fireEvent.click(screen.getByTestId("preview-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/prompts/{key}/preview", expect.objectContaining({
      params: expect.objectContaining({ path: { key: "writing.continuation" }, query: { novel_id: "novel-3", series_id: "se1" } }),
      body: undefined,
    })));
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("names unsaved draft edits in the confirmation, and stays quiet without them", async () => {
    revisionRows = historyRows();
    renderPage();
    const panel = await openHistory();
    const textarea = screen.getByTestId("draft-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "# Ungespeichert\n{{tail}}" } });

    const entries = await within(panel).findAllByTestId("history-entry");
    fireEvent.click(within(entries[1]!).getByTestId("history-restore-button"));
    let dialog = await screen.findByTestId("history-restore-confirm");
    expect(within(dialog).getByTestId("history-restore-unsaved").textContent).toBe(
      catalogText(de, "prompts.history.restore.unsaved"),
    );
    fireEvent.click(within(dialog).getByTestId("history-restore-cancel"));

    // The draft back at its baseline: the confirmation carries no warning.
    fireEvent.change(textarea, { target: { value: BUNDLED } });
    fireEvent.click(within(entries[1]!).getByTestId("history-restore-button"));
    dialog = await screen.findByTestId("history-restore-confirm");
    expect(within(dialog).queryByTestId("history-restore-unsaved")).toBeNull();
  });

  it("keeps only the latest write's refusal: a landed restore clears a failed save's face", async () => {
    revisionRows = historyRows();
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/prompts/{key}", 422, {
          detail: { reason: "syntax", detail: "unexpected 'endif' at line 3" },
        }),
        {
          params: { path: { key: "writing.continuation" } },
          body: { content: "{% if entities %}", novel_id: null },
        },
      ),
    );
    renderPage();
    const editor = await readyEditor();
    fireEvent.change(within(editor).getByTestId("draft-textarea"), {
      target: { value: "{% if entities %}" },
    });
    fireEvent.click(within(editor).getByTestId("save-button"));
    expect(await screen.findByTestId("refusal-face")).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);

    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/prompts/{key}/revisions/{revision_id}/restore",
          200,
          restoredDetail(TEXTS["rev-1"]!),
        ),
        {
          params: { path: { key: "writing.continuation", revision_id: "rev-1" } },
          body: undefined,
        },
      ),
    );
    const panel = await openHistory();
    await confirmRestore(panel, 1);
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("refusal-face")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("keeps only the latest write's refusal: a landed save clears a failed restore's face", async () => {
    revisionRows = historyRows();
    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/prompts/{key}/revisions/{revision_id}/restore",
          422,
          { detail: { reason: "undefined-variable", detail: "nope", name: "nope" } },
        ),
        {
          params: { path: { key: "writing.continuation", revision_id: "rev-1" } },
          body: undefined,
        },
      ),
    );
    renderPage();
    const panel = await openHistory();
    await confirmRestore(panel, 1);
    expect(await screen.findByTestId("refusal-face")).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);

    api.PUT.mockImplementation(
      strictReply(
        reply.put(
          "/api/prompts/{key}",
          200,
          detail({ override: { scope: "global", content: "# Neu\n{{tail}}" } }),
        ),
        {
          params: { path: { key: "writing.continuation" } },
          body: { content: "# Neu\n{{tail}}", novel_id: null },
        },
      ),
    );
    fireEvent.change(screen.getByTestId("draft-textarea"), { target: { value: "# Neu\n{{tail}}" } });
    fireEvent.click(screen.getByTestId("save-button"));
    expect(await screen.findByTestId("saved-face")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("refusal-face")).toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("counts the revisions in the locale's plural form", async () => {
    revisionRows = historyRows().slice(0, 1);
    renderPage();
    const panel = await openHistory();
    await within(panel).findAllByTestId("history-entry");
    expect(panel.textContent).toContain("1 Eintrag");
    expect(panel.textContent).not.toContain("Einträge");
  });
});
