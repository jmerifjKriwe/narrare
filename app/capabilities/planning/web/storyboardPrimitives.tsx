/**
 * The storyboard dialog primitives, split out of storyboardDialogs.tsx:
 * the form chrome and panel constants every dialog composes. The modal
 * shell itself is the shared Dialog (web/ui/dialog); these faces ride
 * it as slot content.
 */

import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";



/** The schema's bounds, mirrored on the input so the writer meets them
 *  before the wire does: the scene title's width. */
export const TITLE_MAX = 200;


/** The scene lifecycle's three states, the UI's mirror of the server's
 *  own tuple — the select offers nothing the PUT would refuse. */
export const SCENE_STATUSES = ["planned", "in_progress", "complete"] as const;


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
            {t("planning.storyboard.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}


/** The serif heading face every storyboard dialog speaks — the retired
 *  FormHeader heading string, now handed to the shared Dialog as its
 *  `headingClassName` replacement (or worn by a confirm's own <h2>). */
export const FORM_HEADING_CLASS = `${SERIF} text-body font-semibold text-foreground`;

/** The Dialog-rendered cross's class string: the bespoke FormHeader cross
 *  face verbatim, held classes included while busy or dirty stands — the
 *  Dialog's `closeDisabled` carries the same hold as a real disabled. */
export function formCrossClassName(held: boolean): string {
  return `flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${held ? "cursor-not-allowed opacity-50" : ""}`;
}

/** The panels' viewport law, the writing family's NewBookDialog answer:
 *  never taller than the scrim's box (100vh minus its p-4), the overflow
 *  scrolling inside the frame on a short screen. */
export const FORM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";


export const CONFIRM_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay";


export const REMAP_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-md space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";
