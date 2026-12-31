// @vitest-environment jsdom
/**
 * The sources archive (W5 Task 6) — the harmonized `sources-archive-2` draft
 * on the shell's tokens, driven through the real API seam (the client mocked
 * at its module boundary, the house pattern). The library's real DocumentRead
 * rows: upload through the real multipart endpoint (the `file` field asserted
 * on the FormData), delete through the destructive confirm family, and the
 * semantic search round-tripping the real query into SearchHit cards (rank,
 * document title, excerpt — never an invented score or chunk/page meta). The
 * footnote/fact-check areas stand as honest disabled gaps; the empty and
 * no-hit faces answer honestly; the subbar doors connect the three sibling
 * surfaces. The face speaks du-tone in all three catalogs.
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
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/api/client")>();
  return {
    ...actual,
    client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
  };
});

import type { Hit, KnowledgeDocument } from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr, merged } from "@shell/lib/test/catalogs";

import { SourcesPage } from "./SourcesPage";

const api = apiMock();

type EmbeddingState = components["schemas"]["EmbeddingStateRead"];
type SearchRefusalDetail = components["schemas"]["SearchRefusalBody"]["detail"];

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const SOURCES_PATH = "/novels/$novelId/knowledge/sources";
const GRAPH_PATH = "/novels/$novelId/knowledge/graph";
const DOSSIERS_PATH = "/novels/$novelId/knowledge/dossiers";


// The footnote/fact-check gaps and the original-view doors name their state,
// not a future build (#979).
const STATUS_NOTE = {
  en: "Not available yet.",
  de: "Noch nicht verfügbar.",
  fr: "Pas encore disponible.",
} as const;

const FUTURE_PROMISE =
  /build-out|aufbau|wave|welle|vague|appear|erschein|appara|coming soon|kommt mit|arrive avec|future|becomes available|later/i;

describe("the sources gap notes speak to the reader", () => {
  it("are status-only in every catalog, never a future promise", () => {
    for (const locale of ["en", "de", "fr"] as const) {
      for (const key of [
        "knowledge.sources.laterNote",
        "knowledge.sources.viewNote",
      ] as const) {
        const note = catalogText(merged[locale], key);
        expect(note).toBe(STATUS_NOTE[locale]);
        expect(note).not.toMatch(FUTURE_PROMISE);
      }
    }
  });
});

function docRow(overrides: Partial<KnowledgeDocument> & { id: string; title: string }): KnowledgeDocument {
  return {
    created_at: "2026-10-14T10:00:00Z",
    byte_size: 4_200_000,
    chunk_count: 142,
    stale: false,
    ...overrides,
  };
}

const SURVEY = docRow({ id: "d1", title: "Groom Lake Deep Core Survey (USGS-1983-B).pdf" });
const NOTES = docRow({
  id: "d2",
  title: "Notizen zu Station 7 & Permafrost.txt",
  byte_size: 38_000,
  chunk_count: 8,
  created_at: "2026-10-18T10:00:00Z",
});
const LOGS = docRow({
  id: "d3",
  title: "Funkprotokolle 2094.md",
  byte_size: 124_000,
  chunk_count: 26,
  created_at: "2026-10-21T10:00:00Z",
});

function hitRow(overrides: Partial<Hit> & { chunk_id: string }): Hit {
  return {
    document_id: "d1",
    document_title: "Groom Lake Deep Core Survey (USGS-1983-B).pdf",
    text: "seismische Echos in einer Tiefe von 380 Metern",
    score: 0.82,
    ...overrides,
  };
}

const H1 = hitRow({ chunk_id: "c1" });
const H2 = hitRow({
  chunk_id: "c2",
  document_id: "d3",
  document_title: "Funkprotokolle 2094.md",
  text: "Signal-Laufzeit Mars-Relais zu Station 7 zeigt Schwingung bei 14.20 Hz.",
  score: 0.71,
});

let documents: KnowledgeDocument[];
let hits: Hit[];
/** The scripted search refusal: a 409 naming its detail, or the
 *  bodyless 500 outage — `undefined` answers the hits. */
let searchFailure:
  | { status: 409; detail: SearchRefusalDetail }
  | { status: 500 }
  | undefined;
/** The corpus's embedding state, as GET /api/knowledge/embedding answers.
 *  The default is the healthy environment face the archive's own tests
 *  assume: nothing stale, no job, the fake environment serving. */
const EMBEDDING_CLEAN = {
  source: "environment",
  profile_id: null,
  profile_name: null,
  generation: null,
  job: null,
} as const;
let embeddingState: EmbeddingState;

function baseGet(path: string) {
  if (path === "/api/knowledge/documents") {
    return Promise.resolve(reply.get("/api/knowledge/documents", 200, documents));
  }
  if (path === "/api/knowledge/embedding") {
    return Promise.resolve(reply.get("/api/knowledge/embedding", 200, embeddingState));
  }
  if (path === "/api/writing/novels/{novel_id}") {
    return Promise.resolve(
      reply.get("/api/writing/novels/{novel_id}", 200, { id: NOVEL_ID, title: "Dead Signal", genre: "Mystery", blurb: null, author: null, language: "de", archived_at: null, created_at: "2026-10-01T10:00:00Z", updated_at: "2026-10-21T10:00:00Z", word_count: 1200, target_words: null, status: null, chapter_count: 3, last_exported_at: null, inherit_series_voice: true }),
    );
  }
  throw new Error(`unexpected GET: ${path}`);
}

function basePost(path: string, init?: { body?: unknown }) {
  if (path === "/api/knowledge/search") {
    const answer = searchFailure?.status === 409
      ? reply.post("/api/knowledge/search", 409, { detail: searchFailure.detail })
      : searchFailure
        ? reply.post("/api/knowledge/search", 500, undefined)
        : reply.post("/api/knowledge/search", 200, hits);
    return Promise.resolve(strictReply(answer, { body: { query: "Echo", limit: 5 } })(path, init));
  }
  if (path === "/api/knowledge/documents") {
    const born = docRow({ id: "d4", title: "Neue Quelle.txt", byte_size: 1200, chunk_count: 2 });
    documents = [...documents, born];
    return Promise.resolve(strictReply(reply.post("/api/knowledge/documents", 201, born), {})(path, init));
  }
  throw new Error(`unexpected POST: ${path} ${JSON.stringify(init?.body ?? null)}`);
}

/** The page on a harness route whose id is the real sources path, beside
 *  graph and dossiers stubs the sibling doors navigate to (those pages are
 *  pinned in their own files). */
const harnessRoot = createRootRoute({ component: () => <Outlet /> });

async function renderSources(entry = `/novels/${NOVEL_ID}/knowledge/sources`) {
  const sources = createRoute({
    getParentRoute: () => harnessRoot,
    path: SOURCES_PATH,
    component: SourcesPage,
  });
  const graph = createRoute({
    getParentRoute: () => harnessRoot,
    path: GRAPH_PATH,
    component: () => <p>graph face</p>,
  });
  const dossiers = createRoute({
    getParentRoute: () => harnessRoot,
    path: DOSSIERS_PATH,
    component: () => <p>dossiers face</p>,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([sources, graph, dossiers]),
    history: createMemoryHistory({ initialEntries: [entry] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** A text file as the picker hands it over. */
function textFile(name = "Neue Quelle.txt", size = 1200): File {
  return new File(["x".repeat(Math.min(size, 4096))], name, { type: "text/plain" });
}

function pickFile(file: File) {
  fireEvent.change(screen.getByTestId("sources-file-input"), { target: { files: [file] } });
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  documents = [SURVEY, NOTES, LOGS];
  hits = [H1, H2];
  searchFailure = undefined;
  embeddingState = { ...EMBEDDING_CLEAN, stale_documents: 0, total_documents: 3 };
  api.GET.mockImplementation(baseGet);
  api.POST.mockImplementation(basePost);
  const deleteAnswer = reply.delete("/api/knowledge/documents/{document_id}", 204, undefined);
  api.DELETE.mockImplementation(strictReply(deleteAnswer, {}));
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the archive lists the library's real documents", () => {
  it("renders a row per DocumentRead with the real fields only", async () => {
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByText(SURVEY.title)).toBeTruthy();
    // The reader's regional number format — de-DE speaks the comma.
    expect(within(rows[0]!).getByText("4,2 MB")).toBeTruthy();
    expect(within(rows[0]!).getByText(/Hochgeladen:/)).toBeTruthy();
    expect(within(rows[0]!).getByText("142 Chunks")).toBeTruthy();
    expect(within(rows[1]!).getByText("38 KB")).toBeTruthy();
    expect(within(rows[1]!).getByText("8 Chunks")).toBeTruthy();
    // The read is the real list endpoint.
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/documents")).toBe(true);
  });

  it("a null byte_size shows no size — the column is nullable, nothing is invented", async () => {
    documents = [docRow({ id: "d9", title: "Altlast.txt", byte_size: null, chunk_count: 3 })];
    await renderSources();
    const row = await screen.findByTestId("sources-document");
    expect(within(row).getByText("Altlast.txt")).toBeTruthy();
    expect(within(row).getByText("3 Chunks")).toBeTruthy();
    expect(within(row).queryByText(/B\b|KB|MB/)).toBeNull();
  });

  it("the meta line counts the real files and derives the extensions from the real titles", async () => {
    await renderSources();
    const meta = await screen.findByTestId("sources-file-meta");
    expect(meta.textContent).toContain("3 Dateien");
    expect(meta.textContent).toContain(".md, .pdf, .txt");
  });

  it("the header names the apparatus and the real project", async () => {
    await renderSources();
    // The title stands twice — the subbar's view label and the page h1.
    expect((await screen.findAllByText(catalogText(de, "knowledge.sources.title"))).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(catalogText(de, "knowledge.sources.eyebrow"))).toBeTruthy();
    expect(await screen.findByText("Romanprojekt Dead Signal")).toBeTruthy();
  });
});

describe("the upload fires the real multipart", () => {
  it("a text file POSTs the FormData with the API's own `file` field, then the list refetches", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const file = textFile();
    pickFile(file);
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    const [path, init] = api.POST.mock.calls.find(([p]) => p === "/api/knowledge/documents") ?? [];
    expect(path).toBe("/api/knowledge/documents");
    const body = (init as { body: FormData }).body;
    expect(body).toBeInstanceOf(FormData);
    const sent = body.get("file");
    expect(sent).toBeInstanceOf(File);
    expect((sent as File).name).toBe("Neue Quelle.txt");
    // The settled upload refetches the list — the born row stands in it.
    expect(await screen.findByText("Neue Quelle.txt")).toBeTruthy();
    expect(screen.getAllByTestId("sources-document")).toHaveLength(4);
  });

  it("the busy face holds the door while the ask is in flight", async () => {
    const uploadAnswer = reply.post("/api/knowledge/documents", 201, docRow({ id: "d4", title: "Neue Quelle.txt" }));
    const strictUpload = strictReply(uploadAnswer, {});
    let resolveUpload: () => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const delivered = strictUpload(path, init);
      return new Promise((resolve) => {
        resolveUpload = () => resolve(delivered);
      });
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const door = await screen.findByTestId("sources-upload");
    await waitFor(() => expect(door.getAttribute("aria-busy")).toBe("true"));
    expect((door as HTMLButtonElement).disabled).toBe(true);
    expect(door.textContent).toContain(catalogText(de, "knowledge.sources.uploadBusy"));
    resolveUpload();
    await waitFor(() => expect((screen.getByTestId("sources-upload") as HTMLButtonElement).disabled).toBe(false));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof uploadAnswer>);
    expect(delivered).toBe(uploadAnswer);
    expect(delivered.response.status).toBe(201);
  });

  it("an oversized file is refused before the wire — no POST, the limit named", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const big = new File(["x"], "Riesig.txt", { type: "text/plain" });
    Object.defineProperty(big, "size", { value: 1_000_001 });
    pickFile(big);
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.uploadTooLarge"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("a binary file is refused before the wire — plain text only, honestly named", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(new File(["%PDF-1.4"], "Survey.pdf", { type: "application/pdf" }));
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.uploadWrongType"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("the server's 413 names the size refusal", async () => {
    const answer = reply.post("/api/knowledge/documents", 413, { detail: "document too large" });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(strictReply(answer, {})(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.uploadTooLarge"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(413);
  });

  it("the server's empty-document 422 names the empty refusal", async () => {
    const answer = reply.post("/api/knowledge/documents", 422, { detail: { code: "document-empty", detail: "document is empty" } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(strictReply(answer, {})(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.uploadEmpty"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(422);
  });

  it("the embedding-mismatch 409 names the model change, not an outage", async () => {
    const answer = reply.post("/api/knowledge/documents", 409, { detail: { code: "embedding-mismatch", stored: 384, found: 768 } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(strictReply(answer, {})(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.mismatch"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  });

  it("a missing embedding model classifies as not configured — the notice, the link, no retry", async () => {
    const answer = reply.post("/api/knowledge/documents", 409, { detail: { code: "embedding-not-configured" } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(strictReply(answer, {})(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const alert = await screen.findByTestId("sources-upload-error");
    // The notConfigured class reads the shared notice, not the generic
    // upload failure — and the same-file retry is not offered.
    expect(within(alert).getByText(catalogText(de, "errors.embeddingNotConfigured"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.sources.uploadFailed"))).toBeNull();
    expect(within(alert).queryByRole("button", { name: catalogText(de, "knowledge.graph.retry") })).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(link.className).toContain("min-h-6");
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  });

  it("an upload refused by the AI switch reads its own notice with the door, no retry", async () => {
    const answer = reply.post("/api/knowledge/documents", 409, { detail: { code: "ai-disabled" } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(strictReply(answer, {})(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    pickFile(textFile());
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.sources.uploadFailed"))).toBeNull();
    expect(within(alert).queryByRole("button", { name: catalogText(de, "knowledge.graph.retry") })).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  });

  it("a failed upload names itself and the retry re-fires the same file", async () => {
    let uploads = 0;
    const failedAnswer = reply.post("/api/knowledge/documents", 500, undefined);
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        uploads += 1;
        if (uploads === 1) {
          return Promise.resolve(strictReply(failedAnswer, {})(path, init));
        }
        return basePost(path);
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const selectedFile = textFile();
    pickFile(selectedFile);
    const alert = await screen.findByTestId("sources-upload-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.uploadFailed"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toBeInstanceOf(FormData);
    const firstFile = (api.POST.mock.calls[0]![1].body as FormData).get("file") as File;
    expect(firstFile).toBe(selectedFile);
    expect(firstFile).toBeInstanceOf(File);
    expect(firstFile.name).toBe("Neue Quelle.txt");
    expect(firstFile.size).toBe(selectedFile.size);
    expect(await firstFile.text()).toBe(await selectedFile.text());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const refused = await (api.POST.mock.results[0]?.value as Promise<typeof failedAnswer>);
    expect(refused).toBe(failedAnswer);
    expect(refused.response.status).toBe(500);
    // The failed write settles first: the archive refetches even on the
    // refusal (the delete family's discipline, both document mutations).
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/documents").length).toBeGreaterThanOrEqual(2),
    );
    expect(
      within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }).className,
    ).toContain("min-h-6");
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findByText("Neue Quelle.txt")).toBeTruthy();
    expect(uploads).toBe(2);
    expect(api.POST.mock.results[1]?.type).toBe("return");
    const retried = await (api.POST.mock.results[1]?.value as Promise<{ response: Response }>);
    expect(retried.response.status).toBe(201);
    expect(api.POST.mock.calls[1]![1].body).toBeInstanceOf(FormData);
    const retriedFile = (api.POST.mock.calls[1]![1].body as FormData).get("file") as File;
    expect(retriedFile).toBe(selectedFile);
    expect(retriedFile).toBeInstanceOf(File);
    expect(retriedFile.name).toBe("Neue Quelle.txt");
    expect(retriedFile.size).toBe(selectedFile.size);
    expect(await retriedFile.text()).toBe(await selectedFile.text());
  });
});

describe("the delete confirms in the destructive family and refetches", () => {
  it("Löschen opens the alertdialog naming the document and its chunk consequence", async () => {
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    fireEvent.click(within(rows[1]!).getByTestId("sources-delete"));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(catalogText(de, "knowledge.sources.deleteTitle"))).toBeTruthy();
    expect(dialog.textContent).toContain(NOTES.title);
    expect(dialog.textContent).toContain("8 Chunks");
    // The safe answer holds the focus (the family's discipline).
    await waitFor(() =>
      expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") })),
    );
  });

  it("the confirm DELETEs the real id and the list refetches without the row", async () => {
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    fireEvent.click(within(rows[1]!).getByTestId("sources-delete"));
    const dialog = await screen.findByRole("alertdialog");
    documents = documents.filter((row) => row.id !== NOTES.id);
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalled());
    const [path, init] = api.DELETE.mock.calls[0]!;
    expect(path).toBe("/api/knowledge/documents/{document_id}");
    expect((init as { params: { path: { document_id: string } } }).params.path.document_id).toBe(NOTES.id);
    await waitFor(() => expect(screen.queryByText(NOTES.title)).toBeNull());
    expect(screen.getAllByTestId("sources-document")).toHaveLength(2);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("cancel and Escape close without a DELETE", async () => {
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    fireEvent.click(within(rows[0]!).getByTestId("sources-delete"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();

    fireEvent.click(within(rows[0]!).getByTestId("sources-delete"));
    await screen.findByRole("alertdialog");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
  });

  it("a refused delete names the error inside the dialog and keeps it open", async () => {
    const answer = reply.delete("/api/knowledge/documents/{document_id}", 500, undefined);
    api.DELETE.mockImplementation(
      strictReply(answer, { params: { path: { document_id: SURVEY.id } } }),
    );
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    fireEvent.click(within(rows[0]!).getByTestId("sources-delete"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    const alert = await within(dialog).findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.deleteError"))).toBeTruthy();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(screen.getAllByTestId("sources-document")).toHaveLength(3);
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(api.DELETE.mock.results[0]?.value).toBe(answer);
    const delivered = api.DELETE.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(500);
  });

  it("a FAILED delete still refetches the archive — the family settles first, a 404 means the row is already gone", async () => {
    const answer = reply.delete("/api/knowledge/documents/{document_id}", 500, undefined);
    api.DELETE.mockImplementation(strictReply(answer, { params: { path: { document_id: SURVEY.id } } }));
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    const readsBefore = api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/documents").length;
    fireEvent.click(within(rows[0]!).getByTestId("sources-delete"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await within(dialog).findByRole("alert");
    // The settle invalidates the list even though the write failed — the
    // refetch is what makes the rows follow a server that may have changed
    // underneath (another tab's delete won the race).
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/documents").length).toBeGreaterThan(readsBefore),
    );
    expect(api.DELETE).toHaveBeenCalledWith("/api/knowledge/documents/{document_id}", { params: { path: { document_id: SURVEY.id } } });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    const delivered = await (api.DELETE.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(500);
  });
});

describe("the semantic search round-trips the real query", () => {
  it("the submit POSTs the real query and renders the hits' rank, title and excerpt", async () => {
    const answer = reply.post("/api/knowledge/search", 200, hits);
    api.POST.mockImplementation(
      strictReply(answer, { body: { query: "seismische Echos", limit: 5 } }),
    );
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "seismische Echos" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    const [path, init] = api.POST.mock.calls.find(([p]) => p === "/api/knowledge/search") ?? [];
    expect(path).toBe("/api/knowledge/search");
    expect((init as { body: { query: string; limit: number } }).body).toEqual({ query: "seismische Echos", limit: 5 });
    const cards = await screen.findAllByTestId("sources-hit");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText("Rang 1")).toBeTruthy();
    expect(within(cards[0]!).getByText(H1.document_title)).toBeTruthy();
    expect(within(cards[0]!).getByText(new RegExp(H1.text))).toBeTruthy();
    expect(within(cards[1]!).getByText("Rang 2")).toBeTruthy();
    expect(within(cards[1]!).getByText(H2.document_title)).toBeTruthy();
    // The count is the real number, in the locale's own plural.
    expect(screen.getByTestId("sources-hit-count").textContent).toContain("2 Treffer gefunden");
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.results[0]?.value).toBe(answer);
    const delivered = api.POST.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(200);
  });

  it("the hits carry no invented score, percentage or chunk/page meta", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const cards = await screen.findAllByTestId("sources-hit");
    for (const card of cards) {
      expect(card.textContent).not.toMatch(/%|Score|Relevanz.*\d|Chunk \d|Seite \d/);
      expect(card.textContent).not.toContain("0.82");
      expect(card.textContent).not.toContain("0.71");
    }
  });

  it("an empty query asks nothing — the button waits disabled", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const button = screen.getByTestId("sources-search-button");
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "   " } });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.submit(screen.getByTestId("sources-search-form"));
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("no hits answer the no-results face naming the query", async () => {
    hits = [];
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/search", 200, hits), {
        body: { query: "Quantenresonanz", limit: 5 },
      }),
    );
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Quantenresonanz" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const face = await screen.findByTestId("sources-no-hits");
    expect(face.textContent).toContain("Quantenresonanz");
    expect(within(face).getByText(catalogText(de, "knowledge.sources.noHitsNote"))).toBeTruthy();
    expect(screen.queryByTestId("sources-hit")).toBeNull();
  });

  it("a search outage names itself and the retry asks again", async () => {
    searchFailure = { status: 500 };
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const alert = await screen.findByTestId("sources-search-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.searchFailed"))).toBeTruthy();
    searchFailure = undefined;
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("sources-hit")).toHaveLength(2);
  });

  it("the search's embedding-mismatch 409 names the model change", async () => {
    searchFailure = { status: 409, detail: { code: "embedding-mismatch", stored: 384, found: 768 } };
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const alert = await screen.findByTestId("sources-search-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.mismatch"))).toBeTruthy();
  });

  it("a search without an embedding model shows the notice and the way to the AI rules", async () => {
    searchFailure = { status: 409, detail: { code: "embedding-not-configured" } };
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const alert = await screen.findByTestId("sources-search-error");
    expect(within(alert).getByText(catalogText(de, "errors.embeddingNotConfigured"))).toBeTruthy();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(link.className).toContain("min-h-6");
  });

  it("a search while the AI is switched off shows its own notice and the same way", async () => {
    searchFailure = { status: 409, detail: { code: "ai-disabled" } };
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const alert = await screen.findByTestId("sources-search-error");
    expect(within(alert).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
  });

  it("the busy face stands while the ask is in flight", async () => {
    const answer = reply.post("/api/knowledge/search", 200, hits);
    const strictSearch = strictReply(answer, { body: { query: "Echo", limit: 5 } });
    let resolveSearch: () => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/search") {
        const delivered = strictSearch(path, init);
        return new Promise((resolve) => {
          resolveSearch = () => resolve(delivered);
        });
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    expect(await screen.findByTestId("sources-search-busy")).toBeTruthy();
    resolveSearch();
    expect(await screen.findAllByTestId("sources-hit")).toHaveLength(2);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/search", { body: { query: "Echo", limit: 5 } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(200);
  });

  it("resubmitting the same words asks again — an explicit submit is an explicit re-ask (PR #923 fix)", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    expect(await screen.findAllByTestId("sources-hit")).toHaveLength(2);
    const asks = () => api.POST.mock.calls.filter(([p]) => p === "/api/knowledge/search").length;
    expect(asks()).toBe(1);
    // The same string, submitted again: the POST count must grow — within
    // staleTime the cached answer would otherwise replay the old result.
    fireEvent.click(screen.getByTestId("sources-search-button"));
    await waitFor(() => expect(asks()).toBe(2));
  });

  it("the search stands independent of the archive read — a dead list does not silence the corpus", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(reply.get("/api/knowledge/documents", 500, undefined));
      }
      return baseGet(path);
    });
    await renderSources();
    // The archive's outage face stands…
    expect(await screen.findByTestId("sources-load-error")).toBeTruthy();
    expect(screen.queryByTestId("sources-document")).toBeNull();
    // …and the search still round-trips: the two reads are independent.
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    expect(await screen.findAllByTestId("sources-hit")).toHaveLength(2);
    expect(screen.getByTestId("sources-load-error")).toBeTruthy();
  });
});

describe("the honest disabled areas carry no fake content", () => {
  it("the footnote and fact-check areas stand disabled with the gap note", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const footnote = screen.getByTestId("sources-footnote-gap");
    const factCheck = screen.getByTestId("sources-factcheck-gap");
    for (const area of [footnote, factCheck]) {
      expect(area.getAttribute("aria-disabled")).toBe("true");
      expect(area.textContent).toContain(catalogText(de, "knowledge.sources.laterNote"));
      expect(area.querySelectorAll("button, a, input")).toHaveLength(0);
    }
    expect(footnote.textContent).toContain(catalogText(de, "knowledge.sources.footnote"));
    expect(factCheck.textContent).toContain(catalogText(de, "knowledge.sources.factCheck"));
  });

  it("the view doors are disabled with the gap note — no endpoint serves the original", async () => {
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    const view = within(rows[0]!).getByTestId("sources-view") as HTMLButtonElement;
    expect(view.disabled).toBe(true);
    expect(view.getAttribute("title")).toContain(catalogText(de, "knowledge.sources.viewNote"));
    // The search result's open-original door shares the honesty.
    fireEvent.change(screen.getByTestId("sources-search"), { target: { value: "Echo" } });
    fireEvent.click(screen.getByTestId("sources-search-button"));
    const cards = await screen.findAllByTestId("sources-hit");
    const open = within(cards[0]!).getByTestId("sources-open-original") as HTMLButtonElement;
    expect(open.disabled).toBe(true);
    expect(open.getAttribute("title")).toContain(catalogText(de, "knowledge.sources.viewNote"));
  });
});

describe("the honest states", () => {
  it("no documents answer the upload invitation, not an outage", async () => {
    documents = [];
    await renderSources();
    const empty = await screen.findByTestId("sources-empty");
    expect(within(empty).getByText(catalogText(de, "knowledge.sources.empty"))).toBeTruthy();
    expect(within(empty).getByText(catalogText(de, "knowledge.sources.emptyNote"))).toBeTruthy();
    // The invitation is a live upload door.
    const door = within(empty).getByTestId("sources-empty-upload");
    expect((door as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByTestId("sources-document")).toBeNull();
  });

  it("a pending ask shows the loading face, never an invented archive", async () => {
    let resolveDocs: (value: ReturnType<typeof reply.get<"/api/knowledge/documents", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return new Promise((resolve) => {
          resolveDocs = resolve;
        });
      }
      return baseGet(path);
    });
    await renderSources();
    expect(await screen.findByTestId("sources-loading")).toBeTruthy();
    expect(screen.queryByTestId("sources-document")).toBeNull();
    resolveDocs(reply.get("/api/knowledge/documents", 200, [SURVEY]));
    expect(await screen.findByTestId("sources-document")).toBeTruthy();
  });

  it("an unavailable archive names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(reply.get("/api/knowledge/documents", 500, undefined));
      }
      return baseGet(path);
    });
    await renderSources();
    const alert = await screen.findByTestId("sources-load-error");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.loadFailed"))).toBeTruthy();
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("sources-document")).toHaveLength(3);
  });
});

describe("the mismatch alert counts the stale corpus", () => {
  function profileState(stale: number, total: number, job: typeof embeddingState.job = null) {
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: stale,
      total_documents: total,
      job,
    };
  }

  it("one document on the old stand speaks the singular and carries the one collective button", async () => {
    documents = [docRow({ id: "d1", title: "Erstes.md", stale: true })];
    profileState(1, 1);
    await renderSources();
    const alert = await screen.findByTestId("sources-reembed-alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.embedding.mismatchTitle"))).toBeTruthy();
    // The ICU plural's one category — the count is the state read's number.
    expect(within(alert).getByText(
      "1 Dokument steht auf dem alten Stand und wird von Suche und Chat ausgeschlossen.",
    )).toBeTruthy();
    // Decision 5: the one collective ask lives in the alert, never on a row.
    const button = within(alert).getByRole("button", { name: "Neu einbetten (1)" });
    expect(button).toBeTruthy();
    expect(screen.getAllByTestId("sources-reembed")).toHaveLength(1);
  });

  it("several documents speak the plural and the button counts them", async () => {
    documents = [
      docRow({ id: "d1", title: "Erstes.md", stale: true }),
      docRow({ id: "d2", title: "Zweites.md", stale: true }),
    ];
    profileState(2, 2);
    await renderSources();
    const alert = await screen.findByTestId("sources-reembed-alert");
    expect(within(alert).getByText(
      "2 Dokumente stehen auf dem alten Stand und werden von Suche und Chat ausgeschlossen.",
    )).toBeTruthy();
    expect(within(alert).getByRole("button", { name: "Neu einbetten (2)" })).toBeTruthy();
  });

  it("the button POSTs the real reembed and the settle re-asks the state, the list and the passages", async () => {
    documents = [
      docRow({ id: "d1", title: "Erstes.md", stale: true }),
      docRow({ id: "d2", title: "Zweites.md", stale: true }),
    ];
    profileState(2, 2);
    const answer = reply.post("/api/knowledge/reembed", 202, { job_id: "j-9" });
    api.POST.mockImplementation(strictReply(answer, { body: undefined }));
    await renderSources();
    await screen.findByTestId("sources-reembed-alert");
    const documentsReads = () => api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/documents").length;
    const stateReads = () => api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/embedding").length;
    const listBefore = documentsReads();
    const stateBefore = stateReads();
    fireEvent.click(screen.getByTestId("sources-reembed"));
    await waitFor(() =>
      expect(api.POST.mock.calls.some(([p]) => p === "/api/knowledge/reembed")).toBe(true),
    );
    // The settle's re-ask: the job face lives on the state read, the chips
    // ride the rows' stale flags, the search answers from the passages.
    await waitFor(() => expect(documentsReads()).toBeGreaterThan(listBefore));
    await waitFor(() => expect(stateReads()).toBeGreaterThan(stateBefore));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.results[0]?.value).toBe(answer);
    const delivered = api.POST.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(202);
  });

  it("a refused reembed names the wire's own refusal, not an outage", async () => {
    documents = [docRow({ id: "d1", title: "Erstes.md", stale: true })];
    profileState(1, 1);
    const answer = reply.post("/api/knowledge/reembed", 409, { detail: { code: "job-lane-busy", job_id: "j-1" } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/reembed") {
        return Promise.resolve(
          strictReply(answer, { body: undefined })(path, init),
        );
      }
      return basePost(path);
    });
    await renderSources();
    await screen.findByTestId("sources-reembed-alert");
    fireEvent.click(screen.getByTestId("sources-reembed"));
    const refusal = await screen.findByTestId("sources-reembed-error");
    expect(within(refusal).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  });

  it("nothing stale answers no alert at all", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    expect(screen.queryByTestId("sources-reembed-alert")).toBeNull();
  });
});

describe("the stale row carries only the mark", () => {
  it("the chip names the old stand — no per-row button, no Aktuell chip, no embedded-at meta", async () => {
    documents = [
      docRow({ id: "d1", title: "Erstes.md", stale: false }),
      docRow({ id: "d2", title: "Zweites.md", stale: true, created_at: "2026-10-18T10:00:00Z" }),
    ];
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: 1,
      total_documents: 2,
    };
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    expect(within(rows[0]!).queryByText(catalogText(de, "knowledge.sources.embedding.stale"))).toBeNull();
    const marked = within(rows[1]!).getByText(catalogText(de, "knowledge.sources.embedding.stale"));
    expect(marked).toBeTruthy();
    // Decision 5's negatives: no per-document re-embed button, no „Aktuell“
    // chip, no „eingebettet vor …“ meta — the mark is the row's whole word.
    expect(within(rows[1]!).queryByText(/Aktuell/)).toBeNull();
    expect(within(rows[1]!).queryByText(/eingebettet/)).toBeNull();
    expect(within(rows[1]!).queryByTestId("sources-reembed")).toBeNull();
    expect(screen.getAllByTestId("sources-reembed")).toHaveLength(1);
  });
});

describe("the job faces render from the state key", () => {
  it("a running job shows its face with the progress arithmetic and the body note", async () => {
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: 2,
      total_documents: 4,
      job: { id: "j-1", status: "running", progress: 50, error: null, total_documents: 4 },
    };
    await renderSources();
    const face = await screen.findByTestId("sources-job-running");
    // The board's own arithmetic: the read's percentage against its total.
    expect(within(face).getByText("Neu einbetten läuft — 2 von 4 Dokumenten")).toBeTruthy();
    expect(within(face).getByText(catalogText(de, "knowledge.sources.embedding.runningBody"))).toBeTruthy();
    expect(face.querySelector('[data-testid="sources-job-progress"]')?.getAttribute("style")).toContain("50%");
    expect(screen.queryByTestId("sources-job-stopped")).toBeNull();
  });

  it("the running face pluralizes the noun from the total — moved=1 total=12 reads the plural (en)", async () => {
    applyLocale("en");
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: 11,
      total_documents: 12,
      job: { id: "j-2", status: "running", progress: 8, error: null, total_documents: 12 },
    };
    await renderSources();
    const face = await screen.findByTestId("sources-job-running");
    // The noun follows the TOTAL (12 documents), moved stays the count (1) —
    // „1 of 12 document" would read the noun off the wrong number.
    expect(within(face).getByText("Re-embedding is running — 1 of 12 documents")).toBeTruthy();
    expect(within(face).queryByText(/1 of 12 document$/)).toBeNull();
  });

  it("a stopped job names where it stands and offers the restart, which re-asks", async () => {
    documents = [
      // The list is newest first; the walk takes stale rows oldest first —
      // the last stale row is the one the stopped job stands at.
      docRow({ id: "d2", title: "Zweites.md", stale: true, created_at: "2026-10-21T10:00:00Z" }),
      docRow({ id: "d1", title: "Erstes.md", stale: true, created_at: "2026-10-14T10:00:00Z" }),
    ];
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: 2,
      total_documents: 4,
      job: { id: "j-1", status: "failed", progress: 50, error: "boom", total_documents: 4 },
    };
    const answer = reply.post("/api/knowledge/reembed", 202, { job_id: "j-9" });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/reembed") {
        return Promise.resolve(strictReply(answer, { body: undefined })(path, init));
      }
      return basePost(path);
    });
    await renderSources();
    const face = await screen.findByTestId("sources-job-stopped");
    expect(within(face).getByText(
      "Gestoppt bei „Erstes.md“ — 2 Dokumente sind umgestellt und bleiben es.",
    )).toBeTruthy();
    fireEvent.click(within(face).getByRole("button", { name: catalogText(de, "knowledge.sources.embedding.restart") }));
    await waitFor(() =>
      expect(api.POST.mock.calls.some(([p]) => p === "/api/knowledge/reembed")).toBe(true),
    );
    expect(screen.queryByTestId("sources-job-running")).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(202);
  });

  it("a done job leaves no face behind — the cleared chips carry the outcome", async () => {
    embeddingState = {
      ...EMBEDDING_CLEAN,
      source: "profile",
      profile_id: "p-1",
      profile_name: "Tiny Embedder",
      generation: "g-1",
      stale_documents: 0,
      total_documents: 4,
      job: { id: "j-1", status: "done", progress: 100, error: null, total_documents: 4 },
    };
    await renderSources();
    await screen.findAllByTestId("sources-document");
    expect(screen.queryByTestId("sources-job-running")).toBeNull();
    expect(screen.queryByTestId("sources-job-stopped")).toBeNull();
    expect(screen.queryByTestId("sources-reembed-alert")).toBeNull();
  });
});

describe("the not-configured alert links the catalogue", () => {
  it("a corpus without an embedding model names the gap and the door", async () => {
    embeddingState = { ...EMBEDDING_CLEAN, source: "none", stale_documents: 0, total_documents: 3 };
    await renderSources();
    const alert = await screen.findByTestId("sources-not-configured");
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.embedding.notConfiguredTitle"))).toBeTruthy();
    expect(within(alert).getByText(catalogText(de, "knowledge.sources.embedding.notConfiguredBody"))).toBeTruthy();
    const link = within(alert).getByRole("link", { name: catalogText(de, "knowledge.sources.embedding.chooseModel") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln#sektion-einbettung");
    expect(link.className).toContain("min-h-6");
    expect(screen.queryByTestId("sources-reembed-alert")).toBeNull();
  });
});

describe("decision 4 — the sources page asks and lands, nothing to save", () => {
  it("no Verwerfen and no Speichern exists", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    expect(screen.queryByRole("button", { name: "Speichern" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Verwerfen" })).toBeNull();
    expect(screen.queryByText("Verwerfen")).toBeNull();
  });
});

describe("the embedding-state outage keeps the rows speaking", () => {
  it("a failed state read shows the notice in the loadFailed pattern; the stale chips stay standing", async () => {
    documents = [docRow({ id: "d1", title: "Erstes.md", stale: true })];
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/embedding") {
        return Promise.resolve(reply.get("/api/knowledge/embedding", 500, undefined));
      }
      return baseGet(path);
    });
    await renderSources();
    const notice = await screen.findByTestId("sources-state-error");
    expect(within(notice).getByText(catalogText(de, "knowledge.sources.embedding.stateUnavailable"))).toBeTruthy();
    // The pattern's own retry is the only door — the read re-asks itself.
    const stateReads = () => api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/embedding").length;
    const before = stateReads();
    fireEvent.click(within(notice).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    await waitFor(() => expect(stateReads()).toBeGreaterThan(before));
    // The rows' own mark does not depend on the state read.
    expect(await screen.findAllByTestId("sources-document")).toHaveLength(1);
    expect(screen.getByTestId("sources-stale-chip")).toBeTruthy();
    // No face answers what the read could not say.
    expect(screen.queryByTestId("sources-reembed-alert")).toBeNull();
    expect(screen.queryByTestId("sources-not-configured")).toBeNull();
    expect(screen.queryByTestId("sources-job-running")).toBeNull();
    expect(screen.queryByTestId("sources-job-stopped")).toBeNull();
  });

  it("the three catalogs carry the embedding keys in parity, sorted and translated", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge.sources.embedding."));
    expect(keys.length).toBeGreaterThan(0);
    expect(keys).toEqual([...keys].sort());
    for (const locale of ["en", "fr"] as const) {
      const localeCatalog = merged[locale];
      if (localeCatalog === undefined) throw new Error("missing catalog");
      const localeKeys = Object.keys(localeCatalog).filter((key) => key.startsWith("knowledge.sources.embedding."));
      expect(localeKeys, locale).toEqual(keys);
      expect(localeKeys, `${locale} sorted`).toEqual([...localeKeys].sort());
    }
    const key = "knowledge.sources.embedding.stateUnavailable" as const;
    expect(en[key]).not.toBe(catalogText(de, key));
    expect(catalogText(fr, key)).not.toBe(catalogText(de, key));
  });
});

describe("the subbar stands in every state — the sibling doors never vanish (PR #923 pin)", () => {
  /** The view label stands beside the page's own h1 — the bar's pill and
   *  the heading speak the title, so both faces count it. */
  function expectViewLabel() {
    expect(screen.getAllByText(catalogText(de, "knowledge.sources.title")).length).toBeGreaterThanOrEqual(2);
  }

  it("the pending archive keeps both sibling doors", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return new Promise(() => {});
      }
      return baseGet(path);
    });
    await renderSources();
    expect(await screen.findByTestId("sources-loading")).toBeTruthy();
    expect(screen.getByTestId("sources-graph-door")).toBeTruthy();
    expect(screen.getByTestId("sources-dossiers-door")).toBeTruthy();
    expectViewLabel();
  });

  it("the failed archive keeps both sibling doors", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(reply.get("/api/knowledge/documents", 500, undefined));
      }
      return baseGet(path);
    });
    await renderSources();
    expect(await screen.findByTestId("sources-load-error")).toBeTruthy();
    expect(screen.getByTestId("sources-graph-door")).toBeTruthy();
    expect(screen.getByTestId("sources-dossiers-door")).toBeTruthy();
    expectViewLabel();
  });

  it("the empty archive keeps both sibling doors beside the upload invitation", async () => {
    documents = [];
    await renderSources();
    expect(await screen.findByTestId("sources-empty")).toBeTruthy();
    expect(screen.getByTestId("sources-graph-door")).toBeTruthy();
    expect(screen.getByTestId("sources-dossiers-door")).toBeTruthy();
    expectViewLabel();
  });
});

describe("the subbar's sibling doors connect the three surfaces", () => {
  it("the graph door opens the graph unscoped — sources carry no entity selection", async () => {
    const router = await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.click(screen.getByTestId("sources-graph-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`));
    expect(router.state.location.search).toEqual({});
  });

  it("the dossiers door opens the dossiers unscoped", async () => {
    const router = await renderSources();
    await screen.findAllByTestId("sources-document");
    fireEvent.click(screen.getByTestId("sources-dossiers-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/dossiers`));
    expect(router.state.location.search).toEqual({});
  });
});

describe("the face speaks du-tone in every catalog — no German fallback", () => {
  it("the English face speaks the English catalog's own copy", async () => {
    applyLocale("en");
    await renderSources();
    const rows = await screen.findAllByTestId("sources-document");
    expect(within(rows[0]!).getByText("142 chunks")).toBeTruthy();
    expect(screen.getByTestId("sources-search").getAttribute("placeholder")).toBe(en["knowledge.sources.searchPlaceholder"]);
    expect(screen.getByTestId("sources-upload").textContent).toContain(en["knowledge.sources.upload"]);
    expect(screen.queryByText(catalogText(de, "knowledge.sources.upload"))).toBeNull();
  });

  it("the French face counts zero as one — the locale's own plural rule", async () => {
    applyLocale("fr");
    documents = [docRow({ id: "d9", title: "Altlast.txt", byte_size: null, chunk_count: 0 })];
    await renderSources();
    const row = await screen.findByTestId("sources-document");
    // CLDR fr puts 0 in the „one" category — the catalog's plural carries
    // the rule, never a hard-coded German zero.
    expect(within(row).getByText("0 chunk")).toBeTruthy();
    expect(screen.getByTestId("sources-search").getAttribute("placeholder")).toBe(catalogText(fr, "knowledge.sources.searchPlaceholder"));
    expect(screen.queryByText(catalogText(de, "knowledge.sources.searchPlaceholder"))).toBeNull();
  });

  it("the three catalogs carry the sources' keys in parity, each translated and sorted", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge.sources."));
    expect(keys.length).toBeGreaterThan(0);
    expect(keys).toEqual([...keys].sort());
    for (const locale of ["en", "fr"] as const) {
      const localeCatalog = merged[locale];
      if (localeCatalog === undefined) throw new Error("missing catalog");
      const localeKeys = Object.keys(localeCatalog).filter((key) => key.startsWith("knowledge.sources."));
      expect(localeKeys, locale).toEqual(keys);
      expect(localeKeys, `${locale} sorted`).toEqual([...localeKeys].sort());
    }
    const translated = [
      "knowledge.sources.title",
      "knowledge.sources.description",
      "knowledge.sources.searchTitle",
      "knowledge.sources.empty",
      "knowledge.sources.footnote",
    ] as const;
    for (const key of translated) {
      expect(en[key], key).not.toBe(catalogText(de, key));
      expect(catalogText(fr, key), key).not.toBe(catalogText(de, key));
    }
  });

  it("the German copy keeps the du register — no Sie form sneaks in", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    for (const [key, value] of Object.entries(deCatalog)) {
      if (!key.startsWith("knowledge.sources.")) continue;
      expect(value, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre)\b/);
    }
    expect(catalogText(de, "knowledge.sources.description")).toContain("deine");
    expect(catalogText(de, "knowledge.sources.emptyNote")).toContain("dein");
  });
});

describe("Task 7: the sources h1 stands conformed, once", () => {
  it("carries the one visible h1 at the shared text-3xl size", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]!.textContent).toBe(catalogText(de, "knowledge.sources.title"));
    expect(headings[0]!.className).toContain("text-3xl");
    expect(headings[0]!.className).not.toContain("text-2xl");
  });

  it("the primary upload doors name their transitioned properties (#1388)", async () => {
    await renderSources();
    await screen.findAllByTestId("sources-document");
    const upload = screen.getByTestId("sources-upload");
    expect(upload.className).not.toContain("transition-all");
    expect(upload.className).toContain("transition-[opacity,background-color]");
  });
});
