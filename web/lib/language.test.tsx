// @vitest-environment jsdom
/**
 * The one language contract (D17, shelf row 12 / #892): the switcher UI,
 * the keyboard contract and the refusal restore, owned once in the shell.
 * The welcome's and the wizard's pre-setup radio faces and the chrome's
 * post-setup chip (variante A, the light chrome draft's tile 5) are faces
 * of this one home — the doors' behavior is preserved here, and the chip
 * adds the menu face without a second contract.
 *
 * Only the API client is mocked at its module boundary; the mock keeps the
 * backend's own contract: before setup the user row does not exist, so
 * `PATCH /api/settings` refuses with 409 "setup required"
 * (settings/service.py). The locale store, the mirror and the query cache
 * are real — the contract is their composition, not a mock's behavior.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api/client", () => ({
  client: {
    GET: vi.fn(),
    POST: vi.fn(),
    PATCH: vi.fn(),
    PUT: vi.fn(),
    DELETE: vi.fn(),
  },
}));

import { isLoaded, resetCatalogs, setCatalog } from "./catalog";
import { catalogLoaders } from "./generated/catalogs";
import { LanguageChip, LanguageSwitcher, useLanguageChoice } from "./language";
import { activeLocale, adoptServerLocale, applyLocale, chosenLocale, hydrateLocale, targetLocale, type Locale } from "./locale";
import { readPreSetupLocale, storePreSetupLocale } from "./preSetupLocale";
import { queryClient, useSettings, useSettingsQuery, useTheme } from "./query";
import { adoptServerTheme, localThemeRevision } from "./theme";
import { ShellOverlayProvider, useShellOverlaysOpen } from "./shellOverlays";
import { apiMock, reply, strictReply } from "./test/api";
import { catalogText, de, merged, preloadCatalogs } from "./test/catalogs";
import { settings } from "./test/fixtures";
import { FOCUS } from "../ui/card";
import { ToastProvider } from "../ui/toast";

const api = apiMock();

/** The generated loaders, restored after a case replaces one to hold or
 *  refuse a language. */
const generatedLoaders = { ...catalogLoaders };

/** The shell's overlay flag, read beside the chip — the seam the writing page
 *  consumes (#1135). */
function OverlayState() {
  return (
    <output data-testid="overlay-state">{useShellOverlaysOpen() ? "open" : "closed"}</output>
  );
}

/** The mock instance's state: setup creates the user row, and only then can
 *  the settings write land — the backend's own sequence. */
let setUp: boolean;
let storedLocale: string | null;

const refusedLocale = (locale: string | null) =>
  strictReply(reply.patch("/api/settings", 422, {
    detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }],
  }), { body: { locale } });

function expectReturned(results: Array<{ type: string; value: unknown }>, status: number, index = 0): void {
  expect(results[index]?.type).toBe("return");
  expect(
    (results[index]?.value as { response?: Response } | undefined)?.response?.status,
  ).toBe(status);
}

async function expectReturnedAsync(
  results: Array<{ type: string; value: unknown }>,
  status: number,
  index = 0,
): Promise<void> {
  expect(results[index]?.type).toBe("return");
  expect(
    ((await results[index]?.value) as { response?: Response } | undefined)?.response?.status,
  ).toBe(status);
}

let expectedPatches: Array<string | null> = [];
const expectLocaleWrites = (...locales: Array<string | null>) => {
  expectedPatches = locales;
};

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: storedLocale, theme: null }));
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
    if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
    if (expectedPatches.length === 0) throw new Error("unexpected settings PATCH");
    const expected = expectedPatches.shift()!;
    if (!setUp) {
      return strictReply(reply.patch("/api/settings", 409, { detail: "setup required" }), { body: { locale: expected } })(path, init);
    }
    storedLocale = expected;
    return strictReply(reply.patch("/api/settings", 200, settings({ locale: expected, theme: null })), {
      body: { locale: expected },
    })(path, init);
  });
}

const settingsReads = () => api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;

/** The settings QUERIES' fetches — not the floor's direct ask, which is a bare
 *  client GET outside the query cache. A manual patch is not a fetch either. */
function watchSettingsFetches() {
  const fetches: string[] = [];
  const unsubscribe = queryClient.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    if (event.action.type !== "fetch") return;
    if (event.query.queryKey[0] === "settings") fetches.push("fetch");
  });
  return { fetches, unsubscribe };
}

/** The shell always observes the settings row (the boot gate reads it) —
 *  invalidation refetches only with an observer, so the contract's faces
 *  render beside one. It observes, it does not adopt: adoption is the
 *  boot's own effect, and the mirror tests own the store here. */
function SettingsProbe() {
  useSettingsQuery();
  return null;
}

beforeEach(() => {
  setUp = false;
  storedLocale = null;
  expectedPatches = [];
  scriptApi();
  localStorage.clear();
  // The German visitor: the browser speaks de-DE, the row holds nothing yet.
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  applyLocale(null);
});

afterEach(() => {
  expect(expectedPatches).toEqual([]);
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  applyLocale(null);
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
  Object.assign(catalogLoaders, generatedLoaders);
  // A case that emptied the store (a refused or held catalog) restores the
  // bed's preloaded catalogs for the next one.
  resetCatalogs();
  preloadCatalogs();
});

describe("the radio face — the draft's DE|EN|FR group", () => {
  it("draws the design's order with endonym names and one tab stop", () => {
    applyLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);

    const group = screen.getByRole("radiogroup", { name: catalogText(de, "shell.language") });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((radio) => radio.closest("label")?.textContent)).toEqual(["DE", "EN", "FR"]);
    expect(radios.map((radio) => radio.getAttribute("aria-label"))).toEqual([
      "Deutsch",
      "English",
      "Français",
    ]);
    expect(radios.map((radio) => (radio as HTMLInputElement).checked)).toEqual([true, false, false]);
    expect(radios.map((radio) => radio.tabIndex)).toEqual([0, -1, -1]);
  });

  it("cycles with the arrows, wrapping, and focus follows the choice", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);

    const radio = (name: string) => screen.getByRole("radio", { name });
    radio("Deutsch").focus();
    fireEvent.keyDown(radio("Deutsch"), { key: "ArrowRight" });
    await waitFor(() => expect((radio("English") as HTMLInputElement).checked).toBe(true));
    expect(document.activeElement).toBe(radio("English"));

    // Wrap at the left end: DE's left neighbour is FR, the draft's last.
    fireEvent.keyDown(radio("Deutsch"), { key: "ArrowLeft" });
    await waitFor(() => expect((radio("Français") as HTMLInputElement).checked).toBe(true));
    expect(document.activeElement).toBe(radio("Français"));

    // Home returns to the draft's lead; the tab stop travels with it.
    fireEvent.keyDown(radio("Français"), { key: "Home" });
    await waitFor(() => expect((radio("Deutsch") as HTMLInputElement).checked).toBe(true));
    expect(radio("Deutsch").tabIndex).toBe(0);
    expect(radio("English").tabIndex).toBe(-1);

    // End jumps to the last; ArrowUp walks back, ArrowDown forward.
    fireEvent.keyDown(radio("Deutsch"), { key: "End" });
    await waitFor(() => expect((radio("Français") as HTMLInputElement).checked).toBe(true));
    fireEvent.keyDown(radio("Français"), { key: "ArrowUp" });
    await waitFor(() => expect((radio("English") as HTMLInputElement).checked).toBe(true));
    fireEvent.keyDown(radio("English"), { key: "ArrowDown" });
    await waitFor(() => expect((radio("Français") as HTMLInputElement).checked).toBe(true));
  });

  it("Space and Enter select the focused radio — the wizard's contract", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageSwitcher variant="wizard" preSetup />);

    const radio = (name: string) => screen.getByRole("radio", { name });
    fireEvent.keyDown(radio("Deutsch"), { key: " " });
    // The focused radio is the active one: no write is owed.
    expect(api.PATCH).not.toHaveBeenCalled();

    radio("English").focus();
    fireEvent.keyDown(radio("English"), { key: "Enter" });
    await waitFor(() => expect((radio("English") as HTMLInputElement).checked).toBe(true));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(document.activeElement).toBe(radio("English"));
  });

  it("clicking the active radio changes nothing and writes nothing", () => {
    applyLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    expect(api.PATCH).not.toHaveBeenCalled();
    expect(activeLocale()).toBe("de");
  });

  it("keeps each door's drafted face — the welcome's separators, the wizard's none", () => {
    applyLocale("de");
    const { unmount } = render(<LanguageSwitcher variant="welcome" preSetup />);
    const welcome = screen.getByRole("radiogroup", { name: catalogText(de, "shell.language") });
    // Three radios and the two hairline separators between them.
    expect(welcome.childElementCount).toBe(5);
    unmount();

    render(<LanguageSwitcher variant="wizard" preSetup />);
    const wizard = screen.getByRole("radiogroup", { name: catalogText(de, "shell.language") });
    expect(wizard.childElementCount).toBe(3);
  });
});

describe("the pre-setup contract — the mirror stands until the row can hold it", () => {
  it("adopts the mirrored language when the row holds no choice", async () => {
    storePreSetupLocale("fr");
    render(<LanguageSwitcher variant="welcome" preSetup />);

    // The mirror is a choice like any other: its catalog loads before the
    // language becomes active, so the adoption settles a microtask later.
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    expect((screen.getByRole("radio", { name: "Français" }) as HTMLInputElement).checked).toBe(true);
  });

  it("does not adopt the mirror when the row already holds a choice", () => {
    storePreSetupLocale("fr");
    applyLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);

    expect(activeLocale()).toBe("de");
    expect(readPreSetupLocale()).toBe("fr"); // the mirror stands untouched
  });

  it("applies at once, attempts the write, keeps the choice on the structural 409", async () => {
    expectLocaleWrites("en");
    render(
      <QueryClientProvider client={queryClient}>
        <SettingsProbe />
        <LanguageSwitcher variant="welcome" preSetup />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    // The activation (its catalog is already in the store) precedes the
    // write's answer, which keeps the choice on the structural 409.
    await waitFor(() => expect(activeLocale()).toBe("en"));
    await waitFor(() => expect(readPreSetupLocale()).toBe("en"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(chosenLocale()).toBe("en");
    expect((screen.getByRole("radio", { name: "English" }) as HTMLInputElement).checked).toBe(true);
    // The row could not take the write, so no settings refetch is owed —
    // the probe's boot read stands alone.
    expect(settingsReads()).toBe(1);
  });

  it("a landed write clears the mirror and refreshes the cached row", async () => {
    expectLocaleWrites("en");
    setUp = true;
    render(
      <QueryClientProvider client={queryClient}>
        <SettingsProbe />
        <LanguageSwitcher variant="welcome" preSetup />
      </QueryClientProvider>,
    );

    // The boot gate opens on the settled row — the page renders after it.
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(readPreSetupLocale()).toBeNull());
    expect(storedLocale).toBe("en");
    await waitFor(() => expect(settingsReads()).toBeGreaterThan(before));
    expect(activeLocale()).toBe("en");
  });

  it("any other refusal restores the prior choice and its mirror", async () => {
    storePreSetupLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);
    // The mirror's own activation settles before the refusal is scripted.
    await waitFor(() => expect(activeLocale()).toBe("de"));

    api.PATCH.mockImplementationOnce(refusedLocale("en"));
    fireEvent.click(screen.getByRole("radio", { name: "English" }));

    await waitFor(() => expect(activeLocale()).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(chosenLocale()).toBe("de");
    expect(readPreSetupLocale()).toBe("de");
    expect((screen.getByRole("radio", { name: "Deutsch" }) as HTMLInputElement).checked).toBe(true);
  });

  it("a network failure restores the prior choice too", async () => {
    storePreSetupLocale("de");
    render(<LanguageSwitcher variant="wizard" preSetup />);
    await waitFor(() => expect(activeLocale()).toBe("de"));

    api.PATCH.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));

    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect(readPreSetupLocale()).toBe("de");
  });

  it("a refusal settling while the page unloads leaves the clicked mirror standing", async () => {
    storePreSetupLocale("de");
    render(<LanguageSwitcher variant="welcome" preSetup />);
    await waitFor(() => expect(activeLocale()).toBe("de"));

    let rejectWrite: (error: Error) => void = () => {};
    api.PATCH.mockImplementationOnce(
      () =>
        new Promise<ReturnType<typeof reply.patch<"/api/settings", 409>>>(
          (_resolve, reject) => {
            rejectWrite = reject;
          },
        ),
    );
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("en"));
    expect(readPreSetupLocale()).toBe("en");

    // Navigation aborts the write still in flight; its refusal settles on
    // the dying page. Restoring the prior mirror into storage there would
    // lose the choice the click already recorded — the next page boots
    // from storage, not from this page's unwind.
    window.dispatchEvent(new Event("pagehide"));
    try {
      rejectWrite(new Error("aborted"));
      await waitFor(() => expect(activeLocale()).toBe("de"));
      expect(readPreSetupLocale()).toBe("en");
    } finally {
      window.dispatchEvent(new Event("pageshow"));
    }
  });
});

describe("the post-setup contract — the row is the record, no mirror", () => {
  it("writes the row without touching the mirror and refreshes the cache", async () => {
    expectLocaleWrites("en");
    setUp = true;
    applyLocale("de");
    render(
      <QueryClientProvider client={queryClient}>
        <SettingsProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );

    // The boot gate opens on the settled row — the page renders after it.
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(storedLocale).toBe("en"));
    expect(localStorage.getItem("narrare.locale.preSetup")).toBeNull();
    await waitFor(() => expect(settingsReads()).toBeGreaterThan(before));
  });

  it("a refusal restores the prior language — the structural 409 included", async () => {
    expectLocaleWrites("en");
    applyLocale("de");
    render(<LanguageSwitcher variant="welcome" />);

    // setUp is false: the write answers 409. Post-setup there is no mirror
    // to keep it — the shelf's contract restores like any other refusal.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    await expectReturnedAsync(api.PATCH.mock.results, 409);
    expect(localStorage.getItem("narrare.locale.preSetup")).toBeNull();
    expect((screen.getByRole("radio", { name: "Deutsch" }) as HTMLInputElement).checked).toBe(true);
  });
});

describe("the chrome chip — variante A, the real switcher (D17)", () => {
  it("names the active language and opens the draft's menu on click", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    expect(trigger.textContent).toContain("DE (Deutsch)");
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.language") });
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const items = within(menu).getAllByRole("menuitemradio");
    expect(items.map((item) => item.getAttribute("aria-checked"))).toEqual([
      "true",
      "false",
      "false",
    ]);
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining("Deutsch"),
      expect.stringContaining("English"),
      expect.stringContaining("Français"),
    ]);
    // Opening moves focus to the active row — the draft's checked lead.
    expect(document.activeElement).toBe(items[0]);
  });

  it("registers the open language menu as a shell overlay (#1135)", async () => {
    setUp = true;
    applyLocale("de");
    render(
      <ShellOverlayProvider>
        <LanguageChip />
        <OverlayState />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");

    fireEvent.click(screen.getByRole("button", { name: /Sprache/ }));
    await screen.findByRole("menu", { name: catalogText(de, "shell.language") });
    // The chip is the fourth shell menu the explicit list missed: without the
    // hook the writing page's ghost eats Escape before this menu can close.
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.getByTestId("overlay-state").textContent).toBe("closed"));
  });

  it("ArrowDown opens the menu; the arrows walk it with wrap, Home/End jump", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitemradio");
    expect(items[0]).toBeDefined();
    expect(items[1]).toBeDefined();
    expect(items[2]).toBeDefined();
    expect(document.activeElement).toBe(items[0]);

    fireEvent.keyDown(items[0]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[2]);
    // Wrap at the end; ArrowUp walks back.
    fireEvent.keyDown(items[2]!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0]!, { key: "ArrowUp" });
    expect(document.activeElement).toBe(items[2]);
    fireEvent.keyDown(items[2]!, { key: "Home" });
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0]!, { key: "End" });
    expect(document.activeElement).toBe(items[2]);
    // Walking the menu focuses, it does not choose — Enter is the choice.
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("Enter chooses, closes the menu and returns focus to the trigger", async () => {
    expectLocaleWrites("en");
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    const english = within(menu).getAllByRole("menuitemradio")[1];
    expect(english).toBeDefined();
    fireEvent.keyDown(english!, { key: "Enter" });

    await waitFor(() => expect(activeLocale()).toBe("en"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(trigger.textContent).toContain("EN (English)");
    expect(storedLocale).toBe("en");
  });

  it("a click chooses too; Space on a row chooses", async () => {
    expectLocaleWrites("fr", "de");
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    // The trigger's accessible name speaks the active language — capture
    // the node once; it survives the re-renders a choice causes.
    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getAllByRole("menuitemradio")[2]!);
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    expect(screen.queryByRole("menu")).toBeNull();

    // Reopen and choose with Space.
    fireEvent.click(trigger);
    const again = await screen.findByRole("menu");
    fireEvent.keyDown(within(again).getAllByRole("menuitemradio")[0]!, { key: " " });
    await waitFor(() => expect(activeLocale()).toBe("de"));
  });

  it("Escape closes the menu and returns focus to the trigger", async () => {
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(trigger);
    await screen.findByRole("menu");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("an outside press closes without stealing focus", async () => {
    applyLocale("de");
    render(
      <div>
        <button type="button">outside</button>
        <LanguageChip />
      </div>,
    );

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(trigger);
    await screen.findByRole("menu");
    const outside = screen.getByRole("button", { name: "outside" });
    outside.focus();
    fireEvent.mouseDown(outside);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(outside);
  });

  it("a refused switch restores the prior language and the chip's face", async () => {
    applyLocale("de");
    render(<LanguageChip />);

    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }), { body: { locale: "en" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: /Sprache/ }));
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getAllByRole("menuitemradio")[1]!);

    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    expect(screen.getByRole("button", { name: /Sprache/ }).textContent).toContain("DE (Deutsch)");
    expect(localStorage.getItem("narrare.locale.preSetup")).toBeNull();
  });

  it("is the same contract as the radio face — one store, two faces", async () => {
    expectLocaleWrites("en", "de");
    setUp = true;
    applyLocale("de");
    render(
      <div>
        <LanguageSwitcher variant="welcome" />
        <LanguageChip />
      </div>,
    );

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(trigger.textContent).toContain("EN (English)"));
    expect((screen.getByRole("radio", { name: "English" }) as HTMLInputElement).checked).toBe(true);

    // And back through the chip: the radio follows the same choice.
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getAllByRole("menuitemradio")[0]!);
    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect((screen.getByRole("radio", { name: "Deutsch" }) as HTMLInputElement).checked).toBe(true);
  });
});

describe("the chrome chip — the migrated faces (Task 11 pins)", () => {
  const TRIGGER_CLOSED =
    `flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1 font-mono text-meta border border-border bg-surface-container-lowest text-foreground transition-colors hover:border-outline-variant ${FOCUS}`;
  const TRIGGER_OPEN =
    `flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1 font-mono text-meta border-2 border-primary bg-surface-container-lowest text-primary ${FOCUS}`;
  const PANEL_FACE =
    "absolute right-0 top-full z-50 mt-1 w-[190px] space-y-1 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1.5 shadow-overlay";
  const rowFace = (checked: boolean) =>
    `flex w-full items-center justify-between rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-label ${
      checked
        ? "bg-primary/10 font-semibold text-primary"
        : "text-foreground transition-colors hover:bg-surface-container-low"
    } ${FOCUS}`;

  it("the trigger and panel wear the drafted faces — the border-2 open trigger included", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    expect(trigger.className).toBe(TRIGGER_CLOSED);
    // The bespoke 16px chevron rides the trigger content.
    expect(trigger.querySelector("svg")?.getAttribute("width")).toBe("16");

    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu", { name: catalogText(de, "shell.language") });
    expect(menu.className).toBe(PANEL_FACE);
    expect(trigger.className).toBe(TRIGGER_OPEN);
    expect(trigger.getAttribute("aria-controls")).toBe(menu.id);
  });

  it("the checked row carries aria-checked, the 15px check and no code span; unchecked rows carry their code", async () => {
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    fireEvent.click(screen.getByRole("button", { name: /Sprache/ }));
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitemradio");
    expect(items.map((item) => item.className)).toEqual([rowFace(true), rowFace(false), rowFace(false)]);
    expect(items.map((item) => item.getAttribute("aria-checked"))).toEqual(["true", "false", "false"]);
    // The current language's check is the 15px glyph, in place of the code.
    const checkedSvg = items[0]?.querySelector("svg");
    expect(checkedSvg?.getAttribute("width")).toBe("15");
    expect(items[0]?.textContent).toBe("Deutsch");
    // An unchecked row answers with its mono code span and no glyph.
    expect(items[1]?.querySelector("svg")).toBeNull();
    const code = [...items[1]!.querySelectorAll("span")].find(
      (span) => span.className === "font-mono text-meta text-muted",
    );
    expect(code?.textContent).toBe("EN");
  });

  it("opening lands on the active row when the active language is not the first", async () => {
    expectLocaleWrites("en");
    setUp = true;
    applyLocale("de");
    render(<LanguageChip />);

    const trigger = screen.getByRole("button", { name: /Sprache/ });
    fireEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getAllByRole("menuitemradio")[1]!);
    await waitFor(() => expect(activeLocale()).toBe("en"));

    // Reopen: the checked lead is English now — focus follows the check.
    fireEvent.click(trigger);
    const again = await screen.findByRole("menu");
    const items = within(again).getAllByRole("menuitemradio");
    expect(items[1]?.getAttribute("aria-checked")).toBe("true");
    expect(document.activeElement).toBe(items[1]);
  });
});


// --- The null choice — „Dem Browser folgen“ (W7, the settings face) ---------

/**
 * The settings surface's checkbox rides the seam directly: this probe drives
 * `choose(null)` and `choose(locale)` the way the „Dem Browser folgen“
 * checkbox does, so the seam's own contract is what these pins hold — the
 * page's geometry lives in the settings capability's suite.
 */
function NullChoiceProbe({ preSetup = false }: { preSetup?: boolean } = {}) {
  const { locale, chosen, choose } = useLanguageChoice({ preSetup });
  return (
    <div>
      <p data-testid="active">{locale}</p>
      <p data-testid="chosen">{chosen === null ? "browser" : chosen}</p>
      <button type="button" onClick={() => void choose(null)}>
        follow
      </button>
      <button type="button" onClick={() => void choose("fr")}>
        fr
      </button>
    </div>
  );
}

describe("the null choice — „Dem Browser folgen“ (W7)", () => {
  it("hands the choice to the browser at once and writes {locale: null}", async () => {
    expectLocaleWrites(null);
    setUp = true;
    applyLocale("de");
    render(
      <QueryClientProvider client={queryClient}>
        <SettingsProbe />
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    // The browser's catalog loads before the choice applies; the write
    // follows the activation, not a paint.
    await waitFor(() => expect(screen.getByTestId("chosen").textContent).toBe("browser"));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: null } }),
    );
    expect(storedLocale).toBeNull();
  });

  it("the page speaks the browser's language from the null choice", async () => {
    expectLocaleWrites(null);
    setUp = true;
    applyLocale("de");
    // The browser reads French: following it means the page turns French.
    vi.stubGlobal("navigator", { language: "fr-FR", languages: ["fr-FR"] });
    render(
      <QueryClientProvider client={queryClient}>
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("active").textContent).toBe("de");

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() => expect(screen.getByTestId("active").textContent).toBe("fr"));
  });

  it("a refusal restores the prior stored choice", async () => {
    setUp = true;
    applyLocale("de");
    vi.stubGlobal("navigator", { language: "fr-FR", languages: ["fr-FR"] });
    render(
      <QueryClientProvider client={queryClient}>
        <NullChoiceProbe />
      </QueryClientProvider>,
    );

    api.PATCH.mockImplementationOnce(refusedLocale(null));
    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() => expect(screen.getByTestId("chosen").textContent).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(screen.getByTestId("active").textContent).toBe("de");
  });

  it("following twice writes once — the stored answer unchanged is no ask", () => {
    setUp = true;
    applyLocale(null);
    render(
      <QueryClientProvider client={queryClient}>
        <NullChoiceProbe />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a stored choice ends the browser follow — the checkbox's other half", async () => {
    expectLocaleWrites("fr");
    setUp = true;
    applyLocale(null); // the browser decides
    render(
      <QueryClientProvider client={queryClient}>
        <NullChoiceProbe />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "fr" }));
    await waitFor(() => expect(screen.getByTestId("chosen").textContent).toBe("fr"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "fr" } });
  });

  it("pre-setup has no null face — the mirror contract answers nothing", () => {
    storePreSetupLocale("de");
    applyLocale("de");
    render(
      <QueryClientProvider client={queryClient}>
        <NullChoiceProbe preSetup />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    expect(api.PATCH).not.toHaveBeenCalled();
    expect(readPreSetupLocale()).toBe("de"); // the mirror stands untouched
    expect(screen.getByTestId("chosen").textContent).toBe("de");
  });
});

// --- A catalog that cannot be fetched — the choice writes nothing ----------

describe("a catalog that cannot be fetched", () => {
  it("a refused catalog keeps the previous language, writes nothing and unwinds the click's patch", async () => {
    setUp = true;
    storedLocale = "de";
    // Empty the store, then put the previous language back: a reset that
    // dropped German answers the source, so an unloaded German cannot stand
    // as "the previous language" any more.
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    catalogLoaders.fr = () => Promise.reject(new Error("chunk"));
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });

    expect(activeLocale()).toBe("de");
    expect(isLoaded("de")).toBe(true);
    expect(api.PATCH).not.toHaveBeenCalled();
    // The click's optimistic patch is unwound: both entries read the
    // previous language again.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
  });

  it("a superseded choice writes nothing", async () => {
    expectLocaleWrites("en");
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    // Empty the store while the faces are mounted, then put back the language
    // the case speaks: the reset alone would answer the source, and the held
    // French switch needs a German face to stay on.
    await act(async () => {
      resetCatalogs();
      const deCatalog = de;
      if (deCatalog === undefined) throw new Error("missing catalog: de");
      setCatalog("de", deCatalog);
      applyLocale("de");
    });

    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const realFr = catalogLoaders.fr;
    catalogLoaders.fr = async () => {
      await gate;
      return realFr();
    };

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "English" }));

    // The newer choice commits; the held fr catalog lands afterwards and
    // activates nothing (the store still keeps it). Await the released call
    // itself — the store's load landing proves it ran — so a missing
    // latest-activation guard cannot pass here unseen.
    await waitFor(() => expect(storedLocale).toBe("en"));
    release();
    await waitFor(() => expect(isLoaded("fr")).toBe(true));
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    // The superseded choice's patch is unwound; the newer choice's value
    // stands in both entries.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
  });
});

// --- The boot's source fallback — the row's language is still the choice ----

/** The boot's fallback state: `row` is the stored choice, its catalog cannot
 *  be fetched, and the reset (then the failed hydration) has made the source
 *  language active. The way `__root.boot.test.tsx` produces it. */
async function fallbackToSource(row: "fr" | null, browser?: string): Promise<void> {
  if (browser !== undefined) {
    vi.stubGlobal("navigator", { language: browser, languages: [browser] });
  }
  const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
  adoptServerLocale(row);
  resetCatalogs();
  catalogLoaders.fr = () => Promise.reject(new Error("chunk"));
  await hydrateLocale("fr");
  quiet.mockRestore();
}

describe("the boot's source fallback", () => {
  it("a click on the row's language retries it instead of being a dead click", async () => {
    expectLocaleWrites("fr");
    setUp = true;
    storedLocale = "fr";
    await fallbackToSource("fr");
    catalogLoaders.fr = generatedLoaders.fr;
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));

    await waitFor(() => expect(activeLocale()).toBe("fr"));
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "fr" } });
  });

  it("a retry whose catalog still fails keeps the source and writes nothing", async () => {
    setUp = true;
    storedLocale = "fr";
    await fallbackToSource("fr");
    // A fresh rejecting loader counts the retry: the fallback's own load
    // must not be what makes the count.
    let retries = 0;
    catalogLoaders.fr = async () => {
      retries += 1;
      throw new Error("chunk");
    };
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });

    expect(retries).toBe(1);
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).not.toHaveBeenCalled();
    expect(chosenLocale()).toBe("fr");
    // The failed retry unwinds its own patch: both entries hold the row's
    // stored choice again.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  });

  it("a refused write restores the stored choice without announcing its missing catalog", async () => {
    setUp = true;
    storedLocale = "fr";
    await fallbackToSource("fr");
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    api.PATCH.mockImplementationOnce(refusedLocale("de"));

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // Wait for the write, then let its refusal land: the restore is the
    // assertion, not the pre-click state.
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expectReturned(api.PATCH.mock.results, 422);
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    expect(isLoaded(activeLocale())).toBe(true);
    expect(chosenLocale()).toBe("fr");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
  });

  it("a stored follow whose browser catalog is missing restores the source", async () => {
    setUp = true;
    storedLocale = null;
    await fallbackToSource(null, "fr-FR");
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    api.PATCH.mockImplementationOnce(refusedLocale("de"));

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expectReturned(api.PATCH.mock.results, 422);
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    expect(chosenLocale()).toBeNull();
    expect(isLoaded(activeLocale())).toBe(true);
  });
});

// --- The optimistic cache patch — a choice stands before its refetch --------

/**
 * #939: the choice's write and its invalidation refetch take moments, and
 * both save surfaces (the profile form, the GoalSetter) read the row's
 * cache at click time. The choice must move the cached rows at choice
 * time — the strict `["settings", "read"]` entry whenever it holds a row,
 * the tolerant `["settings"]` entry when it carries a locale — so a save
 * in that window carries the pending choice, never the pre-switch answer.
 * `SaveSurfaceProbe` mounts both reads the way the surfaces do, and the
 * held GET keeps the choice's refetch in flight for the whole window.
 */

function SaveSurfaceProbe() {
  useSettings();
  useSettingsQuery();
  return null;
}

/** The appearance seam's optimistic choice, driven beside the language faces. */
function ThemeToggleProbe() {
  const { setTheme } = useTheme();
  return (
    <button type="button" onClick={() => void setTheme("dark")}>
      make-dark
    </button>
  );
}

/** The boot's theme adoption, with the same stale-hydration guard the shell
 *  uses — a restored stale cache row would repaint the document here. */
function ThemeAdopter() {
  const settings = useSettingsQuery();
  useEffect(() => {
    if (!settings.isSuccess) return;
    const revision = localThemeRevision();
    adoptServerTheme(settings.data.theme, revision);
  }, [settings.data, settings.isSuccess]);
  return null;
}

/** The unit harness has no shell, so this stands in for the boot's adoption:
 *  it is the one consumer the boot effect adds, and lets a test observe the
 *  store's end state after a refetch (ruling 6). */
function SettingsAdopter() {
  const settings = useSettingsQuery();
  useEffect(() => {
    if (!settings.isSuccess) return;
    const row = settings.data.locale as Locale | null;
    adoptServerLocale(row);
    void hydrateLocale(targetLocale(row));
  }, [settings.data, settings.isSuccess]);
  return null;
}

describe("the optimistic cache patch — a choice stands before its refetch (#939)", () => {
  /** Both reads answered, then the window: every further settings read
   *  hangs, exactly the in-flight state a save can click inside. */
  async function renderSurfacesHeld(face: ReactNode) {
    let held = false;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        if (held) return new Promise(() => {});
        return reply.get("/api/settings", 200, settings({ locale: storedLocale, theme: null }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        {face}
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    held = true;
  }

  it("a choice stands in the cached rows before its refetch lands", async () => {
    expectLocaleWrites("en");
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    await renderSurfacesHeld(<LanguageSwitcher variant="welcome" />);

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    // The strict entry — both save surfaces' click-time source — and the
    // chrome's tolerant entry wear the pending choice already.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
  });

  it("the follow-browser null moves the cached rows too — the choice asserts the null", async () => {
    expectLocaleWrites(null);
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    await renderSurfacesHeld(<NullChoiceProbe />);

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: null } }),
    );
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBeNull();
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBeNull();
  });

  it("a choice invents no row — entries that hold nothing stay empty", async () => {
    expectLocaleWrites("en");
    setUp = true;
    applyLocale("de");
    let held = false;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        if (held) return new Promise(() => {});
        return reply.get("/api/settings", 200, settings({ locale: null, theme: null }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SettingsProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    held = true;

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    // The strict entry never answered: the choice creates none — the
    // strict family holds real answers only.
    expect(queryClient.getQueryData(["settings", "read"])).toBeUndefined();
    // The tolerant entry carries no locale (the outage's dressed nulls
    // read exactly like a stored follow): nothing is set on it here —
    // the landed refetch is what reconciles it.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBeNull();
    expect(queryClient.getQueryData<{ theme: string | null }>(["settings"])?.theme).toBeNull();
  });

  it("a refusal puts the moved entries back — the patch never outlives its write", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    await renderSurfacesHeld(<LanguageSwitcher variant="welcome" />);
    api.PATCH.mockImplementationOnce(refusedLocale("en"));

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("de")); // the store restored
    expectReturned(api.PATCH.mock.results, 422);
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
  });

  it("a read already in flight cannot land its older answer over the choice", async () => {
    // #940: a read that started before the choice is cancelled at patch
    // time — its older answer's cache write is abandoned. The choice's
    // write hangs below, so the stale answer is landed exactly in the
    // window before the write commits (its invalidation would cancel the
    // read only after). Landing it must leave the pending choice standing
    // in both entries.
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    let held = false;
    let releaseStale: (() => void) | null = null;
    let releaseWrite: (() => void) | null = null;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        if (held) {
          return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>((resolve) => {
            releaseStale = () => resolve(reply.get("/api/settings", 200, settings({ locale: "de", theme: null })));
          });
        }
        return reply.get("/api/settings", 200, settings({ locale: storedLocale, theme: null }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>((resolve) => {
        releaseWrite = () => {
          storedLocale = "en";
          resolve(answer);
        };
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    held = true;

    // A settings read starts now and is in flight at choice moment.
    void queryClient.refetchQueries({ queryKey: ["settings"] });
    await waitFor(() => expect(releaseStale).not.toBeNull());

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en"),
    );

    await act(async () => {
      releaseStale?.(); // the older answer lands while the write is out
    });
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");

    // The write commits behind the window; its refetch answers the truth.
    await act(async () => {
      releaseWrite?.();
    });
    await waitFor(() => expect(storedLocale).toBe("en"));
  });

  it("a refused earlier choice never unwinds a newer choice — it stands", async () => {
    // #940's mirror variant: choice A (fr) hangs in flight, choice B (en)
    // is chosen and commits, then A's refusal arrives. A's snapshot is
    // obsolete the moment B patched — the restore must compare-and-swap
    // against the seam's last patch and leave B's value standing in the
    // caches, on the store, everywhere the choice wrote.
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    let held = false;
    let releaseFirstWrite: (() => void) | null = null;
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        if (held) return new Promise(() => {});
        return reply.get("/api/settings", 200, settings({ locale: storedLocale, theme: null }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      if (calls++ === 0) {
        const strict = strictReply(
          reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
          { body: { locale: "fr" } },
        );
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
          releaseFirstWrite = () => resolve(answer);
        });
      }
      storedLocale = "en";
      return strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      })(path, init);
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <NullChoiceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    held = true; // the writes' invalidation refetches never land

    // A: fr, its write hanging.
    fireEvent.click(screen.getByRole("button", { name: "fr" }));
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr"),
    );
    // B: en, chosen while A's write is still out — and it commits.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en"),
    );

    // A's refusal lands now — B must stand everywhere.
    await act(async () => {
      releaseFirstWrite?.();
    });
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en"); // the store keeps the newer choice too
  });

  it("a choice stands in the cached rows at the click, before its catalog lands", async () => {
    expectLocaleWrites("fr");
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    await renderSurfacesHeld(<LanguageSwitcher variant="welcome" />);

    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const realFr = catalogLoaders.fr;
    catalogLoaders.fr = async () => {
      await gate;
      return realFr();
    };

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));

    // The click has not changed the face yet — its catalog is still out —
    // but both cached rows already carry the pending choice.
    expect(activeLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");

    release();
    await waitFor(() => expect(activeLocale()).toBe("fr"));
  });

  it("two quick choices write in click order — the second waits for the first", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    let releaseFirst!: () => void;
    const issued: Array<string | null> = [];
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      issued.push(init?.body?.locale ?? null);
      if (calls++ === 0) {
        const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "fr", theme: null })), {
          body: { locale: "fr" },
        });
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>((resolve) => {
          releaseFirst = () => {
            storedLocale = "fr";
            resolve(answer);
          };
        });
      }
      storedLocale = "en";
      return strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      })(path, init);
    });
    await renderSurfacesHeld(<LanguageSwitcher variant="welcome" />);

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    // The first choice settles before the second click — the realistic
    // "quick" sequence — and its request hangs.
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    fireEvent.click(screen.getByRole("radio", { name: "English" }));

    // The second choice is patched and active at once, but its request not
    // issued: it waits for the first's answer.
    await waitFor(() => expect(activeLocale()).toBe("en"));
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(issued).toEqual(["fr"]);

    await act(async () => {
      releaseFirst();
    });
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    expect(issued).toEqual(["fr", "en"]);
    expect(storedLocale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en");
  });

  it("a rejected older write does not block the latest — the second stands", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    let releaseFirst!: () => void;
    const issued: Array<string | null> = [];
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      issued.push(init?.body?.locale ?? null);
      if (calls++ === 0) {
        const strict = strictReply(
          reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }),
          { body: { locale: "fr" } },
        );
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
          releaseFirst = () => resolve(answer);
        });
      }
      storedLocale = "en";
      return strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      })(path, init);
    });
    await renderSurfacesHeld(<LanguageSwitcher variant="welcome" />);

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("en"));
    expect(api.PATCH).toHaveBeenCalledTimes(1);

    // The older request is refused; the newer still goes out and lands, and
    // the older refusal's restore unwinds nothing of it.
    await act(async () => {
      releaseFirst();
    });
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    expect(issued).toEqual(["fr", "en"]);
    expect(storedLocale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en");
  });
});

// --- The failure named — one toast for a catalog that cannot load -----------

describe("a failed choice is named", () => {
  it("a choice whose catalog cannot load shows the sentence in the language on screen", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    catalogLoaders.fr = () => Promise.reject(new Error("chunk"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    // D3: every language chip (the radio's label) carries the 24px height floor.
    expect(screen.getByRole("radio", { name: "Français" }).closest("label")?.className).toContain("min-h-6");

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });

    const toast = await screen.findByTestId("toast");
    expect(toast.textContent).toContain(catalogText(de, "errors.languageUnavailable"));
    // A failed switch wears the error tone (D9: a transient operation
    // failure), never the success check.
    expect(toast.querySelector(".text-success")).toBeNull();
    expect(toast.querySelector(".text-warning")).toBeNull();
    expect(toast.querySelector(".text-danger")).not.toBeNull();
    expect(activeLocale()).toBe("de");
  });

  it("a superseded choice shows no toast", async () => {
    expectLocaleWrites("en");
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const realFr = catalogLoaders.fr;
    catalogLoaders.fr = async () => {
      await gate;
      return realFr();
    };
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("en"));

    await act(async () => {
      release();
    });
    await waitFor(() => expect(isLoaded("fr")).toBe(true));
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    expect(screen.queryByTestId("toast")).toBeNull();
  });

  it("a refused write keeps today's behaviour — no toast", async () => {
    setUp = true;
    applyLocale("de");
    api.PATCH.mockImplementationOnce(refusedLocale("en"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(screen.queryByTestId("toast")).toBeNull();
  });

  it("a load that fails after an applied newer choice shows no toast", async () => {
    expectLocaleWrites("de");
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("en");
    let releaseFr: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    catalogLoaders.fr = async () => {
      await frGate;
      throw new Error("chunk");
    };
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    // A (fr) loads, B (de) applies on top of it.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    await waitFor(() => expect(storedLocale).toBe("de"));

    // A's load now fails, but B owns the screen: no toast, B stands.
    await act(async () => {
      releaseFr();
    });
    await act(async () => {});
    await act(async () => {});
    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(screen.queryByTestId("toast")).toBeNull();
  });

  it("a superseded load fails while the newer choice is still loading — one toast, the newest's", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    let releaseFr: () => void = () => {};
    let releaseDe: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.fr = async () => {
      await frGate;
      throw new Error("chunk");
    };
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    // A (fr) loads; B (de) is clicked on top of it and keeps loading.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // A's load fails first: B owns the screen, so no toast.
    await act(async () => {
      releaseFr();
    });
    await act(async () => {});
    await act(async () => {});
    expect(screen.queryByTestId("toast")).toBeNull();

    // B fails: its own sentence, one toast, and the pre-click state returns.
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
    expect(activeLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(api.PATCH).not.toHaveBeenCalled();
  });
});

// --- The mirror spent — a landed write clears it in both modes --------------

describe("the mirror after a post-setup write", () => {
  it("a landed post-setup write clears a stale pre-setup mirror", async () => {
    expectLocaleWrites("en");
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    storePreSetupLocale("fr");
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(storedLocale).toBe("en"));
    expect(readPreSetupLocale()).toBeNull();
  });

  it("a refused post-setup write leaves the mirror", async () => {
    setUp = true;
    applyLocale("de");
    storePreSetupLocale("fr");
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 422, { detail: [{ loc: ["body", "locale"], msg: "refused", type: "value_error" }] }), { body: { locale: "en" } }),
    );
    render(
      <QueryClientProvider client={queryClient}>
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);
    expect(readPreSetupLocale()).toBe("fr");
  });

  it("a post-setup browser-follow choice spends the mirror at the click", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    storePreSetupLocale("fr");
    let release!: () => void;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: null, theme: null })), {
        body: { locale: null },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>((resolve) => {
        release = () => {
          storedLocale = null;
          resolve(answer);
        };
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: null } }),
    );
    // The write is still out; the mirror is already spent — the boot's re-run
    // has nothing stale to read.
    expect(readPreSetupLocale()).toBeNull();

    await act(async () => {
      release();
    });
    await waitFor(() => expect(storedLocale).toBeNull());
    expect(readPreSetupLocale()).toBeNull();
  });

  it("a refused browser-follow write puts the spent mirror back", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    storePreSetupLocale("fr");
    api.PATCH.mockImplementationOnce(refusedLocale(null));
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() => expect(screen.getByTestId("chosen").textContent).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(readPreSetupLocale()).toBe("fr");
  });

  it("a browser-follow choice whose catalog fails puts the spent mirror back", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    storePreSetupLocale("fr");
    // The browser reads French, whose catalog cannot be fetched.
    vi.stubGlobal("navigator", { language: "fr-FR", languages: ["fr-FR"] });
    catalogLoaders.fr = () => Promise.reject(new Error("chunk"));
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "follow" }));
    });
    expect(activeLocale()).toBe("de");
    expect(readPreSetupLocale()).toBe("fr");
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a superseded non-null choice restores nothing — the follow's spent mirror stays spent", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    storePreSetupLocale("fr");
    // A (fr) loads; B (follow) spends the mirror at its click and its write
    // hangs, so a wrong restore by A would be visible right away.
    let releaseFr: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    const realFr = catalogLoaders.fr;
    catalogLoaders.fr = async () => {
      await frGate;
      return realFr();
    };
    let releaseWrite!: () => void;
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: null, theme: null })), {
        body: { locale: null },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>(
        (resolve) => {
          releaseWrite = () => {
            storedLocale = null;
            resolve(answer);
          };
        },
      );
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <NullChoiceProbe />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("button", { name: "fr" })); // A: non-null, loading
    fireEvent.click(screen.getByRole("button", { name: "follow" })); // B: spends the mirror
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: null } }),
    );
    expect(readPreSetupLocale()).toBeNull();

    // A settles superseded after B's click: the superseded path is what keeps
    // the mirror spent — a restore would write A's non-null mirror back.
    await act(async () => {
      releaseFr();
    });
    await waitFor(() => expect(isLoaded("fr")).toBe(true));
    await act(async () => {});
    expect(readPreSetupLocale()).toBeNull();

    // The follow's own write lands; the end state still holds.
    await act(async () => {
      releaseWrite();
    });
    await waitFor(() => expect(storedLocale).toBeNull());
    expect(readPreSetupLocale()).toBeNull();
  });

  it("a post-setup non-null choice leaves the mirror to its landed write", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    storePreSetupLocale("fr");
    let release!: () => void;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>((resolve) => {
        release = () => {
          storedLocale = "en";
          resolve(answer);
        };
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    // The non-null choice does not spend the mirror at the click.
    expect(readPreSetupLocale()).toBe("fr");

    await act(async () => {
      release();
    });
    await waitFor(() => expect(storedLocale).toBe("en"));
    expect(readPreSetupLocale()).toBeNull();
  });
});

// --- Two quick choices: one superseded, one failed --------------------------

describe("two quick choices with one superseded and one failed", () => {
  /** The browser speaks English, the source is loaded; A goes to French with
   *  its loader held, B to German whose loader rejects. Both are uncached. */
  async function renderQuickChoices() {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
  }

  function holdLoaders() {
    let releaseFr: () => void = () => {};
    let releaseDe: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    const realFr = catalogLoaders.fr;
    catalogLoaders.fr = async () => {
      await frGate;
      return realFr();
    };
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    return { releaseFr, releaseDe };
  }

  it("B fails before A settles — both caches go back to the pre-click row", async () => {
    const { releaseFr, releaseDe } = holdLoaders();
    await renderQuickChoices();

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // B's own load fails while A's French is still on its way.
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());

    // B's unwind must skip A's abandoned optimistic row: the state before the
    // first click is what both entries hold.
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).not.toHaveBeenCalled();

    // A then answers superseded and restores nothing of its own.
    await act(async () => {
      releaseFr();
    });
    await waitFor(() => expect(isLoaded("fr")).toBe(true));
    await act(async () => {});
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).not.toHaveBeenCalled();
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
  });

  it("A settles first as superseded — B's failure still restores the pre-click row", async () => {
    const { releaseFr, releaseDe } = holdLoaders();
    await renderQuickChoices();

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // A settles as superseded before B's load fails; its abandoned patch
    // must not become what B's unwind puts back.
    await act(async () => {
      releaseFr();
    });
    await waitFor(() => expect(isLoaded("fr")).toBe(true));
    await act(async () => {});
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(screen.queryByTestId("toast")).toBeNull();
    expect(api.PATCH).not.toHaveBeenCalled();

    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).not.toHaveBeenCalled();
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
  });
});

// --- Round 3: the layer stack — an unwind reveals a state a write backs -----

describe("round 3 — the layers of two quick choices", () => {
  async function renderLayers(face: ReactNode = <LanguageSwitcher variant="welcome" />) {
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          {face}
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
  }

  const strictLocale = () =>
    queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale;
  const tolerantLocale = () =>
    queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale;

  it("(a) both writes fail — the state before the first click returns", async () => {
    setUp = true;
    storedLocale = "en";
    applyLocale("en");
    let releaseFr: () => void = () => {};
    let releaseDe: () => void = () => {};
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const first = calls++ === 0;
      const answer = refusedLocale(first ? "fr" : "de")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        if (first) releaseFr = () => resolve(answer);
        else releaseDe = () => resolve(answer);
      });
    });
    await renderLayers();

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));

    // A's failure is abandoned under B; B's then walks past it to the floor.
    await act(async () => {
      releaseFr();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    await act(async () => {
      releaseDe();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 1);
    await act(async () => {});

    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId("toast")).toBeNull();
  });

  it("(b) A's write fails, then B's load fails — the pre-click state returns", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    let releaseA: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = refusedLocale("fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        releaseA = () => resolve(answer);
      });
    });
    let releaseDe: () => void = () => {};
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    await renderLayers();

    // A (fr) loads and applies; its write hangs.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    // B (de) is loading when A's write fails.
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    await act(async () => {
      releaseA();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());

    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
  });

  it("(c) B's load fails, then A's write fails — A is revealed first, then the floor", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    let releaseA: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = refusedLocale("fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        releaseA = () => resolve(answer);
      });
    });
    let releaseDe: () => void = () => {};
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    await renderLayers();

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // B fails first: A's write is still in flight, so A is the backed state.
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());
    expect(strictLocale()).toBe("fr");
    expect(tolerantLocale()).toBe("fr");
    expect(chosenLocale()).toBe("fr");
    expect(activeLocale()).toBe("fr");

    // Then A's write fails: no write backs any layer, so the floor returns.
    await act(async () => {
      releaseA();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await act(async () => {});
    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
  });

  it("(d) two failed writes restore the mirror a backed layer held before the clicks", async () => {
    setUp = true;
    storedLocale = "en";
    applyLocale("en");
    storePreSetupLocale("fr");
    let releaseFollow: () => void = () => {};
    let releaseFr: () => void = () => {};
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const first = calls++ === 0;
      const answer = refusedLocale(first ? null : "fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        if (first) releaseFollow = () => resolve(answer);
        else releaseFr = () => resolve(answer);
      });
    });
    await renderLayers(
      <>
        <NullChoiceProbe />
        <LanguageSwitcher variant="welcome" />
      </>,
    );

    // A spends the mirror at the click and applies the browser's German.
    fireEvent.click(screen.getByRole("button", { name: "follow" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    expect(readPreSetupLocale()).toBeNull();
    // B applies French.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));

    await act(async () => {
      releaseFollow();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    await act(async () => {
      releaseFr();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 1);
    await act(async () => {});

    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    expect(readPreSetupLocale()).toBe("fr");
    expect(api.PATCH).toHaveBeenCalledTimes(2);
  });

  it("A lands under a loading B; B's failure reveals A", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    let releaseA: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: { body?: { locale?: string | null } }) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = strictReply(reply.patch("/api/settings", 200, settings({ locale: "fr", theme: null })), {
        body: { locale: "fr" },
      })(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>(
        (resolve) => {
          releaseA = () => {
            storedLocale = "fr";
            resolve(answer);
          };
        },
      );
    });
    let releaseDe: () => void = () => {};
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    await renderLayers();

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" })); // loading

    // A's write lands while B is still loading: its invalidation is skipped.
    await act(async () => {
      releaseA();
    });
    await waitFor(() => expect(storedLocale).toBe("fr"));
    // B's load fails: the backed layer is A.
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());
    expect(strictLocale()).toBe("fr");
    expect(tolerantLocale()).toBe("fr");
    expect(chosenLocale()).toBe("fr");
    expect(activeLocale()).toBe("fr");
  });

  it("three choices: the unwind reveals the landed layer and pays its skipped refetch", async () => {
    setUp = true;
    storedLocale = "en";
    // The store starts without French: the third choice is a real load and
    // can fail. German and the source are here, so the first two apply.
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("en");
    let releaseA: () => void = () => {};
    let releaseB: () => void = () => {};
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const first = calls++ === 0;
      const answer = first
        ? refusedLocale("de")(path, init)
        : strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
            body: { locale: "en" },
          })(path, init);
      return new Promise<
        ReturnType<typeof reply.patch<"/api/settings", 200>> | ReturnType<typeof reply.patch<"/api/settings", 422>>
      >((resolve) => {
        if (first) releaseA = () => resolve(answer);
        else
          releaseB = () => {
            storedLocale = "en";
            resolve(answer);
          };
      });
    });
    await renderLayers();

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" })); // A
    await waitFor(() => expect(activeLocale()).toBe("de"));
    fireEvent.click(screen.getByRole("radio", { name: "English" })); // B
    await waitFor(() => expect(activeLocale()).toBe("en"));

    // C is a loading French choice: French is not in the store, and its chunk
    // is held.
    let releaseC: () => void = () => {};
    const cGate = new Promise<void>((resolve) => {
      releaseC = resolve;
    });
    catalogLoaders.fr = async () => {
      await cGate;
      throw new Error("chunk");
    };
    const readsBefore = settingsReads();
    fireEvent.click(screen.getByRole("radio", { name: "Français" })); // C loading

    // A's write fails under B and C; B's write lands while C is still loading.
    await act(async () => {
      releaseA();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    await act(async () => {
      releaseB();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 200, 1);
    await waitFor(() => expect(storedLocale).toBe("en"));
    expect(settingsReads()).toBe(readsBefore); // B's invalidation is skipped

    // C fails: the unwind reveals B and pays B's owed refetch.
    await act(async () => {
      releaseC();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());
    await waitFor(() => expect(settingsReads()).toBeGreaterThan(readsBefore));
    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
  });
});

// --- Round 4: the floor and the mirror's debt -------------------------------

describe("round 4 — the stack keeps its floor and pays the mirror", () => {
  const strictLocale = () =>
    queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale;
  const tolerantLocale = () =>
    queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale;

  async function renderLayers() {
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
  }

  it("H1: a dead floor survives a third click — two failed loads return the pre-click state", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    const frCatalog = merged.fr;
    if (frCatalog === undefined) throw new Error("missing catalog: fr");
    setCatalog("fr", frCatalog);
    applyLocale("en");
    let releaseV: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = refusedLocale("fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        releaseV = () => resolve(answer);
      });
    });
    let releaseDe: () => void = () => {};
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    await renderLayers();

    // V applies French; its write hangs. W (de) loads. V's write fails with W
    // above it, so V stays as the floor. X (de again) is the third click.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await act(async () => {
      releaseV();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));

    // W and X both fail; the floor must still be the state before V's click.
    await act(async () => {
      releaseDe();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());

    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
  });

  it("H1: a third click that writes and fails still returns to the dead floor", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    const frCatalog = merged.fr;
    if (frCatalog === undefined) throw new Error("missing catalog: fr");
    setCatalog("fr", frCatalog);
    applyLocale("en");
    let releaseV: () => void = () => {};
    let releaseX: () => void = () => {};
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const first = calls++ === 0;
      const answer = refusedLocale(first ? "fr" : "en")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        if (first) releaseV = () => resolve(answer);
        else releaseX = () => resolve(answer);
      });
    });
    let releaseDe: () => void = () => {};
    const deGate = new Promise<void>((resolve) => {
      releaseDe = resolve;
    });
    catalogLoaders.de = async () => {
      await deGate;
      throw new Error("chunk");
    };
    await renderLayers();

    fireEvent.click(screen.getByRole("radio", { name: "Français" })); // V
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" })); // W loading
    await act(async () => {
      releaseV();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 0);
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));

    // X applies from the store (English) and its write will be refused.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() => expect(activeLocale()).toBe("en"));
    await act(async () => {
      releaseDe(); // W's load fails under X
    });
    await act(async () => {
      releaseX();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 1);
    await act(async () => {});

    expect(strictLocale()).toBe("en");
    expect(tolerantLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
  });

  it("H23: a landed write's skipped mirror clear is paid by the reveal", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("en");
    storePreSetupLocale("fr");
    let releaseA: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = strictReply(reply.patch("/api/settings", 200, settings({ locale: "de", theme: null })), {
        body: { locale: "de" },
      })(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>(
        (resolve) => {
          releaseA = () => {
            storedLocale = "de";
            resolve(answer);
          };
        },
      );
    });
    let releaseFr: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    catalogLoaders.fr = async () => {
      await frGate;
      throw new Error("chunk");
    };
    await renderLayers();

    // A (de) applies, write in flight. B (fr) loads above it.
    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await waitFor(() => expect(activeLocale()).toBe("de"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));

    // A's write lands while B is live: its mirror clear is skipped but owed.
    await act(async () => {
      releaseA();
    });
    await waitFor(() => expect(storedLocale).toBe("de"));
    // B fails; the reveal must leave the mirror spent, not stale.
    await act(async () => {
      releaseFr();
    });
    await waitFor(() => expect(screen.getByTestId("toast")).toBeTruthy());

    expect(strictLocale()).toBe("de");
    expect(tolerantLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(activeLocale()).toBe("de");
    expect(readPreSetupLocale()).toBeNull();
  });
});

// --- T2 — a refused pre-setup write with no prior mirror leaves none ---------

describe("a refused pre-setup write with no prior mirror", () => {
  it("clears the mirror the click wrote — the prior choice was none", async () => {
    setUp = false; // the structural row does not exist
    applyLocale(null);
    api.PATCH.mockImplementationOnce(refusedLocale("en"));
    render(<LanguageSwitcher variant="welcome" preSetup />);

    fireEvent.click(screen.getByRole("radio", { name: "English" }));

    await waitFor(() => expect(activeLocale()).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(chosenLocale()).toBeNull();
    expect(readPreSetupLocale()).toBeNull();
  });

  it("a refused ask before setup leaves the mirror and the state", async () => {
    setUp = false;
    applyLocale("de");
    storePreSetupLocale("de");
    api.PATCH.mockImplementationOnce(refusedLocale("en"));
    api.GET.mockResolvedValue(reply.get("/api/settings", 500, undefined));
    render(<LanguageSwitcher variant="welcome" preSetup />);

    fireEvent.click(screen.getByRole("radio", { name: "English" }));

    await waitFor(() => expect(activeLocale()).toBe("de"));
    expectReturned(api.PATCH.mock.results, 422);
    expect(chosenLocale()).toBe("de");
    expect(readPreSetupLocale()).toBe("de");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
  });
});

// --- Ruling 6 — a floor reveal after a failed write refetches ---------------

describe("a floor reveal after a failed write", () => {
  it("refetches the refetched row over the pre-click floor", async () => {
    setUp = true;
    storedLocale = "en";
    applyLocale("en");
    let serverLocale: string | null = "en";
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get("/api/settings", 200, settings({ locale: serverLocale, theme: null }));
    });
    let releaseWrite: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const answer = refusedLocale("fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        releaseWrite = () => resolve(answer);
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <SaveSurfaceProbe />
        <SettingsAdopter />
        <LanguageSwitcher variant="welcome" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    // L (fr) applies; its write hangs.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));

    // Another client's row lands under the live layer.
    serverLocale = "de";
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"] });
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(activeLocale()).toBe("de");

    // L's write is refused: the floor is revealed at once, then the refetch
    // brings the server's row back over it.
    await act(async () => {
      releaseWrite();
    });
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de"),
    );
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(422);
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(activeLocale()).toBe("de");
    expect(api.PATCH).toHaveBeenCalledTimes(1);
  });

  it("a failed write's floor asks once and leaves the floor when the ask is offline", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    api.PATCH.mockImplementationOnce(refusedLocale("fr"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();
    api.GET.mockRejectedValue(new Error("offline"));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    // The ask is the one direct GET; it failed, so no settings query refetched
    // and the floor stands. A failed write shows no toast.
    expectReturned(api.PATCH.mock.results, 422);
    expect(settingsReads()).toBe(before + 1);
    expect(fetches).toHaveLength(0);
    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(screen.queryByTestId("toast")).toBeNull();
    unsubscribe();
  });

  it("a failed load's floor asks once and leaves the floor when the ask is offline", async () => {
    setUp = true;
    storedLocale = "en";
    resetCatalogs();
    applyLocale("en");
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();
    api.GET.mockRejectedValue(new Error("offline"));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    expect(settingsReads()).toBe(before + 1);
    expect(fetches).toHaveLength(0);
    expect(activeLocale()).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
    unsubscribe();
    quiet.mockRestore();
  });
});

// --- Ruling 8 — the floor asks the server once ------------------------------

describe("the floor's ask", () => {
  it("a click during the ask owns the state — the answer does not refetch over it", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let serverLocale: string | null = "de";
    let holdAsk = false;
    let releaseAsk: (() => void) | null = null;
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      if (holdAsk) {
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>(
          (resolve) => {
            releaseAsk = () =>
              resolve(reply.get("/api/settings", 200, settings({ locale: "de", theme: null })));
          },
        );
      }
      return reply.get("/api/settings", 200, settings({ locale: serverLocale, theme: null }));
    });
    let releaseEn: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", theme: null })), {
        body: { locale: "en" },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>(
        (resolve) => {
          releaseEn = () => {
            serverLocale = "en";
            resolve(answer);
          };
        },
      );
    });
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const { fetches, unsubscribe } = watchSettingsFetches();

    // The failed French load's ask hangs.
    holdAsk = true;
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});
    expect(releaseAsk).not.toBeNull();

    // A newer choice is live (its write in flight) when the answer arrives.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(activeLocale()).toBe("en");

    holdAsk = false;
    await act(async () => {
      releaseAsk?.();
    });
    await act(async () => {});

    // The answer may not refetch over the live newer choice.
    expect(fetches).toHaveLength(0);
    expect(activeLocale()).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");

    await act(async () => {
      releaseEn();
    });
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    unsubscribe();
    quiet.mockRestore();
  });

  it("a refused answer to the ask refetches no settings query", async () => {
    setUp = true;
    storedLocale = "de";
    applyLocale("de");
    api.PATCH.mockImplementationOnce(refusedLocale("fr"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();
    // The ask is answered, but refused: the `!response.ok` branch.
    api.GET.mockResolvedValue(reply.get("/api/settings", 500, undefined));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    // A refused answer is not a reconciliation: no settings query refetches,
    // the floor's German stands, and a failed write shows no toast.
    expectReturned(api.PATCH.mock.results, 422);
    expect(fetches).toHaveLength(0);
    expect(settingsReads()).toBe(before + 1);
    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(screen.queryByTestId("toast")).toBeNull();
    unsubscribe();
  });

  it("the ok answer is the reconciliation — no second request, the page follows the row", async () => {
    // HD-11: another writer holds `fr`, the click's write is refused, and the
    // ask answers `fr` once — then the service falls silent. A refetch here
    // would fail and dress the outage as nulls, turning the page; the answer
    // itself must write both entries.
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    api.PATCH.mockImplementationOnce(refusedLocale("fr"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();
    // The ask is answered; every later request is refused by the silence.
    api.GET.mockRejectedValue(new Error("offline"));
    api.GET.mockImplementationOnce(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get("/api/settings", 200, settings({ locale: "fr", theme: null }));
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // The answer's row stands in both entries in their own shapes, the store
    // adopts it, the page follows it — and no settings query ever fetched.
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr"),
    );
    expectReturned(api.PATCH.mock.results, 422);
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");
    expect(chosenLocale()).toBe("fr");
    expect(activeLocale()).toBe("fr");
    expect(fetches).toHaveLength(0);
    expect(settingsReads()).toBe(before + 1);
    unsubscribe();
  });

  it("a settings fetch that landed during the ask keeps the newer row", async () => {
    // Ruling 11: the answer is the row as of its request. A write in the
    // window (another writer's change here) refetches and lands while the ask
    // is out; its row is fresher, and the older answer may not put it back.
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let serverLocale: string | null = "de";
    let holdAsk = false;
    let releaseAsk: (() => void) | null = null;
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      if (holdAsk) {
        holdAsk = false;
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>(
          (resolve) => {
            releaseAsk = () =>
              resolve(reply.get("/api/settings", 200, settings({ locale: "de", theme: null })));
          },
        );
      }
      return reply.get("/api/settings", 200, settings({ locale: serverLocale, theme: null }));
    });
    api.PATCH.mockImplementationOnce(refusedLocale("fr"));
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const { unsubscribe } = watchSettingsFetches();

    // The French write is refused; the floor's ask goes out and hangs.
    holdAsk = true;
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});
    expect(releaseAsk).not.toBeNull();

    // Another writer's row lands through a real refetch while the ask is out.
    serverLocale = "en";
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"] });
    });
    await act(async () => {});
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");

    // The ask now answers the older row: it may not write it over the newer.
    await act(async () => {
      releaseAsk?.();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expectReturned(api.PATCH.mock.results, 422);
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    unsubscribe();
  });

  it("a floor answer with the old theme after a pending write settles keeps the confirmed theme in both caches", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let getCalls = 0;
    let holdAsk = false;
    let holdRefetch = false;
    let releaseAsk: (() => void) | null = null;
    api.GET.mockImplementation((path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      getCalls += 1;
      if (holdAsk) {
        holdAsk = false;
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>((resolve) => {
          releaseAsk = () =>
            resolve(reply.get("/api/settings", 200, settings({ locale: "de", theme: "light" })));
        });
      }
      if (holdRefetch) {
        // The settled write's own invalidation refetch stays in flight, so
        // the floor's answer is the next settings write to land.
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>(() => {});
      }
      return Promise.resolve(
        reply.get("/api/settings", 200, settings({ locale: "de", theme: "light" })),
      );
    });
    let releaseTheme!: () => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      if (path !== "/api/settings/theme") throw new Error(`unexpected request: ${path}`);
      const strict = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
        body: { theme: "dark" },
      });
      const answer = strict(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings/theme", 200>>>((resolve) => {
        releaseTheme = () => resolve(answer);
      });
    });
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <ThemeToggleProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    // The optimistic dark choice is pending on its PATCH.
    fireEvent.click(screen.getByRole("button", { name: "make-dark" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } }),
    );
    expect(document.documentElement.dataset.theme).toBe("dark");

    // The failed French switch sends the floor's ask out while dark is pending.
    holdAsk = true;
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});
    expect(releaseAsk).not.toBeNull();

    // The write settles first; its invalidation refetch hangs so the floor
    // answer is the next stale row to arrive.
    holdRefetch = true;
    const callsBeforeSettle = getCalls;
    await act(async () => {
      releaseTheme();
    });
    await waitFor(() => expect(getCalls).toBe(callsBeforeSettle + 2));
    expect(document.documentElement.dataset.theme).toBe("dark");

    // The floor's answer carries the old light theme: the read began before
    // the write settled, so the confirmed dark must win in both caches.
    await act(async () => {
      releaseAsk?.();
    });
    await act(async () => {});
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData<{ theme: string | null }>(["settings"])?.theme).toBe("dark");
    expect(queryClient.getQueryData<{ theme: string | null }>(["settings", "read"])?.theme).toBe("dark");
    quiet.mockRestore();
  });
});

// --- Theme choices survive the language layers' row restores ---------------

describe("theme choices survive language layer restores", () => {
  const row = (key: readonly unknown[]) =>
    queryClient.getQueryData<{
      locale: string | null;
      theme: string | null;
      author_name: string | null;
      daily_goal_words: number | null;
    }>(key);

  it("a refused language write rolls back its locale without resurrecting the pre-click theme", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let serverTheme: string | null = "light";
    let holdAsk = false;
    let releaseLocale!: () => void;
    let releaseTheme!: () => void;
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      if (holdAsk) {
        // The failed write's floor ask stays out while the rollback's cache
        // restore is inspected.
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>(() => {});
      }
      return reply.get(
        "/api/settings",
        200,
        settings({
          locale: storedLocale,
          theme: serverTheme,
          author_name: "H. Calder",
          daily_goal_words: 500,
        }),
      );
    });
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/settings") {
        const answer = refusedLocale("en")(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
          releaseLocale = () => resolve(answer);
        });
      }
      if (path === "/api/settings/theme") {
        const strict = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
          body: { theme: "dark" },
        });
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings/theme", 200>>>((resolve) => {
          releaseTheme = () => resolve(answer);
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <ThemeAdopter />
          <ThemeToggleProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));

    // The language write hangs; the layer's prior/patched snapshots hold light.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    await waitFor(() => expect(row(["settings"])?.locale).toBe("en"));

    // The theme choice lands while the language write is still pending.
    fireEvent.click(screen.getByRole("button", { name: "make-dark" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } }),
    );
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(row(["settings"])?.theme).toBe("dark");
    expect(row(["settings", "read"])?.theme).toBe("dark");

    // The language write is refused: the floor rollback restores locale de but
    // must keep the newer dark theme in both caches and on the document.
    holdAsk = true;
    await act(async () => {
      releaseLocale();
    });
    await waitFor(() => expect(activeLocale()).toBe("de"));
    await act(async () => {});
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(row(["settings"])).toMatchObject({
      locale: "de",
      theme: "dark",
      author_name: "H. Calder",
      daily_goal_words: 500,
    });
    expect(row(["settings", "read"])).toMatchObject({
      locale: "de",
      theme: "dark",
      author_name: "H. Calder",
      daily_goal_words: 500,
    });

    // The theme write then lands without losing the choice.
    serverTheme = "dark";
    await act(async () => {
      releaseTheme();
    });
    await waitFor(() => expect(row(["settings"])?.theme).toBe("dark"));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(api.PATCH.mock.results.map((result) => result.type)).toEqual(["return", "return"]);
    expect((await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(422);
    expect((await (api.PATCH.mock.results[1]!.value as Promise<{ response: Response }>)).response.status).toBe(200);
  });

  it("revealing an earlier locale layer keeps the newer theme and current other fields", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get(
        "/api/settings",
        200,
        settings({
          locale: storedLocale,
          theme: "light",
          author_name: "H. Calder",
          daily_goal_words: 500,
        }),
      );
    });
    // The earlier language write and the theme write both stay pending; the
    // theme snapshot in A's layer still carries the pre-click light theme.
    let releaseLocale!: () => void;
    let releaseTheme!: () => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/settings") {
        const strict = strictReply(
          reply.patch(
            "/api/settings",
            200,
            settings({
              locale: "en",
              theme: "dark",
              author_name: "Fresh Author",
              daily_goal_words: 500,
            }),
          ),
          { body: { locale: "en" } },
        );
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings", 200>>>((resolve) => {
          releaseLocale = () => resolve(answer);
        });
      }
      if (path === "/api/settings/theme") {
        const strict = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
          body: { theme: "dark" },
        });
        const answer = strict(path, init);
        return new Promise<ReturnType<typeof reply.patch<"/api/settings/theme", 200>>>((resolve) => {
          releaseTheme = () => resolve(answer);
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <ThemeAdopter />
          <ThemeToggleProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));

    // Layer A: English, write pending; its snapshots captured light.
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings", { body: { locale: "en" } }),
    );
    await waitFor(() => expect(row(["settings"])?.locale).toBe("en"));

    // A newer theme and a newer non-theme field land after A's snapshots.
    fireEvent.click(screen.getByRole("button", { name: "make-dark" }));
    await waitFor(() =>
      expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } }),
    );
    await act(async () => {
      queryClient.setQueryData<Record<string, unknown>>(["settings"], (current) => ({
        ...current,
        author_name: "Fresh Author",
      }));
      queryClient.setQueryData<Record<string, unknown>>(["settings", "read"], (current) => ({
        ...current,
        author_name: "Fresh Author",
      }));
    });

    // Layer B: French fails to load; the unwind reveals A through its patched
    // snapshots, which must restore only locale en and keep dark/Fresh Author.
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});
    expect(activeLocale()).toBe("en");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(row(["settings"])).toMatchObject({
      locale: "en",
      theme: "dark",
      author_name: "Fresh Author",
      daily_goal_words: 500,
    });
    expect(row(["settings", "read"])).toMatchObject({
      locale: "en",
      theme: "dark",
      author_name: "Fresh Author",
      daily_goal_words: 500,
    });
    // Settle both held writes so the module's shared write chain is free for
    // the next case.
    await act(async () => {
      releaseLocale();
      releaseTheme();
      await Promise.resolve();
      await Promise.resolve();
    });
    quiet.mockRestore();
  });
});

// --- Fix round 3 — a save that took the pending language --------------------

describe("a failed switch after a save took the pending language", () => {
  it("the reconciliation brings the row back into both entries", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let serverLocale: string | null = "de";
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get("/api/settings", 200, settings({ locale: serverLocale, theme: null }));
    });
    let releaseFr: () => void = () => {};
    const frGate = new Promise<void>((resolve) => {
      releaseFr = resolve;
    });
    catalogLoaders.fr = async () => {
      await frGate;
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    // The click patches both entries to `fr` while its chunk is out.
    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await act(async () => {});

    // The save's write and its refetch land the row's `fr`.
    serverLocale = "fr";
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["settings"] });
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr");

    // The chunk fails: the floor is revealed and the reconciliation refetches.
    await act(async () => {
      releaseFr();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await waitFor(() =>
      expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("fr"),
    );
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
    expect(chosenLocale()).toBe("fr");
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
    quiet.mockRestore();
  });

  it("a plain failed switch asks once and writes the same row without a fetch", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get("/api/settings", 200, settings({ locale: "de", theme: null }));
    });
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    // The ask answered the same row: it is written into both entries, no
    // settings query fetches, and the page is unchanged — the floor's language
    // and the load's one toast stand.
    expect(settingsReads()).toBe(before + 1);
    expect(fetches).toHaveLength(0);
    expect(activeLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
    unsubscribe();
    quiet.mockRestore();
  });

  it("a plain failed switch stays on the floor language when the settings read is offline", async () => {
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get("/api/settings", 200, settings({ locale: "de", theme: null }));
    });
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    const before = settingsReads();
    const { fetches, unsubscribe } = watchSettingsFetches();
    api.GET.mockRejectedValue(new Error("offline"));

    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    expect(settingsReads()).toBe(before + 1);
    expect(fetches).toHaveLength(0);
    expect(activeLocale()).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    expect(screen.getAllByTestId("toast")).toHaveLength(1);
    unsubscribe();
    quiet.mockRestore();
  });
});

// --- The setup boundary — the structural 409 is not a backing layer ---------

describe("the setup boundary", () => {
  it("a post-setup switch whose chunk fails keeps the row's language, asks once, and leaves no mirror", async () => {
    // Choose German on the welcome screen: the structural 409 accepts it into
    // the mirror before the row exists. Setup then stores that language and
    // spends the mirror. A post-setup switch whose chunk fails must not
    // resurrect the pre-setup layer: the row is the record, the mirror stays
    // spent, and the floor asks the server once.
    expectLocaleWrites("de");
    setUp = false;
    storedLocale = null;
    // The store starts without French so the post-setup switch is a real load
    // that can fail. German is here for the pre-setup choice. Nothing resets
    // between the structural 409 and the post-setup switch: the layer the 409
    // leaves is exactly what this case must prove removed.
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale(null); // the German browser, no stored choice yet

    const welcome = render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" preSetup />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" }));
    await waitFor(() => expect(readPreSetupLocale()).toBe("de"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    await act(async () => {});
    expect(chosenLocale()).toBe("de");
    welcome.unmount();

    // Setup completes: the provisioning write stores German and clears the
    // mirror; the row is the record from here on.
    setUp = true;
    storedLocale = "de";
    storePreSetupLocale(null);
    applyLocale("de");
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["settings"] });
    });
    await act(async () => {});

    // A post-setup switch whose French chunk fails: the state before the click
    // is the row's German, never the pre-setup layer's next or mirror.
    applyLocale("de");
    catalogLoaders.fr = async () => {
      throw new Error("chunk");
    };
    const before = settingsReads();
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});

    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(readPreSetupLocale()).toBeNull();
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("de");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("de");
    // The floor asks the server once — the pre-setup layer no longer answers
    // for a refusal it does not back.
    expect(settingsReads()).toBe(before + 1);
    quiet.mockRestore();
  });

  it("an older structural 409 landing under a newer live choice keeps the newer layer", async () => {
    // Two pre-setup choices overlap. The older one's structural 409 lands
    // while the newer click is live: removing the older layer must not lose
    // the newer one, whose refusal then restores the older accepted
    // mirror/language.
    setUp = false;
    storedLocale = null;
    applyLocale(null);
    let releaseDe: () => void = () => {};
    let releaseFr: () => void = () => {};
    let calls = 0;
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      const first = calls++ === 0;
      const strictDe = strictReply(reply.patch("/api/settings", 409, { detail: "setup required" }), {
        body: { locale: "de" },
      });
      const answer = first ? strictDe(path, init) : refusedLocale("fr")(path, init);
      return new Promise<
        ReturnType<typeof reply.patch<"/api/settings", 409>> | ReturnType<typeof reply.patch<"/api/settings", 422>>
      >((resolve) => {
        if (first) {
          releaseDe = () => resolve(answer as ReturnType<typeof reply.patch<"/api/settings", 409>>);
        } else {
          releaseFr = () => resolve(answer as ReturnType<typeof reply.patch<"/api/settings", 422>>);
        }
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" preSetup />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "Deutsch" })); // the older click
    await waitFor(() => expect(activeLocale()).toBe("de"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("radio", { name: "Français" })); // the newer, live click
    await waitFor(() => expect(activeLocale()).toBe("fr"));

    // The older click's structural 409 lands while the newer layer is live.
    await act(async () => {
      releaseDe();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 409, 0);
    await act(async () => {});

    // The newer choice is refused: the older accepted choice returns.
    await act(async () => {
      releaseFr();
    });
    await expectReturnedAsync(api.PATCH.mock.results, 422, 1);
    await act(async () => {});

    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(readPreSetupLocale()).toBe("de");
  });

  it("resetCatalogs drops the layer stack so a later case cannot inherit a floor", async () => {
    // The test bed's reset must forget the seam's bookkeeping too: a write left
    // in flight by one case cannot reveal a floor in the next.
    setUp = true;
    storedLocale = "en";
    applyLocale("en");
    let release: () => void = () => {};
    api.PATCH.mockImplementation(async (path: string, init?: unknown) => {
      const answer = refusedLocale("fr")(path, init);
      return new Promise<ReturnType<typeof reply.patch<"/api/settings", 422>>>((resolve) => {
        release = () => resolve(answer);
      });
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    await waitFor(() => expect(activeLocale()).toBe("fr"));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));

    // The reset lands while the write is still in flight; the state it would
    // have restored is gone with the stack.
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");

    await act(async () => {
      release();
    });
    await act(async () => {});

    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>)).response.status).toBe(422);
    expect(activeLocale()).toBe("de");
    expect(chosenLocale()).toBe("de");
    expect(readPreSetupLocale()).toBeNull();
  });
});

// --- A landed write's failed refetch keeps the stored choice ----------------

describe("a landed write whose settings refetch fails", () => {
  it("keeps the written language instead of adopting the browser", async () => {
    // The write lands, then its invalidation refetch is offline. The tolerant
    // read must keep the row it already settled, or the chrome adopts the
    // outage's nulls and turns the page to the browser.
    expectLocaleWrites("fr");
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = merged.de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    // A browser that speaks a language of its own: adopting the nulls would
    // visibly turn the page away from the written German.
    vi.stubGlobal("navigator", { language: "en-US", languages: ["en-US"] });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));

    // Every later read is offline: the landed write's invalidation refetch
    // cannot answer.
    api.GET.mockRejectedValue(new Error("offline"));
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await waitFor(() => expect(storedLocale).toBe("fr"));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("fr");
    expect(chosenLocale()).toBe("fr");
    expect(activeLocale()).toBe("fr");
  });
});

// --- The floor's freshness is a sequence, not a millisecond -----------------

describe("the floor's freshness", () => {
  it("a refetch that lands in the ask's own millisecond still overtakes it", async () => {
    // Ruling 11 with the clock held still: a refetch that lands after the ask
    // went out is newer even when both carry the same `Date.now()`. Only a
    // sequence number can tell them apart.
    setUp = true;
    storedLocale = "de";
    resetCatalogs();
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog: de");
    setCatalog("de", deCatalog);
    applyLocale("de");
    let serverLocale: string | null = "de";
    let holdAsk = false;
    let releaseAsk: (() => void) | null = null;
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      if (holdAsk) {
        holdAsk = false;
        return new Promise<ReturnType<typeof reply.get<"/api/settings", 200>>>(
          (resolve) => {
            releaseAsk = () =>
              resolve(reply.get("/api/settings", 200, settings({ locale: "de", theme: null })));
          },
        );
      }
      return reply.get("/api/settings", 200, settings({ locale: serverLocale, theme: null }));
    });
    api.PATCH.mockImplementationOnce(refusedLocale("fr"));
    const clock = vi.spyOn(Date, "now").mockReturnValue(1_000_000);
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <SaveSurfaceProbe />
          <SettingsAdopter />
          <LanguageSwitcher variant="welcome" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.status).toBe("success"));
    await waitFor(() => expect(queryClient.getQueryState(["settings"])?.status).toBe("success"));

    // The refused French write sends the floor's ask out; it hangs.
    holdAsk = true;
    await act(async () => {
      fireEvent.click(screen.getByRole("radio", { name: "Français" }));
    });
    await act(async () => {});
    expect(releaseAsk).not.toBeNull();

    // Another writer's row lands through a real refetch while the clock stands.
    serverLocale = "en";
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"] });
    });
    await act(async () => {});
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");

    // The older answer must not overwrite the newer row, same millisecond or
    // not.
    await act(async () => {
      releaseAsk?.();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expectReturned(api.PATCH.mock.results, 422);
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings"])?.locale).toBe("en");
    expect(queryClient.getQueryData<{ locale: string | null }>(["settings", "read"])?.locale).toBe("en");
    expect(chosenLocale()).toBe("en");
    expect(activeLocale()).toBe("en");
    clock.mockRestore();
  });
});
