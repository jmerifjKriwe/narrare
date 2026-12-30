import { describe, expect, it } from "vitest";

import { novel } from "./fixtures";
import { reply, strictReply } from "./api";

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

const DEMOTE = "/api/knowledge/entities/{entity_id}/demote" as const;
const CONFLICT = {
  detail: "series canon is still referenced by other volumes",
  canon_count: 1,
  blockers: [],
};

describe("strictReply", () => {
  it("answers a matching call and allows extra fields beside the expected ones", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, {
      params: { path: { entity_id: "c1" } },
      body: { target_novel_id: "n1" },
    });
    const sent = call(DEMOTE, {
      params: { path: { entity_id: "c1" }, query: { dry: true } },
      body: { target_novel_id: "n1", extra: "kept" },
    });
    expect(sent).toBe(answer);
    expect(sent.response.status).toBe(409);
  });

  it("fails when the called path is not the reply's path", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, {
      params: { path: { entity_id: "c1" } },
      body: { target_novel_id: "n1" },
    });
    expect(() => call("/api/knowledge/entities/{entity_id}/promote", {})).toThrow(
      /expected path \/api\/knowledge\/entities\/\{entity_id\}\/demote/,
    );
  });

  it("fails when a path param is wrong or missing", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { params: { path: { entity_id: "c1" } } });
    expect(() => call(DEMOTE, { params: { path: { entity_id: "c2" } } })).toThrow(
      /params\.path\.entity_id/,
    );
    expect(() => call(DEMOTE, { params: { path: {} } })).toThrow(
      /params\.path\.entity_id to be present/,
    );
  });

  it("fails when a query param is wrong or missing", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { params: { query: { dry: true } } });
    expect(() => call(DEMOTE, { params: { query: { dry: false } } })).toThrow(
      /params\.query\.dry/,
    );
    expect(() => call(DEMOTE, { params: {} })).toThrow(/params\.query to be an object/);
  });

  it("fails when an expected body field is missing or wrong", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { body: { target_novel_id: "n1" } });
    expect(() => call(DEMOTE, { body: {} })).toThrow(/body\.target_novel_id to be present/);
    expect(() => call(DEMOTE, { body: { target_novel_id: "n2" } })).toThrow(
      /body\.target_novel_id/,
    );
  });

  it("fails when an expected body array has a different length or element", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { body: { blockers: ["a", "b"] } });
    expect(() => call(DEMOTE, { body: { blockers: ["a"] } })).toThrow(/body\.blockers/);
    expect(() => call(DEMOTE, { body: { blockers: ["a", "c"] } })).toThrow(
      /body\.blockers\[1\]/,
    );
  });

  it("does not treat a non-plain object as an empty subset record", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { body: { at: new Date(0) } });
    expect(() => call(DEMOTE, { body: { at: {} } })).toThrow(/body\.at/);
  });

  it("checks only the dimensions the expected call names", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    const call = strictReply(answer, { params: { path: { entity_id: "c1" } } });
    expect(call(DEMOTE, { params: { path: { entity_id: "c1" } }, body: { ignored: true } })).toBe(
      answer,
    );
    expect(call(DEMOTE, { params: { path: { entity_id: "c1" } } })).toBe(answer);
  });

  it("rejects anything not built by reply.* immediately", () => {
    expect(() => strictReply({ data: null, response: new Response(null) }, {})).toThrow(
      /expected an answer built by reply/,
    );
  });

  it("leaves a plain reply's shape and untested-call behaviour unchanged", () => {
    const answer = reply.post(DEMOTE, 409, CONFLICT);
    expect(answer.response.status).toBe(409);
    expect(answer.error).toEqual(CONFLICT);
    expect(Object.keys(answer).sort()).toEqual(["error", "response"]);
  });
});
