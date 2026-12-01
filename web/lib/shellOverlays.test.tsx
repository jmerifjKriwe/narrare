// @vitest-environment jsdom
/**
 * The shell's overlay registry (#1135): the chrome sits outside the capability
 * page's tree, so the page cannot see a topbar menu or a rail switcher standing
 * open. The registry is the one seam: a shell overlay announces itself while it
 * stands, and the page folds that state into its own `overlayOpen` — the flag
 * the writing ghost reads before it consumes Escape. Outside a provider the
 * registry is inert, so a chrome part still renders in a test of its own.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ShellOverlayProvider, useShellOverlay, useShellOverlaysOpen } from "./shellOverlays";

afterEach(cleanup);

function Overlay({ open, label }: { open: boolean; label: string }) {
  useShellOverlay(open);
  return <span>{label}</span>;
}

function State() {
  return (
    <output data-testid="overlay-state">{useShellOverlaysOpen() ? "open" : "closed"}</output>
  );
}

describe("shell overlay registry", () => {
  it("reads closed without a provider, and a closed registrant there does not throw", () => {
    render(
      <>
        <Overlay open={false} label="unhosted menu" />
        <State />
      </>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");
  });

  it("warns once per mounted hook when an open overlay runs outside the provider (DEV)", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { rerender } = render(
      <>
        <Overlay open label="unhosted menu" />
        <Overlay open label="unhosted switcher" />
        <State />
      </>,
    );
    // Two separately mounted hooks warn twice: the guard is per instance, not
    // shared module state (which would stop after the first).
    expect(warn).toHaveBeenCalledTimes(2);

    // A close/open cycle on the same mounted hooks adds nothing: each warned
    // once already.
    rerender(
      <>
        <Overlay open={false} label="unhosted menu" />
        <Overlay open={false} label="unhosted switcher" />
        <State />
      </>,
    );
    rerender(
      <>
        <Overlay open label="unhosted menu" />
        <Overlay open label="unhosted switcher" />
        <State />
      </>,
    );
    expect(warn).toHaveBeenCalledTimes(2);

    warn.mockRestore();
  });

  it("an open overlay marks the shell open until it closes", () => {
    const { rerender } = render(
      <ShellOverlayProvider>
        <Overlay open={false} label="menu" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");

    rerender(
      <ShellOverlayProvider>
        <Overlay open label="menu" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    rerender(
      <ShellOverlayProvider>
        <Overlay open={false} label="menu" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");
  });

  it("stays open while any registration stands, and closes only with the last", () => {
    const { rerender } = render(
      <ShellOverlayProvider>
        <Overlay open label="menu" />
        <Overlay open label="switcher" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    rerender(
      <ShellOverlayProvider>
        <Overlay open label="menu" />
        <Overlay open={false} label="switcher" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    rerender(
      <ShellOverlayProvider>
        <Overlay open={false} label="menu" />
        <Overlay open={false} label="switcher" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");
  });

  it("an unmounted registrant leaves nothing behind", () => {
    const { rerender } = render(
      <ShellOverlayProvider>
        <Overlay open label="menu" />
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("open");

    rerender(
      <ShellOverlayProvider>
        <State />
      </ShellOverlayProvider>,
    );
    expect(screen.getByTestId("overlay-state").textContent).toBe("closed");
  });
});
