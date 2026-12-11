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
import { createElement, type ReactNode } from "react";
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
    expect(headings[0].closest("div[lang]")).toBe(prose.closest("div[lang]"));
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

  it("under de the capability group headings are German catalog words, not English identifiers", async () => {
    applyLocale("de");
    renderDialog("help-centre");

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Wissen" })).toBeTruthy();
    expect(within(dialog).getByRole("heading", { name: "Schreiben" })).toBeTruthy();
    expect(within(dialog).queryByText("Knowledge")).toBeNull();
    expect(within(dialog).queryByText("Writing")).toBeNull();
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

    // The panel's own close (the scrim outside it carries the same name).
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("a press on the scrim closes through onClose", async () => {
    const onClose = vi.fn();
    renderDialog("help-centre", onClose);

    const dialog = await screen.findByRole("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    const scrim = screen
      .getAllByRole("button", { name: "Close" })
      .find((button) => button.closest("[role='dialog']") === null);
    expect(scrim).toBeDefined();
    fireEvent.click(scrim as HTMLElement);

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });
});
