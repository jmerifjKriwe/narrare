/**
 * The CRUD dialog primitives, split out of crudDialogs.tsx: the modal
 * shell, form fields, confirm chrome and shared constants every dialog
 * composes. Pure presentation over the translation seam.
 */

import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import type { Entity } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
export { SERIF };
import { Icon } from "@shell/ui/icons";
import { FieldShell, Input, inputFace } from "@shell/ui/input";
import { useModalKeys } from "@shell/ui/modalKeys";
import { Spinner as SharedSpinner } from "@shell/ui/spinner";

/** The schema's bounds, mirrored on the inputs so the writer meets them
 *  before the wire does: the name column's width, the relation type's cap. */
export const NAME_MAX = 200;

export const RELATION_TYPE_MAX = 80;

/** The shell's busy face: the shared spinner (Task 7) in the tone the
 *  button it rides speaks — primary ink on the primary door, danger on
 *  the destructive one. */
export function Spinner({ tone = "primary" }: { tone?: "primary" | "danger" }) {
  return (
    <span className={tone === "danger" ? "text-danger" : "text-primary-foreground"}>
      <SharedSpinner />
    </span>
  );
}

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
            {t("knowledge.crud.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}

/** The voice-loss note both loss doors name when a character's profile
 *  will not carry: the retype dialog (the profile goes with the
 *  speakerhood) and the merge dialog (a non-character survivor takes no
 *  profile). One danger line, two messages — the words stay each
 *  dialog's own catalog key. */
export function VoiceLossNote({
  messageKey,
}: {
  messageKey: "knowledge.crud.editRetypeVoiceNote" | "knowledge.crud.mergeVoiceNote";
}) {
  const t = useTranslation();
  return <p className="text-meta leading-snug text-danger">{t(messageKey)}</p>;
}

/** The modal frame: the scrim, the panel, the shared keyboard discipline and
 *  the focus contract. `onDismiss` is the dialog's own guarded close (Escape
 *  and, when `scrimDismiss`, a press outside); focus lands on `focusRef` and
 *  returns to the opener on unmount. A destructive write that RETIRES its
 *  opener (a deleted row, a folded dossier) sets `retiredRef`; the return then
 *  lands on `survivorFocusId` — the container that survives the write — instead
 *  of an opener that is gone, so focus never falls to the body. `refusal`
 *  is the edit's own hold sentence (dirty or busy): Escape then speaks it
 *  instead of swallowing the key (#1024). */
export function Modal({
  openerId,
  role,
  headingId,
  bodyId,
  onDismiss,
  refusal,
  scrimDismiss,
  focusRef,
  panelClassName,
  panelTestId,
  survivorFocusId,
  retiredRef,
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
  panelTestId?: string;
  survivorFocusId?: string;
  retiredRef?: RefObject<boolean>;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const escapeNotice = useModalKeys(panelRef, onDismiss, refusal === undefined ? {} : { refusal });
  useEffect(() => {
    focusRef.current?.focus();
    return () => {
      const retired = retiredRef?.current === true;
      const id = retired && survivorFocusId !== undefined ? survivorFocusId : openerId;
      document.getElementById(id)?.focus();
    };
  }, [openerId, focusRef, survivorFocusId, retiredRef]);
  return (
    <div
      data-testid="modal-scrim"
      role="presentation"
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]"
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
        data-testid={panelTestId}
        className={`${panelClassName} [overscroll-behavior:contain]`}
      >
        {/* The edit's keyboard hold note: empty until Escape meets an
            unsaved or running dialog, then the sentence the reader hears. */}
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
  badge,
  busy,
  dirty,
  onClose,
}: {
  headingId: string;
  title: string;
  badge?: string;
  busy: boolean;
  dirty: boolean;
  onClose: () => void;
}) {
  const t = useTranslation();
  const held = busy || dirty;
  return (
    <div className="flex items-start justify-between gap-2">
      <div className="flex min-w-0 items-center gap-2">
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {title}
        </h2>
        {badge !== undefined && (
          <span className="shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-2 py-0.5 text-meta font-medium text-foreground">
            {badge}
          </span>
        )}
      </div>
      <button
        type="button"
        disabled={held}
        aria-label={t("knowledge.crud.close")}
        onClick={onClose}
        className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`}
      >
        <Icon name="cross" size={14} />
      </button>
    </div>
  );
}

/** The form panel's footer: Abbrechen and the busy Speichern. */
export function FormFooter({ busy, onClose, onSave }: { busy: boolean; onClose: () => void; onSave: () => void }) {
  const t = useTranslation();
  return (
    <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
      <button
        type="button"
        disabled={busy}
        onClick={onClose}
        className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
      >
        {t("knowledge.crud.cancel")}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={onSave}
        className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {busy && <Spinner />}
        {busy ? t("knowledge.crud.busy") : t("knowledge.crud.save")}
      </button>
    </div>
  );
}

/** The labelled fields ride the shared Input and FieldShell (Task 7, D8):
 *  hint and error stand beside the field under it, and the control's
 *  aria-describedby names both whenever they stand — the required guard's
 *  words are the field's own error now, never a sibling line beside it. */
export function LabelledInput({
  label,
  value,
  onChange,
  inputRef,
  maxLength,
  list,
  hint,
  error,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  inputRef?: RefObject<HTMLInputElement | null>;
  maxLength?: number;
  list?: string;
  hint?: string;
  error?: string;
}) {
  return (
    <Input
      ref={(el) => {
        if (inputRef !== undefined) inputRef.current = el instanceof HTMLInputElement ? el : null;
      }}
      type="text"
      label={label}
      {...(hint !== undefined ? { hint } : {})}
      {...(error !== undefined ? { error } : {})}
      value={value}
      {...(maxLength !== undefined ? { maxLength } : {})}
      {...(list !== undefined ? { list } : {})}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export function LabelledTextarea({
  label,
  value,
  onChange,
  hint,
  error,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  error?: string;
}) {
  return (
    <Input
      multiline
      rows={4}
      label={label}
      {...(hint !== undefined ? { hint } : {})}
      {...(error !== undefined ? { error } : {})}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="resize-y leading-relaxed"
    />
  );
}

export function LabelledSelect({
  label,
  value,
  onChange,
  selectRef,
  hint,
  error,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  selectRef?: RefObject<HTMLSelectElement | null>;
  hint?: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <FieldShell
      label={label}
      {...(hint !== undefined ? { hint } : {})}
      {...(error !== undefined ? { error } : {})}
    >
      {(wire) => (
        <select
          id={wire.id}
          ref={selectRef}
          value={value}
          aria-describedby={wire.describedBy}
          aria-invalid={wire.invalid}
          onChange={(event) => onChange(event.target.value)}
          className={`h-9 ${inputFace} ${error !== undefined ? "border-danger" : "border-border"} ${FOCUS}`}
        >
          {children}
        </select>
      )}
    </FieldShell>
  );
}

/** The entity options of a select: the empty placeholder plus the novel's
 *  rows, each named. `exclude` drops a row that cannot be an end (the merge's
 *  own source). */
export function EntityOptions({ entities, exclude }: { entities: readonly Entity[]; exclude?: string }) {
  const t = useTranslation();
  return (
    <>
      <option value="">{t("knowledge.crud.chooseEntity")}</option>
      {entities
        .filter((entity) => entity.id !== exclude)
        .map((entity) => (
          <option key={entity.id} value={entity.id}>
            {entity.name}
          </option>
        ))}
    </>
  );
}

/** The panels' viewport law, the writing family's NewBookDialog answer:
 *  never taller than the scrim's box (100vh minus its p-4), the overflow
 *  scrolling inside the frame on a short screen (#926 — the planning
 *  timeline family's own fix, the identical unconstrained strings). */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";

export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay";

/** The confirm family's footer: the safe answer first (primary), the
 *  destructive answer beside it with the consequence on its own title. */
export function ConfirmFooter({
  busy,
  confirmDisabled,
  confirmTitle,
  busyLabel,
  confirmLabel,
  onCancel,
  onConfirm,
  cancelRef,
}: {
  busy: boolean;
  confirmDisabled?: boolean;
  confirmTitle: string;
  busyLabel: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
  cancelRef: RefObject<HTMLButtonElement | null>;
}) {
  const t = useTranslation();
  const held = busy || (confirmDisabled ?? false);
  return (
    <div className="flex items-center justify-center gap-2 pt-1">
      <button
        type="button"
        ref={cancelRef}
        disabled={busy}
        onClick={onCancel}
        className={`rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {t("knowledge.crud.cancel")}
      </button>
      <button
        type="button"
        disabled={held}
        onClick={onConfirm}
        title={confirmTitle}
        className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS} ${held ? "cursor-not-allowed opacity-60" : ""}`}
      >
        {busy && <Spinner tone="danger" />}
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
