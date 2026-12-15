/**
 * The lore dock's passage dialogs (#1312) — the picker that attaches one
 * library passage to the targeted scene and the detach confirm that
 * removes only the link. Both ride the modal discipline the writing
 * dialogs speak (TreeDialogs): the picker is a chooser with the search
 * field focused first, Escape and the scrim close it while no write
 * runs, and a refusal keeps the answers with a loss-free error line and
 * its retry; the detach confirm is the destructive calm (role
 * alertdialog, focus on the safe answer, Escape cancels, the scrim does
 * NOT dismiss, the consequence named before it happens). The keyboard
 * discipline rides the shell's one home (@shell/ui/modalKeys, #895).
 *
 * This module owns its Modal, Spinner and ErrorLine locally (the
 * crudDialogs re-owning rule: a capability never imports another
 * capability's dialogs) on the shell's tokens, in the writing family's
 * geometry. Every mutation fires through the shell's query seam; a 409
 * on attach names the duplicate it is (the mutation carries the status)
 * and marks the row already-attached instead of crying outage. Every
 * close returns focus to the opener; a trigger the write retired (the
 * detached chip) is simply not focused, the shelf's own rule.
 *
 * The picker offers the library two ways in, one surface (the spec's two
 * entries): the semantic search across all documents (a hit attaches
 * directly) and the browse path (choose a document, attach from its
 * chunk list in position order). Already-attached passages are marked
 * in both, from the scene's current links plus any 409 the server just
 * answered in this open.
 */

import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";

import type { ScenePassage } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import {
  useAttachScenePassage,
  useDetachScenePassage,
  useDocumentChunksQuery,
  usePassageSearch,
} from "./writingQuery";
import { useDocumentsQuery } from "@shell/lib/query";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { useEscapeRefusal, useModalKeys } from "@shell/ui/modalKeys";

/** The chip and row excerpt budget: past 80 characters the visible text
 *  truncates with an ellipsis; the full passage stays on the chip's
 *  tooltip and accessible label. One home so card and dialogs agree. */
export function passageExcerpt(text: string): string {
  return text.length <= 80 ? text : text.slice(0, 80) + "…";
}

/** The shell's busy face (the quick menu's spinner): a ring with one
 *  transparent quarter, turning. No glyph — the motion is the mark. */
function Spinner({ tone = "primary" }: { tone?: "primary" | "danger" | "muted" }) {
  const ring =
    tone === "danger"
      ? "border-danger"
      : tone === "muted"
        ? "border-muted"
        : "border-primary-foreground";
  return (
    <span
      aria-hidden="true"
      className={`h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-t-transparent ${ring}`}
    />
  );
}

/** The loss-free error line with the retry that re-runs the very ask. */
function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return (
    <div
      role="alert"
      className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 text-left"
    >
      <div className="flex items-start gap-1.5">
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={14} />
        </span>
        <div className="flex-1">
          <p className="text-meta leading-tight text-foreground">{message}</p>
          <button
            type="button"
            onClick={onRetry}
            className={`mt-1 inline-flex items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("writing.shelf.error.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}

/** The modal frame: the scrim, the panel, the shared keyboard discipline
 *  and the focus contract. `onDismiss` is the dialog's own guarded close
 *  (Escape and, when `scrimDismiss`, a press outside); focus lands on
 *  `focusRef` and returns to the opener on unmount. `refusal` is the
 *  dialog's own hold sentence while a write runs (#1024). */
function Modal({
  openerId,
  role,
  headingId,
  bodyId,
  onDismiss,
  refusal,
  scrimDismiss,
  focusRef,
  panelClassName,
  children,
}: {
  openerId: string;
  role: "dialog" | "alertdialog";
  headingId: string;
  bodyId?: string;
  onDismiss: () => void;
  refusal?: string;
  scrimDismiss: boolean;
  focusRef: RefObject<HTMLElement | null>;
  panelClassName: string;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const escapeNotice = useModalKeys(panelRef, onDismiss, { ...(refusal !== undefined ? { refusal } : {}) });
  useEffect(() => {
    focusRef.current?.focus();
    return () => {
      document.getElementById(openerId)?.focus();
    };
  }, [openerId, focusRef]);
  return (
    <div
      role="presentation"
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px]"
      onMouseDown={(event) => {
        if (scrimDismiss && event.target === event.currentTarget) onDismiss();
      }}
    >
      <div
        ref={panelRef}
        role={role}
        aria-modal="true"
        aria-labelledby={headingId}
        aria-describedby={bodyId}
        className={panelClassName}
      >
        {escapeNotice}
        {children}
      </div>
    </div>
  );
}

/** One picker row: the document title and the passage excerpt, with the
 *  attach door — or the already-attached mark where the scene already
 *  carries this passage. */
function PassageRow({
  testId,
  title,
  text,
  attached,
  busy,
  onAttach,
}: {
  testId: string;
  title: string;
  text: string;
  attached: boolean;
  busy: boolean;
  onAttach: () => void;
}) {
  const t = useTranslation();
  return (
    <li
      data-testid={testId}
      className="flex items-start justify-between gap-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-2"
    >
      <div className="min-w-0">
        <p className="truncate text-meta font-semibold text-foreground">{title}</p>
        <p className="text-eyebrow leading-snug text-muted">{passageExcerpt(text)}</p>
      </div>
      {attached ? (
        <span className="shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 text-eyebrow font-medium text-muted">
          {t("writing.loreDock.passageAlreadyAttached")}
        </span>
      ) : null}
      <button
        type="button"
        disabled={busy || attached}
        onClick={onAttach}
        className={`shrink-0 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2 py-1 text-eyebrow font-medium text-foreground transition-colors hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
      >
        {t("writing.loreDock.attachSource")}
      </button>
    </li>
  );
}

/** The picker — one surface, two entries: search the whole library (a
 *  hit attaches directly) or browse a document's passages in order. A
 *  landed attach closes the picker; the card's refetch draws the chip. */
export function PassagePickerDialog({
  sceneId,
  attachedChunkIds,
  openerId,
  onClose,
}: {
  sceneId: string;
  attachedChunkIds: readonly string[];
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const [query, setQuery] = useState("");
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [lastChunkId, setLastChunkId] = useState<string | null>(null);
  // Chunks the server just refused as duplicates in this open: the 409
  // marks the row here even before the card's refetch redraws the set.
  const [refusedChunks, setRefusedChunks] = useState<ReadonlySet<string>>(new Set());
  const hits = usePassageSearch(query);
  const documents = useDocumentsQuery();
  const chunks = useDocumentChunksQuery(selectedDocumentId);
  const attach = useAttachScenePassage(sceneId);
  const busy = attach.isPending;
  const escapeRefusal = useEscapeRefusal(busy, false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();
  const searchId = useId();

  const attached = new Set([...attachedChunkIds, ...refusedChunks]);

  function attachChunk(chunkId: string) {
    setError(false);
    setLastChunkId(chunkId);
    attach.mutate(
      { chunkId },
      {
        onSuccess: onClose,
        onError: (err) => {
          if ((err as { status?: number }).status === 409) {
            setRefusedChunks((prev) => new Set(prev).add(chunkId));
          } else {
            setError(true);
          }
        },
      },
    );
  }

  const selectedDocument = documents.data?.find((doc) => doc.id === selectedDocumentId);

  return (
    <Modal
      openerId={openerId}
      role="dialog"
      headingId={headingId}
      onDismiss={() => {
        if (!busy) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      focusRef={searchRef}
      panelClassName="max-h-[85vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("writing.loreDock.pickPassageTitle")}
        </h2>
        <button
          type="button"
          disabled={busy}
          aria-label={t("writing.workspace.crud.close")}
          onClick={onClose}
          className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
        >
          <Icon name="cross" size={14} />
        </button>
      </div>

      <div>
        <label htmlFor={searchId} className="mb-1 block text-meta font-medium text-foreground">
          {t("writing.loreDock.passageSearchLabel")}
        </label>
        <input
          id={searchId}
          ref={searchRef}
          type="text"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className={`w-full rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1.5 text-body text-foreground ${FOCUS}`}
        />
      </div>

      {hits.isError && (
        <ErrorLine
          message={t("writing.loreDock.passageFailed")}
          onRetry={() => void hits.refetch()}
        />
      )}
      {hits.data !== undefined && hits.data.length > 0 && (
        <ul className="space-y-1.5">
          {hits.data.map((hit) => (
            <PassageRow
              key={hit.chunk_id}
              testId="passage-hit"
              title={hit.document_title}
              text={hit.text}
              attached={attached.has(hit.chunk_id)}
              busy={busy}
              onAttach={() => attachChunk(hit.chunk_id)}
            />
          ))}
        </ul>
      )}

      <div className="space-y-1.5 border-t border-rule pt-3">
        <span className="block text-meta font-semibold text-foreground">
          {t("writing.loreDock.passageBrowseDocuments")}
        </span>
        {documents.isPending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("writing.loreDock.loading")}
          </p>
        ) : documents.isError ? (
          <ErrorLine
            message={t("writing.loreDock.passageFailed")}
            onRetry={() => void documents.refetch()}
          />
        ) : (documents.data?.length ?? 0) === 0 ? (
          <p className="text-meta text-muted">{t("writing.loreDock.passageNoDocuments")}</p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {documents.data?.map((doc) => (
              <button
                key={doc.id}
                type="button"
                aria-pressed={selectedDocumentId === doc.id}
                onClick={() => setSelectedDocumentId(doc.id)}
                className={`max-w-full truncate rounded-full px-2.5 py-1 text-eyebrow font-medium transition-colors ${FOCUS} ${
                  selectedDocumentId === doc.id
                    ? "bg-primary text-primary-foreground"
                    : "bg-surface-container-high text-foreground hover:bg-surface-container-highest"
                }`}
              >
                {doc.title}
              </button>
            ))}
          </div>
        )}

        {selectedDocumentId !== null &&
          (chunks.isPending ? (
            <p role="status" className="py-1 text-center text-meta text-muted">
              {t("writing.loreDock.loading")}
            </p>
          ) : chunks.isError ? (
            <ErrorLine
              message={t("writing.loreDock.passageFailed")}
              onRetry={() => void chunks.refetch()}
            />
          ) : (chunks.data?.length ?? 0) === 0 ? (
            <p className="text-meta text-muted">{t("writing.loreDock.passageNoChunks")}</p>
          ) : (
            <ul className="space-y-1.5">
              {chunks.data?.map((chunk) => (
                <PassageRow
                  key={chunk.id}
                  testId="passage-chunk"
                  title={selectedDocument?.title ?? ""}
                  text={chunk.text}
                  attached={attached.has(chunk.id)}
                  busy={busy}
                  onAttach={() => attachChunk(chunk.id)}
                />
              ))}
            </ul>
          ))}
      </div>

      {error && (
        <ErrorLine
          message={t("writing.loreDock.passageFailed")}
          onRetry={() => {
            if (lastChunkId !== null) attachChunk(lastChunkId);
          }}
        />
      )}
    </Modal>
  );
}

/** The detach confirm — the loss named before it happens: only the link
 *  goes, the passage itself stays in the library. The safe answer is
 *  focused; the scrim does not dismiss. */
export function DetachPassageDialog({
  sceneId,
  sceneLabel,
  passage,
  openerId,
  onClose,
}: {
  sceneId: string;
  /** The scene's written-out label (its code and chapter/scene words),
   *  threaded from the dock face — the confirm names both sides of the
   *  link it removes, never the raw scene id. */
  sceneLabel: string;
  passage: ScenePassage;
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const [error, setError] = useState(false);
  const detach = useDetachScenePassage(sceneId);
  const busy = detach.isPending;
  const escapeRefusal = useEscapeRefusal(busy, false);
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  function confirm() {
    setError(false);
    detach.mutate(
      { passageId: passage.id },
      { onSuccess: onClose, onError: () => setError(true) },
    );
  }

  return (
    <Modal
      openerId={openerId}
      role="alertdialog"
      headingId={headingId}
      bodyId={bodyId}
      onDismiss={() => {
        if (!busy) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss={false}
      focusRef={cancelRef}
      panelClassName="w-full max-w-xs space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay"
    >
      <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger">
        <Icon name="trash" size={17} />
      </div>
      <div>
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("writing.loreDock.passageDetachTitle")}
        </h2>
        <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
          {t("writing.loreDock.passageDetachBody", {
            title: passage.document_title,
            scene: sceneLabel,
          })}
        </p>
        <p className="mt-1 text-meta leading-snug text-foreground">
          {passageExcerpt(passage.text)}
        </p>
      </div>
      {error && (
        <ErrorLine message={t("writing.loreDock.passageFailed")} onRetry={confirm} />
      )}
      <div className="flex items-center justify-center gap-2 pt-1">
        <button
          type="button"
          ref={cancelRef}
          disabled={busy}
          onClick={onClose}
          className={`rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          {t("writing.workspace.crud.cancel")}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={confirm}
          className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          {busy && <Spinner tone="danger" />}
          {t("writing.loreDock.passageDetachConfirm")}
        </button>
      </div>
    </Modal>
  );
}