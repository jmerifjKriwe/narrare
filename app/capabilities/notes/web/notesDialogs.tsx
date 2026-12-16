/**
 * The scratchpad's delete confirm: the shared alertdialog shell over the
 * notes delete, in the planning family's shape — its own badge, the safe
 * answer keeping focus, the destructive answer busy while the write runs.
 * Local to this capability (rule 1): no other capability's dialog imports
 * across the boundary.
 */

import { useRef, useState, type RefObject } from "react";

import type { Note } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import {
  CONFIRM_PANEL,
  ConfirmBadge,
  ConfirmDialog,
  ConfirmFooter,
  FORM_HEADING_CLASS,
} from "@shell/ui/dialog";
import { ErrorLine } from "@shell/ui/feedback";
import { useEscapeRefusal } from "@shell/ui/modalKeys";

import { useDeleteNote } from "./notesQuery";

export function DeleteNoteDialog({
  note,
  openerId,
  onCancel,
  onDeleted,
}: {
  note: Note;
  openerId: string;
  /** The safe answer: the confirm stands, the note stays, focus returns. */
  onCancel: () => void;
  /** The write landed: the page folds whatever pointed at the note. */
  onDeleted: () => void;
}) {
  const t = useTranslation();
  const [error, setError] = useState(false);
  const remove = useDeleteNote();
  const busy = remove.isPending;
  const escapeRefusal = useEscapeRefusal(busy, false);
  const cancelRef = useRef<HTMLButtonElement | null>(null);

  function confirm() {
    setError(false);
    remove.mutate(note.id, {
      onSuccess: () => onDeleted(),
      onError: () => setError(true),
    });
  }

  return (
    <ConfirmDialog
      title={t("notes.deleteTitle")}
      body={
        note.title !== null && note.title.trim() !== ""
          ? t("notes.deleteBodyTitled", { title: note.title })
          : t("notes.deleteBody")
      }
      headingClassName={FORM_HEADING_CLASS}
      badge={<ConfirmBadge icon="trash" />}
      closeLabel={t("notes.closeLabel")}
      openerId={openerId}
      busy={busy}
      guardBusy
      onClose={onCancel}
      refusal={escapeRefusal}
      cancelRef={cancelRef as RefObject<HTMLButtonElement | null>}
      scrimTestId="modal-scrim-delete-note"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
    >
      {error && (
        <ErrorLine
          message={t("notes.deleteError")}
          retryLabel={t("notes.retry")}
          onRetry={confirm}
        />
      )}
      <ConfirmFooter
        busy={busy}
        confirmTitle={t("notes.deleteTitle")}
        busyLabel={t("notes.deleteBusy")}
        confirmLabel={t("notes.deleteConfirm")}
        cancelLabel={t("notes.cancel")}
        onCancel={onCancel}
        onConfirm={confirm}
        cancelRef={cancelRef as RefObject<HTMLButtonElement | null>}
      />
    </ConfirmDialog>
  );
}
/** The unsaved-changes confirm: switching notes with a dirty editor asks
 *  first, in the same alertdialog shell as the delete — the safe answer
 *  (keep writing) holds focus, the discard is the deliberate act. */
export function DiscardNoteDialog({
  openerId,
  onCancel,
  onConfirm,
}: {
  openerId: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const t = useTranslation();
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  return (
    <ConfirmDialog
      title={t("notes.discardTitle")}
      body={t("notes.discardBody")}
      headingClassName={FORM_HEADING_CLASS}
      badge={<ConfirmBadge icon="warning" />}
      closeLabel={t("notes.closeLabel")}
      openerId={openerId}
      busy={false}
      onClose={onCancel}
      cancelRef={cancelRef as RefObject<HTMLButtonElement | null>}
      scrimTestId="modal-scrim-discard-note"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
    >
      <ConfirmFooter
        busy={false}
        confirmTitle={t("notes.discardTitle")}
        busyLabel={t("notes.discardConfirm")}
        confirmLabel={t("notes.discardConfirm")}
        cancelLabel={t("notes.cancel")}
        onCancel={onCancel}
        onConfirm={onConfirm}
        cancelRef={cancelRef as RefObject<HTMLButtonElement | null>}
      />
    </ConfirmDialog>
  );
}