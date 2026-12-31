// @vitest-environment jsdom
/**
 * The diagnose card's off face and its master switch (PR 3d Task 10) —
 * rendered in isolation over the mocked API client, the queries real.
 *
 * The pins: the board's off face (`p3-ki-aus` — title, the board's own
 * body sentence, the switch unchecked and named for the way back, no
 * provider link); the switch's two directions (on→PATCH `{"ai_disabled":
 * false}` at once, and the driver refetch brings the unconfigured face
 * with its link back; off→always the shared `AiOffDialog`, only its
 * acknowledged „Weiter“ writes); the switch riding every driver state
 * (R1); and a refused write in the app's usual notice form.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";

import { DiagnoseSection } from "./diagnoseSection";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

/** The driver read's answer — flipped per case, so a switch write's
 *  invalidation re-asks the mock and the card follows the new word. The
 *  settings read beside it only answers a regression: the switch's mutation
 *  must ask nothing before its PATCH (#1221), and the request log below
 *  names any read that sneaks back in. */
let driverKind: "fake" | "configured" | "unconfigured" | "disabled";

/** Every scripted request in order, so the switch tests can snapshot the
 *  settled render and prove the toggle sends the PATCH alone. */
let requests: string[] = [];

function scriptReads() {
  api.GET.mockImplementation(async (path: string) => {
    requests.push(`GET ${path}`);
    if (path === "/api/settings/driver") {
      return reply.get("/api/settings/driver", 200, {
        kind: driverKind,
        fakeAllowed: driverKind !== "unconfigured",
      });
    }
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de" }));
    }
    throw new Error(`unexpected GET: ${path}`);
  });
}

function renderSection() {
  return render(
    <QueryClientProvider client={queryClient}>
      <DiagnoseSection models={[]} />
    </QueryClientProvider>,
  );
}

const patches = () =>
  api.PATCH.mock.calls as unknown as Array<[string, { body: Record<string, unknown> }]>;

beforeEach(() => {
  api.GET.mockReset();
  api.POST.mockReset();
  api.PATCH.mockReset();
  api.PUT.mockReset();
  api.DELETE.mockReset();
  driverKind = "configured";
  requests = [];
  scriptReads();
  const strictOff = strictReply(reply.patch("/api/settings", 200, settings()), {
    body: { ai_disabled: false },
  });
  const strictOn = strictReply(reply.patch("/api/settings", 200, settings()), {
    body: { ai_disabled: true },
  });
  api.PATCH.mockImplementation((path: string, init?: unknown) => {
    requests.push(`PATCH ${path}`);
    const body = (init as { body?: { ai_disabled?: unknown } } | undefined)?.body;
    return body?.ai_disabled === true ? strictOn(path, init) : strictOff(path, init);
  });
  localStorage.clear();
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  applyLocale(null);
});

describe("the off face (board 9, p3-ki-aus)", () => {
  it("the card is the board's warning face: its title, its body, no provider link", async () => {
    driverKind = "disabled";
    renderSection();

    const card = await screen.findByTestId("driver-card");
    expect(card.getAttribute("data-driver-kind")).toBe("disabled");
    expect(within(card).getByText(catalogText(de, "settings.ai.diag.disabledTitle"))).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "settings.ai.diag.disabledBody"))).toBeTruthy();
    expect(within(card).queryByRole("link")).toBeNull();
    expect(within(card).queryByText(catalogText(de, "settings.ai.diag.noAction"))).toBeNull();
    expect(within(card).queryByText(catalogText(de, "errors.aiDisabled"))).toBeNull();
  });

  it("the switch is unchecked and named for the way back; the board's hint rides it", async () => {
    driverKind = "disabled";
    renderSection();

    const control = await screen.findByTestId("ai-master-switch");
    expect(control.getAttribute("role")).toBe("switch");
    expect(control.getAttribute("aria-checked")).toBe("false");
    expect(control.getAttribute("id")).toBe("ai-master-switch");
    expect(screen.getByText(catalogText(de, "settings.ai.diag.switchOnHint"))).toBeTruthy();
  });
});

describe("the switch's two directions", () => {
  it("off→on patches once, without a confirmation, and the refetch brings the unconfigured face with its link", async () => {
    driverKind = "disabled";
    renderSection();
    // The write's invalidation re-asks the driver read as the write lands,
    // so the scripted backend's next word stands ready at the click. Without
    // a provider that word is `unconfigured`, and the card falls back to its
    // face with its link.
    const opener = await screen.findByTestId("ai-master-switch");
    driverKind = "unconfigured";
    // The settled render is the baseline: whatever the card read on mount is
    // not the mutation's, so only the toggle's own request may follow.
    const atRest = requests.length;
    fireEvent.click(opener);

    await waitFor(() => expect(patches()).toHaveLength(1));
    expect(patches()[0]![0]).toBe("/api/settings");
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    // The flag travels alone: no stored locale is read or re-sent, so a
    // concurrent language write in another tab can never be reverted. The
    // successful write's own invalidation refetch may follow; nothing may
    // precede the PATCH.
    expect(requests[atRest]).toBe("PATCH /api/settings");
    expect(patches()[0]![1].body).toEqual({ ai_disabled: false });
    await waitFor(() =>
      expect(screen.getByTestId("driver-card").getAttribute("data-driver-kind")).toBe("unconfigured"),
    );
    const card = screen.getByTestId("driver-card");
    expect(within(card).getByText(catalogText(de, "settings.ai.diag.unconfiguredTitle"))).toBeTruthy();
    const link = within(card).getByRole("link");
    expect(link.getAttribute("href")).toBe("#sektion-provider");
    // The switch followed the flag: on. And the keyboard keeps its place:
    // the new row's control owns the focus the old one lost to the swap.
    const mountedSwitch = within(card).getByTestId("ai-master-switch");
    expect(mountedSwitch.getAttribute("aria-checked")).toBe("true");
    expect(document.activeElement).toBe(mountedSwitch);
  });

  it("a move to another control while the write is out keeps the focus there", async () => {
    // The hand-back is for the keyboard user who waited; one who tabbed or
    // clicked elsewhere while the write was out keeps their place — a forced
    // restore would interrupt the new interaction.
    driverKind = "disabled";
    renderSection();
    fireEvent.click(await screen.findByTestId("ai-master-switch"));
    // A deliberate target outside the section, focused before any await.
    const elsewhere = document.createElement("input");
    elsewhere.id = "focus-elsewhere";
    document.body.appendChild(elsewhere);
    elsewhere.focus();
    expect(document.activeElement).toBe(elsewhere);

    driverKind = "unconfigured";
    await waitFor(() =>
      expect(screen.getByTestId("driver-card").getAttribute("data-driver-kind")).toBe("unconfigured"),
    );
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(document.activeElement).toBe(elsewhere);
    expect(document.activeElement).not.toBe(screen.getByTestId("ai-master-switch"));
    elsewhere.remove();
  });

  it("on→off opens the shared confirmation and patches nothing until it stands", async () => {
    renderSection();
    fireEvent.click(await screen.findByTestId("ai-master-switch"));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(catalogText(de, "app.aiOff.title"))).toBeTruthy();
    expect(patches()).toHaveLength(0);
  });

  it("the acknowledged „Weiter“ writes the off flag, and the refetch brings the off face", async () => {
    renderSection();
    // The scripted backend's next word stands ready at the acknowledged
    // „Weiter": the refetch answers it, and the card wears the off face.
    fireEvent.click(await screen.findByTestId("ai-master-switch"));
    await screen.findByRole("dialog");
    driverKind = "disabled";
    const atRest = requests.length;
    fireEvent.click(screen.getByTestId("ai-off-acknowledge"));
    fireEvent.click(screen.getByTestId("ai-off-continue"));

    await waitFor(() => expect(patches()).toHaveLength(1));
    expect(patches()[0]![0]).toBe("/api/settings");
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    // Nothing is asked before the write: the PATCH is the very next request.
    expect(requests[atRest]).toBe("PATCH /api/settings");
    expect(patches()[0]![1].body).toEqual({ ai_disabled: true });
    await waitFor(() =>
      expect(screen.getByTestId("driver-card").getAttribute("data-driver-kind")).toBe("disabled"),
    );
    const card = screen.getByTestId("driver-card");
    const mountedSwitch = within(card).getByTestId("ai-master-switch");
    expect(mountedSwitch.getAttribute("aria-checked")).toBe("false");
    // The card swap re-mounted the row; the keyboard stays on the switch.
    expect(document.activeElement).toBe(mountedSwitch);
    // The dialog answered: it is gone.
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("„Weiter“ stays locked until the checkbox acknowledges", async () => {
    renderSection();
    fireEvent.click(await screen.findByTestId("ai-master-switch"));
    await screen.findByRole("dialog");
    const proceed = screen.getByTestId("ai-off-continue") as HTMLButtonElement;
    expect(proceed.disabled).toBe(true);
    fireEvent.click(screen.getByTestId("ai-off-acknowledge"));
    expect(proceed.disabled).toBe(false);
  });

  it("„Zurück“ answers the safe way: no write, the switch stands", async () => {
    renderSection();
    fireEvent.click(await screen.findByTestId("ai-master-switch"));
    await screen.findByRole("dialog");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: catalogText(de, "app.aiOff.back") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(patches()).toHaveLength(0);
    // The opener stands, still on: the flag never moved.
    expect(screen.getByTestId("ai-master-switch").getAttribute("aria-checked")).toBe("true");
  });

  it("never reads the stored locale: the flag travels alone", async () => {
    // #1221: the write reads no stored answer at all — not a chosen locale,
    // not the browser-follow null — so nothing it sends can revert one.
    driverKind = "disabled";
    renderSection();
    const opener = await screen.findByTestId("ai-master-switch");
    const atRest = requests.length;
    fireEvent.click(opener);

    await waitFor(() => expect(patches()).toHaveLength(1));
    expect(requests[atRest]).toBe("PATCH /api/settings");
    expect(patches()[0]![1].body).toEqual({ ai_disabled: false });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a refused write appears in the usual notice form, and the switch keeps its truth", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 409, { detail: "refused" }), {
        body: { ai_disabled: false },
      }),
    );
    driverKind = "disabled";
    renderSection();
    fireEvent.click(await screen.findByTestId("ai-master-switch"));

    const alert = await screen.findByTestId("ai-master-switch-error");
    expect(alert.textContent).toBe(catalogText(de, "errors.refused"));
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    // The write never landed, so the driver's word stands: off.
    expect(screen.getByTestId("ai-master-switch").getAttribute("aria-checked")).toBe("false");
  });
});

describe("the switch rides every driver state (R1)", () => {
  it.each(["fake", "configured", "unconfigured"] as const)(
    "%s: the card keeps its face and carries the on switch",
    async (kind) => {
      driverKind = kind;
      renderSection();

      const card = await screen.findByTestId("driver-card");
      expect(card.getAttribute("data-driver-kind")).toBe(kind);
      // The switch is named for its one action; the label and its sr-only
      // twin share the sentence, so the name is the assertion.
      const control = within(card).getByRole("switch", { name: catalogText(de, "settings.ai.diag.switchOff") });
      expect(control.getAttribute("aria-checked")).toBe("true");
      expect(within(card).getByText(catalogText(de, "settings.ai.diag.switchOffHint"))).toBeTruthy();
    },
  );

  it("the unconfigured card keeps the provider link beside the switch; the configured card keeps its no-action word", async () => {
    driverKind = "unconfigured";
    renderSection();
    const card = await screen.findByTestId("driver-card");
    expect(within(card).getByRole("link").getAttribute("href")).toBe("#sektion-provider");

    cleanup();
    queryClient.clear();
    driverKind = "configured";
    renderSection();
    const configuredCard = await screen.findByTestId("driver-card");
    expect(within(configuredCard).getByText(catalogText(de, "settings.ai.diag.noAction"))).toBeTruthy();
  });
});
