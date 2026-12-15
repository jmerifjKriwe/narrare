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
import { FOCUS, SERIF } from "@shell/ui/card";
import { Button } from "@shell/ui/button";
import { Icon } from "@shell/ui/icons";
import { FieldShell, Input, inputFace } from "@shell/ui/input";

/** The schema's bounds, mirrored on the inputs so the writer meets them
 *  before the wire does: the name column's width, the relation type's cap. */
export const NAME_MAX = 200;

export const RELATION_TYPE_MAX = 80;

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

/** The serif heading face every knowledge dialog speaks — the FormHeader
 *  heading string, now handed to the shared Dialog as its
 *  `headingClassName` replacement (or worn by a confirm's own <h2>). */
export const FORM_HEADING_CLASS = `${SERIF} text-body font-semibold text-foreground`;

/** The source badge beside a form heading (the create dialog's manual /
 *  interview mark), handed to the Dialog as its `badge` node. */
export const FORM_BADGE_CLASS =
  "shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-2 py-0.5 text-meta font-medium text-foreground";

/** The Dialog-rendered cross's class string: the bespoke FormHeader cross
 *  face verbatim, held classes included while busy or dirty stands — the
 *  Dialog's `closeDisabled` carries the same hold as a real disabled. */
export function formCrossClassName(held: boolean): string {
  return `flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`;
}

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

/** The panels' viewport law, the writing family's NewBookDialog answer:
 *  never taller than the scrim's box (100vh minus its p-4), the overflow
 *  scrolling inside the frame on a short screen (#926 — the planning
 *  timeline family's own fix, the identical unconstrained strings). */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";

export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay";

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
    <div className="flex items-center justify-center gap-2 pt-1">
      <Button variant="primary" size="sm" ref={cancelRef} disabled={busy} onClick={onCancel}>
        {t("knowledge.crud.cancel")}
      </Button>
      <Button
        variant="destructive"
        size="sm"
        busy={busy}
        busyLabel={busyLabel}
        disabled={confirmDisabled ?? false}
        title={confirmTitle}
        onClick={onConfirm}
      >
        {confirmLabel}
      </Button>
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
