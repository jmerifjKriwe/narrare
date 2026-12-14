/**
 * The icon rail — the W4 chrome draft (`chrome-rail-topbar`, light face
 * wins; the dark face rides the token ladder) ported onto the shell's
 * tokens: 64px collapsed, gliding to 168px on hover/focus-within (the
 * coarse pointer stands open, `--rail-width`), an elevated overlay that
 * never pushes the content column (DESIGN.md's rail engine). Below lg the
 * same rail is the shell's drawer (#1138), off-canvas until the topbar's
 * door opens it; the drawer prop and the `max-lg:` variants carry that face,
 * and at the desk they never apply.
 *
 * Top to bottom: the brand monogram (the way home), the book switcher —
 * the active novel's cover chip and name, an `unfold_more` menu of the
 * user's real novels (the cover system's pigment at chip size, the row's
 * own genre/progress/chapter facts, never the draft's mock figures) — the
 * nav (Bücherregal live with its per-route active face; Editor and Wissen
 * live with the workspace and the lore graph; Planung live with the
 * planning wave's chronology — W6 Task 3, the Wissen ruling; Einstellungen
 * live with the settings surface (W7 Task 3), the one global door — no book
 * param — wearing its active face on `/settings`), and the foot: the sync
 * dot (the LIVE autosave owner's face, `saveStatus.ts` — Task 12 wired it;
 * tile 3's three states), the real tri-state theme toggle (system → light →
 * dark, through the shared `useTheme` seam — the settings page's appearance
 * cards ride the same write), and the user block (author_name → email
 * fallback, initials, NO tier — the drafts pin „KEIN Tier").
 *
 * The switcher's menu docks 4px off the chip (tile 2) and escapes the
 * rail's clip with fixed positioning; its book rows navigate to the
 * book's workspace (`/novels/$novelId`, W4 Task 11) — the shelf stays the
 * new-book action's target, the create dialog is writing's across a
 * boundary the shell does not cross. The menu keeps the quick menu's
 * popover discipline: arrows walk with wrap, Escape closes and returns
 * focus, an outside press closes without stealing focus.
 *
 * The nav's Editor door is live with the workspace (Task 11): it opens
 * the active book's workspace and wears the active face on a workspace
 * route; with no book standing it waits honestly disabled. The Wissen door
 * is live with the lore graph (W5 Task 3): it opens the active book's graph
 * and wears the active face on any knowledge surface — the graph, the
 * dossiers (W5 Task 5) or the sources archive (W5 Task 6), one area with
 * three surfaces. The Planung door is live with the chronology (W6 Task 3,
 * the same ruling): it opens the active book's timeline and wears the
 * active face on any planning surface — the timeline today, the storyboard
 * and the causality strip as their tasks land. The Einstellungen door is
 * live with the settings surface (W7 Task 3): global, so it opens with or
 * without a book, and every settings route — the hub and its subpages
 * (#981) — wears its active face.
 *
 * The user block stays display-only here: the drafted user menu (W7 Task 3)
 * lives on the topbar, where the settings-allgemein draft draws the tile.
 *
 * Icon faces (spec §6.9): the draft's Material names pin concepts, the app
 * keeps its own glyphs — collections_bookmark → bookmarkCollection,
 * edit_note → editNote, hub → hub, schema → schema, settings → settings,
 * unfold_more → unfoldMore, dark_mode → theme.
 */
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";

import type { Novel } from "../lib/api/client";
import { PALETTE } from "../lib/cover/BookCover";
import { coverModel } from "../lib/cover/cover";
import { useTranslation, type MessageKey } from "../lib/i18n";
import { useSettingsQuery, useTheme } from "../lib/query";
import { SAVE_FACES, SAVE_TONE_CLASS, useSaveStatus } from "../lib/saveStatus";
import { useShellOverlay } from "../lib/shellOverlays";
import type { Theme } from "../lib/theme";
import { Icon, type IconName } from "../ui/icons";
import { useModalKeys } from "../ui/modalKeys";
import { initialsFrom, useChromeNovels } from "./chrome";
import { FOCUS, SERIF } from "../ui/card";

/** The expanded rail's labels: zero width and invisible while collapsed,
 *  revealed as the rail glides open — and always open on a coarse pointer,
 *  which has no hover to open it with. The reveal is instant on purpose:
 *  an opacity fade would spend the glide at partial opacity, where the
 *  ink's AA contrast blends below the floor (the axe gate measures the
 *  live DOM, mid-transition included); the width glide carries the
 *  drafted motion. */
const LABEL =
  "w-0 overflow-hidden whitespace-nowrap opacity-0 transition-[width] duration-200 group-hover/rail:w-auto group-hover/rail:opacity-100 group-focus-within/rail:w-auto group-focus-within/rail:opacity-100 pointer-coarse:w-auto pointer-coarse:opacity-100 max-lg:w-auto max-lg:opacity-100";

/** The nav's five entries in the draft's order. The shelf has its route;
 *  the editor, Wissen and Planung doors resolve the active book's surface
 *  at render (workspace, lore graph, chronology); Einstellungen is the one
 *  global door (W7 Task 3) — the settings surface is its own target. */
const NAV: readonly {
  label: MessageKey;
  icon: IconName;
  to?: string;
  note?: MessageKey;
}[] = [
  { label: "shell.nav.shelf", icon: "bookmarkCollection", to: "/" },
  { label: "shell.nav.editor", icon: "editNote", note: "shell.nav.editor.note" },
  { label: "shell.nav.knowledge", icon: "hub", note: "shell.nav.knowledge.note" },
  { label: "shell.nav.planning", icon: "schema", note: "shell.nav.planning.note" },
  { label: "shell.nav.settings", icon: "settings", to: "/settings" },
];

/** The novel status words the menu's progress meta speaks — the shelf's
 *  own vocabulary, read from the merged catalog (the key union is
 *  compile-checked, so a dropped key fails the build, never silently).
 *  The chrome and the shelf render the same row's same words; the
 *  vocabulary consolidates into the shell when the workspace lands. */
const STATUS_KEYS: Record<string, MessageKey> = {
  draft: "writing.shelf.status.draft",
  revision: "writing.shelf.status.revision",
  final: "writing.shelf.status.final",
};

/** The cover chip: the cover system's channel pigment and monogram at the
 *  draft's chip size — the model decides, the palette stays the one literal
 *  record (R2), never a second palette. The monogram is visible text, so it
 *  is NOT aria-hidden: the switcher's name carries it explicitly, and the
 *  menu rows' name-from-content picks it up — both agree with what the eye
 *  sees (WCAG 2.5.3). */
function CoverChip({ novel, className }: { novel: Novel; className: string }) {
  const model = coverModel({ title: novel.title, genre: novel.genre, size: "mini" });
  const palette = PALETTE[model.channel];
  return (
    <span
      className={`flex shrink-0 items-center justify-center rounded-[var(--radius-sm)] ${palette.ground} ${palette.ink} ${className}`}
    >
      <span className={`${SERIF} [font-size:var(--cover-font-7)] font-bold leading-none`}>{model.monogramText}</span>
    </span>
  );
}

/** The theme cycle's three states: the row's null is the system's own.
 *  The write rides the shared `useTheme` seam — the settings page's
 *  appearance cards make the same PATCH through the same door. */
const THEME_CYCLE: Record<"system" | Theme, { next: Theme | null; name: MessageKey }> = {
  system: { next: "light", name: "shell.theme.system" },
  light: { next: "dark", name: "shell.theme.light" },
  dark: { next: null, name: "shell.theme.dark" },
};

export function IconRail({
  drawerOpen = false,
  onDrawerClose,
}: {
  /** Below lg the rail is the shell's drawer (#1138): the frame owns this
   *  flag, the topbar's door sets it, and this component renders the
   *  sliding face. At lg and up it is always false — the rail stands. */
  drawerOpen?: boolean;
  /** The drawer's one close path (Escape, its own button): the frame hides
   *  it and returns focus to the door. */
  onDrawerClose?: () => void;
} = {}) {
  const t = useTranslation();
  const navigate = useNavigate();
  const { novels, active, bookId } = useChromeNovels();
  const settings = useSettingsQuery();
  // The live sync owner (Task 12): one state, the rail foot, the topbar
  // chip and the editor foot read the same hook.
  const saveStatus = useSaveStatus();
  const saveFace = SAVE_FACES[saveStatus];
  const saveTone = SAVE_TONE_CLASS[saveFace.tone];
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  // The Wissen door's active face: the knowledge area is matched — the
  // graph, the dossiers or the sources route (the route ids, never a parsed
  // pathname — the chrome's own discipline). One area, three surfaces
  // (W5 Tasks 3/5/6).
  const knowledgeActive = useRouterState({
    select: (state) =>
      state.matches.some(
        (match) =>
          match.routeId === "/novels/$novelId/knowledge/graph" ||
          match.routeId === "/novels/$novelId/knowledge/dossiers" ||
          match.routeId === "/novels/$novelId/knowledge/sources",
      ),
  });
  // The Planung door's active face: the planning area is matched the same
  // way — the chronology today, the storyboard and the causality strip as
  // their tasks land (W6). One area, three surfaces, the Wissen pattern.
  const planningActive = useRouterState({
    select: (state) =>
      state.matches.some(
        (match) =>
          match.routeId === "/novels/$novelId/planning/timeline" ||
          match.routeId === "/novels/$novelId/planning/storyboard" ||
          match.routeId === "/novels/$novelId/planning/causality",
      ),
  });
  // The Einstellungen door's active face: the settings area is matched — the
  // hub and its two subpages (#981) are one location (the route ids, never a
  // parsed pathname — the chrome's own discipline). One area, three surfaces.
  // The statistics page (#1037): writing's second shelf surface. The shelf
  // door marks the writing area there by its path, as the shelf door itself
  // is exact — the top bar's statistics face reads the same path.
  const statisticsActive = pathname === "/statistics";
  const settingsActive = useRouterState({
    select: (state) =>
      state.matches.some(
        (match) =>
          match.routeId === "/settings" ||
          match.routeId === "/settings/ai-regeln" ||
          match.routeId === "/settings/prompts",
      ),
  });

  // The drawer's one close path, stable for the trap: the frame hides the
  // sheet and hands focus back to the topbar's door.
  const closeDrawer = useCallback(() => onDrawerClose?.(), [onDrawerClose]);
  // A door that does not change the route (the current book's Editor, say)
  // must still fold the drawer: the pathname rule below only sees real
  // navigation. At lg the drawer is never open, so the doors carry nothing.
  const onNavigate = drawerOpen ? closeDrawer : undefined;
  const panelRef = useRef<HTMLElement | null>(null);
  const drawerCloseRef = useRef<HTMLButtonElement | null>(null);
  // The open drawer is a shell overlay like the menus: the page under it
  // stands its ghost and its own traps down (#1135). The drawer's trap
  // yields to the book switcher's menu while that stands — innermost first,
  // the registry and the page's drawers the same way.
  useShellOverlay(drawerOpen);
  const [menuOpen, setMenuOpen] = useState(false);
  // The switcher owns Escape while it stands — the shell registry tells the
  // page under the chrome, whose ghost would otherwise eat the first press
  // (#1135).
  useShellOverlay(menuOpen);
  // The drawer's modal keyboard: Tab wraps inside the sheet, Escape closes
  // it. The switcher's menu owns the foreground while it stands (its own
  // Escape closes only the menu), so the trap stands down then.
  useModalKeys(panelRef, closeDrawer, { enabled: drawerOpen && !menuOpen });
  // Opening lands focus on the drawer's visible close — the first control,
  // so Shift+Tab wraps inside the sheet instead of walking back to the page.
  useEffect(() => {
    if (drawerOpen) drawerCloseRef.current?.focus();
  }, [drawerOpen]);
  // A drawer that closes by itself — the desk breakpoint hides the door —
  // must not leave the switcher's menu floating over the page with its focus
  // stranded: the menu is portaled to <body>, so it would survive the sheet
  // and hand the keyboard to a control that no longer exists in the rail.
  // A close on purpose (Escape, the scrim) folds the menu first through its
  // own rules, so only the drawer-owned transition needs this.
  const lastDrawerOpen = useRef(drawerOpen);
  useEffect(() => {
    if (lastDrawerOpen.current === drawerOpen) return;
    lastDrawerOpen.current = drawerOpen;
    if (!drawerOpen && menuOpen) setMenuOpen(false);
  }, [drawerOpen, menuOpen]);
  // A navigation retires the drawer: the place it led to is behind it now.
  // A door that changes nothing (the current book's Editor) closes itself on
  // click instead — the pathname never moves, so only that path can see it.
  const lastPathname = useRef(pathname);
  useEffect(() => {
    if (lastPathname.current === pathname) return;
    lastPathname.current = pathname;
    if (drawerOpen) onDrawerClose?.();
  }, [pathname, drawerOpen, onDrawerClose]);
  const [menuPos, setMenuPos] = useState<{ left: number; top: number } | null>(null);
  const menuId = useId();
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // The menu's population: the active book leads, the rest newest first —
  // archived books are not switchable works (the shelf's own rule).
  const rows = (novels.data ?? []).filter((novel) => novel.archived_at == null);
  // The cover chip's monogram is visible text, so it rides the switcher's
  // accessible name too (WCAG 2.5.3) — the cover model decides it, the
  // same source the chip renders.
  const activeMonogram =
    active !== null
      ? coverModel({ title: active.title, genre: active.genre, size: "mini" }).monogramText
      : null;
  const ordered =
    active !== null
      ? [active, ...rows.filter((novel) => novel.id !== active.id).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))]
      : [...rows].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  // The new-book action is the menu's last item; on an empty or unreachable
  // list it stands alone.
  const itemCount = novels.isSuccess && ordered.length > 0 ? ordered.length + 1 : 1;

  const closeMenu = useCallback((returnFocus: boolean) => {
    setMenuOpen(false);
    if (returnFocus) triggerRef.current?.focus();
  }, []);

  // The menu escapes the rail's overflow clip by rendering into <body>
  // (the TreeMenu precedent): the drawer's `translate` makes the aside a
  // containing block for fixed descendants and its `overflow-hidden` clips
  // them, so fixed positioning alone would leave a 26 px sliver in the
  // drawer. The position is still docked 4px off the chip (tile 2) and
  // clamped into the viewport — the quick menu's clamp discipline, measured
  // before paint and on resize.
  useLayoutEffect(() => {
    if (!menuOpen) {
      setMenuPos(null);
      return;
    }
    const compute = () => {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const width = 240; // w-60
      const height = menuRef.current?.offsetHeight ?? 320;
      const margin = 8;
      const left = Math.max(margin, Math.min(rect.right + 4, window.innerWidth - width - margin));
      const top = Math.max(margin, Math.min(rect.top, window.innerHeight - height - margin));
      setMenuPos({ left, top });
    };
    compute();
    window.addEventListener("resize", compute);
    return () => window.removeEventListener("resize", compute);
  }, [menuOpen]);

  // While the menu stands: Escape closes innermost-first, an outside press
  // closes without stealing focus — the quick menu's discipline.
  useEffect(() => {
    if (!menuOpen) return;
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      closeMenu(true);
    }
    function onDown(event: MouseEvent) {
      const target = event.target as Node;
      // The menu is portaled to <body> (#1138 review): a press inside it is
      // still "inside the switcher", or the row would unmount under its own
      // click. Only a press outside both the trigger and the menu closes.
      if (wrapperRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setMenuOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [menuOpen, closeMenu]);

  // Opening moves focus to the menu's first row — the active book leads.
  useEffect(() => {
    if (menuOpen) itemRefs.current[0]?.focus();
  }, [menuOpen]);

  function triggerKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    setMenuOpen(true);
  }

  /** The menu's keyboard: arrows walk with wrap, Home/End jump, Enter/Space
   *  activate the row, Tab closes and advances past the trigger. */
  function itemKey(event: KeyboardEvent<HTMLButtonElement>, at: number) {
    let next: number;
    if (event.key === "ArrowDown") next = (at + 1) % itemCount;
    else if (event.key === "ArrowUp") next = (at - 1 + itemCount) % itemCount;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = itemCount - 1;
    else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.currentTarget.click();
      return;
    } else if (event.key === "Tab") {
      closeMenu(true);
      return;
    } else return;
    event.preventDefault();
    itemRefs.current[next]?.focus();
  }

  /** The menu row's meta line: the row's own genre and facts — the drafted
   *  progress (floored percent, the shelf's rule) with the status word when
   *  a target measures it, the chapter count otherwise. Never the mock. */
  function bookMeta(novel: Novel): string {
    const target = novel.target_words;
    const statusKey = novel.status != null && novel.status in STATUS_KEYS ? STATUS_KEYS[novel.status] : undefined;
    const statusSuffix = statusKey !== undefined ? ` (${t(statusKey)})` : "";
    const fact = target != null && target > 0 ? t("writing.shelf.card.percent", { percent: Math.floor(Math.min(100, Math.max(0, (novel.word_count / target) * 100))) }) + statusSuffix : t("writing.shelf.chapters", { count: novel.chapter_count });
    return [novel.genre, fact].filter(Boolean).join(" • ");
  }

  // The theme toggle: the shared seam (the settings page's cards ride the
  // same write) — the row's choice applied at once, PATCHed through the
  // theme's own door, a refusal restoring the prior appearance.
  const { theme, setTheme } = useTheme();
  const themeState: "system" | Theme = theme === "light" || theme === "dark" ? theme : "system";
  const cycle = THEME_CYCLE[themeState];
  const nextName = cycle.next === null ? t("shell.theme.system") : t(THEME_CYCLE[cycle.next].name);
  const themeLabel = t("shell.rail.theme", { current: t(cycle.name), next: nextName });

  // The user block: author_name first, the email label when none is stored,
  // the honest profile neutral when neither exists — never a tier.
  const authorName = settings.data?.author_name ?? null;
  const email = settings.data?.email ?? null;
  const userName = authorName ?? email ?? t("shell.rail.user");
  const initials = initialsFrom(authorName ?? (email !== null ? email.split("@").slice(0, 1).join("") : null));
  const userTitle =
    authorName !== null || email !== null
      ? t("shell.rail.user.named", { name: userName })
      : t("shell.rail.user");

  return (
    <aside
      ref={panelRef}
      id="shell-rail"
      role={drawerOpen ? "dialog" : undefined}
      aria-label={drawerOpen ? t("shell.nav.label") : undefined}
      className={`group/rail absolute inset-y-0 left-0 z-30 flex w-full select-none flex-col justify-between overflow-hidden border-r border-border bg-panel px-2 py-3 transition-[width,translate,visibility] duration-200 hover:w-[168px] focus-within:w-[168px] pointer-coarse:w-[168px] max-lg:fixed max-lg:z-50 max-lg:w-[168px] max-lg:max-w-[85%] max-lg:shadow-overlay ${
        drawerOpen ? "max-lg:translate-x-0 max-lg:visible" : "max-lg:-translate-x-full max-lg:invisible"
      }`}
    >
      <div className="flex w-full flex-col items-center gap-4">
        {/* The drawer's head (#1138): below lg the sheet needs a visible
            close — Escape does not exist on a touch surface — and a name for
            the region it covers. From lg it is the standing rail, no head. */}
        <div className="flex w-full items-center justify-between border-b border-border pb-2 lg:hidden">
          <span className="px-1 text-meta font-semibold text-foreground">{t("shell.nav.label")}</span>
          <button
            type="button"
            ref={drawerCloseRef}
            data-drawer-close
            onClick={closeDrawer}
            aria-label={t("shell.rail.close")}
            className={`flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
          >
            <Icon name="railHide" size={18} />
          </button>
        </div>
        {/* The brand head: the monogram is the way home; the expanded rail
            names the atelier beside it (tile 1). */}
        <div className="flex w-full items-center justify-center gap-2.5 group-hover/rail:justify-start pointer-coarse:justify-start max-lg:justify-start">
          <Link
            to="/"
            onClick={onNavigate}
            aria-label={t("app.title")}
            title={`${t("app.title")} / ${t("shell.brand.tagline")}`}
            className={`${SERIF} flex h-10 w-10 shrink-0 items-center justify-center rounded-[var(--radius-control)] bg-primary text-base font-bold text-primary-foreground shadow-card transition-[height,width,opacity] duration-150 hover:opacity-95 group-hover/rail:h-8 group-hover/rail:w-8 pointer-coarse:h-8 pointer-coarse:w-8 max-lg:h-8 max-lg:w-8 ${FOCUS}`}
          >
            N
          </Link>
          <span className={`${LABEL} flex flex-col leading-tight`}>
            <span className="text-meta font-bold text-foreground">{t("app.title")}</span>
            <span className="text-eyebrow text-muted">{t("shell.brand.tagline")}</span>
          </span>
        </div>

        {/* The book switcher: the active novel's cover chip and name, the
            unfold_more mark; the menu of real novels docks off it. */}
        <div ref={wrapperRef} className="relative w-full">
          <button
            type="button"
            ref={triggerRef}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-controls={menuId}
            aria-label={
              active !== null
                ? t("shell.rail.switcher.named", { title: `${activeMonogram} ${active.title}` })
                : t("shell.rail.switcher")
            }
            onClick={() => setMenuOpen((previous) => !previous)}
            onKeyDown={triggerKey}
            className={`flex w-full flex-col items-center justify-center gap-0.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-low p-1 transition-colors hover:border-primary group-hover/rail:flex-row group-hover/rail:justify-between group-hover/rail:gap-1.5 group-hover/rail:p-1.5 pointer-coarse:flex-row pointer-coarse:justify-between pointer-coarse:gap-1.5 pointer-coarse:p-1.5 max-lg:flex-row max-lg:justify-between max-lg:gap-1.5 max-lg:p-1.5 ${FOCUS}`}
          >
            {active !== null ? (
              <CoverChip novel={active} className="h-6 w-7 group-hover/rail:w-5 pointer-coarse:w-5 max-lg:w-5" />
            ) : (
              <span
                aria-hidden="true"
                className="flex h-6 w-7 shrink-0 items-center justify-center text-muted group-hover/rail:w-5 pointer-coarse:w-5 max-lg:w-5"
              >
                <Icon name="books" size={14} />
              </span>
            )}
            {/* The space keeps the monogram and the title separate words in
                the visible text — the name carries both, in order. */}
            {" "}
            <span className={`${LABEL} ${SERIF} min-w-0 flex-1 truncate text-left text-meta font-semibold text-foreground`}>
              {active?.title}
            </span>
            <span className="shrink-0 text-muted">
              <Icon name="unfoldMore" size={14} />
            </span>
          </button>
          {menuOpen &&
            createPortal(
              <div
                ref={menuRef}
                id={menuId}
                role="menu"
                aria-label={t("shell.rail.menu.title")}
                style={{ position: "fixed", left: menuPos?.left ?? 0, top: menuPos?.top ?? 0 }}
                className="z-50 w-60 space-y-1.5 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-2.5 shadow-overlay"
              >
              <div className="flex items-center justify-between px-2 py-1 text-eyebrow font-bold uppercase tracking-wider text-muted">
                <span>{t("shell.rail.menu.title")}</span>
                {novels.isPending ? (
                  <span aria-hidden="true" className="block h-3 w-12 animate-pulse rounded-[var(--radius-sm)] bg-soft" />
                ) : (
                  <span className="font-mono text-foreground">
                    {novels.isSuccess
                      ? t("shell.rail.menu.count", { count: ordered.length })
                      : "—"}
                  </span>
                )}
              </div>
              {novels.isSuccess && ordered.length > 0 ? (
                ordered.map((novel, at) => (
                  <button
                    key={novel.id}
                    type="button"
                    // The rows are menu actions, not links: the router marks
                    // every Link to the current route aria-current="page",
                    // which would flatten the active book's mark. Each row
                    // opens its book's workspace (W4 Task 11).
                    role="menuitem"
                    aria-current={novel.id === active?.id ? "true" : undefined}
                    ref={(node) => {
                      itemRefs.current[at] = node;
                    }}
                    onKeyDown={(event) => itemKey(event, at)}
                    onClick={() => {
                      closeMenu(true);
                      void navigate({ to: "/novels/$novelId", params: { novelId: novel.id } });
                      onDrawerClose?.();
                    }}
                    className={`flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] border p-2 text-left transition-colors ${
                      novel.id === active?.id
                        ? "border-primary/30 bg-primary/10"
                        : "border-transparent hover:bg-surface-container-low"
                    } ${FOCUS}`}
                  >
                    <CoverChip novel={novel} className="h-8 w-6 rounded-[var(--radius-sm)]" />
                    {/* The space keeps monogram and title separate words —
                        the row's name-from-content and its visible text
                        agree (WCAG 2.5.3). */}
                    {" "}
                    <span className="min-w-0 flex-1">
                      <span className={`${SERIF} flex items-center justify-between gap-1 truncate text-meta font-bold text-foreground`}>
                        <span className="truncate">{novel.title}</span>
                        {novel.id === active?.id && (
                          <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary" />
                        )}
                      </span>
                      <span className="block truncate text-eyebrow text-muted">{bookMeta(novel)}</span>
                    </span>
                  </button>
                ))
              ) : novels.isError ? (
                <p className="px-2 py-1.5 text-meta text-muted">
                  {t("shell.rail.menu.unavailable")}
                </p>
              ) : novels.isPending ? (
                <span aria-hidden="true" className="block h-8 animate-pulse rounded-[var(--radius-sm)] bg-soft" />
              ) : (
                <p className="px-2 py-1.5 text-meta text-muted">{t("shell.rail.menu.empty")}</p>
              )}
              <div aria-hidden="true" className="h-px bg-border" />
              <button
                type="button"
                role="menuitem"
                ref={(node) => {
                  itemRefs.current[itemCount - 1] = node;
                }}
                onKeyDown={(event) => itemKey(event, itemCount - 1)}
                onClick={() => {
                  closeMenu(true);
                  void navigate({ to: "/" });
                  onDrawerClose?.();
                }}
                className={`flex w-full items-center gap-2 rounded-[var(--radius-control)] px-2 py-1.5 text-meta font-semibold text-primary transition-colors hover:bg-primary/10 ${FOCUS}`}
              >
                <Icon name="plus" size={16} />
                <span>{t("shell.rail.newBook")}</span>
              </button>
              </div>,
              document.body,
            )}
        </div>

        <div aria-hidden="true" className="h-px w-8 bg-border" />

        {/* The nav: the shelf and the editor live (the editor opens the
            active book's workspace, Task 11), the two later-wave doors
            honestly disabled with their notes — and the gear door live
            with the settings surface (W7 Task 3), the one global one. */}
        <nav aria-label={t("shell.nav.label")} className="flex w-full flex-col items-center gap-1.5">
          {NAV.map((entry) => {
            const face = (isCurrent: boolean) =>
              `flex w-full items-center justify-center gap-0 rounded-[var(--radius-control)] border px-2 py-1.5 transition-colors group-hover/rail:justify-start group-hover/rail:gap-2.5 pointer-coarse:justify-start pointer-coarse:gap-2.5 max-lg:justify-start max-lg:gap-2.5 ${
                isCurrent
                  ? "border-primary/20 bg-primary/10 font-semibold text-primary"
                  : "border-transparent text-muted hover:bg-surface-container-low hover:text-foreground"
              } ${FOCUS}`;
            const children = (
              <>
                <span className="shrink-0">
                  <Icon name={entry.icon} size={22} />
                </span>
                <span className={`${LABEL} text-meta font-medium`}>{t(entry.label)}</span>
              </>
            );
            // The editor's door is the active book's workspace — with no
            // book standing there is nothing to edit, and the note says so.
            if (entry.label === "shell.nav.editor") {
              return active !== null ? (
                <Link
                  key={entry.label}
                  to="/novels/$novelId"
                  params={{ novelId: active.id }}
                  onClick={onNavigate}
                  aria-label={t(entry.label)}
                  title={t(entry.label)}
                  aria-current={bookId !== null ? "page" : undefined}
                  className={face(bookId !== null)}
                >
                  {children}
                </Link>
              ) : (
                <button
                  key={entry.label}
                  type="button"
                  disabled
                  aria-label={t(entry.label)}
                  title={entry.note !== undefined ? t(entry.note) : undefined}
                  className="flex w-full cursor-not-allowed items-center justify-center gap-0 rounded-[var(--radius-control)] border border-transparent px-2 py-1.5 text-muted opacity-50 group-hover/rail:justify-start group-hover/rail:gap-2.5 pointer-coarse:justify-start pointer-coarse:gap-2.5 max-lg:justify-start max-lg:gap-2.5"
                >
                  {children}
                </button>
              );
            }
            // The Wissen door is the active book's lore graph (W5 Task 3 —
            // the later-wave interim retired): with a book standing it opens
            // the graph and wears the active face on the graph route; with no
            // book it waits honestly disabled, the note saying so.
            if (entry.label === "shell.nav.knowledge") {
              return active !== null ? (
                <Link
                  key={entry.label}
                  to="/novels/$novelId/knowledge/graph"
                  params={{ novelId: active.id }}
                  onClick={onNavigate}
                  aria-label={t(entry.label)}
                  title={t(entry.label)}
                  aria-current={knowledgeActive ? "page" : undefined}
                  className={face(knowledgeActive)}
                >
                  {children}
                </Link>
              ) : (
                <button
                  key={entry.label}
                  type="button"
                  disabled
                  aria-label={t(entry.label)}
                  title={entry.note !== undefined ? t(entry.note) : undefined}
                  className="flex w-full cursor-not-allowed items-center justify-center gap-0 rounded-[var(--radius-control)] border border-transparent px-2 py-1.5 text-muted opacity-50 group-hover/rail:justify-start group-hover/rail:gap-2.5 pointer-coarse:justify-start pointer-coarse:gap-2.5 max-lg:justify-start max-lg:gap-2.5"
                >
                  {children}
                </button>
              );
            }
            // The Planung door is the active book's chronology (W6 Task 3 —
            // the planning capability's first surface, the Wissen ruling):
            // with a book standing it opens the timeline and wears the
            // active face on every planning route; with no book it waits
            // honestly disabled, the note saying so.
            if (entry.label === "shell.nav.planning") {
              return active !== null ? (
                <Link
                  key={entry.label}
                  to="/novels/$novelId/planning/timeline"
                  params={{ novelId: active.id }}
                  onClick={onNavigate}
                  aria-label={t(entry.label)}
                  title={t(entry.label)}
                  aria-current={planningActive ? "page" : undefined}
                  className={face(planningActive)}
                >
                  {children}
                </Link>
              ) : (
                <button
                  key={entry.label}
                  type="button"
                  disabled
                  aria-label={t(entry.label)}
                  title={entry.note !== undefined ? t(entry.note) : undefined}
                  className="flex w-full cursor-not-allowed items-center justify-center gap-0 rounded-[var(--radius-control)] border border-transparent px-2 py-1.5 text-muted opacity-50 group-hover/rail:justify-start group-hover/rail:gap-2.5 pointer-coarse:justify-start pointer-coarse:gap-2.5 max-lg:justify-start max-lg:gap-2.5"
                >
                  {children}
                </button>
              );
            }
            // The settings entry marks the settings area on every settings
            // route (#981), and the shelf entry marks the writing area on
            // the statistics page (#1037); every other plain door is exact.
            const isCurrent =
              entry.to === "/settings"
                ? settingsActive
                : entry.to === "/"
                  ? statisticsActive || pathname === entry.to
                  : pathname === entry.to;
            return entry.to !== undefined ? (
              <Link
                key={entry.label}
                to={entry.to}
                onClick={onNavigate}
                aria-label={t(entry.label)}
                title={t(entry.label)}
                aria-current={isCurrent ? "page" : undefined}
                className={face(isCurrent)}
              >
                {children}
              </Link>
            ) : (
              <button
                key={entry.label}
                type="button"
                disabled
                aria-label={t(entry.label)}
                title={entry.note !== undefined ? t(entry.note) : undefined}
                className="flex w-full cursor-not-allowed items-center justify-center gap-0 rounded-[var(--radius-control)] border border-transparent px-2 py-1.5 text-muted opacity-50 group-hover/rail:justify-start group-hover/rail:gap-2.5 pointer-coarse:justify-start pointer-coarse:gap-2.5 max-lg:justify-start max-lg:gap-2.5"
              >
                {children}
              </button>
            );
          })}
        </nav>
      </div>

      {/* The foot: sync, theme, user — the draft's three marks, no tier. */}
      <div className="flex w-full flex-col items-center gap-3 border-t border-border/80 pt-3">
        {/* The sync dot: the live autosave owner's face (tile 3) — green at
            rest, amber pulsing while the write is engaged, red on a refusal.
            One state with the topbar chip and the editor foot; the honest
            sub-label is the tooltip. */}
        <div
          className="flex w-full items-center justify-center gap-2 group-hover/rail:justify-start pointer-coarse:justify-start max-lg:justify-start"
          title={t(saveFace.note)}
        >
          <span
            aria-hidden="true"
            className={`h-2.5 w-2.5 shrink-0 rounded-full ring-4 ${saveTone.dot} ${saveTone.ring} ${
              saveStatus === "saving" ? "animate-pulse" : ""
            }`}
          />
          <span className={`${LABEL} text-meta font-medium ${saveTone.text}`}>{t(saveFace.label)}</span>
        </div>

        {/* The theme toggle: one button, three states, the row's own door. */}
        <button
          type="button"
          aria-label={themeLabel}
          title={themeLabel}
          onClick={() => void setTheme(cycle.next)}
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
        >
          <Icon name="theme" size={19} />
        </button>

        {/* The user block: initials and name, author_name → email fallback,
            the honest neutral when neither stands. Display only — the
            drafted user menu (W7 Task 3) lives on the topbar, where the
            settings-allgemein draft draws the tile. */}
        <div
          className="flex w-full items-center justify-center gap-2 rounded-[var(--radius-sm)] border border-transparent p-0 transition-colors group-hover/rail:justify-start group-hover/rail:border-border/40 group-hover/rail:bg-surface-container-low/60 group-hover/rail:p-1.5 pointer-coarse:justify-start pointer-coarse:border-border/40 pointer-coarse:bg-surface-container-low/60 pointer-coarse:p-1.5 max-lg:justify-start max-lg:border-border/40 max-lg:bg-surface-container-low/60 max-lg:p-1.5"
          title={userTitle}
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-border bg-surface-container-low text-meta font-semibold text-foreground transition-[height,width,background-color,color,font-size,font-weight] duration-150 group-hover/rail:h-6 group-hover/rail:w-6 group-hover/rail:bg-surface-container-lowest group-hover/rail:text-eyebrow group-hover/rail:font-bold pointer-coarse:h-6 pointer-coarse:w-6 pointer-coarse:bg-surface-container-lowest pointer-coarse:text-eyebrow pointer-coarse:font-bold max-lg:h-6 max-lg:w-6 max-lg:bg-surface-container-lowest max-lg:text-eyebrow max-lg:font-bold">
            {initials ?? <Icon name="person" size={16} />}
          </span>
          <span className={`${LABEL} text-meta font-medium text-foreground`}>{userName}</span>
        </div>
      </div>
    </aside>
  );
}
