/**
 * Writing's query hooks, split out of the shell hub along the capability
 * boundary (#1261): the shelf/activity reads and writes and the
 * scene-passage reads and writes this capability's surfaces mount. The
 * shell module (`web/lib/query.ts`) keeps the query client, `refused`
 * and the hooks more than one capability reads.
 */

import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  client,
  type Activity,
  type Chunk,
  type Hit,
  type ImportReport,
  type Novel,
  type NovelCreate,
  type ProposalRead,
  type Scene,
  type ScenePassage,
} from "@shell/lib/api/client";
import {
  queryClient,
  refused,
  searchCorpus,
  invalidateNovelShelf,
} from "@shell/lib/query";

/**
 * The atelier's activity aggregate (Task 4), cached under `["activity"]`
 * with the window in the key — the novels list's own convention: the
 * default ask keeps its bare shape (days=30 is the server's default), a
 * narrower window carries the parameter. The shelf's banner and streak
 * chip read one cache through this hook; the write family below
 * invalidates the prefix, so a chapter write moves the banner without
 * waiting out the staleTime. An answer that is not ok throws, so the
 * cache holds either the window or the failure — never an invented zero.
 */
export function useActivityQuery(days = 30): UseQueryResult<Activity> {
  return useQuery({
    queryKey: ["activity", { days }],
    queryFn: async () => {
      const { data, error, response } =
        days === 30
          ? await client.GET("/api/writing/activity")
          : await client.GET("/api/writing/activity", { params: { query: { days } } });
      if (!response.ok || !data) throw refused("activity unavailable", response, error);
      return data;
    },
  });
}

/**
 * Creating a novel: the first mutation under the spec 5.10 convention. The
 * write invalidates the shelf family instead of patching the cached list by
 * hand, so every view of the keys refetches from the row that changed. The
 * list updates when that refetch lands; the caller's own state (the form)
 * does not wait for it.
 */
export function useCreateNovel(): UseMutationResult<Novel, Error, NovelCreate> {
  return useMutation({
    mutationFn: async (input: NovelCreate) => {
      const { data, error, response } = await client.POST("/api/writing/novels", { body: input });
      if (!response.ok || !data) throw refused("create refused", response, error);
      return data;
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * The one-shot note that the workspace's book was deleted elsewhere: set
 * by the workbench's 404 degrade, taken by the shelf's next mount. Module
 * state beside the cache it belongs to — the note is the 404's UI
 * translation, owned by the same layer that owns the `["novels"]` keys,
 * and both pages already import this module (no chunk changes hands).
 */
let novelDeletedElsewhere = false;

/** Record that the book the workspace tried to open answered 404; the
 *  shelf's next mount shows the note once. */
export function noteNovelDeletedElsewhere(): void {
  novelDeletedElsewhere = true;
}

/** Take the note if one stands: the shelf's mount reads it once, and the
 *  note cannot outlive the shelf that shows it. */
export function takeNovelDeletedElsewhere(): boolean {
  const was = novelDeletedElsewhere;
  novelDeletedElsewhere = false;
  return was;
}

/** The fields a details edit may carry: only these reach the PATCH body.
 *  `null` is the cleared state for the four optional fields; the title is
 *  never clearable and never `null` when sent. */
export type NovelChanges = Partial<
  Pick<Novel, "title" | "genre" | "blurb" | "author" | "language">
>;

/**
 * Correcting a novel's five metadata fields (§2): only the fields the body
 * carries are the change, so the caller sends only what the user dirtied —
 * the client's mirror of the server's `model_fields_set` contract. The
 * row's `onupdate` advances `updated_at` (D8: the archive's metadata
 * changed), so the shelf family is invalidated — the shelf's list, the
 * row this dialog's own read uses and the activity aggregate refresh
 * together. A refusal
 * carries status and detail: a 422 names the field, and the dialog shows
 * that name on the field it refused.
 */
export function useUpdateNovel(): UseMutationResult<
  Novel,
  Error,
  { novelId: string; changes: NovelChanges }
> {
  return useMutation({
    mutationFn: async (input: { novelId: string; changes: NovelChanges }) => {
      const { data, error, response } = await client.PATCH(
        "/api/writing/novels/{novel_id}",
        { params: { path: { novel_id: input.novelId } }, body: input.changes },
      );
      if (!response.ok || !data) {
        throw refused("novel update refused", response, error);
      }
      return data;
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * Deleting a novel: the row and everything novel-scoped cascade in the
 * database — chapters, entities, relations, suggestions, findings, the
 * activity rows — and the documents are the library's and stay. Success
 * invalidates the shelf family (the row and the list both held a book
 * that no longer exists, and its days left the aggregate with it); a
 * failed delete asks for nothing.
 */
export function useDeleteNovel(): UseMutationResult<void, Error, string> {
  return useMutation({
    mutationFn: async (novelId: string) => {
      const { error, response } = await client.DELETE("/api/writing/novels/{novel_id}", {
        params: { path: { novel_id: novelId } },
      });
      if (!response.ok) throw refused("novel delete refused", response, error);
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * Duplicating a novel (Task 3): a new book with the same metadata and a full
 * copy of its chapters, named „<title> (Kopie)", starting on the shelf —
 * unarchived, never exported. The 201 row comes back whole; success
 * invalidates the shelf family so the copy joins the shelf's list and
 * every figure is the server's own count, never a client guess. A refusal
 * (404 absent, 409 setup required) throws with its status.
 */
export function useDuplicateNovel(): UseMutationResult<Novel, Error, string> {
  return useMutation({
    mutationFn: async (novelId: string) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/duplicate",
        { params: { path: { novel_id: novelId } } },
      );
      if (!response.ok || !data) throw refused("duplicate refused", response, error);
      return data;
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/** The download answer: the bytes for the browser's download seam, and the
 *  name the Content-Disposition proposed — or a neutral fallback. */
export type ExportDownload = { blob: Blob; filename: string };

/**
 * The export formats the shelf offers, one row each — the menu's one table
 * of format knowledge (draft Panel A): the API mode, the row's catalog
 * label, its icon face and the download name if the server names none.
 * ZIP stays the default (the first row); ePub joined with its writer, PDF
 * follows with Task 5's. The quick-menu action key derives from the mode
 * (exportAction), so the mode is the only name the table carries.
 */
export const EXPORT_FORMATS = [
  {
    mode: "zip",
    labelKey: "writing.shelf.menu.export.zip",
    icon: "archive",
    fallback: "export.zip",
  },
  {
    mode: "docx",
    labelKey: "writing.shelf.menu.export.docx",
    icon: "document",
    fallback: "export.docx",
  },
  {
    mode: "epub",
    labelKey: "writing.shelf.menu.export.epub",
    icon: "menuBook",
    fallback: "export.epub",
  },
] as const;

/** A download format the shelf offers. */
export type ExportFormat = (typeof EXPORT_FORMATS)[number]["mode"];

/** A quick-menu export action: `export-<format>`, one per table row. */
export type ExportAction = `export-${ExportFormat}`;

/** The action key of one format — derived, never a second column to keep
 *  in step with the mode. */
export const exportAction = (mode: ExportFormat): ExportAction => `export-${mode}`;

/** The name inside `attachment; filename="…"`, when the header carries one. */
function filenameFromDisposition(header: string | null): string | null {
  if (header === null) return null;
  return /filename="([^"]+)"/.exec(header)?.[1] ?? null;
}

/**
 * Export a novel as a download in one format (the quick menu's Exportieren
 * format list; ZIP is the default). The endpoint answers two bodies under
 * one URL — a JSON receipt for a path export, download bytes for a download
 * export — so the call reads the answer as a blob (`parseAs`), never as the
 * JSON receipt it is not; the typed client stays the one door. The filename
 * rides the Content-Disposition the server names after the title's slug.
 * Success invalidates the shelf family: every export advances the row's
 * `last_exported_at`, and the menu's meta line reads it through that
 * refetch. A refusal throws with its status.
 */
export function useExportNovel(): UseMutationResult<
  ExportDownload,
  Error,
  { novelId: string; format?: ExportFormat }
> {
  return useMutation({
    mutationFn: async ({ novelId, format = "zip" }: { novelId: string; format?: ExportFormat }) => {
      const { data, error, response } = await client.POST("/api/writing/novels/{novel_id}/export", {
        params: { path: { novel_id: novelId } },
        body: { mode: format },
        parseAs: "blob",
      });
      if (!response.ok || !data) throw refused("export refused", response, error);
      // `parseAs: "blob"` reads the download bytes at runtime;
      // openapi-typesafe-fetch's init intersection widens the literal, so the
      // inferred result still names the JSON receipt the download answer is
      // not — one cast at the boundary, the import upload's own precedent.
      return {
        blob: data as unknown as Blob,
        filename:
          filenameFromDisposition(response.headers.get("content-disposition")) ??
          // The table carries the mode, so the row is always found; the
          // default names ZIP, the format the shelf offers first.
          (EXPORT_FORMATS.find((row) => row.mode === format)?.fallback ?? EXPORT_FORMATS[0].fallback),
      };
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * Import one file at the shelf's door: the upload's bytes as multipart, the
 * format detected server-side, the receipt back. The typed client reports
 * no upload progress and no transfer-finished boundary, so the busy face
 * stays an honest indeterminate wait and offers no Cancel — once the
 * server holds the bytes, the import runs to completion. The hook refetches
 * the shelf on every settled outcome, so the shelf always shows what the
 * server holds (success adds the book, a refusal leaves it as it was).
 */
export function useImportNovel(): UseMutationResult<ImportReport, Error, { file: File }> {
  return useMutation({
    mutationFn: async ({ file }: { file: File }) => {
      const form = new FormData();
      form.append("archive", file);
      // openapi-typesafe-fetch widens the multipart body to its declared
      // string fields — the upload's own precedent (useUploadDocument).
      const { data, error, response } = await client.POST("/api/writing/novels/import", {
        body: form as unknown as { archive: string },
      });
      if (!response.ok || !data) throw refused("import refused", response, error);
      return data;
    },
    onSettled: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * Archiving or restoring a novel (Task 2's `archived_at` PATCH): carrying a
 * timestamp archives the book, carrying `null` restores it — the symmetric
 * reversibility the draft pins. The archive moment is the client's now; the
 * row's `onupdate` advances `updated_at` (D8), so success invalidates the
 * shelf family — the default list drops the archived book, the
 * archive-included list keeps it with its pill, and the hero re-picks. A
 * refusal throws with its status.
 */
export function useArchiveNovel(): UseMutationResult<
  Novel,
  Error,
  { novelId: string; archived: boolean }
> {
  return useMutation({
    mutationFn: async (input: { novelId: string; archived: boolean }) => {
      const { data, error, response } = await client.PATCH("/api/writing/novels/{novel_id}", {
        params: { path: { novel_id: input.novelId } },
        body: { archived_at: input.archived ? new Date().toISOString() : null },
      });
      if (!response.ok || !data) throw refused("archive refused", response, error);
      return data;
    },
    onSuccess: () => {
      void invalidateNovelShelf();
    },
  });
}

/**
 * A value that pauses before it becomes the ask: the words settle for
 * `delay` milliseconds, and only then does the hook hand them on — a word
 * typed a letter at a time is one consumer request, not one per keystroke.
 */
export function useDebouncedValue<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/**
 * The dock search's second tier: the box's text asked of the semantic
 * search. The ask is debounced — the box's entity list narrows the same
 * words against the server (see `useEntitiesQuery`), and the corpus's
 * passages are owed only once the typing pauses, so a word typed a letter
 * at a time is one request, not one per keystroke. The key carries the
 * debounced text, so every answer is cached under the words that produced
 * it, and an empty query asks nothing (`enabled`). The refusal is the
 * shared enriched shape (`searchCorpus` above).
 */
export function usePassageSearch(query: string): UseQueryResult<Hit[]> {
  const debounced = useDebouncedValue(query, 300);
  return useQuery({
    queryKey: ["knowledge", "passages", debounced],
    enabled: debounced.trim() !== "",
    queryFn: () => searchCorpus(debounced),
  });
}

/**
 * A scene's attached passages (the lore dock's context-sources card,
 * #1312), cached under ["writing", "scene-passages", sceneId] — the key
 * the attach and detach writes below invalidate on settling, so the card
 * refetches the server's truth after every write. Enabled only with a
 * scene id: a lore deep link without the scene param fires no query and
 * the card stands in its target-unavailable state instead.
 */
export function useScenePassagesQuery(
  sceneId: string | undefined,
): UseQueryResult<ScenePassage[]> {
  return useQuery({
    queryKey: ["writing", "scene-passages", sceneId],
    enabled: sceneId !== undefined,
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/scenes/{scene_id}/passages",
        { params: { path: { scene_id: sceneId as string } } },
      );
      if (!response.ok) throw refused("scene passages unavailable", response, error);
      return data ?? [];
    },
  });
}

/**
 * Attaching one library passage to a scene: the write that lands a chip
 * in the lore dock's card. The refusal carries its status — a 409 names
 * the duplicate (the passage is already attached) so the picker can mark
 * the row instead of crying outage. The scene-passages key invalidates
 * on settling, the delete family's discipline, so the card follows the
 * server's rows either way.
 */
export function useAttachScenePassage(
  sceneId: string,
): UseMutationResult<ScenePassage, Error, { chunkId: string }> {
  return useMutation({
    mutationFn: async (input: { chunkId: string }) => {
      const { data, error, response } = await client.POST(
        "/api/writing/scenes/{scene_id}/passages",
        {
          params: { path: { scene_id: sceneId } },
          body: { chunk_id: input.chunkId },
        },
      );
      if (!response.ok || !data) {
        throw refused("passage attach refused", response, error);
      }
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ["writing", "scene-passages", sceneId],
      });
    },
  });
}

/**
 * Detaching one passage link from a scene: only the link row goes, the
 * passage stays in the library. The scene-passages key invalidates on
 * settling so the chip list refetches the server's truth.
 */
export function useDetachScenePassage(
  sceneId: string,
): UseMutationResult<void, Error, { passageId: string }> {
  return useMutation({
    mutationFn: async (input: { passageId: string }) => {
      const { error, response } = await client.DELETE(
        "/api/writing/scenes/{scene_id}/passages/{passage_id}",
        {
          params: {
            path: { scene_id: sceneId, passage_id: input.passageId },
          },
        },
      );
      if (!response.ok) throw refused("passage detach refused", response, error);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ["writing", "scene-passages", sceneId],
      });
    },
  });
}

/**
 * One document's passages in position order (the picker dialog's browse
 * column), cached under ["knowledge", "document-chunks", documentId]. A
 * null document asks nothing — the column stands empty until a document
 * is chosen. An answer that is not ok throws, so the cache holds either
 * the chunks or the failure.
 */
export function useDocumentChunksQuery(
  documentId: string | null,
): UseQueryResult<Chunk[]> {
  return useQuery({
    queryKey: ["knowledge", "document-chunks", documentId],
    enabled: documentId !== null,
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/knowledge/documents/{document_id}/chunks",
        { params: { path: { document_id: documentId as string } } },
      );
      if (!response.ok) throw refused("document chunks unavailable", response, error);
      return data ?? [];
    },
  });
}

// --- The proposals reads and writes (contract 2.2) --------------------------

/** One proposal list's status word (the list door's enum). */
export type ProposalStatus = ProposalRead["status"];

/** The proposals cache key home: one novel+scene prefix the writes
 *  invalidate whole (every status refetches together — a decision moves a
 *  proposal between lists, and the panel reads three of them). */
export function proposalsQueryKey(
  novelId: string,
  sceneId: string,
  status: ProposalStatus,
): readonly unknown[] {
  return ["writing-proposals", novelId, sceneId, status];
}

function invalidateProposals(novelId: string, sceneId: string): void {
  void queryClient.invalidateQueries({
    queryKey: ["writing-proposals", novelId, sceneId],
  });
}

/**
 * One scene's proposals in one state (default pending): the panel reads
 * pending, partially_applied and stale through three of these and merges.
 * A null scene asks nothing; a refusal throws with its status and code, so
 * the panel names the honest failure instead of an invented empty list.
 */
export function useProposalsQuery(
  novelId: string | null,
  sceneId: string | null,
  status: ProposalStatus,
): UseQueryResult<ProposalRead[]> {
  return useQuery({
    queryKey: proposalsQueryKey(novelId ?? "", sceneId ?? "", status),
    enabled: novelId !== null && sceneId !== null,
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals",
        {
          params: {
            path: { novel_id: novelId as string, scene_id: sceneId as string },
            query: { status },
          },
        },
      );
      if (!response.ok) throw refused("proposals unavailable", response, error);
      return data ?? [];
    },
  });
}

export interface CreateProposalInput {
  novelId: string;
  sceneId: string;
  passage: string;
  instruction: string | null;
  expectedVersion: string;
}

/**
 * Generating a rewrite proposal (the popover's Generate, flush-first at the
 * page): the passage and the flush-first stamp ride the body, the answer's
 * proposal unwraps — null when the generation returned the passage
 * unchanged and nothing was stored. Success invalidates the scene's
 * proposal lists; a refusal throws with status and code (the page maps it
 * to its localized face).
 */
export function useCreateProposal(): UseMutationResult<
  ProposalRead | null,
  Error,
  CreateProposalInput
> {
  return useMutation({
    mutationFn: async (input: CreateProposalInput) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals",
        {
          params: {
            path: { novel_id: input.novelId, scene_id: input.sceneId },
          },
          body: {
            passage: input.passage,
            ...(input.instruction !== null ? { instruction: input.instruction } : {}),
            expected_version: input.expectedVersion,
          },
        },
      );
      if (!response.ok || !data) throw refused("proposal create refused", response, error);
      return data.proposal ?? null;
    },
    onSuccess: (_data, variables) => {
      invalidateProposals(variables.novelId, variables.sceneId);
    },
  });
}

export interface ProposalHunkInput {
  novelId: string;
  sceneId: string;
  proposalId: string;
  hunkId: string;
}

/**
 * Accepting one pending hunk: no client stamp rides the call (the server
 * compares the proposal's stored stamp). The answer is the updated scene —
 * the page adopts its body and stamp through the editor's remount path.
 * Success invalidates the proposal lists (the hunk's decision moves the
 * proposal's own state); a stale or already-decided refusal throws with
 * its code, changing no prose.
 */
export function useAcceptProposalHunk(): UseMutationResult<Scene, Error, ProposalHunkInput> {
  return useMutation({
    mutationFn: async (input: ProposalHunkInput) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept",
        {
          params: {
            path: {
              novel_id: input.novelId,
              scene_id: input.sceneId,
              proposal_id: input.proposalId,
              hunk_id: input.hunkId,
            },
          },
        },
      );
      if (!response.ok || !data) throw refused("proposal hunk accept refused", response, error);
      return data;
    },
    onSuccess: (_data, variables) => {
      invalidateProposals(variables.novelId, variables.sceneId);
    },
  });
}

/**
 * Discarding one pending hunk: exactly-once like accept, but it writes no
 * scene text, so it stays allowed on a stale proposal. The answer is the
 * proposal with its recomputed status.
 */
export function useDiscardProposalHunk(): UseMutationResult<
  ProposalRead,
  Error,
  ProposalHunkInput
> {
  return useMutation({
    mutationFn: async (input: ProposalHunkInput) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/discard",
        {
          params: {
            path: {
              novel_id: input.novelId,
              scene_id: input.sceneId,
              proposal_id: input.proposalId,
              hunk_id: input.hunkId,
            },
          },
        },
      );
      if (!response.ok || !data) throw refused("proposal hunk discard refused", response, error);
      return data;
    },
    onSuccess: (_data, variables) => {
      invalidateProposals(variables.novelId, variables.sceneId);
    },
  });
}

export interface DiscardProposalInput {
  novelId: string;
  sceneId: string;
  proposalId: string;
}

/**
 * Discarding a whole proposal (every pending hunk at once, housekeeping
 * only): the answer lands applied when a hunk was accepted, else
 * discarded — the server's recompute, shown as-is.
 */
export function useDiscardProposal(): UseMutationResult<
  ProposalRead,
  Error,
  DiscardProposalInput
> {
  return useMutation({
    mutationFn: async (input: DiscardProposalInput) => {
      const { data, error, response } = await client.POST(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/discard",
        {
          params: {
            path: {
              novel_id: input.novelId,
              scene_id: input.sceneId,
              proposal_id: input.proposalId,
            },
          },
        },
      );
      if (!response.ok || !data) throw refused("proposal discard refused", response, error);
      return data;
    },
    onSuccess: (_data, variables) => {
      invalidateProposals(variables.novelId, variables.sceneId);
    },
  });
}
