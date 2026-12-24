/**
 * The workspace's state faces — `workspace-states` Kacheln 1 and 2 (W4 Task
 * 11) and the Kachel 10 leave guard (Task 12) on the shell's tokens. The
 * skeleton is the shell's quiet
 * pulse (the Bone family, the shelf's own discipline — the draft's moving
 * shimmer would need a keyframe the token surface does not carry; the calm
 * is the draft's own requirement).
 *
 * The error card carries the ROUND-2 CORRECTED copy verbatim (d8e51c9d,
 * PR #889 — the owner's #887 ruling: rework via Stitch, the browser-cache
 * reassurance and the „Offline-Kopie ansehen" door gone, the retry alone).
 * The body's autosave reassurance („Deine Änderungen bleiben im Editor,
 * bis sie gesichert sind.") is TRUE from Task 12: the autosave engine keeps
 * a refused body in memory until a retry lands it, so the words really do
 * stay in the editor. The coordinator's verbatim-authority ruling stands;
 * the short interim it named ended when the engine shipped (this PR).
 *
 * The loading line stays „Manuskript wird geladen …": the round corrected
 * only the error tile, KACHEL 1 still draws „Manuskript-Index wird
 * synchronisiert …" — a sync-engine claim nothing implements (the #884
 * family), so the port keeps the honest loading verb.
 */

import { useEffect, useId, useRef } from "react";

import { useLocalizedError } from "@shell/lib/api/errors";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { Dialog } from "@shell/ui/dialog";

import { Bone } from "./ShelfStates";
import { FOCUS, SERIF } from "@shell/ui/card";

/** Kachel 1 — the skeleton at the page's own geometry: the ribbon, the
 *  explorer strips, the editor card. Layout-stable, no flicker. */
export function WorkspaceLoading() {
  const t = useTranslation();
  return (
    <div role="status" className="flex h-full flex-col gap-3 p-4">
      <h1 className="sr-only">{t("writing.workspace.pageTitle")}</h1>
      {/* The ribbon's placeholder — half-transparent, the draft's opacity. */}
      <div className="flex items-center justify-between rounded-[var(--radius-sm)] border border-border/80 bg-panel/60 px-3 py-2 opacity-60">
        <div className="flex items-center gap-2">
          <Bone className="h-3 w-3" radius="rounded-full" />
          <Bone className="h-2.5 w-24" />
        </div>
        <div className="flex items-center gap-2">
          <Bone className="h-2 w-16" />
          <Bone className="h-4 w-12" />
        </div>
      </div>
      <div className="grid flex-1 grid-cols-12 gap-3">
        {/* The explorer's strips. */}
        <div className="col-span-4 space-y-2.5 rounded-[var(--radius-sm)] border border-border bg-panel p-3">
          <Bone className="mb-2 h-2 w-14" />
          <div className="space-y-1.5">
            <Bone className="h-3 w-full" />
            <Bone className="h-2.5 w-4/5" />
            <Bone className="h-2.5 w-3/5" />
          </div>
          <div className="space-y-1.5 border-t border-border/60 pt-2">
            <Bone className="h-3 w-full" />
            <Bone className="h-2.5 w-3/4" />
          </div>
        </div>
        {/* The editor card's shimmer surface. */}
        <div className="col-span-8 flex flex-col justify-between rounded-[var(--radius-sm)] border border-border bg-panel p-4">
          <div className="space-y-2.5">
            <Bone className="h-2 w-20" />
            <Bone className="h-5 w-2/3" />
            <div className="space-y-1.5 pt-2">
              <Bone className="h-2 w-full" />
              <Bone className="h-2 w-11/12" />
              <Bone className="h-2 w-4/5" />
            </div>
          </div>
          <div className="mt-4 flex items-center gap-1.5 border-t border-border/40 pt-3 text-eyebrow text-muted">
            <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-warning" />
            <span>{t("writing.workspace.loading")}</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Kachel 2 — the error card: the real failure, the honest cause, a retry
 *  that actually asks again. The offline door is the fixed /recovery/
 *  address beside the retry — served without the API, not a cached fake. */
export function WorkspaceError({
  error,
  retrying,
  onRetry,
}: {
  error: unknown;
  retrying: boolean;
  onRetry: () => void;
}) {
  const t = useTranslation();
  const localized = useLocalizedError();
  return (
    <div role="alert" className="flex h-full items-center justify-center p-6">
      <div className="w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-danger/30 bg-danger/5 p-5 text-center shadow-card">
        <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-danger/30 bg-panel text-danger">
          <Icon name="warning" size={20} />
        </div>
        <div>
          <h1 className="text-body font-semibold text-danger">{t("writing.workspace.error.title")}</h1>
          {/* D10: this sentence carries meaning, so it rides the passing
              foreground ink — muted on the danger tint was the audit's one
              axe violation (muted stays for the genuinely secondary). */}
          <p className="mt-1 text-meta leading-relaxed text-foreground">{t("writing.workspace.error.body")}</p>
          {/* The failure, named in the reader's language. */}
          <p className="mt-1 font-mono text-eyebrow text-danger">{localized(error)}</p>
        </div>
        {/* The recovery door rides the error card too: the fixed local
            address answers without the server (the offline reader). */}
        <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
          <a
            href="/recovery/"
            className={`inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] border border-border bg-panel px-3 py-1.5 text-label font-semibold text-foreground shadow-card hover:border-primary ${FOCUS}`}
          >
            <span className="text-primary">
              <Icon name="export" size={14} />
            </span>
            {t("writing.workspace.recovery.readerLink")}
          </a>
          <button
            type="button"
            onClick={onRetry}
            disabled={retrying}
            className={`flex items-center gap-1.5 rounded-[var(--radius-sm)] bg-primary px-3.5 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,scale] hover:opacity-95 active:scale-[0.98] ${FOCUS} ${retrying ? "cursor-not-allowed opacity-50" : ""}`}
          >
            <Icon name="refresh" size={14} />
            {retrying ? t("writing.shelf.error.retrying") : t("writing.shelf.error.retry")}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Kachel 10 — the Abschiedsschutz (W4 Task 12): the leave guard the page
 * raises only after a write actually failed (a healthy pending body is
 * flushed first, never questioned — the WP0b rule). A calm modal over the
 * scrimmed editor, the draft's own geometry: the amber warning mark, the
 * serif question, the honest body, and the two answers. „Bleiben" is the
 * safe default — focus lands on it and Escape stays; „Verwerfen und
 * verlassen" carries the consequence on the control itself (the draft's
 * title), the honest second step before the words are dropped.
 *
 * Semantics at modal weight, the NewBookDialog discipline: role="alertdialog"
 * + aria-modal, labelled by its heading and described by its body, Tab wraps
 * inside the panel, the page behind the scrim held still. The page owns the
 * two outcomes — stay (reset the leave) or discard (drop the draft, then go);
 * both return focus to the control that raised the guard.
 */
export function LeaveGuardDialog({
  onStay,
  onDiscard,
}: {
  onStay: () => void;
  onDiscard: () => void;
}) {
  const t = useTranslation();
  const stayRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  // The shared Dialog lands focus on the safe answer, returns it to the
  // control that raised the guard, and answers Escape with the safe
  // answer (onClose = onStay below); the guard only holds the page still
  // behind the scrim, leaving with the dialog. A control the leave itself
  // retired is simply not focused — focus() on a detached node is a
  // no-op, the shelf's own rule.
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  // The shared Dialog shell (Issue #1397 Task 8): the bespoke panel
  // face verbatim plus the sanctioned overscroll gain, the warning
  // roundel above the heading/body group, no cross, and no scrim answer
  // as bespoke — a press on the scrim does NOT discard; only the two
  // named answers leave (the draft's calm, no accidental loss). Escape
  // stays: onClose is the safe answer.
  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
            {t("writing.workspace.guard.title")}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {t("writing.workspace.guard.body")}
          </p>
        </div>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={
        <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-warning/30 bg-warning/10 text-warning">
          <Icon name="warning" size={17} />
        </div>
      }
      closeLabel={t("writing.workspace.guard.stay")}
      showCloseButton={false}
      panelClassName="w-full max-w-xs space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]"
      role="alertdialog"
      scrimDismiss={false}
      onClose={onStay}
      initialFocusRef={stayRef}
    >
        <div className="flex items-center justify-center gap-2 pt-1">
          <button
            type="button"
            ref={stayRef}
            onClick={onStay}
            className={`rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-opacity hover:opacity-95 ${FOCUS}`}
          >
            {t("writing.workspace.guard.stay")}
          </button>
          <button
            type="button"
            onClick={onDiscard}
            title={t("writing.workspace.guard.discardNote")}
            className={`rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
          >
            {t("writing.workspace.guard.discard")}
          </button>
        </div>
    </Dialog>
  );
}
