// @vitest-environment jsdom
/**
 * The one setup-status gate: the cache key as the seam between capabilities,
 * the freshness (the state flips once per instance), the ask, and the two
 * throws. The route tests keep what proves each route wires the gate; what the
 * gate itself throws is this file's, once. The client is mocked at its module
 * boundary — the request's truth is the backend's and the E2E's.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { failureKey } from "./api/errors";
import { setupStatusQueryOptions } from "./setupStatus";
import { apiMock, reply } from "./test/api";

const api = apiMock();

const runQuery = () =>
  setupStatusQueryOptions.queryFn!({} as never);

afterEach(() => {
  vi.clearAllMocks();
});

describe("the one setup-status gate", () => {
  it("resolves the instance's state from a 200 with a body", async () => {
    api.GET.mockResolvedValue(reply.get("/api/setup/status", 200, { complete: true }));
    await expect(runQuery()).resolves.toBe(true);
  });

  it("throws the ApiError the server family names for a non-ok answer", async () => {
    api.GET.mockResolvedValue(reply.get("/api/setup/status", 500, undefined));
    let caught: unknown;
    try {
      await runQuery();
    } catch (error) {
      caught = error;
    }
    expect(failureKey(caught)).toBe("errors.server");
  });

  it("throws a plain Error naming the status for a 2xx without a body", async () => {
    // The 2xx-without-a-body face: the typed answer with its body dropped —
    // the broken wire this case exists to pin.
    api.GET.mockResolvedValue({ ...reply.get("/api/setup/status", 200, { complete: true }), data: undefined });
    await expect(runQuery()).rejects.toThrow("setup status unavailable: 200");
  });

  it("carries the key as the seam and the instance's freshness", () => {
    expect(setupStatusQueryOptions.queryKey).toEqual(["setup", "status"]);
    expect(setupStatusQueryOptions.staleTime).toBe(Infinity);
  });

  it("asks the endpoint itself", async () => {
    api.GET.mockResolvedValue(reply.get("/api/setup/status", 200, { complete: false }));
    await runQuery();
    expect(api.GET).toHaveBeenCalledWith("/api/setup/status");
  });
});
