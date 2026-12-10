import { describe, expect, it } from "vitest";

import { novel } from "./fixtures";
import { reply } from "./api";

describe("reply", () => {
  it("builds a success answer for a path's own response", () => {
    const answer = reply.get("/api/writing/novels", 200, [novel()]);
    expect(answer.response.status).toBe(200);
    expect(answer.data).toEqual([novel()]);
  });

  it("refuses what the schema does not send", () => {
    // @ts-expect-error — this path does not answer 201
    reply.get("/api/writing/novels", 201, [novel()]);
    // @ts-expect-error — no 200 of this path has that body
    reply.get("/api/writing/novels", 200, { notAField: true });
    // @ts-expect-error — GET does not serve this path
    reply.get("/api/definitely/not/a/path", 200, {});
    expect(true).toBe(true);
  });
});
