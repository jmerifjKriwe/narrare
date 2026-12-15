/**
 * The timeline dialog primitives, split out of timelineDialogs.tsx:
 * the modal shell, form fields and confirm chrome every event dialog
 * composes.
 */

import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
export { SERIF };
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";
import { Spinner as SharedSpinner } from "@shell/ui/spinner";
import { useModalKeys } from "@shell/ui/modalKeys";



/** The schema's bounds, mirrored on the inputs so the writer meets them
 *  before the wire does: the title's and the date label's width. */
export const TITLE_MAX = 500;


export const DATE_MAX = 200;


/** The loss-free error line with the retry that re-runs the very ask — the
 *  shelf quick menu's gentle error, inside the panel. */
export function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return (
    <div role="alert" className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 text-left">
      <div className="flex items-start gap-1.5">
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={14} />
        </span>
        <div className="flex-1">
          <p className="text-meta leading-tight text-foreground">{message}</p>
          <button
            type="button"
            onClick={onRetry}
            className={`mt-1 inline-flex min-h-6 items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("planning.crud.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}


const backdropRole = "presentation" as const;

/** The modal frame: the scrim, the panel, the shared keyboard discipline and
 *  the focus contract. `onDismiss` is the dialog's own guarded close (Escape
 *  and, when `scrimDismiss`, a press outside); focus lands on `focusRef` and
 *  returns to the opener on unmount. A destructive write that RETIRES its
 *  opener (a deleted row) sets `retiredRef`; the return then lands on
 *  `survivorFocusId` — the container that survives the write — instead of an
 *  opener that is gone, so focus never falls to the body. */
export function Modal({
  openerId,
  role,
  headingId,
  bodyId,
  onDismiss,
  scrimDismiss,
  focusRef,
  panelClassName,
  backdropTestId,
  survivorFocusId,
  retiredRef,
  suspended = false,
  refusal,
  children,
}: {
  openerId: string;
  role: "dialog" | "alertdialog";
  headingId: string;
  bodyId?: string;
  onDismiss: () => void;
  /** The dialog's own hold sentence while Escape refuses to close (#1024). */
  refusal?: string;
  scrimDismiss: boolean;
  focusRef: RefObject<HTMLElement | null>;
  panelClassName: string;
  /** The stable hook for this dialog's scrim — distinct per dialog so two
   *  simultaneously mounted modals (a confirm over a suspended edit) stay
   *  separable in tests. */
  backdropTestId: string;
  survivorFocusId?: string;
  retiredRef?: RefObject<boolean>;
  /** A confirm stands over this dialog: keep its state, stand its trap
   *  down, hide it from the pointer and the reader until it leads again. */
  suspended?: boolean;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const escapeNotice = useModalKeys(panelRef, onDismiss, {
    enabled: !suspended,
    ...(refusal !== undefined ? { refusal } : {}),
  });
  // The landing: focus on mount, and again whenever a standing confirm
  // hands the keyboard back.
  useEffect(() => {
    if (suspended) return;
    focusRef.current?.focus();
  }, [suspended, focusRef]);
  // The return: focus goes back to the opener when the dialog unmounts —
  // to the survivor instead when the write retired the opener.
  useEffect(() => {
    return () => {
      const retired = retiredRef?.current === true;
      const id = retired && survivorFocusId !== undefined ? survivorFocusId : openerId;
      document.getElementById(id)?.focus();
    };
  }, [openerId, survivorFocusId, retiredRef]);
  return (
    <div
      aria-hidden={suspended || undefined}
      data-testid={backdropTestId}
      role={backdropRole}
      className={`fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain] ${suspended ? "pointer-events-none" : ""}`}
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
        inert={suspended || undefined}
        className={`${panelClassName} [overscroll-behavior:contain]`}
      >
        {escapeNotice}
        {children}
      </div>
    </div>
  );
}


/** The form panel's header: the serif heading and the cross that closes
 *  (honestly unavailable while busy or dirty). */
export function FormHeader({
  headingId,
  title,
  busy,
  dirty,
  onClose,
}: {
  headingId: string;
  title: string;
  busy: boolean;
  dirty: boolean;
  onClose: () => void;
}) {
  const t = useTranslation();
  const held = busy || dirty;
  return (
    <div className="flex items-start justify-between gap-2">
      <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
        {title}
      </h2>
      <button
        type="button"
        disabled={held}
        aria-label={t("planning.crud.close")}
        onClick={onClose}
        className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`}
      >
        <Icon name="cross" size={14} />
      </button>
    </div>
  );
}


/** The form panel's footer: Abbrechen and the busy save — the edit
 *  speaks the draft's „Änderungen speichern", the create its plain word. */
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
      <button
        type="button"
        disabled={busy}
        onClick={onClose}
        className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
      >
        {t("planning.crud.cancel")}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={onSave}
        className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {busy && <SharedSpinner />}
        {busy ? t("planning.crud.busy") : saveLabel}
      </button>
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


/** The panels keep to the viewport — the writing family's NewBookDialog
 *  answer: never taller than the scrim's box (100vh minus its p-4), the
 *  overflow scrolling inside the frame on a short screen. */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";


export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay";


/** The confirm family's footer: the safe answer first (primary), the
 *  destructive answer beside it with the consequence on its own title. */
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
    <div className="flex items-center justify-center gap-2 pt-1">
      <button
        type="button"
        ref={cancelRef}
        disabled={busy}
        onClick={onCancel}
        className={`rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {t("planning.crud.cancel")}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={onConfirm}
        title={confirmTitle}
        className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {busy && <SharedSpinner />}
        {busy ? busyLabel : confirmLabel}
      </button>
    </div>
  );
}


/** The confirm family's icon badge — the destructive mark in its calm ring. */
export function ConfirmBadge({ icon }: { icon: Parameters<typeof Icon>[0]["name"] }) {
  return (
    <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger">
      <Icon name={icon} size={17} />
    </div>
  );
}
