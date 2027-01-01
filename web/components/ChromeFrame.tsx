/**
 * The chrome frame (W4 Task 10, D15): the app-wide rail + topbar around
 * the post-setup surfaces — the shelf today, the workspace from Task 11.
 * The welcome and the wizard stay standalone (their drafts are chrome-less
 * guided flows); the shell root passes the mode per route.
 *
 * The geometry is the light stage's: the topbar spans the page above the
 * rail (its left group indented by `--rail-width` so the breadcrumb sits
 * on the content axis), the rail stands the body's full height at the
 * collapsed width and glides open as an elevated overlay — the content
 * column never moves (DESIGN.md's rail engine). The page scrolls inside
 * the one main landmark; the chrome stays.
 *
 * Below lg the rail is a drawer (#1138): it leaves the layout (`--rail-width`
 * is 0 there) and stands off-canvas until the topbar's own door opens it
 * over a scrim. That is DESIGN.md's viewport law — under 1024 the navigation
 * transforms into a sliding sheet, so a phone keeps the editor's width — and
 * it is presentation-only: the drawer is the same rail, one instance, and
 * its open state is the only thing React owns. The drawer answers Escape and
 * returns focus to the door (the rail's own `useShellOverlay`, `useModalKeys`),
 * so it behaves like every other shell overlay and the page under it stands
 * its own traps down (#1135).
 *
 * The main landmark sits at a CONSTANT tree depth in both modes, the
 * chrome parts conditional siblings around it: the router's pathname
 * flips before its matches swap mid-navigation, and a branch that moved
 * the outlet would remount the page being left — re-firing its effects
 * (the provisioning step's one POST among them). Standalone, the wrappers
 * are `display: contents` — layout-transparent, the guided flows full-bleed
 * exactly as before.
 */
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { useTranslation } from "../lib/i18n";
import { ShellOverlayProvider } from "../lib/shellOverlays";
import { Icon } from "../ui/icons";
import { IconRail } from "./IconRail";
import { ShellStatus } from "./ShellStatus";
import { TopBar } from "./TopBar";
import { UpdateBanner } from "./UpdateBanner";
import { FOCUS } from "../ui/card";

/** Tailwind's `lg` (64rem), named once for the one script that must agree
 *  with the stylesheet: the rail returns to the layout at this width. */
const DESK_QUERY = "(min-width: 64rem)";

export function ChromeFrame({
  standalone = false,
  children,
}: {
  /** The guided flows (`/setup/*`) wear no chrome. */
  standalone?: boolean;
  children: ReactNode;
}) {
  const t = useTranslation();
  // The rail drawer's open state — presentation only. The rail itself is one
  // instance at every width; the stylesheet turns it into a drawer below lg.
  const [railOpen, setRailOpen] = useState(false);
  const railDoorRef = useRef<HTMLButtonElement | null>(null);
  // The breakpoint listener reads the drawer's state without re-binding.
  const railOpenRef = useRef(railOpen);
  railOpenRef.current = railOpen;
  // A close cannot focus its target in the same tick: the door lives in the
  // header the drawer made inert, and `main` is inert too, until the close
  // commits. This names where the keyboard goes once that commit has landed;
  // an explicit close hands it to the door, the desk breakpoint to `main`.
  const focusAfterClose = useRef<"door" | "main" | null>(null);

  /** Every explicit close (Escape, the scrim, the drawer's own button)
   *  returns focus to the door that opened it. */
  const closeRail = useCallback(() => {
    if (!railOpenRef.current) return;
    focusAfterClose.current = "door";
    setRailOpen(false);
  }, []);

  // A window that grows past the desk breakpoint shows the standing rail
  // again; a drawer left open by the phone must not linger over the columns
  // (the workspace's own drawer rule). The Vitest matchMedia baseline is a
  // no-match list, so the frame keeps the desktop face its unit tests drive;
  // the guard also covers engines without matchMedia.
  //
  // The focus moves with it: the door is `lg:hidden`, so a focus left on it
  // would fall to <body> the moment the breakpoint hides it. The main
  // landmark already carries `tabIndex={0}` and is the page's own landing
  // target (fragment navigation uses it), so the keyboard is handed there —
  // the only element that exists on both sides of the breakpoint.
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const desk = window.matchMedia(DESK_QUERY);
    const close = () => {
      if (!desk.matches || !railOpenRef.current) return;
      focusAfterClose.current = "main";
      setRailOpen(false);
    };
    desk.addEventListener("change", close);
    return () => desk.removeEventListener("change", close);
  }, []);
  // The close has committed: the header and `main` are out of `inert`, so the
  // named target can take the keyboard.
  useEffect(() => {
    if (railOpen) return;
    const target = focusAfterClose.current;
    if (target === null) return;
    focusAfterClose.current = null;
    if (target === "door") railDoorRef.current?.focus();
    else document.getElementById("main")?.focus();
  }, [railOpen]);

  // The door rides in the topbar's left group, ahead of the breadcrumb, and
  // is only there below lg (the standing rail has no door). Its name is the
  // nav landmark's own word; `aria-expanded` carries the state.
  const railDoor = standalone ? undefined : (
    <button
      type="button"
      ref={railDoorRef}
      aria-label={t("shell.nav.label")}
      aria-haspopup="dialog"
      aria-expanded={railOpen}
      aria-controls="shell-rail"
      onClick={() => setRailOpen(true)}
      className={`-ml-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground lg:hidden ${FOCUS}`}
    >
      <Icon name="railShow" size={18} />
    </button>
  );

  return (
    <ShellOverlayProvider>
      {/* The skip link (D5): the settled chrome's first focusable element,
          pointing at the one main landmark below — on standalone routes at the
          #skip-destination sentinel each banner header renders last, so
          the next Tab reaches content, not banner controls. It renders only here —
          the boot branch in the shell root is transient and carries none —
          and it stands down with the rail drawer while the sheet covers
          the page. SR-only until focused, then a visible door (W7 shell
          layout also pads the full-bleed frame for the safe-area insets). */}
      <a
        href={standalone ? "#skip-destination" : "#main"}
        inert={railOpen}
        className={`sr-only focus:not-sr-only focus:fixed focus:left-[calc(1rem+env(safe-area-inset-left))] focus:top-[calc(1rem+env(safe-area-inset-top))] focus:z-[60] focus:rounded-[var(--radius-sm)] focus:border focus:border-border focus:bg-panel focus:px-3 focus:py-2 text-body focus:font-medium focus:text-foreground ${FOCUS}`}
      >
        {t("shell.skipToContent")}
      </a>
      <div
        className={
          standalone
            ? "contents"
            : "flex h-dvh flex-col [padding-top:env(safe-area-inset-top)] [padding-bottom:env(safe-area-inset-bottom)] [padding-left:env(safe-area-inset-left)] [padding-right:env(safe-area-inset-right)]"
        }
      >
        {/* While the sheet stands it covers the bar and the release strip as
            much as the page: both go inert with `main`, so a screen reader
            cannot browse or activate controls behind it (the WAI modal
            pattern; the drawer has no `aria-modal` of its own). */}
        {!standalone && <TopBar railDoor={railDoor} inert={railOpen} />}
        {/* The update strip is a conditional sibling on the chrome's axis —
            never a wrapper around the outlet, so the main landmark keeps its
            constant tree depth. Standalone flows carry no release news. */}
        {!standalone && <UpdateBanner inert={railOpen} />}
        <div className={standalone ? "contents" : "flex flex-1 overflow-hidden"}>
          {/* Below lg the wrapper leaves the layout (`contents`) and the rail
              stands fixed as the drawer; from lg it is the rail's offset —
              the collapsed width on a fine pointer, the open rail's own where
              there is no hover (the token's media). The scrim is the drawer's
              only backdrop and sits under the rail, over the page's own
              drawers (the workspace's z-40). */}
          {!standalone && (
            <>
              {railOpen && (
                <div
                  data-testid="rail-scrim"
                  aria-hidden="true"
                  onClick={closeRail}
                  className="fixed inset-0 z-[45] bg-scrim lg:hidden"
                />
              )}
              <div className="max-lg:contents lg:relative lg:w-[var(--rail-width)] lg:shrink-0">
                <IconRail drawerOpen={railOpen} onDrawerClose={closeRail} />
              </div>
            </>
          )}
          {/* The shell owns the page's one main landmark; routes render
              content inside it. `tabIndex={-1}` keeps it focusable as a
              programmatic target — fragment navigation focuses a target only
              if it can, and the drawer's desk-breakpoint close hands the
              keyboard here — without making the landmark a tab stop (the
              affordance is for skip-link targets, not a control; Sonar
              typescript:S6845). Capability pages load lazily, each as its
              own bundle chunk; the one boundary lives in the shell so no
              capability needs one, and its fallback is the shell's pending
              face — a named wait, never a blank page while a chunk arrives
              (#1034). */}
          {/* Below lg the sheet is modal over the page: the covered landmark
              is inert while it stands, so a screen reader's browse cursor
              cannot read behind it (the workspace drawer's rule for the
              editor, #1011). At the desk `railOpen` is always false. */}
          <main
            id="main"
            tabIndex={-1}
            inert={railOpen}
            className={standalone ? undefined : "flex-1 overflow-y-auto"}
          >
            <Suspense fallback={<ShellStatus testId="shell-route-loading" label={t("shell.loadingPage")} />}>
              {children}
            </Suspense>
          </main>
        </div>
      </div>
    </ShellOverlayProvider>
  );
}
