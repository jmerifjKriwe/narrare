/**
 * The scene link dialog, split out of storyboardDialogs.tsx.
 */

import { useId, useRef } from "react";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { Dialog } from "@shell/ui/dialog";
import { FORM_HEADING_CLASS, FORM_PANEL, formCrossClassName } from "./storyboardPrimitives";


// --- The link picker -------------------------------------------------------

/** One pickable entry: the id the link writes and the label the writer
 *  reads (a manuscript title for a scene, the plan's title for a plan). */
export interface LinkDialogOption {
  id: string;
  label: string;
}


/**
 * The drill-in's link picker, both directions: a planned-only entry picks a
 * written scene, an unplanned scene picks a plan. It writes nothing — the
 * pick lands in the dock's working copy and the aggregate PUT is the save.
 * The dialog mirrors the scene edit's shell (focus on the safe door, Escape
 * closes, focus returns to the opener); an empty chapter names itself
 * instead of standing an empty list.
 */
export function LinkDialog({
  titleKey,
  emptyKey,
  options,
  onPick,
  onClose,
  openerId,
  returnFocusId,
}: {
  titleKey: MessageKey;
  emptyKey: MessageKey;
  options: readonly LinkDialogOption[];
  onPick: (id: string) => void;
  onClose: () => void;
  openerId: string;
  /** The pick changes the row's shape and unmounts the opener; the caller
   *  names a stable control behind it. `null` is the cancelled pick. */
  returnFocusId?: (pickedId: string | null) => string | null;
}) {
  const t = useTranslation();
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const pickedRef = useRef<string | null>(null);
  const headingId = useId();

  return (
    <Dialog
      title={t(titleKey)}
      headingId={headingId}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("planning.crud.close")}
      crossClassName={formCrossClassName(false)}
      openerId={openerId}
      onClose={onClose}
      scrimDismiss
      initialFocusRef={closeRef}
      landingScroll
      scrimTestId="modal-scrim-link"
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
      returnFocusId={() => returnFocusId?.(pickedRef.current) ?? null}
    >
      {options.length === 0 ? (
        <p className="text-meta leading-snug text-muted">{t(emptyKey)}</p>
      ) : (
        <ul className="flex max-h-64 flex-col gap-1 overflow-y-auto">
          {options.map((option) => (
            <li key={option.id}>
              <button
                type="button"
                onClick={() => {
                  pickedRef.current = option.id;
                  onPick(option.id);
                  onClose();
                }}
                className={`w-full rounded-[var(--radius-control)] border border-rule bg-card px-2.5 py-1.5 text-left text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
              >
                {option.label}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
        <button
          type="button"
          ref={closeRef}
          onClick={onClose}
          className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS}`}
        >
          {t("planning.crud.cancel")}
        </button>
      </div>
    </Dialog>
  );
}
