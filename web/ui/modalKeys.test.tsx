// @vitest-environment jsdom
/**
 * The shell's modal keyboard discipline (#895): one home for the trap the
 * writing dialogs grew three copies of — Tab wraps inside the panel at both
 * ends, Escape answers through the caller's own rule, the same FOCUSABLE
 * population. The hook owns the wrap and the population; the Escape answer
 * (close, stay, hold while busy or dirty) stays with the caller.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FOCUSABLE, useModalKeys } from "./modalKeys";

afterEach(cleanup);

function Panel({ onEscape, disabledLast = false }: { onEscape: () => void; disabledLast?: boolean }) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  useModalKeys(panelRef, onEscape);
  return (
    <div ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="panel">
      <button type="button">first</button>
      <input aria-label="middle" />
      <button type="button" disabled={disabledLast}>
        last
      </button>
    </div>
  );
}

/** A panel with no controls of its own — the panel is the whole landing. */
function EmptyPanel({ onEscape }: { onEscape: () => void }) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  useModalKeys(panelRef, onEscape);
  return <div ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="empty" />;
}

/** A panel with one control: first and last are the same node. */
function SinglePanel({ onEscape }: { onEscape: () => void }) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  useModalKeys(panelRef, onEscape);
  return (
    <div ref={panelRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="single">
      <button type="button">only</button>
    </div>
  );
}

/** A suspended panel (a confirm standing over the form it came from): the
 *  trap must stand down while another dialog owns the keyboard. */
function SuspendedPanel({ onEscape, enabled }: { onEscape: () => void; enabled: boolean }) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  useModalKeys(panelRef, onEscape, { enabled });
  return (
    <div ref={panelRef} role="dialog" aria-label="suspended">
      <button type="button">only</button>
    </div>
  );
}

/** A panel that refuses to close while it is dirty — the hold sentence is
 *  the caller's, the announcement and the region are the hook's (#1024). */
function HoldingPanel({
  onEscape,
  refusal,
  enabled = true,
}: {
  onEscape: () => void;
  refusal?: string;
  enabled?: boolean;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const notice = useModalKeys(panelRef, onEscape, { enabled, ...(refusal !== undefined ? { refusal } : {}) });
  return (
    <div ref={panelRef} role="dialog" aria-label="holding">
      <button type="button">only</button>
      {notice}
    </div>
  );
}

describe("useModalKeys", () => {
  it("Tab on the last control wraps to the first", () => {
    render(<Panel onEscape={vi.fn()} />);
    const first = screen.getByRole("button", { name: "first" });
    const last = screen.getByRole("button", { name: "last" });
    last.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(first);
  });

  it("Shift+Tab on the first control wraps to the last", () => {
    render(<Panel onEscape={vi.fn()} />);
    const first = screen.getByRole("button", { name: "first" });
    const last = screen.getByRole("button", { name: "last" });
    first.focus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it("Tab from outside the panel lands on the first control", () => {
    render(
      <div>
        <button type="button">outside</button>
        <Panel onEscape={vi.fn()} />
      </div>,
    );
    screen.getByRole("button", { name: "outside" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "first" }));
  });

  it("Shift+Tab from outside the panel lands on the last control", () => {
    render(
      <div>
        <button type="button">outside</button>
        <Panel onEscape={vi.fn()} />
      </div>,
    );
    screen.getByRole("button", { name: "outside" }).focus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "last" }));
  });

  it("Shift+Tab on the panel wraps to the last control", () => {
    render(<Panel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "panel" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "last" }));
  });

  it("Tab on the panel wraps to the first control", () => {
    render(<Panel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "panel" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "first" }));
  });

  it("Tab on an empty panel stays on the panel", () => {
    render(<EmptyPanel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "empty" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    // jsdom performs no native tab movement: the contract is the prevented default.
    expect(fireEvent.keyDown(document, { key: "Tab" })).toBe(false);
    expect(document.activeElement).toBe(panel);
  });

  it("Shift+Tab on an empty panel stays on the panel", () => {
    render(<EmptyPanel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "empty" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    expect(fireEvent.keyDown(document, { key: "Tab", shiftKey: true })).toBe(false);
    expect(document.activeElement).toBe(panel);
  });

  it("Tab on the panel with a single control lands on that control", () => {
    render(<SinglePanel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "single" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "only" }));
  });

  it("Shift+Tab on the panel with a single control lands on that control", () => {
    render(<SinglePanel onEscape={vi.fn()} />);
    const panel = screen.getByRole("dialog", { name: "single" });
    panel.focus();
    expect(document.activeElement).toBe(panel);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "only" }));
  });

  it("Escape on an empty trapped panel still answers", () => {
    const onEscape = vi.fn();
    render(<EmptyPanel onEscape={onEscape} />);
    screen.getByRole("dialog", { name: "empty" }).focus();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it("a disabled control stays out of the trap's population", () => {
    render(<Panel onEscape={vi.fn()} disabledLast />);
    const input = screen.getByLabelText("middle");
    input.focus();
    // The last live control is the input now — Tab wraps to the first.
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "first" }));
  });

  it("Escape answers through the caller's own rule", () => {
    const onEscape = vi.fn();
    render(<Panel onEscape={onEscape} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it("other keys pass through untouched", () => {
    const onEscape = vi.fn();
    render(<Panel onEscape={onEscape} />);
    const first = screen.getByRole("button", { name: "first" });
    first.focus();
    fireEvent.keyDown(document, { key: "a" });
    fireEvent.keyDown(document, { key: "Enter" });
    expect(onEscape).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(first);
  });

  it("the discipline leaves with the panel — unmount unbinds it", () => {
    const onEscape = vi.fn();
    const { unmount } = render(<Panel onEscape={onEscape} />);
    unmount();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.keyDown(document, { key: "Tab" });
    expect(onEscape).not.toHaveBeenCalled();
  });

  it("a disabled trap neither answers Escape nor steals Tab", () => {
    // The destructive-confirm stack (W6): the form beneath the confirm
    // stands down — its trap must not eat the confirm's Tab presses.
    const onEscape = vi.fn();
    render(
      <div>
        <SuspendedPanel onEscape={onEscape} enabled={false} />
        <button type="button">elsewhere</button>
      </div>,
    );
    const elsewhere = screen.getByRole("button", { name: "elsewhere" });
    elsewhere.focus();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.keyDown(document, { key: "Tab" });
    expect(onEscape).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(elsewhere);
  });

  it("Escape with a refusal names why: the dialog stays and the sentence fills the region (#1024)", () => {
    const onEscape = vi.fn();
    render(<HoldingPanel onEscape={onEscape} refusal="ungespeicherte Änderungen" />);
    // The region stands empty while the reason is pending — a region
    // mounted populated never speaks, so it must exist before the press.
    const live = screen.getByRole("status");
    expect(live.textContent).toBe("");
    expect(live.className).toContain("sr-only");
    fireEvent.keyDown(document, { key: "Escape" });
    // The key is not swallowed: the reason is spoken, the dialog stays.
    expect(onEscape).not.toHaveBeenCalled();
    expect(screen.getByRole("status").textContent).toBe("ungespeicherte Änderungen");
    expect(screen.getByRole("status").className).not.toContain("sr-only");
  });

  it("a repeated Escape updates the region again — the reader hears it twice (#1024)", async () => {
    const onEscape = vi.fn();
    render(<HoldingPanel onEscape={onEscape} refusal="halten" />);
    const live = screen.getByRole("status");
    let changes = 0;
    const observer = new MutationObserver((records) => {
      changes += records.length;
    });
    observer.observe(live, { childList: true, characterData: true, subtree: true });

    fireEvent.keyDown(document, { key: "Escape" });
    expect(live.textContent).toBe("halten");
    fireEvent.keyDown(document, { key: "Escape" });
    // The repeat empties the region first — a fresh change, not a no-op
    // assignment of the same string — and fills it on the next task.
    expect(live.textContent).toBe("");
    await waitFor(() => expect(live.textContent).toBe("halten"));
    // The region's own mutation count carries the first fill, the clear and
    // the refill.
    await waitFor(() => expect(changes).toBeGreaterThanOrEqual(3));
    expect(onEscape).not.toHaveBeenCalled();
    observer.disconnect();
  });

  it("a pristine dialog keeps no hold region and answers Escape as before (#1024)", () => {
    const onEscape = vi.fn();
    render(<HoldingPanel onEscape={onEscape} />);
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it("a lifted or changed reason retires the spoken sentence (#1024)", () => {
    const onEscape = vi.fn();
    const { rerender } = render(<HoldingPanel onEscape={onEscape} refusal="erste" />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("status").textContent).toBe("erste");
    // The dialog returned to pristine: the note and its region go.
    rerender(<HoldingPanel onEscape={onEscape} />);
    expect(screen.queryByRole("status")).toBeNull();
    // A different reason (dirty → busy) never leaves the older words up.
    rerender(<HoldingPanel onEscape={onEscape} refusal="zweite" />);
    expect(screen.getByRole("status").textContent).toBe("");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("status").textContent).toBe("zweite");
  });

  it("a suspended dialog drops the spoken sentence — its return remounts empty (#1024)", () => {
    // The destructive-confirm stack: the form stands down under the confirm
    // while the refusal (and any sentence it spoke) must not survive the
    // return, or the region would remount populated and stay silent.
    const onEscape = vi.fn();
    const { rerender } = render(<HoldingPanel onEscape={onEscape} refusal="halten" enabled={false} />);
    expect(screen.queryByRole("status")).toBeNull();
    rerender(<HoldingPanel onEscape={onEscape} refusal="halten" />);
    expect(screen.getByRole("status").textContent).toBe("");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("status").textContent).toBe("halten");
    // The confirm opens: the form's discipline (and its words) stand down.
    rerender(<HoldingPanel onEscape={onEscape} refusal="halten" enabled={false} />);
    expect(screen.queryByRole("status")).toBeNull();
    // The return mounts the region empty again — the next Escape speaks.
    rerender(<HoldingPanel onEscape={onEscape} refusal="halten" />);
    expect(screen.getByRole("status").textContent).toBe("");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("status").textContent).toBe("halten");
  });

  it("FOCUSABLE names every live control kind the dialogs offer", () => {
    // The one selector the three homes shared — pinned so a later edit
    // cannot quietly narrow the trap's population.
    expect(FOCUSABLE).toContain("button:not([disabled])");
    expect(FOCUSABLE).toContain("input:not([disabled])");
    expect(FOCUSABLE).toContain("select:not([disabled])");
    expect(FOCUSABLE).toContain("textarea:not([disabled])");
    expect(FOCUSABLE).toContain("a[href]");
    expect(FOCUSABLE).toContain('[tabindex]:not([tabindex="-1"])');
  });
});
