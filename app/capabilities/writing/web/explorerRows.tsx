/**
 * The explorer column's tree rows, split out of ExplorerColumn.tsx:
 * scene rows, chapter cards and the notice line.
 */

import { useId, type DragEvent } from "react";

import type { Chapter, Scene } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { Bone } from "./ShelfStates";
import { TreeMenu } from "./TreeMenu";
import { sceneTitle, type SceneEntry, type TreeNotice } from "./workspace";
import { FOCUS, SERIF } from "./explorerCards";


/** The two levels the tree reorders — the chapter rail and a chapter's
 *  scenes (within-chapter only, spec §12). */
type Level = "chapter" | "scene";

/** The drag in flight — what is lifted, and (for a scene) its chapter. */
export interface DragState {
  level: Level;
  id: string;
  chapterId: string | null;
}

/**
 * The tree's drag contract — the column owns the state, the rows ask
 * through it. `over` marks the insertion edge (the target's midpoint
 * decides before/after), `finish` computes the whole permutation and asks
 * the page; `move` is the keyboard's one-step drag on the focused grip.
 * A busy reorder holds every path — one arrangement on the wire at a time.
 */
export interface DragContract {
  drag: DragState | null;
  drop: { id: string; before: boolean } | null;
  busy: boolean;
  start: (level: Level, id: string, chapterId: string | null) => void;
  over: (event: DragEvent, level: Level, targetId: string, chapterId: string | null) => void;
  finish: (
    event: DragEvent,
    level: Level,
    targetId: string,
    chapterId: string | null,
    ids: readonly string[],
  ) => void;
  end: () => void;
  move: (level: Level, id: string, chapterId: string | null, ids: readonly string[], direction: -1 | 1) => void;
}


/** The insertion edge — an inset rule on the target's top or bottom, no
 *  layout shift (the shadow paints inside the row's own box). */
function edgeClass(drop: { id: string; before: boolean } | null, id: string): string {
  if (drop?.id !== id) return "";
  return drop.before
    ? "[box-shadow:var(--drop-edge-top)]"
    : "[box-shadow:var(--drop-edge-bottom)]";
}


/** The draft's `drag_indicator` grip — draggable, and a real button: the
 *  focused grip steps one row per arrow key (the keyboard's own drag, no
 *  invented geometry). Faint until hover or focus on an inactive row, the
 *  draft's own calm; always visible on the active scene. */
function DragGrip({
  label,
  level,
  id,
  chapterId,
  ids,
  contract,
  visible,
  active,
}: {
  label: string;
  level: Level;
  id: string;
  chapterId: string | null;
  ids: readonly string[];
  contract: DragContract;
  visible: boolean;
  active: boolean;
}) {
  const t = useTranslation();
  const hintId = `move-hint-${useId().replace(/:/g, "")}`;
  return (
    <>
      <button
        type="button"
        draggable
        aria-label={label}
        aria-describedby={hintId}
        data-tree-grip={`${level}:${id}`}
        onDragStart={(event) => {
          event.dataTransfer.setData("text/plain", id);
          event.dataTransfer.effectAllowed = "move";
          contract.start(level, id, chapterId);
        }}
        onDragEnd={contract.end}
        onKeyDown={(event) => {
          if (event.key === "ArrowUp") {
            event.preventDefault();
            contract.move(level, id, chapterId, ids, -1);
          } else if (event.key === "ArrowDown") {
            event.preventDefault();
            contract.move(level, id, chapterId, ids, 1);
          }
        }}
        className={`flex h-6 w-6 shrink-0 cursor-grab items-center justify-center rounded-[var(--radius-sm)] transition-opacity active:cursor-grabbing ${FOCUS} ${
          active ? "text-primary/70" : "text-muted"
        } ${visible ? "" : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"}`}
      >
        <Icon name="dragIndicator" size={13} />
      </button>
      <span id={hintId} hidden>
        {t("writing.workspace.tree.moveHint")}
      </span>
    </>
  );
}


/** One scene row — the neutral dot (#873), the label, the tabular count,
 *  the draft's grip and the row's options menu. The select button keeps
 *  the row's name; grip and menu are siblings, never nested controls. */
function SceneRow({
  entry,
  active,
  contract,
  sceneIds,
  onSelect,
  onEdit,
  onSplit,
  onDelete,
  onMenuOpenChange,
}: {
  entry: SceneEntry;
  active: boolean;
  contract: DragContract;
  sceneIds: readonly string[];
  onSelect: (sceneId: string) => void;
  onEdit: (entry: SceneEntry, openerId: string) => void;
  onSplit: (entry: SceneEntry) => void;
  onDelete: (entry: SceneEntry, openerId: string) => void;
  onMenuOpenChange: (id: string, open: boolean) => void;
}) {
  const t = useTranslation();
  const { scene, chapter } = entry;
  const label = t("writing.workspace.tree.sceneLabel", {
    number: scene.position,
    title: sceneTitle(scene.title, t("writing.workspace.untitledScene")),
  });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the row is the drag contract's drop target; the keyboard moves scenes through the grip inside it.
    <div
      data-testid={`tree-scene-${scene.id}`}
      onDragOver={(event) => contract.over(event, "scene", scene.id, chapter.id)}
      onDrop={(event) => contract.finish(event, "scene", scene.id, chapter.id, sceneIds)}
      className={`group flex items-center gap-1 rounded-[var(--radius-sm)] border px-2 py-1.5 transition-colors ${
        active
          ? "border-primary/30 bg-primary/10 shadow-card"
          : "border-transparent hover:bg-surface-container-low"
      } ${edgeClass(contract.drop, scene.id)} ${contract.drag?.id === scene.id ? "opacity-50" : ""}`}
    >
      <DragGrip
        label={t("writing.workspace.tree.moveScene", { number: scene.position, chapter: chapter.position + 1 })}
        level="scene"
        id={scene.id}
        chapterId={chapter.id}
        ids={sceneIds}
        contract={contract}
        visible={active}
        active={active}
      />
      <button
        type="button"
        onClick={() => onSelect(scene.id)}
        aria-current={active ? "true" : undefined}
        className={`flex min-w-0 flex-1 items-center justify-between rounded-[var(--radius-sm)] text-left ${FOCUS} ${
          active ? "font-medium text-primary" : "text-muted hover:text-foreground"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span
            aria-hidden="true"
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${active ? "bg-primary" : "bg-muted/60"}`}
          />
          <span className="truncate text-meta" title={label}>
            {label}
          </span>
        </span>
        <span
          className={`shrink-0 pl-1 font-mono text-eyebrow tabular-nums ${active ? "font-semibold text-primary" : "text-muted"}`}
        >
          {t("writing.workspace.tree.words", { count: scene.word_count })}
        </span>
      </button>
      <TreeMenu
        label={t("writing.workspace.tree.sceneOptions")}
        editLabel={t("writing.workspace.tree.editScene")}
        onEdit={(openerId) => onEdit(entry, openerId)}
        onSplit={() => onSplit(entry)}
        onDelete={(openerId) => onDelete(entry, openerId)}
        onOpenChange={(open) => onMenuOpenChange(`scene:${scene.id}`, open)}
      />
    </div>
  );
}


/** One chapter card — the header (chevron + select + count + grip + menu)
 *  and the scenes. The card is the chapter level's drop target; the grip
 *  sits at the header's right (the draft draws no chapter grip — the
 *  brief's chapter reorder owns the extension, the drawn left anatomy
 *  stands). */
export function ChapterCard({
  chapter,
  scenes,
  scenesPending,
  scenesError,
  collapsed,
  activeSceneId,
  contract,
  chapterIds,
  onToggle,
  onSelect,
  onSelectScene,
  onEditChapter,
  onDeleteChapter,
  onEditScene,
  onSplitScene,
  onDeleteScene,
  onMenuOpenChange,
}: {
  chapter: Chapter;
  scenes: readonly Scene[];
  scenesPending: boolean;
  scenesError: boolean;
  collapsed: boolean;
  activeSceneId: string | null;
  contract: DragContract;
  chapterIds: readonly string[];
  onToggle: (chapterId: string) => void;
  onSelect: (chapterId: string) => void;
  onSelectScene: (sceneId: string) => void;
  onEditChapter: (chapter: Chapter, openerId: string) => void;
  onDeleteChapter: (chapter: Chapter, openerId: string) => void;
  onEditScene: (entry: SceneEntry, openerId: string) => void;
  onSplitScene: (entry: SceneEntry) => void;
  onDeleteScene: (entry: SceneEntry, openerId: string) => void;
  onMenuOpenChange: (id: string, open: boolean) => void;
}) {
  const t = useTranslation();
  const number = chapter.position + 1;
  const name = t("writing.workspace.tree.chapterName", {
    number,
    title: sceneTitle(chapter.title, t("writing.workspace.untitledChapter")),
  });
  const ordered = [...scenes].sort((a, b) => a.position - b.position);
  const sceneIds = ordered.map((scene) => scene.id);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the card is the drag contract's drop target; the keyboard moves chapters through the grip inside it.
    <div
      data-testid={`tree-chapter-${chapter.id}`}
      onDragOver={(event) => contract.over(event, "chapter", chapter.id, null)}
      onDrop={(event) => contract.finish(event, "chapter", chapter.id, null, chapterIds)}
      className={`overflow-hidden rounded-[var(--radius-control)] border border-border bg-panel ${edgeClass(contract.drop, chapter.id)} ${
        contract.drag?.id === chapter.id ? "opacity-50" : ""
      }`}
    >
      <div className="group flex items-center justify-between gap-1 border-b border-border bg-surface-container-low/50 px-2.5 py-2">
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <button
            type="button"
            onClick={() => onToggle(chapter.id)}
            aria-label={t(collapsed ? "writing.workspace.tree.expand" : "writing.workspace.tree.collapse", { number })}
            aria-expanded={!collapsed}
            className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS}`}
          >
            <Icon name={collapsed ? "expandLess" : "chevronDown"} size={14} />
          </button>
          <button
            type="button"
            onClick={() => onSelect(chapter.id)}
            className={`min-w-0 flex-1 rounded-[var(--radius-sm)] text-left ${FOCUS}`}
          >
            <span className={`${SERIF} block truncate text-meta font-semibold text-foreground`} title={name}>
              {name}
            </span>
          </button>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <span className="font-mono text-eyebrow tabular-nums text-muted">
            {t("writing.workspace.tree.words", { count: chapter.word_count })}
          </span>
          <DragGrip
            label={t("writing.workspace.tree.moveChapter", { number })}
            level="chapter"
            id={chapter.id}
            chapterId={null}
            ids={chapterIds}
            contract={contract}
            visible={false}
            active={false}
          />
          <TreeMenu
            label={t("writing.workspace.tree.chapterOptions")}
            editLabel={t("writing.workspace.tree.rename")}
            onEdit={(openerId) => onEditChapter(chapter, openerId)}
            onDelete={(openerId) => onDeleteChapter(chapter, openerId)}
            onOpenChange={(open) => onMenuOpenChange(`chapter:${chapter.id}`, open)}
          />
        </div>
      </div>
      {!collapsed && (
        <div className="space-y-0.5 p-1">
          {scenesPending ? (
            <>
              <Bone className="h-6 w-full" />
              <Bone className="h-6 w-4/5" />
            </>
          ) : scenesError ? (
            <p className="px-2 py-1.5 font-mono text-eyebrow text-muted">—</p>
          ) : ordered.length === 0 ? (
            /* D16's real state — the chapter stands, no scene invented. */
            <p className="px-2 py-1.5 pl-5 text-eyebrow italic text-muted">
              {t("writing.workspace.tree.emptyChapter")}
            </p>
          ) : (
            ordered.map((scene) => (
              <SceneRow
                key={scene.id}
                entry={{ scene, chapter }}
                active={scene.id === activeSceneId}
                contract={contract}
                sceneIds={sceneIds}
                onSelect={onSelectScene}
                onEdit={onEditScene}
                onSplit={onSplitScene}
                onDelete={onDeleteScene}
                onMenuOpenChange={onMenuOpenChange}
              />
            ))
          )}
        </div>
      )}
    </div>
  );
}


/** The honest notice under the tree — the shelf quick menu's gentle error
 *  line: the loss-free message (or the conflict's current-truth note), the
 *  retry that re-runs the very ask, and the dismissal. */
export function NoticeLine({
  notice,
  onRetry,
  onDismiss,
}: {
  notice: TreeNotice;
  onRetry: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslation();
  const messageKey = {
    createChapterFailed: "writing.workspace.crud.createChapterError",
    createSceneFailed: "writing.workspace.crud.createSceneError",
    reorderConflict: "writing.workspace.crud.reorderConflict",
    reorderFailed: "writing.workspace.crud.reorderError",
  } as const;
  return (
    <div
      data-testid="explorer-notice"
      role="alert"
      className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 shadow-card"
    >
      <div className="flex items-start gap-1.5">
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={14} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-meta leading-tight text-foreground">{t(messageKey[notice.kind])}</p>
          <button
            type="button"
            onClick={onRetry}
            className={`mt-1 inline-flex min-h-6 items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("writing.shelf.error.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
        <button
          type="button"
          aria-label={t("writing.workspace.crud.noticeClose")}
          onClick={onDismiss}
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS}`}
        >
          <Icon name="cross" size={12} />
        </button>
      </div>
    </div>
  );
}
