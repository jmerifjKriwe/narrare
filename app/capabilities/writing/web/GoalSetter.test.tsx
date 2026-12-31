// @vitest-environment jsdom
/**
 * The inline goal setters (W4 Task 19, D20): the daily ring's and the
 * chapter-target pill's drafted affordances answer with one small dialog
 * on the tree dialogs' established weight — one numeric field, the empty
 * input the honest unset, the dirty rule, focus on the field and back to
 * the opener. The daily goal rides the settings PATCH (the locale always
 * carried), the chapter goal the chapter PUT.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { useLanguageChoice } from "@shell/lib/language";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en } from "@shell/lib/test/catalogs";
import { settings } from "@shell/lib/test/fixtures";

import { GoalSetterDialog } from "./GoalSetter";

const api = apiMock();

function inputValue(el: HTMLElement): string {
  return (el as HTMLInputElement).value;
}

function renderWithOpener(makeUi: (openerId: string, onClose: () => void) => ReactNode) {
  function Harness() {
    const [open, setOpen] = useState(true);
    const close = useCallback(() => setOpen(false), []);
    return (
      <QueryClientProvider client={queryClient}>
        <div>
          <button type="button" id="opener">
            opener
          </button>
          {open && makeUi("opener", close)}
        </div>
      </QueryClientProvider>
    );
  }
  render(<Harness />);
}

beforeEach(() => {
  applyLocale("de");
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de", daily_goal_words: 500 }));
    }
    throw new Error(`unexpected GET: ${path}`);
  });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the daily goal setter", () => {
  it("opens on the stored goal and saves through the settings PATCH", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings({ locale: "de", daily_goal_words: 750 })), {
        body: { locale: "de", daily_goal_words: 750 },
      }),
    );
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    expect(inputValue(field)).toBe("500");
    expect(document.activeElement).toBe(field);
    expect(screen.getByRole("heading", { name: catalogText(de, "writing.workspace.goal.dailyTitle") })).toBeTruthy();
    // The scrim is the dismissal surface, not a control of its own.
    const scrim = screen.getByRole("dialog").parentElement as HTMLElement;
    expect(scrim.className).toContain("bg-scrim");
    expect(scrim.getAttribute("role")).toBe("presentation");

    fireEvent.change(field, { target: { value: "750" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/settings");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ locale: "de", daily_goal_words: 750 });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" })));
  });

  it("the empty input clears the goal — a carried null, never a zero", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings({ locale: "de", daily_goal_words: null })), {
        body: { locale: "de", daily_goal_words: null },
      }),
    );
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ locale: "de", daily_goal_words: null });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("an unset goal opens empty and stays unset on a pristine save", async () => {
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={null} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    expect(inputValue(field)).toBe("");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).not.toHaveBeenCalled();
  });
});

describe("the chapter goal setter", () => {
  it("saves through the chapter PUT — the goal alone, the title untouched", async () => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/writing/chapters/{chapter_id}", 200, {
          id: "c1",
          novel_id: "n1",
          title: "Kapitel 1 — Der erste Schnee",
          position: 0,
          scene_count: 0,
          target_words: 1000,
          word_count: 0,
          created_at: "2026-11-01T10:00:00Z",
          updated_at: "2026-11-10T10:00:00Z",
        }),
        {
          params: { path: { chapter_id: "c1" } },
          body: { target_words: 1000 },
        },
      ),
    );
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog
        kind="chapter"
        initial={null}
        novelId="n1"
        chapterId="c1"
        chapterName="Kapitel 1 — Der erste Schnee"
        openerId={openerId}
        onClose={onClose}
      />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.chapterLabel"));
    expect(screen.getByText("Kapitel 1 — Der erste Schnee")).toBeTruthy();
    fireEvent.change(field, { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.calls[0]![0]).toBe("/api/writing/chapters/{chapter_id}");
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ target_words: 1000 });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });
});

describe("the locale the daily save carries — #933", () => {
  function saveButton(): HTMLButtonElement {
    return screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement;
  }

  it("over an outage the save honestly waits — a dressed-up null never rides", async () => {
    // The chrome's tolerant read answers an outage with dressed-up nulls;
    // the save's read is the strict one, so an outage is no answer and the
    // gate waits — no PATCH may carry {locale: null} over the stored choice.
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") throw new TypeError("settings unreachable");
      throw new Error(`unexpected GET: ${path}`);
    });
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect(api.GET.mock.calls.length).toBeGreaterThan(0));
    await waitFor(() => expect(saveButton().disabled).toBe(true));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel")), {
      target: { value: "750" },
    });
    fireEvent.click(saveButton());
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a stored follow-browser null still rides — the row's own answer, not an outage's", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return reply.get("/api/settings", 200, settings({ daily_goal_words: 500 }));
      }
      throw new Error(`unexpected GET: ${path}`);
    });
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings({ daily_goal_words: 750 })), {
        body: { locale: null, daily_goal_words: 750 },
      }),
    );
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    fireEvent.change(field, { target: { value: "750" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ locale: null, daily_goal_words: 750 });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("the save carries the freshest cached locale, not the rendered answer", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, settings({ locale: "en", daily_goal_words: 750 })), {
        body: { locale: "en", daily_goal_words: 750 },
      }),
    );
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    // A language choice landed between the render and this click: the row's
    // cache answer moved on, the dialog still wears the older one. The save
    // reads the cache at click time and carries the freshest known truth —
    // so the choice set up here must survive this very save.
    const cached = queryClient.getQueryData<{ locale: string | null }>(["settings", "read"]);
    expect(cached?.locale).toBe("de");
    fireEvent.change(field, { target: { value: "750" } });
    queryClient.setQueryData<{ locale: string | null }>(["settings", "read"], {
      ...cached,
      locale: "en",
    });
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ locale: "en", daily_goal_words: 750 });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a language choice made before the save rides it — the seam's optimistic patch", async () => {
    // #939's writing half, through the real seam: the choice moves the
    // row's strict cache at choice time, so the dialog's click-time read
    // carries the pending choice even while the choice's own invalidation
    // refetch is still in flight (held below — it never lands).
    let held = false;
    let storedLocale: string | null = "de";
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        if (held) return new Promise(() => {});
        return reply.get("/api/settings", 200, settings({ locale: storedLocale, daily_goal_words: 500 }));
      }
      throw new Error(`unexpected GET: ${path}`);
    });
    const strictChoice = strictReply(
      reply.patch("/api/settings", 200, settings({ locale: "en", daily_goal_words: 500 })),
      { body: { locale: "en" } },
    );
    const strictSave = strictReply(
      reply.patch("/api/settings", 200, settings({ locale: "en", daily_goal_words: 750 })),
      { body: { locale: "en", daily_goal_words: 750 } },
    );
    api.PATCH.mockImplementation((path: string, init?: { body?: Record<string, unknown> }) => {
      if (path !== "/api/settings") throw new Error(`unexpected PATCH: ${path}`);
      if (init?.body && "daily_goal_words" in init.body) {
        storedLocale = "en";
        return strictSave(path, init);
      }
      storedLocale = (init?.body?.locale as string | null) ?? null;
      return strictChoice(path, init);
    });
    function ChoiceProbe() {
      const { choose } = useLanguageChoice();
      return (
        <button type="button" onClick={() => void choose("en")}>
          choose-en
        </button>
      );
    }
    function Harness() {
      const [open, setOpen] = useState(true);
      const close = useCallback(() => setOpen(false), []);
      return (
        <QueryClientProvider client={queryClient}>
          <div>
            <button type="button" id="opener">
              opener
            </button>
            <ChoiceProbe />
            {open && <GoalSetterDialog kind="daily" initial={500} openerId="opener" onClose={close} />}
          </div>
        </QueryClientProvider>
      );
    }
    render(<Harness />);
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect(saveButton().disabled).toBe(false));

    fireEvent.click(screen.getByRole("button", { name: "choose-en" }));
    // The choice's invalidation refetch must never land: hold every read
    // from here, before the activation's microtask drain can issue it.
    held = true;
    // The choice activates only once its catalog is here, so the dialog
    // speaks English after that settles — the window the save rides.
    const englishSave = await screen.findByRole("button", {
      name: en["writing.workspace.crud.save"],
    });
    fireEvent.change(field, { target: { value: "750" } });
    fireEvent.click(englishSave);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(2);
    expect(api.PATCH.mock.results.every((result) => result.type === "return")).toBe(true);
    expect(
      api.PATCH.mock.results.every(
        (result) => (result.value as { response: Response }).response.status === 200,
      ),
    ).toBe(true);
    const savePatch = api.PATCH.mock.calls.find(([, init]) => "daily_goal_words" in (init?.body ?? {}));
    expect(savePatch?.[1].body).toEqual({ locale: "en", daily_goal_words: 750 });
  });
});

describe("Task 8 pins: the goal setter's face (written pre-swap)", () => {
  it("exact panel/scrim/serif heading, no cross — the two footer doors alone", async () => {
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="chapter" initial={null} novelId="n1" chapterId="c1" chapterName="Kapitel 1" openerId={openerId} onClose={onClose} />
    ));
    const dialog = screen.getByRole("dialog");
    // Task 8 sanctioned delta (§3(e)): the panel and scrim gain
    // overscroll-behavior: contain; every other string is byte-identical.
    expect(dialog.className).toBe(
      "w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]",
    );
    expect((dialog.parentElement as HTMLElement).className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    const heading = screen.getByRole("heading", { name: catalogText(de, "writing.workspace.goal.chapterTitle") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    expect(screen.getByText("Kapitel 1").className).toBe("mt-0.5 truncate text-meta text-muted");
    // No cross: Abbrechen and Speichern are the only doors.
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    expect(within(dialog).getAllByRole("button").map((b) => b.textContent)).toEqual([
      catalogText(de, "writing.workspace.crud.cancel"),
      catalogText(de, "writing.workspace.crud.save"),
    ]);
    // The footer pair already rides the shared Button at sm.
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 border border-border bg-card text-foreground hover:bg-soft h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 bg-primary font-semibold text-primary-foreground hover:bg-primary/90 h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
  });

  it("the busy save swaps to the busy word with aria-busy and the spinner leading", async () => {
    let settle: (answer: ReturnType<typeof reply.patch>) => void = () => {};
    const answer = reply.patch("/api/settings", 200, settings({ locale: "de", daily_goal_words: 600 }));
    const strict = strictReply(answer, { body: { locale: "de", daily_goal_words: 600 } });
    api.PATCH.mockImplementationOnce((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise((resolve) => {
        settle = resolve;
      });
    });
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "600" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    const busy = await screen.findByRole("button", { name: catalogText(de, "writing.workspace.crud.busy") });
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", {
      body: { locale: "de", daily_goal_words: 600 },
    });
    settle(answer);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.PATCH.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
  });
});

describe("the shared discipline", () => {
  it("a goal outside the bounds is refused before the wire", async () => {
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.workspace.goal.invalid"))).toBeTruthy();
    // D8: the invalid field names BOTH its hint and its error — the hint is
    // never dropped on error (the audit's live GoalSetter defect).
    expect(field.getAttribute("aria-invalid")).toBe("true");
    const describedBy = (field.getAttribute("aria-describedby") ?? "").split(" ");
    expect(describedBy).toHaveLength(2);
    expect(describedBy.map((id) => document.getElementById(id)?.textContent)).toEqual([
      catalogText(de, "writing.workspace.goal.hint"),
      catalogText(de, "writing.workspace.goal.invalid"),
    ]);
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("the pristine field names its hint and carries no invalid state (D8)", async () => {
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    expect(field.getAttribute("aria-invalid")).toBeNull();
    const describedBy = (field.getAttribute("aria-describedby") ?? "").split(" ");
    expect(describedBy.map((id) => document.getElementById(id)?.textContent)).toEqual([
      catalogText(de, "writing.workspace.goal.hint"),
    ]);
  });

  it("dirty holds Escape and the scrim; pristine Escape closes", async () => {
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "600" } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeNull();
    // The hold is spoken, not swallowed (#1024).
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
    fireEvent.change(field, { target: { value: "500" } });
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a refused save keeps the answer and offers the retry", async () => {
    let attempt = 0;
    const strictRefused = strictReply(
      reply.patch("/api/settings", 422, {
        detail: [{ loc: ["body", "daily_goal_words"], msg: "refused", type: "value_error" }],
      }),
      { body: { locale: "de", daily_goal_words: 600 } },
    );
    const strictAccepted = strictReply(
      reply.patch("/api/settings", 200, settings({ locale: "de", daily_goal_words: 600 })),
      { body: { locale: "de", daily_goal_words: 600 } },
    );
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      attempt += 1;
      return attempt === 1 ? strictRefused(path, init) : strictAccepted(path, init);
    });
    renderWithOpener((openerId, onClose) => (
      <GoalSetterDialog kind="daily" initial={500} openerId={openerId} onClose={onClose} />
    ));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "600" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(inputValue(field)).toBe("600");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(2);
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    expect((api.PATCH.mock.results[1]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PATCH).toHaveBeenNthCalledWith(1, "/api/settings", {
      body: { locale: "de", daily_goal_words: 600 },
    });
    expect(api.PATCH).toHaveBeenNthCalledWith(2, "/api/settings", {
      body: { locale: "de", daily_goal_words: 600 },
    });
  });
});
