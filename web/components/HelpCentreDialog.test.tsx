// @vitest-environment jsdom
/**
 * The help centre dialog over the generated registry: the topic list for the
 * surface it is handed (grouped by capability), the body loaded lazily on
 * selection and rendered as Markdown, and the honest fallback hint on a
 * topic that has no translation in the active language. The registry is
 * mocked at its module boundary with a fixture that filters by surface, so
 * a topic bound to another surface must never appear; catalogs are real.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createElement, useRef, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const FIXTURES = vi.hoisted(() => {
  let flakyAttempts = 0;
  return [
    {
      id: "writing.workspace",
      capability: "writing",
      topic: "workspace",
      title: "The Writing Workspace",
      surfaces: ["help-centre", "writing-workspace"],
      locale: "en",
      fallback: false,
      load: () =>
        Promise.resolve(
          "# Workspace\n\nWorkspace body text.\n\n#### Deep four\n\n##### Deep five\n\n###### Deep six",
        ),
    },
    {
      id: "knowledge.lore-graph",
      capability: "knowledge",
      topic: "lore-graph",
      title: "Lore Graph",
      surfaces: ["help-centre", "knowledge-graph"],
      locale: "en",
      fallback: true,
      load: () => Promise.resolve("# Lore Graph\n\nLore graph body text."),
    },
    {
      id: "writing.broken",
      capability: "writing",
      topic: "broken",
      title: "Broken Topic",
      surfaces: ["help-centre"],
      locale: "en",
      fallback: false,
      load: () => Promise.reject(new Error("the chunk is gone")),
    },
    {
      id: "writing.flaky",
      capability: "writing",
      topic: "flaky",
      title: "Flaky Topic",
      surfaces: ["help-centre"],
      locale: "en",
      fallback: false,
      load: () => {
        flakyAttempts += 1;
        return flakyAttempts === 1
          ? Promise.reject(new Error("the chunk is gone"))
          : Promise.resolve("# Flaky Topic\n\nRecovered body text.");
      },
    },
    {
      id: "writing.zen-mode",
      capability: "writing",
      topic: "zen-mode",
      title: "Zen Mode",
      surfaces: ["writing-zen"],
      locale: "en",
      fallback: false,
      load: () => Promise.resolve("Zen body text."),
    },
  ];
});

vi.mock("../lib/generated/help", () => ({
  helpGroups: [],
  helpFor: vi.fn((surface: string, locale?: string) =>
    FIXTURES.filter((topic) => topic.surfaces.includes(surface)).map((topic) => ({
      ...topic,
      fallback: (locale ?? "en") !== "en" ? true : topic.fallback,
    })),
  ),
}));

import { helpFor } from "../lib/generated/help";
import { applyLocale } from "../lib/locale";
import { ShellOverlayProvider } from "../lib/shellOverlays";
import { FOCUS } from "../ui/card";
import { HelpCentreDialog } from "./HelpCentreDialog";

const FALLBACK_HINT = "Shown in English — this topic has no translation in your language yet.";

function renderDialog(surface = "help-centre", onClose = vi.fn(), open = true) {
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(
      ShellOverlayProvider,
      null,
      createElement("main", { id: "main", tabIndex: -1 }),
      children,
    );
  const view = render(
    createElement(HelpCentreDialog, { surface, open, onClose }),
    { wrapper },
  );
  return { onClose, ...view };
}

beforeEach(() => {
  applyLocale("en");
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  applyLocale(null);
});

// The opener harness: a real opener button handed over by ref (no id — the
// TopBar help door's shape), closable by Escape through local state.
function OpenerHarness() {
  const [open, setOpen] = useState(true);
  const [showOpener, setShowOpener] = useState(true);
  const openerRef = useRef<HTMLButtonElement | null>(null);
  return createElement(
    "div",
    null,
    showOpener
      ? createElement("button", { type: "button", ref: openerRef }, "Harness opener")
      : null,
    createElement(
      "button",
      { type: "button", "data-testid": "drop-opener", onClick: () => setShowOpener(false) },
      "Drop opener",
    ),
    createElement(HelpCentreDialog, {
      surface: "help-centre",
      open,
      onClose: () => setOpen(false),
      returnFocusTo: openerRef,
    }),
  );
}

// The ref-less opener harness: no opener ref is handed over, so the capture
// path — not the Dialog landing — decides where the focus returns.
function RefLessHarness() {
  const [open, setOpen] = useState(false);
  return createElement(
    "div",
    null,
    createElement("button", { type: "button", onClick: () => setOpen(true) }, "Ref-less opener"),
    createElement(HelpCentreDialog, {
      surface: "help-centre",
      open,
      onClose: () => setOpen(false),
    }),
  );
}

describe("HelpCentreDialog — the topic list", () => {
  it("lists the surface's topics grouped by capability, and no topic from another surface", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Help Centre" })).toBeTruthy();
    // Both help-centre topics render as list buttons, under their capability
    // group headings.
    expect(within(dialog).getByRole("button", { name: "The Writing Workspace" })).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "Lore Graph" })).toBeTruthy();
    expect(within(dialog).getByText("Writing")).toBeTruthy();
    expect(within(dialog).getByText("Knowledge")).toBeTruthy();
    // Zen Mode is bound to writing-zen only: it never joins this surface.
    expect(within(dialog).queryByRole("button", { name: "Zen Mode" })).toBeNull();
  });

  it("loads the first displayed topic's body on open — the Knowledge group's topic, hint included", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    // Groups display alphabetically (Knowledge before Writing), so the
    // default selection is the Lore Graph — the fallback topic.
    expect(await within(dialog).findByText("Lore graph body text.")).toBeTruthy();
    expect(within(dialog).getByText(FALLBACK_HINT)).toBeTruthy();
  });

  it("the fallback hint stands only on the fallback topic", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Lore graph body text.")).toBeTruthy();
    expect(within(dialog).getByText(FALLBACK_HINT)).toBeTruthy();

    fireEvent.click(within(dialog).getByRole("button", { name: "The Writing Workspace" }));

    expect(await within(dialog).findByText("Workspace body text.")).toBeTruthy();
    expect(within(dialog).queryByText(FALLBACK_HINT)).toBeNull();

    fireEvent.click(within(dialog).getByRole("button", { name: "Lore Graph" }));

    expect(await within(dialog).findByText("Lore graph body text.")).toBeTruthy();
    expect(within(dialog).getByText(FALLBACK_HINT)).toBeTruthy();
  });

  it("a topic whose load rejects says so in an alert, not a blank pane", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Broken Topic" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toBe("The topic could not be loaded.");
  });

  it("re-activating a topic whose load failed retries the load", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Flaky Topic" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toBe("The topic could not be loaded.");

    fireEvent.click(within(dialog).getByRole("button", { name: "Flaky Topic" }));

    expect(await within(dialog).findByText("Recovered body text.")).toBeTruthy();
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });

  it("a body whose first heading repeats the topic title stands the pane heading down", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    // The default topic's body opens with "# Lore Graph", rendered one rank
    // deeper as the body's own h3: the pane's title heading stands down
    // rather than printing the title twice.
    const prose = await within(dialog).findByText("Lore graph body text.");
    const headings = within(dialog).getAllByRole("heading", { name: "Lore Graph" });
    expect(headings).toHaveLength(1);
    // The one title heading is the body's, inside the markdown container —
    // not the pane's own h3 above it.
    expect(headings[0]!.closest("div[lang]")).toBe(prose.closest("div[lang]"));
  });

  it("deep body headings clamp at h6", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "The Writing Workspace" }));

    expect(await within(dialog).findByText("Workspace body text.")).toBeTruthy();
    for (const name of ["Deep four", "Deep five", "Deep six"]) {
      expect(within(dialog).getByRole("heading", { name }).tagName).toBe("H6");
    }
  });

  it("under a non-English locale the registry is asked in that locale and the fallback hint speaks it", async () => {
    applyLocale("de");
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    expect(vi.mocked(helpFor).mock.calls).toContainEqual(["help-centre", "de"]);

    fireEvent.click(within(dialog).getByRole("button", { name: "The Writing Workspace" }));

    // The English body passes through (the mock's fallback), the German
    // hint above it says whose language it is not.
    expect(await within(dialog).findByText("Workspace body text.")).toBeTruthy();
    expect(
      within(dialog).getByText(
        "Wird auf Englisch gezeigt — für dieses Thema gibt es noch keine Übersetzung in deiner Sprache.",
      ),
    ).toBeTruthy();
  });

  it("in the de fallback case the topic title, heading and prose carry lang=en while the chrome keeps the interface language", async () => {
    applyLocale("de");
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "The Writing Workspace" }));

    expect(await within(dialog).findByText("Workspace body text.")).toBeTruthy();

    // The mock registry answers English topics under de: the resolved
    // topic locale is en, so the topic button, the pane heading and the
    // markdown container announce English to a screen reader even though
    // documentElement.lang is the active catalog (de).
    expect(within(dialog).getByRole("button", { name: "The Writing Workspace" }).getAttribute("lang")).toBe("en");
    const heading = within(dialog).getByRole("heading", { name: "The Writing Workspace" });
    expect(heading.getAttribute("lang")).toBe("en");
    const prose = within(dialog).getByText("Workspace body text.").closest("[lang]");
    expect(prose?.getAttribute("lang")).toBe("en");

    // The chrome stays in the interface language: no lang override on the
    // dialog title, the close button or the fallback hint.
    expect(within(dialog).getByRole("heading", { name: "Hilfe-Zentrum" }).getAttribute("lang")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Schließen" }).getAttribute("lang")).toBeNull();
    const hint = within(dialog).getByText(
      "Wird auf Englisch gezeigt — für dieses Thema gibt es noch keine Übersetzung in deiner Sprache.",
    );
    expect(hint.getAttribute("lang")).toBeNull();
    // The nearest lang ancestor is the document's own interface language.
    expect(hint.closest("[lang]")).toBe(document.documentElement);
  });

  it("a surface without topics says so instead of showing an empty list", async () => {
    renderDialog("no-such-surface");

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText("No help topics are available for this screen yet."),
    ).toBeTruthy();
    expect(within(dialog).queryAllByRole("button", { name: /body|Graph|Workspace/ })).toHaveLength(0);
  });
});

describe("HelpCentreDialog — the modal discipline", () => {
  it("renders nothing while closed", () => {
    renderDialog("help-centre", vi.fn(), false);

    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("Escape closes through onClose, and so does the close button", async () => {
    const onClose = vi.fn();
    renderDialog("help-centre", onClose);

    const dialog = await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    // The panel's own close cross (the scrim carries no button).
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("a press on the scrim closes through onClose, and the scrim is no tab stop", async () => {
    const onClose = vi.fn();
    renderDialog("help-centre", onClose);

    const dialog = await screen.findByRole("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    // The Dialog scrim is a presentation surface, not a focusable close
    // button (spec §4 recorded delta): the panel's cross is the only
    // Close control, and a press on the scrim itself closes.
    const scrim = screen.getByTestId("dialog-scrim");
    expect(scrim.tagName).toBe("DIV");
    expect(scrim.getAttribute("tabindex")).toBeNull();
    expect(within(dialog).getAllByRole("button", { name: "Close" })).toHaveLength(1);
    fireEvent.mouseDown(scrim);

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });
});

describe("HelpCentreDialog — the migration pins (Issue #1397 Task 10)", () => {
  const PANEL_CLASS =
    "relative flex max-h-[85vh] w-full max-w-4xl flex-col rounded-[var(--radius-control)] border border-border bg-surface-container-lowest shadow-overlay [overscroll-behavior:contain]";
  const CROSS_CLASS = `shrink-0 rounded-[var(--radius-sm)] p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`;

  it("focus lands on the close cross when the dialog opens", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    const cross = within(dialog).getByRole("button", { name: "Close" });
    await waitFor(() => expect(document.activeElement).toBe(cross));
  });

  it("pins the exact panel, heading, cross and scrim strings", async () => {
    renderDialog("help-centre");

    const dialog = screen.getByTestId("help-centre-dialog");
    expect(dialog.className).toBe(PANEL_CLASS);
    const heading = within(dialog).getByRole("heading", { name: "Help Centre" });
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    expect(heading.className).toBe("flex items-center gap-2 text-title font-semibold text-foreground");
    expect(heading.parentElement?.className).toBe(
      "flex items-start justify-between gap-4 border-b border-rule px-6 py-4",
    );

    const cross = within(dialog).getByRole("button", { name: "Close" });
    expect(cross.className).toBe(CROSS_CLASS);
    expect(cross.querySelector("svg")?.getAttribute("width")).toBe("16");

    // The Dialog's scrim: the token scrim at the one blur plus the
    // overscroll gain, and no tab stop — the only Close button standing
    // is the panel's cross (spec §4 recorded delta).
    const scrim = screen.getByTestId("dialog-scrim");
    expect(scrim.tagName).toBe("DIV");
    expect(scrim.getAttribute("tabindex")).toBeNull();
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    expect(screen.getAllByRole("button", { name: "Close" })).toHaveLength(1);
  });

  it("pins the inner scrollers and their exact strings", async () => {
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    const nav = within(dialog).getByRole("navigation", { name: "Help Centre" });
    expect(nav.className).toBe(
      "max-h-56 shrink-0 overflow-y-auto border-b border-rule px-4 py-4 md:max-h-none md:w-72 md:border-b-0 md:border-r",
    );
    const scroller = dialog.querySelector("[tabindex='0']");
    expect(scroller?.className).toBe(`min-h-0 flex-1 overflow-y-auto px-6 py-4 ${FOCUS}`);
    expect(scroller?.parentElement?.className).toBe("flex min-h-0 flex-1 flex-col md:flex-row");
    // The caller-owned row rides inside the pinned children region: the
    // region is the nearest scroll host, the row its flex child.
    expect(scroller?.parentElement?.parentElement?.className).toBe("flex min-h-0 flex-1 flex-col");
  });

  function renderHarness() {
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(
        ShellOverlayProvider,
        null,
        createElement("main", { id: "main", tabIndex: -1 }),
        children,
      );
    return render(createElement(OpenerHarness), { wrapper });
  }

  it("Escape closes and returns focus to the opener", async () => {
    renderHarness();

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const opener = screen.getByRole("button", { name: "Harness opener" });
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });

  it("Escape returns focus to the ref-less opener, not #main (capture precedes the Dialog landing)", async () => {
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(
        ShellOverlayProvider,
        null,
        createElement("main", { id: "main", tabIndex: -1 }),
        children,
      );
    render(createElement(RefLessHarness), { wrapper });
    const opener = screen.getByRole("button", { name: "Ref-less opener" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Close" })));
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(opener);
    expect(document.activeElement).not.toBe(document.getElementById("main"));
  });

  it("focus falls to #main when the opener is gone at close", async () => {
    renderHarness();

    await screen.findByRole("dialog");
    fireEvent.click(screen.getByTestId("drop-opener"));
    expect(screen.queryByRole("button", { name: "Harness opener" })).toBeNull();

    fireEvent.keyDown(document, { key: "Escape" });

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() =>
      expect(document.activeElement).toBe(document.getElementById("main")),
    );
  });
});
