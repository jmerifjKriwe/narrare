// @vitest-environment jsdom
/**
 * The AI-Regeln surface (W8 Task 9) — the settings capability's second
 * page, driven over a bare router with the API client mocked at its module
 * boundary; the queries and the query client are real.
 *
 * The pins hold the honest-state rules (the wave's binding contract): the
 * key-once create moment (no response carries the full key; the surface
 * shows the typed key exactly once from local state, the mask after), the refusal families on
 * their exact codes (the delete guard's 409, the discovery's 409/502, the
 * key store's 503), `settings.test` never a dropdown, the resolved number
 * shown as is (uncapped when no ceiling is stored, the cap noted when one
 * bounds it), the fake driver's honest mark instead of the draft's invented
 * „0 Tok. (Offline)“, and the hub chrome that carries the area's four
 * routes with the active face on the route the page stands on.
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

import type { components } from "@shell/lib/api/schema";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr } from "@shell/lib/test/catalogs";

import { AiRulesPage } from "./AiRulesPage";

const api = apiMock();

type ProviderRow = components["schemas"]["ProviderRead"];
type PresetRow = components["schemas"]["PresetRead"];
type ModelRow = components["schemas"]["ModelRead"];
type TaskRow = components["schemas"]["TaskEffectiveRead"];
type AssignmentRow = components["schemas"]["AssignmentRead"];
type NovelRow = components["schemas"]["NovelRead"];
type CatalogRow = components["schemas"]["CatalogEntryRead"];
type EmbeddingProfileRow = components["schemas"]["EmbeddingProfileRead"];
type EmbeddingStateRow = components["schemas"]["EmbeddingStateRead"];

configure({ asyncUtilTimeout: 15_000 });
// The page mounts six reads and five sections — the jsdom render costs more
// than the lighter settings page's budget; the suite says so explicitly.
vi.setConfig({ testTimeout: 25_000 });

/** The mock instance's rows — the five reads' baselines, overwritten per
 *  case. The shapes mirror the wire (the generated schema's reads). */
let providers: ProviderRow[];
let presets: PresetRow[];
let models: ModelRow[];
let tasks: TaskRow[];
let assignments: AssignmentRow[];
let novels: NovelRow[];
let driverKind: "fake" | "configured" | "unconfigured" | "disabled" | { fail: true };
let embeddingCatalog: CatalogRow[];
let embeddingProfiles: EmbeddingProfileRow[];
let embeddingState: EmbeddingStateRow;

function provider(overrides: Partial<ProviderRow> = {}): ProviderRow {
  return {
    id: "prov-1",
    name: "Cloud",
    kind: "openai-chat",
    base_url: "https://llm.example.com/v1",
    models_url: null,
    vendor: "openai",
    api_key_mask: "sk-…9xQz",
    ...overrides,
  };
}

function preset(overrides: Partial<PresetRow> = {}): PresetRow {
  return {
    id: "openai",
    label: "OpenAI",
    kind: "openai-chat",
    base_url: "https://api.openai.com/v1",
    models_url: null,
    vendor: "openai",
    model: "gpt-5.4",
    note_key: null,
    models: ["gpt-5.4", "gpt-5.4-mini"],
    snapshot_date: "2026-11-01",
    ...overrides,
  };
}

function model(overrides: Partial<ModelRow> = {}): ModelRow {
  return {
    id: "m-1",
    name: "Cloud-Schreiber",
    provider_id: "prov-1",
    provider_name: "Cloud",
    model: "gpt-5.4",
    is_default: true,
    context_window: 200_000,
    max_output_tokens: 8_192,
    catalog_max_output_tokens: null,
    temperature: 0.7,
    request_timeout: 60,
    in_catalog: true,
    last_error_code: null,
    last_error_at: null,
    created_at: "2026-11-20T10:00:00Z",
    updated_at: "2026-11-20T10:00:00Z",
    ...overrides,
  };
}

function task(overrides: Partial<TaskRow> = {}): TaskRow {
  return {
    task_key: "writing.continuation",
    profile_id: null,
    profile_name: null,
    kind: "fake",
    assignable: true,
    output_profile: "balanced",
    resolved_output_tokens: 4_096,
    ...overrides,
  };
}

function freshTasks(): TaskRow[] {
  return [
    task(),
    task({ task_key: "writing.rewrite" }),
    task({ task_key: "chat.ask" }),
    task({ task_key: "knowledge.extract-entities" }),
    task({ task_key: "knowledge.check-consistency" }),
    task({
      task_key: "settings.test",
      profile_id: null,
      profile_name: null,
      kind: "audit",
      assignable: false,
      output_profile: null,
      resolved_output_tokens: null,
    }),
  ];
}

function novel(overrides: Partial<NovelRow> = {}): NovelRow {
  return {
    id: "n-1",
    title: "Das Signal im Permafrost",
    author: null,
    blurb: null,
    genre: null,
    language: null,
    last_exported_at: null,
    inherit_series_voice: true,
    target_words: 65_000,
    status: "draft",
    archived_at: null,
    chapter_count: 0,
    word_count: 0,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-20T10:00:00Z",
    ...overrides,
  };
}

/** The five reads' router: every path the page's hooks ask, answered from
 *  the baselines above — the Einbettung section's own three reads included
 *  (the section owns them; the page's conjunction stays untouched). */
function scriptReads() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
    if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
    if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, models);
    if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
    if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
    if (path === "/api/settings/driver") {
      if (typeof driverKind === "object") {
        return reply.get("/api/settings/driver", 503, {
          detail: { code: "key-unavailable", detail: "the stored key cannot be produced" },
        });
      }
      return reply.get("/api/settings/driver", 200, { kind: driverKind, fakeAllowed: driverKind !== "unconfigured" });
    }
    if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
    if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
    if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
    if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
    throw new Error(`unexpected GET: ${path}`);
  });
}

const puts = () => api.PUT.mock.calls as unknown as Array<[string, { body: Record<string, unknown> }]>;
const posts = () => api.POST.mock.calls as unknown as Array<[string, { body?: Record<string, unknown> }]>;
const patches = () => api.PATCH.mock.calls as unknown as Array<[string, { body?: Record<string, unknown> }]>;

const testRoot = createRootRoute({ component: () => <Outlet /> });
const aiRulesRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/settings/ai-regeln",
  component: AiRulesPage,
});
const novelRoute = createRoute({
  getParentRoute: () => testRoot,
  path: "/novels/$novelId",
  component: () => <p>workspace placeholder</p>,
});

function renderPage(path = "/settings/ai-regeln") {
  const router = createRouter({
    routeTree: testRoot.addChildren([aiRulesRoute, novelRoute]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

function modelSelect(row: HTMLElement): HTMLSelectElement {
  return row.querySelector('select[aria-labelledby^="ai-rules-task-model-"]') as HTMLSelectElement;
}

function profileSelect(row: HTMLElement): HTMLSelectElement {
  return row.querySelector('select[aria-labelledby^="ai-rules-task-profile-"]') as HTMLSelectElement;
}

function taskRow(taskKey: string): HTMLElement {
  const row = screen.getAllByTestId("task-row").find((entry) => entry.getAttribute("data-task-key") === taskKey);
  if (row === undefined) throw new Error(`no task row for ${taskKey}`);
  return row;
}

/** The register form's own box: its Modell-ID label shares its text with
 *  the Einbettung endpoint form's, and its title with the toggle button —
 *  the lookups scope to the form through its own subtitle. */
function registerForm(): HTMLElement {
  const form = screen.getByText(catalogText(de, "settings.ai.models.registerSub")).closest("form");
  if (form === null) throw new Error("the register form is not open");
  return form;
}

/** The confirm step every destructive card now asks: the remove click opens
 *  the alertdialog, and the write rides only its confirm answer. */
function confirmDelete() {
  fireEvent.click(
    within(screen.getByRole("alertdialog")).getByRole("button", { name: catalogText(de, "settings.ai.deleteConfirm") }),
  );
}

beforeEach(() => {
  // Reset, not clear: a refusal case's scripted implementation must never
  // leak into the next one.
  api.GET.mockReset();
  api.POST.mockReset();
  api.PATCH.mockReset();
  api.PUT.mockReset();
  api.DELETE.mockReset();
  providers = [];
  presets = [preset(), preset({ id: "zai-coding-plan", label: "Z.ai Coding Plan", vendor: "zai-coding-plan", model: "glm-5.3", note_key: "settings.providers.note.zaiCodingPlan", models: [] })];
  models = [];
  tasks = freshTasks();
  assignments = [];
  novels = [];
  driverKind = "fake";
  embeddingCatalog = [];
  embeddingProfiles = [];
  embeddingState = { source: "none", profile_id: null, profile_name: null, generation: null, stale_documents: 0, total_documents: 0, job: null };
  scriptReads();
  localStorage.clear();
  queryClient.clear();
  // The German visitor: the browser speaks de-DE, the surface speaks German.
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
});

describe("the hub chrome — the four routes of the settings area", () => {
  it("adds no second main landmark — the shell owns the one (#1019)", async () => {
    renderPage();
    const page = await screen.findByTestId("ai-rules-page");
    expect(page.tagName).toBe("DIV");
    expect(screen.queryAllByRole("main")).toHaveLength(0);
  });

  it("carries Allgemein, KI-Regeln, Prompts and Usage, the active face on the route the page stands on", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const nav = screen.getByRole("navigation", { name: catalogText(de, "shell.hub.label") });
    const links = Array.from(nav.querySelectorAll("a"));
    expect(links.map((link) => link.textContent)).toEqual([
      catalogText(de, "shell.hub.general"),
      catalogText(de, "shell.hub.aiRules"),
      catalogText(de, "shell.hub.prompts"),
      catalogText(de, "shell.hub.usage"),
    ]);
    expect(links[1]?.getAttribute("aria-current")).toBe("page");
    expect(links[0]?.getAttribute("aria-current")).toBeNull();
    expect(links[2]?.getAttribute("aria-current")).toBeNull();
  });

  it("stands on the Allgemein page too, its active face there", async () => {
    // The hub is the shared chrome; its Allgemein face is pinned in
    // SettingsPage.test — here only the geometry's other half.
    renderPage();
    await screen.findAllByTestId("task-row");
    const nav = screen.getByRole("navigation", { name: catalogText(de, "shell.hub.label") });
    expect(nav.textContent).toContain(catalogText(de, "shell.hub.general"));
  });
});

describe("the honest gates — loading, outage, retry", () => {
  it("the loading line stands while the five reads ask", async () => {
    api.GET.mockImplementation(async () => new Promise<ReturnType<typeof reply.get<"/api/settings/models", 200>>>(() => {}));
    renderPage();
    expect(await screen.findByText(catalogText(de, "settings.loading"))).toBeTruthy();
    // The chrome and hero stand; the sections do not — no rows answer
    // before the reads did.
    expect(screen.queryByTestId("task-row")).toBeNull();
    expect(screen.queryByTestId("provider-card")).toBeNull();
  });

  it("a failed read names the outage and the retry re-asks", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 500, undefined);
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, []);
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, []);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, []);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    renderPage();
    expect(await screen.findByText(catalogText(de, "settings.loadFailed"))).toBeTruthy();
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, []);
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, []);
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, []);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, []);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.retry") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.heading"))).toBeTruthy();
  });

  it("a failed background refetch keeps the sections and the typed create answer — no outage face", async () => {
    let fail = false;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/models") {
        if (fail) return reply.get("/api/settings/models", 500, undefined);
        return reply.get("/api/settings/models", 200, models);
      }
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: typeof driverKind === "object" ? "fake" : driverKind, fakeAllowed: true });
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    // The writer's unsaved create answer — the local state an outage used
    // to eat along with the whole standing page.
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Neu" } });

    // A background refresh of the models read fails while its rows are
    // retained: the sections stay, the typed answer with them.
    fail = true;
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings-models"] });
    });
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the DOM.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect((screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`) as HTMLInputElement).value).toBe("Neu");
    expect(screen.getAllByTestId("task-row").length).toBeGreaterThan(0);
    expect(screen.queryByText(catalogText(de, "settings.loadFailed"))).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("the pointer door — the Buch-Einstellungen's own deep link", () => {
  it("routes to the active book's workspace with the dialog's hash", async () => {
    novels = [novel()];
    renderPage();
    await screen.findAllByTestId("task-row");
    const door = screen.getByTestId("pointer-door") as HTMLAnchorElement;
    expect(door.getAttribute("href")).toBe("/novels/n-1#buch-einstellungen");
    fireEvent.click(door);
    await waitFor(() => expect(screen.getByText("workspace placeholder")).toBeTruthy());
  });

  it("no book: the why stands, no door", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(screen.queryByTestId("pointer-door")).toBeNull();
    expect(screen.getByTestId("pointer-door-none").textContent).toBe(catalogText(de, "settings.ai.pointer.none"));
  });
});

describe("the segment pills — the real counters", () => {
  it("they answer the reads, never the draft's sample numbers", async () => {
    providers = [provider()];
    models = [model()];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "long_texts", output_profile_custom: null }];
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(screen.getByText(t("settings.ai.nav.providers", { count: 1 }))).toBeTruthy();
    expect(screen.getByText(t("settings.ai.nav.models", { count: 1 }))).toBeTruthy();
    expect(screen.getByText(t("settings.ai.nav.assignments", { count: 1 }))).toBeTruthy();
  });
});

describe("the Einbettung section's place on the page", () => {
  it("the five section headings stand in the round's order", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    // The section headings are the page's numbered h2s — the tasks' own
    // numbered card titles are h3s and never enter this list.
    const headings = screen
      .getAllByRole("heading")
      .filter((heading) => heading.tagName === "H2" && /^\d\. /.test(heading.textContent ?? ""))
      .map((heading) => heading.textContent);
    expect(headings).toEqual([
      catalogText(de, "settings.ai.section.providers"),
      catalogText(de, "settings.ai.section.models"),
      catalogText(de, "settings.ai.section.embedding"),
      catalogText(de, "settings.ai.section.tasks"),
      catalogText(de, "settings.ai.section.diagnose"),
    ]);
  });

  it("the nav pill walks to the section's anchor", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const pill = screen.getByRole("link", { name: catalogText(de, "settings.ai.nav.embedding") });
    expect(pill.getAttribute("href")).toBe("#sektion-einbettung");
  });

  it("no Verwerfen and no Speichern exists — every ask lands at once (decision 4)", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(screen.queryByText(catalogText(de, "settings.discard"))).toBeNull();
    expect(screen.queryByText(catalogText(de, "settings.save"))).toBeNull();
    expect(screen.queryByRole("button", { name: catalogText(de, "settings.save") })).toBeNull();
  });
});

describe("the provider section — masks, the key-once moment, the guards", () => {
  it("the card shows the mask, never key material beyond it; the keyless card says so", async () => {
    providers = [provider(), provider({ id: "prov-local", name: "Lokal", kind: "fake", base_url: null, vendor: null, api_key_mask: null })];
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(screen.getByText("sk-…9xQz")).toBeTruthy();
    // No plaintext key shape anywhere: every read answers the mask, the
    // `sk-…` form — a full key (`sk-` followed by characters) never renders.
    expect(document.body.textContent?.match(/sk-[A-Za-z0-9]/)).toBeNull();
    expect(screen.getByText(catalogText(de, "settings.ai.provider.key.none"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.ai.provider.noEndpoint"))).toBeTruthy();
  });

  it("the create lands and the key shows EXACTLY ONCE — the mask answers after", async () => {
    const created = provider({ id: "prov-2", name: "Neu" });
    api.POST.mockImplementation(
      strictReply(reply.post("/api/settings/providers", 201, created), {
        body: {
          name: "Neu",
          kind: "openai-chat",
          base_url: "https://api.openai.com/v1",
          models_url: null,
          vendor: "openai",
          api_key: "sk-test-keyonce-abc123",
        },
      }),
    );
    // The list's next ask answers the created row, so the invalidation's
    // refetch lands the mask card beside the face.
    providers = [created];
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Neu" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "settings.ai.create.apiKey")), { target: { value: "sk-test-keyonce-abc123" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }));
    // The landed ask, then the face it renders — the wire first, the DOM
    // reads after (the flush-first pattern the settings suite pins).
    await waitFor(() => expect(posts().length).toBe(1));
    await waitFor(() => expect(screen.queryByTestId("created-key")).not.toBeNull());

    // The face holds the plaintext, and the page carries it exactly once.
    const face = screen.getByTestId("created-key");
    expect(face.textContent).toBe("sk-test-keyonce-abc123");
    const keyMatches = document.body.textContent?.split("sk-test-keyonce-abc123").length ?? 1;
    expect(keyMatches - 1).toBe(1);

    // Fertig retires the face — the string is gone from the page, the
    // grid keeps the mask.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.created.done") }));
    expect(screen.queryByTestId("created-key")).toBeNull();
    expect(document.body.textContent).not.toContain("sk-test-keyonce-abc123");
    expect(screen.getByText("sk-…9xQz")).toBeTruthy();
  });

  it("a create without a key shows the honest no-key face, nothing invented", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/settings/providers", 201, provider({ id: "prov-2", name: "Lokal", api_key_mask: null })), {
        body: {
          name: "Lokal",
          kind: "openai-chat",
          base_url: "https://api.openai.com/v1",
          models_url: null,
          vendor: "openai",
          api_key: null,
        },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Lokal" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }));
    await waitFor(() => expect(posts().length).toBe(1));
    // The face's line rides beside the provider's name — a substring match.
    await waitFor(() => expect(screen.queryByText(/Ohne Schlüssel angelegt/)).not.toBeNull());
    expect(screen.queryByTestId("created-key")).toBeNull();
  });

  it("a refused create (422) wears the refusal family and keeps the answers", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/settings/providers", 422, {
          detail: [{ loc: ["body", "api_key"], msg: "missing", type: "value_error" }],
        }),
        { body: {
          name: "Neu",
          kind: "openai-chat",
          base_url: "https://api.openai.com/v1",
          models_url: null,
          vendor: "openai",
          api_key: null,
        } },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Neu" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }));
    expect(await screen.findByText(catalogText(de, "settings.refused"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect((screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`) as HTMLInputElement).value).toBe("Neu");
  });

  it("the cleartext refusal speaks its reason instead of the generic sentence", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/settings/providers", 422, {
          // The real keyless public-http refusal, in its wire order: the
          // missing key first, the cleartext endpoint second. The face must
          // find the typed entry wherever it sits, not trust detail[0].
          detail: [
            {
              loc: ["body", "api_key"],
              msg: "a half-configured openai-chat provider is refused; missing or unusable: api_key",
              type: "value_error",
            },
            {
              loc: ["body", "base_url"],
              msg: "a openai-chat provider at a non-local endpoint refuses http://",
              type: "value_error.cleartext_refused",
            },
          ],
        }),
        { body: {
          name: "Neu",
          kind: "openai-chat",
          base_url: "https://api.openai.com/v1",
          models_url: null,
          vendor: "openai",
          api_key: null,
        } },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Neu" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.cleartext"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    // The generic sentence no longer speaks for this refusal, and the wire's
    // English msg never reaches the face.
    expect(screen.queryByText(catalogText(de, "settings.refused"))).toBeNull();
    expect(screen.queryByText(/refuses http/)).toBeNull();
  });

  it("the provider remove asks first — the dialog names it and no DELETE rides the click", async () => {
    providers = [provider()];
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/providers/{provider_id}", 204, undefined), {
        params: { path: { provider_id: "prov-1" } },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    const opener = screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!;
    opener.focus();
    fireEvent.click(opener);

    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("settings.ai.provider.deleteBody", { name: "Cloud" }))).toBeTruthy();
    // The safe answer owns the focus, and the click wrote nothing.
    expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.cancel") }));
    expect(api.DELETE).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.calls[0]?.[0]).toBe("/api/settings/providers/{provider_id}");
    // The card is gone after the write: focus lands on the section heading
    // (a tabindex the browser can focus), never back on body.
    const heading = screen.getByRole("heading", { name: catalogText(de, "settings.ai.section.providers") });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });

  it("a press outside the question is not an answer — the scrim does not close it", async () => {
    providers = [provider()];
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    const dialog = await screen.findByRole("alertdialog");

    fireEvent.click(dialog.parentElement as HTMLElement);
    expect(screen.getByRole("alertdialog")).toBe(dialog);
    expect(api.DELETE).not.toHaveBeenCalled();
  });

  it("a cancelled confirm keeps the last refusal on the card — no retry, no erased cause", async () => {
    providers = [provider()];
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/settings/providers/{provider_id}", 409, {
          detail: { code: "provider-has-models", detail: "the provider still has models pointed at it" },
        }),
        { params: { path: { provider_id: "prov-1" } } },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.guarded"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);

    // A second visit to the question, answered with Abbrechen: no retry
    // happened, so the guard's cause must stay on the card.
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByText(catalogText(de, "settings.ai.errors.guarded"))).toBeTruthy();
  });

  it("a refused delete keeps exactly one cause across a retry", async () => {
    providers = [provider()];
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/settings/providers/{provider_id}", 409, {
          detail: { code: "provider-has-models", detail: "the provider still has models pointed at it" },
        }),
        { params: { path: { provider_id: "prov-1" } } },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.guarded"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);

    // The retry fails again: the cause is replaced, never duplicated.
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(2));
    expect(screen.getAllByText(catalogText(de, "settings.ai.errors.guarded")).length).toBe(1);
  });

  it("a landed retry clears the refusal's cause", async () => {
    providers = [provider()];
    api.DELETE.mockImplementationOnce(strictReply(reply.delete("/api/settings/providers/{provider_id}", 409, { detail: { code: "provider-has-models", detail: "the provider still has models pointed at it" } }), { params: { path: { provider_id: "prov-1" } } }));
    api.DELETE.mockImplementationOnce(strictReply(reply.delete("/api/settings/providers/{provider_id}", 204, undefined), { params: { path: { provider_id: "prov-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.guarded"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);

    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.ai.errors.guarded"))).toBeNull());
    expect(api.DELETE.mock.results[1]?.type).toBe("return"); expect((api.DELETE.mock.results[1]!.value as { response: Response }).response.status).toBe(204);
  });

  it("cancelling the provider confirm writes nothing and returns the focus to the opener", async () => {
    providers = [provider()];
    renderPage();
    await screen.findAllByTestId("task-row");
    const opener = screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!;
    opener.focus();
    fireEvent.click(opener);
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.cancel") }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(opener);
  });

  it("the provider confirm closes on Escape without a write", async () => {
    providers = [provider()];
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    await screen.findByRole("alertdialog");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
  });

  it("the delete guard's 409 wears its family; the backend's English sentence stays out", async () => {
    providers = [provider()];
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/settings/providers/{provider_id}", 409, { detail: { code: "provider-has-models", detail: "the provider still has models pointed at it" } }), { params: { path: { provider_id: "prov-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.guarded"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(screen.queryByText("the provider still has models pointed at it: Cloud-Schreiber")).toBeNull();
    // The provider stands — the guard kept it.
    expect(screen.getByText("Cloud")).toBeTruthy();
  });

  it("a coded provider-has-models 409 names every blocking model and the remedy", async () => {
    providers = [provider()];
    // The `models` fact is `coalesce(model, name)`: the identifier whenever the
    // profile carries one. The alert names the card's display name with that
    // identifier beside it, and a profile with no display name keeps the bare
    // identifier.
    models = [
      model(),
      model({ id: "m-2", name: "Lokal-Schreiber", model: "lokal-model", is_default: false }),
      model({ id: "m-3", name: "", model: "bare-model", is_default: false }),
    ];
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/settings/providers/{provider_id}", 409, { detail: { code: "provider-has-models", detail: "the provider still has models pointed at it", models: ["gpt-5.4", "lokal-model", "bare-model"] } }), { params: { path: { provider_id: "prov-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(
      await screen.findByText(
        t("settings.ai.errors.guardedNamed", {
          models: "Cloud-Schreiber (gpt-5.4), Lokal-Schreiber (lokal-model), bare-model",
        }),
      ),
    ).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(screen.queryByText(catalogText(de, "settings.ai.errors.guarded"))).toBeNull();
    // The provider stands — the guard kept it.
    expect(screen.getByText("Cloud")).toBeTruthy();
  });

  it("prefers a model's identifier over another model's display name", async () => {
    providers = [provider()];
    // The wire's value is `coalesce(model, name)`, so `gpt-5.4` is the second
    // row's identifier here. The first row merely *shows* that name and stands
    // earlier: the identifier must still find the row the fact came from.
    models = [
      model({ id: "m-1", name: "gpt-5.4", model: "gpt-5.4-mini", is_default: true }),
      model({ id: "m-2", name: "Cloud-Schreiber", model: "gpt-5.4", is_default: false }),
    ];
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/settings/providers/{provider_id}", 409, { detail: { code: "provider-has-models", detail: "the provider still has models pointed at it", models: ["gpt-5.4"] } }), { params: { path: { provider_id: "prov-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(
      await screen.findByText(
        t("settings.ai.errors.guardedNamed", { models: "Cloud-Schreiber (gpt-5.4)" }),
      ),
    ).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(screen.getByText("Cloud")).toBeTruthy();
  });

  it("a key-store refusal (503) wears its own family, not the wire's sentence", async () => {
    providers = [provider()];
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/providers/{provider_id}", 503, { detail: "the key store refused" }), {
        params: { path: { provider_id: "prov-1" } },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.provider.remove") })[0]!);
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.keystore"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(503);
    expect(screen.queryByText("the key store refused")).toBeNull();
  });

  it("the inline edit patches only what it carries; an empty key field keeps the stored one", async () => {
    providers = [provider()];
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings/providers/{provider_id}", 200, provider()), {
        params: { path: { provider_id: "prov-1" } },
        body: { name: "Umbenannt", base_url: "https://llm.example.com/v1" },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.provider.edit") }));
    // The edit form's labels share their texts with the create form's —
    // scope the lookups to the card the edit stands in.
    const card = screen
      .getAllByTestId("provider-card")
      .find((entry) => entry.textContent?.includes(catalogText(de, "settings.ai.provider.editKey"))) as HTMLElement;
    fireEvent.change(within(card).getByLabelText(catalogText(de, "settings.ai.create.name")), { target: { value: "Umbenannt" } });
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.save") }));
    await waitFor(() => expect(patches().length).toBe(1));
    const [, init] = patches()[0]!;
    expect(init.body).toEqual({ name: "Umbenannt", base_url: "https://llm.example.com/v1" });
    expect("api_key" in (init.body as Record<string, unknown>)).toBe(false);
  });

  it("the inline edit wears the cleartext reason too", async () => {
    providers = [provider()];
    api.PATCH.mockImplementation(
      strictReply(
        reply.patch("/api/settings/providers/{provider_id}", 422, {
          detail: [
            {
              loc: ["body", "base_url"],
              msg: "a openai-chat provider at a non-local endpoint refuses http://",
              type: "value_error.cleartext_refused",
            },
          ],
        }),
        {
          params: { path: { provider_id: "prov-1" } },
          body: { name: "Cloud", base_url: "http://api.vendor.example/v1" },
        },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.provider.edit") }));
    // The edit form's labels share their texts with the create form's —
    // scope the lookups to the card the edit stands in.
    const card = screen
      .getAllByTestId("provider-card")
      .find((entry) => entry.textContent?.includes(catalogText(de, "settings.ai.provider.editKey"))) as HTMLElement;
    fireEvent.change(within(card).getByLabelText(catalogText(de, "settings.ai.create.baseUrl")), {
      target: { value: "http://api.vendor.example/v1" },
    });
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.save") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.cleartext"))).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(screen.queryByText(catalogText(de, "settings.refused"))).toBeNull();
  });
});

describe("the modelle section — defaults, test faces, discovery, the delete", () => {
  beforeEach(() => {
    models = [
      model(),
      model({
        id: "m-2",
        name: "Lokal-Schreiber",
        provider_id: "prov-local",
        provider_name: "Lokal",
        model: "llama3:8b",
        is_default: false,
        context_window: null,
        max_output_tokens: null,
        temperature: null,
        request_timeout: null,
        in_catalog: false,
      }),
    ];
    providers = [provider(), provider({ id: "prov-local", name: "Lokal", kind: "fake", base_url: null, vendor: null, api_key_mask: null })];
  });

  it("the default badge stands, the handover rides the patch, the default carries no Entfernen", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const cards = screen.getAllByTestId("model-card");
    expect(cards[0]?.textContent).toContain(catalogText(de, "settings.ai.models.default"));
    // The default card owns no remove button; the freed one does.
    expect(cards[0]?.textContent).not.toContain(catalogText(de, "settings.ai.models.remove"));
    expect(cards[1]?.textContent).toContain(catalogText(de, "settings.ai.models.remove"));
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings/models/{model_id}", 200, model()), {
        params: { path: { model_id: "m-2" } },
        body: { is_default: true },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.makeDefault") }));
    await waitFor(() => expect(patches().length).toBe(1));
    const [path, init] = patches()[0]!;
    expect(path).toBe("/api/settings/models/{model_id}");
    expect(init?.body).toEqual({ is_default: true });
  });

  it("a coded default-profile refusal says the model is the default — not the provider guard", async () => {
    api.PATCH.mockImplementation(
      strictReply(
        reply.patch("/api/settings/models/{model_id}", 409, {
          detail: {
            code: "default-profile",
            detail: "another swap made its model the default at the same moment",
          },
        }),
        {
          params: { path: { model_id: "m-2" } },
          body: { is_default: true },
        },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.makeDefault") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.defaultModel"))).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(screen.queryByText(catalogText(de, "settings.ai.errors.guarded"))).toBeNull();
  });

  it("the stat tiles answer the stored columns — the unset is the honest dash, the fake answers local", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const cards = screen.getAllByTestId("model-card");
    expect(cards[0]?.textContent).toContain("200.000");
    expect(cards[0]?.textContent).toContain(catalogText(de, "settings.ai.stat.temperature"));
    // The freed model's unset columns: the dash, never a drafted number.
    expect(cards[1]?.textContent).toContain(catalogText(de, "settings.ai.stat.local"));
    expect(cards[1]?.textContent).toContain(catalogText(de, "settings.ai.stat.localValue"));
  });

  it("the test face: running, then ok with the wire's latency; a failure is localized and hides raw text", async () => {
    api.POST.mockImplementationOnce(strictReply(reply.post("/api/settings/models/{model_id}/test", 200, { ok: true, error: null, latency_ms: 234 }), { params: { path: { model_id: "m-1" } } }));
    api.POST.mockImplementationOnce(strictReply(reply.post("/api/settings/models/{model_id}/test", 200, { ok: false, error: "the provider call timed out", latency_ms: 12 }), { params: { path: { model_id: "m-1" } } }));
    api.POST.mockImplementationOnce(strictReply(reply.post("/api/settings/models/{model_id}/test", 200, { ok: false, error: "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18", latency_ms: 12 }), { params: { path: { model_id: "m-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.models.test") })[0]!);
    expect(await screen.findByText(t("settings.ai.models.testOk", { ms: "234" }))).toBeTruthy();
    const [path] = posts().find(([callPath]) => callPath === "/api/settings/models/{model_id}/test") ?? [];
    expect(path).toBe("/api/settings/models/{model_id}/test");
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);

    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.models.test") })[0]!);
    expect(
      await screen.findByText(
        t("settings.ai.models.testFail", { error: catalogText(de, "errors.providerTimeout") }),
      ),
    ).toBeTruthy();
    expect(api.POST.mock.results[1]?.type).toBe("return"); expect((api.POST.mock.results[1]!.value as { response: Response }).response.status).toBe(200);
    expect(screen.queryByText(/the provider call timed out/)).toBeNull();

    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "settings.ai.models.test") })[0]!);
    expect(
      await screen.findByText(
        t("settings.ai.models.testFail", { error: catalogText(de, "errors.connectionTestFailed") }),
      ),
    ).toBeTruthy();
    expect(document.body.textContent).not.toContain("sk-SENTINEL-KEY-18");
    expect(document.body.textContent).not.toContain("SENTINEL-PROSE-18");
    expect(api.POST.mock.results[2]?.type).toBe("return"); expect((api.POST.mock.results[2]!.value as { response: Response }).response.status).toBe(200);
  });

  it("the register form's discovery: the ids answer, the 502 wears the unreachable family, the fake's 409 its own", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/providers/{provider_id}/models") {
        return reply.get("/api/settings/providers/{provider_id}/models", 200, ["gpt-5.4", "gpt-5.4-mini", "gpt-5-nano"]);
      }
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, models);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.discover") }));
    const note = await screen.findByText(catalogText(de, "settings.ai.models.discoverNote"));
    expect(note).toBeTruthy();

    // The 502: the endpoint did not answer.
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/providers/{provider_id}/models") {
        return reply.get("/api/settings/providers/{provider_id}/models", 502, { detail: "model discovery failed" });
      }
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, models);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.discover") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.unreachable"))).toBeTruthy();

    // The fake: no endpoint to ask — its own family, never the delete guard's.
    fireEvent.change(screen.getByLabelText(catalogText(de, "settings.ai.models.registerProvider")), { target: { value: "prov-local" } });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/providers/{provider_id}/models") {
        return reply.get("/api/settings/providers/{provider_id}/models", 409, { detail: "a fake provider has no endpoint to discover models on" });
      }
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, models);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.discover") }));
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.noEndpoint"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "settings.ai.errors.guarded"))).toBeNull();
  });

  it("a registered model rides POST /models and the cascade family re-asks", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/settings/models", 201, model({ id: "m-9", name: "Neu" })), {
        body: { name: "Neu", provider_id: "prov-1", model: "gpt-5.4" },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.models.registerName")} *`), { target: { value: "Neu" } });
    fireEvent.change(within(registerForm()).getByLabelText(`${catalogText(de, "settings.ai.models.registerModel")} *`), { target: { value: "gpt-5.4" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.registerSubmit") }));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/settings/models")).toBe(true));
    const entry = posts().find(([path]) => path === "/api/settings/models") as [
      string,
      { body?: Record<string, unknown> },
    ];
    expect(entry[1]?.body).toEqual({ name: "Neu", provider_id: "prov-1", model: "gpt-5.4" });
  });

  it("a refused registration (422) keeps the form's answers", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/settings/models", 422, { detail: [{ loc: ["body", "provider_id"], msg: "not yours", type: "value_error" }] }),
        { body: { name: "Neu", provider_id: "prov-1", model: "gpt-5.4" } },
      ),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.models.registerName")} *`), { target: { value: "Neu" } });
    fireEvent.change(within(registerForm()).getByLabelText(`${catalogText(de, "settings.ai.models.registerModel")} *`), { target: { value: "gpt-5.4" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.registerSubmit") }));
    expect(await screen.findByText(catalogText(de, "settings.refused"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect((screen.getByLabelText(`${catalogText(de, "settings.ai.models.registerName")} *`) as HTMLInputElement).value).toBe("Neu");
  });

  it("the register form resolves the provider the list answers — the first create lands a working select", async () => {
    // The page mounts with no providers: the register door opens on the
    // empty answer's own line, its select seeded on nothing. (The describe's
    // beforeEach stands rows down for the card pins — this case resets to
    // the first-visit answer.)
    providers = [];
    api.POST.mockImplementationOnce(strictReply(reply.post("/api/settings/providers", 201, provider({ id: "prov-2", name: "Erster" })), { body: { name: "Erster", kind: "openai-chat", base_url: "https://llm.example.com/v1", models_url: null, vendor: "openai", api_key: null } }));
    api.POST.mockImplementationOnce(strictReply(reply.post("/api/settings/models", 201, model({ id: "m-9", name: "Neu" })), { body: { name: "Erstes Modell", provider_id: "prov-2", model: "gpt-5.4" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    expect(screen.getByText(catalogText(de, "settings.ai.models.registerNoProvider"))).toBeTruthy();

    // The first provider is created in the Provider section; the list's
    // next ask answers the new row.
    providers = [provider({ id: "prov-2", name: "Erster", api_key_mask: null })];
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Erster" } });
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.baseUrl")} *`), { target: { value: "https://llm.example.com/v1" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }));
    // The register form's select now shows the created provider — and the
    // submit rides exactly it: a shown selection that silently returns is
    // the face this surface does not wear.
    await waitFor(() => expect(screen.getByText(catalogText(de, "settings.ai.models.registerProvider"))).toBeTruthy());
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    expect(api.POST).toHaveBeenNthCalledWith(1, "/api/settings/providers", { body: { name: "Erster", kind: "openai-chat", base_url: "https://llm.example.com/v1", models_url: null, vendor: "openai", api_key: null } });
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.models.registerName")} *`), { target: { value: "Erstes Modell" } });
    fireEvent.change(within(registerForm()).getByLabelText(`${catalogText(de, "settings.ai.models.registerModel")} *`), { target: { value: "gpt-5.4" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.registerSubmit") }));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/settings/models")).toBe(true));
    expect(api.POST.mock.results[1]?.type).toBe("return"); expect((api.POST.mock.results[1]!.value as { response: Response }).response.status).toBe(201);
    const entry = posts().find(([path]) => path === "/api/settings/models") as [
      string,
      { body?: Record<string, unknown> },
    ];
    expect(entry[1]?.body).toEqual({ name: "Erstes Modell", provider_id: "prov-2", model: "gpt-5.4" });
  });
});

describe("the aufgaben rows — the cascade's honest faces", () => {
  it("five assignable rows with both selects; settings.test is the audit row and never a dropdown", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const rows = screen.getAllByTestId("task-row");
    expect(rows.length).toBe(6);
    for (const key of ["writing.continuation", "writing.rewrite", "chat.ask", "knowledge.extract-entities", "knowledge.check-consistency"]) {
      const row = taskRow(key);
      expect(modelSelect(row)).toBeTruthy();
      expect(profileSelect(row)).toBeTruthy();
    }
    // The rewrite row carries its own label, never the audit fallback.
    expect(taskRow("writing.rewrite").textContent).toContain(
      catalogText(de, "settings.ai.task.rewrite.title"),
    );
    const audit = taskRow("settings.test");
    expect(audit.querySelector("select")).toBeNull();
    expect(audit.textContent).toContain(catalogText(de, "settings.ai.task.audit.badge"));
    expect(audit.textContent).toContain(catalogText(de, "settings.ai.task.auditNote"));
  });

  it("the fake floor: the resolved number with the fake mark — never the draft's 0-Tok. invention", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("chat.ask");
    expect(row.textContent).toContain(t("settings.ai.task.effective", { tokens: "4.096" }));
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.fakeMark"));
    expect(row.textContent).not.toContain("0 Tok.");
    // The select opens on the cascade option, not a fake claim. The profile
    // select rests beside it — the backend stores no profile without a
    // model, so a choice that would silently revert is never offered.
    expect(modelSelect(row).value).toBe("");
    expect(Array.from(modelSelect(row).options).map((option) => option.value)).toEqual([""]);
    expect(profileSelect(row).value).toBe("balanced");
    expect(profileSelect(row).disabled).toBe(true);
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.profileNeedsModel"));
  });

  it("the selects show the stored assignment; the chip answers the effective read", async () => {
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "long_texts", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "long_texts", resolved_output_tokens: 12_288 }),
      ...freshTasks().slice(1),
    ];
    models = [model()];
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    expect(modelSelect(row).value).toBe("m-1");
    expect(profileSelect(row).value).toBe("long_texts");
    expect(row.textContent).toContain(t("settings.ai.task.effective", { tokens: "12.288" }));
    expect(row.getAttribute("title")).toBeNull();
  });

  it("the model remove asks first — the dialog names the model and its consequence", async () => {
    models = [model(), model({ id: "m-2", name: "Zweit", is_default: false })];
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/models/{model_id}", 204, undefined), {
        params: { path: { model_id: "m-2" } },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));

    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("settings.ai.models.deleteBody", { name: "Zweit" }))).toBeTruthy();
    expect(api.DELETE).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.calls[0]?.[0]).toBe("/api/settings/models/{model_id}");
    // The deleted card is gone: focus lands on the section heading (a
    // tabindex the browser can focus), never back on body.
    const heading = screen.getByRole("heading", { name: catalogText(de, "settings.ai.section.models") });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });

  it("a cancelled model confirm keeps the last refusal, and a landed retry clears it", async () => {
    models = [model(), model({ id: "m-2", name: "Zweit", is_default: false })];
    api.DELETE.mockImplementationOnce(strictReply(reply.delete("/api/settings/models/{model_id}", 500, undefined), { params: { path: { model_id: "m-2" } } }));
    api.DELETE.mockImplementationOnce(strictReply(reply.delete("/api/settings/models/{model_id}", 204, undefined), { params: { path: { model_id: "m-2" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(500);

    // Opening the question again and cancelling writes nothing, so the
    // stored refusal's cause must stay.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();

    // The retry lands: the old cause goes with it.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));
    confirmDelete();
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.ai.errors.generic"))).toBeNull());
    expect(api.DELETE.mock.results[1]?.type).toBe("return"); expect((api.DELETE.mock.results[1]!.value as { response: Response }).response.status).toBe(204);
  });

  it("a deleted model's ghost cannot stand in the row — the selects fall to the stored answer", async () => {
    // writing.continuation is bound to the non-default m-2.
    assignments = [{ task_key: "writing.continuation", profile_id: "m-2", output_profile: "long_texts", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-2", profile_name: "Bound", kind: "fake", output_profile: "long_texts", resolved_output_tokens: 12_288 }),
      ...freshTasks().slice(1),
    ];
    models = [model(), model({ id: "m-2", name: "Bound", is_default: false })];
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/models/{model_id}", 204, undefined), {
        params: { path: { model_id: "m-2" } },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    expect(modelSelect(row).value).toBe("m-2");
    expect(profileSelect(row).disabled).toBe(false);

    // The delete lands: the database cascades the assignment, the whole
    // cascade family re-asks — and the row reconciles to what is stored
    // NOW (nothing): the cascade option and the resting profile select.
    // A ghost id the select cannot show and the next save would submit
    // to a 404 is no honest face.
    models = [model()];
    assignments = [];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "balanced", resolved_output_tokens: 4_096 }),
      ...freshTasks().slice(1),
    ];
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));
    confirmDelete();
    await waitFor(() => expect(profileSelect(row).disabled).toBe(true));
    expect(modelSelect(row).value).toBe("");
    expect(profileSelect(row).value).toBe("balanced");
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.profileNeedsModel"));
  });

  it("a refused row keeps its answers even when its model vanishes behind the refusal", async () => {
    // The writer's save dies behind the wire; the row holds the refused
    // answers beside the face. Then the model is deleted by the cards:
    // reconciliation waits — a refusal on display keeps its answers, the
    // writer's next action re-runs the ask.
    assignments = [{ task_key: "writing.continuation", profile_id: "m-2", output_profile: "quick", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-2", profile_name: "Bound", kind: "fake", output_profile: "quick", resolved_output_tokens: 1_024 }),
      ...freshTasks().slice(1),
    ];
    models = [model(), model({ id: "m-2", name: "Bound", is_default: false })];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 500, undefined), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: "comprehensive" } }));
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/models/{model_id}", 204, undefined), {
        params: { path: { model_id: "m-2" } },
      }),
    );
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "comprehensive" } });
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: "comprehensive" } });
    expect(profileSelect(row).value).toBe("comprehensive"); // the refusal keeps the answers

    models = [model()];
    assignments = [];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "balanced", resolved_output_tokens: 4_096 }),
      ...freshTasks().slice(1),
    ];
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.remove") }));
    confirmDelete();
    // The delete's re-ask landed (the select's vocabulary dropped to one
    // model); the refusal is on display, so reconciliation waits — the
    // writer's refused answers stand until their next action re-runs
    // the ask.
    await waitFor(() => expect(modelSelect(row).options.length).toBe(2));
    expect(screen.getByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();
    expect(profileSelect(row).value).toBe("comprehensive");
    expect(profileSelect(row).disabled).toBe(false);
  });

  it("a model change rides the PUT whole: the model AND the carried profile", async () => {
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "comprehensive", output_profile_custom: null }];
    models = [model(), model({ id: "m-2", name: "Zweit", is_default: false })];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-2", output_profile: "comprehensive", output_profile_custom: null }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: "comprehensive" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(modelSelect(taskRow("writing.continuation")), { target: { value: "m-2" } });
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    const [path, init] = puts()[0]!;
    expect(path).toBe("/api/settings/assignments/{task_key}");
    expect(init.body).toEqual({ profile_id: "m-2", output_profile: "comprehensive" });
  });

  it("clearing the model PUTs the cascade floor with the carried profile, and the row re-syncs to the wire's echo", async () => {
    assignments = [{ task_key: "chat.ask", profile_id: "m-1", output_profile: "quick", output_profile_custom: null }];
    models = [model()];
    // The real backend's echo: a cleared assignment stores nothing —
    // profile_id null and the default profile answer, whatever the
    // save carried (the router's own rule).
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "chat.ask", profile_id: null, output_profile: "balanced", output_profile_custom: null }), { params: { path: { task_key: "chat.ask" } }, body: { profile_id: null, output_profile: "quick" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(modelSelect(taskRow("chat.ask")), { target: { value: "" } });
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: null, output_profile: "quick" });

    // The row re-syncs to the wire's truth, not the carried wish: the
    // select opens on the cascade option, the profile reads the default,
    // resting disabled with its note — a choice nothing stores is never
    // shown as stored.
    const row = taskRow("chat.ask");
    await waitFor(() => expect(modelSelect(row).value).toBe(""));
    expect(profileSelect(row).value).toBe("balanced");
    expect(profileSelect(row).disabled).toBe(true);
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.profileNeedsModel"));
  });

  it("an incomplete custom holds the model switch — balanced never rides in behind the writer's back", async () => {
    // Stored: m-1 with a custom 6.000. The field's contents turn invalid
    // and the writer switches the model: the wire cannot carry custom
    // without its number (an omitted profile states balanced — a choice
    // the writer did not make), so the switch sends nothing and waits,
    // the stored row keeps its last valid answer. The completed number
    // lands the held switch in the same save.
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    models = [model(), model({ id: "m-2", name: "Zweit", is_default: false })];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-2", output_profile: "custom", output_profile_custom: 7_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: 7_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "abc" } });
    fireEvent.change(modelSelect(row), { target: { value: "m-2" } });
    await waitFor(() => expect(modelSelect(row).value).toBe("m-2")); // the editor moved, the wire did not
    expect(puts().length).toBe(0);
    expect(profileSelect(row).value).toBe("custom");

    // The number completes: the held switch rides the save it can carry.
    fireEvent.change(input, { target: { value: "7000" } });
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-2", output_profile: 7_000 });
    expect(profileSelect(row).value).toBe("custom");
    expect((screen.getByLabelText(catalogText(de, "settings.ai.profile.customInput")) as HTMLInputElement).value).toBe("7000");
  });

  it("an over-limit custom holds the model switch too — the editor never stores the value its own face refuses", async () => {
    // A parsed-but-over-limit custom (100.000 against the catalog's
    // 64.000): the blur and the Enter refuse it, and so must the model
    // switch — otherwise the PUT would store the very value the editor's
    // own face calls invalid. The number drops to the limit: the held
    // switch rides the save it can carry.
    models = [
      model({ max_output_tokens: null, catalog_max_output_tokens: 64_000 }),
      model({ id: "m-2", name: "Zweit", is_default: false, max_output_tokens: null, catalog_max_output_tokens: 64_000 }),
    ];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-2", output_profile: "custom", output_profile_custom: 64_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: 64_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "100000" } });
    fireEvent.change(modelSelect(row), { target: { value: "m-2" } });
    await waitFor(() => expect(modelSelect(row).value).toBe("m-2")); // the editor moved, the wire did not
    expect(puts().length).toBe(0);
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    expect(row.textContent).toContain(t("settings.ai.profile.customOverLimit", { tokens: "64.000" }));

    // The number drops to the limit: the held switch rides the save.
    fireEvent.change(input, { target: { value: "64000" } });
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-2", output_profile: 64_000 });
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("false");
  });

  it("a value only the target's limit refuses stays off the wire — the switch measures against the model it names", async () => {
    // The stored model prices no known limit, so „100000" passes its face;
    // the target's 64.000 refuses it. The hold reads the TARGET — the save
    // names that model, and its face flags the number one render later, so
    // a source-model read would store what the editor itself calls invalid.
    models = [
      model({ catalog_max_output_tokens: null, max_output_tokens: null }),
      model({ id: "m-2", name: "Zweit", is_default: false, catalog_max_output_tokens: 64_000 }),
    ];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-2", output_profile: "custom", output_profile_custom: 64_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: 64_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "100000" } });
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("false"); // the source asks nothing
    fireEvent.change(modelSelect(row), { target: { value: "m-2" } });
    await waitFor(() => expect(modelSelect(row).value).toBe("m-2")); // the editor moved, the wire did not
    expect(puts().length).toBe(0);
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    expect(row.textContent).toContain(t("settings.ai.profile.customOverLimit", { tokens: "64.000" }));

    // The refused number's own blur sends nothing either; the number the
    // target can take lands the held switch.
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(0));
    fireEvent.change(input, { target: { value: "64000" } });
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-2", output_profile: 64_000 });
  });

  it("a named profile change saves at once and carries the stored model beside it", async () => {
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    models = [model()];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-1", output_profile: "long_texts", output_profile_custom: null }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "long_texts" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.change(profileSelect(taskRow("writing.continuation")), { target: { value: "long_texts" } });
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-1", output_profile: "long_texts" });
  });

  it("the custom profile rides as its NUMBER, never as the word", async () => {
    models = [model()];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 2_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 2_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "custom" } });
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "2000" } });
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-1", output_profile: 2000 });
    // The echo re-syncs the row: the stored choice rides back as the word
    // beside its number, and the editor faces exactly that.
    expect(profileSelect(row).value).toBe("custom");
    expect((screen.getByLabelText(catalogText(de, "settings.ai.profile.customInput")) as HTMLInputElement).value).toBe("2000");
  });

  it("the cap note stands when the ceiling bounds the target — and never otherwise", async () => {
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "comprehensive", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "comprehensive", resolved_output_tokens: 8_192 }),
      ...freshTasks().slice(1),
    ];
    models = [model()];
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    expect(row.textContent).toContain(t("settings.ai.task.effective", { tokens: "8.192" }));
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.capped"));
    // The uncapped row: no note (no ceiling, the target stands as is).
    const chat = taskRow("chat.ask");
    expect(chat.textContent).not.toContain(catalogText(de, "settings.ai.task.capped"));
    expect(chat.textContent).toContain(t("settings.ai.task.effective", { tokens: "4.096" }));
  });

  it("a refused save under a mismatched selection shows no cap note nothing caused", async () => {
    // Stored: balanced, uncapped at 4.096 — the effective pair's own truth.
    // The editor picks comprehensive and the write dies behind the wire:
    // nothing capped anything, so the refusal face stands alone — the chip
    // compares the stored pair, never the editor's unanswered pick.
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "balanced", resolved_output_tokens: 4_096 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 500, undefined), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "comprehensive" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "comprehensive" } });
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "comprehensive" } });
    expect(profileSelect(row).value).toBe("comprehensive"); // a refusal keeps the answers
    expect(row.textContent).not.toContain(catalogText(de, "settings.ai.task.capped"));
    expect(row.textContent).toContain(t("settings.ai.task.effective", { tokens: "4.096" }));
  });

  it("a true cap survives a selection the stored world does not carry", async () => {
    // Stored: comprehensive capped at the model's 8.192. The editor moves
    // the select to quick and the wire refuses: the effective pair stands
    // untouched, and 8.192 < 32.768 stays the ceiling's own doing — the
    // note keeps standing beside the refusal face.
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "comprehensive", output_profile_custom: null }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "comprehensive", resolved_output_tokens: 8_192 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 500, undefined), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "quick" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.capped"));
    fireEvent.change(profileSelect(row), { target: { value: "quick" } });
    expect(await screen.findByText(catalogText(de, "settings.ai.errors.generic"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "quick" } });
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.capped"));
  });

  it("a refused custom edit keeps the note honest about the stored number, not the typed one", async () => {
    // Stored: custom 6.000, no ceiling — 6.000 stands uncapped. The writer
    // types 40000 and the wire refuses: the typed number stores nothing, so
    // the chip compares the stored 6.000 against itself — no false cap note
    // rides the refusal (the editor's live number would have shown one).
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 422, { detail: [{ loc: ["body", "output_profile"], msg: "above the model's stored ceiling", type: "value_error" }] }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 40_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "40000" } });
    fireEvent.blur(input);
    expect(await screen.findByText(catalogText(de, "settings.refused"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 40_000 } });
    expect((screen.getByLabelText(catalogText(de, "settings.ai.profile.customInput")) as HTMLInputElement).value).toBe("40000");
    expect(row.textContent).not.toContain(catalogText(de, "settings.ai.task.capped"));
    expect(row.textContent).toContain(t("settings.ai.task.effective", { tokens: "6.000" }));
  });

  it("the custom field names the catalog's known limit and refuses above it — nothing clamped", async () => {
    // A catalogued model without a stored ceiling: the models read answers
    // the catalog's known output limit, the stored column stays unset.
    // The editor names the known limit, and a number above it is refused
    // BEFORE the wire — the kernel never clamps, and neither does this
    // field: the refusal names the limit, the writer picks.
    models = [model({ max_output_tokens: null, catalog_max_output_tokens: 64_000 })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 64_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 64_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    expect(row.textContent).toContain(t("settings.ai.profile.knownMax", { tokens: "64.000" }));
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));

    // Above the known limit: the invalid face with the named refusal, and
    // the blur sends nothing.
    fireEvent.change(input, { target: { value: "100000" } });
    fireEvent.blur(input);
    await waitFor(() => expect((input as HTMLInputElement).value).toBe("100000"));
    expect(puts().length).toBe(0);
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    expect(row.textContent).toContain(t("settings.ai.profile.customOverLimit", { tokens: "64.000" }));

    // At the limit the number rides as is.
    fireEvent.change(input, { target: { value: "64000" } });
    fireEvent.blur(input);
    await waitFor(() => expect(puts().length).toBe(1));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(puts()[0]![1].body).toEqual({ profile_id: "m-1", output_profile: 64_000 });
  });

  it("a refused output profile names the model's limit and the ways out", async () => {
    // The issue's own trigger: a catalogued model whose output limit sits
    // below the chosen profile (balanced, 4.096) is refused by the #945
    // gate. The coded 422 carries the limit; the row's face names it and
    // the choices that fit, instead of the generic sentence.
    //
    // The row's own cap (the larger of catalog and stored) is 4.096 here,
    // the wire's limit 2.048: a face that derives the number from the model
    // row would render 4.096 and fail — the number must come from the same
    // source that refused, which is the ruling's premise.
    models = [
      model({ catalog_max_output_tokens: 4_096, max_output_tokens: 2_048 }),
    ];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 422, { detail: { code: "output-profile", detail: "an output of 4096 tokens above the model's catalog limit of 2048", field: "output_profile", limit: 2_048 } }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "balanced" } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(modelSelect(row), { target: { value: "m-1" } });
    expect(
      await screen.findByText(t("settings.ai.profile.refusedLimit", { tokens: "2.048" })),
    ).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: "balanced" } });
    expect(screen.queryByText(catalogText(de, "settings.refused"))).toBeNull();
    expect(modelSelect(row).value).toBe("m-1"); // the answers stand
  });

  it("a refused assignment (422, the custom above the ceiling) keeps the answers and names itself", async () => {
    // No editor-side cap here (neither catalog nor stored ceiling) — the
    // number must cross the wire so the server's 422 face is what this
    // pin exercises.
    models = [model({ catalog_max_output_tokens: null, max_output_tokens: null })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 422, { detail: [{ loc: ["body", "output_profile"], msg: "above the model's stored ceiling", type: "value_error" }] }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 999_999 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "custom" } });
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "999999" } });
    fireEvent.blur(input);
    expect(await screen.findByText(catalogText(de, "settings.refused"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 999_999 } });
    expect((screen.getByLabelText(catalogText(de, "settings.ai.profile.customInput")) as HTMLInputElement).value).toBe("999999");
  });
});

describe("the system diagnose — only what the reads answer", () => {
  it("fake: the offline card; configured: the configured card; no answer: no card", async () => {
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(await screen.findByTestId("driver-card").then(() => screen.getByText(catalogText(de, "settings.ai.diag.fakeTitle")))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.ai.diag.noAction"))).toBeTruthy();

    cleanup();
    queryClient.clear();
    driverKind = "configured";
    scriptReads();
    renderPage();
    await screen.findAllByTestId("task-row");
    expect(await screen.findByText(catalogText(de, "settings.ai.diag.configuredTitle"))).toBeTruthy();

    cleanup();
    queryClient.clear();
    driverKind = { fail: true };
    scriptReads();
    renderPage();
    await screen.findAllByTestId("task-row");
    await waitFor(() => expect(screen.queryByTestId("driver-card")).toBeNull());
  });

  it("unconfigured: the card says so and links to the providers; a task without a model reads not configured", async () => {
    driverKind = "unconfigured";
    const noTier = {
      kind: "none",
      profile_id: null,
      profile_name: null,
      output_profile: null,
      resolved_output_tokens: null,
    };
    tasks = [
      task(noTier),
      task({ ...noTier, task_key: "chat.ask" }),
      task({ ...noTier, task_key: "knowledge.extract-entities" }),
      task({ ...noTier, task_key: "knowledge.check-consistency" }),
      task({
        task_key: "settings.test",
        profile_id: null,
        profile_name: null,
        kind: "audit",
        assignable: false,
        output_profile: null,
        resolved_output_tokens: null,
      }),
    ];
    renderPage();
    await screen.findAllByTestId("task-row");

    const card = await screen.findByTestId("driver-card");
    expect(card.getAttribute("data-driver-kind")).toBe("unconfigured");
    expect(card.textContent).toContain(catalogText(de, "settings.ai.diag.unconfiguredTitle"));
    expect(within(card).getByRole("link").getAttribute("href")).toBe("#sektion-provider");

    const row = taskRow("writing.continuation");
    expect(row.textContent).toContain(catalogText(de, "settings.ai.task.notConfigured"));
    expect(row.textContent).toContain("—");
    expect(row.textContent).not.toContain(catalogText(de, "settings.ai.task.fakeMark"));

    // The screen no longer promises an offline driver anywhere: the old
    // guarantee sentence and the fake-driver wording are gone while the
    // unconfigured card stands.
    expect(screen.getByText(catalogText(de, "settings.ai.guarantee.body"))).toBeTruthy();
    expect(document.body.textContent).not.toContain("Offline-Fake-Treiber");
    expect(document.body.textContent).not.toContain("Offline-Treiber");
  });

  it("a lost key shows no card, unconfigured or otherwise", async () => {
    driverKind = { fail: true };
    scriptReads();
    renderPage();
    await screen.findAllByTestId("task-row");
    await waitFor(() => expect(screen.queryByTestId("driver-card")).toBeNull());
  });

  it("disabled: the board's off face — the switch stands, unchecked, with no provider link", async () => {
    driverKind = "disabled";
    renderPage();
    await screen.findAllByTestId("task-row");

    const card = await screen.findByTestId("driver-card");
    expect(card.getAttribute("data-driver-kind")).toBe("disabled");
    // The honest face (board 9): the user's own switch stands, so the
    // configured claim would lie while every AI action refuses. The body
    // is the board's own sentence, not the wire alert's.
    expect(card.textContent).toContain(catalogText(de, "settings.ai.diag.disabledTitle"));
    expect(card.textContent).toContain(catalogText(de, "settings.ai.diag.disabledBody"));
    expect(card.textContent).not.toContain(catalogText(de, "settings.ai.diag.configuredTitle"));
    // The switch mirrors the flag: unchecked, named for the way back.
    const switchControl = within(card).getByRole("switch", {
      name: catalogText(de, "settings.ai.diag.switchOn"),
    });
    expect(switchControl.getAttribute("aria-checked")).toBe("false");
    // No provider link, no „no action required“.
    expect(within(card).queryByRole("link")).toBeNull();
    expect(within(card).queryByText(catalogText(de, "settings.ai.diag.noAction"))).toBeNull();
  });

  it("a model's stored failure gets its card, with the code and the real retest", async () => {
    models = [model({ last_error_code: "auth", last_error_at: "2026-11-21T09:00:00Z" })];
    api.POST.mockImplementation(strictReply(reply.post("/api/settings/models/{model_id}/test", 200, { ok: true, error: null, latency_ms: 42 }), { params: { path: { model_id: "m-1" } } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const card = await screen.findByTestId("diagnose-error-card");
    expect(card.textContent).toContain(t("settings.ai.diag.errorTitle", { code: "auth" }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.diag.retest") }));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/settings/models/{model_id}/test")).toBe(true));
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a switch held by an empty target says so — the shown model is not saved", async () => {
    // The held face: a model switch under an incomplete custom target must
    // not look saved. It carries a note and writes nothing until the
    // number lands; the note then goes away with the landed echo.
    models = [model(), model({ id: "m-2", name: "Zweiter", is_default: false })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-2", output_profile: "custom", output_profile_custom: 7_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: 7_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "custom" } });
    fireEvent.change(modelSelect(row), { target: { value: "m-2" } });
    expect(screen.getByTestId("task-held-note").textContent).toContain(catalogText(de, "settings.ai.task.switchHeld"));
    expect(puts()).toHaveLength(0);
    // Completing the target lands BOTH answers; the hold face retires.
    fireEvent.change(within(row).getByLabelText(catalogText(de, "settings.ai.profile.customInput")), { target: { value: "7000" } });
    fireEvent.blur(within(row).getByLabelText(catalogText(de, "settings.ai.profile.customInput")));
    await waitFor(() => expect(puts().some(([, init]) => init.body.profile_id === "m-2")).toBe(true));
    expect(api.PUT.mock.results.at(-1)?.type).toBe("return"); expect((api.PUT.mock.results.at(-1)!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-2", output_profile: 7_000 } });
    await waitFor(() => expect(screen.queryByTestId("task-held-note")).toBeNull());
  });

  it("a deleted held model reconciles even while an older assignment stands — completion cannot PUT a dead id", async () => {
    // The assignee read still carries the OLDER model (m-1) because the
    // held switch (m-2) never crossed the wire. When m-2 disappears from
    // the models read, the held id must fold to the cascade — otherwise
    // the next number lands a 404 against a model that no longer exists.
    models = [model(), model({ id: "m-2", name: "Zweiter", is_default: false })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "custom" } });
    fireEvent.change(modelSelect(row), { target: { value: "m-2" } });
    expect(modelSelect(row).value).toBe("m-2");
    await waitFor(() => queryClient.setQueryData(["settings-models"], [model()]));
    await waitFor(() => expect(modelSelect(row).value).toBe(""));
    expect(profileSelect(row).value).toBe("balanced");
    // The custom field is gone with the cascade; no dead-id PUT is possible.
    fireEvent.change(modelSelect(row), { target: { value: "m-1" } });
    await waitFor(() => expect(puts().every(([, init]) => init.body.profile_id !== "m-2")).toBe(true));
  });

  it("a stored ceiling above the catalog's number is the cap the editor enforces", async () => {
    // The read answers both numbers: catalog 4.096, stored override 64.000.
    // The API accepts 30.000 and the resolver permits it — the editor must
    // not lock the writer out of a saved configuration.
    models = [model({ catalog_max_output_tokens: 4_096, max_output_tokens: 64_000 })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "balanced", output_profile_custom: null }];
    api.PUT.mockImplementation(strictReply(reply.put("/api/settings/assignments/{task_key}", 200, { task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 30_000 }), { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 30_000 } }));
    renderPage();
    await screen.findAllByTestId("task-row");
    const row = taskRow("writing.continuation");
    fireEvent.change(profileSelect(row), { target: { value: "custom" } });
    const input = within(row).getByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "30000" } });
    expect(row.textContent).not.toContain(t("settings.ai.profile.customOverLimit", { tokens: "4.096" }));
    fireEvent.blur(input);
    await waitFor(() => expect(puts().some(([, init]) => init.body.output_profile === 30000)).toBe(true));
    expect(api.PUT.mock.results[0]?.type).toBe("return"); expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith("/api/settings/assignments/{task_key}", { params: { path: { task_key: "writing.continuation" } }, body: { profile_id: "m-1", output_profile: 30_000 } });
  });
});

describe("du-tone — the catalogs speak to the writer", () => {
  it("de duzt, fr tutoie — the new keys carry the same shape in all three catalogs", () => {
    expect(catalogText(de, "settings.ai.subtitle")).toContain("deine");
    expect(catalogText(fr, "settings.ai.subtitle")).toMatch(/\bton\b/);
    expect(en["settings.ai.subtitle"]).toContain("your");
    const keys = (catalog: typeof en) => Object.keys(catalog).filter((key) => key.startsWith("settings.ai.")).sort();
    const deCatalog = de;
    const frCatalog = fr;
    if (deCatalog === undefined || frCatalog === undefined) throw new Error("missing catalog");
    expect(keys(deCatalog)).toEqual(keys(en));
    expect(keys(frCatalog)).toEqual(keys(en));
  });
});

describe("Task 9 — D2 heading, shared fields, D3 doors, D8 custom wiring", () => {
  it("the AI-rules heading is the one visible h1 on the shared size (D2)", async () => {
    renderPage();
    const h1 = await screen.findByRole("heading", { level: 1, name: catalogText(de, "settings.ai.heading") });
    expect(h1.className).toContain("text-3xl");
    expect(h1.className).toContain("font-semibold");
    expect(h1.className).not.toContain("text-hero");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("the provider create fields wear the shared control face", async () => {
    renderPage();
    const name = await screen.findByLabelText(`${catalogText(de, "settings.ai.create.name")} *`);
    expect(name.className).toContain("rounded-[var(--radius-control)]");
    expect(name.className).toContain("h-9");
  });

  it("the make-default door carries a 24px hit area (D3)", async () => {
    models = [model(), model({ id: "m-2", name: "Zweit", is_default: false })];
    renderPage();
    const door = await screen.findByRole("button", { name: catalogText(de, "settings.ai.models.makeDefault") });
    expect(door.className).toContain("min-h-6");
  });

  it("the custom-number field names its hint and its refusal together (D8)", async () => {
    models = [model({ max_output_tokens: null, catalog_max_output_tokens: 64_000 })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    renderPage();
    await screen.findAllByTestId("task-row");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "100000" } });
    const describedBy = (input as HTMLInputElement).getAttribute("aria-describedby") ?? "";
    expect(describedBy).toContain("ai-rules-task-custom-hint-writing.continuation");
    expect(describedBy).toContain("ai-rules-task-custom-error-writing.continuation");
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    expect((input as HTMLInputElement).className).toContain("rounded-[var(--radius-control)]");
  });

  it("the unparseable custom value names its expected input and restores on a valid value", async () => {
    models = [model({ max_output_tokens: null, catalog_max_output_tokens: 64_000 })];
    assignments = [{ task_key: "writing.continuation", profile_id: "m-1", output_profile: "custom", output_profile_custom: 6_000 }];
    tasks = [
      task({ profile_id: "m-1", profile_name: "Cloud-Schreiber", kind: "openai-chat", output_profile: "custom", resolved_output_tokens: 6_000 }),
      ...freshTasks().slice(1),
    ];
    renderPage();
    await screen.findAllByTestId("task-row");
    const input = await screen.findByLabelText(catalogText(de, "settings.ai.profile.customInput"));
    fireEvent.change(input, { target: { value: "abc" } });

    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    const describedBy = (input as HTMLInputElement).getAttribute("aria-describedby") ?? "";
    expect(describedBy).toContain("ai-rules-task-custom-hint-writing.continuation");
    expect(describedBy).toContain("ai-rules-task-custom-knownmax-writing.continuation");
    expect(describedBy).toContain("ai-rules-task-custom-error-writing.continuation");
    const error = document.getElementById("ai-rules-task-custom-error-writing.continuation");
    expect(error).not.toBeNull();
    expect(error?.getAttribute("role")).toBe("alert");
    expect(error?.textContent).toBe(catalogText(de, "settings.ai.profile.customInvalid"));

    fireEvent.change(input, { target: { value: "7000" } });
    expect((input as HTMLInputElement).getAttribute("aria-invalid")).toBe("false");
    const describedByAfter = (input as HTMLInputElement).getAttribute("aria-describedby") ?? "";
    expect(describedByAfter).not.toContain("ai-rules-task-custom-error-writing.continuation");
    expect(document.getElementById("ai-rules-task-custom-error-writing.continuation")).toBeNull();
  });
});

describe("Task 6 delta pins — the ai-rules busy doors on the shared Button", () => {
  it("provider create door rides primary at xs (29.94px -> 28px), busy word + spinner swap, gated on createBusy", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictCreate = strictReply(reply.post("/api/settings/providers", 201, provider({ id: "prov-2", name: "Neu" })), { body: { name: "Neu", kind: "openai-chat", base_url: "https://api.openai.com/v1", models_url: null, vendor: "openai", api_key: null } });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictCreate(path, init);
      await gate;
      return answer;
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    const door = screen.getByRole("button", { name: catalogText(de, "settings.ai.create.submit") }) as HTMLButtonElement;
    expect(door.className).toContain("h-7 px-2.5 text-meta");
    expect(door.className).toContain("bg-primary");
    expect(door.className).toContain("hover:bg-primary/90");
    expect(door.disabled).toBe(false);
    expect(door.querySelector(".animate-spin")).toBeNull();
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.create.name")} *`), { target: { value: "Neu" } });
    fireEvent.click(door);
    const busy = await screen.findByRole("button", { name: catalogText(de, "settings.saving") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    release();
    await screen.findByTestId("key-once-face");
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(201);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/providers", { body: { name: "Neu", kind: "openai-chat", base_url: "https://api.openai.com/v1", models_url: null, vendor: "openai", api_key: null } });
  });

  it("models register pair rides xs (row 29.94px -> 28px; cancel 25.94px -> 28px), busy word + spinner swap, cancel never gated", async () => {
    providers = [provider()];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictRegister = strictReply(reply.post("/api/settings/models", 201, model({ id: "m-9", name: "Neu" })), { body: { name: "Neu", provider_id: "prov-1", model: "gpt-5.4" } });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictRegister(path, init);
      await gate;
      return answer;
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    const form = registerForm();
    const cancel = within(form).getByRole("button", { name: catalogText(de, "settings.ai.cancel") }) as HTMLButtonElement;
    expect(cancel.className).toContain("border-border bg-card");
    expect(cancel.className).toContain("h-7 px-2.5 text-meta");
    expect(cancel.disabled).toBe(false);
    const submit = within(form).getByRole("button", {
      name: catalogText(de, "settings.ai.models.registerSubmit"),
    }) as HTMLButtonElement;
    expect(submit.className).toContain("bg-primary");
    expect(submit.className).toContain("h-7 px-2.5 text-meta");
    expect(submit.disabled).toBe(false);
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.models.registerName")} *`), { target: { value: "Neu" } });
    fireEvent.change(within(form).getByLabelText(`${catalogText(de, "settings.ai.models.registerModel")} *`), { target: { value: "gpt-5.4" } });
    fireEvent.click(submit);
    const busy = await screen.findByRole("button", { name: catalogText(de, "settings.saving") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(cancel.disabled).toBe(false);
    release();
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.ai.models.registerSub"))).toBeNull());
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(201);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/models", { body: { name: "Neu", provider_id: "prov-1", model: "gpt-5.4" } });
  });

  it("model test door rides secondary at dense (25.94px -> 24px), busy word + spinner swap, gated on running", async () => {
    providers = [provider()];
    models = [model()];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictTest = strictReply(reply.post("/api/settings/models/{model_id}/test", 200, { ok: true, error: null, latency_ms: 234 }), { params: { path: { model_id: "m-1" } } });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictTest(path, init);
      await gate;
      return answer;
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    const door = screen.getAllByRole("button", { name: catalogText(de, "settings.ai.models.test") })[0]! as HTMLButtonElement;
    expect(door.className).toContain("border-border bg-card");
    expect(door.className).toContain("h-6 min-w-6 px-2 text-meta");
    expect(door.disabled).toBe(false);
    fireEvent.click(door);
    const busy = await screen.findByRole("button", { name: catalogText(de, "settings.ai.models.testing") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    release();
    expect(await screen.findByText(t("settings.ai.models.testOk", { ms: "234" }))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(200);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/models/{model_id}/test", { params: { path: { model_id: "m-1" } } });
  });

  it("discovery door rides secondary at dense (25.94px -> 24px), busy word + spinner swap, gated on discover", async () => {
    providers = [provider()];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/providers/{provider_id}/models") {
        await gate;
        return reply.get("/api/settings/providers/{provider_id}/models", 200, ["gpt-5.4"]);
      }
      if (path === "/api/settings/providers") return reply.get("/api/settings/providers", 200, providers);
      if (path === "/api/settings/presets") return reply.get("/api/settings/presets", 200, presets);
      if (path === "/api/settings/models") return reply.get("/api/settings/models", 200, models);
      if (path === "/api/settings/assignments") return reply.get("/api/settings/assignments", 200, assignments);
      if (path === "/api/settings/tasks") return reply.get("/api/settings/tasks", 200, tasks);
      if (path === "/api/settings/driver") return reply.get("/api/settings/driver", 200, { kind: "fake", fakeAllowed: true });
      if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, novels);
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, embeddingCatalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, embeddingProfiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    renderPage();
    await screen.findAllByTestId("task-row");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.ai.models.register") }));
    const door = screen.getByRole("button", { name: catalogText(de, "settings.ai.models.discover") }) as HTMLButtonElement;
    expect(door.className).toContain("border-border bg-card");
    expect(door.className).toContain("h-6 min-w-6 px-2 text-meta");
    expect(door.disabled).toBe(false);
    fireEvent.click(door);
    const busy = await screen.findByRole("button", { name: catalogText(de, "settings.ai.models.discovering") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    release();
    expect(await screen.findByText(catalogText(de, "settings.ai.models.discoverNote"))).toBeTruthy();
  });
});
