import { describe, expect, it, vi } from "vitest";

import { chooseStepByIndex } from "./stepNavigation";

describe("chooseStepByIndex", () => {
  it("chooses a defined next id exactly once and returns it", () => {
    const order = ["a", "b"] as const;
    const choose = vi.fn<(id: string) => void>();
    expect(chooseStepByIndex(order, 1, choose)).toBe("b");
    expect(choose).toHaveBeenCalledTimes(1);
    expect(choose).toHaveBeenCalledWith("b");
  });

  it("returns undefined and does not choose when the next index is out of range", () => {
    const order = ["a", "b"] as const;
    const choose = vi.fn<(id: string) => void>();
    expect(chooseStepByIndex(order, 2, choose)).toBeUndefined();
    expect(choose).not.toHaveBeenCalled();
  });
});
