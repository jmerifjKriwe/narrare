import { describe, expect, it } from "vitest";

import { novel } from "./fixtures";
import { reply } from "./api";

describe("reply", () => {
  it("builds a success answer for a path's own response", () => {
    const answer = reply.get("/api/writing/novels", 200, [novel()]);
    expect(answer.response.status).toBe(200);
    expect(answer.data).toEqual([novel()]);
  });

  it("builds the export door's ZIP answer as the Blob the client reads", () => {
    const zip = new Blob(["zip-bytes"], { type: "application/zip" });
    const answer = reply.post("/api/writing/novels/{novel_id}/export", 200, zip);
    expect(answer.response.status).toBe(200);
    expect(answer.data).toBe(zip);
  });

  it("refuses what the schema does not send", () => {
    // @ts-expect-error — this path does not answer 201
    reply.get("/api/writing/novels", 201, [novel()]);
    // @ts-expect-error — no 200 of this path has that body
    reply.get("/api/writing/novels", 200, { notAField: true });
    // @ts-expect-error — GET does not serve this path
    reply.get("/api/definitely/not/a/path", 200, {});
    // @ts-expect-error — the SSE door streams; it does not answer a Blob body
    reply.post("/api/writing/scenes/{scene_id}/continue", 200, new Blob(["zip"]));
    expect(true).toBe(true);
  });
});
