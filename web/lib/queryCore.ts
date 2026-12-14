/**
 * The query client's core, split out of query.ts: the shared client and
 * the refused-response error builder every query module reads.
 */

import { QueryClient } from "@tanstack/react-query";
import { ApiError, wireCode } from "./api/errors";


/**
 * The one query client. `retry: false` because the backend is a local
 * service: it is either up or the page reports the outage itself, and a
 * retry only delays that report. `staleTime: 30_000` because an answer is
 * recent enough for half a minute, so a remount reads the cache instead of
 * asking again.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: 30_000,
    },
  },
});


/**
 * One request refusal, whichever call met it: the response's status, the
 * body's stable code and its detail, so a face can name the failure in the
 * reader's language instead of echoing the wire's English.
 */
export function refused(what: string, response: Response, error?: unknown): ApiError {
  return new ApiError(what, {
    status: response.status,
    code: wireCode(error),
    detail: (error as { detail?: unknown } | null | undefined)?.detail,
  });
}
