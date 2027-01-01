// @vitest-environment jsdom
/**
 * The wizard's fourth step — the one real POST — driven through the real
 * router over the real root route with the generated capability table (the
 * string-detail 409 routes home to writing's `/` shelf, so the real
 * composition is mounted). The answers ride search params, so the POST body
 * is asserted against the address a refresh would land on. Only the API client
 * is mocked at its module boundary; the mock keeps the backend's contract:
 * 201 carries the SetupResult facts, a string 409 means the instance is
 * already complete (the shelf, never a re-post), an object 409 is the
 * not-ready entry (state/problems on the failure card, retry with keys kept),
 * and the settings row exists once setup has run, so the locale mirror's
 * carry-over PATCH succeeds.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { StrictMode } from "react";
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

import { capabilityRoutes } from "@shell/lib/generated/routes";
import { t } from "@shell/lib/i18n";
import { applyLocale, chosenLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { rootRoute } from "@shell/routes/__root";

import { peekSecrets, resetSecrets, setSecrets } from "../connectionSecrets";

import { storePreSetupLocale } from "@shell/lib/preSetupLocale";
import { setupStatusQueryKey } from "@shell/lib/setupStatus";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr } from "@shell/lib/test/catalogs";
import { novel, settings } from "@shell/lib/test/fixtures";

import { PROVISIONING_TIMEOUT_MS } from "./ProvisioningStep";

const api = apiMock();

/** The backend's SetupResult for the dead-signal demo path — the facts the
 *  checklist must render exactly, no invented numbers. */
const RESULT = {
  novel_id: "11111111-1111-1111-1111-111111111111",
  novel_title: "Dead Signal",
  genre: "Science Fiction",
  target_words: 65_000,
  author_typology: "plotter",
  dramatic_form: "three-act",
  ai_role: "lektor",
  canon_strictness: 3,
  chapters: 7,
};

/** The novel row the novels endpoint answers after a 409 routes home — the
 *  shelf key the step invalidates; Task 6's shelf reads it. */
const NOVEL_ROW = novel({
  id: RESULT.novel_id,
  title: RESULT.novel_title,
  genre: RESULT.genre,
  chapter_count: RESULT.chapters,
  language: "en",
  created_at: "2026-11-14T10:00:00Z",
  updated_at: "2026-11-14T10:00:00Z",
});

/** The instance flips complete on a successful POST or a string 409 —
 *  never on an object (not-ready) 409. The status the `/` gate re-reads after
 *  the invalidation. */
let instanceComplete = false;

/** The settings row's locale, as the backend holds it: null until the seam's
 *  PATCH lands, the written choice from then on — so the refetch after the
 *  invalidation answers what the row truly holds, never a stale null. */
let rowLocale: string | null = null;
let expectedLocalePatches: Array<string | null> = [];
const expectLocalePatches = (...locales: Array<string | null>) => {
  expectedLocalePatches = locales;
};
let setupPostBody: Record<string, unknown>;
const DEMO_POST_BODY = { novel_title: "Dead Signal", demo: "dead-signal", ai_disabled: true, target_words: 65000, author_typology: "plotter", dramatic_form: "three-act", ai_role: "lektor", canon_strictness: 3 };

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: rowLocale }));
    }
    if (path === "/api/setup/status") {
      return reply.get("/api/setup/status", 200, { complete: instanceComplete });
    }
    if (path === "/api/writing/novels") {
      return reply.get("/api/writing/novels", 200, [NOVEL_ROW]);
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.POST.mockImplementation(async (path: string, init?: unknown) => {
    if (path !== "/api/setup") throw new Error(`unexpected request: ${path}`);
    const answer = strictReply(reply.post("/api/setup", 201, RESULT), { body: setupPostBody })(path, init);
    instanceComplete = true;
    return answer;
  });
  api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
    if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
    // The row exists once setup has run: the seam's PATCH succeeds and the
    // choice becomes the row's own.
    if (expectedLocalePatches.length === 0) throw new Error("unexpected settings PATCH");
    const locale = expectedLocalePatches.shift()!;
    const answer = strictReply(reply.patch("/api/settings", 200, settings({ locale })), {
      body: { locale },
    })(path, init);
    rowLocale = locale;
    return answer;
  });
}

function renderProvisioning(entry: string, strict = false) {
  const router = createRouter({
    routeTree: rootRoute.addChildren([...capabilityRoutes]),
    history: createMemoryHistory({ initialEntries: [entry] }),
  });
  const tree = (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
  const view = render(strict ? <StrictMode>{tree}</StrictMode> : tree);
  return { router, unmount: view.unmount };
}

/** The step's controls, named by the German catalog the mirror adopts. */
const workspaceButton = () => screen.getByRole("button", { name: catalogText(de, "setup.provisioning.cta.workspace") });
const loreButton = () => screen.getByRole("button", { name: catalogText(de, "setup.provisioning.cta.lore") });
/** The bound face's entry doors: links into the book the POST created. */
const workspaceLink = () => screen.getByRole("link", { name: catalogText(de, "setup.provisioning.cta.workspace") });
const loreLink = () => screen.getByRole("link", { name: catalogText(de, "setup.provisioning.cta.lore") });
const retryButton = () => screen.getByRole("button", { name: catalogText(de, "setup.provisioning.retry") });
const backLink = () => screen.getByRole("link", { name: catalogText(de, "setup.provisioning.backToBasis") });

/** The loading face renders from the initial `phase = "binding"` before the
 *  passive effect issues the POST — so the resolver a case holds exists only
 *  once the mock has been called. Wait for the POST, never for the committed
 *  DOM: the face is already there. */
async function waitForThePost(): Promise<void> {
  await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
}

/** A full blank-path address: raw title with padding, two genre pills, every
 *  setting away from its default so the POST body proves each field. */
const OHNE_KI = "ohne-ki=1";
const BLANK_ENTRY = `/setup/provisioning?title=${encodeURIComponent("  Der Klang des Eises  ")}&genres=${encodeURIComponent("Science Fiction & Speculative,Mystery & Noir")}&words=80000&typology=plantser&form=save-the-cat&role=coautor&canon=5&${OHNE_KI}`;
const DEMO_ENTRY = `/setup/provisioning?demo=dead-signal&title=ignored&typology=plotter&form=three-act&role=lektor&canon=3&${OHNE_KI}`;
/** A keyed connection's address: the non-secret answers the connection step
 *  writes, the way the wizard's own URLs carry them. */
const KEYED = "/setup/provisioning?title=Der%20Klang%20des%20Eises&preset=openai&llmKind=openai-chat&llmUrl=https%3A%2F%2Fapi.openai.com%2Fv1&llmModel=gpt-5.4&catalog=embeddinggemma-300m";
/** The keyed address with the endpoint branch instead of the catalogue. */
const KEYED_ENDPOINT = "/setup/provisioning?title=Der%20Klang%20des%20Eises&preset=custom&llmKind=openai-chat&llmUrl=https%3A%2F%2Fapi.openai.com%2Fv1&llmModel=gpt-5.4&embedMode=endpoint&embedUrl=http%3A%2F%2F127.0.0.1%3A11434%2Fv1&embedModel=nomic-embed-text&embedDimensions=1024";

beforeEach(() => {
  instanceComplete = false;
  rowLocale = null;
  expectedLocalePatches = ["de"];
  resetSecrets();
  setupPostBody = DEMO_POST_BODY;
  scriptApi();
  localStorage.clear();
  // The German visitor: the mirror is the pre-setup record; the seam must
  // carry it into the fresh row once the POST succeeds.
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

describe("the provisioning step — the one POST", () => {
  it("posts the wizard's answers once on arrival — trimmed title, joined genre, every setting", async () => {
    setupPostBody = { novel_title: "Der Klang des Eises", ai_disabled: true, genre: "Science Fiction & Speculative, Mystery & Noir", target_words: 80000, author_typology: "plantser", dramatic_form: "save-the-cat", ai_role: "coautor", canon_strictness: 5 };
    renderProvisioning(BLANK_ENTRY);

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST).toHaveBeenCalledWith("/api/setup", {
      body: {
        novel_title: "Der Klang des Eises",
        demo: undefined,
        // The „ohne KI" way: the flag passed the arrival guard, the body
        // states the exception — and no connection rides beside it.
        ai_disabled: true,
        connection: undefined,
        genre: "Science Fiction & Speculative, Mystery & Noir",
        target_words: 80000,
        author_typology: "plantser",
        dramatic_form: "save-the-cat",
        ai_role: "coautor",
        canon_strictness: 5,
      },
      // The POST rides the step's deadline: the abort signal is on the wire.
      signal: expect.any(AbortSignal),
    });
    // The address keeps the raw title — the trim happens at the POST boundary.
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
  });

  it("the keyed connection posts the connection body — exactly one way forward", async () => {
    // The gate's ready mark plus the keys in the store: the address carries
    // the non-secret answers, the store the keys, the body the connection.
    setSecrets({ llmKey: "sk-llm-test", embedKey: "sk-embed-test", ready: true });
    setupPostBody = { novel_title: "Der Klang des Eises", ai_disabled: false, connection: { llm: { preset_id: "openai", kind: "openai-chat", base_url: "https://api.openai.com/v1", api_key: "sk-llm-test", model: "gpt-5.4" }, embedding: { catalog_id: "embeddinggemma-300m" } } };
    renderProvisioning(KEYED);

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST).toHaveBeenCalledWith(
      "/api/setup",
      expect.objectContaining({
        body: expect.objectContaining({
          novel_title: "Der Klang des Eises",
          connection: {
            llm: {
              preset_id: "openai",
              kind: "openai-chat",
              base_url: "https://api.openai.com/v1",
              api_key: "sk-llm-test",
              model: "gpt-5.4",
            },
            embedding: { catalog_id: "embeddinggemma-300m" },
          },
        }),
      }),
    );
    // The flag rides as a boolean either way (the wire type has no third
    // state); the schema's model validator admits exactly one of the two
    // fields — a connection with the flag false is the keyed way.
    const callInit = api.POST.mock.calls[0]?.[1] as { body: Record<string, unknown> };
    const body = callInit.body;
    expect(body.ai_disabled).toBe(false);
    // The keys are taken (read-and-clear): nothing of the secret outlives
    // the successful bind.
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(peekSecrets()).toEqual({ ready: false });
  });

  it("the endpoint branch posts the form by value — the key from the store", async () => {
    setSecrets({ llmKey: "sk-llm-test", embedKey: "sk-embed-test", ready: true });
    setupPostBody = { novel_title: "Der Klang des Eises", ai_disabled: false, connection: { llm: { kind: "openai-chat", base_url: "https://api.openai.com/v1", api_key: "sk-llm-test", model: "gpt-5.4" }, embedding: { base_url: "http://127.0.0.1:11434/v1", api_key: "sk-embed-test", model: "nomic-embed-text", dimensions: 1024 } } };
    renderProvisioning(KEYED_ENDPOINT);

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    const callInit = api.POST.mock.calls[0]?.[1] as { body: Record<string, unknown> };
    const body = callInit.body;
    expect(body.connection).toEqual({
      llm: {
        preset_id: undefined,
        kind: "openai-chat",
        base_url: "https://api.openai.com/v1",
        api_key: "sk-llm-test",
        model: "gpt-5.4",
      },
      embedding: {
        base_url: "http://127.0.0.1:11434/v1",
        api_key: "sk-embed-test",
        model: "nomic-embed-text",
        dimensions: 1024,
      },
    });
    expect(body.ai_disabled).toBe(false);
  });

  it("the keys survive a refused binding for the retry", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/setup", 503, { detail: "boom" }), {
        body: {
          novel_title: "Der Klang des Eises",
          ai_disabled: false,
          connection: {
            llm: {
              kind: "openai-chat",
              base_url: "https://api.openai.com/v1",
              api_key: "sk-keep",
              model: "gpt-5.4",
            },
            embedding: { catalog_id: "embeddinggemma-300m" },
          },
        },
      }),
    );
    setSecrets({ llmKey: "sk-keep", ready: true });
    renderProvisioning(KEYED);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.failedTitle"));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(503);
    // The read-and-clear happens on success only: the failed attempt keeps
    // the keys where the retry's next read finds them.
    expect(peekSecrets().llmKey).toBe("sk-keep");
    expect(peekSecrets().ready).toBe(true);
  });

  it("a keyed connection without the store's ready mark returns to the connection step", async () => {
    // The reload emptied the store; the URL still says a keyed connection
    // was chosen. The guard sends the wizard back — it re-asks for the keys
    // and keeps every non-secret answer in the address.
    const { router } = renderProvisioning(KEYED);

    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/connection"));
    expect(api.POST).not.toHaveBeenCalled();
    // The answers survived the round trip (the search rides along).
    expect(router.state.location.search).toMatchObject({ preset: "openai", catalog: "embeddinggemma-300m" });
  });

  it("the ohne-ki flag passes the guard on a reload — nothing to re-ask", async () => {
    // The store is empty (a reload); the URL carries the explicit exception.
    // The provisioning proceeds with ai_disabled — there are no keys to
    // re-ask for.
    renderProvisioning(DEMO_ENTRY);

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    const callInit = api.POST.mock.calls[0]?.[1] as { body: Record<string, unknown> };
    const body = callInit.body;
    expect(body.ai_disabled).toBe(true);
    expect(body.connection).toBeUndefined();
  });

  it("posts exactly once under StrictMode's double effect", async () => {
    renderProvisioning(DEMO_ENTRY, true);

    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(api.POST).toHaveBeenCalledTimes(1);
  });

  it("the demo path posts the archive's slug and title — no genre beside it", async () => {
    renderProvisioning(DEMO_ENTRY);

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST).toHaveBeenCalledWith("/api/setup", {
      body: {
        novel_title: "Dead Signal",
        demo: "dead-signal",
        genre: undefined,
        target_words: 65000,
        author_typology: "plotter",
        dramatic_form: "three-act",
        ai_role: "lektor",
        canon_strictness: 3,
        // The explicit no-AI way forward, as the component posts it.
        ai_disabled: true,
        connection: undefined,
      },
      signal: expect.any(AbortSignal),
    });
  });

  it("keeps the English display title through the bound face while posting the archive title", async () => {
    const strict = strictReply(
      reply.post("/api/setup", 201, { ...RESULT, novel_title: "Im Stillen Wald", genre: "Literary", chapters: 2 }),
      {
        body: {
          novel_title: "Im Stillen Wald",
          demo: "im-stillen-wald",
          ai_disabled: true,
        },
      },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const result = strict(path, init);
      instanceComplete = true;
      return result;
    });
    storePreSetupLocale("en");
    expectLocalePatches("en", "de");
    renderProvisioning(
      "/setup/provisioning?demo=im-stillen-wald&title=ignored&typology=plotter&form=three-act&role=lektor&canon=3&ohne-ki=1",
    );

    await screen.findByText(en["setup.provisioning.bound.item1"]);
    expect(
      screen.getByText(
        t("setup.provisioning.contextDemo", { genre: "Literary", title: "In the Silent Forest" }),
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        t("setup.provisioning.heroTitleBound", { title: "In the Silent Forest" }),
      ),
    ).toBeTruthy();
    expect(
      screen.queryByText(
        t("setup.provisioning.contextDemo", { genre: "Literary", title: "Im Stillen Wald" }),
      ),
    ).toBeNull();

    // The POST still carries the archive's own title, never the display face.
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenCalledWith(
      "/api/setup",
      expect.objectContaining({
        body: expect.objectContaining({
          novel_title: "Im Stillen Wald",
          demo: "im-stillen-wald",
        }),
      }),
    );

    // The German face reads the archive title again.
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(
      screen.getByText(
        t("setup.provisioning.contextDemo", { genre: "Literary", title: "Im Stillen Wald" }),
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(t("setup.provisioning.heroTitleBound", { title: "Im Stillen Wald" })),
    ).toBeTruthy();
  });

  it("an empty deep link falls back to the basis without posting", async () => {
    const { router } = renderProvisioning("/setup/provisioning");

    await screen.findByRole("heading", { level: 2, name: catalogText(de, "setup.basis.heroTitle") });
    expect(router.state.location.pathname).toBe("/setup/basis");
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("a string 409 means already complete — routes to the shelf and never re-posts", async () => {
    const completeReply = strictReply(
      reply.post("/api/setup", 409, { detail: "setup already complete" }),
      {
        body: {
          novel_title: "Dead Signal",
          demo: "dead-signal",
          ai_disabled: true,
          target_words: 65000,
          author_typology: "plotter",
          dramatic_form: "three-act",
          ai_role: "lektor",
          canon_strictness: 3,
        },
      },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      instanceComplete = true;
      return completeReply(path, init);
    });
    const { router } = renderProvisioning(DEMO_ENTRY);

    // The gate re-reads the invalidated status and answers with the shelf —
    // writing's `/` surface after the W3 handover, never a re-post. The
    // catalog read rides waitFor so it re-evaluates once the mirror adoption
    // has settled the language (the step flips it mid-flow).
    await waitFor(() =>
      expect(screen.getByRole("heading", { level: 1, name: t("writing.shelf.title") })).toBeTruthy(),
    );
    expect(router.state.location.pathname).toBe("/");
    expect(api.POST).toHaveBeenCalledTimes(1);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
    expect(queryClient.getQueryData(setupStatusQueryKey)).toBe(true);
    const statusAsks = api.GET.mock.calls.filter(([path]) => path === "/api/setup/status");
    expect(statusAsks.length).toBeGreaterThanOrEqual(2);
  });

  it("an object 409 (entry not ready) stays on the step, names state and problems, and retries with the keys", async () => {
    const llmKey = "sk-llm-retry-secret";
    const embedKey = "sk-embed-retry-secret";
    const notReady = {
      detail: {
        detail: "entry embeddinggemma-300m is partial, not ready: onnx/model_quantized.onnx missing",
        state: "partial",
        problems: ["onnx/model_quantized.onnx missing", "tokenizer.json missing"],
      },
    };
    const expectedBody = {
      novel_title: "Der Klang des Eises",
      ai_disabled: false,
      connection: {
        llm: {
          preset_id: "openai",
          kind: "openai-chat",
          base_url: "https://api.openai.com/v1",
          api_key: llmKey,
          model: "gpt-5.4",
        },
        embedding: { catalog_id: "embeddinggemma-300m" },
      },
    };
    const notReadyReply = strictReply(reply.post("/api/setup", 409, notReady), {
      body: expectedBody,
    });
    const successReply = strictReply(reply.post("/api/setup", 201, RESULT), {
      body: expectedBody,
    });
    let attempt = 0;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      attempt += 1;
      if (attempt === 1) return notReadyReply(path, init);
      instanceComplete = true;
      return successReply(path, init);
    });
    setSecrets({ llmKey, embedKey, ready: true });
    const { router } = renderProvisioning(KEYED);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      t("setup.provisioning.cause.notReady", { state: "partial" }),
    );
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.notReady.problems"));
    expect(alert.textContent).toContain("onnx/model_quantized.onnx missing");
    expect(alert.textContent).toContain("tokenizer.json missing");
    // The wire's English sentence is not the face's copy, and no key leaks.
    expect(alert.textContent).not.toContain("is partial, not ready");
    expect(alert.textContent).not.toContain(llmKey);
    expect(alert.textContent).not.toContain(embedKey);
    // Not complete: the step stays put, the status cache is not flipped, and
    // the keys stay for the retry.
    expect(router.state.location.pathname).toBe("/setup/provisioning");
    expect(screen.queryByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeNull();
    expect(queryClient.getQueryData(setupStatusQueryKey)).toBe(false);
    expect(peekSecrets()).toEqual({ llmKey, embedKey, ready: true });
    expect(api.POST).toHaveBeenCalledTimes(1);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);

    // The retry posts the same body once the entry is ready, then binds.
    fireEvent.click(retryButton());
    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(api.POST).toHaveBeenCalledTimes(2);
    expect(api.POST.mock.results[1]?.type).toBe("return");
    expect(
      (api.POST.mock.results[1]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(201);
    expect(api.POST.mock.calls[1]?.[1]?.body).toEqual(api.POST.mock.calls[0]?.[1]?.body);
    expect(router.state.location.pathname).toBe("/setup/provisioning");
    expect(queryClient.getQueryData(setupStatusQueryKey)).toBe(true);
    expect(peekSecrets()).toEqual({ ready: false });
  });
});

describe("the provisioning step — the checklist renders the response's facts", () => {
  it("renders exactly the SetupResult facts — chapters, form label, role label, typography", async () => {
    renderProvisioning(DEMO_ENTRY);

    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.item2"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.item3"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.item4"))).toBeTruthy();

    // Item 1: the effective genre and the localized form label.
    expect(
      screen.getByText(`${RESULT.genre} • ${catalogText(de, "setup.structure.form.threeAct.label")}`),
    ).toBeTruthy();
    // Item 2: the response's chapter count, nothing invented.
    expect(screen.getByText(t("setup.provisioning.bound.item2Status", { count: 7 }))).toBeTruthy();
    // Item 3: the role label, localized from the response's id.
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.lektor.label"))).toBeTruthy();
    // Item 4: the drafted typography constants — the prose surface's own.
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.typography"))).toBeTruthy();
    // The completion face: the bar is full only once the POST has landed.
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.complete"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.bound.ready"))).toBeTruthy();
  });

  it("the blank path's zero chapters and absent answers render honestly", async () => {
    const strict = strictReply(
      reply.post("/api/setup", 201, {
        ...RESULT,
        novel_title: "Der Klang des Eises",
        genre: null,
        dramatic_form: null,
        ai_role: null,
        chapters: 0,
      }),
      { body: { novel_title: "Der Klang des Eises", ai_disabled: true } },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const result = strict(path, init);
      instanceComplete = true;
      return result;
    });
    renderProvisioning(`/setup/provisioning?title=${encodeURIComponent("Der Klang des Eises")}&ohne-ki=1`);

    // Await the bound face by its catalog literal first: the step suspends
    // on the status ask, so the mirror's adoption (and with it the catalog
    // language `t` formats in) lands with the first paint, not before it.
    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(screen.getByText(t("setup.provisioning.bound.item2Status", { count: 0 }))).toBeTruthy();
    // No genre, no form, no role: the two meta slots answer with a dash,
    // never with an invented label.
    expect(screen.getAllByText("—")).toHaveLength(2);
  });

  it("marks step five active and steps one to four done in the stepper", async () => {
    renderProvisioning(DEMO_ENTRY);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));

    const stepper = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    expect(
      within(stepper).getByText(catalogText(de, "setup.wizard.step5")).closest("[aria-current]")?.getAttribute("aria-current"),
    ).toBe("step");
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
    ] as const) {
      const done = within(stepper).getByText(catalogText(de, key));
      expect(done.closest("[aria-current]")).toBeNull();
      expect(done.closest("a")).not.toBeNull();
    }
  });

  it("names the tab and speaks the du-tone", async () => {
    renderProvisioning(DEMO_ENTRY);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));

    // The tab's name is pushed by `usePageTitle`'s effect, one commit after the
    // heading exists — and the shell's `applyBaseTitle` effect re-composes it
    // once the German catalog is active (`web/routes/__root.tsx`, on the
    // locale). Under load either lands a tick after `findByText` returns, so
    // the title is awaited instead of racing the effect.
    await waitFor(() =>
      expect(document.title).toBe(`${catalogText(de, "setup.provisioning")} — ${t("app.title")}`),
    );
    expect(screen.getByText(catalogText(de, "setup.provisioning.heroBody")).textContent).toContain("deine");
  });
});

describe("the provisioning step — the loading state (states-reference panel 3)", () => {
  it("shows the binding checklist while the POST is in flight — no percentage, CTAs disabled", async () => {
    let resolvePost!: (value: ReturnType<typeof reply.post<"/api/setup", 201>>) => void;
    const gateAnswer = reply.post("/api/setup", 201, RESULT);
    const strictGate = strictReply(gateAnswer, {
      body: { novel_title: "Dead Signal", demo: "dead-signal", ai_disabled: true },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictGate(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/setup", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    renderProvisioning(DEMO_ENTRY);

    // The active item spins with the drafted status; items four and five wait.
    expect(await screen.findByText(catalogText(de, "setup.provisioning.loading.item3Status"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.loading.item1"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.loading.item2"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.loading.item4"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.provisioning.loading.item5"))).toBeTruthy();
    expect(screen.getAllByText(catalogText(de, "setup.provisioning.loading.pending"))).toHaveLength(2);
    // The chapter count pre-response comes from the demo manifest only.
    expect(screen.getByText(t("setup.basis.demoChapters", { count: 7 }))).toBeTruthy();
    // Honest progress: no percentage anywhere while the work is outstanding.
    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.getByText(catalogText(de, "setup.provisioning.loading.sync"))).toBeTruthy();
    // Both CTAs stay disabled during the binding.
    expect(workspaceButton().hasAttribute("disabled")).toBe(true);
    expect(loreButton().hasAttribute("disabled")).toBe(true);

    await waitForThePost();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    resolvePost(gateAnswer);
    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(201);
  });

  it("the blank path's pre-response chapter slot stays neutral", async () => {
    let resolvePost!: (value: ReturnType<typeof reply.post<"/api/setup", 201>>) => void;
    const gateAnswer = reply.post("/api/setup", 201, RESULT);
    const strictGate = strictReply(gateAnswer, {
      body: { novel_title: "Der Klang des Eises", ai_disabled: true },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictGate(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/setup", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    renderProvisioning(`/setup/provisioning?title=${encodeURIComponent("Der Klang des Eises")}&ohne-ki=1`);

    expect(await screen.findByText(catalogText(de, "setup.provisioning.loading.item3Status"))).toBeTruthy();
    // No manifest, no count: the slot answers with a dash, not a guess.
    expect(screen.getByText("—")).toBeTruthy();

    await waitForThePost();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    resolvePost(gateAnswer);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(201);
  });
});

describe("the provisioning step — the header locks while the book binds", () => {
  it("in flight: the stepper offers no links, the done steps are disabled, the switcher stays live", async () => {
    let resolvePost!: (value: ReturnType<typeof reply.post<"/api/setup", 201>>) => void;
    const gateAnswer = reply.post("/api/setup", 201, RESULT);
    const strictGate = strictReply(gateAnswer, {
      body: { novel_title: "Dead Signal", demo: "dead-signal", ai_disabled: true },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictGate(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/setup", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    renderProvisioning(DEMO_ENTRY);

    expect(await screen.findByText(catalogText(de, "setup.provisioning.loading.item3Status"))).toBeTruthy();
    const stepper = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    // The POST commits the answers: walking back to edit them must wait.
    // The done steps keep their check and label but stop being links.
    expect(within(stepper).queryAllByRole("link")).toHaveLength(0);
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
    ] as const) {
      const done = within(stepper).getByText(catalogText(de, key));
      expect(done.closest("[aria-disabled]")?.getAttribute("aria-disabled")).toBe("true");
    }
    // The lock is the stepper's alone: the switcher stays as it is.
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "shell.language") })).toBeTruthy();

    // Once the POST lands, the done steps link again.
    await waitForThePost();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    resolvePost(gateAnswer);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(
      (await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(201);
    const unlocked = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    expect(within(unlocked).getAllByRole("link")).toHaveLength(4);
  });

  it("a refused binding unlocks the stepper again — the way back stays real", async () => {
    api.POST.mockImplementationOnce(async () => {
      throw new Error("offline");
    });
    renderProvisioning(DEMO_ENTRY);

    await screen.findByRole("alert");
    const stepper = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    expect(within(stepper).getAllByRole("link")).toHaveLength(4);
  });
});

describe("the provisioning step — the failure card (states-reference panel 4)", () => {
  it("names the failure honestly and retry re-posts", async () => {
    api.POST.mockImplementationOnce(async () => {
      throw new Error("offline");
    });
    setupPostBody = { novel_title: "Der Klang des Eises", ai_disabled: true, ai_role: "lektor" };
    renderProvisioning(`/setup/provisioning?title=${encodeURIComponent("Der Klang des Eises")}&role=lektor&ohne-ki=1`);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.failedTitle"));
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.failedBody"));
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.cause.network"));
    // Nothing is marked complete: the POST is atomic, no stopped checklist
    // with false check marks.
    expect(screen.queryByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeNull();

    fireEvent.click(retryButton());
    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(api.POST).toHaveBeenCalledTimes(2);
  });

  it("an HTTP refusal names its status as the cause", async () => {
    api.POST.mockImplementationOnce(
      strictReply(reply.post("/api/setup", 503, { detail: "boom" }), {
        body: {
          novel_title: "Dead Signal",
          demo: "dead-signal",
          ai_disabled: true,
          target_words: 65000,
          author_typology: "plotter",
          dramatic_form: "three-act",
          ai_role: "lektor",
          canon_strictness: 3,
        },
      }),
    );
    renderProvisioning(DEMO_ENTRY);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("503");
    expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.failedTitle"));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(503);
  });

  it("back to step one keeps the accumulated state", async () => {
    api.POST.mockImplementationOnce(async () => {
      throw new Error("offline");
    });
    const { router } = renderProvisioning(DEMO_ENTRY);

    await screen.findByRole("alert");
    fireEvent.click(backLink());
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/basis"));
    expect(router.state.location.search).toMatchObject({
      demo: "dead-signal",
      typology: "plotter",
      form: "three-act",
      role: "lektor",
      canon: 3,
    });
  });
});

describe("the provisioning step — the locale seam and the bound actions", () => {
  it("carries the mirror into the fresh row after the POST, then clears it", async () => {
    storePreSetupLocale("fr");
    expectLocalePatches("fr");
    renderProvisioning(DEMO_ENTRY);

    // The mirror is adopted before paint: the checklist speaks French.
    expect(await screen.findByText(catalogText(fr, "setup.provisioning.bound.item1"))).toBeTruthy();
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "fr" } }),
    );
    // The seam runs after the POST, never before it.
    const firstCallOrder = api.POST.mock.invocationCallOrder[0];
    const patchCallOrder = api.PATCH.mock.invocationCallOrder[0];
    expect(firstCallOrder).toBeDefined();
    expect(patchCallOrder).toBeDefined();
    expect(firstCallOrder!).toBeLessThan(patchCallOrder!);
    await waitFor(() => expect(localStorage.getItem("narrare.locale.preSetup")).toBeNull());
    // The row now holds the choice: the settings refetch adopts it, so the
    // checklist still speaks French — no flash back to the browser's language.
    await waitFor(() => expect(chosenLocale()).toBe("fr"));
    expect(screen.getByText(catalogText(fr, "setup.provisioning.bound.item1"))).toBeTruthy();
  });

  it("a refused carry-over keeps the mirror — no locale flash", async () => {
    storePreSetupLocale("fr");
    api.PATCH.mockImplementation(
      strictReply(
        reply.patch("/api/settings", 422, {
          detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }],
        }),
        { body: { locale: "fr" } },
      ),
    );
    renderProvisioning(DEMO_ENTRY);

    expect(await screen.findByText(catalogText(fr, "setup.provisioning.bound.item1"))).toBeTruthy();
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    expect(localStorage.getItem("narrare.locale.preSetup")).toBe("fr");
  });

  it("the bound actions lead into the created book — the workspace and the lore graph", async () => {
    renderProvisioning(DEMO_ENTRY);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));

    // Both entry doors are real now: each names the route it always meant,
    // scoped to the novel this POST created — no dead control, no promise of
    // "coming soon" on a face that just reported the book ready.
    expect(workspaceLink().getAttribute("href")).toBe(`/novels/${RESULT.novel_id}`);
    expect(loreLink().getAttribute("href")).toBe(`/novels/${RESULT.novel_id}/knowledge/graph`);
    expect(screen.queryByText(catalogText(de, "setup.welcome.comingSoon"))).toBeNull();
    const home = screen.getByRole("link", { name: catalogText(de, "setup.provisioning.cta.back") });
    expect(home.getAttribute("href")).toBe("/");
  });

  it("the doors open the book while the status refetch stalls — the POST's answer is published, never awaited", async () => {
    // Hold the status refetch the successful POST triggers. If the success
    // path awaited it, a stalled GET would leave the user on a locked spinner
    // after the book exists; the 201 itself seeds the cache the doors read.
    let askedStatus = 0;
    let release: (() => void) | null = null;
    const answer = api.GET.getMockImplementation() as (path: string) => Promise<unknown>;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/setup/status") {
        askedStatus += 1;
        if (askedStatus === 2) {
          await new Promise<void>((resolve) => {
            release = resolve;
          });
        }
      }
      return answer(path);
    });

    const { router } = renderProvisioning(DEMO_ENTRY);
    await waitFor(() => expect(askedStatus).toBe(2));
    // The refetch is still open, yet the bound face and its doors stand: the
    // status cache already answers complete.
    expect(await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    expect(workspaceLink().getAttribute("href")).toBe(`/novels/${RESULT.novel_id}`);

    // And the door really opens the book: the route's gate reads the published
    // answer, not a stale "not set up" that would bounce to the welcome.
    fireEvent.click(workspaceLink());
    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/novels/${RESULT.novel_id}`),
    );

    release!();
  });
});

describe("the provisioning step — the timeout", () => {
  /** The fake clock's step, with the microtasks it unblocks inside act: the
   *  timeout's abort and the face it sets land in the render we assert on. */
  async function tick(ms: number): Promise<void> {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  }

  /** A POST that never answers but honours the abort signal — the wire the
   *  timeout exists for. */
  function hangingPost(body: Record<string, unknown>): void {
    const strict = strictReply(reply.post("/api/setup", 201, RESULT), { body });
    api.POST.mockImplementation(
      (path: string, init?: { body?: unknown; signal?: AbortSignal }) => {
        strict(path, init);
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("The operation was aborted.", "AbortError")),
          );
        });
      },
    );
  }

  /** The step's own bodies, as the POST received them. */
  const postedBodies = () => api.POST.mock.calls.map((call) => call[1]?.body);

  it("abandons a POST that never answers and re-posts the same body on retry", async () => {
    vi.useFakeTimers();
    try {
      hangingPost({
        novel_title: "Der Klang des Eises",
        ai_disabled: true,
        genre: "Science Fiction & Speculative, Mystery & Noir",
        target_words: 80000,
        author_typology: "plantser",
        dramatic_form: "save-the-cat",
        ai_role: "coautor",
        canon_strictness: 5,
      });
      renderProvisioning(BLANK_ENTRY);
      await tick(0);
      expect(api.POST).toHaveBeenCalledTimes(1);
      // Still binding: the face has not given up before its deadline.
      expect(screen.queryByRole("alert")).toBeNull();

      await tick(PROVISIONING_TIMEOUT_MS);

      // The deadline names the cause and hands the user the retry.
      const alert = screen.getByRole("alert");
      expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.cause.timeout"));
      expect(alert.textContent).toContain(catalogText(de, "setup.provisioning.failedTitle"));

      // The retry carries the wizard's own body — nothing is re-asked, and the
      // parameters survive the abandoned attempt.
      const strictRetry = strictReply(reply.post("/api/setup", 201, RESULT), {
        body: {
          novel_title: "Der Klang des Eises",
          ai_disabled: true,
          genre: "Science Fiction & Speculative, Mystery & Noir",
          target_words: 80000,
          author_typology: "plantser",
          dramatic_form: "save-the-cat",
          ai_role: "coautor",
          canon_strictness: 5,
        },
      });
      api.POST.mockImplementation((path: string, init?: unknown) => {
        const answer = strictRetry(path, init);
        instanceComplete = true;
        return answer;
      });
      fireEvent.click(retryButton());
      await tick(0);
      expect(api.POST).toHaveBeenCalledTimes(2);
      expect(api.POST.mock.results[0]?.type).toBe("return");
      expect(api.POST.mock.results[1]?.type).toBe("return");
      expect(
        (api.POST.mock.results[1]!.value as { response: Response }).response.status,
      ).toBe(201);
      expect(postedBodies()[1]).toEqual(postedBodies()[0]);
      expect(screen.getByText(catalogText(de, "setup.provisioning.bound.item1"))).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("a retry that finds the instance complete routes to the shelf, never a second novel", async () => {
    vi.useFakeTimers();
    try {
      hangingPost({
        novel_title: "Dead Signal",
        demo: "dead-signal",
        ai_disabled: true,
        target_words: 65000,
        author_typology: "plotter",
        dramatic_form: "three-act",
        ai_role: "lektor",
        canon_strictness: 3,
      });
      const { router } = renderProvisioning(DEMO_ENTRY);
      await tick(0);
      await tick(PROVISIONING_TIMEOUT_MS);
      expect(screen.getByRole("alert")).toBeTruthy();

      // The first POST committed before its answer was lost: the instance is
      // complete, so the retry meets the 409 guard instead of binding again.
      instanceComplete = true;
      const strictComplete = strictReply(
        reply.post("/api/setup", 409, { detail: "setup already complete" }),
        {
          body: {
            novel_title: "Dead Signal",
            demo: "dead-signal",
            ai_disabled: true,
            target_words: 65000,
            author_typology: "plotter",
            dramatic_form: "three-act",
            ai_role: "lektor",
            canon_strictness: 3,
          },
        },
      );
      api.POST.mockImplementation((path: string, init?: unknown) => strictComplete(path, init));
      fireEvent.click(retryButton());
      await tick(0);
      await tick(0);

      expect(api.POST).toHaveBeenCalledTimes(2);
      expect(api.POST.mock.results[0]?.type).toBe("return");
      expect(api.POST.mock.results[1]?.type).toBe("return");
      expect(
        (api.POST.mock.results[1]!.value as { response: Response }).response.status,
      ).toBe(409);
      expect(router.state.location.pathname).toBe("/");
    } finally {
      vi.useRealTimers();
    }
  });

  it("a real unmount abandons the open POST — the signal aborts and its settlement is dropped", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const strict = strictReply(reply.post("/api/setup", 201, RESULT), {
      body: {
        novel_title: "Dead Signal",
        demo: "dead-signal",
        ai_disabled: true,
        target_words: 65000,
        author_typology: "plotter",
        dramatic_form: "three-act",
        ai_role: "lektor",
        canon_strictness: 3,
      },
    });
    let signal: AbortSignal | null = null;
    api.POST.mockImplementation((path: string, init?: { body?: unknown; signal?: AbortSignal }) => {
      strict(path, init);
      signal = init?.signal ?? null;
      return new Promise((_resolve, reject) => {
        signal?.addEventListener("abort", () =>
          reject(new DOMException("The operation was aborted.", "AbortError")),
        );
      });
    });
    const { unmount } = renderProvisioning(DEMO_ENTRY);
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(signal!.aborted).toBe(false);

    unmount();
    // Deferred one task so StrictMode's simulated unmount can cancel it; a
    // real unmount leaves it standing, so the request does not run out its
    // deadline on a face nobody sees.
    await waitFor(() => expect(signal!.aborted).toBe(true));
    // The aborted attempt settles after the tree is gone: the step drops it
    // rather than touching an unmounted component, so nothing is reported.
    await act(async () => {});
    expect(
      errors.mock.calls.filter(([message]) => /unmounted|setState/.test(String(message))),
    ).toHaveLength(0);
    errors.mockRestore();
  });
});

describe("Task 10 — heading ownership on the bound face (D2)", () => {
  it("the WizardHeader owns the one h1; the bound hero is the step title below it", async () => {
    renderProvisioning(DEMO_ENTRY);
    await screen.findByText(catalogText(de, "setup.provisioning.bound.item1"));
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(
      screen.getByRole("heading", { level: 1, name: catalogText(de, "setup.welcome.wordmark") }),
    ).toBeTruthy();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    // The bound hero title is a step title (level 2), never a second h1.
    expect(screen.queryByRole("heading", { level: 1, name: /bound|gebunden/i })).toBeNull();
  });
});
