/**
 * The document dialogs, split out of crudDialogs.tsx: the delete confirm
 * over the dialog primitives.
 */

import { useRef, useState } from "react";
import type { KnowledgeDocument } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { useDeleteDocument } from "./knowledgeQuery";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import {
  KnowledgeDeleteConfirm,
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
    <KnowledgeDeleteConfirm
      title={t("knowledge.sources.deleteTitle")}
      body={t("knowledge.sources.deleteBody", { title: document.title, count: document.chunk_count })}
      confirmTitle={t("knowledge.sources.deleteNote")}
      openerId={openerId}
      busy={busy}
      error={error}
      onClose={onClose}
      refusal={escapeRefusal}
      cancelRef={cancelRef}
      survivorFocusId={fallbackFocusId}
      retiredRef={retiredRef}
      onConfirm={confirm}
    />
  );
}
