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

/** Tailwind's `lg` (64rem), named once for the one script that must agree
 *  with the stylesheet: the rail returns to the layout at this width. */
const DESK_QUERY = "(min-width: 64rem)";

/** The drawer door's keyboard target: the shell's focus ring. */
const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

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
  // A desk-breakpoint close owes the main landmark the focus. It cannot be
  // handed over in the listener: `main` still carries `inert` until the
  // close commits, and an inert element cannot take focus. The effect below
  // runs after that commit, when the attribute is gone.
  const focusMainOnClose = useRef(false);

  /** Every explicit close (Escape, the scrim, the drawer's own button)
   *  returns focus to the door that opened it. */
  const closeRail = useCallback(() => {
    setRailOpen(false);
    railDoorRef.current?.focus();
  }, []);

  // A window that grows past the desk breakpoint shows the standing rail
  // again; a drawer left open by the phone must not linger over the columns
  // (the workspace's own drawer rule). jsdom has no matchMedia — the frame
  // then keeps the desktop face, which is what its unit tests drive.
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
      focusMainOnClose.current = true;
      setRailOpen(false);
    };
    desk.addEventListener("change", close);
    return () => desk.removeEventListener("change", close);
  }, []);
  // The close has committed: `main` is out of `inert` and can take the
  // keyboard. An explicit close never sets the flag — it returns focus to the
  // door, which is still on screen below lg.
  useEffect(() => {
    if (railOpen || !focusMainOnClose.current) return;
    focusMainOnClose.current = false;
    document.getElementById("main")?.focus();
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
      className={`-ml-1 flex h-9 w-9 shrink-0 items-center justify-center rounded text-muted transition-colors hover:bg-surface-container-low hover:text-foreground lg:hidden ${FOCUS}`}
    >
      <Icon name="railShow" size={18} />
    </button>
  );

  return (
    <ShellOverlayProvider>
      <div className={standalone ? "contents" : "flex h-dvh flex-col"}>
        {!standalone && <TopBar railDoor={railDoor} />}
        {/* The update strip is a conditional sibling on the chrome's axis —
            never a wrapper around the outlet, so the main landmark keeps its
            constant tree depth. Standalone flows carry no release news. */}
        {!standalone && <UpdateBanner />}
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
              content inside it. tabIndex makes the landing hold focus —
              fragment navigation focuses a target only if it can. Capability
              pages load lazily, each as its own bundle chunk; the one
              boundary lives in the shell so no capability needs one, and its
              fallback is the shell's pending face — a named wait, never a
              blank page while a chunk arrives (#1034). */}
          {/* Below lg the sheet is modal over the page: the covered landmark
              is inert while it stands, so a screen reader's browse cursor
              cannot read behind it (the workspace drawer's rule for the
              editor, #1011). At the desk `railOpen` is always false. */}
          <main
            id="main"
            tabIndex={0}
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
