// @vitest-environment jsdom
/**
 * The wizard's connection step, driven through the real router over the real
 * root route (the sibling steps' pattern): the non-secret answers ride search
 * params, so every assertion about state is an assertion about the address a
 * refresh would land on — and the key's absence from that address is part of
 * the contract (spec §5.6: keys never touch the URL). The API client is
 * mocked at its module boundary; the embedding half is stubbed at its module
 * boundary (`./connection/EmbeddingFace`, Task 9's face) with a controllable
 * green flag, because the step's gate is the AND of both halves and this
 * file is Task 8's.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";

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

// The embedding half's slot, stubbed green on demand: the real face is
// Task 9's; the gate's second half is what this file needs of it.
const embed = vi.hoisted(() => ({ green: false }));
vi.mock("./connection/EmbeddingFace", async () => {
  const { useEffect } = await import("react");
  return {
    EmbeddingFace: ({ onGreen }: { onGreen: (green: boolean) => void }) => {
      useEffect(() => {
        onGreen(embed.green);
      }, [onGreen]);
      return null;
    },
  };
});

import { client } from "@shell/lib/api/client";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { rootRoute } from "@shell/routes/__root";

import { storePreSetupLocale } from "@shell/lib/preSetupLocale";
import { de } from "@shell/lib/test/catalogs";
import { peekSecrets, resetSecrets, setSecrets } from "../connectionSecrets";
import { routes } from "../routes";

/** The client's methods as plain mocks; the real client's generics stay out. */
const api = client as unknown as Record<
  "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
  ReturnType<typeof vi.fn>
>;

function ok(): Response {
  return new Response(null, { status: 200 });
}

/** Two presets suffice: the first (the selection the step materializes) and
 *  one with a note key. The nine-presets list itself is the backend's data. */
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
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return { data: { locale: null, theme: null }, response: ok() };
    }
    if (path === "/api/setup/status") {
      return { data: { complete: false }, response: ok() };
    }
    if (path === "/api/settings/presets") {
      return { data: PRESETS, response: ok() };
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.POST.mockImplementation(async (path: string) => {
    throw new Error(`unexpected POST: ${path}`);
  });
}

function scriptProbe(outcome: { ok: boolean; error?: string | null }): void {
  api.POST.mockImplementation(async (path: string) => {
    if (path === "/api/settings/providers/probe") {
      return {
        data: { ok: outcome.ok, latency_ms: 214, error: outcome.error ?? null },
        response: ok(),
      };
    }
    throw new Error(`unexpected POST: ${path}`);
  });
}

/** A non-200 probe answer with the refusal's field list — the status is the
 *  fact under test: the 422 is the designed refusal, any other status a
 *  server fault. */
function scriptProbeStatus(status: number): void {
  api.POST.mockImplementation(async (path: string) => {
    if (path === "/api/settings/providers/probe") {
      return {
        error: {
          detail: [{ loc: ["body", "base_url"], msg: "missing", type: "value_error" }],
        },
        response: new Response(null, { status }),
      };
    }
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
const providerSelect = () =>
  screen.getByLabelText(de["setup.connection.llm.provider"]) as HTMLSelectElement;
const urlField = () =>
  screen.getByLabelText(de["setup.connection.llm.baseUrl"]) as HTMLInputElement;
const keyField = () =>
  screen.getByLabelText(de["setup.connection.llm.apiKey"]) as HTMLInputElement;
const modelField = () =>
  screen.getByLabelText(de["setup.connection.llm.model"]) as HTMLInputElement;
const probeButton = () =>
  screen.getByRole("button", { name: de["setup.connection.llm.probe"] }) as HTMLButtonElement;
const retryButton = () =>
  screen.getByRole("button", { name: de["setup.connection.llm.retry"] });
const continueButton = () =>
  screen.getByRole("button", { name: de["setup.connection.continue"] }) as HTMLButtonElement;

/** The address as the wizard's seam reads it. */
function address(router: ReturnType<typeof renderConnection>): Record<string, unknown> {
  return router.state.location.search as Record<string, unknown>;
}

beforeEach(() => {
  scriptApi();
  localStorage.clear();
  embed.green = false;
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
      await screen.findByRole("heading", { level: 1, name: de["setup.connection.heroTitle"] }),
    ).toBeTruthy();
    expect(screen.getByRole("heading", { name: de["setup.connection.llm.title"] })).toBeTruthy();
    expect(screen.getByRole("heading", { name: de["setup.connection.embed.title"] })).toBeTruthy();

    // The five steps in the shared stepper: this one is the fourth.
    const stepper = screen.getByRole("navigation", { name: de["setup.wizard.progress"] });
    for (const key of [
      "setup.wizard.step1",
      "setup.wizard.step2",
      "setup.wizard.step3",
      "setup.wizard.step4",
      "setup.wizard.step5",
    ] as const) {
      expect(stepper.textContent).toContain(de[key]);
    }
  });

  it("fills the select from the presets read and materializes the first one", async () => {
    const router = renderConnection();

    // The first preset is materialized into the address (the canon-default
    // pattern): kind, URL and suggested model ride with it, so a refresh
    // lands on the same selection. The fill itself is the wire's answer —
    // here two scripted presets stand in; the point is the fill, not the
    // count of nine.
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));
    expect(providerSelect().options).toHaveLength(PRESETS.length + 1);
    const own = providerSelect().options[PRESETS.length] as HTMLOptionElement;
    expect(own.value).toBe("custom");
    expect(own.text).toBe(de["setup.connection.llm.custom"]);
    expect(urlField().value).toBe("https://api.openai.com/v1");
    expect(modelField().value).toBe("gpt-5.4");
    expect(address(router)).toMatchObject({
      preset: "openai",
      llmKind: "openai-chat",
      llmUrl: "https://api.openai.com/v1",
      llmModel: "gpt-5.4",
    });
  });

  it("choosing the own entry clears the filled fields and records it as custom", async () => {
    const router = renderConnection();
    // Full-suite load (the pre-commit hook runs every file on 112 workers):
    // the two chained reads — presets, then the materialized own entry —
    // need more headroom than the default 5s waits.
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }), { timeout: 10000 });

    fireEvent.change(providerSelect(), { target: { value: "custom" } });
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "custom" }), { timeout: 10000 });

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
  }, 20000);

  it("degrades to the own entry when the presets read fails — with a notice, not silence", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return { data: { locale: null, theme: null }, response: ok() };
      }
      if (path === "/api/setup/status") {
        return { data: { complete: false }, response: ok() };
      }
      if (path === "/api/settings/presets") {
        return { error: { detail: "boom" }, response: new Response(null, { status: 500 }) };
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const router = renderConnection();

    await waitFor(() =>
      expect(address(router)).toMatchObject({ preset: "custom", llmKind: "openai-chat" }),
    );
    // The select carries the own entry only — „Benutzerdefiniert" works
    // without the list; the fields stay typeable.
    expect(providerSelect().options).toHaveLength(1);
    expect(providerSelect().value).toBe("custom");
    // The failure is said, in the app's usual notice form.
    expect(screen.getByRole("alert").textContent).toBe(
      de["setup.connection.llm.presetsUnavailable"],
    );
  });

  it("writes the key into the secrets store and nowhere else", async () => {
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    fireEvent.change(keyField(), { target: { value: "sk-secret-123" } });

    // The store holds it; the address — the only thing a refresh or a
    // shared link carries — never saw it.
    expect(peekSecrets().llmKey).toBe("sk-secret-123");
    expect(JSON.stringify(address(router))).not.toContain("sk-secret-123");
    expect(localStorage.getItem("sk-secret-123")).toBeNull();
  });
});

describe("the connection step — the by-value probe", () => {
  it("sends kind, URL, model and the store's key, and shows the green face", async () => {
    scriptProbe({ ok: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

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
    expect(screen.getByText(de["setup.connection.gateHint"])).toBeTruthy();
  });

  it("names a gate refusal as such — a 422 means the endpoint was never contacted", async () => {
    scriptProbeStatus(422);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    fireEvent.click(probeButton());

    // The refusal's own sentence, not the unreachable-endpoint claim: the
    // check could not run, the details are the fault.
    expect(await screen.findByText(de["setup.connection.llm.refused"])).toBeTruthy();
    expect(screen.queryByText(de["setup.connection.llm.failed"])).toBeNull();
    // The retry stays real, the gate stays shut.
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);
  });

  it("a server fault is no refusal — a 500 speaks the failure sentence", async () => {
    scriptProbeStatus(500);
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    fireEvent.click(probeButton());

    // A 500 warrants no remedy clause: the boards' failure sentence is the
    // honest fallback, retry and shut gate included.
    expect(await screen.findByText(de["setup.connection.llm.failed"])).toBeTruthy();
    expect(screen.queryByText(de["setup.connection.llm.refused"])).toBeNull();
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);
  });

  it("shows the boards' red face with the endpoint's own sentence and the retry", async () => {
    scriptProbe({ ok: false, error: "401 from endpoint" });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    fireEvent.click(probeButton());

    expect(await screen.findByText(de["setup.connection.llm.failed"])).toBeTruthy();
    expect(screen.getByText("401 from endpoint")).toBeTruthy();
    expect(retryButton()).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(true);

    // The retry asks again — same strip, a new request, a green answer.
    scriptProbe({ ok: true });
    fireEvent.click(retryButton());
    expect(await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }))).toBeTruthy();
  });

  it("voids the green verdict the moment an input moves", async () => {
    scriptProbe({ ok: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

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
    embed.green = true;
    scriptProbe({ ok: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    // Fill the key, probe both halves green, proceed: the store holds the
    // key and says ready while provisioning reads it.
    fireEvent.change(keyField(), { target: { value: "sk-walk-1" } });
    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));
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
    await screen.findByRole("heading", { name: de["setup.basis.heroTitle"] });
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
  }, 20000);

  it("a seeded store cannot leak into a fresh mount", async () => {
    // The reload path empties the store anyway; this pins the mount rule
    // itself — whatever a caller left behind, arriving at the step clears it.
    setSecrets({ llmKey: "sk-stale", ready: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    expect(peekSecrets().llmKey).toBeUndefined();
    expect(peekSecrets().ready).toBe(false);
    expect(keyField().value).toBe("");
  });
});

describe("the connection step — the gate", () => {
  it("opens Weiter only when both halves are green, and proceeding marks the store ready", async () => {
    embed.green = true;
    scriptProbe({ ok: true });
    const router = renderConnection();
    await waitFor(() => expect(address(router)).toMatchObject({ preset: "openai" }));

    // Embedding green alone is not enough.
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(true));
    fireEvent.click(probeButton());
    await screen.findByText(t("setup.connection.llm.ok", { ms: 214 }));

    // Both green: the hint is gone, the button answers.
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));
    expect(screen.queryByText(de["setup.connection.gateHint"])).toBeNull();

    fireEvent.click(continueButton());

    // The store says ready — the provisioning step may take the keys — and
    // the wizard moved on. The address it lands on carries no basis answers,
    // so the provisioning step's own guard walks it back to step one (its
    // own test file's contract); the point here is the handoff.
    expect(peekSecrets().ready).toBe(true);
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/setup/connection"));
    expect(api.POST).not.toHaveBeenCalledWith("/api/setup", expect.anything());
  });
});
