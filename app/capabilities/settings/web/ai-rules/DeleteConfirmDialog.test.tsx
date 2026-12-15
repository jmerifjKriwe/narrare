// @vitest-environment jsdom
/**
 * The destructive write's confirmation (DeleteConfirmDialog, #1014) on its
 * own contract, pinned before the shell retired onto the shared Dialog
 * (Issue #1397 Task 5): the alertdialog is labelled by its heading and
 * described by its body, the safe answer (cancel) owns the opening focus,
 * a press on the scrim is no answer, no close cross stands, the bespoke
 * face classes hold byte for byte (panel, scrim, danger roundel, heading,
 * body, footer doors), Escape answers the cancel, and every close returns
 * the focus to the opener.
 */
import { cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyLocale } from "@shell/lib/locale";

import { catalogText, de } from "@shell/lib/test/catalogs";
import { DeleteConfirmDialog } from "./DeleteConfirmDialog";

const CANCEL = catalogText(de, "settings.ai.cancel");
const CONFIRM = catalogText(de, "settings.ai.deleteConfirm");
const TITLE = catalogText(de, "settings.ai.provider.deleteTitle");
const BODY = catalogText(de, "settings.ai.provider.deleteBody").replace("{name}", "Cloud");

function renderDialog() {
  const onClose = vi.fn();
  const onConfirm = vi.fn();
  render(
    <div>
      <button type="button" id="delete-opener" onClick={() => undefined}>
        opener
      </button>
      <DeleteConfirmDialog
        kind="provider"
        name="Cloud"
        openerId="delete-opener"
        onClose={onClose}
        onConfirm={onConfirm}
      />
    </div>,
  );
  return { onClose, onConfirm };
}

beforeEach(() => {
  localStorage.clear();
  // The bare component reads the locale store directly — no shell page gate
  // adopts a mirror here, so the German catalog is applied outright.
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  applyLocale(null);
  localStorage.clear();
});

describe("the delete confirmation", () => {
  it("is an alertdialog labelled by its heading and described by its body", () => {
    renderDialog();

    const dialog = screen.getByRole("alertdialog", { name: TITLE });
    expect(dialog.getAttribute("aria-modal")).toBe("true");

    const headingId = dialog.getAttribute("aria-labelledby");
    expect(headingId).toBeTruthy();
    const heading = document.getElementById(headingId as string);
    expect(heading?.tagName).toBe("H2");
    expect(heading?.textContent).toBe(TITLE);
    expect(dialog.contains(heading)).toBe(true);

    const bodyId = dialog.getAttribute("aria-describedby");
    expect(bodyId).toBeTruthy();
    const body = document.getElementById(bodyId as string);
    expect(body?.textContent).toBe(BODY);
    expect(dialog.contains(body)).toBe(true);
  });

  it("opens on the safe answer — cancel focused, closing on activate; confirm fires the write's question", () => {
    const { onClose, onConfirm } = renderDialog();
    const dialog = screen.getByRole("alertdialog");

    const cancel = within(dialog).getByRole("button", { name: CANCEL });
    expect(document.activeElement).toBe(cancel);

    fireEvent.click(cancel);
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(within(dialog).getByRole("button", { name: CONFIRM }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("a press outside the question is no answer — the scrim does not dismiss", () => {
    const { onClose } = renderDialog();
    const dialog = screen.getByRole("alertdialog");

    fireEvent.mouseDown(dialog.parentElement as HTMLElement);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog")).toBe(dialog);
  });

  it("no close cross stands beside the two answers", () => {
    renderDialog();
    const dialog = screen.getByRole("alertdialog");

    const buttons = within(dialog).getAllByRole("button");
    expect(buttons.map((button) => button.textContent)).toEqual([CANCEL, CONFIRM]);
  });

  it("Escape answers the cancel", () => {
    const { onClose } = renderDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("keeps the bespoke face byte for byte — scrim, panel, roundel row, column, heading, body, footer doors", () => {
    renderDialog();
    const dialog = screen.getByRole("alertdialog");

    // Scrim (the panel's parent) and panel.
    expect((dialog.parentElement as HTMLElement).className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    expect(dialog.className).toBe(
      "w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-4 shadow-overlay [overscroll-behavior:contain]",
    );

    // The roundel row: badge left of one bare column holding heading over body.
    const heading = within(dialog).getByRole("heading", { name: TITLE });
    expect(heading.className).toBe("text-body font-semibold text-foreground");
    const column = heading.parentElement as HTMLElement;
    expect(column.className).toBe("");
    const body = document.getElementById(dialog.getAttribute("aria-describedby") as string) as HTMLElement;
    expect(body.className).toBe("mt-1 text-meta leading-snug text-muted");
    expect(body.parentElement).toBe(column);

    const row = column.parentElement as HTMLElement;
    expect(row.className).toBe("flex items-start gap-3");
    expect(row.parentElement).toBe(dialog);
    const roundel = row.children[0] as HTMLElement;
    expect(roundel.className).toBe(
      "mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger",
    );
    expect(roundel.querySelector("svg")).toBeTruthy();
    expect(roundel.compareDocumentPosition(column) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // Footer doors, verbatim.
    const cancel = within(dialog).getByRole("button", { name: CANCEL });
    const footer = cancel.parentElement as HTMLElement;
    expect(footer.className).toBe("flex items-center justify-end gap-2 pt-1");
    expect(footer.parentElement).toBe(dialog);
    expect(cancel.className).toBe(
      "rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    const confirm = within(dialog).getByRole("button", { name: CONFIRM });
    expect(confirm.className).toBe(
      "inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
  });

  it("every close returns the focus to the opener's real id", () => {
    const opener = document.createElement("button");
    opener.id = "delete-opener";
    document.body.appendChild(opener);
    const { unmount } = render(
      <DeleteConfirmDialog
        kind="provider"
        name="Cloud"
        openerId="delete-opener"
        onClose={() => undefined}
        onConfirm={() => undefined}
      />,
    );
    opener.focus();

    unmount();

    expect(document.activeElement).toBe(opener);
  });
});
