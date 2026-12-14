// @vitest-environment jsdom
/**
 * The shared Dialog (Task 4, D6/W6): one scrim standard, the modal trap,
 * Escape through the caller's rule, focus landing inside and returning to
 * the opener — the AiOffDialog/knowledge-Modal contract, generalised.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useRef, useState } from "react";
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
});
