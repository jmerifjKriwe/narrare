/**
 * The storyboard dialog primitives, split out of storyboardDialogs.tsx:
 * the modal shell, form chrome and panel constants every dialog
 * composes.
 */

import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { useModalKeys } from "@shell/ui/modalKeys";


/** The brand serif, the BookCover pattern: one stack, read from the token. */
export const SERIF = "[font-family:var(--font-serif)]";


/** The schema's bounds, mirrored on the input so the writer meets them
 *  before the wire does: the scene title's width. */
export const TITLE_MAX = 200;


export const INPUT =
  "w-full rounded border border-border bg-surface-container-low px-2.5 py-1.5 text-body text-foreground";


/** The scene lifecycle's three states, the UI's mirror of the server's
 *  own tuple — the select offers nothing the PUT would refuse. */
export const SCENE_STATUSES = ["planned", "in_progress", "complete"] as const;


/** The shell's busy face (the quick menu's spinner): a ring with one
 *  transparent quarter, turning. No glyph — the motion is the mark. */
export function Spinner({ tone = "primary" }: { tone?: "primary" | "danger" }) {
  const ring = tone === "danger" ? "border-danger" : "border-primary-foreground";
  return (
    <span aria-hidden="true" className={`h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-t-transparent ${ring}`} />
  );
}


/** The loss-free error line with the retry that re-runs the very ask — the
 *  shelf quick menu's gentle error, inside the panel. */
export function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return (
    <div role="alert" className="rounded-lg border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 text-left">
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
            {t("planning.storyboard.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}


const scrimRole = "presentation" as const;

/** The modal frame: the scrim, the panel, the shared keyboard discipline and
 *  the focus contract. `onDismiss` is the dialog's own guarded close (Escape
 *  and, when `scrimDismiss`, a press outside); focus lands on `focusRef` and
 *  returns to the opener on unmount. */
export function Modal({
  openerId,
  returnFocusId,
  role,
  headingId,
  bodyId,
  onDismiss,
  refusal,
  scrimDismiss,
  focusRef,
  panelClassName,
  scrimTestId,
  children,
}: {
  openerId: string;
  /** A stable target when the opener unmounts with the dialog (the link
   *  picker's row changes shape on a pick); absent restores to the opener. */
  returnFocusId?: () => string | null;
  role: "dialog" | "alertdialog";
  headingId: string;
  bodyId?: string;
  onDismiss: () => void;
  /** The dialog's own hold sentence while Escape refuses to close (#1024). */
  refusal?: string;
  scrimDismiss: boolean;
  focusRef: RefObject<HTMLElement | null>;
  panelClassName: string;
  /** The stable hook for this dialog's scrim — distinct per dialog so a
   *  mounted sibling can never share the same test id. */
  scrimTestId: string;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const returnFocusRef = useRef(returnFocusId);
  returnFocusRef.current = returnFocusId;
  const escapeNotice = useModalKeys(panelRef, onDismiss, {
    enabled: true,
    ...(refusal !== undefined ? { refusal } : {}),
  });
  useEffect(() => {
    focusRef.current?.focus();
  }, [focusRef]);
  useEffect(() => {
    return () => {
      document.getElementById(returnFocusRef.current?.() ?? openerId)?.focus();
    };
  }, [openerId]);
  return (
    <div
      data-testid={scrimTestId}
      role={scrimRole}
      className={`fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px]`}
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
        className={`rounded p-0.5 text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`}
      >
        <Icon name="cross" size={14} />
      </button>
    </div>
  );
}


/** The panels' viewport law, the writing family's NewBookDialog answer:
 *  never taller than the scrim's box (100vh minus its p-4), the overflow
 *  scrolling inside the frame on a short screen. */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-lg border border-border bg-panel p-5 shadow-overlay";


export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-lg border border-border bg-panel p-4 text-center shadow-overlay";


export const REMAP_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-md space-y-3 overflow-y-auto rounded-lg border border-border bg-panel p-5 shadow-overlay";
