// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";

describe("jsdom environment baseline (setup.ts)", () => {
  it("gives every media query a stable no-match list with working listeners", () => {
    const list = window.matchMedia("(min-width: 64rem)");
    expect(list.media).toBe("(min-width: 64rem)");
    expect(list.matches).toBe(false);

    const onChange = vi.fn();
    list.addEventListener("change", onChange);
    list.dispatchEvent(new Event("change"));
    expect(onChange).toHaveBeenCalledTimes(1);

    list.removeEventListener("change", onChange);
    list.dispatchEvent(new Event("change"));
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("polyfills scrollIntoView, which jsdom does not implement", () => {
    // jsdom 31 leaves scrollIntoView undefined; without the setup polyfill
    // the typeof check fails and the call below throws. scrollTo needs no new
    // assertion: jsdom already implements it as a virtual-console no-op.
    expect(typeof Element.prototype.scrollIntoView).toBe("function");
    const element = document.createElement("div");
    expect(() => element.scrollIntoView({ block: "center" })).not.toThrow();
  });
});
