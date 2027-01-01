// @vitest-environment jsdom
/**
 * usePrefersReducedMotion (Task 4, D4 primitive level): the JS door the
 * global CSS guard cannot reach. No matchMedia (jsdom) reads as "full
 * motion" and never throws — the ChromeFrame precedent.
 */
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { usePrefersReducedMotion } from "./reducedMotion";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function Probe() {
  return <span>{usePrefersReducedMotion() ? "ruhig" : "voll"}</span>;
}

function stubQuery(matches: boolean) {
  const listeners: Array<() => void> = [];
  const query = {
    matches,
    media: "(prefers-reduced-motion: reduce)",
    addEventListener: (_: string, callback: () => void) => listeners.push(callback),
    removeEventListener: () => {},
  };
  vi.stubGlobal("matchMedia", vi.fn(() => query));
  return { query, listeners };
}

describe("usePrefersReducedMotion", () => {
  it("reads false where matchMedia does not exist", () => {
    // jsdom 31 ships matchMedia and the Vitest setup installs a baseline, so
    // remove the global explicitly to exercise the absent-API guard.
    vi.stubGlobal("matchMedia", undefined);
    render(<Probe />);
    expect(screen.getByText("voll")).toBeTruthy();
  });

  it("mirrors the media query and follows its changes", () => {
    const { query, listeners } = stubQuery(true);
    render(<Probe />);
    expect(screen.getByText("ruhig")).toBeTruthy();
    act(() => {
      query.matches = false;
      for (const callback of listeners) callback();
    });
    expect(screen.getByText("voll")).toBeTruthy();
  });
});
