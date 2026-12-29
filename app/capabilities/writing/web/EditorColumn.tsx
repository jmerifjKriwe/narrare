/**
 * The editor column (W4 Task 12, live) — the scene-centric draft's paper
 * stage on the shell's tokens: the 44px ribbon (breadcrumb + the derived
 * scene-code badge, the chapter-target pill, the tool doors), the scrolling
 * stage with the paper card (max-w 48rem), and the card's own anatomy:
 * running head, chapter/scene eyebrow, title, overline, sepia rule, the
 * editable drop-cap prose, foot.
 *
 * The prose is the ACTIVE scene's body, edited through TipTap (SceneEditor,
 * keyed per scene — a switch swaps the document, a save's refetch never
 * resets the caret). Every edit feeds the page's autosave (`onBodyChange`)
 * and moves the foot's live word count (the shared whitespace rule, the
 * same figure the server derives). The chapter stays the grouping shell.
 *
 * One save-status owner feeds three faces (D10): the foot's autosave line
 * here, the topbar chip and the rail sync dot read the same state through
 * the shell store. The foot speaks the draft's vocabulary — „Automatisch
 * gesichert" at rest, „Sicherung läuft …" while the write is engaged, and
 * KACHEL 9's red failure face with „Wiederholen" when a write refused (the
 * body stays in the editor until the retry lands). The ribbon carries
 * KACHEL 9's amber „Ungesicherte Änderungen" pill while words are unsaved.
 * Task 10's static foot interim ends here.
 *
 * Honest readings of the draft (the gap doc records them):
 * - The running head is `novel.author` beside the book (D22) — the book
 *   alone when no author stands. NO folio, NO page count (row 9).
 * - The chapter-target pill is LIVE (Task 19, D8/D20): the pair reads the
 *   chapter's own goal and count, the setter opens the goal dialog inline
 *   at the element; no goal keeps the neutral „—". Fokus is LIVE (Task 18)
 *   — the door opens the zen room, F9 the keyboard's own way in (D19);
 *   Verlauf waits for the editing wave (INTERIM #875), Export for the
 *   production wave (INTERIM #876).
 * - The foot's autosave line carries no timestamp: the draft's „vor 1 Min."
 *   is a mock relative claim; the honest line names the state, not a clock.
 * - The ghost text and the prompt bar are LIVE (Task 16): the continuation
 *   streams into the tail preview (the page's hook owns the ask, the editor
 *   the Tab insertion), the floating bar carries the real prompt parameter
 *   (D5) with the neutral Stil trigger (INTERIM #878).
 *
 * The empty faces answer per `workspace-states` (Kacheln 3/4): the
 * unwritten work and the first-scene invitation. Kachel 4's create door
 * is LIVE (Task 13) — the empty chapter is the canonical new-chapter
 * experience (D16), and „+ Szene 1 anlegen" starts it.
 */

import type { Editor } from "@tiptap/core";
import type { Chapter, Novel, Scene } from "@shell/lib/api/client";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { capitalizedWord } from "@shell/lib/numberWords";
import { unsavedStatus, type SaveStatus } from "@shell/lib/saveStatus";
import { countWords } from "@shell/lib/words";
import { Icon } from "@shell/ui/icons";
import { TextSelection } from "@tiptap/pm/state";
import { useCallback, useMemo, useRef, useState, type ComponentProps } from "react";

import { PromptBar } from "./PromptBar";
import { VersionHistory, type RestoreFailure } from "./VersionHistory";
import type { FlushOutcome } from "./useAutosave";
import { buildAnchorIndex, normalSpanToEditorRange } from "./anchorMap";
import { CommentPanel } from "./CommentPanel";
import { SceneEditor, type CommentSelectionText } from "./SceneEditor";
import { useSceneCommentsQuery, type SceneComment } from "./structure";
import type { SceneSplitRequest } from "./SceneSplit";
import type { RewriteOutcome, RewriteRequest } from "./proposals";
import { Spinner } from "./TreeDialogs";
import type { Continuation, SceneEntry, SinkController } from "./workspace";
import { sceneCodeNumbers, sceneTitle, takeDeskFocus } from "./workspace";
import { FOCUS, SERIF } from "@shell/ui/card";

/** The draft's disabled tool door — the geometry stays, the action waits. */
const DISABLED_DOOR =
  "flex cursor-not-allowed items-center gap-1 rounded-[var(--radius-sm)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted opacity-60";

/** The ribbon's chapter-target pill — LIVE (Task 19, D8/D20): the pair
 *  reads the chapter's own goal and its scene-derived count, the track
 *  fills with the real share; no goal keeps the neutral „—" and the
 *  empty track. The inline setter asks the page (the goal dialog writes
 *  the chapter's target through the chapter PUT). */
function ChapterTargetPill({ chapter, onEditTarget }: { chapter: Chapter; onEditTarget: () => void }) {
  const t = useTranslation();
  const goal = chapter.target_words;
  const share = goal != null && goal > 0 ? Math.min(100, (chapter.word_count / goal) * 100) : null;
  return (
    <div className="flex items-center gap-2 rounded-full border border-border bg-surface-container-low px-3 py-1 text-meta text-muted shadow-card">
      <span>
        {t("writing.workspace.ribbon.chapterTarget")}{" "}
        {goal != null ? (
          <strong className="font-mono text-foreground">
            {t("writing.workspace.ribbon.targetValue", { count: chapter.word_count, target: goal })}
          </strong>
        ) : (
          <strong className="font-mono text-foreground">—</strong>
        )}
      </span>
      <div aria-hidden="true" className="h-1.5 w-16 overflow-hidden rounded-full bg-border">
        {share !== null && (
          <div data-chapter-target-fill className="h-full bg-primary" style={{ width: `${share}%` }} />
        )}
      </div>
      <button
        type="button"
        id="ribbon-target-door"
        onClick={onEditTarget}
        aria-label={t("writing.workspace.ribbon.targetEdit")}
        title={t("writing.workspace.ribbon.targetEdit")}
        className={`flex h-6 min-w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS}`}
      >
        <Icon name="write" size={12} />
      </button>
    </div>
  );
}

/** The ribbon — the draft's 44px bar: breadcrumb + code badge left (with
 *  KACHEL 9's amber unsaved pill while words are unsaved), the chapter-target
 *  pill center, the tool doors right. */
function Ribbon({
  novel,
  entry,
  status,
  onEnterZen,
  onEditTarget,
  zenBusy,
  restoreBusy,
  versionsOpen,
  onToggleVersions,
}: {
  novel: Novel;
  entry: SceneEntry;
  status: SaveStatus;
  onEnterZen: () => void;
  onEditTarget: () => void;
  zenBusy: boolean;
  restoreBusy: boolean;
  /** The version-history panel's state, when the page handed the
   *  column its autosave doors: the Verlauf door then toggles the same
   *  panel the scene-header door toggles. Absent, the door keeps its
   *  interim disabled face below. */
  versionsOpen?: boolean;
  onToggleVersions?: () => void;
}) {
  const t = useTranslation();
  const code = sceneCodeNumbers(entry);
  // The zen exit's focus return (Task 21): the door takes the page's pending
  // flag exactly when it remounts after the room leaves — deterministic, no
  // rAF race with React's async commit. A stable ref, so it fires on mount
  // alone, not on every re-render.
  const focusDoorRef = useCallback((node: HTMLButtonElement | null) => {
    if (node !== null && takeDeskFocus()) node.focus();
  }, []);
  return (
    <div
      data-testid="workspace-ribbon"
      className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border bg-panel px-3 sm:gap-3 sm:px-5"
    >
      {/* Below md the breadcrumb folds to the scene code: the phone's width
          belongs to the prose and the one live door (#1011). */}
      <div className="flex min-w-0 items-center gap-2 text-meta">
        <span className={`${SERIF} hidden truncate text-muted md:inline`}>{novel.title}</span>
        <span aria-hidden="true" className="hidden text-outline-variant md:inline">/</span>
        <span className="hidden shrink-0 text-muted sm:inline">
          {t("writing.workspace.tree.chapterLabel", { number: code.chapter })}
        </span>
        <span aria-hidden="true" className="hidden text-outline-variant sm:inline">/</span>
        <span className="shrink-0 font-medium text-foreground">
          {t("writing.workspace.tree.sceneWord", { number: code.scene })}
        </span>
        <span className="ml-1 shrink-0 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-1.5 py-0.5 font-mono text-eyebrow text-muted">
          {t("writing.workspace.sceneCode", code)}
        </span>
        {/* KACHEL 9's warning pill — the amber mark while words exist only
            in the browser (the debounce, the wire, or a refused write). */}
        {unsavedStatus(status) && (
          // The amber identity rides the ink, dot and border; the fill is the
          // shell's warm surface, not a warning tint — warning ink on a tint
          // clears no AA bar at this size (the axe gate measures the live DOM).
          <span className="ml-1 inline-flex shrink-0 items-center gap-1.5 rounded-full border border-warning/40 bg-surface-container-low px-2 py-0.5 text-eyebrow font-semibold text-warning">
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-warning" />
            {t("writing.workspace.ribbon.unsaved")}
          </span>
        )}
      </div>
      <div className="hidden md:flex">
        <ChapterTargetPill chapter={entry.chapter} onEditTarget={onEditTarget} />
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {/* Fokus: LIVE (Task 18, D19) — the door opens the zen room; F9 is
            the keyboard's own way in (the page owns the toggle). The exit
            returns the focus here (the dialogs' focus-return discipline).
            While the swap window stands (the page's flush → invalidate →
            refetch → swap), the door wears the family's busy face — the
            spinner, the busy label, disabled — and the prose is locked. */}
        <button
          type="button"
          id="workspace-focus-door"
          ref={focusDoorRef}
          onClick={onEnterZen}
          disabled={zenBusy || restoreBusy}
          className={`flex items-center gap-1 rounded-[var(--radius-sm)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
        >
          {zenBusy ? <Spinner tone="muted" /> : <Icon name="focus" size={12} />}
          {/* The icon-only phone face keeps the door's name (WCAG 2.5.3: the
              icon has no text, the accessible label is the word); from sm up
              the same span is the visible label. */}
          <span className="sr-only sm:not-sr-only">
            {t(zenBusy ? "writing.workspace.ribbon.focusBusy" : "writing.workspace.ribbon.focus")}
          </span>
        </button>
        {/* The two drafted-but-unbuilt doors fold away below md: they are
            disabled at every width, and a phone cannot spend their columns
            on the prose's width (#1011). */}
        <div className="hidden items-center gap-1.5 md:flex">
          {/* Verlauf: LIVE on the page's versions doors (2.4) — the same
              panel the scene-header door toggles. Without those doors
              it keeps the INTERIM #875 disabled face and honest note. */}
          {onToggleVersions !== undefined ? (
            <button
              type="button"
              data-testid="version-history-ribbon-door"
              aria-expanded={versionsOpen ?? false}
              onClick={onToggleVersions}
              className={`flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS}`}
            >
              <Icon name="clock" size={12} />
              <span>{t("writing.workspace.ribbon.history")}</span>
            </button>
          ) : (
            <button
              type="button"
              disabled
              title={t("writing.workspace.ribbon.historyNote")}
              className={DISABLED_DOOR}
            >
              <Icon name="clock" size={12} />
              <span>{t("writing.workspace.ribbon.history")}</span>
            </button>
          )}
          {/* Export: INTERIM #876 — the production wave's export studio;
              the novel-level ZIP stays the shelf quick menu's action. */}
          <button
            type="button"
            disabled
            title={t("writing.workspace.ribbon.exportNote")}
            className={DISABLED_DOOR}
          >
            <Icon name="export" size={12} />
            <span>{t("writing.workspace.ribbon.export")}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

/** The card foot's autosave face — one status, the draft's voices.
 *  At rest the green „Automatisch gesichert"; engaged the amber „Sicherung
 *  läuft …"; refused KACHEL 9's red line with the retry that re-sends the
 *  body still held in the editor. A refused write that lost the prose to
 *  another tab says so and offers only the named overwrite (#896). The dot
 *  wears the state's tone. */
function SaveFoot({
  status,
  conflict,
  onRetry,
  onOverwrite,
}: {
  status: SaveStatus;
  conflict: boolean;
  onRetry: () => void;
  onOverwrite: () => void;
}) {
  const t = useTranslation();
  if (status === "failed" && conflict) {
    // The stale scene body (#896): another tab saved the prose first. The
    // draft stays here, the generic failure sentence would hide the cause,
    // and the one honest door is the named overwrite — never a silent win.
    return (
      <div
        data-testid="save-conflict"
        className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-right text-danger"
      >
        <span className="text-eyebrow font-medium">{t("writing.workspace.foot.conflict")}</span>
        <button
          type="button"
          onClick={onOverwrite}
          className={`flex items-center gap-1 text-eyebrow font-semibold underline underline-offset-2 hover:opacity-80 ${FOCUS}`}
        >
          <span>{t("writing.workspace.foot.overwrite")}</span>
        </button>
      </div>
    );
  }
  if (status === "failed") {
    return (
      <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-right text-danger">
        <span className="text-eyebrow font-medium">{t("writing.workspace.foot.failed")}</span>
        <button
          type="button"
          onClick={onRetry}
          className={`flex items-center gap-1 text-eyebrow font-semibold underline underline-offset-2 hover:opacity-80 ${FOCUS}`}
        >
          <span>{t("writing.workspace.foot.retry")}</span>
          <Icon name="refresh" size={12} />
        </button>
      </div>
    );
  }
  // The engaged label keeps the foot's muted ink — warning ink on the paper
  // clears no AA bar at this size; the amber pulsing dot carries the state.
  return (
    <span className="text-eyebrow">
      {t(status === "saving" ? "writing.workspace.foot.saving" : "writing.workspace.foot.saved")}
    </span>
  );
}

/** The editor with its comment anchors (2.4 Task 4): the comments
 *  query lives here so the paper mounts it only when the comments
 *  doors stand -- a paper without them (the read-only faces) needs no
 *  query client and draws no anchors. Checked offsets only; the
 *  decorations plugin filters verdicts itself. */
function AnchoredSceneEditor({
  sceneId,
  ...props
}: ComponentProps<typeof SceneEditor> & { sceneId: string }) {
  const commentsQuery = useSceneCommentsQuery(sceneId);
  const commentAnchors = useMemo(
    () =>
      (commentsQuery.data ?? [])
        .filter((c) => c.checked_start_n !== null && c.checked_end_n !== null)
        .map((c) => ({
          id: c.id,
          anchorState: c.anchor_state,
          checkedStartN: c.checked_start_n,
          checkedEndN: c.checked_end_n,
        })),
    [commentsQuery.data],
  );
  return <SceneEditor {...props} commentAnchors={commentAnchors} />;
}

/** The paper card's scene face — the draft's anatomy, the row's own data,
 *  the live prose. Keyed per scene by the column: the word count resets with
 *  the document, the editor initializes once. */
type VersionHistoryDoors = {
  flush: () => Promise<FlushOutcome>;
  documentVersion: () => string | null;
  onRestored?: (scene: Scene) => Promise<void>;
  runSceneRestore: (sceneId: string, restore: () => Promise<void>) => Promise<void>;
  /** The scene's persisted restore failure (#1478) and its patch
   *  setter: the page owns the store, the doors read it and merge
   *  patches per slot; both slots null deletes the entry. Writes carry
   *  the flight's stamp from beginSceneWrite -- a superseded flight's
   *  late write is dropped. */
  restoreFailure: (sceneId: string) => RestoreFailure;
  beginSceneWrite: (sceneId: string) => number;
  setRestoreFailure: (sceneId: string, patch: Partial<RestoreFailure>, stamp: number) => void;
};

function ScenePaper({
  novel,
  entry,
  status,
  conflict,
  onRetry,
  onOverwrite,
  onBodyChange,
  continuation,
  overlayOpen,
  zenBusy,
  restoreBusy,
  onSplit,
  splitRequest,
  onReady,
  onSplitPanel,
  sink,
  onRewrite,
  versions,
  historyOpen,
  onToggleHistory,
  comments,
}: {
  novel: Novel;
  entry: SceneEntry;
  status: SaveStatus;
  conflict: boolean;
  onRetry: () => void;
  onOverwrite: () => void;
  onBodyChange: (body: string) => void;
  continuation: Continuation;
  overlayOpen: boolean;
  zenBusy: boolean;
  restoreBusy: boolean;
  onSplit?: (request: SceneSplitRequest) => Promise<MessageKey | null>;
  splitRequest?: { token: number; sceneId: string };
  onReady?: (editor: Editor | null) => void;
  onSplitPanel?: (open: boolean) => void;
  /** The desk's active-only sink (stage 2, spec 8.5): the page derives
   *  it — a proposal whose identity stopped matching the live document
   *  never reaches this editor. Absent, no preview stands. */
  sink?: SinkController;
  /** The autosave doors the version history flushes through (2.4): the
   *  page owns the autosave, the paper only hands its flush and stamp
   *  to the history face mounted in the scene header below. */
  versions?: VersionHistoryDoors;
  /** The history panel's open state, owned by EditorColumn so the
   *  ribbon door and the scene-header door toggle one panel. */
  historyOpen?: boolean;
  onToggleHistory?: () => void;
  /** The comment doors (2.4 Task 4): absent, the scene header carries
   *  no comments door and the editor draws no anchors -- the page
   *  passes its autosave flush so creation rides the flush gate. */
  comments?: { flush: () => Promise<FlushOutcome> };
  /** The rewrite door (contract 2.2): forwarded to the scene editor;
   *  absent, the selection bar offers no rewrite entry. */
  onRewrite?: (request: RewriteRequest) => Promise<RewriteOutcome>;
}) {
  const t = useTranslation();
  const code = sceneCodeNumbers(entry);
  const title = sceneTitle(entry.scene.title, t("writing.workspace.untitledScene"));
  const overline = [entry.scene.setting, entry.scene.story_time]
    .filter((part): part is string => part != null && part.trim() !== "")
    .join(" · ");
  const runningHead =
    novel.author != null && novel.author.trim() !== ""
      ? `${novel.title} — ${novel.author}`
      : novel.title;
  // The foot's live count: the shared whitespace rule on the document as it
  // stands — moves with the writing, agrees with the server after a save.
  const [words, setWords] = useState(() => countWords(entry.scene.body));
  // The comments face local state (2.4 Task 4): the live editor for
  // jump-to-passage, the panel toggle, and the bar captured passage.
  // The paper remounts per scene, so all three reset with the scene.
  const editorRef = useRef<Editor | null>(null);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [commentSelection, setCommentSelection] = useState<CommentSelectionText | null>(null);
  const jumpToPassage = useCallback((comment: SceneComment) => {
    const instance = editorRef.current;
    if (instance === null || comment.checked_start_n === null || comment.checked_end_n === null) {
      return;
    }
    const index = buildAnchorIndex(instance.getJSON());
    const range = normalSpanToEditorRange(index, comment.checked_start_n, comment.checked_end_n);
    if (range === null) return;
    instance.view.dispatch(
      instance.state.tr.setSelection(TextSelection.create(instance.state.doc, range.from, range.to)),
    );
    instance.commands.focus();
  }, []);
  const sceneEditorProps = {
    body: entry.scene.body,
    label: t("writing.workspace.editor.proseLabel"),
    continuation,
    overlayOpen,
    language: novel.language ?? null,
    editable: !zenBusy && !restoreBusy,
    ...(onSplit !== undefined ? { onSplit } : {}),
    ...(splitRequest !== undefined ? { splitRequest } : {}),
    onReady: (instance: Editor | null) => {
      editorRef.current = instance;
      onReady?.(instance);
    },
    ...(comments !== undefined
      ? {
          onCommentSelection: (sel: CommentSelectionText) => {
            setCommentSelection(sel);
            setCommentsOpen(true);
          },
        }
      : {}),
    ...(onSplitPanel !== undefined ? { onSplitPanel } : {}),
    ...(sink !== undefined ? { sink } : {}),
    ...(onRewrite !== undefined ? { onRewrite } : {}),
    onChange: (body: string) => {
      setWords(countWords(body));
      onBodyChange(body);
    },
  };
  const editorElement =
    comments !== undefined ? (
      <AnchoredSceneEditor {...sceneEditorProps} sceneId={entry.scene.id} />
    ) : (
      <SceneEditor {...sceneEditorProps} />
    );
  const failed = status === "failed";
  const dotTone = failed ? "bg-danger" : status === "saving" ? "bg-warning" : "bg-success";
  return (
    <article className="relative flex min-h-[max(780px,100%)] w-full max-w-[48rem] self-start flex-col justify-between rounded-[var(--radius-surface)] border border-border bg-panel p-4 shadow-card sm:p-8 md:p-16">
      <div>
        {/* Running head — book — author (D22), italic, centered, no folio. */}
        <div
          data-testid="workspace-running-head"
          className={`${SERIF} mb-10 select-none border-b border-rule pb-4 text-center text-meta italic tracking-wide text-muted`}
        >
          {runningHead}
        </div>
        <div className="mb-8 space-y-2 text-center">
          {/* The written-out ordinals (the number-words util, bound 20,
              digit fallback) — the draft's tracked terracotta eyebrow. */}
          <div className="text-eyebrow font-bold uppercase tracking-[0.22em] text-primary">
            {t("writing.workspace.header.eyebrow", {
              chapter: capitalizedWord(code.chapter),
              scene: capitalizedWord(code.scene),
            })}
          </div>
          <h1 className={`${SERIF} text-3xl font-normal tracking-tight text-foreground md:text-4xl`}>
            {title}
          </h1>
          {overline !== "" && (
            <div data-testid="workspace-overline" className="text-meta text-muted">
              {overline}
            </div>
          )}
          <div aria-hidden="true" className="flex items-center justify-center pt-2">
            <span className="h-px w-12 bg-primary/40" />
          </div>
        </div>
        {(versions !== undefined || comments !== undefined) && (
          <div className="mb-4 flex justify-end gap-2">
            {versions !== undefined && (
              <button
                type="button"
                data-testid="version-history-door"
                aria-expanded={historyOpen ?? false}
                onClick={onToggleHistory}
                className={`flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS}`}
              >
                <Icon name="clock" size={12} />
                <span>{t("writing.versions.door")}</span>
              </button>
            )}
            {comments !== undefined && (
              <button
                type="button"
                data-testid="comment-panel-door"
                aria-expanded={commentsOpen}
                onClick={() => setCommentsOpen((open) => !open)}
                className={`flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS}`}
              >
                <Icon name="chat" size={12} />
                <span>{t("writing.comments.door")}</span>
              </button>
            )}
          </div>
        )}
        {versions !== undefined && historyOpen === true && (
          <VersionHistory
            sceneId={entry.scene.id}
            chapterId={entry.chapter.id}
            novelId={novel.id}
            dirty={unsavedStatus(status)}
            flush={versions.flush}
            documentVersion={versions.documentVersion}
            {...(versions.onRestored !== undefined ? { onRestored: versions.onRestored } : {})}
            restoreBusy={restoreBusy}
            runRestore={(restore) => versions.runSceneRestore(entry.scene.id, restore)}
            failure={versions.restoreFailure(entry.scene.id)}
            beginWrite={() => versions.beginSceneWrite(entry.scene.id)}
            onFailure={(patch, stamp) => versions.setRestoreFailure(entry.scene.id, patch, stamp)}
          />
        )}
        {comments !== undefined && commentsOpen && (
          <CommentPanel
            sceneId={entry.scene.id}
            flush={comments.flush}
            selection={commentSelection}
            onSelectionConsumed={() => setCommentSelection(null)}
            onJumpToPassage={jumpToPassage}
          />
        )}
        {/* The prose — the active scene's body, editable through TipTap.
            The drop cap and editorial face ride globals.css, inherited from
            the read-only port unchanged. */}
        <div data-testid="workspace-prose">{editorElement}</div>
      </div>
      {/* The card foot — the scene's own live count and the autosave face
          (one status owner with the topbar and the rail). KACHEL 9's failure
          tints the whole foot; the dot pulses while engaged or refused. */}
      <footer
        className={`mt-14 flex select-none flex-wrap items-center justify-between gap-2 border-t pt-4 text-meta ${
          failed ? "border-danger/30 bg-danger/10 text-danger" : "border-rule text-muted"
        }`}
      >
        <div className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${dotTone} ${status === "saving" || failed ? "animate-pulse" : ""}`}
          />
          <span>{t("writing.workspace.foot.words", { count: words })}</span>
        </div>
        <SaveFoot
          status={status}
          conflict={conflict}
          onRetry={onRetry}
          onOverwrite={onOverwrite}
        />
      </footer>
    </article>
  );
}

export function EditorColumn({
  novel,
  entry,
  emptyChapter,
  documentEpoch = 0,
  status,
  conflict = false,
  onRetry,
  onOverwrite,
  onBodyChange,
  onCreateScene,
  onEnterZen,
  onEditTarget,
  continuation,
  overlayOpen = false,
  zenBusy,
  restoreBusy = false,
  inert = false,
  onSplit,
  splitRequest,
  onReady,
  onSplitPanel,
  sink,
  onRewrite,
  versions,
  comments,
}: {
  novel: Novel;
  /** The active scene — null on the empty faces. */
  entry: SceneEntry | null;
  /** The page's document-reset epoch: a restored undo of the ACTIVE scene
   *  bumps it, so the paper (and its live editor) remounts on the restored
   *  body even though the scene id did not change. */
  documentEpoch?: number;
  /** Chapters stand but the active one holds no scene (D16's real state). */
  emptyChapter: boolean;
  /** The one save-status owner's state (the page's autosave). */
  status: SaveStatus;
  /** The last write lost the prose to another tab (the autosave's conflict). */
  conflict?: boolean;
  /** Re-send the refused body (KACHEL 9's Wiederholen). */
  onRetry: () => void;
  /** Land the held body over the other tab's copy — the conflict face's one door. */
  onOverwrite?: () => void;
  /** Every prose edit, handed to the page's autosave debounce. */
  onBodyChange: (body: string) => void;
  /** Kachel 4's first-scene door — the page creates under the empty
   *  chapter and selects the new scene (D16's canonical flow). */
  onCreateScene: () => void;
  /** The ribbon's Fokus door (Task 18) — the page opens the zen room. */
  onEnterZen: () => void;
  /** The chapter-target pill's setter (Task 19, D20) — the page opens
   *  the goal dialog on the active chapter's target. */
  onEditTarget: () => void;
  /** The continuation's state (the page's hook) — the ghost layer and the
   *  prompt bar ride it; the empty faces carry neither. */
  continuation: Continuation;
  /** A foreground dialog/drawer owns the keyboard (the page's overlay
   *  state): the ghost stands down on Esc so the overlay answers first. */
  overlayOpen?: boolean;
  /** The zen swap window stands (the page's flush → invalidate → refetch
   *  → swap): the Fokus door wears the family's busy face and the prose is
   *  locked — keystrokes in the window would die with the unmount. */
  zenBusy: boolean;
  /** The active scene has a workspace-owned restore in flight. */
  restoreBusy?: boolean;
  /** A phone drawer stands over the editor (#1011): the covered column is
   *  inert, so the keyboard and assistive tech stay in the open panel. */
  inert?: boolean;
  /** The page's confirmed split (the scene-prose/2 change): the request the
   *  editor computes at the caret and the page's one POST. */
  onSplit?: (request: SceneSplitRequest) => Promise<MessageKey | null>;
  /** A menu-originated split for this scene — the page's request token. */
  splitRequest?: { token: number; sceneId: string };
  /** The live editor instance up to the page (stage 2, spec 8.2.1): the
   *  sink controller subscribes to it; null on unmount clears it. */
  onReady?: (editor: Editor | null) => void;
  /** The split panel's open report up to the page (stage 2, spec 8.7). */
  onSplitPanel?: (open: boolean) => void;
  /** The desk's active-only sink controller (stage 2, spec 8.5) —
   *  forwarded to the scene paper; zen receives none. */
  sink?: SinkController;
  /** The version-history doors (2.4): absent, the scene header carries
   *  no history door -- the page passes its autosave flush, stamp and
   *  restore landing so the face rides the split's own flush guard. */
  versions?: VersionHistoryDoors;
  /** The comment doors (2.4 Task 4): absent, the scene header carries
   *  no comments door -- the page passes its autosave flush so the
   *  panel's create rides the split's own flush guard. */
  comments?: { flush: () => Promise<FlushOutcome> };
  /** The rewrite door (contract 2.2): the page's flush-first create,
   *  forwarded to the scene paper; zen receives none. */
  onRewrite?: (request: RewriteRequest) => Promise<RewriteOutcome>;
}) {
  const t = useTranslation();
  // An absent door stays inert rather than falling back to a retry that
  // would re-send the same stale stamp. The page always passes the real one.
  const overwrite = onOverwrite ?? (() => undefined);
  // The history panel's one toggle, shared by the ribbon door and the
  // scene-header door. It closes on a scene switch or document reset
  // (a restore's epoch bump), so a fresh scene never inherits it open.
  const historyKey = `${entry?.scene.id ?? "none"}:${documentEpoch}`;
  const [historyState, setHistoryState] = useState({ key: historyKey, open: false });
  if (historyState.key !== historyKey) {
    setHistoryState({ key: historyKey, open: false });
  }
  const historyOpen = historyState.key === historyKey && historyState.open;
  const toggleHistory = useCallback(() => {
    setHistoryState((state) => ({ key: historyKey, open: !state.open }));
  }, [historyKey]);
  return (
    <section
      aria-label={t("writing.workspace.editor.label")}
      inert={inert || undefined}
      className="relative flex h-full min-w-0 flex-1 flex-col overflow-hidden bg-surface-container-low"
    >
      {entry !== null && (
        <Ribbon novel={novel} entry={entry} status={status} onEnterZen={onEnterZen} onEditTarget={onEditTarget} zenBusy={zenBusy} restoreBusy={restoreBusy} {...(versions !== undefined ? { versionsOpen: historyOpen, onToggleVersions: toggleHistory } : {})} />
      )}
      {/* The scrolling stage — tabIndex gives the scroll region keyboard
          access (axe scrollable-region-focusable); the prose itself is a
          focusable textbox now, the shell main's own pattern. The bottom
          padding clears the floating prompt bar when a scene stands, so
          the card foot stays reachable behind it. */}
      <div
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the tab stop is the keyboard's way into scrolling this region (axe scrollable-region-focusable); no interactive role fits a scroll area.
        tabIndex={0}
        className={`flex flex-1 justify-center overflow-y-auto px-3 pt-4 sm:px-6 sm:pt-7 ${entry !== null ? "pb-36" : "pb-16"}`}
      >
        {entry !== null ? (
          <ScenePaper
            key={`${entry.scene.id}:${documentEpoch}`}
            novel={novel}
            entry={entry}
            status={status}
            conflict={conflict}
            onRetry={onRetry}
            onOverwrite={overwrite}
            onBodyChange={onBodyChange}
            continuation={continuation}
            overlayOpen={overlayOpen}
            zenBusy={zenBusy}
            restoreBusy={restoreBusy}
            {...(onSplit !== undefined ? { onSplit } : {})}
            {...(splitRequest !== undefined ? { splitRequest } : {})}
            {...(onReady !== undefined ? { onReady } : {})}
            {...(onSplitPanel !== undefined ? { onSplitPanel } : {})}
            {...(sink !== undefined ? { sink } : {})}
            {...(onRewrite !== undefined ? { onRewrite } : {})}
            {...(versions !== undefined ? { versions } : {})}
            {...(comments !== undefined ? { comments } : {})}
            historyOpen={historyOpen}
            onToggleHistory={toggleHistory}
          />
        ) : emptyChapter ? (
          /* Kachel 4 — the empty chapter: the scene explained, the
             first-scene door live (D16's canonical new-chapter flow). */
          <div className="flex w-full max-w-[48rem] flex-col items-center justify-center rounded-[var(--radius-surface)] border border-border bg-panel p-8 text-center shadow-card">
            <span className="mb-1 text-primary/70">
              <Icon name="write" size={28} />
            </span>
            <h1 className={`${SERIF} text-emph font-semibold text-foreground`}>
              {t("writing.workspace.emptyChapter.title")}
            </h1>
            <p className="mt-1 max-w-xs text-meta leading-snug text-muted">
              {t("writing.workspace.emptyChapter.body")}
            </p>
            <button
              type="button"
              onClick={onCreateScene}
              className={`mt-3 flex items-center gap-1 rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-opacity hover:opacity-95 ${FOCUS}`}
            >
              <Icon name="plus" size={13} />
              <span>{t("writing.workspace.emptyChapter.action")}</span>
            </button>
          </div>
        ) : (
          /* Kachel 3 — the empty book: the open-book mark, the contemplative
             invitation. The explorer's invitation card carries the create
             door (live — the first chapter opens on Kachel 4). */
          <div className="flex w-full max-w-[48rem] flex-col items-center justify-center rounded-[var(--radius-surface)] border border-border bg-panel p-8 text-center shadow-card">
            <div className="mb-2 flex h-12 w-12 items-center justify-center rounded-full border border-border bg-surface-container-low text-primary">
              <Icon name="autoStories" size={24} />
            </div>
            <h1 className={`${SERIF} text-emph font-semibold text-foreground`}>
              {t("writing.workspace.emptyBook.editorTitle")}
            </h1>
            <p className="mt-1 max-w-[220px] text-meta leading-relaxed text-muted">
              {t("writing.workspace.emptyBook.editorBody")}
            </p>
          </div>
        )}
      </div>
      {/* The floating prompt bar (Task 16) — the draft's pill over the
          stage's foot, real prompts on the continue endpoint (D5). Only
          the scene face carries it: no scene, nothing to continue. */}
      {entry !== null && <PromptBar continuation={continuation} />}
    </section>
  );
}
