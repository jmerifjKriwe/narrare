// @vitest-environment jsdom
/**
 * The Updates section (Task 3): the update check's interval, small and local.
 *
 * The section is not a second dirty form — one field, the save enabled only
 * when the answer is valid and differs from the stored one, the saved line
 * and the retryable refusal line. The write rides the settings page's own
 * PATCH through `useUpdateSettings`, the locale always carried, so the
 * section never invents a second settings contract.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";

import { UpdatesSection } from "./UpdatesSection";
import { UPDATE_INTERVAL_MAX, UPDATE_INTERVAL_MIN } from "./updateInterval";

/** The catalog's ICU messages, rendered with the mirror's own bounds. */
const META = catalogText(de, "settings.update.meta")
  .replace("{min}", String(UPDATE_INTERVAL_MIN))
  .replace("{max}", String(UPDATE_INTERVAL_MAX));
const INVALID = catalogText(de, "settings.update.invalid")
  .replace("{min}", String(UPDATE_INTERVAL_MIN))
  .replace("{max}", String(UPDATE_INTERVAL_MAX));

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

function row(interval: number | null = 7) {
  return { locale: "de" as string | null, update_check_interval_days: interval };
}

function renderSection(interval: number | null = 7) {
  render(
    <QueryClientProvider client={queryClient}>
      <UpdatesSection row={row(interval)} />
    </QueryClientProvider>,
  );
}

function intervalInput(): HTMLInputElement {
  return screen.getByLabelText(catalogText(de, "settings.update.label")) as HTMLInputElement;
}

function saveButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: catalogText(de, "settings.update.save") }) as HTMLButtonElement;
}

beforeEach(() => {
  api.PATCH.mockReset();
  api.PATCH.mockImplementation(
    strictReply(reply.patch("/api/settings", 200, settings()), {
      body: { locale: "de", update_check_interval_days: 3 },
    }),
  );
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
});

describe("the Updates section", () => {
  it("keeps the bounds hints as ICU messages, not repeated literals", () => {
    // The rendered hint must follow the mirror's constants; a catalog that
    // spells "1 to 365" would survive a bound change and split the form.
    for (const catalog of [de, en, fr]) {
      for (const key of ["settings.update.meta", "settings.update.invalid"] as const) {
        expect(catalogText(catalog, key)).toContain("{min}");
        expect(catalogText(catalog, key)).toContain("{max}");
      }
    }
  });

  it("renders the stored interval and a pristine save rests", () => {
    renderSection(7);
    expect(intervalInput().value).toBe("7");
    expect(screen.getByText(META)).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(saveButton());
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("an unset row opens on the product default, not an empty field", () => {
    renderSection(null);
    expect(intervalInput().value).toBe("7");
    expect(saveButton().disabled).toBe(true);
  });

  it("a changed interval rides the settings PATCH and the saved line answers", async () => {
    renderSection(7);

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/settings");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({
      locale: "de",
      update_check_interval_days: 3,
    });
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    // The accepted answer is no change while the rendered row is still the
    // pre-write one: a second identical PATCH cannot fire in that window.
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(saveButton());
    expect(api.PATCH).toHaveBeenCalledTimes(1);
  });

  it("an out-of-range interval disables the save and names itself", () => {
    renderSection(7);

    for (const value of [String(UPDATE_INTERVAL_MIN - 1), String(UPDATE_INTERVAL_MAX + 1), ""]) {
      fireEvent.change(intervalInput(), { target: { value } });
      expect(saveButton().disabled).toBe(true);
    }
    expect(screen.getByText(INVALID)).toBeTruthy();
    fireEvent.click(saveButton());
    expect(api.PATCH).not.toHaveBeenCalled();

    // The bounds themselves are valid answers, and the refusal line retires.
    for (const value of [String(UPDATE_INTERVAL_MIN), String(UPDATE_INTERVAL_MAX)]) {
      fireEvent.change(intervalInput(), { target: { value } });
      expect(saveButton().disabled).toBe(false);
    }
    expect(screen.queryByText(INVALID)).toBeNull();
  });

  it("Task 6 delta pins: the updates save rides the shared Button at sm (33.04px -> 32px), gated !dirty||busy, busy word + spinner swap", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strict = strictReply(reply.patch("/api/settings", 200, settings()), {
      body: { locale: "de", update_check_interval_days: 3 },
    });
    api.PATCH.mockImplementationOnce(async (path: string, init?: unknown) => {
      const answer = strict(path, init);
      await gate;
      return answer;
    });
    renderSection(7);
    expect(saveButton().className).toContain("h-8 px-3 text-meta");
    expect(saveButton().className).toContain("bg-primary");
    expect(saveButton().querySelector(".animate-spin")).toBeNull();
    expect(saveButton().disabled).toBe(true);
    fireEvent.change(intervalInput(), { target: { value: "3" } });
    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());
    const busy = await screen.findByRole("button", { name: catalogText(de, "settings.update.saving") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    release();
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.update.saving"))).toBeNull());
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", {
      body: { locale: "de", update_check_interval_days: 3 },
    });
  });

  it("a refused save keeps the answer and the retry re-runs the ask", async () => {
    let refuse = true;
    const strictRefused = strictReply(reply.patch("/api/settings", 409, { detail: "refused" }), {
      body: { locale: "de", update_check_interval_days: 3 },
    });
    const strictAccepted = strictReply(reply.patch("/api/settings", 200, settings()), {
      body: { locale: "de", update_check_interval_days: 3 },
    });
    api.PATCH.mockImplementation((path: string, init?: unknown) =>
      refuse ? strictRefused(path, init) : strictAccepted(path, init),
    );
    renderSection(7);

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    fireEvent.click(saveButton());

    expect(await screen.findByText(catalogText(de, "settings.update.error"))).toBeTruthy();
    expect(intervalInput().value).toBe("3");
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", {
      body: { locale: "de", update_check_interval_days: 3 },
    });

    refuse = false;
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.retry") }));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.update.error"))).toBeNull());
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    expect((api.PATCH.mock.results[1]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PATCH).toHaveBeenCalledTimes(2);
    expect(api.PATCH).toHaveBeenLastCalledWith("/api/settings", {
      body: { locale: "de", update_check_interval_days: 3 },
    });
  });

  it("a language switch re-renders the refusal in the reader's language", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 409, { detail: "refused" }), {
        body: { locale: "de", update_check_interval_days: 3 },
      }),
    );
    renderSection(7);

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    fireEvent.click(saveButton());
    expect(await screen.findByText(catalogText(de, "settings.update.error"))).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", {
      body: { locale: "de", update_check_interval_days: 3 },
    });

    act(() => applyLocale("en"));
    expect(await screen.findByText(en["settings.update.error"])).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "settings.update.error"))).toBeNull();
  });

  it("reconciles when another writer moves the stored interval", async () => {
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);

    // Another writer moved the stored row to 14 while the section was open.
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(14)} />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("14");
    expect(saveButton().disabled).toBe(true);
    expect(screen.queryByText(catalogText(de, "settings.update.saved"))).toBeNull();
  });

  it("keeps the saved confirmation when the row catches up with its own save", async () => {
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();

    // The invalidated settings read refetches and returns the just-saved row.
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(3)} />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("3");
    expect(screen.getByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("reconciles a pristine field when the stored interval moves", () => {
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} />
      </QueryClientProvider>,
    );

    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(14)} />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("14");
    expect(saveButton().disabled).toBe(true);
  });

  it("keeps a dirty draft when another writer moves the stored interval", () => {
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "5" } });
    expect(saveButton().disabled).toBe(false);

    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(14)} />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("5");
    expect(saveButton().disabled).toBe(false);
  });

  it("reconciles when a refetch returns the previous value after an external revert", async () => {
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} rowVersion={1} />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "3" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);

    // Another writer restored 7 before our refetch landed; the row value is
    // unchanged but the read is newer, so the stale lastSaved lock must clear.
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection row={row(7)} rowVersion={2} />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("7");
    expect(saveButton().disabled).toBe(true);
    expect(screen.queryByText(catalogText(de, "settings.update.saved"))).toBeNull();
  });

  it("keeps the saved confirmation when a local locale patch arrives before refetch", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", update_check_interval_days: 7 },
      }),
    );
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection
          row={{ locale: "de", update_check_interval_days: 3 }}
          rowVersion={1}
        />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "7" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();

    // A local language patch updates the cached row and its timestamp, but the
    // interval value is still the old server answer until the refetch lands.
    const fetchState = vi.spyOn(queryClient, "getQueryState").mockReturnValue({
      fetchStatus: "fetching",
    } as ReturnType<typeof queryClient.getQueryState>);
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection
          row={{ locale: "en", update_check_interval_days: 3 }}
          rowVersion={2}
        />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("7");
    expect(screen.getByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);

    fetchState.mockReturnValue({
      fetchStatus: "idle",
    } as ReturnType<typeof queryClient.getQueryState>);
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection
          row={{ locale: "en", update_check_interval_days: 7 }}
          rowVersion={3}
        />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("7");
    expect(screen.getByText(catalogText(de, "settings.update.saved"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    fetchState.mockRestore();
  });

  it("reconciles when a server refetch reverts the interval with a locale change", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", update_check_interval_days: 7 },
      }),
    );
    const view = render(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection
          row={{ locale: "de", update_check_interval_days: 3 }}
          rowVersion={1}
        />
      </QueryClientProvider>,
    );

    fireEvent.change(intervalInput(), { target: { value: "7" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(catalogText(de, "settings.update.saved"))).toBeTruthy();

    const fetchState = vi.spyOn(queryClient, "getQueryState").mockReturnValue({
      fetchStatus: "idle",
    } as ReturnType<typeof queryClient.getQueryState>);
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UpdatesSection
          row={{ locale: "en", update_check_interval_days: 3 }}
          rowVersion={2}
        />
      </QueryClientProvider>,
    );

    expect(intervalInput().value).toBe("3");
    expect(saveButton().disabled).toBe(true);
    expect(screen.queryByText(catalogText(de, "settings.update.saved"))).toBeNull();
    fetchState.mockRestore();
  });
});

describe("Task 9 — D8 shared-Input wiring", () => {
  it("invalid stands beside the field and both hint and error are named", () => {
    renderSection();
    fireEvent.change(intervalInput(), { target: { value: "0" } });
    const input = intervalInput();
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const describedBy = input.getAttribute("aria-describedby") ?? "";
    expect(describedBy).toContain("settings-update-interval-hint");
    expect(describedBy).toContain("settings-update-interval-error");
    expect(document.getElementById("settings-update-interval-error")?.textContent).toBe(INVALID);
    expect(document.getElementById("settings-update-interval-hint")?.textContent).toBe(
      catalogText(de, "settings.update.hint"),
    );
  });

  it("the field wears the shared control face", () => {
    renderSection();
    expect(intervalInput().className).toContain("rounded-[var(--radius-control)]");
    expect(intervalInput().className).toContain("h-9");
  });
});
