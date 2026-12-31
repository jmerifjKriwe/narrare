// @vitest-environment jsdom
/**
 * The Atelier-Standard section (#905) — the settings surface's second dirty
 * form. The pins: the four stored answers render in the draft's controls;
 * an unset answer shows the honest neutral rather than a guessed default;
 * the badge follows the same value comparison the save runs; the save is
 * diff-only with the locale always carried; a carried null clears; a refusal
 * keeps every answer and its retry re-runs the ask.
 *
 * The API client is mocked at its module boundary; the query client and the
 * locale catalog are the real ones, so the assertions read the words a
 * writer would see.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";

import { AtelierDefaultsForm, type AtelierRow } from "./AtelierDefaultsForm";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

function row(overrides: Partial<AtelierRow> = {}): AtelierRow {
  return {
    locale: "de",
    author_typology: null,
    dramatic_form: null,
    ai_role: null,
    canon_strictness: null,
    ...overrides,
  };
}

function renderForm(stored: AtelierRow = row()) {
  render(
    <QueryClientProvider client={queryClient}>
      <AtelierDefaultsForm row={stored} />
    </QueryClientProvider>,
  );
}

const patches = () => api.PATCH.mock.calls.filter(([path]) => path === "/api/settings");

function radio(name: string): HTMLInputElement {
  return screen.getByRole("radio", { name }) as HTMLInputElement;
}

function canonInput(): HTMLInputElement {
  return screen.getByLabelText(catalogText(de, "settings.atelier.canon.label")) as HTMLInputElement;
}

function formSelect(): HTMLSelectElement {
  return screen.getByLabelText(catalogText(de, "settings.atelier.form.label")) as HTMLSelectElement;
}

function saveButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: catalogText(de, "settings.atelier.save") }) as HTMLButtonElement;
}

function clearButton(field: string): HTMLButtonElement {
  return screen.getByRole("button", {
    name: catalogText(de, "settings.atelier.clearField").replace("{field}", field),
  }) as HTMLButtonElement;
}

beforeEach(() => {
  api.PATCH.mockReset();
  api.PATCH.mockImplementation(() => {
    throw new Error("unexpected unscripted PATCH /api/settings");
  });
  queryClient.clear();
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
});

describe("the Atelier-Standard section", () => {
  it("renders the four controls under the draft's heading", () => {
    renderForm();
    expect(screen.getByRole("heading", { name: catalogText(de, "settings.atelier.heading") })).toBeTruthy();
    expect(screen.getByRole("form", { name: catalogText(de, "settings.atelier.heading") })).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.atelier.sub"))).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "settings.atelier.typology.label") })).toBeTruthy();
    expect(formSelect()).toBeTruthy();
    expect(formSelect().name).toBe("dramatic_form");
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "settings.atelier.role.label") })).toBeTruthy();
    expect(canonInput()).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.atelier.note"))).toBeTruthy();
  });

  it("an unset row shows the honest neutral, not a guessed default", () => {
    renderForm();
    for (const name of [
      catalogText(de, "settings.atelier.typology.plotter.label"),
      catalogText(de, "settings.atelier.typology.pantser.label"),
      catalogText(de, "settings.atelier.typology.plantser.label"),
      catalogText(de, "settings.atelier.role.archivar.label"),
      catalogText(de, "settings.atelier.role.coautor.label"),
      catalogText(de, "settings.atelier.role.lektor.label"),
      catalogText(de, "settings.atelier.role.sparring.label"),
    ]) {
      expect(radio(name).checked).toBe(false);
    }
    expect(formSelect().value).toBe("");
    expect(screen.getByText(catalogText(de, "settings.atelier.canon.unset"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("marks the stored answers: cards, select, slider and the named canon stop", () => {
    renderForm(row({ author_typology: "plotter", dramatic_form: "three-act", ai_role: "lektor", canon_strictness: 3 }));
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);
    expect(radio(catalogText(de, "settings.atelier.typology.pantser.label")).checked).toBe(false);
    expect(formSelect().value).toBe("three-act");
    expect(radio(catalogText(de, "settings.atelier.role.lektor.label")).checked).toBe(true);
    expect(canonInput().value).toBe("3");
    expect(
      screen.getByText(
        catalogText(de, "settings.atelier.canon.badgeNamed")
          .replace("{n}", "3")
          .replace("{name}", catalogText(de, "settings.atelier.canon.balanced")),
      ),
    ).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("a pristine save writes nothing — no diff, no ask", () => {
    renderForm(row({ author_typology: "plotter" }));
    // Submit the form directly: the disabled button is one guard, the save's
    // empty-diff early return is the other and must stand on its own.
    fireEvent.submit(screen.getByRole("form", { name: catalogText(de, "settings.atelier.heading") }));
    expect(patches().length).toBe(0);
  });

  it("a value reverted to the stored one retires the badge and asks nothing", () => {
    renderForm(row({ author_typology: "plotter", canon_strictness: 3 }));
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.pantser.label")));
    fireEvent.change(canonInput(), { target: { value: "5" } });
    expect(screen.getByText(catalogText(de, "settings.atelier.dirty"))).toBeTruthy();
    expect(saveButton().disabled).toBe(false);

    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.plotter.label")));
    fireEvent.change(canonInput(), { target: { value: "3" } });
    expect(screen.queryByText(catalogText(de, "settings.atelier.dirty"))).toBeNull();
    expect(saveButton().disabled).toBe(true);
    fireEvent.submit(screen.getByRole("form", { name: catalogText(de, "settings.atelier.heading") }));
    expect(patches().length).toBe(0);
  });

  it("a dirty author type shows the badge; the save carries only that field", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", author_typology: "pantser" },
      }),
    );
    renderForm();
    expect(screen.queryByText(catalogText(de, "settings.atelier.dirty"))).toBeNull();
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.pantser.label")));
    expect(screen.getByText(catalogText(de, "settings.atelier.dirty"))).toBeTruthy();
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", author_typology: "pantser" });
    expect(radio(catalogText(de, "settings.atelier.typology.pantser.label")).checked).toBe(true);
  });

  it("the dramatic form select rides its own wire name", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", dramatic_form: "five-act" },
      }),
    );
    renderForm();
    fireEvent.change(formSelect(), { target: { value: "five-act" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", dramatic_form: "five-act" });
  });

  it("shows an out-of-vocabulary stored form so it is visible and clearable", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", dramatic_form: null },
      }),
    );
    renderForm(row({ dramatic_form: "opera-cycle" }));
    expect(formSelect().value).toBe("opera-cycle");
    expect(
      screen.getByRole("option", {
        name: catalogText(de, "settings.atelier.form.custom").replace("{form}", "opera-cycle"),
      }),
    ).toBeTruthy();

    fireEvent.change(formSelect(), { target: { value: "" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", dramatic_form: null });
  });

  it("the AI role cards ride their own wire name", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", ai_role: "coautor" },
      }),
    );
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.role.coautor.label")));
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", ai_role: "coautor" });
  });

  it("the canon slider carries the chosen level", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", canon_strictness: 5 },
      }),
    );
    renderForm();
    fireEvent.change(canonInput(), { target: { value: "5" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", canon_strictness: 5 });
    expect(
      screen.getByText(
        catalogText(de, "settings.atelier.canon.badgeNamed")
          .replace("{n}", "5")
          .replace("{name}", catalogText(de, "settings.atelier.canon.strict")),
      ),
    ).toBeTruthy();
  });

  it("a pointerdown at the resting position chooses level 3 in one gesture", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", canon_strictness: 3 },
      }),
    );
    renderForm();
    fireEvent.pointerDown(canonInput());
    expect(saveButton().disabled).toBe(false);
    expect(
      screen.getByText(
        catalogText(de, "settings.atelier.canon.badgeNamed")
          .replace("{n}", "3")
          .replace("{name}", catalogText(de, "settings.atelier.canon.balanced")),
      ),
    ).toBeTruthy();

    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({ locale: "de", canon_strictness: 3 });
  });

  it("the first arrow key from unset also commits the resting level", () => {
    renderForm();
    fireEvent.keyDown(canonInput(), { key: "ArrowRight" });
    expect(saveButton().disabled).toBe(false);
    expect(
      screen.getByText(
        catalogText(de, "settings.atelier.canon.badgeNamed")
          .replace("{n}", "3")
          .replace("{name}", catalogText(de, "settings.atelier.canon.balanced")),
      ),
    ).toBeTruthy();
  });

  it("both cards dirtied ride together in one body", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: { locale: "de", author_typology: "plantser", ai_role: "sparring" },
      }),
    );
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.plantser.label")));
    fireEvent.click(radio(catalogText(de, "settings.atelier.role.sparring.label")));
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({
      locale: "de",
      author_typology: "plantser",
      ai_role: "sparring",
    });
  });

  it("a carried null clears each stored answer", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings()), {
        body: {
          locale: "de",
          author_typology: null,
          dramatic_form: null,
          ai_role: null,
          canon_strictness: null,
        },
      }),
    );
    renderForm(
      row({
        author_typology: "plotter",
        dramatic_form: "three-act",
        ai_role: "lektor",
        canon_strictness: 4,
      }),
    );
    fireEvent.click(clearButton(catalogText(de, "settings.atelier.typology.label")));
    fireEvent.change(formSelect(), { target: { value: "" } });
    fireEvent.click(clearButton(catalogText(de, "settings.atelier.role.label")));
    fireEvent.click(clearButton(catalogText(de, "settings.atelier.canon.label")));
    fireEvent.click(saveButton());
    await waitFor(() => expect(patches().length).toBe(1));
    expect(patches()[0]![1].body).toEqual({
      locale: "de",
      author_typology: null,
      dramatic_form: null,
      ai_role: null,
      canon_strictness: null,
    });
  });

  it("clearing a field returns focus to its group's first control", async () => {
    renderForm(row({ author_typology: "plotter", ai_role: "lektor", canon_strictness: 4 }));

    fireEvent.click(clearButton(catalogText(de, "settings.atelier.typology.label")));
    await waitFor(() =>
      expect(document.activeElement).toBe(radio(catalogText(de, "settings.atelier.typology.plotter.label"))),
    );

    fireEvent.click(clearButton(catalogText(de, "settings.atelier.role.label")));
    await waitFor(() =>
      expect(document.activeElement).toBe(radio(catalogText(de, "settings.atelier.role.archivar.label"))),
    );

    fireEvent.click(clearButton(catalogText(de, "settings.atelier.canon.label")));
    await waitFor(() => expect(document.activeElement).toBe(canonInput()));
  });

  it("Verwerfen returns the stored baseline and retires the badge", () => {
    renderForm(row({ author_typology: "plotter", canon_strictness: 3 }));
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.pantser.label")));
    fireEvent.change(canonInput(), { target: { value: "5" } });
    expect(screen.getByText(catalogText(de, "settings.atelier.dirty"))).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.atelier.discard") }));
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);
    expect(canonInput().value).toBe("3");
    expect(screen.queryByText(catalogText(de, "settings.atelier.dirty"))).toBeNull();
    expect(patches().length).toBe(0);
  });

  it("a 422 refusal names itself, keeps the answers, and the retry re-runs the ask", async () => {
    const expected = {
      body: { locale: "de", author_typology: "plotter" },
    };
    api.PATCH.mockImplementationOnce(
      strictReply(
        reply.patch("/api/settings", 422, {
          detail: [{ loc: ["body", "author_typology"], msg: "unknown", type: "value_error" }],
        }),
        expected,
      ),
    ).mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 200, settings()), expected),
    );
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.plotter.label")));
    fireEvent.click(saveButton());
    expect(await screen.findByText(catalogText(de, "settings.atelier.refused"))).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.atelier.retry") }));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "settings.atelier.refused"))).toBeNull());
    expect(patches().length).toBe(2);
    expect(patches().map(([, init]) => init.body)).toEqual([
      { locale: "de", author_typology: "plotter" },
      { locale: "de", author_typology: "plotter" },
    ]);
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    expect((api.PATCH.mock.results[1]!.value as { response: Response }).response.status).toBe(200);
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);
  });

  it("any other refusal wears the family's loss-free line", async () => {
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 409, { detail: "refused" }), {
        body: { locale: "de", ai_role: "archivar" },
      }),
    );
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.role.archivar.label")));
    fireEvent.click(saveButton());
    expect(await screen.findByText(catalogText(de, "settings.atelier.error"))).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    expect(radio(catalogText(de, "settings.atelier.role.archivar.label")).checked).toBe(true);
  });

  it("the busy face holds both buttons while the write runs", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strict = strictReply(reply.patch("/api/settings", 200, settings()), {
      body: { locale: "de", author_typology: "plotter" },
    });
    api.PATCH.mockImplementationOnce(async (path: string, init?: unknown) => {
      const answer = strict(path, init);
      await gate;
      return answer;
    });
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.plotter.label")));
    fireEvent.click(saveButton());
    const busy = (await screen.findByRole("button", {
      name: catalogText(de, "settings.atelier.saving"),
    })) as HTMLButtonElement;
    expect(busy.disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(
      (screen.getByRole("button", { name: catalogText(de, "settings.atelier.discard") }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    release();
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const answer = await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(answer.response.status).toBe(200);
  });

  it("Task 6 delta pins: the atelier pair rides the shared Button at sm (33.04px -> 32px), save gated !dirty, discard on busy", () => {
    renderForm();
    const save = saveButton();
    expect(save.className).toContain("h-8 px-3 text-meta");
    expect(save.className).toContain("bg-primary");
    expect(save.className).toContain("hover:bg-primary/90");
    expect(save.disabled).toBe(true);
    expect(save.querySelector(".animate-spin")).toBeNull();
    const discard = screen.getByRole("button", {
      name: catalogText(de, "settings.atelier.discard"),
    }) as HTMLButtonElement;
    expect(discard.className).toContain("h-8 px-3 text-meta");
    expect(discard.className).toContain("hover:bg-soft hover:text-foreground");
    expect(discard.disabled).toBe(false);
  });

  it("a control tapped while the write runs changes nothing and the saved row stands", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const strict = strictReply(reply.patch("/api/settings", 200, settings()), {
      body: { locale: "de", author_typology: "plotter" },
    });
    api.PATCH.mockImplementationOnce(async (path: string, init?: unknown) => {
      const answer = strict(path, init);
      await gate;
      return answer;
    });
    renderForm();
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.plotter.label")));
    fireEvent.click(saveButton());
    await screen.findByRole("button", { name: catalogText(de, "settings.atelier.saving") });

    // Mid-flight edits are refused, not recorded and then reverted: the
    // captured answer is the truth the save carries, and onSuccess lands it.
    fireEvent.click(radio(catalogText(de, "settings.atelier.typology.pantser.label")));
    fireEvent.change(canonInput(), { target: { value: "5" } });
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);
    expect(radio(catalogText(de, "settings.atelier.typology.pantser.label")).checked).toBe(false);
    expect(canonInput().value).toBe("3");
    const patch = patches()[0];
    expect(patch).toBeDefined();
    expect(patch![1].body).toEqual({ locale: "de", author_typology: "plotter" });

    release();
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const answer = await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(answer.response.status).toBe(200);
    expect(patches().length).toBe(1);
    expect(patches()[0]![1].body).toEqual({ locale: "de", author_typology: "plotter" });
    expect(radio(catalogText(de, "settings.atelier.typology.plotter.label")).checked).toBe(true);
    expect(canonInput().value).toBe("3");
  });
});

describe("Task 9 — shared select and D3 clear doors", () => {
  it("the clear doors carry a 24px hit area", () => {
    renderForm(row({ author_typology: "plotter" }));
    expect(clearButton(catalogText(de, "settings.atelier.typology.label")).className).toContain("min-h-6");
  });

  it("the canon range carries a 24px hit area (D3)", () => {
    renderForm(row({ canon_strictness: 3 }));
    expect(canonInput().className).toContain("min-h-6");
    expect(canonInput().className).not.toContain("h-2");
  });

  it("the dramatic-form select wears the shared face and keeps the custom value", () => {
    renderForm(row({ dramatic_form: "opera-cycle" }));
    const select = formSelect();
    expect(select.className).toContain("h-9");
    expect(select.value).toBe("opera-cycle");
  });
});
