/** The wire's failure, enriched for the faces: the status picks the copy
 *  family, the detail carries the backend's own sentence (the guard's
 *  named models, the refused field's message) — this is the enricher's
 *  shape, shared by the ai-rules and embedding seams, not the shell's
 *  retired shared type, and it is never re-exported to the shell. */
export type WireError = Error & { status?: number; detail?: unknown };

export function enrichWireError(cause: unknown, what: string): WireError {
  const failure = cause as { response?: Response; error?: { detail?: unknown } };
  const response = failure?.response;
  const detail = failure?.error?.detail;
  return Object.assign(new Error(`${what} refused: ${response?.status ?? "unknown"}`), {
    // Under exactOptionalPropertyTypes an unknown status or detail omits the
    // key instead of carrying undefined into the enriched failure.
    ...(response?.status !== undefined ? { status: response.status } : {}),
    ...(detail !== undefined ? { detail } : {}),
  });
}
