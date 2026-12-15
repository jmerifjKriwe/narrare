/**
 * The release-notes dialog: the release body as rendered Markdown, on the
 * shell's modal discipline (`@shell/ui/modalKeys` — Tab wraps inside the
 * panel, Escape closes) and the shell's tokens.
 *
 * The body is remote text from the release source, so it is rendered by
 * `react-markdown` with no raw-HTML plugin: the default escaping is the
 * security boundary — a `<script>` in a release body stays text. The explicit
 * `components` map styles the headings, lists, links and code without a
 * typography plugin, so the shell keeps one design surface. An image becomes a
 * link rather than an `<img>`: the modal must not fetch a third-party URL on
 * open, so only the release lookup leaves the machine. An image that already
 * sits inside a link is that link's text (no nested anchor), a source that
 * sanitized to empty is text too (never `href=""`, this page), and a link
 * whose own href sanitized to empty renders its children without an anchor.
 *
 * Two answers beyond the close door: "Ignore this version" hands the version
 * to the caller (the banner posts the dismissal), and the release link opens
 * the source in a new tab. Focus lands on the close button and returns to the
 * opener on unmount.
 */
import { useEffect, useId, useRef, type RefObject } from "react";
import ReactMarkdown from "react-markdown";

import { useTranslation } from "../lib/i18n";
import { useShellOverlay } from "../lib/shellOverlays";
import type { UpdateRead } from "../lib/updates";
import { FOCUS } from "../ui/card";
import { Icon } from "../ui/icons";
import { useModalKeys } from "../ui/modalKeys";
import { markdownComponents } from "./markdownComponents";

/* The release body's components, from the shared factory at heading
 * offset 1: a raw `<h1>` becomes the panel's second level — the dialog
 * title is the only h1-role heading. */
const MARKDOWN = markdownComponents(1);

export function ReleaseNotesDialog({
  update,
  onClose,
  onDismiss,
  returnFocusTo,
}: {
  update: UpdateRead;
  onClose: () => void;
  onDismiss: () => void;
  /** The banner's notes button; focus returns here on unmount. */
  returnFocusTo?: RefObject<HTMLElement | null>;
}) {
  const t = useTranslation();
  const headingId = useId();
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  // The dialog is mounted only while it stands, so it registers for its whole
  // life: the shell registry tells the page under the chrome to keep its
  // capture-phase Escape listener down (#1135).
  useShellOverlay(true);
  useModalKeys(panelRef, onClose);

  useEffect(() => {
    opener.current =
      returnFocusTo?.current ??
      (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    closeRef.current?.focus();
    return () => {
      // A dismissed version unmounts the opener with the strip. Focus then
      // falls to the shell's one main landmark, never to <body>.
      const target = opener.current?.isConnected === true
        ? opener.current
        : document.getElementById("main");
      target?.focus();
    };
  }, [returnFocusTo]);

  const version = update.latest_version ?? update.current_version;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button
        type="button"
        aria-label={t("shell.update.close")}
        onClick={onClose}
        className="absolute inset-0 bg-scrim backdrop-blur-[1px]"
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        data-testid="release-notes-dialog"
        className="relative flex max-h-[80vh] w-full max-w-xl flex-col rounded-[var(--radius-control)] border border-border bg-surface-container-lowest shadow-overlay"
      >
        <div className="flex items-start justify-between gap-4 border-b border-rule px-6 py-4">
          <h2 id={headingId} className="text-title font-semibold text-foreground">
            {t("shell.update.heading", { version })}
          </h2>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label={t("shell.update.close")}
            className={`shrink-0 rounded-[var(--radius-sm)] p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
          >
            <Icon name="cross" />
          </button>
        </div>

        {/* tabIndex gives the scroll region keyboard access (axe scrollable-region-focusable). */}
        <div
          tabIndex={0}
          data-testid="release-notes-body"
          className={`overflow-y-auto px-6 py-4 ${FOCUS}`}
        >
          {update.release_notes !== null && update.release_notes.trim() !== "" ? (
            <ReactMarkdown components={MARKDOWN}>{update.release_notes}</ReactMarkdown>
          ) : (
            <p className="text-body leading-relaxed text-foreground">
              {t("shell.update.noNotes")}
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule px-6 py-4">
          {update.release_url !== null ? (
            <a
              href={update.release_url}
              target="_blank"
              rel="noreferrer"
              className={`inline-flex items-center gap-1.5 text-meta font-medium text-primary underline underline-offset-2 hover:text-foreground ${FOCUS}`}
            >
              {t("shell.update.openRelease")}
              <Icon name="openInNew" size={14} />
            </a>
          ) : (
            <span aria-hidden="true" />
          )}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onDismiss}
              className={`rounded-[var(--radius-sm)] border border-border px-3 py-1.5 text-meta font-medium text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
            >
              {t("shell.update.ignore")}
            </button>
            <button
              type="button"
              onClick={onClose}
              className={`rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground transition-colors hover:opacity-90 ${FOCUS}`}
            >
              {t("shell.update.close")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
