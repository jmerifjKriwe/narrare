/**
 * The shelf's import door — the `shelf-import-door-states` draft's states
 * on the shell's tokens (contract 2.5, D6): the door trigger (Panel A's
 * active door row), the narrow idle card with the dropzone, the browse
 * link, the format chips and the auto-detect hint (Panel A's card,
 * shelf-import-door-states.html:193-209), the busy card as an honest
 * indeterminate wait — no percent, the typed client reports no upload
 * progress (Panel B's geometry) — the report card with the counts and the
 * named loss lines (Panel C), and the failure line whose full sentence
 * wraps with the retry stacked below it, no modal (Panel D).
 *
 * ONE import state serves every door copy: `useImportDoor` lives at the
 * shelf, and the top bar's door and the empty shelf's door both render it.
 * The BUSY, REPORT and ERROR faces render ONCE, hosted by the state's
 * owner — two independent door copies each drawing their own busy card
 * (or two alerts, two receipts) was the round-1 regression; the door
 * copies only trigger. The idle card is the one face a door copy hosts:
 * on the populated shelf the trigger OPENS it (a permanent 440px card has
 * no place in the header row); the empty shelf's panel keeps it standing,
 * one door face in its own geometry — the two never show at once.
 *
 * There is no Cancel: the typed client's transport (fetch) offers no
 * upload progress and no transfer-finished boundary, so a control could
 * not honestly promise to cancel the byte upload only — once the server
 * holds the bytes the work runs to completion, and an abort would only
 * abandon the answer while implying the import was stopped. The honest
 * busy face is the wait; the shelf refetch shows whatever the server did.
 */

import { Link } from "@tanstack/react-router";
import { useRef, useState, type ChangeEvent } from "react";

import { type ImportReport } from "@shell/lib/api/client";
import { useLocalizedError } from "@shell/lib/api/errors";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

import { useImportNovel } from "./writingQuery";

/** The report's loss classes as their catalog keys — the wire's stable codes. */
const LOSS_KEYS = {
  table: "writing.shelf.import.loss.table",
  image: "writing.shelf.import.loss.image",
  footnote: "writing.shelf.import.loss.footnote",
  comment: "writing.shelf.import.loss.comment",
  "tracked-change": "writing.shelf.import.loss.trackedChange",
  script: "writing.shelf.import.loss.script",
  media: "writing.shelf.import.loss.media",
  "unknown-element": "writing.shelf.import.loss.unknownElement",
} as const;

type LossKey = (typeof LOSS_KEYS)[keyof typeof LOSS_KEYS] | "writing.shelf.import.loss.unknown";

/** The loss line's catalog key: the typed vocabulary for the eight stable
 *  codes, the localized unknown fallback for anything else the wire may
 *  carry — never a raw code, never a key the catalog does not know. */
function lossKey(code: string): LossKey {
  return code in LOSS_KEYS
    ? LOSS_KEYS[code as keyof typeof LOSS_KEYS]
    : "writing.shelf.import.loss.unknown";
}

function formatSize(bytes: number): string {
  const size = (value: number, unit: string) =>
    `${formatNumber(value, { maximumFractionDigits: 1 })} ${unit}`;
  if (bytes >= 1_000_000) return size(bytes / 1_000_000, "MB");
  return size(Math.max(1, Math.round(bytes / 1000)), "KB");
}

/**
 * One shelf-level import: the picked file, the receipt, the failure, the
 * idle card's open state — and the upload itself. The shelf owns one
 * instance and hands it to every door copy, so both triggers answer the
 * same import and the receipt is stable state, not a panel's memory.
 */
export function useImportDoor() {
  const importNovel = useImportNovel();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [picked, setPicked] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const [cardOpen, setCardOpen] = useState(false);

  function openPicker() {
    // The picker opens without taking focus: when the reader dismisses
    // it, focus stays on the trigger they used (the picker is not a page
    // surface that could hold it).
    if (inputRef.current !== null) inputRef.current.value = "";
    inputRef.current?.click();
  }

  function toggleCard() {
    setCardOpen((open) => !open);
  }

  function onPicked(event: ChangeEvent<HTMLInputElement>) {
    // One import at a time, structurally: every control that could start a
    // second one is gated on busy, and a change that slips through anyway
    // (a stale picker answer) must not detach the running mutation's
    // observer — its receipt or refusal would be silently dropped.
    if (picked !== null) return;
    const file = event.target.files?.[0] ?? null;
    // Reset the input so picking the same file again fires change.
    event.target.value = "";
    if (file === null) return;
    // A file actually chosen retires the last attempt's faces and closes
    // the idle card — the busy face takes over. A dismissed picker does
    // not: the failure stays until the reader decides.
    setCardOpen(false);
    setPicked(file);
    setReport(null);
    setFailure(null);
    importNovel.mutate(
      { file },
      {
        onSuccess: (data) => setReport(data),
        onError: (error) => setFailure(error),
        onSettled: () => setPicked(null),
      },
    );
  }

  return {
    /** True while the one shared import runs: every door trigger waits. */
    busy: picked !== null,
    picked,
    report,
    failure,
    cardOpen,
    /** The one file input, rendered once by the state's owner. */
    inputRef,
    openPicker,
    toggleCard,
    onPicked,
  };
}

export type ImportDoorController = ReturnType<typeof useImportDoor>;

/**
 * The door trigger — the button only. The busy, report and error faces
 * render once at the state's owner; a door copy never draws them. What a
 * trigger does is its surface's call: the top bar's door opens the idle
 * card, the empty panel's (whose card stands in the panel) opens the
 * picker straight away. Focus stays here when the picker comes and goes.
 */
export function ImportDoor({
  label,
  testId,
  door,
  onTrigger,
  ariaControls,
}: {
  label: string;
  testId: string;
  door: ImportDoorController;
  onTrigger: () => void;
  /** Set when the trigger is a disclosure (the idle card): the card's id,
   *  with the expanded state riding aria-expanded — the quick menu's
   *  Export row is the precedent (MenuEntry.expanded, Task 1). */
  ariaControls?: string;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      onClick={onTrigger}
      disabled={door.busy}
      aria-expanded={ariaControls !== undefined ? door.cardOpen : undefined}
      aria-controls={ariaControls}
      className={`flex h-9 items-center gap-1.5 rounded-[var(--radius-control)] border border-border bg-surface-container px-3 text-label text-foreground shadow-card transition-opacity hover:opacity-95 ${FOCUS} ${
        door.busy ? "cursor-not-allowed opacity-50" : ""
      }`}
    >
      <Icon name="uploadFile" size={17} />
      <span>{label}</span>
    </button>
  );
}

/**
 * Panel A's narrow idle card — the draft's dropzone (lines 193-209) on
 * the shell's tokens: the dashed drop area, the heading, the browse link
 * that opens the picker, the format chips (DOCX, ePub, the Narrare
 * archive) and the auto-detect hint.
 */
export function ImportDoorCard({
  testId,
  door,
  id,
}: {
  testId: string;
  door: ImportDoorController;
  /** The disclosure's target: the trigger's aria-controls names this id. */
  id?: string;
}) {
  const t = useTranslation();
  return (
    <div
      id={id}
      data-testid={`${testId}-card`}
      className="w-full max-w-[440px] rounded-[var(--radius-surface)] border border-border bg-surface-container-low p-5 shadow-card"
    >
      <div className="flex flex-col items-center rounded-[var(--radius-control)] border border-dashed border-rule bg-soft/50 px-5 py-7 text-center">
        <span className="mb-2 text-primary-container">
          <Icon name="uploadFile" size={24} />
        </span>
        <p className="mb-1 text-label font-semibold text-foreground">
          {t("writing.shelf.import.card.title")}
        </p>
        <button
          type="button"
          data-testid={`${testId}-browse`}
          onClick={door.openPicker}
          disabled={door.busy}
          className={`mb-4 text-label text-primary underline underline-offset-2 transition-opacity hover:opacity-80 ${
            door.busy ? "cursor-not-allowed opacity-50" : ""
          }`}
        >
          {t("writing.shelf.import.card.browse")}
        </button>
        <div className="mb-2.5 flex flex-wrap items-center justify-center gap-1.5">
          <span
            data-testid={`${testId}-chip-docx`}
            className="rounded-[var(--radius-sm)] border border-border bg-surface-container px-2 py-0.5 text-meta text-muted"
          >
            {t("writing.shelf.import.card.chips.docx")}
          </span>
          <span
            data-testid={`${testId}-chip-epub`}
            className="rounded-[var(--radius-sm)] border border-border bg-surface-container px-2 py-0.5 text-meta text-muted"
          >
            {t("writing.shelf.import.card.chips.epub")}
          </span>
          <span
            data-testid={`${testId}-chip-zip`}
            className="rounded-[var(--radius-sm)] border border-border bg-surface-container px-2 py-0.5 text-meta text-muted"
          >
            {t("writing.shelf.import.card.chips.zip")}
          </span>
        </div>
        <p className="text-meta text-muted">{t("writing.shelf.import.card.detect")}</p>
      </div>
    </div>
  );
}

/**
 * The shelf-level faces — busy (Panel B), report (Panel C) and failure
 * (Panel D) — rendered ONCE by the state's owner, whichever door copy
 * triggered the import.
 */
export function ImportDoorFaces({
  testId,
  door,
}: {
  testId: string;
  door: ImportDoorController;
}) {
  const t = useTranslation();
  const localize = useLocalizedError();
  return (
    <>
      {door.busy && door.picked !== null && (
        <div
          data-testid={`${testId}-busy`}
          className="w-full max-w-[440px] rounded-[var(--radius-surface)] border border-border bg-surface-container-low p-5 shadow-card"
        >
          <div className="mb-3 flex items-baseline justify-between gap-3">
            <span className="truncate text-label font-semibold text-foreground">{door.picked.name}</span>
            <span className="shrink-0 text-meta tabular-nums text-muted">{formatSize(door.picked.size)}</span>
          </div>
          <div className="mb-2 h-1.5 overflow-hidden rounded-full bg-soft">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-primary" />
          </div>
          <div className="pt-1">
            <span className="text-meta text-muted">{t("writing.shelf.import.busy")}</span>
          </div>
        </div>
      )}

      {door.report !== null && !door.busy && (
        <div
          role="status"
          data-testid={`${testId}-report`}
          className="w-full max-w-[440px] rounded-[var(--radius-surface)] border border-border bg-surface-container-low p-5 shadow-card"
        >
          <h3 className={`${SERIF} text-lg font-semibold text-primary`}>
            {t("writing.shelf.import.done.title")}
          </h3>
          <p className="mt-1 text-body text-muted">
            {t("writing.shelf.import.done.chapters", { count: door.report.chapters_new })}
          </p>
          {door.report.warnings.length > 0 && (
            <ul className="mt-4 space-y-2 border-t border-rule pt-3">
              {door.report.warnings.map((loss) => (
                <li key={`${loss.code}:${loss.source}`} className="flex items-start gap-2">
                  <span className="mt-0.5 shrink-0 text-warning">
                    <Icon name="warning" size={16} />
                  </span>
                  <span className="text-meta text-muted">
                    {t(lossKey(loss.code), { count: loss.count })}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-5 flex justify-start">
            <Link
              to="/novels/$novelId"
              params={{ novelId: door.report.novel_id }}
              data-testid={`${testId}-open`}
              className={`inline-flex h-8 items-center rounded-[var(--radius-control)] bg-secondary-container px-3.5 text-label font-medium text-primary transition-opacity hover:opacity-95 ${FOCUS}`}
            >
              {t("writing.shelf.import.done.open")}
            </Link>
          </div>
        </div>
      )}

      {door.failure !== null && !door.busy && (
        <div
          role="alert"
          data-testid={`${testId}-error`}
          className="w-full max-w-[440px] rounded-[var(--radius-surface)] border border-border bg-surface-container-low px-4 py-3.5 shadow-card"
        >
          <div className="flex items-start gap-2">
            <span className="mt-0.5 shrink-0 text-danger">
              <Icon name="warning" size={18} />
            </span>
            <p className="text-meta text-foreground">{localize(door.failure)}</p>
          </div>
          <div className="pl-6 pt-1">
            <button
              type="button"
              data-testid={`${testId}-retry`}
              onClick={door.openPicker}
              className="text-meta text-primary underline underline-offset-2 transition-colors hover:opacity-80"
            >
              {t("writing.shelf.error.retry")}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
