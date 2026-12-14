/**
 * The topbar — the W4 chrome draft's semantic bar (56px, `h-14`) on the
 * shell's tokens, spanning the page above the rail with its left group on
 * the content axis (`--rail-width`, the light stage's own indent).
 *
 * One bar, one place name (D1): the breadcrumb's second crumb is the
 * name the showing page publishes through `usePageTitle`, read back via
 * `usePageTitleValue` — on the shelf that is „Das Bücherregal", on a
 * workspace route the book's own title, on a settings subpage that
 * subpage's name. The route-computed faces (book, settings, statistics,
 * shelf) stand only as the fallback while a page has published nothing
 * yet (a chunk still loading, a harness without a provider). The word
 * chip is the atelier's real total (tile 7, light wins over the dark's
 * book count) or the book's own count on a book route, with the volume
 * chip when the book belongs to a series (the live stage). The brand
 * link is the same door (`/`) on every face, so it carries the same
 * name everywhere (#1027) — a second label would rename the
 * destination, not describe it. There is no Breadcrumb component (D1):
 * this crumb is the shell's place indicator, and the workspace ribbon
 * survives inside the writing workspace as the designed second level.
 *
 * Beside the breadcrumb: the save chip, reading the same LIVE sync owner
 * as the rail foot and the editor foot (`saveStatus.ts` — Task 12 wired it;
 * the draft's tile-3 faces, Gespeichert / Sicherung läuft … / Sicherung
 * fehlgeschlagen). On the
 * right: the search chip, honestly disabled with the drafted tooltip
 * (INTERIM #882 — the command palette is a later shell wave's; the chip
 * keeps its geometry and its note, never a pretend door), carrying the
 * platform's own shortcut (#1023 — ⌘K on Apple platforms, Ctrl+K
 * elsewhere), the real word
 * chip (the rows' own Σ, the family's dash on a failure, never an invented
 * zero), the help entry opening the Help Centre dialog over the generated
 * help registry (`help-centre` — every topic, grouped by capability), the
 * language chip as the REAL switcher (D17 — the shared
 * contract's fifth face, `@shell/lib/language`), and the user block (W7
 * Task 3) — the settings-allgemein draft's wired tile: initials, the
 * author_name → email fallback name, and the menu whose rows door into the
 * settings surface at their sections (Autorenname → `#profil-sektion`,
 * Tagesziel → `#tagesziel-feld`, Einstellungen → `/settings`), Abmelden
 * honestly disabled with its no-backend note.
 *
 * Icon faces (spec §6.9): search → search, the draft's `edit` → write
 * (the light stage's pencil; the dark's `draw` yields to the light).
 */
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { useTranslation } from "../lib/i18n";
import { LanguageChip } from "../lib/language";
import { isMac } from "../lib/platform";
import { useSettingsQuery } from "../lib/query";
import { SAVE_FACES, SAVE_TONE_CLASS, useSaveStatus } from "../lib/saveStatus";
import { useShellOverlay } from "../lib/shellOverlays";
import { Icon } from "../ui/icons";
import { usePageTitleValue } from "../lib/pageTitle";
import { initialsFrom, useChromeNovels } from "./chrome";
import { HelpCentreDialog } from "./HelpCentreDialog";
import { FOCUS, SERIF } from "../ui/card";

/**
 * The user block (W7 Task 3) — the settings-allgemein draft's wired tile.
 * The closed chip names the profile (initials, the author_name → email
 * fallback, the honest neutral when neither stands); opening docks the
 * draft's menu under it: the user info header, the three rows that door
 * into the settings surface (Autorenname → the profile section's address,
 * Tagesziel → the goal field's address, Einstellungen → the surface), and
 * Abmelden honestly disabled — no cloud session exists to end, and the
 * note says so instead of pretending. The menu keeps the quick menu's
 * popover discipline: opening moves focus to the first row, arrows walk
 * with wrap, Home/End jump, Enter/Space choose, Escape closes and returns
 * the focus, an outside press closes without stealing it. The disabled row
 * stays out of the walk — a dead row is not a choice.
 */
function UserBlock() {
  const t = useTranslation();
  const navigate = useNavigate();
  const settings = useSettingsQuery();
  const pathname = useRouterState({ select: (state) => state.location.pathname });

  const authorName = settings.data?.author_name ?? null;
  const email = settings.data?.email ?? null;
  const goal = settings.data?.daily_goal_words ?? null;
  const userName = authorName ?? email ?? t("shell.rail.user");
  const initials = initialsFrom(authorName ?? (email !== null ? email.split("@").slice(0, 1).join("") : null));
  // The trigger's name carries the chip's initials, as the switcher's does
  // („Aktives Buch: {monogram} {title}"): the glyphs are the tile's visible
  // text, so the accessible name says them too (WCAG 2.5.3 label-in-name).
  const userNameLabel = initials !== null ? `${initials} ${userName}` : userName;
  // The settings area is one location across its hub and the hub's subpages
  // (#981): the row marks itself on every settings route, not only the hub.
  const onSettings = pathname.startsWith("/settings");

  const [open, setOpen] = useState(false);
  // The menu owns Escape while it stands — the shell registry tells the page
  // under the chrome, whose ghost would otherwise eat the first press (#1135).
  useShellOverlay(open);
  const menuId = useId();
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const itemCount = 3; // the walk: the two profile doors and Einstellungen

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) triggerRef.current?.focus();
  }, []);

  /** One door: close with the focus returned, then walk to the settings
   *  surface at the row's own section address. */
  function go(hash?: string) {
    close(true);
    void navigate({ to: "/settings", ...(hash !== undefined ? { hash } : {}) });
  }

  // While the menu stands: Escape closes innermost-first, an outside press
  // closes without stealing focus — the quick menu's discipline.
  useEffect(() => {
    if (!open) return;
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      close(true);
    }
    function onDown(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open, close]);

  // Opening moves focus to the menu's first row — the draft's lead.
  useEffect(() => {
    if (open) itemRefs.current[0]?.focus();
  }, [open]);

  /** The trigger's keyboard: ArrowDown/ArrowUp open the menu. */
  function triggerKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    setOpen(true);
  }

  /** The rows' keyboard — the walk described above. */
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
      close(true);
      return;
    } else return;
    event.preventDefault();
    itemRefs.current[next]?.focus();
  }

  const itemClass = (active: boolean) =>
    `flex w-full items-center justify-between gap-2 rounded px-4 py-2 text-left text-meta transition-colors ${FOCUS} ${
      active ? "bg-surface-container font-semibold text-primary" : "text-foreground hover:bg-surface-container"
    }`;

  return (
    <div ref={wrapperRef} className="relative">
      <button
        type="button"
        ref={triggerRef}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={t("shell.rail.user.named", { name: userNameLabel })}
        onClick={() => setOpen((previous) => !previous)}
        onKeyDown={triggerKey}
        title={t("shell.rail.user.named", { name: userNameLabel })}
        className={`flex items-center gap-2 rounded border border-border bg-surface-container-low py-1 pl-1.5 pr-2 text-left transition-colors hover:border-outline-variant ${FOCUS}`}
      >
        {/* The initials chip: a presentational duplicate of the name beside
            it — the label below carries the same glyphs (the switcher's
            contract, „Aktives Buch: {monogram} {title}"), so what the tile
            shows is what the name says (WCAG 2.5.3). */}
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-soft text-[10px] font-bold text-primary">
          {initials ?? <Icon name="person" size={14} />}
        </span>
        {/* The space keeps the initials and the name separate words in the
            visible text — the name carries both, in order. Without it the
            concatenated „EQErika Quell" is one pseudo-word no label can
            contain, and label-in-name (WCAG 2.5.3) reads the tile as
            mislabelled — the switcher's own finding, here too. */}
        {" "}
        <span className="hidden max-w-[10rem] truncate text-meta font-medium text-foreground sm:inline">{userName}</span>
        <span className="text-muted">
          <Icon name={open ? "expandLess" : "chevronDown"} size={14} />
        </span>
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={t("shell.rail.user")}
          className="absolute right-0 top-full z-50 mt-1.5 w-80 rounded-lg border border-border bg-surface-container-lowest py-2 shadow-overlay"
        >
          {/* The user info header — the row's own answers, mono email. */}
          <div className="mb-1 border-b border-rule px-4 py-2.5">
            <div className="truncate text-label font-semibold leading-tight text-foreground">{userName}</div>
            {email !== null && (
              <div className="mt-0.5 truncate font-mono text-[11px] text-muted">{email}</div>
            )}
          </div>
          <div className="py-1">
            <button
              type="button"
              role="menuitem"
              ref={(node) => {
                itemRefs.current[0] = node;
              }}
              onKeyDown={(event) => itemKey(event, 0)}
              onClick={() => go("profil-sektion")}
              className={itemClass(false)}
            >
              <span>{t("shell.menu.authorName")}</span>
              <span className="text-[10px] text-muted">{t("shell.menu.profileMeta")}</span>
            </button>
            <button
              type="button"
              role="menuitem"
              ref={(node) => {
                itemRefs.current[1] = node;
              }}
              onKeyDown={(event) => itemKey(event, 1)}
              onClick={() => go("tagesziel-feld")}
              className={itemClass(false)}
            >
              <span>{t("shell.menu.goal")}</span>
              {/* The row's real goal, the dash when none stands — never a
                  mock figure (the draft's 500 W is its example row). */}
              <span className="font-mono text-[10px] text-muted">
                {goal !== null ? t("shell.menu.goalMeta", { count: goal }) : "—"}
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
              aria-current={onSettings ? "true" : undefined}
              ref={(node) => {
                itemRefs.current[2] = node;
              }}
              onKeyDown={(event) => itemKey(event, 2)}
              onClick={() => go()}
              className={itemClass(onSettings)}
            >
              <span className="flex items-center gap-2">
                {onSettings && (
                  <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-primary" />
                )}
                {t("shell.menu.settings")}
              </span>
              {onSettings && (
                <span className="text-[10px] text-primary">{t("shell.menu.settingsActive")}</span>
              )}
            </button>
          </div>
          <div aria-hidden="true" className="mx-0 my-1 border-t border-rule" />
          {/* Abmelden: honestly disabled — the local instance holds no
              cloud session to end. Out of the walk, the note carries the
              reason (the draft's LOKAL row and its box). The inks stay on
              the AA pairs the tokens gate pins: the muted row over the
              menu's lowest ground (the 60% dim composites the ink to
              2.6:1 dark, 2.4:1 light — the strike-through and the cursor
              carry the disabled reading), the muted badge on the card
              ground (soft measures 3.99:1 dark and 4.46:1 light). */}
          <div className="px-4 py-2">
            <div className="flex cursor-not-allowed items-center justify-between text-muted">
              <span className="font-normal line-through">{t("shell.menu.signOut")}</span>
              <span className="rounded bg-card px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-muted">
                {t("shell.menu.localBadge")}
              </span>
            </div>
            <div className="mt-2 rounded border border-rule bg-panel p-2.5 text-[11px] leading-relaxed text-muted">
              {t("shell.menu.localNote")}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export function TopBar({
  railDoor,
  inert = false,
}: {
  /** The rail drawer's door (#1138), handed in by the frame: below lg the
   *  rail is a drawer, and its door sits at the bar's left edge. The shell
   *  owns the state; the bar only gives it the slot. */
  railDoor?: ReactNode;
  /** The drawer covers the bar while it stands: the shell makes the whole
   *  header inert, so a screen reader cannot browse or activate the controls
   *  behind the sheet. */
  inert?: boolean;
} = {}) {
  const t = useTranslation();
  const { novels, active, bookId } = useChromeNovels();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  // The live sync owner — one state with the rail foot and the editor foot
  // (Task 12). The face is the draft's tile-3 vocabulary, the honest sub-label
  // rides as the tooltip.
  const saveStatus = useSaveStatus();
  const saveFace = SAVE_FACES[saveStatus];
  // The search chip's modifier follows the platform the app runs on (#1023):
  // the Linux and Windows keyboard has no ⌘, so the chip shows the Ctrl key
  // it actually asks for. The accessible name spells the same cap.
  const mac = isMac();
  const searchShortcut = mac ? "⌘K" : "Ctrl+K";
  // The cap's own text is what the reader sees: on Apple platforms the SVG
  // mark is aria-hidden and only the K reads, elsewhere the cap spells
  // Ctrl+K itself. The name therefore carries the visible run verbatim
  // (WCAG 2.5.3), with the spelled-out shortcut beside it where the mark
  // alone would leave the modifier out of the accessibility tree.
  const searchLabel = mac
    ? `${t("shell.topbar.search")} K (${searchShortcut})`
    : `${t("shell.topbar.search")} ${searchShortcut}`;
  const saveTone = SAVE_TONE_CLASS[saveFace.tone];
  const searchNoteId = useId();
  // The help entry: the Help Centre dialog over the generated registry,
  // mounted only while it stands (the release-notes discipline) — focus
  // returns to this chip when it closes.
  const [helpOpen, setHelpOpen] = useState(false);
  const helpButtonRef = useRef<HTMLButtonElement | null>(null);

  const bookFace = bookId !== null;
  // The settings face (W7 Task 3): the draft's „Atelier › Einstellungen"
  // crumb on its surface — a global page wears no book, so the shelf face
  // would name the wrong place. The settings location spans the hub and its
  // subpages (#981): /settings/ai-regeln and /settings/prompts are the same
  // place, not the shelf.
  const settingsFace = !bookFace && pathname.startsWith("/settings");
  // The statistics face (#1037): writing's second shelf surface — a global
  // page, so the shelf's face would name the wrong place, as on settings.
  const statisticsFace = !bookFace && pathname === "/statistics";
  // D1: the showing page's published name is the crumb's second term —
  // read through the shared hook the shelves publish with, so the bar
  // and the tab can never disagree about where the reader stands. The
  // route-computed faces below are only the fallback while nothing has
  // published yet (the chunk still loading, or no provider above):
  // the book's title on a book route, the settings location across the
  // hub and its subpages (#981), statistics, then the shelf.
  const publishedTitle = usePageTitleValue();
  const fallbackPlace = bookFace
    ? (active?.title ?? "—")
    : settingsFace
      ? t("shell.nav.settings")
      : statisticsFace
        ? t("shell.topbar.statistics")
        : t("shell.topbar.shelf");
  const place = publishedTitle ?? fallbackPlace;
  const rows = (novels.data ?? []).filter((novel) => novel.archived_at == null);
  const totalWords = rows.reduce((sum, novel) => sum + novel.word_count, 0);

  // The word chip: the book's own count on the workspace, the atelier's
  // total on the shelf — the rows' own figures while the ask stands, the
  // family's dash on a failure, a quiet placeholder while it runs.
  const wordsValue = novels.isPending ? (
    <span aria-hidden="true" className="block h-4 w-16 animate-pulse rounded bg-soft" />
  ) : novels.isSuccess ? (
    bookFace ? (
      active !== null ? (
        t("shell.topbar.words", { count: active.word_count })
      ) : (
        "—"
      )
    ) : (
      t("shell.topbar.wordsTotal", { count: totalWords })
    )
  ) : (
    "—"
  );

  return (
    <header
      inert={inert}
      className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-panel px-4"
    >
      {/* The breadcrumb, on the content axis; the save chip beside it. Below
          lg the rail is a drawer (#1138), so `--rail-width` is 0 and the
          door takes the bar's left edge; from lg the rail indents the bar
          again, so the content axis holds from the desk up. The save chip
          folds below md: on the shelf it has no saving to report, and the
          editor's own foot carries the workspace's state (#1011 — the rigid
          cluster pushed the document to ~484 px). */}
      <div className="flex min-w-0 items-center gap-2 pl-0 text-meta font-medium sm:pl-[var(--rail-width)]">
        {railDoor}
        {bookFace ? (
          <>
            {/* B09 geometry (the crumb folds below sm so the phone keeps the
                room) on B14's label (#1027 — one name for `/` on every face). */}
            <Link
              to="/"
              className={`hidden min-h-6 shrink-0 items-center text-muted transition-colors hover:text-foreground sm:inline-flex ${FOCUS}`}
            >
              {t("shell.topbar.atelier")}
            </Link>
            <span aria-hidden="true" className="hidden text-outline-variant sm:inline">
              /
            </span>
            <span className={`${SERIF} truncate text-base font-semibold tracking-tight text-foreground`}>
              {place}
            </span>
            {active?.series_volume != null && (
              <span className="ml-2 shrink-0 rounded border border-border bg-surface-container-low px-1.5 py-0.5 font-mono text-[10px] text-muted">
                {t("shell.topbar.volume", { volume: active.series_volume })}
              </span>
            )}
          </>
        ) : settingsFace ? (
          <>
            <Link to="/" className={`inline-flex min-h-6 shrink-0 items-center text-muted transition-colors hover:text-foreground ${FOCUS}`}>
              {t("shell.topbar.atelier")}
            </Link>
            <span aria-hidden="true" className="text-outline-variant">
              /
            </span>
            <span className="truncate font-semibold text-foreground">{place}</span>
          </>
        ) : statisticsFace ? (
          <>
            <Link to="/" className={`inline-flex min-h-6 shrink-0 items-center text-muted transition-colors hover:text-foreground ${FOCUS}`}>
              {t("shell.topbar.atelier")}
            </Link>
            <span aria-hidden="true" className="text-outline-variant">
              /
            </span>
            <span className="truncate font-semibold text-foreground">{place}</span>
          </>
        ) : (
          <>
            <Link to="/" className={`inline-flex min-h-6 shrink-0 items-center text-muted transition-colors hover:text-foreground ${FOCUS}`}>
              {t("shell.topbar.atelier")}
            </Link>
            <span aria-hidden="true" className="text-outline-variant">
              /
            </span>
            <span className="truncate font-semibold text-foreground">{place}</span>
          </>
        )}
        {/* The save chip — the draft's sync-state geometry (tile 3), the
            same live owner as the rail foot and the editor foot. The dot
            pulses while the write is engaged; the honest sub-label is the
            tooltip. */}
        <span
          data-testid="topbar-save"
          title={t(saveFace.note)}
          className={`ml-3 hidden shrink-0 items-center gap-1.5 rounded border border-border bg-surface-container-low px-2 py-0.5 text-meta font-medium md:flex ${saveTone.text}`}
        >
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${saveTone.dot} ${saveStatus === "saving" ? "animate-pulse" : ""}`}
          />
          {t(saveFace.label)}
        </span>
      </div>

      <div className="flex shrink-0 items-center gap-3">
        {/* The search chip: INTERIM #882 — honestly disabled until the
            * shell palette wave ships the command palette, carrying the
            * platform's own shortcut (#1023). The drafted
            * tooltip names the reason; aria-describedby carries it to
            * assistive tech even while it waits for hover. Below the sm
            * breakpoint the chip folds away (#911): it is one interim
            * control, and the right cluster is otherwise rigid (shrink-0) —
            * at phone widths it alone pushed the document past the viewport.
            * Below md the word chip folds too (#1011): the shelf's metrics
            * and the editor foot carry the same number, so the compact bar
            * keeps the real controls — the language switcher (code-only
            * face below sm) and the user menu — instead. */}
        <div className="group relative hidden cursor-not-allowed sm:block">
          <button
            type="button"
            disabled
            // The visible label rides the name (WCAG 2.5.3): the name spells
            // out what the keycap shows — the search word and the platform's
            // real shortcut, whose visible run ("Suchen K" on Apple platforms,
            // "Suchen Ctrl+K" elsewhere) it carries verbatim, so the cap and
            // the name never disagree (#1023). The note below carries the
            // reason the shortcut does not work yet.
            aria-label={searchLabel}
            aria-describedby={searchNoteId}
            className="flex cursor-not-allowed items-center gap-2 rounded border border-border/80 bg-surface-container-low px-2.5 py-1 text-meta text-muted opacity-75"
          >
            <Icon name="search" size={17} />
            <span>{t("shell.topbar.search")}</span>
            {/* The space keeps the visible label two words in the text
                content as it is on screen, so the name's visible run stays a
                literal substring of what a reader sees. A whitespace-only
                flex child paints nothing, so the bar's gap stays the only
                spacing. */}
            {" "}
            {/* The keycap is a visual hint and stays aria-hidden: its text is
                the bundled mono K, and the name already spells out the
                shortcut. The command mark is the app's own SVG — the bundled
                mono's Latin subset has no U+2318, and setting the glyph as
                text would hand the cap back to the machine's system font.
                Off Apple platforms the cap names the Ctrl key it means. */}
            <kbd
              aria-hidden="true"
              className="inline-flex items-center gap-px rounded border border-border bg-surface-container-lowest px-1.5 py-0.5 font-mono text-[10px] text-muted"
            >
              {mac ? <Icon name="command" size={10} /> : "Ctrl+"}
              K
            </kbd>
          </button>
          <div
            id={searchNoteId}
            role="tooltip"
            className="absolute right-0 top-full z-50 mt-1.5 hidden whitespace-nowrap rounded bg-inverse-surface px-2.5 py-1 text-[11px] text-inverse-foreground shadow-overlay group-hover:block"
          >
            {t("shell.topbar.search.note")}
          </div>
        </div>

        {/* The word chip: the real Σ, never the draft's mock figure. Below
            md it folds away — the editor's own foot and the shelf's metrics
            carry the same number, and the narrower bar keeps its controls
            reachable instead (#1011). */}
        <div data-testid="topbar-words" className="hidden items-center gap-1.5 rounded border border-border bg-surface-container-low px-2.5 py-1 text-meta font-medium text-foreground md:flex">
          <span className="text-primary">
            <Icon name="write" size={16} />
          </span>
          <span className="tabular-nums">{wordsValue}</span>
        </div>

        {/* The help entry: the handbook chip beside the language switcher.
            It opens the Help Centre dialog on the shared `help-centre`
            surface — every registered topic, grouped by capability. */}
        <button
          type="button"
          ref={helpButtonRef}
          aria-haspopup="dialog"
          aria-expanded={helpOpen}
          onClick={() => setHelpOpen(true)}
          className={`flex shrink-0 items-center gap-1.5 rounded border border-border bg-surface-container-low px-2.5 py-1 text-meta font-medium text-foreground transition-colors hover:border-outline-variant ${FOCUS}`}
        >
          <span className="text-primary">
            <Icon name="menuBook" size={16} />
          </span>
          {t("shell.help.button")}
        </button>

        {/* The language chip: the real switcher (D17), the shared
            contract's chrome face — not the pre-checkpoint passive DE. */}
        <LanguageChip />

        {/* The user block: the wired tile (W7 Task 3) — initials and name,
            the menu that doors into the settings surface. */}
        <UserBlock />
      </div>

      {helpOpen && (
        <HelpCentreDialog
          surface="help-centre"
          open={helpOpen}
          onClose={() => setHelpOpen(false)}
          returnFocusTo={helpButtonRef}
        />
      )}
    </header>
  );
}
