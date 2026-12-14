import { useEffect, useId, useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";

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
 */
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
}: {
  title: string;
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
  className?: string;
}) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const returnRef = useRef<HTMLElement | null>(null);
  const headingId = useId().replace(/:/g, "");
  const bodyId = description !== undefined ? `${headingId}-body` : undefined;
  const escapeNotice = useModalKeys(panelRef, onClose, { enabled, ...(refusal !== undefined ? { refusal } : {}) });

  // Capture the opener before focus moves in: a layout effect declared
  // ahead of the focus effect runs first, still on the opener's watch.
  useLayoutEffect(() => {
    if (returnRef.current === null && document.activeElement instanceof HTMLElement) {
      returnRef.current = document.activeElement;
    }
  }, []);

  useEffect(() => {
    const panel = panelRef.current;
    let target: HTMLElement | null = initialFocusRef?.current ?? null;
    if (target === null && panel !== null) {
      // The fallback is the first control that is not the close cross:
      // landing on the way-out of an unanswered question would be the
      // unsafe default every precedent dialog guards against.
      const nodes = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
      target = nodes.find((node) => node !== closeRef.current) ?? null;
    }
    (target ?? panel)?.focus({ preventScroll: true });
    return () => {
      const retired = retiredRef?.current === true;
      const byId =
        retired && survivorFocusId !== undefined
          ? document.getElementById(survivorFocusId)
          : openerId !== undefined
            ? document.getElementById(openerId)
            : null;
      (byId ?? returnRef.current)?.focus({ preventScroll: true });
    };
  }, [initialFocusRef, openerId, survivorFocusId, retiredRef]);

  return (
    <div
      data-testid={scrimTestId}
      role="presentation"
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]"
      onMouseDown={(event) => {
        if (scrimDismiss && event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role={role}
        aria-modal="true"
        aria-labelledby={headingId}
        aria-describedby={bodyId}
        data-testid={panelTestId}
        className={`max-h-[calc(100dvh-2rem)] w-full max-w-lg space-y-4 overflow-y-auto rounded-[var(--radius-surface)] border border-border bg-card p-6 shadow-overlay [overscroll-behavior:contain] ${className ?? ""}`}
      >
        {escapeNotice}
        <div className="flex items-start justify-between gap-2">
          <h2 id={headingId} className="font-semibold text-title text-foreground">
            {title}
          </h2>
          {showCloseButton && (
            <button
              type="button"
              ref={closeRef}
              aria-label={closeLabel}
              onClick={onClose}
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS}`}
            >
              <Icon name="cross" size={14} />
            </button>
          )}
        </div>
        {description !== undefined && (
          <p id={bodyId} className="text-body leading-relaxed text-muted">
            {description}
          </p>
        )}
        {children}
        {footer !== undefined && (
          <div className="flex items-center justify-end gap-2 border-t border-rule pt-4">{footer}</div>
        )}
      </div>
    </div>
  );
}