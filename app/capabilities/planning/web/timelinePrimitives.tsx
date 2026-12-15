/**
 * The timeline dialog primitives, split out of timelineDialogs.tsx:
 * the form fields and confirm chrome every event dialog composes. The
 * modal shell itself is the shared Dialog (web/ui/dialog); these faces
 * ride it as slot content.
 */

import type { ReactNode, RefObject } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { ErrorLine as SharedErrorLine } from "@shell/ui/feedback";
import { ConfirmFooter as SharedConfirmFooter, FORM_HEADING_CLASS, FORM_PANEL, FormDialog as SharedFormDialog, formCrossClassName as sharedFormCrossClassName } from "@shell/ui/dialog";

export { CONFIRM_PANEL, ConfirmBadge, FORM_HEADING_CLASS, FORM_PANEL } from "@shell/ui/dialog";
import { Button } from "@shell/ui/button";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";



/** The schema's bounds, mirrored on the inputs so the writer meets them
 *  before the wire does: the title's and the date label's width. */
export const TITLE_MAX = 500;


export const DATE_MAX = 200;


/** The loss-free error line with the retry that re-runs the very ask — the
 *  shelf quick menu's gentle error, inside the panel. */
export function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return <SharedErrorLine message={message} retryLabel={t("planning.crud.retry")} onRetry={onRetry} tall />;
}



export function formCrossClassName(held: boolean): string {
  return sharedFormCrossClassName(held, true);
}

/** The form panel's footer: Abbrechen and the busy save — the edit
 *  speaks the draft's „Änderungen speichern", the create its plain word.
 *  The pair rides the shared Button at one rung. Measured bespoke
 *  height (tokens): text-meta line 0.75rem x 1.42 = 17.04px + py-1.5
 *  12px = 29.04px borderless; the bordered cancel +2px -> footer row
 *  31.04px. Nearest rung sm (32px, delta ~1px on the row; the
 *  borderless save overshoots +2.96px on that rung — the mixed-border
 *  reading spec §3(a) sanctions). Labels and gating unchanged. */
export function FormFooter({
  busy,
  saveLabel,
  onClose,
  onSave,
}: {
  busy: boolean;
  saveLabel: string;
  onClose: () => void;
  onSave: () => void;
}) {
  const t = useTranslation();
  return (
    <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
      <Button variant="secondary" size="sm" disabled={busy} onClick={onClose}>
        {t("planning.crud.cancel")}
      </Button>
      <Button variant="primary" size="sm" busy={busy} busyLabel={t("planning.crud.busy")} onClick={onSave}>
        {saveLabel}
      </Button>
    </div>
  );
}

/**
 * The free-text name editor (the draft's chips box): the input commits a
 * chip on Enter, a comma or a blur — the draft's comma-separated way of
 * typing works unchanged — and each chip carries its own remove control.
 * A name already standing is not doubled; an empty trim commits nothing.
 * The pending draft rides the FORM's state (`namesDraft`), not a local
 * one, so a typed-but-uncommitted name holds the close paths like any
 * other answer in progress — Escape no longer discards it silently.
 */
export function NamesEditor({
  names,
  draft,
  onDraftChange,
  onChange,
}: {
  names: readonly string[];
  draft: string;
  onDraftChange: (draft: string) => void;
  onChange: (names: string[]) => void;
}) {
  const t = useTranslation();

  function commit() {
    const name = draft.trim();
    onDraftChange("");
    if (name === "" || names.includes(name)) return;
    onChange([...names, name]);
  }

  return (
    <div>
      <div className="flex flex-wrap gap-1.5 pb-0.5">
        {names.map((name) => (
          <span
            key={name}
            className="inline-flex items-center gap-1 rounded-[var(--radius-control)] bg-secondary/15 px-2 py-0.5 text-meta text-foreground"
          >
            {name}
            <button
              type="button"
              aria-label={t("planning.crud.removeName", { name })}
              onClick={() => onChange(names.filter((standing) => standing !== name))}
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-control)] text-muted transition-colors hover:text-danger ${FOCUS}`}
            >
              <Icon name="cross" size={12} />
            </button>
          </span>
        ))}
      </div>
      <Input
        type="text"
        value={draft}
        aria-label={t("planning.crud.namesLabel")}
        hint={t("planning.crud.namesHint")}
        onChange={(event) => onDraftChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === ",") {
            event.preventDefault();
            commit();
          }
        }}
        onBlur={commit}
      />
    </div>
  );
}




/** The confirm family's footer: the safe answer first (primary), the
 *  destructive answer beside it with the consequence on its own title.
 *  The pair rides the shared Button at the same measured rung as the
 *  form pair (bespoke row 31.04px -> sm 32px): the safe answer keeps
 *  the primary face it always wore, the destructive answer the
 *  destructive variant, and the busy word swaps through `busyLabel`. */
export function ConfirmFooter({
  busy,
  confirmTitle,
  busyLabel,
  confirmLabel,
  onCancel,
  onConfirm,
  cancelRef,
}: {
  busy: boolean;
  confirmTitle: string;
  busyLabel: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
  cancelRef: RefObject<HTMLButtonElement | null>;
}) {
  const t = useTranslation();
  return (
    <SharedConfirmFooter
      busy={busy}
      confirmTitle={confirmTitle}
      busyLabel={busyLabel}
      confirmLabel={confirmLabel}
      cancelLabel={t("planning.crud.cancel")}
      onCancel={onCancel}
      onConfirm={onConfirm}
      cancelRef={cancelRef}
    />
  );
}

/** The planning form dialog: the shared FormDialog at the planning
 *  family's own measures — its serif heading, its close word and the
 *  form panel with the overscroll gain. The scrim measure and the
 *  suspension stay the caller's, as the event dialogs spell them. */
export function PlanningFormDialog({
  title,
  held,
  crossClassName,
  openerId,
  onClose,
  refusal,
  initialFocusRef,
  scrimTestId,
  suspended,
  survivorFocusId,
  retiredRef,
  children,
}: {
  title: string;
  held: boolean;
  crossClassName: string;
  openerId: string;
  onClose: () => void;
  refusal?: string | undefined;
  initialFocusRef: RefObject<HTMLElement | null>;
  scrimTestId?: string | undefined;
  suspended?: boolean | undefined;
  survivorFocusId?: string | undefined;
  retiredRef?: RefObject<boolean> | undefined;
  children: ReactNode;
}) {
  const t = useTranslation();
  return (
    <SharedFormDialog
      title={title}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("planning.crud.close")}
      held={held}
      crossClassName={crossClassName}
      openerId={openerId}
      onClose={onClose}
      refusal={refusal}
      initialFocusRef={initialFocusRef}
      scrimTestId={scrimTestId}
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
      suspended={suspended}
      survivorFocusId={survivorFocusId}
      retiredRef={retiredRef}
    >
      {children}
    </SharedFormDialog>
  );
}
