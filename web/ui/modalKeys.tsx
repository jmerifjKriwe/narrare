import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactElement,
  type RefObject,
} from "react";

import { useTranslation } from "../lib/i18n";

/**
 * The modal keyboard discipline, one shell home (#895): the trap the
 * writing dialogs grew verbatim in three places — TreeDialogs'
 * `useModalKeys`, the LeaveGuardDialog's and the NewBookDialog's inline
 * keydown effects — extracted before the book-settings dialog family
 * (W4 Task 19) grew a fourth copy. The shell is the home because the
 * dialogs span capabilities (rule 1: a capability never imports another
 * capability's code).
 *
 * The shared contract is the trap population, the wrap and the Escape
 * answer's refusal: Tab wraps inside the panel at both ends, a focus
 * outside the panel is pulled back in, and Escape either closes through
 * the caller's own rule or — while the dialog refuses (`refusal`) — names
 * why instead of swallowing the key (#1024). Unmount unbinds both.
 */

/** The trap's population: every live control inside the panel, in DOM
 *  order — disabled controls and negative tabindex stay out of it. */
export const FOCUSABLE =
  'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

/** The hold sentence a dialog hands `useModalKeys` while it refuses to
 *  close: a running write outranks standing answers — it is the state the
 *  writer could not leave anyway. One home, so every dialog speaks the same
 *  two sentences (#1024). */
export function useEscapeRefusal(busy: boolean, dirty: boolean): string | undefined {
  const t = useTranslation();
  if (busy) return t("shell.modal.busyHold");
  if (dirty) return t("shell.modal.dirtyHold");
  return undefined;
}

/** Bind the modal's keyboard discipline to one panel: Tab wraps inside it
 *  at both ends; Escape answers through the caller's own rule. `enabled:
 *  false` stands the discipline down without unbinding the caller's tree —
 *  a confirm standing over the form it came from (the W6 destructive
 *  stack) suspends the form's trap so the confirm owns the keyboard.
 *
 *  `refusal` is the dialog's own reason for not closing yet (dirty or
 *  busy, in the caller's words). While it stands, Escape neither closes
 *  nor falls silent: the hook speaks the sentence through the returned
 *  notice. Render that node inside the panel — it is the dialog's own
 *  polite live region, empty until the refusal is pressed, so the words
 *  are a change a screen reader announces (a region mounted populated
 *  never speaks) and a sighted keyboard reader sees them too. The refusal
 *  lifting clears the notice; a caller without a refusal rule ignores the
 *  return value. */
export function useModalKeys(
  panelRef: RefObject<HTMLElement | null>,
  onEscape: () => void,
  { enabled = true, refusal }: { enabled?: boolean; refusal?: string } = {},
): ReactElement | null {
  const [spoken, setSpoken] = useState<string | null>(null);
  const fillTimer = useRef<number | null>(null);

  // The reason is the note's life: a dialog returned to pristine (or a
  // save that settled) takes the refusal away, and the sentence with it; a
  // reason that changed (dirty → busy) retires the older, now untrue words.
  // A suspended dialog (`enabled: false`) clears it too: the confirm standing
  // over it may leave the form dirty, and its return must not remount a
  // region already holding an old sentence. Adjusting state while rendering
  // on a changed input is React's own pattern and needs no effect round-trip.
  const previous = useRef({ refusal, enabled });
  if (previous.current.refusal !== refusal || previous.current.enabled !== enabled) {
    previous.current = { refusal, enabled };
    if (fillTimer.current !== null) {
      window.clearTimeout(fillTimer.current);
      fillTimer.current = null;
    }
    setSpoken(null);
  }

  // The spoken sentence is read through a ref inside the keydown effect, so
  // a repeated press can compare against what is on screen without
  // re-binding the listener on every render.
  const spokenRef = useRef(spoken);
  spokenRef.current = spoken;

  useEffect(() => {
    return () => {
      if (fillTimer.current !== null) {
        window.clearTimeout(fillTimer.current);
        fillTimer.current = null;
      }
    };
  }, []);

  // A layout effect, not a passive one (#1012): the dialog's heading is on
  // screen before a passive effect runs, and an Escape in that window lands
  // on the ghost's capture listener, which stands down because the overlay
  // flag is already true — so the press goes nowhere and the dialog stays.
  // Binding synchronously after the DOM mutation closes the gap: the panel's
  // Escape door exists before paint, whatever the load.
  useLayoutEffect(() => {
    if (!enabled) return;

    /** A repeated press must be a fresh change: assigning the sentence
     *  already on screen would leave the region untouched and a reader who
     *  missed the first announcement would hear nothing. The repeat clears
     *  the region now and refills it on the next task; the first press stays
     *  synchronous. */
    function speak(message: string) {
      if (spokenRef.current !== message) {
        setSpoken(message);
        return;
      }
      if (fillTimer.current !== null) window.clearTimeout(fillTimer.current);
      setSpoken(null);
      fillTimer.current = window.setTimeout(() => {
        fillTimer.current = null;
        setSpoken(message);
      }, 0);
    }

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        if (refusal !== undefined) {
          speak(refusal);
          return;
        }
        onEscape();
        return;
      }
      if (event.key !== "Tab") return;
      const panel = panelRef.current;
      if (panel === null) return;
      const nodes = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
      const active = document.activeElement;
      if (nodes.length === 0) {
        if (active === panel) event.preventDefault();
        return;
      }
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (event.shiftKey) {
        if (active === first || active === panel || !panel.contains(active)) {
          event.preventDefault();
          last?.focus();
        }
      } else if (active === last || active === panel || !panel.contains(active)) {
        event.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [panelRef, onEscape, enabled, refusal]);

  if (!enabled || refusal === undefined) return null;
  return (
    <p
      role="status"
      data-testid="modal-hold"
      className={
        spoken === null
          ? "sr-only"
          : "mt-3 rounded-[var(--radius-sm)] border border-rule bg-surface-container-low px-2.5 py-1.5 text-meta text-muted"
      }
    >
      {spoken}
    </p>
  );
}
