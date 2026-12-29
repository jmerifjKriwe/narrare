/**
 * The release-notes dialog: the release body as rendered Markdown, on the
 * shared Dialog's pinned layout (Issue #1397 Task 10 — Tab wraps inside the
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
 * the source in a new tab. Focus lands on the close cross (the recorded
 * exception: the caller asks for the cross) and returns to the opener on
 * unmount, falling back to the shell's `#main` landmark when the opener is
 * gone.
 */
import { useId, useLayoutEffect, useRef, type RefObject } from "react";
import ReactMarkdown from "react-markdown";

import { useTranslation } from "../lib/i18n";
import { useShellOverlay } from "../lib/shellOverlays";
import type { UpdateRead } from "../lib/updates";
import { FOCUS } from "../ui/card";
import { Dialog } from "../ui/dialog";
import { Icon } from "../ui/icons";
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
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const generatedOpenerId = useId().replace(/:/g, "");
  // The dialog is mounted only while it stands, so it registers for its whole
  // life: the shell registry tells the page under the chrome to keep its
  // capture-phase Escape listener down (#1135).
  useShellOverlay(true);

  // Capture the opener the Dialog's return reads at unmount: the caller's
  // ref when given, else whatever held focus as it opened. A layout
  // effect, so the capture precedes the Dialog's passive landing (which
  // focuses the cross) — a passive capture here would read the cross.
  // The shell's opener buttons carry no id (the ref is their handle), so
  // when the captured element has none the capture mints one onto it —
  // the return callback below then names it, exactly as the old element
  // return did.
  useLayoutEffect(() => {
    const el =
      returnFocusTo?.current ??
      (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    opener.current = el;
    if (
      el !== null &&
      el.id === "" &&
      el !== document.body &&
      el !== document.documentElement
    ) {
      el.id = `shell-opener-${generatedOpenerId}`;
    }
  }, [returnFocusTo, generatedOpenerId]);

  // The return, by id at unmount: the opener while it stands; a dismissed
  // version unmounts the opener with the strip, and focus then falls to
  // the shell's one main landmark, never to <body>. No id to name (the
  // captured element is the body itself) falls through to the Dialog's
  // mount-focus rule.
  const returnFocus = (): string | null => {
    const el = opener.current;
    if (el === null || !el.isConnected) return "main";
    return el.id !== "" ? el.id : null;
  };

  const version = update.latest_version ?? update.current_version;

  // The shared Dialog shell (Issue #1397 Task 10), pinned layout: the
  // bespoke panel/header/scroller/footer strings verbatim plus the
  // sanctioned overscroll gain, and focus landing on the cross by
  // explicit ask. The scrim is the Dialog's own (no tab stop — the
  // recorded delta); a scrim press and Escape still close.
  return (
    <Dialog
      layout="pinned"
      title={t("shell.update.heading", { version })}
      headingId={headingId}
      headingClassName="text-title font-semibold text-foreground"
      closeLabel={t("shell.update.close")}
      closeButtonRef={closeRef}
      initialFocusRef={closeRef}
      returnFocusId={returnFocus}
      onClose={onClose}
      panelTestId="release-notes-dialog"
      panelClassName="relative flex max-h-[80vh] w-full max-w-xl flex-col rounded-[var(--radius-control)] border border-border bg-surface-container-lowest shadow-overlay [overscroll-behavior:contain]"
      headerClassName="flex items-start justify-between gap-4 border-b border-rule px-6 py-4"
      childrenClassName="flex min-h-0 flex-1 flex-col"
      crossClassName={`shrink-0 rounded-[var(--radius-sm)] p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
      closeContent={<Icon name="cross" size={16} />}
      footerClassName="flex flex-wrap items-center justify-between gap-3 border-t border-rule px-6 py-4"
      footer={
        <>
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
        </>
      }
    >
      {/* tabIndex gives the scroll region keyboard access (axe scrollable-region-focusable). */}
      <div
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the tab stop is the keyboard's way into scrolling this region (axe scrollable-region-focusable); no interactive role fits a scroll area.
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
    </Dialog>
  );
}
