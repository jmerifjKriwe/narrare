import type { Mock } from "vitest";

import { client } from "../api/client";
import type { paths } from "../api/schema";

/** The typed API mock's plumbing (topic 15): `apiMock` is the one cast —
 *  five bare mocks, call shapes untyped — and `reply` holds the typing:
 *  every answer is built against `schema.d.ts`, so a status a path never
 *  answers with, or a body its response never has, is a compile error. */

export function apiMock(): Record<"GET" | "POST" | "PATCH" | "PUT" | "DELETE", Mock> {
  return client as unknown as Record<"GET" | "POST" | "PATCH" | "PUT" | "DELETE", Mock>;
}

type Method = "get" | "post" | "put" | "patch" | "delete";

/** The paths a method actually serves: an unserved method is `never` in the
 *  generated schema, never an operation with responses. */
type PathsFor<M extends Method> = {
  [P in keyof paths]: M extends keyof paths[P]
    ? paths[P][M] extends { responses: Record<string, unknown> } ? P : never
    : never;
}[keyof paths];

type ResponsesFor<P extends keyof paths, M extends Method> = paths[P][M] extends { responses: infer R } ? R : never;

type StatusFor<P extends keyof paths, M extends Method> = keyof ResponsesFor<P, M>;

/** The bodies the schema names for that status, one per content type; a
 *  response without content (a 204) takes `undefined`. The export door's
 *  `application/zip` content (declared `string`/`binary`) is read as the
 *  `Blob` the client's `parseAs: "blob"` hands the caller; every other
 *  content type keeps the body the schema names — the union admits
 *  exactly the shapes the door sends. */
type BodyFor<P extends keyof paths, M extends Method, S extends StatusFor<P, M>> =
  ResponsesFor<P, M>[S] extends { content?: never }
    ? undefined
    : ResponsesFor<P, M>[S] extends { content: infer C }
      ? {
          [K in keyof C]: K extends "application/json"
            ? C[K]
            : K extends "application/zip"
              ? Blob
              : C[K];
        }[keyof C]
      : undefined;

/** The registered 2xx statuses. `build()` answers any 2xx with `data`, so a
 *  future exotic declared 2xx must join this list or it would type as error. */
type SuccessStatus = 200 | 201 | 202 | 203 | 204 | 205 | 206 | 207 | 208 | 226;

type ReplyFor<P extends keyof paths, M extends Method, S extends StatusFor<P, M>> =
  S extends SuccessStatus ? { data: BodyFor<P, M, S>; response: Response } : { error: BodyFor<P, M, S>; response: Response };

type ReplyFn<M extends Method> = <P extends PathsFor<M>, S extends StatusFor<P, M>>(
  path: P, status: S, body: BodyFor<P, M, S>,
) => ReplyFor<P, M, S>;

function build(status: number, body: unknown): { data: unknown; response: Response } | { error: unknown; response: Response } {
  const response = new Response(null, { status });
  return status >= 200 && status < 300 ? { data: body, response } : { error: body, response };
}

export const reply = {
  get: (_path: unknown, status: number, body: unknown) => build(status, body),
  post: (_path: unknown, status: number, body: unknown) => build(status, body),
  put: (_path: unknown, status: number, body: unknown) => build(status, body),
  patch: (_path: unknown, status: number, body: unknown) => build(status, body),
  delete: (_path: unknown, status: number, body: unknown) => build(status, body),
} as unknown as {
  get: ReplyFn<"get">;
  post: ReplyFn<"post">;
  put: ReplyFn<"put">;
  patch: ReplyFn<"patch">;
  delete: ReplyFn<"delete">;
};
