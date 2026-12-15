/**
 * The stage-remap dialog, split out of storyboardDialogs.tsx.
 */

import { useEffect, useId, useRef, useState } from "react";
import type { RemapRead, StoryboardChapter } from "@shell/lib/api/client";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { useRemapStoryboard } from "./planningQuery";
import { FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Spinner } from "@shell/ui/spinner";
import { ErrorLine, FormHeader, Modal, REMAP_PANEL } from "./storyboardPrimitives";


// --- The remap dialog -------------------------------------------------------

/** The remap's chapter move in words: the chapter's number, the stage it
 *  stands in, the one the target suggests — both through the i18n key the
 *  server's own registry names. */
export function stageLabel(t: ReturnType<typeof useTranslation>, key: string): string {
  return t(`storyboard.stage.${key}` as MessageKey);
}


/**
 * The structure change, both steps: the preview the open asks for
 * (nothing written), the confirm the writer's answer applies (the
 * assignments plus the novel setting, exactly the previewed mapping). A
 * 422 that names an unknown structure id gets the API's refusal face —
 * the switcher outside never bricks.
 */
export function RemapDialog({
  novelId,
  structureId,
  structureLabel,
  chapters,
  openerId,
  onClose,
  onApplied,
}: {
  novelId: string;
  structureId: string;
  structureLabel: string;
  chapters: readonly StoryboardChapter[];
  openerId: string;
  onClose: () => void;
  /** The confirm landed: the caller folds its pending selection. */
  onApplied: () => void;
}) {
  const t = useTranslation();
  const [preview, setPreview] = useState<RemapRead | null>(null);
  const [failed, setFailed] = useState<{ status?: number } | null>(null);
  // Which step a failure belongs to: a failed CONFIRM must retry as the
  // confirm (the mode-preserving retry the dock's save speaks) — falling
  // back to a fresh preview would quietly drop the writer's answer.
  const [failedConfirm, setFailedConfirm] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const remap = useRemapStoryboard(novelId);

  const positionById = new Map(chapters.map((chapter) => [chapter.chapter_id, chapter.position]));
  const headingId = useId();
  const bodyId = useId();
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const ranRef = useRef(false);

  function run(confirm: boolean) {
    setFailed(null);
    remap.mutate(
      { structureId, confirm },
      {
        onSuccess: (answer) => {
          if (confirm) {
            onApplied();
            onClose();
          } else {
            setPreview(answer);
          }
        },
        onError: (error) => {
          setFailedConfirm(confirm);
          const status = (error as { status?: number }).status;
          setFailed(status !== undefined ? { status } : {});
        },
      },
    );
  }

  // The preview asks once on mount — the dialog IS the preview step, and
  // a re-render of it must never re-ask (the ref holds the once).
  // biome-ignore lint/correctness/useExhaustiveDependencies: the mount is the deliberate once-ask — the preview runs when the dialog opens, never on every render of it.
  useEffect(() => {
    if (ranRef.current) return;
    ranRef.current = true;
    run(false);
  }, []);

  const busy = remap.isPending;
  const unknownStructure = failed?.status === 422;
  const escapeRefusal = useEscapeRefusal(busy, false);

  return (
    <Modal
      openerId={openerId}
      role="dialog"
      headingId={headingId}
      bodyId={bodyId}
      onDismiss={() => {
        if (!busy) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      focusRef={closeRef}
      panelClassName={REMAP_PANEL}
      scrimTestId="modal-scrim-remap"
    >
      <FormHeader
        headingId={headingId}
        title={t("planning.storyboard.remapDialogTitle")}
        busy={busy}
        dirty={false}
        onClose={onClose}
      />
      <p id={bodyId} className="text-meta leading-snug text-muted">
        {structureLabel} · {t("planning.storyboard.remapDialogBody")}
      </p>
      {preview === null && failed === null && (
        <p role="status" className="text-meta text-muted">
          {t("planning.storyboard.loading")}
        </p>
      )}
      {preview !== null && (
        <ul className="max-h-64 space-y-1 overflow-y-auto rounded-[var(--radius-control)] border border-rule bg-surface-container-low p-2.5">
          {preview.mapping.map((entry) => {
            // A chapter the board cannot name (its row raced away between
            // the read and the preview) keeps its move — the stages are
            // the mapping's own fact — without a number that would name
            // the wrong chapter.
            const position = positionById.get(entry.chapter_id);
            return (
              <li key={entry.chapter_id} className="flex items-center gap-1.5 text-meta text-foreground">
                <span className="shrink-0 text-muted">
                  <Icon name="arrowRight" size={12} />
                </span>
                {position === undefined
                  ? t("planning.storyboard.remapMoveUnnumbered", {
                      from: stageLabel(t, entry.from_stage),
                      to: stageLabel(t, entry.to_stage),
                    })
                  : t("planning.storyboard.remapMove", {
                      position: position + 1,
                      from: stageLabel(t, entry.from_stage),
                      to: stageLabel(t, entry.to_stage),
                    })}
              </li>
            );
          })}
        </ul>
      )}
      {unknownStructure && (
        <p role="alert" className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 text-meta leading-snug text-foreground">
          {t("planning.storyboard.remapUnknownStructure")}
        </p>
      )}
      {failed !== null && !unknownStructure && (
        <ErrorLine message={t("planning.storyboard.remapError")} onRetry={() => run(failedConfirm)} />
      )}
      <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
        <button
          type="button"
          ref={closeRef}
          disabled={busy}
          onClick={onClose}
          className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
        >
          {t("planning.crud.cancel")}
        </button>
        <button
          type="button"
          disabled={busy || preview === null}
          onClick={() => {
            setConfirming(true);
            run(true);
          }}
          className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${
            busy || preview === null ? "cursor-not-allowed opacity-60" : ""
          }`}
        >
          {busy && confirming && <Spinner />}
          {busy && confirming ? t("planning.storyboard.remapBusy") : t("planning.storyboard.remapConfirm")}
        </button>
      </div>
    </Modal>
  );
}
