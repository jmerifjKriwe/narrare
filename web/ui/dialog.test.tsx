// @vitest-environment jsdom
/**
 * The shared Dialog (Task 4, D6/W6): one scrim standard, the modal trap,
 * Escape through the caller's rule, focus landing inside and returning to
 * the opener — the AiOffDialog/knowledge-Modal contract, generalised.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef, useRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Dialog } from "./dialog";

afterEach(cleanup);

function Harness({ onCloseSpy }: { onCloseSpy?: () => void }) {
  const [open, setOpen] = useState(false);
  const firstRef = useRef<HTMLButtonElement | null>(null);
  return (
    <>
      <button type="button" id="opener" onClick={() => setOpen(true)}>
        öffnen
      </button>
      {open && (
        <Dialog
          title="Frage"
          description="Eine Beschreibung."
          closeLabel="Schließen"
          openerId="opener"
          initialFocusRef={firstRef}
          onClose={() => {
            onCloseSpy?.();
            setOpen(false);
          }}
        >
          <button type="button" ref={firstRef}>
            innen
          </button>
        </Dialog>
      )}
    </>
  );
}

describe("Dialog", () => {
  it("labels itself by its heading and describes itself by its body", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "öffnen" }));
    const dialog = screen.getByRole("dialog", { name: "Frage" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.textContent).toContain("Eine Beschreibung.");
    expect(dialog.className).toContain("[overscroll-behavior:contain]");
  });

  it("lands focus inside and returns it to the opener on close", () => {
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "öffnen" });
    opener.focus();
    fireEvent.click(opener);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "innen" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("Escape answers through onClose; the refusal speaks instead of closing", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose} refusal="Ungespeicherte Änderungen.">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByTestId("modal-hold").textContent).toBe("Ungespeicherte Änderungen.");
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("a scrim press dismisses only on the scrim itself", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const scrim = screen.getByTestId("dialog-scrim");
    fireEvent.mouseDown(scrim, { target: scrim });
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.mouseDown(screen.getByRole("dialog"), { target: screen.getByRole("dialog") });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("scrimDismiss=false keeps a press outside from answering", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose} scrimDismiss={false}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    fireEvent.mouseDown(screen.getByTestId("dialog-scrim"), { target: screen.getByTestId("dialog-scrim") });
    expect(onClose).not.toHaveBeenCalled();
  });

  it("a dismissing scrim press prevents the pointer default before closing (#1426)", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const press = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
    fireEvent(screen.getByTestId("dialog-scrim"), press);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(press.defaultPrevented).toBe(true);
  });

  it("a mousedown inside the panel is not default-prevented and does not dismiss", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const press = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
    fireEvent(screen.getByRole("button", { name: "drinnen" }), press);
    expect(onClose).not.toHaveBeenCalled();
    expect(press.defaultPrevented).toBe(false);
  });

  it("a scrim press that does not dismiss is not default-prevented", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose} scrimDismiss={false}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const press = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
    fireEvent(screen.getByTestId("dialog-scrim"), press);
    expect(onClose).not.toHaveBeenCalled();
    expect(press.defaultPrevented).toBe(false);
  });

  it("the close button carries the caller's label and closes", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Dialog schließen" onClose={onClose}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Dialog schließen" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("fallback focus lands on the first content control, never the close cross", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()}>
        <button type="button">erster Inhalt</button>
        <button type="button">zweiter Inhalt</button>
      </Dialog>,
    );
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "erster Inhalt" }));
    expect(document.activeElement).not.toBe(screen.getByRole("button", { name: "Schließen" }));
  });

  it("Tab wraps inside the panel at both ends (the modal trap, through Dialog)", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()}>
        <button type="button">erster Inhalt</button>
        <button type="button">zweiter Inhalt</button>
      </Dialog>,
    );
    const close = screen.getByRole("button", { name: "Schließen" });
    const last = screen.getByRole("button", { name: "zweiter Inhalt" });
    last.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    close.focus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it("a retired opener returns focus to the survivor, not the body", () => {
    function SurvivorHarness() {
      const [open, setOpen] = useState(false);
      const retiredRef = useRef(true);
      return (
        <>
          <button type="button" id="gone" onClick={() => setOpen(true)}>weg</button>
          <button type="button" id="survivor">bleibt</button>
          {open && (
            <Dialog
              title="T"
              closeLabel="Schließen"
              onClose={() => setOpen(false)}
              openerId="gone"
              survivorFocusId="survivor"
              retiredRef={retiredRef}
            >
              <button type="button">drinnen</button>
            </Dialog>
          )}
        </>
      );
    }
    render(<SurvivorHarness />);
    fireEvent.click(screen.getByRole("button", { name: "weg" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(document.getElementById("survivor"));
  });

  it("enabled=false suspends the trap: Escape does not answer", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose} enabled={false}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
  });

  it("scrim and panel testids are the caller's to name", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} scrimTestId="modal-scrim-x" panelTestId="panel-x">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByTestId("modal-scrim-x")).toBeTruthy();
    expect(screen.getByTestId("panel-x")).toBe(screen.getByRole("dialog"));
  });

  it("panelClassName replaces the whole panel string, width included", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} panelClassName="custom-panel max-w-sm" className="legacy-append">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const panel = screen.getByRole("dialog");
    expect(panel.className).toBe("custom-panel max-w-sm");
    expect(panel.className).not.toContain("max-w-lg");
    expect(panel.className).not.toContain("space-y-4");
    expect(panel.className).not.toContain("legacy-append");
  });

  it("scrimClassName replaces the scrim string", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} scrimClassName="custom-scrim">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByTestId("dialog-scrim").className).toBe("custom-scrim");
  });

  it("headingClassName replaces the heading string and the default cross gains disabled variants", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} headingClassName="custom-heading">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByRole("heading", { name: "T" }).className).toBe("custom-heading");
    const close = screen.getByRole("button", { name: "Schließen" });
    expect(close.className).toContain("disabled:cursor-not-allowed");
    expect(close.className).toContain("disabled:opacity-50");
    expect(close.querySelector("svg")).not.toBeNull();
  });

  it("crossClassName replaces the cross string", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} crossClassName="custom-cross">
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByRole("button", { name: "Schließen" }).className).toBe("custom-cross");
  });

  it("headerClassName and footerClassName replace their wrapper strings", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        headerClassName="custom-header"
        footerClassName="custom-footer"
        footer={<button type="button">speichern</button>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByRole("heading", { name: "T" }).parentElement?.className).toBe("custom-header");
    expect(screen.getByRole("button", { name: "speichern" }).parentElement?.className).toBe("custom-footer");
  });

  it("closeContent renders instead of the cross glyph", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        closeContent={<span data-testid="close-glyph">eigenes Zeichen</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const close = screen.getByRole("button", { name: "Schließen" });
    expect(screen.getByTestId("close-glyph")).toBeTruthy();
    expect(close.contains(screen.getByTestId("close-glyph"))).toBe(true);
    expect(close.querySelector("svg")).toBeNull();
  });

  it("closeDisabled disables the cross and suppresses its click", () => {
    const onClose = vi.fn();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={onClose} closeDisabled>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const close = screen.getByRole("button", { name: "Schließen" }) as HTMLButtonElement;
    expect(close.disabled).toBe(true);
    fireEvent.click(close);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("badge above renders the caller's node bare, before the heading", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badge={<span className="badge-face" data-testid="badge">Kennzeichen</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const badge = screen.getByTestId("badge");
    expect(badge.className).toBe("badge-face");
    expect(badge.parentElement).toBe(screen.getByRole("dialog"));
    const heading = screen.getByRole("heading", { name: "T" });
    expect(badge.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("badge beside groups heading and badge together in the row, cross outside the group", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badgePlacement="beside"
        badge={<span className="badge-face" data-testid="badge">Kennzeichen</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const badge = screen.getByTestId("badge");
    const heading = screen.getByRole("heading", { name: "T" });
    expect(badge.className).toBe("badge-face");
    const group = heading.parentElement;
    expect(badge.parentElement).toBe(group);
    expect(group?.className).toBe("flex min-w-0 items-center gap-2");
    expect(heading.compareDocumentPosition(badge) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const row = group?.parentElement;
    expect(row?.className).toContain("justify-between");
    const close = screen.getByRole("button", { name: "Schließen" });
    expect(close.parentElement).toBe(row);
    expect(close.parentElement).not.toBe(group);
  });

  it("headingGroupClassName replaces the beside group string wholesale", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badgePlacement="beside"
        headingGroupClassName="custom-group"
        badge={<span className="badge-face" data-testid="badge">Kennzeichen</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const heading = screen.getByRole("heading", { name: "T" });
    expect(heading.parentElement?.className).toBe("custom-group");
    expect(screen.getByTestId("badge").parentElement).toBe(heading.parentElement);
  });

  it("a beside badge keeps the heading row when there is no cross", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        showCloseButton={false}
        badgePlacement="beside"
        badge={<span className="badge-face" data-testid="badge">Kennzeichen</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const heading = screen.getByRole("heading", { name: "T" });
    expect(heading.parentElement).not.toBe(screen.getByRole("dialog"));
    expect(screen.getByTestId("badge").parentElement).toBe(heading.parentElement);
    expect(heading.parentElement?.className).toBe("flex min-w-0 items-center gap-2");
    expect(heading.parentElement?.parentElement).not.toBe(screen.getByRole("dialog"));
    expect(screen.queryByRole("button", { name: "Schließen" })).toBeNull();
  });

  it("no cross and no beside badge: the heading is a bare block in the panel", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} showCloseButton={false}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const heading = screen.getByRole("heading", { name: "T" });
    expect(heading.parentElement).toBe(screen.getByRole("dialog"));
    expect(screen.queryByRole("button", { name: "Schließen" })).toBeNull();
  });

  it("headingId and descriptionId overrides drive aria-labelledby and aria-describedby", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        headingId="my-heading"
        descriptionId="my-desc"
        closeLabel="Schließen"
        onClose={vi.fn()}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const panel = screen.getByRole("dialog");
    expect(panel.getAttribute("aria-labelledby")).toBe("my-heading");
    expect(panel.getAttribute("aria-describedby")).toBe("my-desc");
    expect(screen.getByRole("heading", { name: "Titel" }).id).toBe("my-heading");
    expect(screen.getByText("Beschreibungstext").id).toBe("my-desc");
  });

  it("the heading slot replaces the h2 node and title becomes optional", () => {
    render(
      <Dialog
        heading={<h3 id="slot-heading">Eigener Titel</h3>}
        headingId="slot-heading"
        closeLabel="Schließen"
        onClose={vi.fn()}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.queryByRole("heading", { level: 2 })).toBeNull();
    expect(screen.getByRole("heading", { level: 3, name: "Eigener Titel" })).toBeTruthy();
    expect(screen.getByRole("dialog").getAttribute("aria-labelledby")).toBe("slot-heading");
    expect(screen.getByRole("dialog", { name: "Eigener Titel" })).toBeTruthy();
  });

  it("an explicit descriptionId is honoured without a description node (the caller's body assertion)", () => {
    render(
      <Dialog title="T" descriptionId="caller-body" closeLabel="Schließen" onClose={vi.fn()}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByRole("dialog").getAttribute("aria-describedby")).toBe("caller-body");
  });

  it("no description and no descriptionId leaves aria-describedby unset", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(screen.getByRole("dialog").getAttribute("aria-describedby")).toBeNull();
  });

  it("badge leading puts the badge left of one column holding heading over description, cross after the column", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        headingId="lead-heading"
        descriptionId="lead-desc"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badgePlacement="leading"
        badge={<span className="badge-face" data-testid="badge">!</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const badge = screen.getByTestId("badge");
    expect(badge.className).toBe("badge-face");
    const heading = screen.getByRole("heading", { name: "Titel" });
    const descriptionEl = screen.getByText("Beschreibungstext");
    const column = heading.parentElement;
    expect(descriptionEl.parentElement).toBe(column);
    expect(column?.className).toBe("flex min-w-0 flex-1 flex-col gap-1");
    expect(badge.compareDocumentPosition(column!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const close = screen.getByRole("button", { name: "Schließen" });
    expect(column!.compareDocumentPosition(close) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(close.parentElement).toBe(column?.parentElement);
    const panel = screen.getByRole("dialog", { name: "Titel" });
    expect(panel.getAttribute("aria-labelledby")).toBe("lead-heading");
    expect(panel.getAttribute("aria-describedby")).toBe("lead-desc");
    expect(descriptionEl.id).toBe("lead-desc");
  });

  it("badge leading in pinned layout keeps the description in the heading column, not the scroller", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        closeLabel="Schließen"
        onClose={vi.fn()}
        layout="pinned"
        badgePlacement="leading"
        badge={<span className="badge-face" data-testid="badge">!</span>}
      >
        <button type="button">innen</button>
      </Dialog>,
    );
    const heading = screen.getByRole("heading", { name: "Titel" });
    const descriptionEl = screen.getByText("Beschreibungstext");
    expect(descriptionEl.parentElement).toBe(heading.parentElement);
    const scroller = screen.getByRole("button", { name: "innen" }).parentElement;
    expect(scroller?.contains(descriptionEl)).toBe(false);
    expect(screen.getByRole("dialog").getAttribute("aria-describedby")).toBe(descriptionEl.id);
  });

  it("leadingColumnClassName accepts an empty string, rendering an empty class on the column", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badgePlacement="leading"
        leadingColumnClassName=""
        badge={<span className="badge-face" data-testid="badge">!</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const column = screen.getByRole("heading", { name: "Titel" }).parentElement;
    expect(column?.className).toBe("");
    expect(column?.getAttribute("class")).toBe("");
    expect(screen.getByText("Beschreibungstext").parentElement).toBe(column);
  });

  it("leadingColumnClassName replaces the leading column string wholesale", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        closeLabel="Schließen"
        onClose={vi.fn()}
        badgePlacement="leading"
        leadingColumnClassName="custom-column"
        badge={<span className="badge-face" data-testid="badge">!</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const column = screen.getByRole("heading", { name: "Titel" }).parentElement;
    expect(column?.className).toBe("custom-column");
  });

  it("leading without a cross still renders the badge-plus-column row, no cross present", () => {
    render(
      <Dialog
        title="Titel"
        description="Beschreibungstext"
        headingId="lead-heading"
        descriptionId="lead-desc"
        closeLabel="Schließen"
        onClose={vi.fn()}
        showCloseButton={false}
        badgePlacement="leading"
        badge={<span className="badge-face" data-testid="badge">!</span>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const badge = screen.getByTestId("badge");
    expect(badge.className).toBe("badge-face");
    const heading = screen.getByRole("heading", { name: "Titel" });
    const descriptionEl = screen.getByText("Beschreibungstext");
    const column = heading.parentElement;
    expect(descriptionEl.parentElement).toBe(column);
    expect(column?.parentElement).not.toBe(screen.getByRole("dialog"));
    expect(badge.parentElement).toBe(column?.parentElement);
    expect(screen.queryByRole("button", { name: "Schließen" })).toBeNull();
    const panel = screen.getByRole("dialog", { name: "Titel" });
    expect(panel.getAttribute("aria-labelledby")).toBe("lead-heading");
    expect(panel.getAttribute("aria-describedby")).toBe("lead-desc");
    expect(descriptionEl.id).toBe("lead-desc");
  });

  it("topSlot renders bare inside the panel before the heading", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        topSlot={<div className="top-strip" data-testid="top-slot">Streifen</div>}
      >
        <button type="button">drinnen</button>
      </Dialog>,
    );
    const slot = screen.getByTestId("top-slot");
    expect(slot.className).toBe("top-strip");
    expect(slot.parentElement).toBe(screen.getByRole("dialog"));
    const heading = screen.getByRole("heading", { name: "T" });
    expect(slot.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("suspended stands the trap down, inerts the panel, hides the scrim, and re-lands on unsuspend without a return", () => {
    const onClose = vi.fn();
    function SuspendHarness({ suspended }: { suspended: boolean }) {
      const firstRef = useRef<HTMLButtonElement | null>(null);
      return (
        <>
          <button type="button" id="elsewhere">anderswo</button>
          <Dialog
            title="T"
            closeLabel="Schließen"
            onClose={onClose}
            suspended={suspended}
            panelTestId="suspended-panel"
            initialFocusRef={firstRef}
          >
            <button type="button" ref={firstRef}>innen</button>
            <button type="button">zwei</button>
          </Dialog>
        </>
      );
    }
    const { rerender } = render(<SuspendHarness suspended={false} />);
    const inside = screen.getByRole("button", { name: "innen" });
    expect(document.activeElement).toBe(inside);
    const elsewhere = screen.getByRole("button", { name: "anderswo" });
    elsewhere.focus();
    rerender(<SuspendHarness suspended />);
    // While suspended the scrim is aria-hidden, so the panel leaves the
    // accessibility tree and is addressed by its testid instead of a role.
    const panel = screen.getByTestId("suspended-panel");
    expect(panel.hasAttribute("inert")).toBe(true);
    const scrim = screen.getByTestId("dialog-scrim");
    expect(scrim.getAttribute("aria-hidden")).toBe("true");
    expect(scrim.className).toContain("pointer-events-none");
    expect(document.activeElement).toBe(elsewhere);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.mouseDown(scrim);
    expect(onClose).not.toHaveBeenCalled();
    rerender(<SuspendHarness suspended={false} />);
    expect(screen.getByTestId("suspended-panel").hasAttribute("inert")).toBe(false);
    expect(scrim.getAttribute("aria-hidden")).toBeNull();
    expect(document.activeElement).toBe(inside);
  });

  it("while suspended, Tab does not wrap into the panel (trap stood down)", () => {
    const onClose = vi.fn();
    function TabHarness({ suspended }: { suspended: boolean }) {
      return (
        <Dialog title="T" closeLabel="Schließen" onClose={onClose} suspended={suspended}>
          <button type="button">erster</button>
          <button type="button">zwei</button>
        </Dialog>
      );
    }
    const { rerender } = render(<TabHarness suspended={false} />);
    const last = screen.getByRole("button", { name: "zwei" });
    // Captured before suspending: while suspended the scrim is aria-hidden,
    // so the panel leaves role queries (addressed by element ref instead).
    const first = screen.getByRole("button", { name: "erster" });
    last.focus();
    rerender(<TabHarness suspended />);
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(last);
    // Backwards direction: unsuspending re-lands on the first content
    // control; suspending again must not let Shift+Tab wrap out of it.
    // (Focusing into the inert panel directly is a no-op, by design.)
    rerender(<TabHarness suspended={false} />);
    expect(document.activeElement).toBe(first);
    rerender(<TabHarness suspended />);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(first);
  });

  it("landingScroll lands with a plain focus; the default landing prevents scroll", () => {
    const calls: Array<{ el: HTMLElement; options: FocusOptions | undefined }> = [];
    const original = HTMLElement.prototype.focus;
    const spy = vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(function (this: HTMLElement, options?: FocusOptions) {
      calls.push({ el: this, options });
      return original.call(this, options);
    });
    function LandingHarness({ landingScroll }: { landingScroll?: boolean }) {
      const firstRef = useRef<HTMLButtonElement | null>(null);
      return (
        <Dialog
          title="T"
          closeLabel="Schließen"
          onClose={vi.fn()}
          initialFocusRef={firstRef}
          {...(landingScroll !== undefined ? { landingScroll } : {})}
        >
          <button type="button" ref={firstRef}>innen</button>
        </Dialog>
      );
    }
    try {
      const first = render(<LandingHarness />);
      const inside = screen.getByRole("button", { name: "innen" });
      expect(calls.find((call) => call.el === inside)?.options).toEqual({ preventScroll: true });
      first.unmount();
      calls.length = 0;
      render(<LandingHarness landingScroll />);
      const insideAgain = screen.getByRole("button", { name: "innen" });
      expect(calls.find((call) => call.el === insideAgain)?.options).toBeUndefined();
      expect(document.activeElement).toBe(insideAgain);
    } finally {
      spy.mockRestore();
    }
  });

  it("returnFocusId outranks the opener at unmount", () => {
    function ReturnHarness() {
      const [open, setOpen] = useState(true);
      return (
        <>
          <button type="button" id="opener">öffner</button>
          <button type="button" id="target">ziel</button>
          {open && (
            <Dialog
              title="T"
              closeLabel="Schließen"
              onClose={() => setOpen(false)}
              openerId="opener"
              returnFocusId={() => "target"}
            >
              <button type="button">innen</button>
            </Dialog>
          )}
        </>
      );
    }
    render(<ReturnHarness />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "ziel" }));
  });

  it("returnFocusId returning null falls through to the opener", () => {
    function NullReturnHarness() {
      const [open, setOpen] = useState(true);
      return (
        <>
          <button type="button" id="opener">öffner</button>
          <button type="button" id="target">ziel</button>
          {open && (
            <Dialog
              title="T"
              closeLabel="Schließen"
              onClose={() => setOpen(false)}
              openerId="opener"
              returnFocusId={() => null}
            >
              <button type="button">innen</button>
            </Dialog>
          )}
        </>
      );
    }
    render(<NullReturnHarness />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "öffner" }));
  });

  it("a fresh returnFocusId identity never moves focus; unmount uses the latest callback", () => {
    function LatestReturnHarness({ targetId }: { targetId: string }) {
      const [open, setOpen] = useState(true);
      return (
        <>
          <button type="button" id="opener">öffner</button>
          <button type="button" id="target-a">ziel a</button>
          <button type="button" id="target-b">ziel b</button>
          {open && (
            <Dialog
              title="T"
              closeLabel="Schließen"
              onClose={() => setOpen(false)}
              openerId="opener"
              returnFocusId={() => targetId}
            >
              <button type="button">innen</button>
            </Dialog>
          )}
        </>
      );
    }
    const { rerender } = render(<LatestReturnHarness targetId="target-a" />);
    const inside = screen.getByRole("button", { name: "innen" });
    expect(document.activeElement).toBe(inside);
    rerender(<LatestReturnHarness targetId="target-b" />);
    expect(document.activeElement).toBe(inside);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "ziel b" }));
  });

  it("layout pinned spells the pinned panel, header, children and footer strings", () => {
    render(
      <Dialog
        title="T"
        closeLabel="Schließen"
        onClose={vi.fn()}
        layout="pinned"
        footer={<button type="button">speichern</button>}
      >
        <button type="button">innen</button>
      </Dialog>,
    );
    expect(screen.getByRole("dialog").className).toBe(
      "flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden w-full max-w-lg rounded-[var(--radius-surface)] border border-border bg-card shadow-overlay [overscroll-behavior:contain]",
    );
    expect(screen.getByRole("heading", { name: "T" }).parentElement?.className).toBe(
      "flex shrink-0 items-start justify-between gap-2 px-6 pt-6",
    );
    expect(screen.getByRole("button", { name: "innen" }).parentElement?.className).toBe(
      "min-h-0 flex-1 overflow-y-auto px-6 py-4 [overscroll-behavior:contain]",
    );
    expect(screen.getByRole("button", { name: "speichern" }).parentElement?.className).toBe(
      "flex shrink-0 items-center justify-end gap-2 border-t border-rule px-6 py-4",
    );
  });

  it("childrenClassName replaces the pinned children region string", () => {
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} layout="pinned" childrenClassName="custom-children">
        <button type="button">innen</button>
      </Dialog>,
    );
    expect(screen.getByRole("button", { name: "innen" }).parentElement?.className).toBe("custom-children");
  });

  it("closeButtonRef is forwarded to the cross", () => {
    const closeRef = createRef<HTMLButtonElement>();
    render(
      <Dialog title="T" closeLabel="Schließen" onClose={vi.fn()} closeButtonRef={closeRef}>
        <button type="button">drinnen</button>
      </Dialog>,
    );
    expect(closeRef.current).toBe(screen.getByRole("button", { name: "Schließen" }));
  });
});
