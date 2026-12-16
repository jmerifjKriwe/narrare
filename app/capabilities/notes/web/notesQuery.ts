/**
 * The notes query hooks: the scratchpad's list read and its three writes
 * over the generated client. The list key carries the active filters, so
 * every filter change is its own cache entry; settling any write
 * invalidates the whole notes prefix, so the page refetches the server's
 * truth after every mutation.
 */

import {
  keepPreviousData,
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import {
  client,
  type Note,
  type NoteCreate,
  type NoteUpdate,
} from "@shell/lib/api/client";
import { queryClient, refused } from "@shell/lib/query";

export type NoteTypeFilter = "idea" | "concept" | "question" | "other";

export interface NoteFilters {
  noteType?: NoteTypeFilter;
  tag?: string;
  text?: string;
}

/** The owner's notes under the carried filters, newest first — exactly
 *  the order the server answers. A failed read throws, so the cache
 *  holds the failure, never an invented empty list. */
export function useNotes(filters: NoteFilters): UseQueryResult<Note[]> {
  const query: { note_type?: NoteTypeFilter; tag?: string; q?: string } = {};
  if (filters.noteType !== undefined) query.note_type = filters.noteType;
  if (filters.tag !== undefined) query.tag = filters.tag;
  if (filters.text !== undefined) query.q = filters.text;
  return useQuery({
    queryKey: ["notes", query],
    // The previous page stays mounted while the next filter settles, so
    // typing in the filters never loses focus to a loading face.
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/notes", {
        params: { query },
      });
      if (!response.ok) throw refused("notes unavailable", response, error);
      return data ?? [];
    },
  });
}

/** Settling any write refetches the list under whatever filters stand. */
function invalidateNotes(): void {
  void queryClient.invalidateQueries({ queryKey: ["notes"] });
}

/** Capturing a thought: the POST body carries the whole row's writer
 *  fields, no timestamps (those are the server's own). */
export function useCreateNote(): UseMutationResult<Note, Error, NoteCreate> {
  return useMutation({
    mutationFn: async (input: NoteCreate) => {
      const { data, error, response } = await client.POST("/api/notes", { body: input });
      if (!response.ok || !data) {
        throw refused("note create refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateNotes();
    },
  });
}

/** Editing a note: only the carried fields change — the caller's dirty
 *  set is the server's ``model_fields_set`` contract. */
export function useUpdateNote(): UseMutationResult<
  Note,
  Error,
  { noteId: string; changes: NoteUpdate }
> {
  return useMutation({
    mutationFn: async (input: { noteId: string; changes: NoteUpdate }) => {
      const { data, error, response } = await client.PATCH("/api/notes/{note_id}", {
        params: { path: { note_id: input.noteId } },
        body: input.changes,
      });
      if (!response.ok || !data) {
        throw refused("note update refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      invalidateNotes();
    },
  });
}

/** Deleting a note: the 204 route, nothing to return. */
export function useDeleteNote(): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (noteId: string) => {
      const { error, response } = await client.DELETE("/api/notes/{note_id}", {
        params: { path: { note_id: noteId } },
      });
      if (!response.ok) {
        throw refused("note delete refused", response, error);
      }
    },
    onSettled: () => {
      invalidateNotes();
    },
  });
}