/**
 * The explorer column (W4 Tasks 11/13) — the scene-centric draft's 280px
 * left column on the shell's tokens: the identity card, the daily ring,
 * the tension card, the scene tree and the shelf mini-card. The tree's
 * CRUD doors are LIVE (Task 13): create chapter/scene, the row menus
 * (rename/edit, the scene's split command, delete — the shelf quick menu's
 * discipline, the drafts draw no tree affordance of their own), drag
 * reorder at both levels and the honest notice under the tree. The column itself writes nothing —
 * every action asks the page through a callback; the page owns the
 * mutations, the selection and the optimistic order.
 *
 * Honest readings of the draft (the gap doc records them):
 * - The daily ring is REAL: the activity aggregate's goal fields — the
 *   same source the shelf banner reads (today_words vs daily_goal_words,
 *   goal_remaining, goal_met). Unset keeps the honest neutral; the inline
 *   setter affordance (D20) is LIVE (Task 19) — it opens the goal dialog
 *   on the atelier's daily goal. The identity card carries the
 *   book-settings door (the dialog's opener — the draft draws none).
 * - The tension card's stage label is REAL (the planning storyboard's own
 *   title key, resolved against the catalog); the curve is the drafted
 *   PLACEHOLDER (INTERIM #879 — no tension data exists, the draft's curve
 *   and figures never ship as data). The label row carries the real scene
 *   codes: first, active, last.
 * - The tree's status dots are NEUTRAL (INTERIM #873 — no chapter/scene
 *   status field exists): faint ink, terracotta for the active scene. The
 *   active marker is the last-edited scene (updated_at) — the hero door's
 *   own rule.
 * - The draft's drag handles are REAL now (Task 11 omitted them as false
 *   affordance): the scene rows carry the drawn `drag_indicator` (faint
 *   until hover, always on the active row); the chapter header carries
 *   the same grip one level up — the draft draws no chapter grip, the
 *   brief's chapter reorder owns the extension. The focused grip moves
 *   one step with the arrow keys (the keyboard's own drag — HTML5 drag
 *   is mouse-only); a scene never crosses its chapter (spec §12: the
 *   cross-chapter move is not drafted, just absent).
 * - Word counts are the rows' own, tabular; long titles truncate with the
 *   full title in the tooltip (Kachel 5); many chapters scroll (Kachel 6).
 */

import { Link } from "@tanstack/react-router";
import type { UseQueryResult } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import type { Activity, Chapter, Novel, Scene, Storyboard } from "@shell/lib/api/client";
import { PALETTE } from "@shell/lib/cover/BookCover";
import { coverModel } from "@shell/lib/cover/cover";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { movedIds, type SceneEntry, type TreeNotice } from "./workspace";
import { DailyRing, FOCUS, IdentityCard, SERIF, TensionCard } from "./explorerCards";
import { ChapterCard, NoticeLine } from "./explorerRows";
import type { DragContract, DragState } from "./explorerRows";


/** One keyboard move's focus watch: the grip and the arrangement the page
 *  was asked to apply. Once matched it guards a rejected revert or conflict. */
interface PendingGripFocus {
  level: "chapter" | "scene";
  id: string;
  chapterId: string | null;
  expected: readonly string[];
  matched: boolean;
}

function sameOrder(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((id, at) => id === right[at]);
}

function gripIds(root: ParentNode, selector: string, prefix: string): string[] {
  return Array.from(root.querySelectorAll<HTMLElement>(selector))
    .map((grip) => grip.dataset.treeGrip)
    .filter((value): value is string => value !== undefined && value.startsWith(prefix))
    .map((value) => value.slice(prefix.length));
}

/** The rendered grip order from the live DOM — the rail's chapters or one
 *  chapter's scenes — so a render whose props lag the DOM cannot consume or
 *  satisfy the watch early. */
function renderedGripOrder(
  tree: HTMLElement | null,
  level: "chapter" | "scene",
  chapterId: string | null,
): string[] | null {
  if (tree === null) return null;
  if (level === "chapter") {
    return gripIds(tree, '[data-tree-grip^="chapter:"]', "chapter:");
  }
  if (chapterId === null) return null;
  const card = Array.from(
    tree.querySelectorAll<HTMLElement>('[data-testid^="tree-chapter-"]'),
  ).find((element) => element.dataset.testid === `tree-chapter-${chapterId}`);
  if (card === undefined) return null;
  return gripIds(card, '[data-tree-grip^="scene:"]', "scene:");
}

/** Restore focus only when the DOM reorder dropped it to the document body;
 *  never steal focus from an element the writer moved to. */
function restoreGripFocus(tree: HTMLElement | null, pending: PendingGripFocus): void {
  if (tree === null) return;
  const grip = tree.querySelector<HTMLButtonElement>(
    `[data-tree-grip="${pending.level}:${pending.id}"]`,
  );
  if (grip === null) return;
  const active = document.activeElement;
  if (active === grip) return;
  if (active === null || active === document.body || active === document.documentElement) {
    grip.focus();
  }
}


export function ExplorerColumn({
  novel,
  chapters,
  sceneResults,
  entries,
  activeSceneId,
  activeChapterId,
  collapsed,
  onToggleChapter,
  onSelectChapter,
  onSelectScene,
  onCreateChapter,
  onCreateScene,
  onEditChapter,
  onEditScene,
  onDeleteChapter,
  onDeleteScene,
  onSplitScene,
  onMenuOpenChange = () => {},
  onReorderChapters,
  onReorderScenes,
  reorderBusy,
  createBusy,
  notice,
  onNoticeRetry,
  onNoticeDismiss,
  onOpenSettings,
  onEditGoal,
  activity,
  storyboard,
  displacedCount = 0,
  displacedError = false,
  onOpenDisplacedScenes = () => {},
  onRetryDisplacedScenes = () => {},
}: {
  novel: Novel;
  chapters: readonly Chapter[];
  /** Aligned with `chapters` — one scene answer per chapter. */
  sceneResults: readonly UseQueryResult<Scene[]>[];
  entries: readonly SceneEntry[];
  activeSceneId: string | null;
  activeChapterId: string | null;
  collapsed: ReadonlySet<string>;
  onToggleChapter: (chapterId: string) => void;
  onSelectChapter: (chapterId: string) => void;
  onSelectScene: (sceneId: string) => void;
  /** The create doors — the page owns the write and the selection move. */
  onCreateChapter: () => void;
  onCreateScene: (chapterId: string) => void;
  /** The row menus' hand-offs — the page opens the dialog; the opener id
   *  is the menu trigger's, the dialog's focus return. */
  onEditChapter: (chapter: Chapter, openerId: string) => void;
  onEditScene: (entry: SceneEntry, openerId: string) => void;
  onDeleteChapter: (chapter: Chapter, openerId: string) => void;
  onDeleteScene: (entry: SceneEntry, openerId: string) => void;
  /** The scene row's split command (the scene-prose/2 change): the page
   *  selects an inactive row first, then opens the editor's command. */
  onSplitScene: (entry: SceneEntry) => void;
  /** A row menu's open state (#1012) — the page keeps it in its overlay
   *  state so the ghost's Esc yields while the portaled menu stands. The
   *  id is `chapter:<id>` or `scene:<id>`. */
  onMenuOpenChange?: (id: string, open: boolean) => void;
  /** The whole permutation the drag asks for — the page writes it into
   *  the cache optimistically and PUTs the whole set. Returns whether the
   *  parent applied the optimistic order (false when nothing was rendered). */
  onReorderChapters: (ids: string[]) => boolean;
  onReorderScenes: (chapterId: string, ids: string[]) => boolean;
  reorderBusy: boolean;
  createBusy: boolean;
  notice: TreeNotice | null;
  onNoticeRetry: () => void;
  onNoticeDismiss: () => void;
  /** The settings doors (Task 19) — the identity card's book-settings
   *  door and the ring's daily-goal setter; the page owns the dialogs. */
  onOpenSettings: () => void;
  onEditGoal: () => void;
  activity: UseQueryResult<Activity>;
  storyboard: UseQueryResult<Storyboard>;
  /** How many rescue copies a replacing import kept; the entry renders only
   *  when at least one stands. */
  displacedCount?: number;
  /** The initial list read failed: show the localized retry instead of
   *  silently treating it as an empty list. */
  displacedError?: boolean;
  onOpenDisplacedScenes?: () => void;
  onRetryDisplacedScenes?: () => void;
}) {
  const t = useTranslation();
  const active = entries.find((entry) => entry.scene.id === activeSceneId) ?? null;
  const monogram = coverModel({ title: novel.title, genre: novel.genre, size: "mini" });
  const palette = PALETTE[monogram.channel];

  // The drag state — the column owns it, the rows ask through the
  // contract. The LOGIC reads refs: a drag's events can land in one task
  // (the browser's native sequence spans tasks, but a synthetic dispatch
  // may not), and a state read would see the pre-drag render. The state
  // mirrors the refs for the paint alone — the lifted row's dim, the
  // insertion edge.
  const dragRef = useRef<DragState | null>(null);
  const dropRef = useRef<{ id: string; before: boolean } | null>(null);
  const treeRef = useRef<HTMLElement | null>(null);
  const pendingGripFocusRef = useRef<PendingGripFocus | null>(null);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [drop, setDrop] = useState<{ id: string; before: boolean } | null>(null);
  const chapterIds = chapters.map((chapter) => chapter.id);

  // The keyboard move reorders the keyed rows; if the DOM move drops focus
  // from the grip, restore it once the rendered order takes the expected
  // arrangement. A same-order render (the synchronous notice clear) leaves
  // the watch armed. Once matched, any different arrangement — the exact
  // rejected revert or a conflict/refetch truth — restores focus first, and
  // a clean settled write disarms the watch.
  useLayoutEffect(() => {
    const pending = pendingGripFocusRef.current;
    if (pending === null) return;
    const order = renderedGripOrder(treeRef.current, pending.level, pending.chapterId);
    if (order === null) return;
    if (!pending.matched) {
      if (!sameOrder(order, pending.expected)) return;
      pending.matched = true;
      restoreGripFocus(treeRef.current, pending);
    } else if (!sameOrder(order, pending.expected)) {
      restoreGripFocus(treeRef.current, pending);
      pendingGripFocusRef.current = null;
      return;
    }
    // A settled write with its notice clear has no revert left to guard.
    if (!reorderBusy && notice === null) pendingGripFocusRef.current = null;
  });

  const contract: DragContract = {
    drag,
    drop,
    busy: reorderBusy,
    start: (level, id, chapterId) => {
      pendingGripFocusRef.current = null;
      if (reorderBusy) return;
      dragRef.current = { level, id, chapterId };
      setDrag(dragRef.current);
    },
    over: (event, level, targetId, chapterId) => {
      const lifted = dragRef.current;
      if (lifted === null || lifted.level !== level) return;
      if (level === "scene" && lifted.chapterId !== chapterId) return;
      if (lifted.id === targetId) {
        dropRef.current = null;
        setDrop(null);
        return;
      }
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      const rect = event.currentTarget.getBoundingClientRect();
      const before = event.clientY < rect.top + rect.height / 2;
      if (dropRef.current?.id !== targetId || dropRef.current.before !== before) {
        dropRef.current = { id: targetId, before };
        setDrop(dropRef.current);
      }
    },
    finish: (event, level, targetId, chapterId, ids) => {
      pendingGripFocusRef.current = null;
      const lifted = dragRef.current;
      if (lifted === null || lifted.level !== level) return;
      if (level === "scene" && lifted.chapterId !== chapterId) return;
      event.preventDefault();
      const edge = dropRef.current;
      const before = edge?.id === targetId ? edge.before : false;
      const next = movedIds(ids, lifted.id, targetId, before);
      dragRef.current = null;
      dropRef.current = null;
      setDrag(null);
      setDrop(null);
      // The stored order unchanged is no arrangement — no write owed.
      if (next.join("\u0000") === ids.join("\u0000")) return;
      if (level === "chapter") onReorderChapters(next);
      else if (chapterId !== null) onReorderScenes(chapterId, next);
    },
    end: () => {
      pendingGripFocusRef.current = null;
      dragRef.current = null;
      dropRef.current = null;
      setDrag(null);
      setDrop(null);
    },
    move: (level, id, chapterId, ids, direction) => {
      if (reorderBusy) return;
      const at = ids.indexOf(id);
      const target = ids[at + direction];
      if (at < 0 || target === undefined) return;
      const next = movedIds(ids, id, target, direction === -1);
      const applied =
        level === "chapter"
          ? onReorderChapters(next)
          : chapterId !== null
            ? onReorderScenes(chapterId, next)
            : false;
      pendingGripFocusRef.current = applied
        ? { level, id, chapterId, expected: next, matched: false }
        : null;
    },
  };

  // The scene door's target: the active chapter (the resolved one — the
  // last-edited fallback when no selection stands). The tree renders only
  // with chapters, so the fallback always names a row.
  const sceneTarget = activeChapterId ?? chapterIds[0] ?? null;

  return (
    <aside
      ref={treeRef}
      aria-label={t("writing.workspace.explorer.label")}
      className="flex h-full w-[280px] shrink-0 flex-col border-r border-border bg-surface-container-low/60 text-meta max-lg:w-full max-lg:bg-surface-container-low"
    >
      <div data-testid="explorer-body" className="flex-1 space-y-3 overflow-y-auto p-3">
        <IdentityCard novel={novel} onOpenSettings={onOpenSettings} />
        {displacedError ? (
          <div
            role="alert"
            data-testid="displaced-scenes-error"
            className="rounded-[var(--radius-control)] border border-danger/30 bg-danger/10 p-2.5 text-meta"
          >
            <p className="leading-snug text-danger">{t("writing.displaced.listFailed")}</p>
            <button
              type="button"
              onClick={onRetryDisplacedScenes}
              className={`mt-1 inline-flex min-h-6 items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
            >
              {t("writing.displaced.retry")}
            </button>
          </div>
        ) : displacedCount > 0 ? (
          <button
            id="displaced-scenes-door"
            data-testid="displaced-scenes-door"
            type="button"
            onClick={onOpenDisplacedScenes}
            className={`flex w-full items-center justify-between gap-2 rounded-[var(--radius-control)] border border-border bg-panel px-2.5 py-1.5 text-meta text-foreground transition-colors hover:bg-surface-container-low ${FOCUS}`}
          >
            <span className="inline-flex min-w-0 items-center gap-1.5">
              <Icon name="historyEdu" size={13} />
              <span className="truncate">{t("writing.displaced.entry")}</span>
            </span>
            <span className="font-mono text-eyebrow tabular-nums text-muted">{displacedCount}</span>
          </button>
        ) : null}
        <DailyRing activity={activity} onEditGoal={onEditGoal} />
        <TensionCard
          storyboard={storyboard}
          entries={entries}
          active={active}
          activeChapterId={activeChapterId}
        />
        {chapters.length === 0 ? (
          /* Kachel 3 — the empty book's invitation, the first chapter's
             door live (D16: the new chapter opens on the empty-chapter
             face, the canonical first-scene invitation). */
          <div
            data-testid="explorer-empty-book"
            className="flex flex-col justify-between rounded-[var(--radius-control)] border border-dashed border-primary/40 bg-panel p-3.5"
          >
            <div>
              <span className="font-mono text-eyebrow font-semibold uppercase tracking-wider text-primary">
                {t("writing.workspace.emptyBook.eyebrow")}
              </span>
              <p className="mt-1.5 text-meta font-medium text-foreground">
                {t("writing.workspace.emptyBook.title")}
              </p>
              <p className="mt-1 text-eyebrow leading-snug text-muted">
                {t("writing.workspace.emptyBook.body")}
              </p>
            </div>
            <button
              type="button"
              disabled={createBusy}
              onClick={onCreateChapter}
              className={`mt-3 flex w-full items-center justify-center gap-1 rounded-[var(--radius-sm)] bg-primary px-2 py-1.5 text-eyebrow font-medium text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 ${FOCUS} ${createBusy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              <Icon name="plus" size={13} />
              <span>{t("writing.workspace.emptyBook.action")}</span>
            </button>
          </div>
        ) : (
          <div data-testid="explorer-tree" className="space-y-2 pt-1">
            <div className="flex items-center justify-between px-1">
              <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                {t("writing.workspace.tree.title")}
              </span>
              <span className="font-mono text-eyebrow tabular-nums text-muted">
                {t("writing.workspace.tree.total", { count: novel.word_count })}
              </span>
            </div>
            {chapters.map((chapter, at) => (
              <ChapterCard
                key={chapter.id}
                chapter={chapter}
                scenes={sceneResults[at]?.data ?? []}
                scenesPending={sceneResults[at]?.isPending ?? false}
                scenesError={sceneResults[at]?.isError ?? false}
                collapsed={collapsed.has(chapter.id)}
                activeSceneId={activeSceneId}
                contract={contract}
                chapterIds={chapterIds}
                onToggle={onToggleChapter}
                onSelect={onSelectChapter}
                onSelectScene={onSelectScene}
                onEditChapter={onEditChapter}
                onDeleteChapter={onDeleteChapter}
                onEditScene={onEditScene}
                onSplitScene={onSplitScene}
                onDeleteScene={onDeleteScene}
                onMenuOpenChange={onMenuOpenChange}
              />
            ))}
            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                disabled={createBusy}
                onClick={onCreateChapter}
                className={`flex items-center justify-center gap-1 rounded-[var(--radius-sm)] border border-border bg-panel px-2 py-1.5 text-eyebrow text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS} ${createBusy ? "cursor-not-allowed opacity-60" : ""}`}
              >
                <Icon name="plus" size={12} />
                <span>{t("writing.workspace.tree.newChapter")}</span>
              </button>
              <button
                type="button"
                disabled={createBusy || sceneTarget === null}
                onClick={() => {
                  if (sceneTarget !== null) onCreateScene(sceneTarget);
                }}
                className={`flex items-center justify-center gap-1 rounded-[var(--radius-sm)] border border-border bg-panel px-2 py-1.5 text-eyebrow text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS} ${createBusy || sceneTarget === null ? "cursor-not-allowed opacity-60" : ""}`}
              >
                <Icon name="plus" size={12} />
                <span>{t("writing.workspace.tree.newScene")}</span>
              </button>
            </div>
          </div>
        )}
        {notice !== null && <NoticeLine notice={notice} onRetry={onNoticeRetry} onDismiss={onNoticeDismiss} />}
      </div>

      {/* The shelf mini-card — the cover system's pigment at chip size,
          the way back to the atelier's overview. */}
      <div className="shrink-0 border-t border-border bg-panel/70 p-3">
        <Link
          to="/"
          className={`group flex items-center gap-2.5 rounded-[var(--radius-sm)] p-2 transition-colors hover:bg-surface-container-low ${FOCUS}`}
        >
          <span
            className={`flex h-8 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] shadow-card ${palette.ground} ${palette.ink}`}
          >
            <span className={`${SERIF} [font-size:var(--cover-font-7)] font-bold leading-none`}>{monogram.monogramText}</span>
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1 text-foreground transition-colors group-hover:text-primary">
              <span className="rotate-180">
                <Icon name="arrowRight" size={12} />
              </span>
              <span className="truncate text-meta font-medium">{t("writing.workspace.mini.back")}</span>
            </span>
            <span className="block truncate text-eyebrow text-muted">{t("writing.workspace.mini.sub")}</span>
          </span>
        </Link>
      </div>
    </aside>
  );
}
