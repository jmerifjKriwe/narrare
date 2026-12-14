/**
 * The assistant interview queries, split out of query.ts: sessions and
 * turns over the chat SSE door.
 */

import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import {
  client,
  type AssistantSession,
  type AssistantSessionCreate,
  type AssistantSessionRead,
  type AssistantSessionSummary,
  type AssistantTurnCreate,
  type AssistantTurnReadback,
} from "./api/client";
import { ApiError } from "./api/errors";
import { queryClient } from "./queryCore";


// --- The assistant interview (W9 Task 10) ---------------------------------
//
// The knowledge graph page hosts the first assistant session; chat owns the
// wire. The key prefix is `["chat", …]`, so every read and every write of the
// substrate shares one family: the list (`["chat", "sessions", novelId, mode]`), one
// session's transcript and draft (`["chat", "session", sessionId]`), and the
// three mutations, each invalidating both on settle so a panel that was hidden
// while the model answered reads the reply when it returns.

/** The session read's coded refusal (`{"detail": {"code", "detail"}}`) as the
 *  panel names it. A transport failure has no HTTP answer and is the one
 *  provider failure the panel can only describe, never inspect. */
function assistantFailure(cause: unknown): ApiError {
  const failure = cause as {
    response?: Response;
    error?: { detail?: { code?: string; detail?: string } };
  };
  const response = failure?.response;
  if (response === undefined) {
    return new ApiError("assistant session failed", { code: "provider-error" });
  }
  const detail = failure?.error?.detail;
  return new ApiError("assistant session failed", {
    status: response.status,
    code: detail?.code ?? (response.status === 404 ? "not-found" : undefined),
    detail: detail?.detail,
  });
}


function invalidateAssistantSessions(): void {
  void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
  void queryClient.invalidateQueries({ queryKey: ["chat", "session"] });
}


/**
 * The novel's sessions of one mode: open first, then closed, newest first in
 * each state. The mode is required and rides the key and the wire alike, so
 * the interview's consumers (`knowledge.entity`) and the conversations list
 * (`chat.free`) never share a cache entry — the server filters, not the
 * face. A row carries the draft's name, never the proposal — opening a
 * session reads the transcript and the draft; a free conversation's row
 * carries its first question instead. The graph's door counts the open rows
 * here, and the panel's list groups them by the same `closed_at`.
 */
export function useAssistantSessionsQuery(
  novelId: string,
  mode: string,
): UseQueryResult<AssistantSessionSummary[]> {
  return useQuery({
    queryKey: ["chat", "sessions", novelId, mode],
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/chat/sessions", {
        params: { query: { novel_id: novelId, mode } },
      });
      if (!response.ok || !data) throw assistantFailure({ response, error });
      return data.items;
    },
  });
}


/**
 * One session with its transcript (oldest first) and its proposal. `null`
 * reads nothing — the chooser has no session yet. A 404 is the coded
 * `not-found` the panel hands back to the door; a closed row still reads, so
 * an ended interview keeps its transcript and its savable draft.
 */
export function useAssistantSessionQuery(
  sessionId: string | null,
): UseQueryResult<AssistantSession> {
  return useQuery({
    queryKey: ["chat", "session", sessionId],
    enabled: sessionId !== null,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/chat/sessions/{session_id}", {
        params: { path: { session_id: sessionId ?? "" } },
      });
      if (!response.ok || !data) throw assistantFailure({ response, error });
      return data;
    },
  });
}


/** Open one interview: the panel always sends its mode and the chosen type. */
export function useOpenAssistantSession(): UseMutationResult<
  AssistantSessionRead,
  ApiError,
  AssistantSessionCreate
> {
  return useMutation({
    mutationFn: async (body: AssistantSessionCreate) => {
      const result = await client
        .POST("/api/chat/sessions", { body })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}


/** One writer turn: the answer, the merged proposal and any suggestion. The
 *  panel's text lives in its own state, so a failed turn has lost nothing. */
export function useAssistantTurn(): UseMutationResult<
  AssistantTurnReadback,
  ApiError,
  { sessionId: string; body: AssistantTurnCreate }
> {
  return useMutation({
    mutationFn: async ({ sessionId, body }) => {
      const result = await client
        .POST("/api/chat/sessions/{session_id}/turns", {
          params: { path: { session_id: sessionId } },
          body,
        })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}


/** End an interview: idempotent, explicit and irreversible. The transcript
 *  stays readable and the proposal stays savable; only the door's count loses
 *  the row from the open group. */
export function useCloseAssistantSession(): UseMutationResult<
  AssistantSessionRead,
  ApiError,
  string
> {
  return useMutation({
    mutationFn: async (sessionId: string) => {
      const result = await client
        .POST("/api/chat/sessions/{session_id}/close", {
          params: { path: { session_id: sessionId } },
        })
        .catch((cause: unknown) => {
          throw assistantFailure(cause);
        });
      if (!result.response.ok || !result.data) throw assistantFailure(result);
      return result.data;
    },
    onSettled: invalidateAssistantSessions,
  });
}
