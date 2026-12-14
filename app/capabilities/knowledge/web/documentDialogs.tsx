/**
 * The document dialogs, split out of crudDialogs.tsx: the delete confirm
 * over the dialog primitives.
 */

import { useId, useRef, useState } from "react";
import type { KnowledgeDocument } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { useDeleteDocument } from "./knowledgeQuery";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Dialog } from "@shell/ui/dialog";
import {
  CONFIRM_PANEL,
  FORM_HEADING_CLASS,
  ConfirmBadge,
  ConfirmFooter,
  ErrorLine,
} from "./dialogPrimitives";

// --- The document delete (W5 Task 6 — the sources archive) ------------------

/**
 * The sources archive's destructive confirm: the document and its chunks
 * go together (the foreign key cascades — search cannot find the text
 * again), and the body names that consequence before it happens. The
 * write rides `useDeleteDocument`, whose invalidation refetches the
 * archive's list; the deleted row retires its opener, so focus lands on
 * the page root that survives (the entity delete's own rule).
 */
export function DeleteDocumentDialog({
  document,
  openerId,
  onClose,
  fallbackFocusId = "sources-page",
}: {
  document: KnowledgeDocument;
  openerId: string;
  onClose: () => void;
  /** The container that survives the delete, for focus when the opener goes. */
  fallbackFocusId?: string;
}) {
  const t = useTranslation();
  const [error, setError] = useState(false);
  const remove = useDeleteDocument();
  const busy = remove.isPending;
  // A running write outranks Escape with its own sentence (#1024).
  const escapeRefusal = useEscapeRefusal(busy, false);

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const retiredRef = useRef(false);
  const headingId = useId();
  const bodyId = useId();

  function confirm() {
    setError(false);
    remove.mutate(document.id, {
      onSuccess: () => {
        retiredRef.current = true;
        onClose();
      },
      onError: () => setError(true),
    });
  }

  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={FORM_HEADING_CLASS}>
            {t("knowledge.sources.deleteTitle")}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {t("knowledge.sources.deleteBody", { title: document.title, count: document.chunk_count })}
          </p>
        </div>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={<ConfirmBadge icon="trash" />}
      showCloseButton={false}
      closeLabel={t("knowledge.crud.close")}
      role="alertdialog"
      openerId={openerId}
      onClose={() => {
        if (!busy) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss={false}
      initialFocusRef={cancelRef}
      scrimTestId="modal-scrim"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
      survivorFocusId={fallbackFocusId}
      retiredRef={retiredRef}
    >
      {error && <ErrorLine message={t("knowledge.crud.deleteError")} onRetry={confirm} />}
      <ConfirmFooter
        busy={busy}
        confirmTitle={t("knowledge.sources.deleteNote")}
        busyLabel={t("knowledge.crud.deleteBusy")}
        confirmLabel={t("knowledge.crud.deleteConfirm")}
        onCancel={onClose}
        onConfirm={confirm}
        cancelRef={cancelRef}
      />
    </Dialog>
  );
}
