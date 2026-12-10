import { describe, expect, it, vi } from "vitest";

describe("unstubGlobals", () => {
  it("lets a test stub a global", () => {
    vi.stubGlobal("__narrareProbe", 1);
    expect((globalThis as unknown as { __narrareProbe?: number }).__narrareProbe).toBe(1);
  });

  it("has restored it before the next test", () => {
    expect("__narrareProbe" in globalThis).toBe(false);
  });
});
