/**
 * The CRUD dialog primitives, split out of crudDialogs.tsx: the form
 * fields, confirm chrome and shared constants every dialog composes.
 * The modal shell itself is the shared Dialog (web/ui/dialog); these
 * faces ride it as slot content. Pure presentation over the translation
 * seam.
 */

import type { ReactNode, RefObject } from "react";
import type { Entity } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { ErrorLine as SharedErrorLine } from "@shell/ui/feedback";
import { CONFIRM_PANEL, ConfirmBadge, ConfirmDialog as SharedConfirmDialog, ConfirmFooter as SharedConfirmFooter, FORM_HEADING_CLASS, FORM_PANEL, FormDialog as SharedFormDialog } from "@shell/ui/dialog";

export { CONFIRM_PANEL, ConfirmBadge, FORM_HEADING_CLASS, FORM_PANEL, formCrossClassName } from "@shell/ui/dialog";
import { Button } from "@shell/ui/button";
import { FieldShell, Input, inputFace } from "@shell/ui/input";

/** The schema's bounds, mirrored on the inputs so the writer meets them
 *  before the wire does: the name column's width, the relation type's cap. */
export const NAME_MAX = 200;

export const RELATION_TYPE_MAX = 80;

/** The loss-free error line with the retry that re-runs the very ask — the
 *  shelf quick menu's gentle error, inside the panel. */
export function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return <SharedErrorLine message={message} retryLabel={t("knowledge.crud.retry")} onRetry={onRetry} tall />;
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


/** The source badge beside a form heading (the create dialog's manual /
 *  interview mark), handed to the Dialog as its `badge` node. */
export const FORM_BADGE_CLASS =
  "shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-2 py-0.5 text-meta font-medium text-foreground";


/** The form panel's footer: Abbrechen and the busy Speichern, now the
 *  shared Button pair at one rung. Measured bespoke height (tokens):
 *  text-meta line 0.75rem x 1.42 = 17.04px + py-1.5 12px = 29.04px, the
 *  bordered cancel +2px -> footer row 31.04px; nearest rung sm (32px,
 *  delta ~1px on the row) — the identical bespoke pair in GoalSetter
 *  rides sm for the same reason. */
export function FormFooter({ busy, onClose, onSave }: { busy: boolean; onClose: () => void; onSave: () => void }) {
  const t = useTranslation();
  return (
    <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
      <Button variant="secondary" size="sm" disabled={busy} onClick={onClose}>
        {t("knowledge.crud.cancel")}
      </Button>
      <Button variant="primary" size="sm" busy={busy} busyLabel={t("knowledge.crud.busy")} onClick={onSave}>
        {t("knowledge.crud.save")}
      </Button>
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


/** The confirm family's footer: the safe answer first (primary), the
 *  destructive answer beside it with the consequence on its own title.
 *  The pair rides the shared Button at the same measured rung as the
 *  form pair (bespoke row 31.04px -> sm 32px): the safe answer keeps the
 *  primary face it always wore, the destructive answer the destructive
 *  variant, and the busy word swaps through `busyLabel`. */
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
  return (
    <SharedConfirmFooter
      busy={busy}
      confirmDisabled={confirmDisabled}
      confirmTitle={confirmTitle}
      busyLabel={busyLabel}
      confirmLabel={confirmLabel}
      cancelLabel={t("knowledge.crud.cancel")}
      onCancel={onCancel}
      onConfirm={onConfirm}
      cancelRef={cancelRef}
    />
  );
}

/** The knowledge form dialog: the shared FormDialog at the knowledge
 *  family's own measures — its serif heading, its close word, the
 *  modal-scrim measure and the form panel with the overscroll gain. */
export function KnowledgeFormDialog({
  title,
  held,
  crossClassName,
  openerId,
  onClose,
  refusal,
  initialFocusRef,
  children,
}: {
  title: string;
  held: boolean;
  crossClassName: string;
  openerId: string;
  onClose: () => void;
  refusal?: string | undefined;
  initialFocusRef: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const t = useTranslation();
  return (
    <SharedFormDialog
      title={title}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("knowledge.crud.close")}
      held={held}
      crossClassName={crossClassName}
      openerId={openerId}
      onClose={onClose}
      refusal={refusal}
      initialFocusRef={initialFocusRef}
      scrimTestId="modal-scrim"
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
    >
      {children}
    </SharedFormDialog>
  );
}

/** The knowledge confirm dialog: the shared ConfirmDialog at the
 *  knowledge family's own measures — its serif heading, its close word,
 *  the held close while the write runs, the modal-scrim measure and the
 *  confirm panel with the overscroll gain. */
export function KnowledgeConfirmDialog({
  title,
  body,
  badge,
  openerId,
  busy,
  onClose,
  refusal,
  cancelRef,
  survivorFocusId,
  retiredRef,
  children,
}: {
  title: ReactNode;
  body: ReactNode;
  badge: ReactNode;
  openerId: string;
  busy: boolean;
  onClose: () => void;
  refusal?: string | undefined;
  cancelRef: RefObject<HTMLButtonElement | null>;
  survivorFocusId?: string | undefined;
  retiredRef?: RefObject<boolean> | undefined;
  children: ReactNode;
}) {
  const t = useTranslation();
  return (
    <SharedConfirmDialog
      title={title}
      body={body}
      headingClassName={FORM_HEADING_CLASS}
      badge={badge}
      closeLabel={t("knowledge.crud.close")}
      openerId={openerId}
      busy={busy}
      guardBusy
      onClose={onClose}
      refusal={refusal}
      cancelRef={cancelRef}
      scrimTestId="modal-scrim"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
      survivorFocusId={survivorFocusId}
      retiredRef={retiredRef}
    >
      {children}
    </SharedConfirmDialog>
  );
}

/** The knowledge delete confirm: the destructive calm every knowledge
 *  delete speaks — the trash roundel, the loss-free error line against
 *  the shared delete words, and the confirm footer at the delete
 *  labels. The title, body and consequence title stay the caller's. */
export function KnowledgeDeleteConfirm({
  title,
  body,
  confirmTitle,
  openerId,
  busy,
  error,
  errorMessage,
  onClose,
  refusal,
  cancelRef,
  survivorFocusId,
  retiredRef,
  onConfirm,
}: {
  title: ReactNode;
  body: ReactNode;
  confirmTitle: string;
  openerId: string;
  busy: boolean;
  error: boolean;
  /** The refusal's own sentence where the caller localized the typed
   *  body (a canon blocker's count) - the generic delete line stands
   *  when it is absent. */
  errorMessage?: string | undefined;
  onClose: () => void;
  refusal?: string | undefined;
  cancelRef: RefObject<HTMLButtonElement | null>;
  survivorFocusId?: string | undefined;
  retiredRef?: RefObject<boolean> | undefined;
  onConfirm: () => void;
}) {
  const t = useTranslation();
  return (
    <KnowledgeConfirmDialog
      title={title}
      body={body}
      badge={<ConfirmBadge icon="trash" />}
      openerId={openerId}
      busy={busy}
      onClose={onClose}
      refusal={refusal}
      cancelRef={cancelRef}
      survivorFocusId={survivorFocusId}
      retiredRef={retiredRef}
    >
      {error && (
        <ErrorLine message={errorMessage ?? t("knowledge.crud.deleteError")} onRetry={onConfirm} />
      )}
      <ConfirmFooter
        busy={busy}
        confirmTitle={confirmTitle}
        busyLabel={t("knowledge.crud.deleteBusy")}
        confirmLabel={t("knowledge.crud.deleteConfirm")}
        onCancel={onClose}
        onConfirm={onConfirm}
        cancelRef={cancelRef}
      />
    </KnowledgeConfirmDialog>
  );
}
