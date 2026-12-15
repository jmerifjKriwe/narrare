/**
 * The scene comments face (2.4 Task 4, design 6.3/6.4): the remark list
 * with both state axes visible -- editorial open/resolved beside the
 * anchor verdict -- a create form that carries the selection's passage
 * (or none, for a scene-level note), and jump-to-passage through the
 * anchor map.
 *
 * Creation races the editor's dirty state exactly like snapshot and
 * split, so it follows the same flush gate verbatim: flush the
 * autosave, gate on clean/saved, only then send quote and context --
 * freshly typed words must be in the saved text before they can be
 * quoted. A create the server refuses as ambiguous shows the widen
 * door ("select more text around the passage") with the candidate
 * count; a passage the saved text no longer carries says so. The form
 * carries the one snapshot-on-comment line: adding a comment also
 * saves a version of the scene (the cited snapshot, by reference).
 */
import { formatDate } from "@shell/lib/format";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { useState, useRef } from "react";

import type { CommentSelectionText } from "./SceneEditor";
import {
  useCreateSceneComment,
  useDeleteSceneComment,
  useSceneCommentsQuery,
  useSetSceneCommentState,
  type SceneComment,
} from "./structure";
import type { FlushOutcome } from "./useAutosave";

const DOOR_BUTTON =
  "flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground";

const BADGE =
  "rounded-full border border-border bg-surface-container-low px-2 py-0.5 font-medium text-foreground";

/** The anchor verdicts' display names (design 6.3) -- scene-level
 *  comments carry none and read as a scene note instead. */
const ANCHOR_KEYS: Readonly<Record<string, MessageKey>> = {
  current: "writing.anchor.current",
  shifted: "writing.anchor.shifted",
  ambiguous: "writing.anchor.ambiguous",
  stale: "writing.anchor.stale",
};

/** The 422 facts the create refusal carries: an ambiguous passage names
 *  its survivors, a missing one names the saved text. */
function createRefusal(error: unknown): { kind: "ambiguous"; count: number } | { kind: "not-in-saved" } | null {
  const detail = (error as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "object" && detail !== null) {
    const candidates = (detail as { candidates?: unknown }).candidates;
    if (typeof candidates === "number") return { kind: "ambiguous", count: candidates };
    const text = (detail as { detail?: unknown }).detail;
    if (typeof text === "string" && text.includes("passage not in saved text")) {
      return { kind: "not-in-saved" };
    }
    return null;
  }
  if (typeof detail === "string" && detail.includes("passage not in saved text")) {
    return { kind: "not-in-saved" };
  }
  return null;
}

export function CommentPanel({
  sceneId,
  flush,
  selection,
  onSelectionConsumed,
  onJumpToPassage,
}: {
  /** The active scene whose comments this panel reads. */
  sceneId: string;
  /** Settle the autosave now (the page's flush-first rule). */
  flush: () => Promise<FlushOutcome>;
  /** The floating bar's captured passage, when one waits to be
   *  commented -- plain quote and context, never editor offsets. */
  selection?: CommentSelectionText | null;
  /** A landed create consumed the captured passage. */
  onSelectionConsumed?: () => void;
  /** Jump to a passage comment's checked place, through the anchor
   *  map. Absent (no live editor), the door does not stand. */
  onJumpToPassage?: (comment: SceneComment) => void;
}) {
  const t = useTranslation();
  const comments = useSceneCommentsQuery(sceneId);
  const create = useCreateSceneComment(sceneId);
  const setState = useSetSceneCommentState(sceneId);
  const remove = useDeleteSceneComment(sceneId);
  const [body, setBody] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [ambiguousCount, setAmbiguousCount] = useState<number | null>(null);
  // The create guard spans the awaited flush, not just the mutation:
  // `busy` alone (mutation pending flags) leaves the flush window open
  // to a second click queuing a duplicate (PR #1435 F4).
  const [creating, setCreating] = useState(false);
  const creatingRef = useRef(false);
  const busy = creating || create.isPending || setState.isPending || remove.isPending;

  async function handleCreate() {
    if (creatingRef.current) return;
    setNotice(null);
    setAmbiguousCount(null);
    const remark = body.trim();
    if (remark === "") return;
    creatingRef.current = true;
    setCreating(true);
    try {
      const outcome = await flush();
      if (outcome !== "clean" && outcome !== "saved") {
        setNotice(t("writing.comments.flushFailed"));
        return;
      }
      await create.mutateAsync({
        body: remark,
        ...(selection != null
          ? {
              quote: selection.quote,
              contextBefore: selection.contextBefore,
              contextAfter: selection.contextAfter,
            }
          : {}),
      });
      setBody("");
      onSelectionConsumed?.();
    } catch (error) {
      const refusal = createRefusal(error);
      if (refusal?.kind === "ambiguous") {
        setAmbiguousCount(refusal.count);
      } else if (refusal?.kind === "not-in-saved") {
        setNotice(t("writing.comments.notInSavedText"));
      } else {
        setNotice(t("writing.comments.createFailed"));
      }
    } finally {
      creatingRef.current = false;
      setCreating(false);
    }
  }

  // Resolve/reopen/delete failures surface like creation's do: a thrown
  // mutation that nobody reads leaves the row unchanged and silent
  // (PR #1435 F5).
  async function handleSetState(comment: SceneComment) {
    try {
      await setState.mutateAsync({
        commentId: comment.id,
        state: comment.state === "resolved" ? "open" : "resolved",
      });
    } catch {
      setNotice(t("writing.comments.actionFailed"));
    }
  }

  async function handleDelete(comment: SceneComment) {
    try {
      await remove.mutateAsync(comment.id);
    } catch {
      setNotice(t("writing.comments.actionFailed"));
    }
  }

  const anchorName = (comment: SceneComment): string => {
    if (comment.quote === null) return t("writing.anchor.sceneLevel");
    const key = comment.anchor_state !== null ? ANCHOR_KEYS[comment.anchor_state] : undefined;
    return key === undefined ? (comment.anchor_state ?? "") : t(key);
  };

  return (
    <section
      data-testid="comment-panel"
      aria-label={t("writing.comments.title")}
      className="mb-6 rounded-[var(--radius-surface)] border border-border bg-surface-container-low/40 p-4 text-left"
    >
      <h2 className="text-meta font-semibold text-foreground">{t("writing.comments.title")}</h2>
      <p className="mt-1 text-meta text-muted">{t("writing.comments.snapshotNote")}</p>

      {selection != null && (
        <p data-testid="comment-selection-quote" className="mt-3 text-meta text-foreground">
          <span className="font-medium">{t("writing.comments.selectedPassage")}: </span>
          <q>{selection.quote}</q>
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="flex min-w-52 flex-1 flex-col gap-1 text-meta text-muted">
          <span>{t("writing.comments.bodyLabel")}</span>
          <textarea
            value={body}
            rows={2}
            maxLength={10000}
            placeholder={t("writing.comments.bodyPlaceholder")}
            onChange={(event) => setBody(event.target.value)}
            className="rounded-[var(--radius-control)] border border-border bg-panel px-2 py-1 text-foreground"
          />
        </label>
        <button
          type="button"
          data-testid="comment-create"
          onClick={() => void handleCreate()}
          disabled={busy || body.trim() === ""}
          className={`flex items-center gap-1 rounded-[var(--radius-control)] border border-primary bg-primary px-2.5 py-1 text-meta font-semibold text-primary-foreground transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
        >
          {t("writing.comments.create")}
        </button>
      </div>

      {notice !== null && (
        <p role="alert" className="mt-3 text-meta text-danger">
          {notice}
        </p>
      )}
      {ambiguousCount !== null && (
        <p role="alert" data-testid="comment-ambiguous" className="mt-3 text-meta text-danger">
          {t("writing.comments.ambiguousBody", { count: ambiguousCount })}
        </p>
      )}

      <div className="mt-4">
        {comments.isPending ? (
          <p className="text-meta text-muted">{t("writing.comments.loading")}</p>
        ) : comments.isError ? (
          <div className="flex items-center gap-2 text-meta text-danger">
            <span>{t("writing.comments.unavailable")}</span>
            <button
              type="button"
              onClick={() => void comments.refetch()}
              className={`${DOOR_BUTTON} ${FOCUS}`}
            >
              {t("writing.comments.retry")}
            </button>
          </div>
        ) : comments.data.length === 0 ? (
          <p className="text-meta text-muted">{t("writing.comments.empty")}</p>
        ) : (
          <ul className="space-y-2">
            {comments.data.map((comment) => (
              <li
                key={comment.id}
                data-testid="comment-row"
                data-comment-id={comment.id}
                className="rounded-[var(--radius-control)] border border-border/70 bg-panel px-3 py-2 text-meta"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span data-testid="comment-state-badge" className={BADGE}>
                    {t(
                      comment.state === "resolved"
                        ? "writing.comments.state.resolved"
                        : "writing.comments.state.open",
                    )}
                  </span>
                  <span data-testid="comment-anchor-badge" className={BADGE}>
                    {anchorName(comment)}
                  </span>
                  {comment.scene_moved && (
                    <span data-testid="comment-scene-moved" className={BADGE}>
                      {t("writing.comments.sceneMoved")}
                    </span>
                  )}
                  <span className="text-muted">
                    {formatDate(comment.created_at, { dateStyle: "medium", timeStyle: "short" })}
                  </span>
                  {comment.quote !== null && comment.checked_start_n !== null && onJumpToPassage !== undefined && (
                    <button
                      type="button"
                      data-testid="comment-jump"
                      aria-label={t("writing.comments.jump")}
                      onClick={() => onJumpToPassage(comment)}
                      className={`${DOOR_BUTTON} ${FOCUS} ml-auto`}
                    >
                      {t("writing.comments.jump")}
                    </button>
                  )}
                  <button
                    type="button"
                    data-testid="comment-resolve-toggle"
                    onClick={() => void handleSetState(comment)}
                    disabled={busy}
                    className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
                  >
                    {t(
                      comment.state === "resolved"
                        ? "writing.comments.reopen"
                        : "writing.comments.resolve",
                    )}
                  </button>
                  <button
                    type="button"
                    data-testid="comment-delete"
                    aria-label={t("writing.comments.delete")}
                    onClick={() => void handleDelete(comment)}
                    disabled={busy}
                    className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
                  >
                    {t("writing.comments.delete")}
                  </button>
                </div>
                {comment.quote !== null && (
                  <p className="mt-1 text-foreground">
                    <q>{comment.quote}</q>
                  </p>
                )}
                <p className="mt-1 whitespace-pre-wrap text-foreground">{comment.body}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}