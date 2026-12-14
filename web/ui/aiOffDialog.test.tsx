// @vitest-environment jsdom
/**
 * The shared „without AI" confirmation, on its own contract (spec §5.6, board
 * 8): the warning text rides the SHARED catalogs — one text for the wizard's
 * link and the later AI-rules switch —, the way back is named, ONE
 * acknowledging checkbox gates „Weiter", the safe answer is focused on open,
 * and every close returns the focus to the opener (the stub below carries a
 * real `id`, the way both callers must wire it).
 */
import { cleanup, configure, fireEvent, render, screen } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyLocale } from "@shell/lib/locale";

import { catalogText, de } from "@shell/lib/test/catalogs";
import { AiOffDialog } from "./aiOffDialog";

function renderDialog() {
  const onClose = vi.fn();
  const onContinue = vi.fn();
  render(
    <div>
      <button type="button" id="ai-off-opener" onClick={() => undefined}>
        opener
      </button>
      <AiOffDialog openerId="ai-off-opener" onClose={onClose} onContinue={onContinue} />
    </div>,
  );
  return { onClose, onContinue };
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

describe("the without-AI confirmation", () => {
  it("speaks the shared catalogs' text — the warning, the way back, the gate", () => {
    renderDialog();

    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.title"))).toBeTruthy();
    // The spec §5.6 sentence, one text for both surfaces.
    expect(screen.getByText(catalogText(de, "app.aiOff.warning"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.wayBack"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.acknowledge"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "app.aiOff.continueHint"))).toBeTruthy();
  });

  it("one checkbox gates Weiter — the unchecked dialog cannot continue", () => {
    const { onContinue } = renderDialog();

    const weiter = screen.getByTestId("ai-off-continue") as HTMLButtonElement;
    expect(weiter.hasAttribute("disabled")).toBe(true);

    fireEvent.click(screen.getByTestId("ai-off-acknowledge"));
    expect(weiter.hasAttribute("disabled")).toBe(false);
    fireEvent.click(weiter);
    expect(onContinue).toHaveBeenCalledTimes(1);
  });

  it("Zurück is the safe answer — focused on open, closing on activate", () => {
    const { onClose } = renderDialog();

    const back = screen.getByRole("button", { name: catalogText(de, "app.aiOff.back") });
    expect(document.activeElement).toBe(back);

    fireEvent.click(back);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("every close returns the focus to the opener's real id", () => {
    const opener = document.createElement("button");
    opener.id = "ai-off-opener";
    document.body.appendChild(opener);
    const { unmount } = render(
      <AiOffDialog
        openerId="ai-off-opener"
        onClose={() => undefined}
        onContinue={() => undefined}
      />,
    );
    opener.focus();

    unmount();

    expect(document.activeElement).toBe(opener);
  });

  it("the scrim press is no answer — the question stays (Task 9 Dialog migration)", () => {
    const { onClose } = renderDialog();
    fireEvent.mouseDown(screen.getByTestId("dialog-scrim"));
    expect(onClose).not.toHaveBeenCalled();
  });

  it("no close cross stands beside the safe answer", () => {
    renderDialog();
    expect(screen.getAllByRole("button", { name: catalogText(de, "app.aiOff.back") })).toHaveLength(1);
  });
});
