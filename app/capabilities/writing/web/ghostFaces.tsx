/**
 * The ghost faces, split out of SceneEditor.tsx: the streaming, pending
 * and error presentations of a proposal chip. Pure presentation over the
 * translation seam; the editor decides which face mounts.
 */

import { aiSetupPath } from "@shell/lib/api/errors";
import { canonicalize, SCENE_PROFILE_ID } from "@shell/lib/content";
import { isErrorCode } from "@shell/lib/generated/errorCodes";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { SceneProse } from "./SceneProse";
import { scenePlainText } from "./sceneDoc";
import { modShortcutKey, splitShortcutLabel } from "./SceneSplit";


/** The brand serif, the BookCover pattern: one stack, read from the token. */
export const SERIF = "[font-family:var(--font-serif)]";

/** The shell's focus ring on the ghost's one control. */
export const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";


/** The proposal's editorial face — the prose's own scale and leading, the
 *  italic voice the draft draws, the writing area's ink at full strength
 *  (the AA floor; the docblock above carries the measured reason). */
export const GHOST_PROSE = `${SERIF} text-[1.18rem] italic leading-[1.85] text-area-writing md:text-[1.22rem]`;


/** KACHEL 7 — the streaming face: the pulsing Narratrix chip over the growing
 *  preview, the block cursor at the wire's edge. The chip is visual chrome,
 *  not a live region: it mounts populated, and a live region speaks changes
 *  only, so a mounted role="status" would stay silent (#900). The editor's
 *  hidden region carries the stream's start instead. The preview itself is
 *  not a live region either — a delta-by-delta readout would spam the
 *  reader. */
export function GhostStreaming({ text }: { text: string }) {
  const t = useTranslation();
  return (
    <div
      data-testid="ghost-preview"
      className="mt-6 rounded-lg border border-area-writing/30 bg-area-writing/5 p-3.5"
    >
      <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-area-writing">
        <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-area-writing" />
        {t("writing.workspace.ghost.writing")}
      </div>
      <p className={GHOST_PROSE}>
        {scenePlainText(text)}
        <span aria-hidden="true" className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-area-writing align-middle" />
      </p>
    </div>
  );
}


/** The light draft's pending face — the parsed `scene-prose/2` document at
 *  the tail with the [Tab] keycap pill after the last block. The preview
 *  draws the very structure acceptance inserts: paragraphs, hard breaks,
 *  emphasis, strong, thematic breaks and lists, never the raw markers. The
 *  pill is a real button (the dark face draws it as one): pointer users accept
 *  by click, the keyboard by Tab at the seat, Mod+Enter from anywhere, or
 *  Enter on the pill itself. Inside a list, Tab is the list's indent key, so
 *  the pill names the platform's Mod+Enter instead. The preview is NOT a live region — a
 *  span mounted populated never speaks; the arrival is announced by the
 *  editor's hidden region at the transition instead. */
export function GhostPending({
  text,
  onAccept,
  tabAccepts,
  locked,
}: {
  text: string;
  onAccept: () => void;
  tabAccepts: boolean;
  /** The prose is locked (the split panel or the zen swap): the acceptance
   *  would die with the lock, so the pill is a disabled affordance. */
  locked: boolean;
}) {
  const t = useTranslation();
  const modifier = splitShortcutLabel();
  const keys = modShortcutKey();
  const { document } = canonicalize(text, SCENE_PROFILE_ID);
  return (
    <div data-testid="ghost-preview" className="mt-6">
      <div className={`${GHOST_PROSE} scene-ghost-prose text-justify [&_p+p]:mt-6`}>
        <div className="rounded bg-area-writing/5 px-1 py-0.5">
          <SceneProse document={document} trailing={
            <button
              type="button"
              onClick={onAccept}
              disabled={locked}
              aria-keyshortcuts={tabAccepts ? `Tab ${keys}+Enter` : `${keys}+Enter`}
              className={`ml-2 inline-flex items-center gap-1.5 rounded-full bg-primary px-2 py-0.5 align-middle font-sans text-[11px] font-medium not-italic text-primary-foreground shadow-sm transition-all hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
            >
              <kbd className="rounded border border-primary-foreground/40 px-1 font-mono text-[10px]">
                {tabAccepts ? "Tab" : `${modifier}+Enter`}
              </kbd>
              <span>{t("writing.workspace.ghost.accept")}</span>
            </button>
          } />
        </div>
      </div>
    </div>
  );
}


/** The face an error code wears: the Grund chip, the calm title, the body.
 *  One resolver for every family, one neutral fallback — a code outside the
 *  named families (any other `http-*` above all) must never claim a
 *  connection that never broke. A `client-error` — the reader's own callback
 *  threw — names the app; a `budget-refused` names the too-small context
 *  window and its fix (the output profile or a shorter override); the key
 *  family names every configuration failure (no key, refused key, unknown
 *  model) with its remedy in the AI rules; only `network` / `interrupted` and
 *  the gateway's `http-502` speak of the wire — a 502 is the gateway's own word
 *  for "cannot reach the upstream", so a dead or unreachable partner keeps its
 *  honest face (the E2E's stopped API answers it through the dev proxy). */
function ghostErrorFace(errorCode: string | null): {
  chip: MessageKey;
  title: MessageKey;
  body: MessageKey;
} {
  switch (errorCode) {
    case "client-error":
      return {
        chip: "writing.workspace.ghost.errorClientChip",
        title: "writing.workspace.ghost.errorClientTitle",
        body: "writing.workspace.ghost.errorClientBody",
      };
    case "budget-refused":
      return {
        chip: "writing.workspace.ghost.errorBudgetChip",
        title: "writing.workspace.ghost.errorTitle",
        body: "writing.workspace.ghost.errorBudgetBody",
      };
    // The call answered and brought no text: the connection stood.
    case "empty":
      return {
        chip: "writing.workspace.ghost.errorEmptyChip",
        title: "writing.workspace.ghost.errorEmptyTitle",
        body: "writing.workspace.ghost.errorEmptyBody",
      };
    // The provider or the request itself refused the instruction.
    case "prompt-refused":
    case "http-422":
      return {
        chip: "writing.workspace.ghost.errorRefusedChip",
        title: "writing.workspace.ghost.errorRefusedTitle",
        body: "writing.workspace.ghost.errorRefusedBody",
      };
    // No model access at all: the fix lives in the AI rules, not a retry. The
    // provider contract's own configuration failures — the key was refused, the
    // named model is gone — carry the same remedy, so they share the face.
    // `unknown` stays neutral: it also covers malformed answers, so it cannot
    // imply a broken configuration.
    // The user's own switch wears its own chip: the partner may be perfectly
    // configured, so „nicht eingerichtet" would lie; the cause is the switch.
    case "ai-disabled":
      return {
        chip: "writing.workspace.ghost.errorOffChip",
        title: "writing.workspace.ghost.errorKeyTitle",
        body: "errors.aiDisabled",
      };
    case "llm-not-configured":
      return {
        chip: "writing.workspace.ghost.errorKeyChip",
        title: "writing.workspace.ghost.errorKeyTitle",
        body: "errors.llmNotConfigured",
      };
    case "key-unavailable":
    case "provider-auth":
    case "model-not-found":
      return {
        chip: "writing.workspace.ghost.errorKeyChip",
        title: "writing.workspace.ghost.errorKeyTitle",
        body: "writing.workspace.ghost.errorKeyBody",
      };
    // The reachability family: the wire is the failure. `http-502` is the
    // gateway saying it could not reach the upstream — a dead partner, not an
    // unknown code; a stopped API in the dev proxy lands here, never on the
    // neutral fallback.
    case "network":
    case "interrupted":
    case "http-502":
      return {
        chip: "writing.workspace.ghost.errorChip",
        title: "writing.workspace.ghost.errorTitle",
        body: "writing.workspace.ghost.errorBody",
      };
    default:
      return {
        chip: "writing.workspace.ghost.errorFallbackChip",
        title: "writing.workspace.ghost.errorFallbackTitle",
        body: "writing.workspace.ghost.errorFallbackBody",
      };
  }
}


/** KACHEL 8 — the corrected error face (the round-2 authority, verbatim
 *  tri-catalog): the Grund chip, the calm title, the reassurance that the
 *  scene's own words stand untouched, and the two doors — Erneut versuchen
 *  re-runs the very ask, Verwerfen clears the face. No blocking dialog.
 *  The body's muted ink rides the panel, not the draft's red wash: the
 *  wash fails the AA floor for small text in the dark half (the amber
 *  pill's discipline again — the identity rides the ink and the border).
 *  The copy comes from `ghostErrorFace`, keyed by the error code: each
 *  family tells its own truth, and only the reachability family blames
 *  the connection. */
export function GhostError({
  errorCode,
  onRetry,
  onDismiss,
}: {
  errorCode: string | null;
  onRetry: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslation();
  const { chip, title, body } = ghostErrorFace(errorCode);
  const setupPath = isErrorCode(errorCode) ? aiSetupPath(errorCode) : null;
  return (
    <div
      role="alert"
      data-testid="ghost-error"
      className="mt-6 space-y-2 rounded-md border border-danger/40 bg-panel p-3 text-left"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-danger/40 bg-surface-container-low px-2 py-0.5 text-[10px] font-semibold text-danger">
        <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-danger" />
        {t(chip)}
      </span>
      <div className="flex items-center gap-1.5 text-xs font-semibold text-danger">
        <Icon name="warning" size={15} />
        <span>{t(title)}</span>
      </div>
      <p className="text-[11px] leading-relaxed text-muted">
        {t(body)}
      </p>
      {setupPath !== null && (
        <a
          href={setupPath}
          className={`inline-block text-[11px] font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
        >
          {t("errors.aiSetup")}
        </a>
      )}
      <div className="flex items-center gap-2 pt-1 font-sans">
        <button
          type="button"
          onClick={onRetry}
          className={`flex items-center gap-1 rounded bg-primary px-3 py-1 text-xs font-medium text-primary-foreground shadow-sm transition-all hover:opacity-95 ${FOCUS}`}
        >
          <Icon name="refresh" size={13} />
          <span>{t("writing.workspace.ghost.retry")}</span>
        </button>
        <button
          type="button"
          onClick={onDismiss}
          className={`rounded border border-border bg-panel px-2.5 py-1 text-xs font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
        >
          {t("writing.workspace.ghost.discard")}
        </button>
      </div>
    </div>
  );
}
