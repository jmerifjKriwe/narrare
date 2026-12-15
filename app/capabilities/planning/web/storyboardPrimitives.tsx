/**
 * The storyboard dialog primitives, split out of storyboardDialogs.tsx:
 * the form chrome and panel constants every dialog composes. The modal
 * shell itself is the shared Dialog (web/ui/dialog); these faces ride
 * it as slot content.
 */

import { useTranslation } from "@shell/lib/i18n";
import { ErrorLine as SharedErrorLine } from "@shell/ui/feedback";
import { formCrossClassName as sharedFormCrossClassName } from "@shell/ui/dialog";

export { CONFIRM_PANEL, FORM_HEADING_CLASS, FORM_PANEL } from "@shell/ui/dialog";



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
  return <SharedErrorLine message={message} retryLabel={t("planning.storyboard.retry")} onRetry={onRetry} tall />;
}



export function formCrossClassName(held: boolean): string {
  return sharedFormCrossClassName(held, true);
}



export const REMAP_PANEL =
  "max-h-[calc(100vh-2rem)] w-full max-w-md space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay";
