// @vitest-environment jsdom
/**
 * The wizard's connection step, driven through the real router over the real
 * root route (the sibling steps' pattern): the non-secret answers ride search
 * params, so every assertion about state is an assertion about the address a
 * refresh would land on — and the key's absence from that address is part of
 * the contract (spec §5.6: keys never touch the URL). The API client is
 * mocked at its module boundary — the doors the face and the step speak are
 * scripted there (presets, embedding catalog, both probes, the wizard's
 * download and its job), and both halves go green through the real
 * components: the embedding half is the real `EmbeddingFace` since Task 9,
 * so the licence gate, the download progress and the probe faces are this
 * file's own facts.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: renders RouterProvider; see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The step's tests boot the whole route tree per case and chain several
// awaits (presets read → materialization → probe → gate); under load — the
// pre-commit hook's full-suite run is the worst case — the 5s default case
// budget trips before any wait inside is at fault. This file's own budget,
// the walk-back test's 20s made file-wide.
vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 });

vi.mock("@shell/lib/api/client", () => ({
  client: {
    GET: vi.fn(),
    POST: vi.fn(),
    PATCH: vi.fn(),
    PUT: vi.fn(),
    DELETE: vi.fn(),
  },
}));

import type { components } from "@shell/lib/api/schema";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { rootRoute } from "@shell/routes/__root";

import { storePreSetupLocale } from "@shell/lib/preSetupLocale";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";
import { peekSecrets, resetSecrets, setSecrets } from "../connectionSecrets";
import { routes } from "../routes";

type CatalogEntry = components["schemas"]["CatalogEntryRead"];

const api = apiMock();

/** The embedding catalogue as the wire carries it (the shipped catalog's
 *  shape): the gated, not-yet-downloaded EmbeddingGemma first — the
 *  preselected card — and the open Granite second. Tests mutate the clone
 *  the mock hands out (a download flips the state; the acceptance rides). */
function freshCatalog(): CatalogEntry[] {
  return [
    {
      id: "embeddinggemma-300m",
      label_key: "settings.ai.embedding.catalog.embeddinggemma.name",
      languages_key: "settings.ai.embedding.catalog.embeddinggemma.languages",
      license_key: "settings.ai.embedding.license.gemma",
      license_url: "https://ai.google.dev/gemma/terms",
      license_id: "Gemma Terms of Use",
      license_requires_acceptance: true,
      license_accepted_at: null,
      languages: [],
      variant: "int8",
      bytes: 330_000_000,
      dimensions: 768,
      min_ram_mb: 2304,
      min_disk_mb: 571,
      batch_size: 4,
      state: "absent",
      downloaded_bytes: null,
    },
    {
      id: "granite-embedding-278m",
      label_key: "settings.ai.embedding.catalog.granite.name",
      languages_key: "settings.ai.embedding.catalog.granite.languages",
      license_key: "settings.ai.embedding.license.apache",
      license_url: "https://www.apache.org/licenses/LICENSE-2.0",
      license_id: "Apache-2.0",
      license_requires_acceptance: false,
      license_accepted_at: null,
      languages: [],
      variant: "fp32",
      bytes: 1_120_000_000,
      dimensions: 768,
      min_ram_mb: 2560,
      min_disk_mb: 1326,
      batch_size: 4,
      state: "absent",
      downloaded_bytes: null,
    },
  ];
}

let catalogFixture: CatalogEntry[];

const PRESETS = [
  {
    id: "openai",
    label: "OpenAI",
    kind: "openai-chat",
    base_url: "https://api.openai.com/v1",
    models: ["gpt-5.4"],
    models_url: null,
    note_key: null,
    snapshot_date: "2026-12-01",
    vendor: "openai",
    model: "gpt-5.4",
  },
  {
    id: "zai-coding-plan",
    label: "Z.ai Coding Plan",
    kind: "openai-chat",
    base_url: "https://api.z.ai/api/coding/paas/v4",
    models: ["glm-5.3"],
    models_url: null,
    note_key: "settings.providers.note.zaiCodingPlan",
    snapshot_date: "2026-12-01",
    vendor: "zai-coding-plan",
    model: "glm-5.3",
  },
];

function scriptApi(): void {
  catalogFixture = freshCatalog();
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings());
    }
    if (path === "/api/setup/status") {
      return reply.get("/api/setup/status", 200, { complete: false });
    }
    if (path === "/api/settings/presets") {
      return reply.get("/api/settings/presets", 200, PRESETS);
    }
    if (path === "/api/settings/embedding-catalog") {
      return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.POST.mockImplementation(async (path: string) => {
    throw new Error(`unexpected POST: ${path}`);
  });
}

const DEFAULT_LLM_PROBE_BODY = {
  kind: "openai-chat",
  base_url: "https://api.openai.com/v1",
  model: "gpt-5.4",
};

const CATALOG_EMBED_BODY = { catalog_id: "embeddinggemma-300m" };

const ENDPOINT_EMBED_BODY = {
  kind: "openai-compatible",
  base_url: "http://127.0.0.1:11434/v1",
  api_key: "",
  model: "nomic-embed-text",
  name: catalogText(de, "setup.connection.embed.probeName"),
};

/** The LLM probe's by-value answer. */
function scriptProbe(
  outcome: { ok: boolean; error?: string | null },
  body: Record<string, unknown> = DEFAULT_LLM_PROBE_BODY,
): void {
  api.POST.mockImplementation(
    strictReply(
      reply.post("/api/settings/providers/probe", 200, {
        ok: outcome.ok,
        latency_ms: 214,
        error: outcome.error ?? null,
      }),
      { body },
    ),
  );
}

/** A non-200 LLM probe answer with the refusal's field list — the status is
 *  the fact under test: the 422 is the designed refusal, any other status a
 *  server fault. */
function scriptProbeStatus(status: 422 | 500): void {
  api.POST.mockImplementation(
    status === 422
      ? strictReply(
          reply.post("/api/settings/providers/probe", 422, {
            detail: [{ loc: ["body", "base_url"], msg: "missing", type: "value_error" }],
          }),
          { body: DEFAULT_LLM_PROBE_BODY },
        )
      : strictReply(reply.post("/api/settings/providers/probe", 500, undefined), {
          body: DEFAULT_LLM_PROBE_BODY,
        }),
  );
}

/** The embedding probe's answer for both branches (the body's discriminator
 *  decides on the wire; here the scripted door is the path's). A previous
 *  POST script (the LLM probe's) stays in charge of its own path. */
function scriptEmbedProbe(
  outcome:
    | { ok: true; dim?: number }
    | { ok: false; error: string }
    | { status: 422; detail?: string },
  body: Record<string, unknown>,
): void {
  const previous = api.POST.getMockImplementation() as
    | ((path: string, init?: { body?: unknown }) => unknown)
    | undefined;
  const strict =
    "status" in outcome
      ? strictReply(
          reply.post("/api/settings/embedding-profiles/probe", 422, {
            detail: outcome.detail ?? "refused",
          }),
          { body },
        )
      : strictReply(
          reply.post("/api/settings/embedding-profiles/probe", 200, {
            ok: outcome.ok,
            dimension: "dim" in outcome ? (outcome.dim ?? null) : null,
            latency_ms: 186,
            error: outcome.ok ? null : outcome.error,
          }),
          { body },
        );
  api.POST.mockImplementation((path: string, init?: { body?: unknown }) => {
    if (path === "/api/settings/embedding-profiles/probe") return strict(path, init);
    if (previous) return previous(path, init);
    throw new Error(`unexpected POST: ${path}`);
  });
}

function renderConnection(entry = "/setup/connection") {
  const router = createRouter({
    routeTree: rootRoute.addChildren([...routes]),
    history: createMemoryHistory({ initialEntries: [entry] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** The step's controls, named by the German catalog the mirror adopts. */
/** The two halves both speak „Verbindung prüfen"/„Erneut prüfen" — the LLM
 *  helpers scope to the LLM section, the endpoint labels to the embedding
 *  section, so a name is one control's. */
const llmSection = () =>
  within(document.querySelector("section[aria-labelledby='connection-llm-title']") as HTMLElement);
const embedSection = () =>
  within(document.querySelector("section[aria-labelledby='connection-embed-title']") as HTMLElement);
const providerSelect = () =>
  screen.getByLabelText(catalogText(de, "setup.connection.llm.provider")) as HTMLSelectElement;
const urlField = () =>
  screen.getByLabelText(catalogText(de, "setup.connection.llm.baseUrl")) as HTMLInputElement;
const keyField = () =>
  screen.getByLabelText(catalogText(de, "setup.connection.llm.apiKey")) as HTMLInputElement;
const modelField = () =>
  screen.getByLabelText(catalogText(de, "setup.connection.llm.model")) as HTMLInputElement;
const probeButton = () =>
  llmSection().getByRole("button", { name: catalogText(de, "setup.connection.llm.probe") }) as HTMLButtonElement;
const retryButton = () =>
  llmSection().getByRole("button", { name: catalogText(de, "setup.connection.llm.retry") });
const continueButton = () =>
  screen.getByRole("button", { name: catalogText(de, "setup.connection.continue") }) as HTMLButtonElement;
const withoutAiButton = () => screen.getByTestId("without-ai");

/** The embedding face's controls, per the fixture's ids. */
const GEMMA = "embeddinggemma-300m";
const GRANITE = "granite-embedding-278m";
const embedDownload = (id = GEMMA) =>
  screen.getByTestId(`embed-download-${id}`) as HTMLButtonElement;
const embedLicence = (id = GEMMA) => screen.getByTestId(`embed-licence-${id}`) as HTMLInputElement;
const embedProbe = (id = GEMMA) => screen.getByTestId(`embed-probe-${id}`) as HTMLButtonElement;
const endpointTab = () =>
  screen.getByRole("button", { name: catalogText(de, "setup.connection.embed.mode.endpoint") });

/** The address as the wizard's seam reads it. */
function address(router: ReturnType<typeof renderConnection>): Record<string, unknown> {
  return router.state.location.search as Record<string, unknown>;
}

beforeEach(() => {
  scriptApi();
  localStorage.clear();
  resetSecrets();
  // The German visitor: the mirror is the pre-setup record, the row holds
  // nothing yet — the page adopts it before paint, the welcome's contract.
  storePreSetupLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
  localStorage.clear();
  resetSecrets();
});

describe("the connection step — the frame", () => {
  it("renders the boards' intro, the two halves and the five-step stepper", async () => {
    renderConnection();

    expect(
      await screen.findByRole("heading", { level: 2, name: catalogText(de, "setup.connection.heroTitle") }),
    ).toBeTruthy();
    expect(screen.getByRole("heading", { name: catalogText(de, "setup.connection.llm.title") })).toBeTruthy();
    expect(screen.getByRole("heading", { name: catalogText(de, "setup.connection.embed.title") })).toBeTruthy();

    // The five steps in the shared stepper: this one is the fourth.
    const stepper = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
      "setup.wizard.step5",
    ] as const) {
      expect(stepper.textContent).toContain(catalogText(de, key));
    }
  });

  it("fills the select from the presets read and materializes the first one", async () => {
    const router = renderConnection();

    // The first preset is materialized into the address (the canon-default
    // pattern): kind, URL and suggested model ride with it, so a refresh
    // lands on the same selection. The fill itself is the wire's answer —
    // here two scripted presets stand in; the point is the fill, not the
    // count of nine.
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    expect(providerSelect().options).toHaveLength(PRESETS.length + 1);
    const own = providerSelect().options[PRESETS.length] as HTMLOptionElement;
    expect(own.value).toBe("custom");
    expect(own.text).toBe(catalogText(de, "setup.connection.llm.custom"));
    expect(urlField().value).toBe("https://api.openai.com/v1");
    expect(modelField().value).toBe("gpt-5.4");
    expect(address(router)).toMatchObject({
      preset: "openai",
      llmKind: "openai-chat",
      llmUrl: "https://api.openai.com/v1",
      llmModel: "gpt-5.4",
    });
  });

  it("drops a preset whose kind the wizard does not speak — structurally, not by cast", async () => {
    // The wire's preset kinds are data; the step's answers and the POST
    // carry the closed vocabulary (LLM_KINDS). A preset outside it never
    // reaches the select, so no kind can enter the address unfiltered.
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 200, [
          ...PRESETS,
          {
            id: "vendor-weird",
            label: "Weird",
            kind: "vendor-weird",
            base_url: "https://weird.example/v1",
            models: ["weird-1"],
            models_url: null,
            note_key: null,
            snapshot_date: "2026-12-01",
            vendor: "weird",
            model: "weird-1",
          },
        ]);
      }
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();

    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    expect(providerSelect().options).toHaveLength(PRESETS.length + 1);
    expect(
      Array.from(providerSelect().options).map((option) => option.value),
    ).not.toContain("vendor-weird");
    // The known presets keep their kinds as the wire named them.
    expect(address(router)).toMatchObject({ llmKind: "openai-chat" });
  });

  it("choosing the own entry clears the filled fields and records it as custom", async () => {
    const router = renderConnection();
    // Full-suite load (the pre-commit hook runs every file on 112 workers):
    // the three chained waits — presets, materialized entry, the own-entry
    // commit — need more headroom than the default 5s waits.
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.change(providerSelect(), { target: { value: "custom" } });
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "custom" }), {
      timeout: 10000,
    });

    expect(urlField().value).toBe("");
    expect(modelField().value).toBe("");
    await waitFor(
      () => expect(address(router)).toMatchObject({ preset: "custom", llmKind: "openai-chat" }),
      { timeout: 10000 },
    );
    expect(address(router).llmUrl).toBeUndefined();
    expect(address(router).llmModel).toBeUndefined();

    // The probe honestly refuses to run on an empty endpoint.
    expect(probeButton().hasAttribute("disabled")).toBe(true);
  });

  it("degrades to the own entry when the presets read fails — with a notice, not silence", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 500, undefined);
      }
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();

    await waitFor(
      () => expect(address(router)).toMatchObject({ preset: "custom", llmKind: "openai-chat" }),
      { timeout: 10000 },
    );
    // The select carries the own entry only — „Benutzerdefiniert" works
    // without the list; the fields stay typeable.
    expect(providerSelect().options).toHaveLength(1);
    expect(providerSelect().value).toBe("custom");
    // The failure is said, in the app's usual notice form.
    expect(screen.getByRole("alert").textContent).toBe(
      catalogText(de, "setup.connection.llm.presetsUnavailable"),
    );
  });

  it("writes the key into the secrets store and nowhere else", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.change(keyField(), { target: { value: "sk-secret-123" } });

    // The store holds it; the address — the only thing a refresh or a
    // shared link carries — never saw it.
    expect(peekSecrets().llmKey).toBe("sk-secret-123");
    expect(JSON.stringify(address(router))).not.toContain("sk-secret-123");
    expect(localStorage.getItem("sk-secret-123")).toBeNull();
  });
});

describe("the connection step — the embedding face", () => {
  it("renders the catalogue's real reads; the first entry is the preselected card", async () => {
    const router = renderConnection();

    // The preselected card: the catalogue's first (owner decision — the
    // catalogue's order is the face's), materialized into the address.
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    const group = screen.getByRole("radiogroup", { name: catalogText(de, "setup.connection.embed.title") });
    // The selection control is the card's own radio — the dot beside the
    // title, named by it — not the whole card: a radio wrapping the card
    // would nest the licence link, the acceptance checkbox and the buttons
    // inside an interactive role (axe nested-interactive). The state is
    // therefore read off the radio, the facts off the card.
    const radios = Array.from(group.querySelectorAll("input[type='radio']")) as HTMLInputElement[];
    const cards = Array.from(
      group.querySelectorAll("[data-testid^='embed-card-']"),
    ) as HTMLElement[];
    expect(radios).toHaveLength(2);
    expect(cards).toHaveLength(2);
    expect(radios[0]!.checked).toBe(true);

    // The card's facts are the wire's own: the localized label, the variant
    // line, the languages, the minimums (the formatter reproduces the
    // boards' „2,4 GB · 599 MB"), the licence link — never draft numbers.
    expect(cards[0]!.textContent).toContain("EmbeddingGemma 300M");
    expect(cards[0]!.textContent).toContain("100+ Sprachen, darunter Deutsch, Englisch, Französisch");
    expect(cards[0]!.textContent).toContain("int8 · 330 MB · 768 Dimensionen");
    expect(cards[0]!.textContent).toContain(
      t("setup.connection.embed.minimums", { ram: "2,4 GB", disk: "599 MB" }),
    );
    expect(cards[0]!.textContent).toContain(catalogText(de, "settings.ai.embedding.license.gemma"));
    // The second card waits unselected; the mode's default never reaches the
    // address (the serialize drops it).
    expect(radios[1]!.checked).toBe(false);
    expect(address(router).embedMode).toBeUndefined();
  });

  it("keeps the own endpoint usable when the catalogue read fails", async () => {
    // The read failure's notice belongs to the catalogue mode — the own
    // endpoint form is the independent way through, so a user whose endpoint
    // works can complete the step whatever the catalogue answered.
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 200, PRESETS);
      }
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 500, undefined);
      }
      throw new Error(`unexpected request: ${path}`);
    });
    renderConnection();

    // Catalogue mode: the notice says so.
    expect(await screen.findByText(catalogText(de, "setup.connection.embed.readFailed"))).toBeTruthy();

    // The own entry: the notice goes, the form is typeable and the probe
    // answers by value.
    fireEvent.click(endpointTab());
    await waitFor(
      () =>
        expect(
          document.querySelector("section[aria-labelledby='connection-embed-title']")?.textContent,
        ).toContain(catalogText(de, "setup.connection.embed.endpoint.baseUrl")),
      { timeout: 10000 },
    );
    expect(screen.queryByText(catalogText(de, "setup.connection.embed.readFailed"))).toBeNull();
    const embedUrl = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.baseUrl"),
    ) as HTMLInputElement;
    fireEvent.change(embedUrl, { target: { value: "http://127.0.0.1:11434/v1" } });
    const embedModel = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.model"),
    ) as HTMLInputElement;
    fireEvent.change(embedModel, { target: { value: "nomic-embed-text" } });
    scriptEmbedProbe({ ok: true, dim: 1024 }, ENDPOINT_EMBED_BODY);
    const probe = screen.getByTestId("embed-endpoint-probe") as HTMLButtonElement;
    await waitFor(() => expect(probe.hasAttribute("disabled")).toBe(false));
    fireEvent.click(probe);
    expect(await screen.findByText(t("setup.connection.embed.ok", { dim: 1024, ms: 186 })))
      .toBeTruthy();
  });

  it("gates the download behind the acceptance checkbox — D2's always-shown gate", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    // The checkbox always shows on a gated, selected card; until it carries
    // the tick the download is honestly disabled and says so (board 2).
    const licence = embedLicence();
    expect(licence).toBeTruthy();
    expect(embedDownload().hasAttribute("disabled")).toBe(true);
    expect(screen.getByText(catalogText(de, "setup.connection.embed.licenceHint"))).toBeTruthy();

    fireEvent.click(embedLicence());
    expect(embedDownload().hasAttribute("disabled")).toBe(false);

    // The tick is consent to one entry's terms: choosing another entry drops
    // it, and coming back starts unticked — the download waits for a fresh
    // consent instead of riding the old one to a different entry's gate.
    fireEvent.click(screen.getByTestId(`embed-card-${GRANITE}`));
    expect(screen.queryByTestId(`embed-licence-${GRANITE}`)).toBeNull();
    fireEvent.click(screen.getByTestId(`embed-card-${GEMMA}`));
    expect((embedLicence() as HTMLInputElement).checked).toBe(false);
    expect(embedDownload().hasAttribute("disabled")).toBe(true);
    fireEvent.click(embedLicence());
    expect(embedDownload().hasAttribute("disabled")).toBe(false);
  });

  it("downloads through the wizard's own door and follows the job's progress", async () => {
    let downloadAsk: unknown = null;
    let polls = 0;
    const strictDownload = strictReply(
      reply.post("/api/setup/embeddings/{entry_id}/download", 202, { job_id: "job-1" }),
      { params: { path: { entry_id: GEMMA } }, body: { accept_license: true } },
    );
    api.POST.mockImplementation((path: string, init?: { body?: unknown }) => {
      const answer = strictDownload(path, init);
      downloadAsk = init?.body;
      return answer;
    });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
      }
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 200, PRESETS);
      }
      if (path === "/api/setup/embeddings/downloads/{job_id}") {
        polls += 1;
        if (polls === 1) {
          return reply.get("/api/setup/embeddings/downloads/{job_id}", 200, {
            id: "job-1", kind: "embedding-download", status: "running", progress: 40, error: null, result: null,
          });
        }
        catalogFixture[0]!.state = "ready";
        catalogFixture[0]!.downloaded_bytes = 330_000_000;
        return reply.get("/api/setup/embeddings/downloads/{job_id}", 200, {
          id: "job-1", kind: "embedding-download", status: "done", progress: 100, error: null, result: null,
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedLicence());
    fireEvent.click(embedDownload());

    // The acceptance rode the ask (the manifest records it; the connection
    // carries no licence field of its own).
    await waitFor(() => expect(downloadAsk).toEqual({ accept_license: true }));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(202);
    // The job's progress is the card's own face: the bar, the percent, the
    // board's line (real numbers, never the draft's 124).
    await screen.findByTestId(`embed-downloading-${GEMMA}`);
    await screen.findByText(t("setup.connection.embed.progress", { done: 132, total: 330 }));

    // The job settled: the catalogue is re-asked, the card's chip tells the
    // fresh truth, and the probe unlocks.
    await screen.findByText(t("setup.connection.embed.verified", { size: "330 MB" }));
    await waitFor(() => expect(embedProbe().hasAttribute("disabled")).toBe(false));
    expect(polls).toBeGreaterThanOrEqual(2);
  });

  it("keeps the running download on its own card while the selection moves", async () => {
    // The progress is the job entry's face — its own card, its own bytes,
    // selected or not — and the other card keeps its normal states while
    // the job runs.
    api.POST.mockImplementation(
      strictReply(reply.post("/api/setup/embeddings/{entry_id}/download", 202, { job_id: "job-anchor" }), {
        params: { path: { entry_id: GEMMA } },
        body: { accept_license: true },
      }),
    );
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
      }
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 200, PRESETS);
      }
      if (path === "/api/setup/embeddings/downloads/{job_id}") {
        // Running for the test's whole budget: the face stays on the job's
        // card whatever the selection does.
        return reply.get("/api/setup/embeddings/downloads/{job_id}", 200, {
          id: "job-anchor", kind: "embedding-download", status: "running", progress: 40, error: null, result: null,
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedLicence());
    fireEvent.click(embedDownload());

    // The job runs on the gated entry; its face carries GEMMA's own bytes.
    await screen.findByTestId(`embed-downloading-${GEMMA}`);
    await screen.findByText(t("setup.connection.embed.progress", { done: 132, total: 330 }));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]!.value as { response: Response }).response.status,
    ).toBe(202);

    // The selection moves while the job runs: the downloading face stays on
    // GEMMA with its own numbers, and GRANITE keeps its normal states — its
    // own chip and its download button (closed while any job runs), no
    // progress block.
    fireEvent.click(screen.getByTestId(`embed-card-${GRANITE}`));
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GRANITE }), {
      timeout: 10000,
    });
    expect(screen.getByTestId(`embed-downloading-${GEMMA}`)).toBeTruthy();
    expect(screen.getByText(t("setup.connection.embed.progress", { done: 132, total: 330 })))
      .toBeTruthy();
    expect(screen.queryByTestId(`embed-downloading-${GRANITE}`)).toBeNull();
    expect(screen.getByText(catalogText(de, "setup.connection.embed.notDownloaded"))).toBeTruthy();
    const graniteDownload = screen.getByTestId(`embed-download-${GRANITE}`) as HTMLButtonElement;
    expect(graniteDownload.hasAttribute("disabled")).toBe(true);
  });

  it("probes the catalogue entry by value and shows the green face", async () => {
    catalogFixture[0]!.state = "ready";
    catalogFixture[0]!.license_accepted_at = "2026-12-08T00:00:00Z";
    let probeAsk: unknown = null;
    const strictProbe = strictReply(
      reply.post("/api/settings/embedding-profiles/probe", 200, {
        ok: true, dimension: 768, latency_ms: 186, error: null,
      }),
      { body: CATALOG_EMBED_BODY },
    );
    api.POST.mockImplementation((path: string, init?: { body?: unknown }) => {
      const answer = strictProbe(path, init);
      probeAsk = init?.body;
      return answer;
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedProbe());

    // The catalogue branch is exactly the id — the check is the activation's
    // own, nothing stored.
    await waitFor(() => expect(probeAsk).toEqual({ catalog_id: GEMMA }));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 })),
    ).toBeTruthy();
  });

  it("the red probe localizes the model failure behind its heading and offers the retry", async () => {
    catalogFixture[0]!.state = "ready";
    scriptEmbedProbe({ status: 422, detail: "the embedding model could not be probed" }, CATALOG_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedProbe());

    // The kernel's safe English sentence maps to a localized category; the
    // raw sentence never reaches the face.
    expect(await screen.findByText(catalogText(de, "setup.connection.embed.failed"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "errors.embeddingModelProbeFailed"))).toBeTruthy();
    expect(screen.queryByText("the embedding model could not be probed")).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    expect(screen.getByRole("button", { name: catalogText(de, "setup.connection.embed.retry") })).toBeTruthy();
  });

  it("the red catalogue probe hides unknown and foreign text behind the localized fallback", async () => {
    catalogFixture[0]!.state = "ready";
    scriptEmbedProbe({ status: 422, detail: "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18" }, CATALOG_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedProbe());

    expect(await screen.findByText(catalogText(de, "setup.connection.embed.failed"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "errors.connectionTestFailed"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    expect(document.body.textContent).not.toContain("sk-SENTINEL-KEY-18");
    expect(document.body.textContent).not.toContain("SENTINEL-PROSE-18");
  });

  it("the endpoint form probes by value and its key lives only in the store", async () => {
    scriptEmbedProbe({ ok: true, dim: 1024 }, { ...ENDPOINT_EMBED_BODY, api_key: "sk-embed-9" });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    // D4: the own entry is „Benutzerdefiniert" in both halves of this step.
    fireEvent.click(endpointTab());
    await waitFor(() =>
      expect(
        document.querySelector("section[aria-labelledby='connection-embed-title']")?.textContent,
      ).toContain("Basis-URL"),
      { timeout: 10000 },
    );
    const embedUrl = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.baseUrl"),
    ) as HTMLInputElement;
    const embedKey = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.apiKey"),
    ) as HTMLInputElement;
    const embedModel = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.model"),
    ) as HTMLInputElement;
    fireEvent.change(embedUrl, { target: { value: "http://127.0.0.1:11434/v1" } });
    fireEvent.change(embedKey, { target: { value: "sk-embed-9" } });
    fireEvent.change(embedModel, { target: { value: "nomic-embed-text" } });

    const probe = screen.getByTestId("embed-endpoint-probe") as HTMLButtonElement;
    await waitFor(() => expect(probe.hasAttribute("disabled")).toBe(false));
    fireEvent.click(probe);

    // The endpoint branch rides the form by value; the key came from the
    // store and the address never saw it.
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/settings/embedding-profiles/probe",
        expect.objectContaining({
          body: {
            kind: "openai-compatible",
            base_url: "http://127.0.0.1:11434/v1",
            api_key: "sk-embed-9",
            model: "nomic-embed-text",
            // The create schema's name gate demands a non-empty label; the
            // localized own-entry name rides as the throwaway label.
            name: catalogText(de, "setup.connection.embed.probeName"),
          },
        }),
      ),
    );
    expect(peekSecrets().embedKey).toBe("sk-embed-9");
    expect(JSON.stringify(address(router))).not.toContain("sk-embed-9");
    expect(await screen.findByText(t("setup.connection.embed.ok", { dim: 1024, ms: 186 })))
      .toBeTruthy();
  });

  it("the endpoint form's red probe localizes the embedding failure category", async () => {
    scriptEmbedProbe({ ok: false, error: "the embedding endpoint could not be reached" }, ENDPOINT_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(endpointTab());
    await waitFor(() =>
      expect(
        document.querySelector("section[aria-labelledby='connection-embed-title']")?.textContent,
      ).toContain("Basis-URL"),
      { timeout: 10000 },
    );
    fireEvent.change(
      embedSection().getByLabelText(catalogText(de, "setup.connection.embed.endpoint.baseUrl")),
      { target: { value: "http://127.0.0.1:11434/v1" } },
    );
    fireEvent.change(
      embedSection().getByLabelText(catalogText(de, "setup.connection.embed.endpoint.model")),
      { target: { value: "nomic-embed-text" } },
    );
    const probe = screen.getByTestId("embed-endpoint-probe") as HTMLButtonElement;
    await waitFor(() => expect(probe.hasAttribute("disabled")).toBe(false));
    fireEvent.click(probe);

    expect(await screen.findByText(catalogText(de, "setup.connection.embed.failed"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "errors.embeddingUnreachable"))).toBeTruthy();
    expect(screen.queryByText("the embedding endpoint could not be reached")).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
  });

  it("the ask closes the download button behind itself — a double click enqueues once", async () => {
    let downloadAsks = 0;
    // The ask is held open: the 202 lands only when the test releases it, so
    // both clicks fall inside the pre-202 window the busy flag closes — an
    // unfixed tree (no flag) answers the second click with a second ask and
    // this pin fails. The definite-assignment annotation keeps TS from
    // narrowing the variable to `null` across the mock's closure (the mock
    // assigns it before the release below runs).
    let releaseAsk!: () => void;
    const strictDownload = strictReply(
      reply.post("/api/setup/embeddings/{entry_id}/download", 202, { job_id: "job-double" }),
      { params: { path: { entry_id: GEMMA } }, body: { accept_license: true } },
    );
    api.POST.mockImplementation((path: string, init?: { body?: unknown }) => {
      const answer = strictDownload(path, init);
      downloadAsks += 1;
      return new Promise((resolve) => {
        releaseAsk = () => resolve(answer);
      });
    });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") {
        return reply.get("/api/settings/embedding-catalog", 200, catalogFixture);
      }
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings());
      }
      if (path === "/api/setup/status") {
        return reply.get("/api/setup/status", 200, { complete: false });
      }
      if (path === "/api/settings/presets") {
        return reply.get("/api/settings/presets", 200, PRESETS);
      }
      if (path === "/api/setup/embeddings/downloads/{job_id}") {
        // Running for the test's whole budget: the card keeps its
        // downloading face, the button stays closed behind the ask.
        return reply.get("/api/setup/embeddings/downloads/{job_id}", 200, {
          id: "job-double", kind: "embedding-download", status: "running", progress: 10, error: null, result: null,
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(embedLicence());
    const download = embedDownload();
    expect(download.hasAttribute("disabled")).toBe(false);

    // Both clicks land adjacently inside the held-open ask's window: on the
    // fixed tree the first click's commit swaps the footer to the
    // downloading face — the button is detached before the second click, so
    // React's root never delivers it and the queue holds one ask. On a tree
    // without the flag the button survives attached and enabled, the second
    // click enqueues again, and the pin fails.
    fireEvent.click(download);
    fireEvent.click(download);

    await waitFor(() => expect(downloadAsks).toBe(1));
    expect(api.POST).toHaveBeenCalledWith(
      "/api/setup/embeddings/{entry_id}/download",
      expect.objectContaining({ body: { accept_license: true } }),
    );

    // Release the ask: the 202 lands, the poll face takes over, the button
    // stays gone for the download's whole run.
    releaseAsk?.();
    await screen.findByTestId(`embed-downloading-${GEMMA}`);
    expect(download.isConnected).toBe(false);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(202);
  });

  it("a hand-installed ready card owes no licence gate — the probe stays open", async () => {
    // state ready with no acceptance on record: nothing to download, so no
    // checkbox and no hint stand waiting on a tick (F6); the card's probe
    // is the door and it answers.
    catalogFixture[0]!.state = "ready";
    scriptEmbedProbe({ ok: true, dim: 768 }, CATALOG_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    expect(screen.queryByTestId(`embed-licence-${GEMMA}`)).toBeNull();
    expect(screen.queryByText(catalogText(de, "setup.connection.embed.licenceHint"))).toBeNull();
    const probe = embedProbe();
    expect(probe.hasAttribute("disabled")).toBe(false);
    fireEvent.click(probe);
    expect(
      await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 })),
    ).toBeTruthy();
  });
});

describe("the connection step — the by-value probe", () => {
  it("sends kind, URL, model and the store's key, and shows the green face", async () => {
    scriptProbe({ ok: true }, { ...DEFAULT_LLM_PROBE_BODY, api_key: "sk-green-1" });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.change(keyField(), { target: { value: "sk-green-1" } });
    fireEvent.click(probeButton());

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/settings/providers/probe",
        expect.objectContaining({
          body: {
            kind: "openai-chat",
            base_url: "https://api.openai.com/v1",
            model: "gpt-5.4",
            api_key: "sk-green-1",
          },
        }),
      ),
    );
    expect(await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }))).toBeTruthy();
    // The key stayed in the store; the address never saw it.
    expect(peekSecrets().llmKey).toBe("sk-green-1");
    expect(JSON.stringify(address(router))).not.toContain("sk-green-1");
    // The LLM half is green; the embedding half is not — the gate stays shut.
    expect(continueButton().hasAttribute("disabled")).toBe(true);
    expect(screen.getByText(catalogText(de, "setup.connection.gateHint"))).toBeTruthy();
  });

  it("names a gate refusal as such — a 422 means the endpoint was never contacted", async () => {
    scriptProbeStatus(422);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(probeButton());

    // The refusal's own sentence, not the unreachable-endpoint claim: the
    // check could not run, the details are the fault.
    expect(await screen.findByText(catalogText(de, "setup.connection.llm.refused"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "setup.connection.llm.failed"))).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    // The retry stays real, the gate stays shut.
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);
  });

  it("a server fault is no refusal — a 500 speaks the failure sentence", async () => {
    scriptProbeStatus(500);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(probeButton());

    // A 500 warrants no remedy clause: the boards' failure sentence is the
    // honest fallback, retry and shut gate included.
    expect(await screen.findByText(catalogText(de, "setup.connection.llm.failed"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "setup.connection.llm.refused"))).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(500);
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);
  });

  it("shows the boards' red face with the localized timeout category and the retry", async () => {
    scriptProbe({ ok: false, error: "the provider call timed out" });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(probeButton());

    expect(await screen.findByText(catalogText(de, "setup.connection.llm.failed"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "errors.providerTimeout"))).toBeTruthy();
    expect(screen.queryByText("the provider call timed out")).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);

    // The retry asks again — same strip, a new request, a green answer.
    scriptProbe({ ok: true });
    fireEvent.click(retryButton());
    expect(await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }))).toBeTruthy();
  });

  it("hides unknown provider prose behind the localized fallback", async () => {
    scriptProbe({ ok: false, error: "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18" });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(probeButton());

    expect(await screen.findByText(catalogText(de, "setup.connection.llm.failed"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "errors.connectionTestFailed"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
    expect(document.body.textContent).not.toContain("sk-SENTINEL-KEY-18");
    expect(document.body.textContent).not.toContain("SENTINEL-PROSE-18");
    expect(retryButton()).toBeTruthy();
  });

  it("voids the green verdict the moment an input moves", async () => {
    scriptProbe({ ok: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));

    fireEvent.change(urlField(), { target: { value: "https://api.openai.com/v2" } });

    // The strip is back on the probe button; the gate's LLM half is closed.
    expect(probeButton()).toBeTruthy();
    expect(screen.queryByText(t("setup.connection.llm.ok", { ms: 214 }))).toBeNull();
    expect(address(router).llmUrl).toBe("https://api.openai.com/v2");
    expect(continueButton().hasAttribute("disabled")).toBe(true);
  });
});

describe("the connection step — the walk-back", () => {
  it("a soft walk-back asks for the key again — the store empties on remount", async () => {
    scriptProbe({ ok: true }, { ...DEFAULT_LLM_PROBE_BODY, api_key: "sk-walk-1" });
    catalogFixture[0]!.state = "ready";
    catalogFixture[0]!.license_accepted_at = "2026-12-08T00:00:00Z";
    scriptEmbedProbe({ ok: true, dim: 768 }, CATALOG_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });

    // Fill the key, probe both halves green, proceed: the store holds the
    // key and says ready while provisioning reads it.
    fireEvent.change(keyField(), { target: { value: "sk-walk-1" } });
    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));
    fireEvent.click(embedProbe());
    await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 }));
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));
    fireEvent.click(continueButton());
    expect(peekSecrets().ready).toBe(true);
    expect(peekSecrets().llmKey).toBe("sk-walk-1");

    // The walk-back the stepper's done links offer: a soft navigation — no
    // reload. Wait until the wizard has really left the step and landed on
    // the next one (React's transition keeps the old tree alive while the
    // lazy route loads — walking back inside it would visit the same,
    // still-mounted instance), then walk back to a fresh mount.
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/setup/connection"));
    await screen.findByRole("heading", { name: catalogText(de, "setup.basis.heroTitle") });
    await router.navigate({ to: "/setup/connection" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/connection"));
    await waitFor(
      () => {
        expect(peekSecrets().llmKey).toBeUndefined();
        expect(peekSecrets().ready).toBe(false);
      },
      { timeout: 10000 },
    );
    // The field and the store agree again: both empty.
    expect(keyField().value).toBe("");
  });

  it("a seeded store cannot leak into a fresh mount", async () => {
    // The reload path empties the store anyway; this pins the mount rule
    // itself — whatever a caller left behind, arriving at the step clears it.
    setSecrets({ llmKey: "sk-stale", ready: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    expect(peekSecrets().llmKey).toBeUndefined();
    expect(peekSecrets().ready).toBe(false);
    expect(keyField().value).toBe("");
  });
});

describe("the connection step — the gate", () => {
  it("opens Weiter only when both halves are green, and proceeding marks the store ready", async () => {
    scriptProbe({ ok: true });
    catalogFixture[0]!.state = "ready";
    catalogFixture[0]!.license_accepted_at = "2026-12-08T00:00:00Z";
    scriptEmbedProbe({ ok: true, dim: 768 }, CATALOG_EMBED_BODY);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });

    // Embedding green alone is not enough.
    fireEvent.click(embedProbe());
    await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 }));
    expect(continueButton().hasAttribute("disabled")).toBe(true);

    // Both green: the hint is gone, the button answers.
    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));
    expect(screen.queryByText(catalogText(de, "setup.connection.gateHint"))).toBeNull();

    fireEvent.click(continueButton());

    // The store says ready — the provisioning step may take the keys — and
    // the wizard moved on. The address it lands on carries no basis answers,
    // so the provisioning step's own guard walks it back to step one (its
    // own test file's contract); the point here is the handoff. A stale
    // „ohne KI" flag would contradict the verified connection — it is gone.
    expect(peekSecrets().ready).toBe(true);
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/setup/connection"));
    expect(api.POST).not.toHaveBeenCalledWith("/api/setup", expect.anything());
    expect(address(router)["ohne-ki"]).toBeUndefined();
  });

  it("proceeding keyed clears a stale ohne-ki flag — the exception must not ride along", async () => {
    scriptProbe({ ok: true });
    catalogFixture[0]!.state = "ready";
    catalogFixture[0]!.license_accepted_at = "2026-12-08T00:00:00Z";
    scriptEmbedProbe({ ok: true, dim: 768 }, CATALOG_EMBED_BODY);
    const router = renderConnection("/setup/connection?ohne-ki=1");
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    // Both halves green, the gate opens, the wizard proceeds keyed.
    fireEvent.click(embedProbe());
    await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 }));
    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));
    fireEvent.click(continueButton());

    // The address the provisioning step lands on carries no exception — the
    // verified connection must not be switched off by a stale flag.
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/setup/connection"));
    expect(address(router)["ohne-ki"]).toBeUndefined();
  });
});

describe("the connection step — the without-AI way", () => {
  it("the confirmation opens, the checkbox gates Weiter, and continuing records the flag", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    // Board 6's link sits at the step's bottom; it opens board 8's question.
    fireEvent.click(withoutAiButton());
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.title"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.warning"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.wayBack"))).toBeTruthy();

    // The safe answer is on; „Weiter" waits for the acknowledged checkbox.
    const weiter = screen.getByTestId("ai-off-continue") as HTMLButtonElement;
    expect(weiter.hasAttribute("disabled")).toBe(true);
    expect(screen.getByText(catalogText(de, "app.aiOff.continueHint"))).toBeTruthy();

    fireEvent.click(screen.getByTestId("ai-off-acknowledge"));
    expect(weiter.hasAttribute("disabled")).toBe(false);
    fireEvent.click(weiter);

    // The store says not ready, the flag rides the address, and the
    // provisioning step's own guard — passed because of the flag — walks the
    // answerless address back to step one. The point here is the handoff:
    // the guard did not bounce to the connection step.
    expect(peekSecrets().ready).toBe(false);
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/setup/connection"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/basis"));
    const flag = address(router)["ohne-ki"];
    expect(flag === 1 || flag === "1").toBe(true);
    expect(api.POST).not.toHaveBeenCalledWith("/api/setup", expect.anything());
  });

  it("the dialog's way back closes it and stays on the step", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    fireEvent.click(withoutAiButton());
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "app.aiOff.back") }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(router.state.location.pathname).toBe("/setup/connection");
    // The wiring hands the dialog the opener's real id: the close returned
    // the focus to the step's link (the shared component's contract, pinned
    // here at the wizard's own seam).
    expect(document.activeElement).toBe(withoutAiButton());
    // Nothing was decided: the store stays as the mount reset left it.
    expect(peekSecrets().ready).toBe(false);
  });
});

describe("Task 10 — heading ownership, shared faces and radio target (D2/D8/D3)", () => {
  it("the WizardHeader owns the one h1; the step hero stands below it as the step title", async () => {
    renderConnection();
    await screen.findByRole("heading", { level: 1, name: catalogText(de, "setup.welcome.wordmark") });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(
      screen.getByRole("heading", { level: 2, name: catalogText(de, "setup.connection.heroTitle") }),
    ).toBeTruthy();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
  });

  it("the LLM fields wear the shared control face (D8)", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });
    for (const field of [urlField(), keyField(), modelField()]) {
      expect(field.className).toContain("rounded-[var(--radius-control)]");
      expect(field.className).toContain("h-9");
    }
    expect(providerSelect().className).toContain("rounded-[var(--radius-control)]");
    expect(probeButton().className).toContain("h-9");
  });

  it("the embedding choice carries a 24px hit area on its radio (D3)", async () => {
    renderConnection();
    const choice = await screen.findByTestId(`embed-choice-${GEMMA}`);
    expect(choice.className).toContain("h-6");
    expect(choice.className).toContain("w-6");
    // Review I2: the card's licence link is a target too — 24px row.
    const card = screen.getByTestId(`embed-card-${GEMMA}`);
    const licenceLink = within(card).getByRole("link", {
      name: catalogText(de, "settings.ai.embedding.license.gemma"),
    });
    expect(licenceLink.className).toContain("min-h-6");
  });
});

describe("Task 7 pins — the three probe doors' faces, label pairs and gating", () => {
  /** The shared Button face every probe door wears in BASE (secondary md):
   *  h-9 = 36px — the rung the conversion nearest-by-row-height keeps. */
  function expectProbeFace(door: HTMLButtonElement) {
    expect(door.className).toContain("h-9 px-3.5 text-label");
    expect(door.className).toContain("border border-border bg-card");
    expect(door.className).toContain("hover:bg-soft");
    expect(door.querySelector(".animate-spin")).toBeNull();
  }

  it("the LLM probe door: secondary md face, probe/probing pair, gated on empty URL/model", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictProbe = strictReply(
      reply.post("/api/settings/providers/probe", 200, { ok: true, latency_ms: 214, error: null }),
      { body: DEFAULT_LLM_PROBE_BODY },
    );
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictProbe(path, init);
      await gate;
      return answer;
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), {
      timeout: 10000,
    });

    const idle = probeButton();
    expectProbeFace(idle);
    expect(idle.disabled).toBe(false);
    expect(idle.textContent).toContain(catalogText(de, "setup.connection.llm.probe"));

    fireEvent.click(idle);
    const busy = await screen.findByRole("button", {
      name: catalogText(de, "setup.connection.llm.probing"),
    }) as HTMLButtonElement;
    expect(busy.disabled).toBe(true);
    // Task 7 delta: the shared Button busy face — spinner leads, aria-busy.
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();

    release();
    expect(await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
  });

  it("the catalogue embed probe door: secondary md face, probe/probing pair, gated until ready", async () => {
    catalogFixture[0]!.state = "ready";
    catalogFixture[0]!.license_accepted_at = "2026-12-08T00:00:00Z";
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictProbe = strictReply(
      reply.post("/api/settings/embedding-profiles/probe", 200, {
        ok: true, dimension: 768, latency_ms: 186, error: null,
      }),
      { body: CATALOG_EMBED_BODY },
    );
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictProbe(path, init);
      await gate;
      return answer;
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    const idle = embedProbe();
    expectProbeFace(idle);
    expect(idle.disabled).toBe(false);
    expect(idle.textContent).toContain(catalogText(de, "setup.connection.embed.probe"));

    fireEvent.click(idle);
    await waitFor(() => {
      const busy = embedProbe();
      expect(busy.disabled).toBe(true);
      expect(busy.textContent).toContain(catalogText(de, "setup.connection.embed.probing"));
      // Task 7 delta: shared spinner + aria-busy while probing.
      expect(busy.getAttribute("aria-busy")).toBe("true");
      expect(busy.querySelector(".animate-spin")).not.toBeNull();
    });

    release();
    expect(
      await screen.findByText(t("setup.connection.embed.ok", { dim: 768, ms: 186 })),
    ).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
  });

  it("the endpoint embed probe door: secondary md face, probe/probing pair, gated on empty URL/model", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strictProbe = strictReply(
      reply.post("/api/settings/embedding-profiles/probe", 200, {
        ok: true, dimension: 1024, latency_ms: 186, error: null,
      }),
      { body: ENDPOINT_EMBED_BODY },
    );
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const answer = strictProbe(path, init);
      await gate;
      return answer;
    });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ catalog: GEMMA }), {
      timeout: 10000,
    });
    await screen.findByTestId(`embed-card-${GEMMA}`, undefined, { timeout: 10000 });

    fireEvent.click(endpointTab());
    await waitFor(() =>
      expect(
        document.querySelector("section[aria-labelledby='connection-embed-title']")?.textContent,
      ).toContain("Basis-URL"),
      { timeout: 10000 },
    );
    const embedUrl = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.baseUrl"),
    ) as HTMLInputElement;
    const embedModel = embedSection().getByLabelText(
      catalogText(de, "setup.connection.embed.endpoint.model"),
    ) as HTMLInputElement;
    fireEvent.change(embedUrl, { target: { value: "http://127.0.0.1:11434/v1" } });
    fireEvent.change(embedModel, { target: { value: "nomic-embed-text" } });

    const idle = screen.getByTestId("embed-endpoint-probe") as HTMLButtonElement;
    expectProbeFace(idle);
    await waitFor(() => expect(idle.disabled).toBe(false));
    expect(idle.textContent).toContain(catalogText(de, "setup.connection.embed.probe"));

    fireEvent.click(idle);
    await waitFor(() => {
      const busy = screen.getByTestId("embed-endpoint-probe") as HTMLButtonElement;
      expect(busy.disabled).toBe(true);
      expect(busy.textContent).toContain(catalogText(de, "setup.connection.embed.probing"));
      // Task 7 delta: shared spinner + aria-busy while probing.
      expect(busy.getAttribute("aria-busy")).toBe("true");
      expect(busy.querySelector(".animate-spin")).not.toBeNull();
    });

    release();
    expect(await screen.findByText(t("setup.connection.embed.ok", { dim: 1024, ms: 186 })))
      .toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
  });
});
