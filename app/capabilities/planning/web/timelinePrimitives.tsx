/**
 * The timeline dialog primitives, split out of timelineDialogs.tsx:
 * the form fields and confirm chrome every event dialog composes. The
 * modal shell itself is the shared Dialog (web/ui/dialog); these faces
 * ride it as slot content.
 */

import type { RefObject } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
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


/** The serif heading face every timeline dialog speaks — the retired
 *  FormHeader heading string, now handed to the shared Dialog as its
 *  `headingClassName` replacement (or worn by a confirm's own <h2>). */
export const FORM_HEADING_CLASS = `${SERIF} text-body font-semibold text-foreground`;

/** The Dialog-rendered cross's class string: the bespoke FormHeader cross
 *  face verbatim, held classes included while busy or dirty stands — the
 *  Dialog's `closeDisabled` carries the same hold as a real disabled. */
export function formCrossClassName(held: boolean): string {
  return `flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`;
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


/** The panels keep to the viewport — the writing family's NewBookDialog
 *  answer: never taller than the scrim's box (100vh minus its p-4), the
 *  overflow scrolling inside the frame on a short screen. */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";


export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay";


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
    <div className="flex items-center justify-center gap-2 pt-1">
      <Button variant="primary" size="sm" ref={cancelRef} disabled={busy} onClick={onCancel}>
        {t("planning.crud.cancel")}
      </Button>
      <Button
        variant="destructive"
        size="sm"
        busy={busy}
        busyLabel={busyLabel}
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
