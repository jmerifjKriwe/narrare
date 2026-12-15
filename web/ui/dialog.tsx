import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type ReactElement,
  type ReactNode,
  type RefObject,
} from "react";

import { FOCUS } from "./card";
import { Icon } from "./icons";
import { FOCUSABLE, useModalKeys } from "./modalKeys";

/**
 * The shared Dialog (Task 4, D6/W6): one scrim standard — the token scrim
 * at the one blur the hand-rolled dialogs converged on — retiring the
 * sixteen copied scrims at migration (Tasks 5-10). The keyboard discipline
 * is the shell's `useModalKeys`: Tab wraps, Escape answers through the
 * caller's rule or speaks the refusal, and `enabled: false` suspends the
 * trap while a stacked confirm owns the keyboard. Focus lands on
 * `initialFocusRef` (the safe answer, the first field), else the panel's
 * first control — the close cross never counts as the landing target —
 * else the panel; every close returns it to the opener, by `openerId`
 * when the caller names one (the knowledge Modal's contract), or to
 * `survivorFocusId` when the write retired the opener (`retiredRef`),
 * else to whatever held focus at mount. `overscroll-behavior: contain`
 * on scrim and panel (W6). No motion of its own: appearing is instant,
 * which is the reduced-motion face too (D4).
 *
 * Issue #1397 extends it with face-replacement slots: `panelClassName`,
 * `scrimClassName`, `headingClassName`, `crossClassName`,
 * `headerClassName`, `footerClassName` and (pinned only)
 * `childrenClassName` each REPLACE their default class string wholesale,
 * widths included, so a migrated bespoke face stays class-identical while
 * adopting this keyboard/focus/scrim discipline. `suspended` stands the
 * trap down and inerts the panel while a stacked dialog owns the
 * keyboard; unsuspending re-runs the landing without firing the unmount
 * return. `returnFocusId` is read through a ref at unmount, so a fresh
 * callback identity per render never moves focus. `layout="pinned"` is
 * the flex-column face with shrink-0 header/footer and a scrollable
 * children region; the default `"scroll"` layout is unchanged. The
 * heading row renders only when a cross or a beside/leading badge stands
 * beside it; with neither, the heading is a bare block. Beside groups the
 * heading and its badge in one flex group so the two stay adjacent;
 * leading puts the badge left of one column holding heading over
 * description. An explicit descriptionId is always honoured (the
 * caller's assertion that its body node renders); the generated
 * aria-describedby id is set only when the primitive renders the
 * description node. A custom heading node requires headingId
 * (the node's own id) so aria-labelledby always resolves.
 */
const SCRIM_CLASS =
  "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]";
const PANEL_CLASS_SCROLL =
  "max-h-[calc(100dvh-2rem)] w-full max-w-lg space-y-4 overflow-y-auto rounded-[var(--radius-surface)] border border-border bg-card p-6 shadow-overlay [overscroll-behavior:contain]";
const PANEL_CLASS_PINNED =
  "flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden w-full max-w-lg rounded-[var(--radius-surface)] border border-border bg-card shadow-overlay [overscroll-behavior:contain]";
const HEADER_CLASS_SCROLL = "flex items-start justify-between gap-2";
const HEADER_CLASS_PINNED = "flex shrink-0 items-start justify-between gap-2 px-6 pt-6";
const CHILDREN_CLASS_PINNED = "min-h-0 flex-1 overflow-y-auto px-6 py-4 [overscroll-behavior:contain]";
const FOOTER_CLASS_SCROLL = "flex items-center justify-end gap-2 border-t border-rule pt-4";
const FOOTER_CLASS_PINNED = "flex shrink-0 items-center justify-end gap-2 border-t border-rule px-6 py-4";
const HEADING_CLASS = "font-semibold text-title text-foreground";
const HEADING_GROUP_CLASS = "flex min-w-0 items-center gap-2";
const HEADING_COLUMN_CLASS = "flex min-w-0 flex-1 flex-col gap-1";
const DESCRIPTION_CLASS = "text-body leading-relaxed text-muted";
const CROSS_CLASS = `flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;

type DialogBaseProps = {
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  onClose: () => void;
  /** The close cross's accessible name, in the caller's catalog. */
  closeLabel: string;
  showCloseButton?: boolean;
  openerId?: string;
  /** Where focus lands when the opener retired with the write. */
  survivorFocusId?: string;
  retiredRef?: RefObject<boolean>;
  /** While it stands, Escape speaks this sentence instead of closing. */
  refusal?: string;
  /** Suspend the trap while a stacked dialog owns the keyboard. */
  enabled?: boolean;
  scrimDismiss?: boolean;
  role?: "dialog" | "alertdialog";
  initialFocusRef?: RefObject<HTMLElement | null>;
  scrimTestId?: string;
  panelTestId?: string;
  /** Legacy append to the default panel string; ignored when
   *  `panelClassName` replaces the panel wholesale. */
  className?: string;
  /** REPLACES the whole panel class string, widths included. */
  panelClassName?: string;
  /** REPLACES the scrim class string. */
  scrimClassName?: string;
  /** REPLACES the <h2> class string (title branch). */
  headingClassName?: string;
  /** REPLACES the cross class string. */
  crossClassName?: string;
  /** Replaces the cross glyph node; default is the 14px cross icon. */
  closeContent?: ReactNode;
  /** REPLACES the heading-row class string. */
  headerClassName?: string;
  /** Beside placement only: REPLACES the heading+badge group class string. */
  headingGroupClassName?: string;
  /** Leading placement only: REPLACES the heading-over-description column
   *  class string wholesale; an empty string renders a bare column. */
  leadingColumnClassName?: string;
  /** REPLACES the footer wrapper class string. */
  footerClassName?: string;
  /** Pinned layout only: REPLACES the children region class string. */
  childrenClassName?: string;
  /** Hold the cross: real `disabled`, click suppressed. */
  closeDisabled?: boolean;
  /** The caller's node, rendered bare with no wrapper classes. */
  badge?: ReactNode;
  /** "above" (default): badge over the heading. "beside": badge grouped
   *  with the heading in the heading row. "leading": badge left of one
   *  column holding heading over description, cross after the column. */
  badgePlacement?: "above" | "beside" | "leading";
  /** Overrides the generated description id (`aria-describedby` target).
   *  Always honoured when given, with or without a description string:
   *  the caller's assertion that its body node renders (e.g. in children). */
  descriptionId?: string;
  /** Full-width strip above the heading row, inside the panel. */
  topSlot?: ReactNode;
  /** A stacked dialog owns the keyboard: trap stood down, panel inert,
   *  scrim hidden from pointers and assistive tech; unsuspending re-runs
   *  the landing focus without firing the unmount return. */
  suspended?: boolean;
  /** First say in the unmount return, read through a ref at unmount:
   *  a fresh identity per render never moves focus. Returning `null`
   *  falls through to the survivor/opener rule. */
  returnFocusId?: () => string | null;
  /** `"scroll"` (default) is today's face; `"pinned"` is the flex-column
   *  face with shrink-0 header/footer and a scrollable children region. */
  layout?: "scroll" | "pinned";
  /** Forwarded to the cross button. */
  closeButtonRef?: RefObject<HTMLButtonElement | null>;
  /** Landing focus scrolls its target into view (plain `.focus()`, the
   *  BASE bespoke-Modal spelling) instead of today's `preventScroll`.
   *  Default false: the shared landing never scrolls the page. */
  landingScroll?: boolean;
};

/**
 * The heading contract, discriminated so `aria-labelledby` always resolves:
 * either the string `title` (the primitive renders the <h2>, with an
 * optional `headingId` override), or a custom `heading` node together with
 * a required `headingId` — the caller's node must carry that id.
 */
export type DialogProps = DialogBaseProps &
  (
    | {
        title: string;
        heading?: undefined;
        /** Overrides the generated heading id (`aria-labelledby` target). */
        headingId?: string;
      }
    | {
        heading: ReactElement;
        /** Required with a custom heading: the id the heading node carries,
         *  so `aria-labelledby` resolves to it. */
        headingId: string;
        title?: undefined;
      }
  );

export function Dialog({
  title,
  description,
  children,
  footer,
  onClose,
  closeLabel,
  showCloseButton = true,
  openerId,
  survivorFocusId,
  retiredRef,
  refusal,
  enabled = true,
  scrimDismiss = true,
  role = "dialog",
  initialFocusRef,
  scrimTestId = "dialog-scrim",
  panelTestId,
  className,
  panelClassName,
  scrimClassName,
  headingClassName,
  crossClassName,
  closeContent,
  headerClassName,
  headingGroupClassName,
  leadingColumnClassName,
  footerClassName,
  childrenClassName,
  closeDisabled = false,
  badge,
  badgePlacement = "above",
  headingId,
  descriptionId,
  heading,
  topSlot,
  suspended = false,
  returnFocusId,
  layout = "scroll",
  closeButtonRef,
  landingScroll = false,
}: DialogProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const returnRef = useRef<HTMLElement | null>(null);
  const generatedHeadingId = useId().replace(/:/g, "");
  const resolvedHeadingId = headingId ?? generatedHeadingId;
  // An explicit descriptionId is always honoured: it is the caller's
  // assertion that its body node renders (e.g. inside children). The
  // generated id is set only when the primitive renders the description.
  const resolvedDescriptionId =
    descriptionId ?? (description !== undefined ? `${resolvedHeadingId}-body` : undefined);
  const escapeNotice = useModalKeys(panelRef, onClose, {
    enabled: enabled && !suspended,
    ...(refusal !== undefined ? { refusal } : {}),
  });

  // The unmount return reads the latest caller answers through refs, so
  // a fresh `returnFocusId` identity (or a changed opener/survivor) never
  // re-subscribes anything or moves focus mid-life; only unmount fires it.
  const returnFocusIdRef = useRef(returnFocusId);
  returnFocusIdRef.current = returnFocusId;
  const openerIdRef = useRef(openerId);
  openerIdRef.current = openerId;
  const survivorFocusIdRef = useRef(survivorFocusId);
  survivorFocusIdRef.current = survivorFocusId;
  const retiredRefPropRef = useRef(retiredRef);
  retiredRefPropRef.current = retiredRef;

  // Capture the opener before focus moves in: a layout effect declared
  // ahead of the focus effect runs first, still on the opener's watch.
  useLayoutEffect(() => {
    if (returnRef.current === null && document.activeElement instanceof HTMLElement) {
      returnRef.current = document.activeElement;
    }
  }, []);

  // Landing: on mount, and again when a suspension lifts
  // (true -> false). While suspended nothing lands, and suspending itself
  // never fires the unmount return below.
  useEffect(() => {
    if (suspended) return;
    const panel = panelRef.current;
    let target: HTMLElement | null = initialFocusRef?.current ?? null;
    if (target === null && panel !== null) {
      // The fallback is the first control that is not the close cross:
      // landing on the way-out of an unanswered question would be the
      // unsafe default every precedent dialog guards against.
      const nodes = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
      target = nodes.find((node) => node !== closeRef.current) ?? null;
    }
    const landingTarget = target ?? panel;
    if (landingTarget === null) return;
    if (landingScroll) landingTarget.focus();
    else landingTarget.focus({ preventScroll: true });
  }, [initialFocusRef, suspended, landingScroll]);

  // The return: unmount only, never a suspend toggle or a prop-identity
  // change. Precedence: `returnFocusId` -> retired+`survivorFocusId` ->
  // `openerId` -> whatever held focus at mount.
  useEffect(() => {
    return () => {
      const requestedId = returnFocusIdRef.current?.() ?? null;
      let byId = requestedId !== null ? document.getElementById(requestedId) : null;
      if (byId === null) {
        const retired = retiredRefPropRef.current?.current === true;
        byId =
          retired && survivorFocusIdRef.current !== undefined
            ? document.getElementById(survivorFocusIdRef.current)
            : openerIdRef.current !== undefined
              ? document.getElementById(openerIdRef.current)
              : null;
      }
      (byId ?? returnRef.current)?.focus({ preventScroll: true });
    };
  }, []);

  const pinned = layout === "pinned";
  const layoutPanelClass = pinned ? PANEL_CLASS_PINNED : PANEL_CLASS_SCROLL;
  const panelClass =
    panelClassName ?? (className !== undefined ? `${layoutPanelClass} ${className}` : layoutPanelClass);
  const scrimBase = scrimClassName ?? SCRIM_CLASS;
  const scrimClass = suspended ? `${scrimBase} pointer-events-none` : scrimBase;

  const headingNode =
    heading ??
    (title !== undefined ? (
      <h2 id={resolvedHeadingId} className={headingClassName ?? HEADING_CLASS}>
        {title}
      </h2>
    ) : null);
  const badgePresent = badge !== undefined && badge !== null;
  const badgeBeside = badgePresent && badgePlacement === "beside";
  const badgeLeading = badgePresent && badgePlacement === "leading";
  const showHeaderRow = showCloseButton || badgeBeside || badgeLeading;
  const crossButton = showCloseButton ? (
    <button
      type="button"
      ref={(node) => {
        closeRef.current = node;
        if (closeButtonRef !== undefined) closeButtonRef.current = node;
      }}
      aria-label={closeLabel}
      disabled={closeDisabled}
      onClick={() => {
        if (!closeDisabled) onClose();
      }}
      className={crossClassName ?? CROSS_CLASS}
    >
      {closeContent ?? <Icon name="cross" size={14} />}
    </button>
  ) : null;
  const descriptionNode =
    description !== undefined ? (
      <p id={resolvedDescriptionId} className={DESCRIPTION_CLASS}>
        {description}
      </p>
    ) : null;
  const headerClass = headerClassName ?? (pinned ? HEADER_CLASS_PINNED : HEADER_CLASS_SCROLL);
  const headingBlock = badgeLeading ? (
    <div className={headerClass}>
      {badge}
      <div className={leadingColumnClassName ?? HEADING_COLUMN_CLASS}>
        {headingNode}
        {descriptionNode}
      </div>
      {crossButton}
    </div>
  ) : showHeaderRow ? (
    <div className={headerClass}>
      {badgeBeside ? (
        <div className={headingGroupClassName ?? HEADING_GROUP_CLASS}>
          {headingNode}
          {badge}
        </div>
      ) : (
        headingNode
      )}
      {crossButton}
    </div>
  ) : (
    headingNode
  );
  const footerNode =
    footer !== undefined ? (
      <div className={footerClassName ?? (pinned ? FOOTER_CLASS_PINNED : FOOTER_CLASS_SCROLL)}>{footer}</div>
    ) : null;
  const childrenRegion = pinned ? (
    <div className={childrenClassName ?? CHILDREN_CLASS_PINNED}>
      {escapeNotice}
      {!badgeLeading && descriptionNode}
      {children}
    </div>
  ) : null;

  return (
    <div
      data-testid={scrimTestId}
      role="presentation"
      aria-hidden={suspended || undefined}
      className={scrimClass}
      onMouseDown={(event) => {
        // A dismissing press prevents the pointer default BEFORE closing
        // (#1426): the browser's mousedown default would blur the pending
        // unmount return. Suspended/no-dismiss presses keep the default.
        if (!suspended && scrimDismiss && event.target === event.currentTarget) {
          event.preventDefault();
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role={role}
        aria-modal="true"
        aria-labelledby={resolvedHeadingId}
        aria-describedby={resolvedDescriptionId}
        data-testid={panelTestId}
        inert={suspended}
        className={panelClass}
      >
        {topSlot}
        {!pinned && escapeNotice}
        {badgePresent && badgePlacement === "above" ? badge : null}
        {headingBlock}
        {!pinned && !badgeLeading && descriptionNode}
        {pinned ? childrenRegion : children}
        {footerNode}
      </div>
    </div>
  );
}
