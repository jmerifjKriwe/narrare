// @vitest-environment jsdom
/**
 * The wizard's third step, driven through the real router over the real root
 * route (the StructureStep.test.tsx pattern): the answers ride search params,
 * so every assertion about state is an assertion about the address a refresh
 * would land on. Only the API client is mocked at its module boundary, and the
 * mock keeps the backend's pre-setup contract: the settings row does not exist
 * yet, so `PATCH /api/settings` refuses with 409 and the switcher's mirror must
 * hold the choice anyway.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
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

import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { rootRoute } from "@shell/routes/__root";

import { storePreSetupLocale } from "@shell/lib/preSetupLocale";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";
import { routes } from "../routes";

const api = apiMock();

let expectedLocale: "de" | "en" = "en";

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings());
    }
    if (path === "/api/setup/status") {
      return reply.get("/api/setup/status", 200, { complete: false });
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) =>
    strictReply(reply.patch("/api/settings", 409, { detail: "setup required" }), {
      body: { locale: expectedLocale },
    })(path, init),
  );
}

function renderAiRules(entry = "/setup/ai-rules") {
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
const continueButton = () => screen.getByRole("button", { name: catalogText(de, "setup.aiRules.continue") });
const backButton = () => screen.getByRole("link", { name: catalogText(de, "setup.aiRules.back") });
const roleRadio = (key: "archivar" | "lektor" | "coautor" | "sparring") =>
  screen.getByRole("radio", { name: catalogText(de, `setup.aiRules.role.${key}.label`) });

/** The native radio's state is the input's own. */
function isChecked(el: HTMLElement): boolean {
  return (el as HTMLInputElement).checked;
}
const canonSlider = () => screen.getByRole("slider", { name: catalogText(de, "setup.aiRules.canon.label") });
/** A native range speaks its stop through the value property, not an attribute. */
const canonValue = () => (canonSlider() as HTMLInputElement).value;

/** The address as the wizard's seam reads it. */
function address(router: ReturnType<typeof renderAiRules>): Record<string, unknown> {
  return router.state.location.search as Record<string, unknown>;
}

beforeEach(() => {
  expectedLocale = "en";
  scriptApi();
  localStorage.clear();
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
});

describe("the AI-rules step — the draft's catalog", () => {
  it("renders the four roles with their meta lines and the tab title", async () => {
    renderAiRules();

    expect(
      await screen.findByRole("heading", { level: 2, name: catalogText(de, "setup.aiRules.heroTitle") }),
    ).toBeTruthy();
    // The tab's name is pushed by `usePageTitle`'s effect, one commit after the
    // heading exists — and the shell's `applyBaseTitle` effect re-composes it
    // once the German catalog is active (`web/routes/__root.tsx`, on the
    // locale). Under load either lands a tick after `findByRole` returns, so
    // the title is awaited instead of racing the effect.
    await waitFor(() =>
      expect(document.title).toBe(`${catalogText(de, "setup.aiRules")} — ${t("app.title")}`),
    );

    // The four roles, by their drafted labels, in the draft's order.
    for (const key of ["archivar", "lektor", "coautor", "sparring"] as const) {
      expect(roleRadio(key)).toBeTruthy();
    }

    // The four meta lines the brief binds.
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.archivar.meta"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.lektor.meta"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.coautor.meta"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.sparring.meta"))).toBeTruthy();

    // The recommendation badge sits on the lektor card, the draft's own.
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.recommended"))).toBeTruthy();

    // The two section headings and the audit card's honest title.
    expect(screen.getByText(catalogText(de, "setup.aiRules.role.title"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.title"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.audit.title"))).toBeTruthy();
  });

  it("speaks the du-tone in the rendered German intro", async () => {
    renderAiRules();
    const body = await screen.findByText(catalogText(de, "setup.aiRules.heroBody"));
    expect(body.textContent).toContain("deine");
  });

  it("marks step three active and steps one and two done in the stepper", async () => {
    renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    const stepper = screen.getByRole("navigation", { name: catalogText(de, "setup.wizard.progress") });
    for (const key of ["setup.wizard.step1", "setup.wizard.step2", "setup.wizard.step3", "setup.wizard.step4"] as const) {
      expect(within(stepper).getByText(catalogText(de, key))).toBeTruthy();
    }
    expect(
      within(stepper).getByText(catalogText(de, "setup.wizard.step3")).closest("[aria-current]")?.getAttribute("aria-current"),
    ).toBe("step");
    // Steps one and two are done: they carry the check, not the active ring.
    expect(within(stepper).getByText(catalogText(de, "setup.wizard.step1")).closest("[aria-current]")).toBeNull();
    expect(within(stepper).getByText(catalogText(de, "setup.wizard.step2")).closest("[aria-current]")).toBeNull();
  });
});

describe("the AI-rules step — selection and the address", () => {
  it("keeps continue disabled until a role is chosen — the canon default stands", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    // Wait for the materialized ADDRESS: the slider value is the rendered
    // fallback (state.canon ?? 3) and reads 3 before the navigation commits.
    await waitFor(() => expect(address(router).canon).toBe(3));
    expect(canonValue()).toBe("3");
    expect(continueButton().hasAttribute("disabled")).toBe(true);

    fireEvent.click(roleRadio("coautor"));
    await waitFor(() => expect(isChecked(roleRadio("coautor"))).toBe(true));
    // „Empfohlen" is the draft's standing recommendation: it stays on lektor
    // while coautor holds the selection, never following the live choice.
    expect(within(roleRadio("lektor").closest("label") as HTMLElement).getByText(catalogText(de, "setup.aiRules.role.recommended"))).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(false);
  });

  it("persists the role and the canon into the address", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    // Settle the mount's canon=3 materialization first, then serialize the
    // role and canon navigations: back-to-back router navigations build on
    // the last committed search and can otherwise overwrite each other.
    await waitFor(() => expect(address(router).canon).toBe(3));
    fireEvent.click(roleRadio("sparring"));
    await waitFor(() => expect(address(router).role).toBe("sparring"));
    fireEvent.change(canonSlider(), { target: { value: "5" } });
    await waitFor(() => expect(address(router).canon).toBe(5));
  });

  it("keeps both answers when role and canon change back-to-back — the address stands before activation", async () => {
    const router = renderAiRules("/setup/ai-rules?canon=3");
    await screen.findByRole("heading", { level: 1 });

    // The rapid pair, deliberately unserialized: no wait between the two
    // refinements — the second must compose onto the first (the wizard hook's
    // contract: two refinements in one tick share one address), not clobber it.
    fireEvent.click(roleRadio("lektor"));
    fireEvent.change(canonSlider(), { target: { value: "4" } });

    // Only now wait for both observable target values: both stand in the
    // address before activation counts. A lost role times out on the first
    // wait, a lost canon on the second — the address never reaches the
    // target value (vitest aborts at its 5s test timeout, before the wait's
    // own deadline, so the failure names the test, not the wait or the values).
    await waitFor(() => expect(address(router).role).toBe("lektor"));
    await waitFor(() => expect(address(router).canon).toBe(4));
    expect(isChecked(roleRadio("lektor"))).toBe(true);
    expect(canonValue()).toBe("4");
    expect(continueButton().hasAttribute("disabled")).toBe(false);

    // Activation is not a substitute for stored state: the step-to-step push
    // carries exactly the composed address.
    fireEvent.click(continueButton());
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/connection"));
    expect(router.state.location.search).toMatchObject({ role: "lektor", canon: 4 });
  });

  it("restores both answers from the address — the refresh shape", async () => {
    renderAiRules("/setup/ai-rules?role=coautor&canon=5");
    await screen.findByRole("heading", { level: 1 });

    expect(isChecked(roleRadio("coautor"))).toBe(true);
    expect(canonValue()).toBe("5");
    expect(screen.getByText(t("setup.aiRules.canon.badge", { n: 5 }))).toBeTruthy();
    expect(continueButton().hasAttribute("disabled")).toBe(false);
  });

  it("materializes the balanced default (3) into the address on a fresh visit", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    await waitFor(() => expect(address(router).canon).toBe(3));
    expect(canonValue()).toBe("3");
    expect(screen.getByText(t("setup.aiRules.canon.badge", { n: 3 }))).toBeTruthy();
    // No role is preselected: the address is the only source of a selection.
    expect(address(router).role).toBeUndefined();
  });

  it("back to step two keeps the accumulated state", async () => {
    const router = renderAiRules("/setup/ai-rules?demo=dead-signal&typology=plotter&form=three-act");
    await screen.findByRole("heading", { level: 1 });

    await waitFor(() => expect(address(router).canon).toBe(3));
    fireEvent.click(roleRadio("lektor"));
    await waitFor(() => expect(address(router).role).toBe("lektor"));
    fireEvent.change(canonSlider(), { target: { value: "4" } });
    await waitFor(() => expect(address(router).canon).toBe(4));
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));

    fireEvent.click(backButton());
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/structure"));
    expect(router.state.location.search).toMatchObject({
      demo: "dead-signal",
      typology: "plotter",
      form: "three-act",
      role: "lektor",
      canon: 4,
    });
  });

  it("forward to the connection step carries the state", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    await waitFor(() => expect(address(router).canon).toBe(3));
    fireEvent.click(roleRadio("archivar"));
    await waitFor(() => expect(address(router).role).toBe("archivar"));
    await waitFor(() => expect(continueButton().hasAttribute("disabled")).toBe(false));

    fireEvent.click(continueButton());
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup/connection"));
    expect(router.state.location.search).toMatchObject({ role: "archivar", canon: 3 });
  });
});

describe("the AI-rules step — the canon slider and the keyboard", () => {
  it("is a native five-stop range with the three drafted labels", async () => {
    renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    const slider = canonSlider();
    expect(slider.getAttribute("type")).toBe("range");
    expect(slider.getAttribute("min")).toBe("1");
    expect(slider.getAttribute("max")).toBe("5");
    expect(slider.getAttribute("step")).toBe("1");

    // The three descriptive stops the draft labels.
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.tolerant"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.balanced"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.strict"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.tolerantNote"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.balancedNote"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "setup.aiRules.canon.strictNote"))).toBeTruthy();
  });

  it("steps with the arrow keys and jumps with Home/End — the move writes the address", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(address(router).canon).toBe(3));

    const slider = canonSlider();
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    await waitFor(() => expect(address(router).canon).toBe(4));
    fireEvent.keyDown(slider, { key: "ArrowLeft" });
    await waitFor(() => expect(address(router).canon).toBe(3));
    fireEvent.keyDown(slider, { key: "Home" });
    await waitFor(() => expect(address(router).canon).toBe(1));
    fireEvent.keyDown(slider, { key: "End" });
    await waitFor(() => expect(address(router).canon).toBe(5));
    // The ends clamp: a further step right stays at five.
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    await waitFor(() => expect(address(router).canon).toBe(5));
  });

  it("cycles the role group with the arrow keys — the move selects", async () => {
    const router = renderAiRules();
    await screen.findByRole("heading", { level: 1 });
    // Settle the mount's canon=3 materialization before the role navigation.
    await waitFor(() => expect(address(router).canon).toBe(3));

    const first = roleRadio("archivar");
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    await waitFor(() => expect(address(router).role).toBe("lektor"));
    expect(isChecked(roleRadio("lektor"))).toBe(true);
  });
});

describe("the AI-rules step — the honest audit card", () => {
  it("carries the neutral audit wording and no invented metric or entity names", async () => {
    renderAiRules("/setup/ai-rules?demo=dead-signal");
    await screen.findByRole("heading", { level: 1 });

    expect(screen.getByText(catalogText(de, "setup.aiRules.audit.body"))).toBeTruthy();
    // The draft's static „92% Bindungsgrad" is invented data: it stays out.
    expect(screen.queryByText(/Bindungsgrad/)).toBeNull();
    expect(screen.queryByText(/92/)).toBeNull();
    // No entity, station or character examples anywhere on the step.
    expect(screen.queryByText(/Entitäten/)).toBeNull();
    expect(screen.queryByText(/Knoten/)).toBeNull();
  });
});

describe("the AI-rules step's header", () => {
  it("keeps the draft's DE|EN|FR switcher working before setup", async () => {
    renderAiRules();
    await screen.findByRole("heading", { level: 1 });

    const group = screen.getByRole("radiogroup", { name: catalogText(de, "shell.language") });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((radio) => radio.closest("label")?.textContent)).toEqual(["DE", "EN", "FR"]);
    expect(isChecked(radios[0]!)).toBe(true);

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await screen.findByRole("heading", { level: 2, name: en["setup.aiRules.heroTitle"] });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });
});

describe("Task 10 — heading ownership (D2)", () => {
  it("the WizardHeader owns the one h1; the step hero stands below it as the step title", async () => {
    renderAiRules();
    await screen.findByRole("heading", { level: 1, name: catalogText(de, "setup.welcome.wordmark") });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(
      screen.getByRole("heading", { level: 2, name: catalogText(de, "setup.aiRules.heroTitle") }),
    ).toBeTruthy();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
  });
});
