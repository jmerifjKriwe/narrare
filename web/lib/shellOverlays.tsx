/**
 * The shell's overlay registry (#1135): the chrome sits outside the route's
 * tree, so a capability page cannot see that a shell menu or dialog stands
 * open. The page already hands its own overlays to the writing ghost through
 * one `overlayOpen` flag (#1012) — this registry is the missing shell half of
 * that contract.
 *
 * `ChromeFrame` provides the registry. A shell overlay calls
 * `useShellOverlay(open)` while it can own Escape; a page reads
 * `useShellOverlaysOpen()` and folds it into the same flag it gives the
 * ghost. Outside a provider both hooks are inert (closed, no-op), so a chrome
 * part still renders on its own in a test or a standalone shell mode.
 *
 * The registry is a set, not a boolean: two shell overlays may stand at once
 * (a topbar menu opened over a release-notes dialog is one press away from
 * being the foreground one), and the last one to close turns the flag off.
 */
import {
  createContext,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

type Registry = {
  register: (id: symbol) => () => void;
};

const RegistryContext = createContext<Registry | null>(null);
const OverlaysOpenContext = createContext(false);

/** Provides the shell-overlay registry to the chrome and the page it frames.
 *  The registry object is stable; the open flag re-renders its readers only. */
export function ShellOverlayProvider({ children }: { children: ReactNode }) {
  const [ids, setIds] = useState<ReadonlySet<symbol>>(() => new Set());
  const registry = useMemo<Registry>(
    () => ({
      register(id) {
        setIds((previous) => {
          if (previous.has(id)) return previous;
          const next = new Set(previous);
          next.add(id);
          return next;
        });
        return () => {
          setIds((previous) => {
            if (!previous.has(id)) return previous;
            const next = new Set(previous);
            next.delete(id);
            return next;
          });
        };
      },
    }),
    [],
  );
  return (
    <RegistryContext.Provider value={registry}>
      <OverlaysOpenContext.Provider value={ids.size > 0}>{children}</OverlaysOpenContext.Provider>
    </RegistryContext.Provider>
  );
}

/** Registers this shell overlay while it stands and is able to own Escape.
 *  The id is per component instance, so an overlay that remounts cannot free
 *  another one's registration.
 *
 *  A layout effect, not a passive one: opening a menu must reach the page's
 *  capture-phase listener before the browser can dispatch the next key, not
 *  after paint. The provider's state update flushes synchronously inside this
 *  commit, so the page's `overlayOpen` is true by the time the menu is on
 *  screen (#1135 review). */
export function useShellOverlay(open: boolean): void {
  const registry = useContext(RegistryContext);
  // One symbol for the component's life: a `useRef(Symbol(...))` would build
  // and throw away a fresh symbol on every render (#1135 review).
  const [id] = useState(() => Symbol("shell-overlay"));
  const warned = useRef(false);
  useLayoutEffect(() => {
    if (registry === null) {
      // A shell menu mounted outside the provider silently fails to register
      // and brings the #1135 defect back. The guard test covers every chrome
      // menu; the release-notes dialog is pinned in UpdateBanner.test.tsx.
      // This line covers a mis-mounted consumer in the dev server: once per
      // mounted hook, DEV only, dropped from production.
      if (open && import.meta.env.DEV && !warned.current) {
        warned.current = true;
        console.warn(
          "useShellOverlay is outside ShellOverlayProvider: an open shell overlay is not registered (#1135).",
        );
      }
      return;
    }
    if (!open) return;
    return registry.register(id);
  }, [open, registry, id]);
}

/** Whether any shell overlay stands. A page folds this into its own
 *  `overlayOpen`, so a foreground surface answers Escape before the page's
 *  own capture-phase listener (#1135). Closed without a provider. */
export function useShellOverlaysOpen(): boolean {
  return useContext(OverlaysOpenContext);
}
