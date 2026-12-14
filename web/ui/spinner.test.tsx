// @vitest-environment jsdom
/**
 * The shared Spinner (Task 4): a turning ring hidden from assistive tech,
 * standing still under a reduced-motion preference (D4 primitive level —
 * the JS door the global CSS guard cannot reach).
 */
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Spinner } from "./spinner";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stubMotion(matches: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({
      matches,
      media: "(prefers-reduced-motion: reduce)",
      addEventListener: () => {},
      removeEventListener: () => {},
    })),
  );
}

describe("Spinner", () => {
  it("turns, hidden from assistive tech", () => {
    stubMotion(false);
    const { container } = render(<Spinner />);
    const ring = container.querySelector("span");
    expect(ring?.className).toContain("animate-spin");
    // inline-block: size and rotation must hold outside a flex parent too
    // (the knowledge tone wrapper renders it inside a plain span).
    expect(ring?.className).toContain("inline-block");
    expect(ring?.getAttribute("aria-hidden")).toBe("true");
  });

  it("stands still when the reader prefers reduced motion", () => {
    stubMotion(true);
    const { container } = render(<Spinner />);
    expect(container.querySelector("span")?.className).not.toContain("animate-spin");
  });
});