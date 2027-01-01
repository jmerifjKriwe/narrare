// @vitest-environment jsdom
/**
 * The Einbettung section — the third section on the AI-Regeln surface,
 * driven over its own three reads with the API client mocked at its module
 * boundary; the queries and the query client are real.
 *
 * The pins hold the board round's contract (PR 2b, owner checkpoint
 * 2026-12-06): the licence gate on a licence-accepting entry (the download
 * frees itself only with the acceptance), the verified card's one-click
 * „Aktivieren“ — and the ACTIVE entry's card showing „Aktiv“ disabled
 * instead (owner decision 3, over the main board's button), the A6 stamp
 * variants („Noch nicht geprüft“, „Nicht erreicht · vor …“), the delete
 * question and its two refusal families (the count guard, the active
 * guard), the collected re-embed with no per-document button (decision 5),
 * the probe that tests by value and never stores, and the create that
 * posts once and re-asks its read.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { components } from "@shell/lib/api/schema";
import { applyLocale } from "@shell/lib/locale";
import { queryClient, useDocumentsQuery } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { useEmbeddingActivateEntry, useEmbeddingState } from "../embeddingQuery";
import { EmbeddingSection } from "./embeddingSection";

const api = apiMock();

configure({ asyncUtilTimeout: 15_000 });
vi.setConfig({ testTimeout: 25_000 });

type CatalogEntry = components["schemas"]["CatalogEntryRead"];
type EmbeddingProfile = components["schemas"]["EmbeddingProfileRead"];
type EmbeddingState = components["schemas"]["EmbeddingStateRead"];
type DownloadJob = components["schemas"]["JobRead"];

/** The mock instance's rows — the three reads' baselines, overwritten per
 *  case. The shapes mirror the wire (the generated schema's reads). */
let catalog: CatalogEntry[];
let profiles: EmbeddingProfile[];
let embeddingState: EmbeddingState;

function entry(overrides: Partial<CatalogEntry> = {}): CatalogEntry {
  return {
    id: "gemma-test",
    dimensions: 768,
    bytes: 329_781_810,
    languages: [],
    license_id: "Gemma Terms of Use",
    license_requires_acceptance: true,
    batch_size: 4,
    state: "absent",
    downloaded_bytes: null,
    license_accepted_at: null,
    label_key: "settings.ai.embedding.catalog.embeddinggemma.name",
    languages_key: "settings.ai.embedding.catalog.embeddinggemma.languages",
    variant: "int8",
    license_key: "settings.ai.embedding.license.gemma",
    license_url: "https://example.com/gemma/terms",
    min_ram_mb: 2304,
    min_disk_mb: 571,
    ...overrides,
  };
}

function profile(overrides: Partial<EmbeddingProfile> = {}): EmbeddingProfile {
  return {
    id: "prof-1",
    name: "Lokales Modell",
    kind: "onnx",
    base_url: null,
    model: "gemma-test",
    model_revision: "abc",
    dimensions: 768,
    normalisation: "l2",
    language_range: "",
    batch_size: 4,
    is_active: true,
    license_accepted_at: "2026-12-05T10:00:00Z",
    last_checked_at: null,
    last_check_ok: null,
    embedded_documents: 36,
    has_key: false,
    api_key_hint: null,
    ...overrides,
  };
}

function freshState(overrides: Partial<EmbeddingState> = {}): EmbeddingState {
  return {
    source: "none",
    profile_id: null,
    profile_name: null,
    generation: null,
    stale_documents: 0,
    total_documents: 0,
    job: null,
    ...overrides,
  };
}

/** The one download job the section's fixed script polls; the job read
 *  refuses any other id instead of mirroring the request. */
const EXPECTED_DOWNLOAD_JOB_ID = "j-1";

/** The three reads' router: every path the section's hooks ask, answered
 *  from the baselines above. */
function scriptReads() {
  api.GET.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string> } }) => {
    if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, catalog);
    if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, profiles);
    if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
    if (path === "/api/jobs/{job_id}") {
      const jobId = init?.params?.path?.job_id;
      if (jobId !== EXPECTED_DOWNLOAD_JOB_ID) throw new Error(`unexpected job poll: ${jobId}`);
      return reply.get("/api/jobs/{job_id}", 200, {
        id: EXPECTED_DOWNLOAD_JOB_ID,
        kind: "embedding-download",
        status: "done",
        progress: 100,
        error: null,
        result: {},
      });
    }
    throw new Error(`unexpected GET: ${path}`);
  });
}

const posts = () => api.POST.mock.calls as unknown as Array<[string, { body?: Record<string, unknown> }]>;

/** The status a write mock answered at `index`, asserting it returned (not threw). */
async function returnedStatus(mock: typeof api.POST, index = 0): Promise<number> {
  const result = mock.mock.results[index];
  expect(result?.type).toBe("return");
  return ((await result!.value) as { response: Response }).response.status;
}

/** Renders and waits for the section's body: the three reads answered,
 *  the loading line retired — the cards stand before any query runs. */
async function renderSection() {
  render(
    <QueryClientProvider client={queryClient}>
      <EmbeddingSection />
    </QueryClientProvider>,
  );
  await screen.findByTestId("embedding-section");
  await waitFor(() => expect(screen.queryByTestId("embedding-loading")).toBeNull());
}

/** The confirm step: the remove click opens the alertdialog, and the write
 *  rides only its confirm answer. */
function confirmDelete() {
  fireEvent.click(
    within(screen.getByRole("alertdialog")).getByRole("button", { name: catalogText(de, "settings.ai.deleteConfirm") }),
  );
}

beforeEach(() => {
  api.GET.mockReset();
  api.POST.mockReset();
  api.PATCH.mockReset();
  api.PUT.mockReset();
  api.DELETE.mockReset();
  catalog = [entry()];
  profiles = [];
  embeddingState = freshState();
  scriptReads();
  localStorage.clear();
  queryClient.clear();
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

describe("the licence gate and the catalogue cards", () => {
  it("the licensed card's download frees itself only with the acceptance", async () => {
    await renderSection();
    await screen.findByTestId("embedding-section");
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    const checkbox = within(card).getByRole("checkbox", { name: catalogText(de, "settings.ai.embedding.catalog.acceptLicense") });
    expect((checkbox as HTMLInputElement).checked).toBe(false);
    const download = within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") });
    expect((download as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(checkbox);
    expect((download as HTMLButtonElement).disabled).toBe(false);
  });

  it("an open-licence card carries no checkbox and an enabled download", async () => {
    catalog = [entry({ id: "granite-test", license_requires_acceptance: false, license_id: "Apache-2.0", license_key: "settings.ai.embedding.license.apache", variant: "fp32", bytes: 1_121_495_276, min_ram_mb: 2560, min_disk_mb: 1326 })];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const card = screen.getByTestId("embedding-catalog-granite-test");
    expect(within(card).queryByRole("checkbox")).toBeNull();
    expect((within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("the verified card shows „Aktivieren“", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z", downloaded_bytes: 329_781_810 })];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    expect(within(card).getByText(catalogText(de, "settings.ai.embedding.catalog.verified").replace("{size}", "330 MB"))).toBeTruthy();
    expect(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") })).toBeTruthy();
    expect(within(card).queryByRole("checkbox")).toBeNull();
  });

  it("the active entry's card shows „Aktiv“, disabled — no second activation (decision 3)", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z" })];
    profiles = [profile()];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    const active = within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.active") });
    expect((active as HTMLButtonElement).disabled).toBe(true);
    expect(within(card).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") })).toBeNull();
  });

  it("an activation post rides the entry activate path and carries the localised card name", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z" })];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/activate") {
        return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 200, { profile: profile(), stale_documents: 0 }), { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(within(screen.getByTestId("embedding-catalog-gemma-test")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") }));
    await waitFor(() => expect(posts().length).toBe(1));
    const [path, init] = posts()[0]!;
    expect(path).toBe("/api/settings/embedding-catalog/{entry_id}/activate");
    expect(init?.body).toEqual({ name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") });
  });
});

describe("the A6 stamp — one check's truth, never a health badge", () => {
  beforeEach(() => {
    profiles = [profile()];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    scriptReads();
  });

  it("a never-checked row renders „Noch nicht geprüft“", async () => {
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-profile-prof-1");
    expect(within(row).getByText(catalogText(de, "settings.ai.embedding.profiles.neverChecked"))).toBeTruthy();
  });

  it("a failed test renders „Nicht erreicht“ with its time", async () => {
    profiles = [profile({ last_checked_at: new Date(Date.now() - 2 * 60_000).toISOString(), last_check_ok: false })];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-profile-prof-1");
    expect(within(row).getByText(catalogText(de, "settings.ai.embedding.profiles.lastCheckFailed").replace("{time}", "vor 2 Minuten"))).toBeTruthy();
  });

  it("a passed test renders „geprüft vor …“", async () => {
    profiles = [profile({ last_checked_at: new Date(Date.now() - 2 * 60_000).toISOString(), last_check_ok: true })];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-profile-prof-1");
    expect(within(row).getByText(catalogText(de, "settings.ai.embedding.profiles.lastChecked").replace("{time}", "vor 2 Minuten"))).toBeTruthy();
  });

  it("older than 24 h the stamp answers absolute — „geprüft am …“", async () => {
    const stamp = new Date(Date.now() - 48 * 60 * 60 * 1000);
    profiles = [profile({ last_checked_at: stamp.toISOString(), last_check_ok: true })];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-profile-prof-1");
    // The same call the stamp makes: the reader's regional absolute form.
    const expected = catalogText(de, "settings.ai.embedding.profiles.lastCheckedAt").replace(
      "{date}",
      new Intl.DateTimeFormat("de-DE", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(stamp),
    );
    expect(within(row).getByText(expected)).toBeTruthy();
  });
});

describe("the profile rows — the delete question and its refusals", () => {
  beforeEach(() => {
    profiles = [profile({ is_active: false, embedded_documents: 2 })];
    embeddingState = freshState({ source: "none" });
    scriptReads();
  });

  it("the delete asks first — the dialog names it and no DELETE rides the click", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/embedding-profiles/{profile_id}", 204, undefined), {
        params: { path: { profile_id: "prof-1" } },
        body: undefined,
      }),
    );
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(catalogText(de, "settings.ai.embedding.profiles.deleteTitle"))).toBeTruthy();
    expect(within(dialog).getByText(catalogText(de, "settings.ai.embedding.profiles.deleteBody").replace("{name}", "Lokales Modell"))).toBeTruthy();
    expect(api.DELETE).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "settings.ai.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("a count-guard 409 wears the refusal family with the number", async () => {
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 409, {
          detail: { detail: "2 documents still embed with this profile", count: 2 },
        }),
        { params: { path: { profile_id: "prof-1" } }, body: undefined },
      ),
    );
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    confirmDelete();
    const expected = catalogText(de, "settings.ai.embedding.profiles.deleteRefused")
      .replace("{count, plural, one {# eingebettetes Dokument} other {# eingebettete Dokumente}}", "2 eingebettete Dokumente");
    expect(await screen.findByText(expected)).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("the active guard 409 names the fixed sentence (owner decision 3)", async () => {
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 409, {
          detail: "the profile is active; activate another profile before deleting it",
        }),
        { params: { path: { profile_id: "prof-1" } }, body: undefined },
      ),
    );
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    confirmDelete();
    expect(await screen.findByText(catalogText(de, "settings.ai.embedding.profiles.deleteActive"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("a non-active row carries „Aktivieren“; the environment row never does", async () => {
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-profile-prof-1");
    expect(within(row).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.activate") })).toBeTruthy();
    const environment = screen.getByTestId("embedding-environment-row");
    expect(within(environment).queryByRole("button")).toBeNull();
  });

  it("a refused delete names its own row — a neighbour stays clean", async () => {
    profiles = [
      profile({ id: "prof-1", name: "Erstes", embedded_documents: 2, is_active: false }),
      profile({ id: "prof-2", name: "Zweites", embedded_documents: 0, is_active: false }),
    ];
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 409, {
          detail: { detail: "2 documents still embed with this profile", count: 2 },
        }),
        { params: { path: { profile_id: "prof-1" } }, body: undefined },
      ),
    );
    await renderSection();
    const first = screen.getByTestId("embedding-profile-prof-1");
    const second = screen.getByTestId("embedding-profile-prof-2");
    fireEvent.click(within(first).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    confirmDelete();
    const expected = catalogText(de, "settings.ai.embedding.profiles.deleteRefused")
      .replace("{count, plural, one {# eingebettetes Dokument} other {# eingebettete Dokumente}}", "2 eingebettete Dokumente");
    // The asking row carries the refusal; the neighbour renders neither the
    // sentence nor any alert of its own.
    expect(await within(first).findByText(expected)).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(within(second).queryByText(expected)).toBeNull();
    expect(within(second).queryByRole("alert")).toBeNull();
  });

  it("a landed delete removes the row and re-asks the family", async () => {
    profiles = [profile({ id: "prof-1", is_active: false, embedded_documents: 0 })];
    embeddingState = freshState({ source: "none" });
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/settings/embedding-profiles/{profile_id}", 204, undefined), {
        params: { path: { profile_id: "prof-1" } },
        body: undefined,
      }),
    );
    await renderSection();
    fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    // The read's next answer is pre-scripted: the write's invalidation
    // refetch is what the pin asserts on, and it outruns a later assignment.
    profiles = [];
    confirmDelete();
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByTestId("embedding-profile-prof-1")).toBeNull());
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("the other delete families wear their localized names — never the active sentence", async () => {
    // 404 the gone profile, 503 the key store, the FK backstop's countless
    // 409 object: each its own family, the active guard's fixed sentence
    // reserved for the plain-string 409 that actually is it.
    const families = [
      [
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 404, { detail: "profile not found" }),
        catalogText(de, "errors.notFound"),
      ],
      [
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 503, { detail: "the key store refused" }),
        catalogText(de, "errors.server"),
      ],
      [
        reply.delete("/api/settings/embedding-profiles/{profile_id}", 409, {
          detail: { detail: "the profile still embeds documents (the database refused the delete)" },
        }),
        catalogText(de, "errors.refused"),
      ],
    ] as const;
    profiles = [profile({ id: "prof-1", is_active: false, embedded_documents: 0 })];
    embeddingState = freshState({ source: "none" });
    await renderSection();
    for (const [answer, expected] of families) {
      api.DELETE.mockImplementation(
        strictReply(answer, { params: { path: { profile_id: "prof-1" } }, body: undefined }),
      );
      fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
      confirmDelete();
      await waitFor(() => expect(screen.getByTestId("embedding-delete-refusal").textContent).toBe(expected));
      const result = api.DELETE.mock.results[api.DELETE.mock.results.length - 1];
      expect(result?.type).toBe("return");
      expect((result!.value as { response: Response }).response.status).toBe(
        (answer as { response: Response }).response.status,
      );
      expect(screen.getByTestId("embedding-delete-refusal").textContent).not.toContain(
        catalogText(de, "settings.ai.embedding.profiles.deleteActive"),
      );
    }
  });

  it("an active profile's failed test answers on ONE surface — the card's", async () => {
    profiles = [profile({ last_checked_at: null, last_check_ok: null })];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        return strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 404, { detail: "profile not found" }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    fireEvent.click(screen.getByTestId("embedding-active-test"));
    const card = await screen.findByTestId("embedding-active-card");
    const face = within(card).getByTestId("embedding-test-refusal");
    expect(face.textContent).toBe(catalogText(de, "errors.notFound"));
    // The row mirrors the same profile — the keyed surface keeps the
    // section at exactly one alert for the one failed action.
    const row = screen.getByTestId("embedding-profile-prof-1");
    expect(within(row).queryByTestId("embedding-test-refusal")).toBeNull();
    expect(within(screen.getByTestId("embedding-section")).getAllByRole("alert")).toHaveLength(1);
    expect(api.POST.mock.calls[0]![1]).toEqual({ params: { path: { profile_id: "prof-1" } } });
    expect(await returnedStatus(api.POST)).toBe(404);
  });

  it("a refused row test wears the notice form on the row that asked", async () => {
    profiles = [
      profile({ id: "prof-1", is_active: false, last_checked_at: null, last_check_ok: null }),
      profile({ id: "prof-2", name: "Zweites", is_active: false, last_checked_at: null, last_check_ok: null }),
    ];
    embeddingState = freshState({ source: "none" });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        return strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 404, { detail: "profile not found" }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const row = screen.getByTestId("embedding-profile-prof-1");
    fireEvent.click(within(row).getByTestId("embedding-test-prof-1"));
    const face = await within(row).findByTestId("embedding-test-refusal");
    expect(face.textContent).toBe(catalogText(de, "errors.notFound"));
    // The neighbour carries no refusal of its own.
    expect(within(screen.getByTestId("embedding-profile-prof-2")).queryByTestId("embedding-test-refusal")).toBeNull();
    expect(api.POST.mock.calls[0]![1]).toEqual({ params: { path: { profile_id: "prof-1" } } });
    expect(await returnedStatus(api.POST)).toBe(404);
  });
});

describe("the stale and job faces — the one collected ask", () => {
  it("stale documents stand on the warning card with the one re-embed button — never a per-document control", async () => {
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", stale_documents: 36, total_documents: 36 });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    await screen.findByTestId("embedding-section");
    const stale = screen.getByTestId("embedding-stale");
    expect(stale.textContent).toContain("Das Einbettungsprofil hat gewechselt.");
    const buttons = within(stale).getAllByRole("button", { name: "Neu einbetten (36)" });
    expect(buttons.length).toBe(1);
    // No per-document button anywhere in the section (decision 5).
    expect(within(screen.getByTestId("embedding-section")).queryAllByTestId("embedding-document-row")).toHaveLength(0);
  });

  it("a re-embed click posts once to the sources page's own endpoint", async () => {
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", stale_documents: 36, total_documents: 36 });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/reembed") return strictReply(reply.post("/api/knowledge/reembed", 202, { job_id: "j-1" }), { body: undefined })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(screen.getByRole("button", { name: "Neu einbetten (36)" }));
    await waitFor(() => expect(posts().length).toBe(1));
    expect(posts()[0]![0]).toBe("/api/knowledge/reembed");
    expect(api.POST.mock.calls[0]![1]?.body).toBeUndefined();
    expect(await returnedStatus(api.POST)).toBe(202);
  });

  it("a refused re-embed wears the notice form — the coded 409 is not a dead click", async () => {
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", stale_documents: 36, total_documents: 36 });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/reembed") {
        return strictReply(reply.post("/api/knowledge/reembed", 409, {
          detail: { code: "job-lane-busy", job_id: "j-9" },
        }), { body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    await screen.findByTestId("embedding-section");
    fireEvent.click(screen.getByRole("button", { name: "Neu einbetten (36)" }));
    await waitFor(() => expect(posts().length).toBe(1));
    // The face names the code's own sentence — the wire's English stays out,
    // the same nameRefusal the sources page feeds.
    const face = await screen.findByTestId("embedding-reembed-refusal");
    expect(face.textContent).toBe(catalogText(de, "errors.jobLaneBusy"));
    expect(api.POST.mock.calls[0]![1]?.body).toBeUndefined();
    expect(await returnedStatus(api.POST)).toBe(409);
  });

  it("no stale card stands while nothing is stale", async () => {
    await renderSection();
    await screen.findByTestId("embedding-section");
    expect(screen.queryByTestId("embedding-stale")).toBeNull();
  });
});

describe("the endpoint form — probe by value, create once", () => {
  function fillForm() {
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.name")} *`), { target: { value: "Lokaler Ollama-Server" } });
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.baseUrl")} *`), { target: { value: "http://127.0.0.1:11434/v1" } });
    fireEvent.change(screen.getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.model")} *`), { target: { value: "nomic-embed-text" } });
  }

  it("the probe tests by value: the probe path only, no profile POST", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/probe") {
        return strictReply(reply.post("/api/settings/embedding-profiles/probe", 200, { ok: true, dimension: 768, latency_ms: 240, error: null }), { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    await screen.findByTestId("embedding-section");
    fillForm();
    fireEvent.click(screen.getByTestId("endpoint-probe"));
    await waitFor(() => expect(posts().length).toBe(1));
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-profiles/probe", { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } });
    expect(posts()[0]![0]).toBe("/api/settings/embedding-profiles/probe");
    expect(screen.getByTestId("endpoint-probe-result").textContent).toContain(catalogText(de, "settings.ai.embedding.profiles.reached"));
    expect(posts().some(([path]) => path === "/api/settings/embedding-profiles")).toBe(false);
  });

  it("a create posts once and the profiles read re-asks (the invalidation)", async () => {
    const created = profile({ id: "prof-9", name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", model: "nomic-embed-text", is_active: false, embedded_documents: 0 });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles") return strictReply(reply.post("/api/settings/embedding-profiles", 201, created), { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    await screen.findByTestId("embedding-section");
    const asksBefore = api.GET.mock.calls.filter(([path]) => path === "/api/settings/embedding-profiles").length;
    fillForm();
    fireEvent.click(screen.getByTestId("endpoint-submit"));
    await waitFor(() => expect(posts().filter(([path]) => path === "/api/settings/embedding-profiles")).toHaveLength(1));
    const [_path, init] = posts().find(([callPath]) => callPath === "/api/settings/embedding-profiles") as [
      string,
      { body: Record<string, unknown> },
    ];
    expect(init.body).toEqual({
      name: "Lokaler Ollama-Server",
      kind: "openai-compatible",
      base_url: "http://127.0.0.1:11434/v1",
      api_key: "",
      model: "nomic-embed-text",
      dimensions: null,
    });
    // The write invalidates the three keys plus the driver read: the
    // profiles read is re-asked by its live observer.
    await waitFor(() => expect(
      api.GET.mock.calls.filter(([callPath]) => callPath === "/api/settings/embedding-profiles").length,
    ).toBeGreaterThan(asksBefore));
  });

  it("Task 6 delta pins: endpoint pair rides xs (row 27.94px -> 28px; submit 25.94px -> 28px), busy words + spinner + aria-busy", async () => {
    let releaseProbe: () => void = () => {};
    const probeGate = new Promise<void>((resolve) => {
      releaseProbe = resolve;
    });
    let releaseCreate: () => void = () => {};
    const createGate = new Promise<void>((resolve) => {
      releaseCreate = resolve;
    });
    const created = profile({ id: "prof-9", name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", model: "nomic-embed-text", is_active: false, embedded_documents: 0 });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/probe") {
        const answer = strictReply(reply.post("/api/settings/embedding-profiles/probe", 200, { ok: true, dimension: 768, latency_ms: 240, error: null }), { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } })(path, init);
        await probeGate;
        return answer;
      }
      if (path === "/api/settings/embedding-profiles") {
        const answer = strictReply(reply.post("/api/settings/embedding-profiles", 201, created), { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } })(path, init);
        await createGate;
        return answer;
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    await screen.findByTestId("embedding-section");
    const probeDoor = screen.getByTestId("endpoint-probe") as HTMLButtonElement;
    expect(probeDoor.className).toContain("border-border bg-card");
    expect(probeDoor.className).toContain("h-7 px-2.5 text-meta");
    expect(probeDoor.disabled).toBe(false);
    const submitDoor = screen.getByTestId("endpoint-submit") as HTMLButtonElement;
    expect(submitDoor.className).toContain("bg-primary");
    expect(submitDoor.className).toContain("hover:bg-primary/90");
    expect(submitDoor.className).toContain("h-7 px-2.5 text-meta");
    expect(submitDoor.disabled).toBe(false);
    fillForm();
    fireEvent.click(probeDoor);
    const busyProbe = await screen.findByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.testing") });
    expect((busyProbe as HTMLButtonElement).disabled).toBe(true);
    expect(busyProbe.getAttribute("aria-busy")).toBe("true");
    expect(busyProbe.querySelector(".animate-spin")).not.toBeNull();
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-profiles/probe", { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } });
    releaseProbe();
    await screen.findByTestId("endpoint-probe-result");
    expect(await returnedStatus(api.POST, 0)).toBe(200);
    fireEvent.click(submitDoor);
    const busySubmit = await screen.findByRole("button", { name: catalogText(de, "settings.saving") });
    expect((busySubmit as HTMLButtonElement).disabled).toBe(true);
    expect(busySubmit.getAttribute("aria-busy")).toBe("true");
    expect(busySubmit.querySelector(".animate-spin")).not.toBeNull();
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-profiles", { body: { name: "Lokaler Ollama-Server", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "", model: "nomic-embed-text", dimensions: null } });
    releaseCreate();
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.saving"))).toBeNull());
    expect(await returnedStatus(api.POST, 1)).toBe(201);
  });
});

describe("the active faces", () => {
  it("no profile and no environment: the honest empty card", async () => {
    await renderSection();
    await screen.findByTestId("embedding-section");
    expect(screen.getByTestId("embedding-active-none").textContent).toContain(catalogText(de, "settings.ai.embedding.active.none"));
    expect(screen.getByTestId("embedding-active-none").textContent).toContain(catalogText(de, "settings.ai.embedding.active.noneBody"));
  });

  it("the environment serving: the read-only card and the row's „Nicht in Benutzung“ once a profile is active", async () => {
    embeddingState = freshState({ source: "environment" });
    profiles = [profile()];
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    expect(screen.getByTestId("embedding-active-environment").textContent).toContain(catalogText(de, "settings.ai.embedding.active.environmentNote"));
    const row = screen.getByTestId("embedding-environment-row");
    expect(within(row).getByText(catalogText(de, "settings.ai.embedding.profiles.environmentUnused"))).toBeTruthy();
  });

  it("the environment without a profile: no „Nicht in Benutzung“ — it serves", async () => {
    embeddingState = freshState({ source: "environment" });
    scriptReads();
    await renderSection();
    await screen.findByTestId("embedding-section");
    const row = screen.getByTestId("embedding-environment-row");
    expect(within(row).queryByText(catalogText(de, "settings.ai.embedding.profiles.environmentUnused"))).toBeNull();
  });
});

describe("the state read's poll — the job face progresses in place", () => {
  /** renderHook needs the provider; the queries and query client are real,
   *  exactly as in the section renders above. */
  function renderState() {
    return renderHook(() => useEmbeddingState(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
      ),
    });
  }

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("a running re-embed re-asks a second by second; a settled row retires the poll", async () => {
    // The wire carries a running job — the face that must not freeze.
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 24,
      total_documents: 36,
      job: { id: "j-1", status: "running", progress: 33, error: null, total_documents: 36 },
    });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    const asks = () => api.GET.mock.calls.filter(([path]) => path === "/api/knowledge/embedding").length;

    const { result } = renderState();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(asks()).toBeGreaterThanOrEqual(1);
    expect(result.current.data?.job?.status).toBe("running");

    // The interval is armed: one tick asks the read again.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    const asksWhileRunning = asks();
    expect(asksWhileRunning).toBeGreaterThan(1);

    // The job settles on the wire: the settle tick's refetch answers done,
    // and the poll's own next answer disarms it — the commit lands on the
    // following act boundary, so this block is both flush and proof.
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 0,
      total_documents: 36,
      job: { id: "j-1", status: "done", progress: 100, error: null, total_documents: 36 },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(asks()).toBeGreaterThan(asksWhileRunning);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.data?.job?.status).toBe("done");
    const asksAfterSettle = asks();

    // No timer outlives the answer: five quiet seconds ask nothing.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(asks()).toBe(asksAfterSettle);
  });

  it("a read without a job never arms the poll", async () => {
    embeddingState = freshState({ source: "none" });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    const asks = () => api.GET.mock.calls.filter(([path]) => path === "/api/knowledge/embedding").length;
    renderState();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const asksOnMount = asks();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(asks()).toBe(asksOnMount);
  });
});

describe("the download ask and its poll — the card's own story", () => {
  /** The four reads' router with the jobs read answering from a mutable
   *  row, so a test flips the job's fate mid-flight. */
  function scriptWithJob(jobAnswer: () => DownloadJob, expectedJobId = EXPECTED_DOWNLOAD_JOB_ID) {
    api.GET.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, catalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, profiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      if (path === "/api/jobs/{job_id}") {
        const answer = jobAnswer();
        if (answer.id !== expectedJobId) throw new Error(`unexpected job answer id: ${answer.id}`);
        return strictReply(reply.get("/api/jobs/{job_id}", 200, answer), {
          params: { path: { job_id: expectedJobId } },
        })(path, init);
      }
      throw new Error(`unexpected GET: ${path}`);
    });
  }

  it("the ask arms the poll and the settled job flips the card to verified", async () => {
    catalog = [entry()];
    let job: DownloadJob = { id: "j-1", kind: "embedding-download", status: "running", progress: 40, error: null, result: {} };
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/download") return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/download", 202, { job_id: "j-1" }), { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: true } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptWithJob(() => job);
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("checkbox", { name: catalogText(de, "settings.ai.embedding.catalog.acceptLicense") }));
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-catalog/{entry_id}/download", { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: true } }));
    expect(await returnedStatus(api.POST)).toBe(202);

    // While the job runs, the card IS downloading: the state line and the
    // percent stand (the spinner rides the pending ask).
    const busy = await screen.findByTestId("embedding-downloading-gemma-test");
    expect(busy.textContent).toContain(catalogText(de, "settings.ai.embedding.catalog.downloading"));
    await waitFor(() => expect(busy.textContent).toContain("40 %"));
    // The poll asked the fixed job id and answered 200 with that job.
    const pollIndex = api.GET.mock.calls.findIndex(([path]) => path === "/api/jobs/{job_id}");
    expect(pollIndex).toBeGreaterThanOrEqual(0);
    expect(api.GET.mock.calls[pollIndex]).toEqual([
      "/api/jobs/{job_id}",
      { params: { path: { job_id: EXPECTED_DOWNLOAD_JOB_ID } } },
    ]);
    expect(await returnedStatus(api.GET, pollIndex)).toBe(200);

    // The job settles and the catalog re-asks ready: the card flips.
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z", downloaded_bytes: 329_781_810 })];
    job = { ...job, status: "done", progress: 100 };
    await waitFor(() => expect(within(card).getByText(/Verifiziert/)).toBeTruthy());
    expect(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") })).toBeTruthy();
    expect(screen.queryByTestId("embedding-downloading-gemma-test")).toBeNull();
    // The settled ask re-asked the listing (the write's settle and the
    // effect's invalidation), never a stale absent face.
    expect(api.GET.mock.calls.filter(([path]) => path === "/api/settings/embedding-catalog").length).toBeGreaterThan(1);
  });

  it("a failed job turns the card to „Fehlgeschlagen“ with „Erneut versuchen“", async () => {
    catalog = [entry()];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/download") return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/download", 202, { job_id: "j-1" }), { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: true } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptWithJob(() => ({ id: "j-1", kind: "embedding-download", status: "failed", progress: 60, error: "checksum mismatch", result: {} }));
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("checkbox", { name: catalogText(de, "settings.ai.embedding.catalog.acceptLicense") }));
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-catalog/{entry_id}/download", { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: true } }));
    expect(await returnedStatus(api.POST)).toBe(202);
    await screen.findByTestId("embedding-downloading-gemma-test");
    expect(await within(card).findByText(catalogText(de, "settings.ai.embedding.catalog.failed"))).toBeTruthy();
    expect(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.retry") })).toBeTruthy();
    expect(screen.queryByTestId("embedding-downloading-gemma-test")).toBeNull();
  });

  it("a refused download names itself in the usual notice form", async () => {
    catalog = [entry({ license_requires_acceptance: false, license_id: "Apache-2.0", license_key: "settings.ai.embedding.license.apache" })];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/download") {
        return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/download", 409, { detail: { code: "job-lane-busy", job_id: "j-9" } }), { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: false } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptWithJob(() => ({ id: "j-1", kind: "embedding-download", status: "done", progress: 100, error: null, result: {} }));
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-catalog/{entry_id}/download", { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: false } }));
    // The code's own sentence, the wire's English out — a dead click is not
    // an answer, the same rule the collected re-embed ask obeys.
    const face = await screen.findByTestId("embedding-download-refusal-gemma-test");
    expect(face.textContent).toBe(catalogText(de, "errors.jobLaneBusy"));
    expect(screen.queryByTestId("embedding-downloading-gemma-test")).toBeNull();
  });

  it("a job read that answers nothing keeps the ask honest — downloading stands", async () => {
    catalog = [entry({ license_requires_acceptance: false })];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/download") return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/download", 202, { job_id: "j-1" }), { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: false } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, catalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, profiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      if (path === "/api/jobs/{job_id}")
        return reply.get("/api/jobs/{job_id}", 422, {
          detail: [{ loc: ["path", "job_id"], msg: "job unavailable", type: "value_error" }],
        });
      throw new Error(`unexpected GET: ${path}`);
    });
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.download") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-catalog/{entry_id}/download", { params: { path: { entry_id: "gemma-test" } }, body: { accept_license: false } }));
    expect(await returnedStatus(api.POST)).toBe(202);
    await screen.findByTestId("embedding-downloading-gemma-test");
    // The ask is outstanding and the card says so — no invented state, no
    // verified claim the poll never delivered.
    await waitFor(() => expect(api.GET.mock.calls.some(([path]) => path === "/api/jobs/{job_id}")).toBe(true));
    const pollIndex = api.GET.mock.calls.findIndex(([path]) => path === "/api/jobs/{job_id}");
    expect(api.GET.mock.calls[pollIndex]).toEqual([
      "/api/jobs/{job_id}",
      { params: { path: { job_id: EXPECTED_DOWNLOAD_JOB_ID } } },
    ]);
    expect(screen.getByTestId("embedding-downloading-gemma-test")).toBeTruthy();
    expect(within(card).queryByText(/Verifiziert/)).toBeNull();
  });
});

describe("the rows' asks — test, flip, and the family's re-asks", () => {
  const patches = () => api.PATCH.mock.calls as unknown as Array<[string, { body?: Record<string, unknown> }]>;

  it("the row's test stamps, the flip activates, both re-ask the family", async () => {
    // The reads answer what the asks will land: the stamp and the flip are
    // pre-scripted, because the writes' invalidation refetch is what the
    // pins assert on.
    profiles = [profile({ id: "prof-1", is_active: false, last_checked_at: new Date(Date.now() - 60_000).toISOString(), last_check_ok: true })];
    embeddingState = freshState({ source: "none" });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        return strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 200, { ok: true, dimension: 768, latency_ms: 120, error: null }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}") {
        return strictReply(reply.patch("/api/settings/embedding-profiles/{profile_id}", 200, profile({ id: "prof-1", is_active: true })), { params: { path: { profile_id: "prof-1" } }, body: { is_active: true } })(path, init);
      }
      throw new Error(`unexpected PATCH: ${path}`);
    });
    await renderSection();
    const row = screen.getByTestId("embedding-profile-prof-1");

    // The stamp: the ask lands, the invalidated read answers it stamped.
    fireEvent.click(within(row).getByTestId("embedding-test-prof-1"));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/settings/embedding-profiles/{profile_id}/test")).toBe(true));
    await waitFor(() => expect(within(row).getByText(/geprüft vor/)).toBeTruthy());

    // The flip: the PATCH carries ONLY the activity change — an explicitly
    // supplied api_key (even empty) rides model_fields_set and an onnx
    // profile's snapshot gate refuses it. The body expectation is the pin.
    profiles = [profile({ id: "prof-1", is_active: true, last_checked_at: new Date(Date.now() - 60_000).toISOString(), last_check_ok: true })];
    fireEvent.click(within(row).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.activate") }));
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![0]).toBe("/api/settings/embedding-profiles/{profile_id}");
    expect(patches()[0]![1]?.body).toEqual({ is_active: true });
    await waitFor(() => expect(within(row).getByText(catalogText(de, "settings.ai.embedding.profiles.active"))).toBeTruthy());
    expect(within(screen.getByTestId("embedding-environment-row")).getByText(catalogText(de, "settings.ai.embedding.profiles.environmentUnused"))).toBeTruthy();
  });

  it("the active card's test stamps beside it", async () => {
    profiles = [profile({ last_checked_at: new Date(Date.now() - 60_000).toISOString(), last_check_ok: true })];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        return strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 200, { ok: true, dimension: 768, latency_ms: 90, error: null }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    fireEvent.click(screen.getByTestId("embedding-active-test"));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/settings/embedding-profiles/{profile_id}/test")).toBe(true));
    await waitFor(() => expect(screen.getByTestId("embedding-active-card").textContent).toContain("geprüft vor"));
  });

  it("a refused activation wears the section's notice form — localized, no internal text", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z" })];
    let refusal:
      | ReturnType<typeof reply.post<"/api/settings/embedding-catalog/{entry_id}/activate", 409>>
      | ReturnType<typeof reply.post<"/api/settings/embedding-catalog/{entry_id}/activate", 404>> =
      // The not-ready 409's object detail: the wire's English never speaks.
      reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 409, {
        detail: {
          detail: "entry gemma-test is partial, not ready: onnx/model_quantized.onnx missing",
          state: "partial",
          problems: ["onnx/model_quantized.onnx missing"],
        },
      });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/activate") return strictReply(refusal, { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") }));
    const face = await screen.findByTestId("embedding-activation-refusal");
    expect(face.textContent).toBe(catalogText(de, "errors.refused"));
    expect(face.textContent).not.toContain("not ready");
    expect(face.textContent).not.toContain("embedding activation refused");

    // The unknown-entry 404 names the not-found family, the wire's English
    // with it out of the face.
    refusal = reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 404, {
      detail: "the catalog carries no entry named gemma-test",
    });
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") }));
    await waitFor(() => expect(screen.getByTestId("embedding-activation-refusal").textContent).toBe(catalogText(de, "errors.notFound")));
    expect(screen.getByTestId("embedding-activation-refusal").textContent).not.toContain("carries no entry");
  });

  it("a profile activation conflict names itself and frees the button", async () => {
    profiles = [profile({ id: "prof-1", is_active: false, embedded_documents: 0 })];
    embeddingState = freshState({ source: "none" });
    const sentence = "another profile was activated at the same moment; reload and retry";
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}") {
        return strictReply(reply.patch("/api/settings/embedding-profiles/{profile_id}", 409, { detail: sentence }), { params: { path: { profile_id: "prof-1" } }, body: { is_active: true } })(path, init);
      }
      throw new Error(`unexpected PATCH: ${path}`);
    });
    await renderSection();
    const row = screen.getByTestId("embedding-profile-prof-1");
    const door = within(row).getByTestId("embedding-profile-activate-prof-1") as HTMLButtonElement;
    fireEvent.click(door);
    const face = await screen.findByTestId("embedding-activation-refusal");
    expect(face.textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.activateConflict"));
    expect(face.textContent).not.toContain(sentence);
    await waitFor(() => expect(within(row).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activating") })).toBeNull());
    const idle = within(row).getByTestId("embedding-profile-activate-prof-1") as HTMLButtonElement;
    expect(idle.disabled).toBe(false);
    expect(idle.getAttribute("aria-busy")).toBeNull();
    expect(idle.textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.activate"));
  });

  it("a new activation ask retires the standing refusal", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z" })];
    let refuse = true;
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/activate") {
        if (refuse) {
          return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 409, {
            detail: {
              detail: "entry gemma-test is partial, not ready",
              state: "partial",
              problems: ["onnx/model_quantized.onnx missing"],
            },
          }), { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } })(path, init);
        }
        return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 200, { profile: profile(), stale_documents: 0 }), { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") }));
    expect(await screen.findByTestId("embedding-activation-refusal")).toBeTruthy();

    // The second ask lands: the refusal retires — it named THE attempt.
    refuse = false;
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activate") }));
    await waitFor(() => expect(screen.queryByTestId("embedding-activation-refusal")).toBeNull());
  });
});

describe("the form's optional fields and the section's retry", () => {
  it("the optional key and dimensions ride the create body", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles") return strictReply(reply.post("/api/settings/embedding-profiles", 201, profile({ id: "prof-9", name: "Mit allem" })), { body: { name: "Mit allem", kind: "openai-compatible", base_url: "http://127.0.0.1:11434/v1", api_key: "sk-secret-1", model: "nomic-embed-text", dimensions: 384 } })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const form = screen.getByTestId("embedding-endpoint-form");
    fireEvent.change(within(form).getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.name")} *`), { target: { value: "Mit allem" } });
    fireEvent.change(within(form).getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.baseUrl")} *`), { target: { value: "http://127.0.0.1:11434/v1" } });
    fireEvent.change(within(form).getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.model")} *`), { target: { value: "nomic-embed-text" } });
    // The key hint is the input's own described-by: the association rides
    // the id, not the (moved) label wrap.
    const keyInput = within(form).getByLabelText(catalogText(de, "settings.ai.embedding.endpoint.apiKey"));
    expect(keyInput.getAttribute("aria-describedby")).toBe("embedding-endpoint-api-key-hint");
    expect(document.getElementById("embedding-endpoint-api-key-hint")?.textContent).toBe(
      catalogText(de, "settings.ai.embedding.endpoint.apiKeyHint"),
    );
    fireEvent.change(keyInput, { target: { value: "sk-secret-1" } });
    fireEvent.change(within(form).getByLabelText(catalogText(de, "settings.ai.embedding.endpoint.dimensions")), { target: { value: "384" } });
    fireEvent.click(within(form).getByTestId("endpoint-submit"));
    await waitFor(() => expect(posts().length).toBe(1));
    expect(posts()[0]![1]?.body).toEqual({
      name: "Mit allem",
      kind: "openai-compatible",
      base_url: "http://127.0.0.1:11434/v1",
      api_key: "sk-secret-1",
      model: "nomic-embed-text",
      dimensions: 384,
    });
  });

  it("the section's error face re-asks its own failed reads", async () => {
    let fail = true;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") {
        if (fail) return reply.get("/api/settings/embedding-catalog", 500, undefined);
        return reply.get("/api/settings/embedding-catalog", 200, catalog);
      }
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, profiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      throw new Error(`unexpected GET: ${path}`);
    });
    await renderSection();
    const errorFace = await screen.findByTestId("embedding-error");
    fail = false;
    fireEvent.click(within(errorFace).getByRole("button", { name: catalogText(de, "settings.retry") }));
    expect(await screen.findByTestId("embedding-active-none")).toBeTruthy();
    expect(screen.queryByTestId("embedding-error")).toBeNull();
  });

  it("the stopped face's „Erneut starten“ re-asks the corpus move", async () => {
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 24,
      total_documents: 36,
      job: { id: "j-2", status: "failed", progress: 33, error: "the active generation changed", total_documents: 36 },
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/reembed") return strictReply(reply.post("/api/knowledge/reembed", 202, { job_id: "j-3" }), { body: undefined })(path, init);
      throw new Error(`unexpected POST: ${path}`);
    });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    fireEvent.click(screen.getByTestId("embedding-restart"));
    await waitFor(() => expect(posts().some(([path]) => path === "/api/knowledge/reembed")).toBe(true));
    const restartIndex = api.POST.mock.calls.findIndex(([path]) => path === "/api/knowledge/reembed");
    expect(restartIndex).toBeGreaterThanOrEqual(0);
    expect(posts()[restartIndex]![1]?.body).toBeUndefined();
    expect(await returnedStatus(api.POST, restartIndex)).toBe(202);
    expect(posts().filter(([path]) => path === "/api/knowledge/reembed")).toHaveLength(1);
  });

  it("cancelling the delete question writes nothing and closes", async () => {
    profiles = [profile({ is_active: false, embedded_documents: 2 })];
    embeddingState = freshState({ source: "none" });
    scriptReads();
    await renderSection();
    fireEvent.click(within(screen.getByTestId("embedding-profile-prof-1")).getByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.delete") }));
    await screen.findByRole("alertdialog");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
  });
});

describe("the activation moves the corpus's caches too", () => {
  function QueryWrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  }

  /** One probe for two consumers: the activation mutation and a live
   *  observer of the documents key the sources page reads. */
  function useActivationProbe() {
    const activate = useEmbeddingActivateEntry();
    const documents = useDocumentsQuery();
    return { activate, documents };
  }

  it("a landed activation re-asks the documents cache", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z" })];
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings/embedding-catalog") return reply.get("/api/settings/embedding-catalog", 200, catalog);
      if (path === "/api/settings/embedding-profiles") return reply.get("/api/settings/embedding-profiles", 200, profiles);
      if (path === "/api/knowledge/embedding") return reply.get("/api/knowledge/embedding", 200, embeddingState);
      if (path === "/api/knowledge/documents") return reply.get("/api/knowledge/documents", 200, []);
      throw new Error(`unexpected GET: ${path}`);
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/activate") {
        return strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 200, { profile: profile(), stale_documents: 0 }), { params: { path: { entry_id: "gemma-test" } }, body: { name: "Lokales Modell" } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    const { result } = renderHook(() => useActivationProbe(), { wrapper: QueryWrapper });
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    const documentAsks = () => api.GET.mock.calls.filter(([path]) => path === "/api/knowledge/documents").length;
    const asksBefore = documentAsks();

    act(() => {
      result.current.activate.mutate({ entryId: "gemma-test", name: "Lokales Modell" });
    });
    await waitFor(() => expect(result.current.activate.isSuccess).toBe(true));
    // The activation's success invalidates the corpus caches: the live
    // documents observer re-asks its key (the sources page's stale flags
    // follow the generation the flip minted).
    await waitFor(() => expect(documentAsks()).toBeGreaterThan(asksBefore));
  });
});

describe("the settled re-embed retires the rows once", () => {
  it("running→done invalidates the profiles key exactly once", async () => {
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 24,
      total_documents: 36,
      job: { id: "j-5", status: "running", progress: 33, error: null, total_documents: 36 },
    });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    const profileAsks = () => api.GET.mock.calls.filter(([path]) => path === "/api/settings/embedding-profiles").length;
    const asksAtStart = profileAsks();

    // The walk settles; the state poll answers done and the rows re-ask.
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 0,
      total_documents: 36,
      job: { id: "j-5", status: "done", progress: 100, error: null, total_documents: 36 },
    });
    await waitFor(() => expect(profileAsks()).toBeGreaterThan(asksAtStart));
    const asksAfterSettle = profileAsks();

    // The once-guard: the poll keeps answering done, the rows stay put.
    await new Promise((resolve) => setTimeout(resolve, 2300));
    expect(profileAsks()).toBe(asksAfterSettle);
  });
});

describe("the running face pluralizes the noun from the total", () => {
  it("moved=1 total=12 reads the plural noun — de and en", async () => {
    embeddingState = freshState({
      source: "profile",
      profile_id: "prof-1",
      stale_documents: 11,
      total_documents: 12,
      job: { id: "j-7", status: "running", progress: 8, error: null, total_documents: 12 },
    });
    scriptReads();
    profiles = [profile()];
    await renderSection();
    const face = await screen.findByTestId("embedding-job-running");
    // The noun follows the TOTAL (12 Dokumente), moved stays the count (1).
    expect(within(face).getByText("Neu einbetten läuft — 1 von 12 Dokumenten")).toBeTruthy();
    act(() => {
      applyLocale("en");
    });
    expect(within(face).getByText("Re-embedding is running — 1 of 12 documents")).toBeTruthy();
  });
});

describe("Task 9 — endpoint form on the shared Input", () => {
  it("the endpoint fields wear the shared face and the key keeps its hint id", async () => {
    await renderSection();
    const form = screen.getByTestId("embedding-endpoint-form");
    const keyInput = within(form).getByLabelText(catalogText(de, "settings.ai.embedding.endpoint.apiKey"));
    expect(keyInput.getAttribute("aria-describedby")).toBe("embedding-endpoint-api-key-hint");
    expect(keyInput.className).toContain("h-9");
    expect(keyInput.className).toContain("rounded-[var(--radius-control)]");
    const nameInput = within(form).getByLabelText(`${catalogText(de, "settings.ai.embedding.endpoint.name")} *`);
    expect(nameInput.className).toContain("h-9");
  });

  it("the licence link carries a 24px hit area (D3)", async () => {
    await renderSection();
    const licenceLink = screen.getAllByRole("link").find((link) => link.className.includes("underline"));
    expect(licenceLink?.className).toContain("min-h-6");
  });
});

describe("the busy-label doors ride the shared Button at xs (issue #1425)", () => {
  const xs = "h-7 px-2.5 text-meta";

  it("the catalogue activate door: idle name, xs rung; busy carries the activating word, spinner, aria-busy and disabled", async () => {
    catalog = [entry({ state: "ready", license_accepted_at: "2026-12-05T10:00:00Z", downloaded_bytes: 329_781_810 })];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-catalog/{entry_id}/activate") {
        const answer = strictReply(reply.post("/api/settings/embedding-catalog/{entry_id}/activate", 200, { profile: profile(), stale_documents: 0 }), { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } })(path, init);
        await gate;
        return answer;
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const card = screen.getByTestId("embedding-catalog-gemma-test");
    const door = within(card).getByTestId("embedding-activate-gemma-test") as HTMLButtonElement;
    expect(door.textContent).toBe(catalogText(de, "settings.ai.embedding.catalog.activate"));
    expect(door.disabled).toBe(false);
    expect(door.className).toContain(xs);
    expect(door.className).toContain("bg-primary");
    fireEvent.click(door);
    const busy = (await within(card).findByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activating") })) as HTMLButtonElement;
    expect(busy.getAttribute("data-testid")).toBe("embedding-activate-gemma-test");
    expect(busy.disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(busy.className).toContain(xs);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-catalog/{entry_id}/activate", { params: { path: { entry_id: "gemma-test" } }, body: { name: catalogText(de, "settings.ai.embedding.catalog.embeddinggemma.name") } });
    release();
    await waitFor(() => expect(within(card).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activating") })).toBeNull());
    expect(await returnedStatus(api.POST)).toBe(200);
  });

  it("the profile-row test door: idle test word, xs rung; busy carries the testing word, spinner, aria-busy and disabled", async () => {
    profiles = [profile({ id: "prof-1", is_active: false, last_checked_at: null, last_check_ok: null })];
    embeddingState = freshState({ source: "none" });
    scriptReads();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        const answer = strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 200, { ok: true, dimension: 768, latency_ms: 120, error: null }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
        await gate;
        return answer;
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const row = screen.getByTestId("embedding-profile-prof-1");
    const door = within(row).getByTestId("embedding-test-prof-1") as HTMLButtonElement;
    expect(door.textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.test"));
    expect(door.disabled).toBe(false);
    expect(door.className).toContain(xs);
    expect(door.className).toContain("border-border bg-card");
    fireEvent.click(door);
    const busy = (await within(row).findByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.testing") })) as HTMLButtonElement;
    expect(busy.getAttribute("data-testid")).toBe("embedding-test-prof-1");
    expect(busy.disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(busy.className).toContain(xs);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-profiles/{profile_id}/test", { params: { path: { profile_id: "prof-1" } } });
    release();
    await waitFor(() => expect(within(row).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.testing") })).toBeNull());
    expect(await returnedStatus(api.POST)).toBe(200);
  });

  it("the profile-row activate door: idle word, xs rung; busy carries the catalogue activating word, spinner, aria-busy and disabled", async () => {
    profiles = [profile({ id: "prof-1", is_active: false, embedded_documents: 0 })];
    embeddingState = freshState({ source: "none" });
    scriptReads();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}") {
        const answer = strictReply(reply.patch("/api/settings/embedding-profiles/{profile_id}", 200, profile({ id: "prof-1", is_active: true })), { params: { path: { profile_id: "prof-1" } }, body: { is_active: true } })(path, init);
        await gate;
        return answer;
      }
      throw new Error(`unexpected PATCH: ${path}`);
    });
    await renderSection();
    const row = screen.getByTestId("embedding-profile-prof-1");
    const door = within(row).getByTestId("embedding-profile-activate-prof-1") as HTMLButtonElement;
    expect(door.textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.activate"));
    expect(door.disabled).toBe(false);
    expect(door.className).toContain(xs);
    expect(door.className).toContain("border-border bg-card");
    fireEvent.click(door);
    const busy = (await within(row).findByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activating") })) as HTMLButtonElement;
    expect(busy.getAttribute("data-testid")).toBe("embedding-profile-activate-prof-1");
    expect(busy.disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(busy.className).toContain(xs);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/embedding-profiles/{profile_id}", { params: { path: { profile_id: "prof-1" } }, body: { is_active: true } });
    release();
    await waitFor(() => expect(within(row).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.catalog.activating") })).toBeNull());
    expect(await returnedStatus(api.PATCH)).toBe(200);
  });

  it("the active-card test door: idle test word, xs rung; busy carries the testing word, spinner, aria-busy and disabled", async () => {
    profiles = [profile({ last_checked_at: null, last_check_ok: null })];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    scriptReads();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/settings/embedding-profiles/{profile_id}/test") {
        const answer = strictReply(reply.post("/api/settings/embedding-profiles/{profile_id}/test", 200, { ok: true, dimension: 768, latency_ms: 90, error: null }), { params: { path: { profile_id: "prof-1" } }, body: undefined })(path, init);
        await gate;
        return answer;
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderSection();
    const card = screen.getByTestId("embedding-active-card");
    const door = within(card).getByTestId("embedding-active-test") as HTMLButtonElement;
    expect(door.textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.test"));
    expect(door.disabled).toBe(false);
    expect(door.className).toContain(xs);
    expect(door.className).toContain("border-border bg-card");
    fireEvent.click(door);
    const busy = (await within(card).findByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.testing") })) as HTMLButtonElement;
    expect(busy.getAttribute("data-testid")).toBe("embedding-active-test");
    expect(busy.disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(busy.className).toContain(xs);
    expect(api.POST).toHaveBeenCalledWith("/api/settings/embedding-profiles/{profile_id}/test", { params: { path: { profile_id: "prof-1" } } });
    release();
    await waitFor(() => expect(within(card).queryByRole("button", { name: catalogText(de, "settings.ai.embedding.profiles.testing") })).toBeNull());
    expect(await returnedStatus(api.POST)).toBe(200);
  });

  it("the test doors keep the retest idle word after a failed check", async () => {
    profiles = [profile({ last_checked_at: new Date(Date.now() - 60_000).toISOString(), last_check_ok: false })];
    embeddingState = freshState({ source: "profile", profile_id: "prof-1", profile_name: "Lokales Modell", generation: "g-1" });
    scriptReads();
    await renderSection();
    expect(screen.getByTestId("embedding-active-test").textContent).toBe(catalogText(de, "settings.ai.embedding.profiles.retest"));
    expect(within(screen.getByTestId("embedding-profile-prof-1")).getByTestId("embedding-test-prof-1").textContent).toBe(
      catalogText(de, "settings.ai.embedding.profiles.retest"),
    );
  });
});
