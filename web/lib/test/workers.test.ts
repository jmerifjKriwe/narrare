/**
 * The web suite's worker cap (#1072): a local run claims half the machine so
 * the runner's main process and foreign work keep the other half; CI keeps
 * the two-worker cap from T5. The environment may lower the cap, never raise
 * it.
 */
import { describe, expect, it } from "vitest";

import { testWorkers } from "./workers";

describe("testWorkers — the web suite's worker cap", () => {
  it("a local run claims half the machine, never fewer than one worker", () => {
    expect(testWorkers({}, 4)).toBe(2);
    expect(testWorkers({}, 8)).toBe(4);
    expect(testWorkers({}, 16)).toBe(8);
    expect(testWorkers({}, 3)).toBe(1);
    expect(testWorkers({}, 2)).toBe(1);
    expect(testWorkers({}, 1)).toBe(1);
  });

  it("CI keeps the two-worker cap from T5, whatever the box has", () => {
    expect(testWorkers({ CI: "true" }, 4)).toBe(2);
    expect(testWorkers({ CI: "true" }, 32)).toBe(2);
  });

  it("the environment may only lower the cap", () => {
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "1" }, 8)).toBe(1);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "3" }, 8)).toBe(3);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "64" }, 8)).toBe(4);
    expect(testWorkers({ CI: "true", NARRE_WEB_TEST_WORKERS: "4" }, 8)).toBe(2);
  });

  it("a malformed override leaves the cap alone", () => {
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "many" }, 8)).toBe(4);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "4x" }, 8)).toBe(4);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "2.9" }, 8)).toBe(4);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "0" }, 8)).toBe(4);
    expect(testWorkers({ NARRE_WEB_TEST_WORKERS: "-2" }, 8)).toBe(4);
  });
});
