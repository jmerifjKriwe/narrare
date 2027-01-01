import { expect, type Mock } from "vitest";

import { client } from "../api/client";
import type { paths } from "../api/schema";

/** The typed API mock's plumbing (topic 15): `apiMock` is the one cast —
 *  five bare mocks, call shapes untyped — and `reply` holds the typing:
 *  every answer is built against `schema.d.ts`, so a status a path never
 *  answers with, or a body its response never has, is a compile error.
 *
 *  A plain `reply` answers every call alike, so wiring it through
 *  `mockResolvedValue` never checks what the client actually sent. The
 *  opt-in `strictReply` pairs a built answer with the call it answers: as
 *  a mock implementation it checks the called path template equals the
 *  reply's path, and that `params.path`, `params.query` and `body` carry
 *  every expected field as a deep subset (extra fields the client carries
 *  do not fail; a wrong or missing one does). Plain `reply.*` and
 *  `mockResolvedValue` keep working unchanged. */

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

const replyPaths = new WeakMap<object, string>();

function build(path: string, status: number, body: unknown): { data: unknown; response: Response } | { error: unknown; response: Response } {
  const response = new Response(null, { status });
  const answer = status >= 200 && status < 300 ? { data: body, response } : { error: body, response };
  replyPaths.set(answer, path);
  return answer;
}

export const reply = {
  get: (path: unknown, status: number, body: unknown) => build(path as string, status, body),
  post: (path: unknown, status: number, body: unknown) => build(path as string, status, body),
  put: (path: unknown, status: number, body: unknown) => build(path as string, status, body),
  patch: (path: unknown, status: number, body: unknown) => build(path as string, status, body),
  delete: (path: unknown, status: number, body: unknown) => build(path as string, status, body),
} as unknown as {
  get: ReplyFn<"get">;
  post: ReplyFn<"post">;
  put: ReplyFn<"put">;
  patch: ReplyFn<"patch">;
  delete: ReplyFn<"delete">;
};

/** What a `strictReply` call must carry beside its path: each field named
 *  here is matched as a deep subset of the call's own — plain objects need
 *  every expected key (extra keys allowed), arrays need the same length,
 *  scalars and non-plain objects need `Object.is`. */
export type ExpectedCall = {
  params?: {
    path?: Record<string, unknown>;
    query?: Record<string, unknown>;
  };
  body?: unknown;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function shown(value: unknown): string {
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return String(value);
  }
}

function expectSubset(actual: unknown, expected: unknown, at: string): void {
  if (isRecord(expected)) {
    if (!isRecord(actual)) {
      throw new Error(`strictReply: expected ${at} to be an object, got ${shown(actual)}`);
    }
    for (const [key, value] of Object.entries(expected)) {
      if (!Object.hasOwn(actual, key)) {
        throw new Error(`strictReply: expected ${at}.${key} to be present`);
      }
      expectSubset(actual[key], value, `${at}.${key}`);
    }
    return;
  }
  if (Array.isArray(expected)) {
    if (!Array.isArray(actual) || actual.length !== expected.length) {
      throw new Error(`strictReply: expected ${at} to be ${shown(expected)}, got ${shown(actual)}`);
    }
    for (const [index, value] of expected.entries()) {
      expectSubset(actual[index], value, `${at}[${index}]`);
    }
    return;
  }
  if (!Object.is(actual, expected)) {
    throw new Error(`strictReply: expected ${at} to be ${shown(expected)}, got ${shown(actual)}`);
  }
}

type MockResultLike = { readonly type: string; readonly value?: unknown };
type MockResultsLike = { readonly mock: { readonly results: readonly MockResultLike[] } };

/** Either the mock itself (a vitest `Mock` from `apiMock()`) or its
 *  `mock.results` array. */
export type ApiResultsSource = MockResultsLike | readonly MockResultLike[];

export type ApiResult = { response: Response };

function resultsOf(source: ApiResultsSource): readonly MockResultLike[] {
  return Array.isArray(source)
    ? (source as readonly MockResultLike[])
    : (source as MockResultsLike).mock.results;
}

async function deliveredAt<T extends ApiResult = ApiResult>(
  source: ApiResultsSource,
  index: number,
): Promise<T> {
  const result = resultsOf(source)[index];
  if (result?.type !== "return") {
    throw new Error(
      `expected mock result at index ${index} to be a return, got ${result?.type ?? "missing"}`,
    );
  }
  return (await result.value) as T;
}

/** Assert that the call at `index` returned (did not throw), await its
 *  sync or Promise answer, check the response status and optional answer
 *  identity, and hand the answer back for further assertions. */
export async function expectReturned<T extends ApiResult = ApiResult>(
  source: ApiResultsSource,
  index: number,
  status: number,
  answer?: unknown,
): Promise<T> {
  const delivered = await deliveredAt<T>(source, index);
  expect(delivered.response.status).toBe(status);
  if (answer !== undefined) expect(delivered).toBe(answer);
  return delivered;
}

/** The status the call at `index` answered with, asserting it returned
 *  (did not throw) and awaiting a sync or Promise answer. */
export async function returnedStatus(source: ApiResultsSource, index = 0): Promise<number> {
  const delivered = await deliveredAt(source, index);
  return delivered.response.status;
}

/** Turn a built answer into a mock implementation that fails the call unless
 *  the client called the reply's path template with the expected params and
 *  body. Wire it with `api.POST.mockImplementation(strictReply(answer, …))`. */
export function strictReply<T extends object>(
  answer: T,
  expected: ExpectedCall,
): (path: string, init?: unknown) => T {
  const expectedPath = replyPaths.get(answer);
  if (expectedPath === undefined) {
    throw new Error("strictReply: expected an answer built by reply.*");
  }
  return (path, init) => {
    if (path !== expectedPath) {
      throw new Error(`strictReply: expected path ${expectedPath}, got ${path}`);
    }
    const call = isRecord(init) ? init : {};
    const params = isRecord(call.params) ? call.params : {};
    if (expected.params?.path !== undefined) {
      expectSubset(params.path, expected.params.path, "params.path");
    }
    if (expected.params?.query !== undefined) {
      expectSubset(params.query, expected.params.query, "params.query");
    }
    if (Object.hasOwn(expected, "body")) {
      expectSubset(call.body, expected.body, "body");
    }
    return answer;
  };
}
