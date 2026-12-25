/**
 * The read-only workspace (W4 Task 11) — the scene-centric writing surface
 * at `/novels/$novelId`, ported 1:1 from the round's harmonized authority
 * (`workspace-scene-centric`, light face wins; the dark rides the tokens'
 * light-dark pairs) onto the shell's tokens, inside the app-wide chrome.
 *
 * Three columns, one page: the explorer (identity, daily ring, tension
 * card, scene tree, shelf mini-card), the editor (ribbon + paper stage,
 * read-only until Task 12's TipTap), the inspector dock (round geometry
 * with the gap doc's neutrals, the cover miniature real).
 *
 * The page's one selection rule: the active scene defaults to the
 * LAST-EDITED one (updated_at — the hero door's own rule, gap row 3);
 * clicking a scene or a chapter selects it locally. The editor is LIVE
 * (Task 12): the active scene's body is edited through TipTap, debounced
 * into the scene's PUT by `useAutosave`, whose status feeds the one shell
 * store the chrome's three sync faces read.
 *
 * The continuation is LIVE (Task 16): the prompt bar's ask streams into
 * the ghost preview at the active scene's tail (the page's
 * `useContinuation`); Tab accepts into the autosave chain — the one write
 * path — and typing dismisses. Esc dismisses the ghost while the prose has
 * the floor; a foreground guard, dialog or row menu owns the first Esc
 * instead (#1012), and the ghost waits for the next one. The shell's own
 * menus and dialogs (topbar user menu, rail switcher, release notes) stand
 * outside this tree, so they join the same flag through the shell overlay
 * registry (#1135). A scene switch
 * retires the ghost: it belongs to the tail it was asked for. Every ask
 * FLUSHES the autosave first (the leave guard's flush-first rule): the
 * server continues the saved body, and a failed save keeps the ask home —
 * the writer saves first.
 *
 * The zen room is LIVE (Task 18, D19): F9 toggles it, Esc exits — the
 * guard and the dialogs own the foreground Esc, the ghost yields to them,
 * the room exits last. Entry and exit both FLUSH the autosave and let the scene
 * cache catch up before the surface swaps (each face's editor initializes
 * from the cache on mount — a stale remount would drop unsaved words); a
 * failed exit flush raises the same guard: stay in zen, or discard and
 * go. The swap window is LOCKED (the Codacy fix): the transition flag
 * spans flush → invalidate → await-refetch → swap on both directions, the
 * active editor is non-editable while it stands (keystrokes in the window
 * would die with the unmount), the face's zen trigger wears the family's
 * busy face, and a failed flush lifts the flag — editing stays on. The
 * room mounts OVER the columns — one live editor at a time, the page's
 * one autosave and one continuation serve both faces.
 *
 * The tree's CRUD is LIVE (Task 13): the page owns the writes the explorer
 * asks for — create (chapter zero scenes, D16's empty-chapter face the
 * canonical new chapter; scene under the active chapter), the rename and
 * metadata dialogs, the delete confirms (scene always allowed, chapter
 * cascades), and the reorder (the optimistic whole-set order, the 409's
 * stored-ids revert, the refusal's restore, the honest notice + retry).
 * A create or a delete that moves the selection flushes or discards the
 * autosave draft first — a dead scene's words never reach the wire. The
 * settings doors are LIVE (Task 19): the identity card opens the book
 * settings, the ring and the chapter-target pill open the inline goal
 * setters (D20) — the dialogs ride over both faces, their Esc before the
 * room's.
 *
 * The confirmed split (the scene-prose/2 change): the scene row's menu asks
 * for the command on the active editor — an inactive row is selected first,
 * then the request token opens the panel. Confirm FLUSHES the pending draft
 * first (the leave guard's own rule), then makes one atomic split request
 * with the flushed document's stamp, writes both returned scenes into the
 * chapter's cache, selects and focuses the new scene, and offers one undo
 * until the next prose edit. A failed flush keeps the panel open with its
 * error and cuts nothing; a refusal after the flush leaves every word in the
 * editor. An undo that restores the already-active scene bumps the scene
 * epoch, so both the live editor and the autosave stamp reset to the
 * restored body.
 *
 * The leave guard (WP0b's rule, the states sheet's Kachel 10): a leave —
 * a scene/chapter switch, any route navigation (the router blocker, which
 * also carries the browser's unload prompt) — first FLUSHES a healthy
 * pending body; only a write that actually failed raises the dialog.
 * „Bleiben" stays, „Verwerfen und verlassen" drops the draft and goes. A
 * refused body stays in memory until a retry lands it, so the error card's
 * reassurance („Deine Änderungen bleiben im Editor …") is true.
 *
 * The reads: the novel row (a 404 degrades to the shelf with the
 * deleted-elsewhere note — the query seam's documented contract), the
 * chapters in position order, one scene list per chapter, the activity
 * aggregate (the ring) and planning's storyboard (the tension label,
 * read-only HTTP composition — no capability import). Loading stands in
 * the states sheet's skeleton, error in its honest retry card (#887's
 * fictional offline claim never ships).
 */
import type { Editor } from "@tiptap/core";
import { getRouteApi, useBlocker, useChildMatches, useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";

import type { Chapter, Scene } from "@shell/lib/api/client";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { docks } from "@shell/lib/generated/docks";
import { usePageTitle } from "@shell/lib/pageTitle";
import { isMac } from "@shell/lib/platform";
import { useShellOverlaysOpen } from "@shell/lib/shellOverlays";
import { Icon } from "@shell/ui/icons";
import { useModalKeys } from "@shell/ui/modalKeys";
import {
  activeChapterFallback,
  queryClient,
  useChaptersQuery,
  useNovelQuery,
  useSettingsQuery,
} from "@shell/lib/query";
import {
  noteNovelDeletedElsewhere,
  useActivityQuery,
  useCreateProposal,
} from "./writingQuery";
import {
  proposalErrorKey,
  toneInstruction,
  type ProposalFlushGate,
  type RewriteOutcome,
  type RewriteRequest,
} from "./proposals";

import { BookSettings } from "./BookSettings";
import { EditorColumn } from "./EditorColumn";
import { ExplorerColumn } from "./ExplorerColumn";
import { GoalSetterDialog } from "./GoalSetter";
import { ChatHost } from "./chat/ChatDock";
import { InspectorDock } from "./InspectorDock";
import { DeleteTreeDialog, TreeEditDialog } from "./TreeDialogs";
import type { SceneSplitRequest } from "./SceneSplit";
import type { RestoreFailure } from "./VersionHistory";
import { CleanupNotice } from "./CleanupNotice";
import { DisplacedScenesDialog } from "./DisplacedScenesDialog";
import { useReader, useCleanup } from "./recoveryPrepare";
import { useAutosave } from "./useAutosave";
import {
  clearDeskFocus,
  clearEditorFocus,
  lastEditedEntry,
  orderedSceneEntries,
  requestDeskFocus,
  requestEditorFocus,
  rowsInOrder,
  scenesByChapterFrom,
  splitScenesInCache,
  undoSplitScenesInCache,
  useChapterScenes,
  useContinuation,
  useCreateChapter,
  useCreateScene,
  useDisplacedScenesQuery,
  useProseSink,
  useReorderChapters,
  useReorderScenes,
  useSplitScene,
  useStoryboardQuery,
  useUndoSplit,
  invalidateSceneReads,
  invalidateSceneVersionReads,
  sceneTitle,
  type SceneEntry,
  type SinkController,
  type TreeNotice,
} from "./workspace";
import { LeaveGuardDialog, WorkspaceError, WorkspaceLoading } from "./WorkspaceStates";
import { ZenMode } from "./ZenMode";
import { FOCUS } from "@shell/ui/card";

const routeApi = getRouteApi("/novels/$novelId");

/** Tailwind's `lg` (64rem), named once for the one script that must agree
 *  with the stylesheet: the drawer closes when the desk columns return. */
const DESK_QUERY = "(min-width: 64rem)";

/** The page's local selection — a scene, a chapter (its first scene or the
 *  empty-chapter face), or null (the last-edited default). */
type Selection = { kind: "scene" | "chapter"; id: string } | null;

/** The tree's dialogs — the row menu's hand-off, the opener id the menu
 *  trigger's (the dialog's focus return). */
type CrudDialog =
  | { kind: "editChapter"; chapter: Chapter; openerId: string }
  | { kind: "editScene"; entry: SceneEntry; openerId: string }
  | { kind: "deleteChapter"; chapter: Chapter; openerId: string }
  | { kind: "deleteScene"; entry: SceneEntry; openerId: string }
  | null;

/** One split's offer: the rows it touched and the stamps its undo must
 *  still find, so a second edit elsewhere cannot undo the wrong shape. */
type SplitUndoOffer = {
  sceneId: string;
  createdId: string;
  chapterId: string;
  originalBody: string;
  sceneVersion: string;
  createdVersion: string;
};

/** Every zen exit's focus return — the ribbon door that opened the room
 *  (the dialogs' own focus-return discipline). ONE home: the healthy exit
 *  and the guard's discard branch both leave through here, so no exit
 *  strands the focus on the body. The columns remount in the commit the room
 *  leaves, but that commit is async — a rAF poll races it (the door is still
 *  null when the frame fires; Task 21's E2E caught the race the unit act()
 *  flush hid, and a retried poll spins the event loop under load). So the
 *  return is deterministic: if the door is already mounted, focus it now;
 *  otherwise leave the flag for the door's own ref callback, which takes it
 *  exactly at remount (EditorColumn's `focusDoorRef`). No timer, no race. */
function returnFocusToDesk(): void {
  const door = document.getElementById("workspace-focus-door");
  if (door !== null) {
    door.focus();
    return;
  }
  requestDeskFocus();
}

export function WorkspacePage() {
  const t = useTranslation();
  const { novelId } = routeApi.useParams();
  const navigate = useNavigate();

  const novel = useNovelQuery(novelId);
  const chapters = useChaptersQuery(novelId);
  const chapterList: readonly Chapter[] = chapters.data ?? [];
  const sceneResults = useChapterScenes(chapterList);
  const activity = useActivityQuery();
  const displacedScenes = useDisplacedScenesQuery(novelId);
  const storyboard = useStoryboardQuery(novelId);
  // The atelier's row — the daily setter opens on the STORED goal (the
  // save's own source), never on the aggregate's pending face.
  const settings = useSettingsQuery();

  usePageTitle(novel.data?.title ?? t("writing.workspace.pageTitle"));

  const [selection, setSelection] = useState<Selection>(null);
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  // A scene/chapter switch whose flush failed waits here for the guard's
  // answer — the target the user asked for, held until they stay or discard.
  const [pendingSelect, setPendingSelect] = useState<Selection>(null);
  // Task 13: the tree's dialog and the honest notice under the tree.
  const [dialog, setDialog] = useState<CrudDialog>(null);
  const [notice, setNotice] = useState<TreeNotice | null>(null);
  // Task 18: the zen room (D19 — F9 toggles, Esc exits). A failed exit
  // flush waits here for the guard's answer, the pendingSelect discipline.
  const [zen, setZen] = useState(false);
  const [pendingZenExit, setPendingZenExit] = useState(false);
  // The swap window (the Codacy fix): entry and exit span flush →
  // invalidate → await-refetch → swap. While it stands, the ACTIVE editor
  // is non-editable and the face's zen trigger wears the family's busy
  // face — keystrokes in the window would die with the unmount (the
  // refetched body predates them). A failed flush lifts it: editing stays on.
  const [zenTransition, setZenTransition] = useState(false);
  // Task 19: the book-settings dialog (the identity card's door) and the
  // inline goal setters (D20 — the ring's daily, the pill's chapter).
  const [settingsOpen, setSettingsOpen] = useState(false);
  // The replaced-scenes dialog: only the entry's own button opens it, and
  // its restore selects the new scene through the page's flush-first rule.
  const [displacedOpen, setDisplacedOpen] = useState(false);
  const [goalDialog, setGoalDialog] = useState<{ kind: "daily" } | { kind: "chapter"; chapter: Chapter } | null>(null);
  // The tree row menus are portaled dialogs too (#1012): the page keeps
  // their open set, so a standing menu stands the ghost's Esc down like
  // every other overlay. The ids are the tree's own (`chapter:<id>` /
  // `scene:<id>`), so a tree swap's unmount report cannot free another.
  const [openRowMenus, setOpenRowMenus] = useState<ReadonlySet<string>>(() => new Set());
  // The confirmed split (the scene-prose/2 change): the menu's one-shot
  // request token (the editor consumes it), the undo offer, and the honest
  // alert after a refused undo. The offer stands until the next edit or its
  // own dismissal — one split, one undo.
  const [splitRequest, setSplitRequest] = useState<{ token: number; sceneId: string } | null>(null);
  const splitTokenRef = useRef(0);
  const [splitUndo, setSplitUndo] = useState<SplitUndoOffer | null>(null);
  const [splitUndoError, setSplitUndoError] = useState(false);
  // The document-reset epoch: bumped when an undo restores the ACTIVE scene,
  // so the live editor remounts on the restored body and the autosave
  // re-captures the restored stamp. A selection that already names the
  // restored scene does not change the id, so the id alone cannot carry it.
  const [sceneEpoch, setSceneEpoch] = useState(0);
  // The ref guards entry synchronously; the state projects the same locks
  // into the desk even when the originating paper and history unmount.
  const sceneRestores = useRef(new Set<string>());
  const [restoringScenes, setRestoringScenes] = useState<ReadonlySet<string>>(() => new Set());
  const runSceneRestore = useCallback(async (sceneId: string, restore: () => Promise<void>) => {
    const locks = sceneRestores.current;
    if (locks.has(sceneId)) return;
    locks.add(sceneId);
    setRestoringScenes(new Set(locks));
    try {
      await restore();
    } finally {
      locks.delete(sceneId);
      setRestoringScenes(new Set(locks));
    }
  }, []);
  // #1478 — a failed restore's notice is kept with its scene, not with the
  // history face: the ref holds one two-slot entry per scene (the notice,
  // the 409's conflict), the state projects it, so the failure survives
  // the panel's unmounts (a scene switch, a closed door) and dies with
  // the page. Writes merge per slot; both slots null deletes the entry.
  // Each write also carries its flight's stamp: beginSceneWrite hands out
  // the scene's next one, and a write whose stamp no longer matches is
  // dropped -- a superseded flight (a slow snapshot answering after the
  // restore it raced) never overwrites the newest flight's outcome.
  const restoreFailures = useRef(new Map<string, RestoreFailure>());
  const sceneWriteStamps = useRef(new Map<string, number>());
  const [restoreFailureByScene, setRestoreFailureByScene] = useState<ReadonlyMap<string, RestoreFailure>>(
    () => new Map(),
  );
  const beginSceneWrite = useCallback((sceneId: string) => {
    const stamps = sceneWriteStamps.current;
    const next = (stamps.get(sceneId) ?? 0) + 1;
    stamps.set(sceneId, next);
    return next;
  }, []);
  const setRestoreFailure = useCallback(
    (sceneId: string, patch: Partial<RestoreFailure>, stamp: number) => {
      if (sceneWriteStamps.current.get(sceneId) !== stamp) return;
      const map = restoreFailures.current;
      const current = map.get(sceneId) ?? { notice: null, conflict: null };
      const next = { ...current, ...patch };
      if (next.notice === null && next.conflict === null) {
        map.delete(sceneId);
      } else {
        map.set(sceneId, next);
      }
      setRestoreFailureByScene(new Map(map));
    },
    [],
  );
  // Stage 2 (spec 8.2.1/8.7): the live desk editor instance as state —
  // the sink hook subscribes per instance, so a per-scene remount must
  // re-run it; the split panel's lock the editor reports up. A dying
  // editor's lock dies with it (the onReady null below clears both).
  const [editor, setEditor] = useState<Editor | null>(null);
  const [splitLocked, setSplitLocked] = useState(false);
  // A menu split whose flush failed: the target waits with pendingSelect,
  // and the token opens once the guard's discard has selected the scene.
  const [pendingSplitSceneId, setPendingSplitSceneId] = useState<string | null>(null);
  // #1011 — below lg the two side columns stand as drawers over the editor
  // instead of beside it (DESIGN.md's viewport law). One at a time; the
  // mobile bar above the row owns the doors, the scrim and Escape close.
  const [mobilePanel, setMobilePanel] = useState<"explorer" | "dock" | null>(null);
  const explorerPanelRef = useRef<HTMLDivElement | null>(null);
  const dockPanelRef = useRef<HTMLDivElement | null>(null);
  const panelTriggerRef = useRef<HTMLElement | null>(null);
  const closeMobilePanel = useCallback(() => {
    setMobilePanel(null);
    const trigger = panelTriggerRef.current;
    panelTriggerRef.current = null;
    trigger?.focus();
  }, []);
  function openMobilePanel(panel: "explorer" | "dock", trigger: HTMLElement) {
    if (mobilePanel === panel) {
      closeMobilePanel();
      return;
    }
    panelTriggerRef.current = trigger;
    setMobilePanel(panel);
  }
  // The drawer's modal keyboard contract is bound below, once the page knows
  // whether a foreground surface stands: a dialog or row menu opened FROM the
  // drawer owns the keyboard, and two traps would fight over Tab and Escape.
  useEffect(() => {
    if (mobilePanel === null) return;
    const panel = mobilePanel === "explorer" ? explorerPanelRef.current : dockPanelRef.current;
    // Focus the visible close, not the panel container: a container focus is
    // not the trap's `first`, so Shift+Tab would walk back out to the mobile
    // bar. From the close (the drawer's first control) both directions wrap
    // inside the drawer (review round 2, point 1).
    const close = panel?.querySelector<HTMLButtonElement>("[data-drawer-close]");
    (close ?? panel)?.focus();
  }, [mobilePanel]);
  // A window that grows past the desk breakpoint shows the columns again;
  // a drawer left open by the phone must not linger as a modal over them.
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const desk = window.matchMedia(DESK_QUERY);
    const close = () => {
      if (desk.matches) setMobilePanel(null);
    };
    desk.addEventListener("change", close);
    return () => desk.removeEventListener("change", close);
  }, []);
  const handleRowMenuOpenChange = useCallback((id: string, open: boolean) => {
    setOpenRowMenus((previous) => {
      if (open === previous.has(id)) return previous;
      const next = new Set(previous);
      if (open) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  // The dialog's deep link (W8 Task 9): the AI-Regeln surface's pointer
  // door lands at `#buch-einstellungen` — the mirror of the dialog's own
  // retired settings door, which walked to `/settings#profil-sektion` the
  // same way. The hash opens the dialog once the book's row stood; any
  // other hash (or none) opens nothing.
  useEffect(() => {
    if (!novel.isSuccess) return;
    if (window.location.hash !== "#buch-einstellungen") return;
    setSettingsOpen(true);
  }, [novel.isSuccess]);

  // A navigation between two books reuses this component — the selection
  // and the collapse state belong to the book that was opened, never the
  // next one.
  // biome-ignore lint/correctness/useExhaustiveDependencies: novelId is the deliberate re-run key, not a value the body reads — a book switch must reset the selection.
  useEffect(() => {
    setSelection(null);
    setCollapsed(new Set());
    setPendingSelect(null);
    setDialog(null);
    setNotice(null);
    setZen(false);
    setPendingZenExit(false);
    setZenTransition(false);
    setSettingsOpen(false);
    setDisplacedOpen(false);
    setGoalDialog(null);
    setMobilePanel(null);
    setSplitRequest(null);
    setSplitUndo(null);
    setSplitUndoError(false);
    setPendingSplitSceneId(null);
    setSceneEpoch(0);
    // sceneRestores / restoringScenes are deliberately NOT cleared here: an
    // in-flight restore's own finally releases its lock, and clearing the ref
    // would orphan that lock for the book it still belongs to.
    clearEditorFocus();
  }, [novelId]);

  // The 404 degrade — the book was deleted elsewhere: the shelf's note
  // seam records it, the navigation lands on the current truth. The render
  // below holds null while the effect runs, never a flash of error card.
  const novelStatus = (novel.error as { status?: number } | null)?.status;
  useEffect(() => {
    if (novel.isError && novelStatus === 404) {
      noteNovelDeletedElsewhere();
      void navigate({ to: "/", replace: true });
    }
  }, [novel.isError, novelStatus, navigate]);

  const entries = orderedSceneEntries(chapterList, scenesByChapterFrom(chapterList, sceneResults));
  const lastEdited = lastEditedEntry(entries);
  const scenesPending = sceneResults.some((result) => result.isPending);
  const scenesError = sceneResults.some((result) => result.isError);

  // The selection resolves against the entries: a scene stands for itself,
  // a chapter for its first scene in position order (or the empty-chapter
  // face), null for the last-edited default. With no scene at all, the
  // last-edited CHAPTER carries the empty-chapter face (D16).
  let activeEntry: SceneEntry | null = null;
  let activeChapter: Chapter | null = null;
  if (selection?.kind === "scene") {
    activeEntry = entries.find((entry) => entry.scene.id === selection.id) ?? lastEdited;
  } else if (selection?.kind === "chapter") {
    activeChapter = chapterList.find((chapter) => chapter.id === selection.id) ?? null;
    activeEntry = entries.find((entry) => entry.chapter.id === selection.id) ?? null;
  } else {
    activeEntry = lastEdited;
  }
  const restoreBusy = activeEntry !== null && restoringScenes.has(activeEntry.scene.id);
  if (activeEntry !== null) activeChapter = activeEntry.chapter;
  else if (activeChapter === null) {
    const fallbackId = activeChapterFallback([...chapterList]);
    activeChapter = chapterList.find((chapter) => chapter.id === fallbackId) ?? null;
  }

  // The autosave lives at the page, not the editor: its lifetime matches the
  // page, and the leave guards sit next to the paths that change the
  // selection. The active scene's id/chapter feed the write; null on the
  // empty faces asks nothing. The status mirrors into the one shell store
  // the chrome reads (the hook owns that seam).
  // The prose stamp rides the same read as the body: the hook captures it
  // when the document changes scene (#896) and advances it on each land.
  const autosave = useAutosave(
    activeEntry?.scene.id ?? null,
    activeEntry?.chapter.id ?? null,
    novelId,
    activeEntry?.scene.body_version ?? null,
    // The editor re-initializes on a scene change, the zen swap's fresh read
    // and an undo that restored the active scene; only then may a newer
    // stamp be adopted (#896). The undo's epoch is what lets the same scene
    // id re-initialize without a selection change.
    `${zen ? "zen" : "desk"}:${sceneEpoch}`,
    // The registration carries the writer's own names for the offline
    // reader's card; read at open time, never an effect dependency.
    { book: novel.data?.title, scene: activeEntry?.scene.title },
  );

  const ready = useReader(novel.isSuccess);
  const retryCleanup = useCleanup();

  // The continuation lives beside the autosave (Task 16): one ghost for the
  // active scene, retired on a switch. The ghost is never an unsaved edit —
  // it stands outside the document until Tab accepts, and the acceptance
  // rides the autosave chain like any typed edit (the one write path). The
  // ask is save-first: the hook flushes the autosave before every start and
  // retry (the leave guard's own rule) — the server continues the SAVED
  // body, and a failed save keeps the ask home.
  const continuation = useContinuation(activeEntry?.scene.id ?? null, autosave.flush);
  // The rewrite create (contract 2.2): the popover's Generate rides the
  // same flush-first gate at handleRewrite below; the mutation itself is
  // the plain POST — the page owns the stamp discipline.
  const createProposal = useCreateProposal();
  // The prose sink lives beside the continuation (stage 2, spec 8.2):
  // page-owned, the editor instance and split lock fed up from below.
  // The wrapper handed to the dock dismisses the continuation first
  // (spec 8.8, direction 1) — a sink door-click is the newest intent.
  const sink = useProseSink({
    sceneId: activeEntry?.scene.id ?? null,
    epoch: sceneEpoch,
    novelId,
    editor,
    splitLocked,
    zenBusy: zenTransition,
  });
  const chatSink: SinkController = {
    proposal: sink.proposal,
    canInsert: sink.canInsert,
    canReplace: sink.canReplace,
    propose: (kind, text) => {
      continuation.dismiss();
      sink.propose(kind, text);
    },
    dismiss: sink.dismiss,
  };
  // Active-only derivation (stage 2, spec 8.5): the desk editor receives
  // the standing proposal only while its identity matches the live
  // document — a fresh instance after any remount therefore receives a
  // matching proposal or none, never decorations at stale anchors in the
  // render before the hook's dismissal effect runs. The controller itself
  // is always defined at the desk (proposal null when unmatched) so the
  // editor's sink voice region stands mounted-empty from the first render
  // (spec 8.6) — a region that mounts with the proposal would never speak.
  const deskSink: SinkController = {
    ...chatSink,
    proposal:
      sink.proposal !== null &&
      sink.proposal.sceneId === (activeEntry?.scene.id ?? null) &&
      sink.proposal.epoch === String(sceneEpoch) &&
      sink.proposal.novelId === novelId &&
      // One provisional at a time (spec 8.8): the render that begins a
      // continuation stream never carries the sink beside the ghost — the
      // dismissal effect below clears the state in the same beat.
      continuation.phase !== "streaming"
        ? sink.proposal
        : null,
  };
  const sinkDismiss = sink.dismiss;
  const continuationPhase = continuation.phase;
  // One provisional at a time (spec 8.8): the sink dies when the
  // continuation ENTERS streaming — not at the ask, so a failed save-first
  // flush leaves the proposal standing untouched. (Accepting the sink
  // inside that window emits a body change, whose handleBodyChange
  // dismissal aborts the pending ask — the landed path, no seam needed.)
  useEffect(() => {
    if (continuationPhase === "streaming") sinkDismiss();
  }, [continuationPhase, sinkDismiss]);
  // Zen entry retires a standing proposal at the COMMIT that stands zen
  // (spec 8.5.4) — never at requestZenEntry, whose flush can fail and
  // leave the writer in the desk. During the zenBusy window the desk
  // editor is locked, so acceptance is refused while the proposal waits.
  useEffect(() => {
    if (zen) sinkDismiss();
  }, [zen, sinkDismiss]);
  // The blocker reads the live autosave through a ref, so its callbacks stay
  // stable (a fresh closure per render would re-register the history block).
  const autosaveRef = useRef(autosave);
  autosaveRef.current = autosave;

  // The proposals panel's flush-first gate (contract 2.2): settle the
  // autosave, then hand back the live document's stamp — null when the
  // save refused, so no proposal mutation is sent over an unsaved body.
  const proposalFlushGate = useCallback<ProposalFlushGate>(async () => {
    const outcome = await autosaveRef.current.flush();
    if (outcome !== "clean" && outcome !== "saved") return null;
    return autosaveRef.current.documentVersion();
  }, []);

  // A route leave (the rail's switcher, the topbar's Atelier link, the
  // shelf mini-card, the browser's back) flushes a healthy pending body
  // first; only a failed write blocks. The resolver then raises the guard.
  const shouldBlock = useCallback(async () => {
    const save = autosaveRef.current;
    if (!save.unsaved) return false;
    const outcome = await save.flush();
    return outcome === "failed";
  }, []);
  const enableBeforeUnload = useCallback(() => autosaveRef.current.unsaved, []);
  const blocker = useBlocker({ shouldBlockFn: shouldBlock, enableBeforeUnload, withResolver: true });

  // A scene/chapter switch is local state, not a route change — the same
  // flush-first rule guards it. A failed flush holds the target for the
  // dialog; a healthy one selects straight away.
  const requestSelect = useCallback(
    (next: Selection) => {
      setSplitRequest(null);
      setPendingSplitSceneId(null);
      void autosaveRef.current.flush().then((outcome) => {
        if (outcome === "failed") setPendingSelect(next);
        else setSelection(next);
      });
    },
    [],
  );

  // --- The zen room (Task 18, D19) -----------------------------------------
  // F9 toggles the room, Esc exits — both flush FIRST (the leave guard's
  // own rule): the room's editor and the workspace's editor each initialize
  // from the cache on mount, so the draft must land and the cache catch up
  // before the surface swaps — a remount on a stale body would drop the
  // unsaved words from the document. A failed entry flush keeps the room
  // closed (the autosave's failure face stands — the writer saves first);
  // a failed exit flush raises the guard: stay in zen, or discard and go.
  //
  // The swap window (the Codacy fix): between the flush resolving and the
  // swap committing, the OLD editor stays mounted — and editable, before
  // the fix. Keystrokes in that window died with the unmount (the refetched
  // body predates them). The transition flag spans flush → invalidate →
  // await-refetch → swap on BOTH directions: while it stands, the active
  // editor is non-editable (SceneEditor's editable seam) and the face's zen
  // trigger wears the family's busy face; a re-trigger is ignored. A failed
  // flush lifts the flag — editing stays on.
  const requestZenEntry = useCallback(() => {
    const target = activeEntryRef.current;
    if (target === null || zenTransitionRef.current || sceneRestores.current.has(target.scene.id)) {
      return;
    }
    setSplitRequest(null);
    setZenTransition(true);
    void autosaveRef.current.flush().then(async (outcome) => {
      if (outcome === "failed") {
        setZenTransition(false);
        return;
      }
      await queryClient.invalidateQueries({ queryKey: ["scenes", target.chapter.id] });
      // The writer can select a different scene while the transition waits.
      const current = activeEntryRef.current;
      if (current !== null && !sceneRestores.current.has(current.scene.id)) setZen(true);
      setZenTransition(false);
    });
  }, []);

  const requestZenExit = useCallback(() => {
    const target = activeEntryRef.current;
    if (zenTransitionRef.current) return;
    setSplitRequest(null);
    setZenTransition(true);
    void autosaveRef.current.flush().then(async (outcome) => {
      if (outcome === "failed") {
        setPendingZenExit(true);
        setZenTransition(false);
        return;
      }
      if (target !== null) {
        await queryClient.invalidateQueries({ queryKey: ["scenes", target.chapter.id] });
      }
      setZen(false);
      setZenTransition(false);
      returnFocusToDesk();
    });
  }, []);

  // The focus-return flag is module state (workspace.ts), so it must die with
  // the page that set it. Both exits today remount the door in the commit they
  // leave and it takes the flag there — but an exit that navigates instead
  // would leave it pending, and the NEXT mount's door would focus itself once,
  // unasked. The unmount cleanup owns the invariant: a fresh page starts with
  // no focus owed (Task 21's review pin).
  useEffect(() => clearDeskFocus, []);
  useEffect(() => clearEditorFocus, []);

  // The room's keyboard contract, read through refs so the listener stays
  // stable. The order is the draft's and the ghost's own: the ghost's
  // capture-phase Esc dismisses BEFORE anything here (and stops the
  // event); when the event targets the document itself, this handler
  // defers while a ghost stands, so the ghost's listener still runs first.
  // The guard and the dialogs own their Esc next; the room exits last.
  // In fullscreen the browser's Esc leaves fullscreen first (the draft's
  // dark face pins the rule).
  const zenRef = useRef(zen);
  zenRef.current = zen;
  const zenTransitionRef = useRef(zenTransition);
  zenTransitionRef.current = zenTransition;
  const continuationRef = useRef(continuation);
  continuationRef.current = continuation;
  const activeEntryRef = useRef(activeEntry);
  activeEntryRef.current = activeEntry;
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.repeat) return;
      // The swap window owns the toggle — a re-trigger mid-transition is
      // ignored (one swap at a time; the busy doors hold the pointer too).
      if (zenTransitionRef.current) return;
      if (event.key === "F9") {
        if (guardRef.current !== null || overlayRef.current) return;
        if (activeEntryRef.current === null) return;
        event.preventDefault();
        if (zenRef.current) requestZenExit();
        else requestZenEntry();
        return;
      }
      if (event.key === "Escape" && zenRef.current) {
        if (continuationRef.current.phase !== "idle") return;
        if (guardRef.current !== null || overlayRef.current) return;
        if (document.fullscreenElement) return;
        event.preventDefault();
        requestZenExit();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [requestZenEntry, requestZenExit]);

  // The chat door's keybinding (⌘J / Ctrl+J, #869): toggles to/from the
  // writing dock row, looked up in the registry — never a literal path.
  // It stands down while a dialog, guard or shell overlay owns the
  // foreground (the same overlayRef the zen keys read) and while the
  // writer types in a field; hiding only unmounts the face, never the
  // host's stream above the route.
  const childMatches = useChildMatches();
  const chatActiveRef = useRef(false);
  chatActiveRef.current = childMatches.some(
    (match) =>
      match.routeId ===
      docks.find((dock) => dock.titleKey === "writing.narratrixDockTitle")?.path,
  );
  useEffect(() => {
    function onChatKey(event: KeyboardEvent) {
      if (event.repeat || zenTransitionRef.current || zenRef.current) return;
      if (overlayRef.current) return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      const mac = isMac();
      const chord = mac
        ? event.metaKey && !event.ctrlKey && !event.altKey && !event.shiftKey
        : event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey;
      if (!chord || event.key.toLowerCase() !== "j") return;
      const narratrixDock = docks.find(
        (dock) => dock.titleKey === "writing.narratrixDockTitle",
      );
      if (!narratrixDock) return;
      event.preventDefault();
      void navigate(
        chatActiveRef.current
          ? { to: "/novels/$novelId", params: { novelId } }
          : { to: narratrixDock.path, params: { novelId } },
      );
    }
    document.addEventListener("keydown", onChatKey);
    return () => document.removeEventListener("keydown", onChatKey);
  }, [navigate, novelId]);

  // The one guard, two triggers: a blocked route leave or a failed switch.
  // „Bleiben" resets the leave; „Verwerfen und verlassen" drops the draft
  // (so the unmount flush cannot re-send it) and then goes.
  const guard =
    blocker.status === "blocked"
      ? {
          stay: () => blocker.reset(),
          discard: () => {
            autosave.discard();
            blocker.proceed();
          },
        }
      : pendingSelect !== null
        ? {
            stay: () => {
              setPendingSelect(null);
              setPendingSplitSceneId(null);
            },
            discard: () => {
              autosave.discard();
              const splitTarget = pendingSplitSceneId;
              setSelection(pendingSelect);
              setPendingSelect(null);
              setPendingSplitSceneId(null);
              // The ask survives the guard: the discarded draft selected the
              // scene, and the split token opens the command there.
              if (splitTarget !== null) openSplitRequest(splitTarget);
            },
          }
        : pendingZenExit
          ? {
              stay: () => setPendingZenExit(false),
              discard: () => {
                autosave.discard();
                setPendingZenExit(false);
                setZen(false);
                // The discard exit returns the desk's focus too — the
                // guard's own opener-restore no-ops here (its opener node
                // left with the room), so the exit's rule carries it.
                returnFocusToDesk();
              },
            }
          : null;
  // The keyboard contract reads the live guard and dialogs through refs —
  // a room's Esc defers to whichever owns the ask (the listener above).
  // The settings dialog, the tree dialogs, the goal setters, the row
  // menus and the leave guard all own the foreground Esc (#1012): the
  // ghost stands down while one stands, so the surface answers first.
  const guardRef = useRef(guard);
  guardRef.current = guard;
  // The surfaces that own the foreground on their own. The phone drawer is
  // deliberately NOT one of them: it yields to a dialog or row menu opened
  // from it (the drawer's trap stands down below), and it joins the page's
  // overlay state only through `overlayOpen`, where the ghost and F9 read it
  // (#1011/#1012 — an open drawer owns the first Escape just like a dialog).
  const foregroundOpen =
    dialog !== null ||
    settingsOpen ||
    displacedOpen ||
    goalDialog !== null ||
    guard !== null ||
    openRowMenus.size > 0;
  // The shell's own overlays (the topbar user menu, the rail's book switcher,
  // the release-notes dialog) stand outside this page's tree, so they join
  // through the shell registry (#1135) — the same `overlayOpen` gate, no
  // per-menu special case. Without it the ghost's capture listener consumes
  // the press before the shell's bubble listener can close its menu.
  const shellOverlayOpen = useShellOverlaysOpen();
  const overlayOpen = foregroundOpen || mobilePanel !== null || shellOverlayOpen;
  const overlayRef = useRef(overlayOpen);
  overlayRef.current = overlayOpen;
  // The drawer's modal keyboard contract: Tab wraps inside it and Escape
  // answers through the page's own close. `!foregroundOpen` is the yield —
  // a dialog opened from the drawer keeps its own trap and its own Escape.
  // A shell overlay is foreground too: while one stands, the drawer's trap
  // yields so only the menu answers the first Escape (#1135).
  useModalKeys(explorerPanelRef, closeMobilePanel, {
    enabled: mobilePanel === "explorer" && !foregroundOpen && !shellOverlayOpen,
  });
  useModalKeys(dockPanelRef, closeMobilePanel, {
    enabled: mobilePanel === "dock" && !foregroundOpen && !shellOverlayOpen,
  });

  // --- The tree's CRUD (Task 13) — the page owns the writes ---------------
  //
  // The explorer asks, the page writes: the mutations live in the
  // workspace seam (one home beside the reads), the selection moves here
  // because the autosave draft belongs to the page. A create selects the
  // new row through the flush-first rule (requestSelect); a delete of the
  // active row DISCARDS its draft — the words go with the row, never onto
  // the wire of a scene that no longer exists — and selects the neighbour.

  const createChapter = useCreateChapter(novelId);
  const createScene = useCreateScene(novelId);
  const reorderChapters = useReorderChapters(novelId);
  const reorderScenes = useReorderScenes(novelId);
  const splitScene = useSplitScene(novelId);
  const undoSplit = useUndoSplit(novelId);
  const createBusy = createChapter.isPending || createScene.isPending;
  const reorderBusy = reorderChapters.isPending || reorderScenes.isPending;

  function handleCreateChapter() {
    setNotice(null);
    createChapter.mutate(undefined, {
      // The new chapter opens on its empty-chapter face (D16) — the
      // canonical new-chapter experience, no auto-created scene.
      onSuccess: (chapter) => requestSelect({ kind: "chapter", id: chapter.id }),
      onError: () => setNotice({ kind: "createChapterFailed" }),
    });
  }

  function handleCreateScene(chapterId: string) {
    setNotice(null);
    createScene.mutate(
      { chapterId },
      {
        onSuccess: (scene) => {
          // The new scene is selected — its row must be visible, so the
          // chapter opens (the select-a-chapter rule's own discipline).
          setCollapsed((previous) => {
            if (!previous.has(chapterId)) return previous;
            const next = new Set(previous);
            next.delete(chapterId);
            return next;
          });
          requestSelect({ kind: "scene", id: scene.id });
        },
        onError: () => setNotice({ kind: "createSceneFailed", chapterId }),
      },
    );
  }

  /** Open the editor's split command for a scene: one token per ask. The
   *  request token is consumed by the editor that owns the scene, so the
   *  selection remount cannot replay an older open. */
  function openSplitRequest(sceneId: string) {
    splitTokenRef.current += 1;
    setPendingSplitSceneId(null);
    setSplitUndo(null);
    setSplitUndoError(false);
    setSplitRequest({ token: splitTokenRef.current, sceneId });
  }

  /** The scene row's split door: an inactive row is selected first (the
   *  flush-first rule), then the command opens on the editor that mounts.
   *  A failed flush holds the target for the leave guard; the command waits
   *  for the writer's answer rather than opening behind the guard. */
  function handleSplitScene(entry: SceneEntry) {
    setNotice(null);
    closeMobilePanel();
    if (activeEntryRef.current?.scene.id === entry.scene.id) {
      openSplitRequest(entry.scene.id);
      return;
    }
    void autosaveRef.current.flush().then((outcome) => {
      if (outcome === "failed") {
        setPendingSelect({ kind: "scene", id: entry.scene.id });
        setPendingSplitSceneId(entry.scene.id);
        return;
      }
      setCollapsed((previous) => {
        if (!previous.has(entry.chapter.id)) return previous;
        const next = new Set(previous);
        next.delete(entry.chapter.id);
        return next;
      });
      setSelection({ kind: "scene", id: entry.scene.id });
      openSplitRequest(entry.scene.id);
    });
  }

  /** The editor's rewrite door (contract 2.2): FLUSH FIRST (the split
   *  confirm's own rule), then the one POST carries the captured passage,
   *  the tone-mapped instruction and the flushed document's stamp. A failed
   *  flush keeps the popover home on its error — nothing is generated over
   *  an unsaved tail; a refusal after the flush names its face there too.
   *  A null proposal is the honest no-change (nothing stored, the panel
   *  stays as it was). */
  async function handleRewrite(request: RewriteRequest): Promise<RewriteOutcome> {
    const entry = activeEntryRef.current;
    if (entry === null) return { kind: "error", messageKey: "writing.workspace.proposals.errorGeneric" };
    const flushed = await autosaveRef.current.flush();
    if (flushed !== "clean" && flushed !== "saved") {
      return {
        kind: "error",
        messageKey: autosaveRef.current.documentConflict()
          ? "writing.workspace.proposals.errorSceneConflict"
          : "writing.workspace.proposals.errorFlush",
      };
    }
    const stamp = autosaveRef.current.documentVersion();
    if (stamp === null) {
      return { kind: "error", messageKey: "writing.workspace.proposals.errorFlush" };
    }
    try {
      const proposal = await createProposal.mutateAsync({
        novelId,
        sceneId: entry.scene.id,
        passage: request.passage,
        instruction: toneInstruction(request.tone, request.instruction),
        expectedVersion: stamp,
      });
      return proposal === null ? { kind: "no-change" } : { kind: "created" };
    } catch (error) {
      return { kind: "error", messageKey: proposalErrorKey(error) };
    }
  }

  /** An accepted hunk's scene (contract 2.2): the returned row is written
   *  into the scene cache first, then the epoch bump remounts the editor on
   *  it — the accept's body and stamp land together, exactly like the
   *  split's cache write. The structure family refetches behind it (the
   *  chapter's derived counts follow the server's own). */
  function handleSceneAccepted(scene: Scene) {
    queryClient.setQueryData<Scene[]>(["scenes", scene.chapter_id], (previous) =>
      previous?.map((row) => (row.id === scene.id ? scene : row)),
    );
    // The epoch bump remounts the ACTIVE editor — only when the accepted
    // scene is still the active one at answer time (the ref mirror, never
    // a stale closure): a late accept for a scene the writer has left must
    // not remount the scene now showing and retire its unsaved draft with
    // the autosave's key change. The cache write above stands either way;
    // the refetch below only refreshes reads (no remount, no stamp
    // adoption), so it may run unconditionally.
    if (activeEntryRef.current?.scene.id === scene.id) {
      setSceneEpoch((epoch) => epoch + 1);
    }
    invalidateSceneReads(scene.chapter_id, novelId);
    // The accept re-resolves passage anchors server-side (2.4): the
    // version/comment reads refetch like the autosave's landing does.
    invalidateSceneVersionReads(scene.id);
  }
  /** The editor's confirm — one atomic split. The source body is FLUSHED
   *  first (the leave guard's own rule): the split's compare-and-swap stamp
   *  is the live document's after that flush, and a failed save keeps the
   *  panel open with its error — nothing is cut over an unsaved tail. Only
   *  then does the one POST carry the slices and the flushed stamp. The
   *  answer's two rows are written into the scene cache, the created scene
   *  is selected and focused, and the session gets one undo offer. A refused
   *  split leaves the editor's words exactly where they stand (they were
   *  already flushed) and names the failure in the open panel. */
  async function handleSplit(request: SceneSplitRequest): Promise<MessageKey | null> {
    const entry = activeEntryRef.current;
    if (entry === null) return "writing.workspace.split.failed";
    const flushed = await autosaveRef.current.flush();
    // Every non-success answer is fatal here: `failed` means the words never
    // landed, and `stale` means the draft was retired mid-flight — the live
    // document no longer matches the stamp the split would carry. Only a
    // clean or landed flush may hand the split a guard. A failed flush that
    // lost the prose to another tab keeps the split's conflict copy, the
    // same truth the request's own 409 tells.
    if (flushed !== "clean" && flushed !== "saved") {
      return autosaveRef.current.documentConflict()
        ? "writing.workspace.split.conflict"
        : "writing.workspace.split.failed";
    }
    const expectedVersion = autosaveRef.current.documentVersion();
    try {
      const result = await splitScene.mutateAsync({
        sceneId: entry.scene.id,
        chapterId: entry.chapter.id,
        title: request.title,
        before: request.before,
        after: request.after,
        expectedVersion,
      });
      // The flush's save invalidated this scene key, and that refetch may
      // still be in flight carrying the pre-split rows. Cancel it before the
      // pair is written, or its late answer would overwrite the created scene
      // and put the source row back. The fresh invalidation below then
      // reconciles the list from the server's committed split state.
      await queryClient.cancelQueries({ queryKey: ["scenes", entry.chapter.id] });
      queryClient.setQueryData<Scene[]>(["scenes", entry.chapter.id], (rows) =>
        rows === undefined ? rows : splitScenesInCache(rows, result.scene, result.created),
      );
      void queryClient.invalidateQueries({ queryKey: ["scenes", entry.chapter.id] });
      setSplitUndo({
        sceneId: result.scene.id,
        createdId: result.created.id,
        chapterId: entry.chapter.id,
        originalBody: request.originalBody,
        sceneVersion: result.scene.body_version,
        createdVersion: result.created.body_version,
      });
      setSplitUndoError(false);
      setSplitRequest(null);
      requestEditorFocus();
      setSelection({ kind: "scene", id: result.created.id });
      return null;
    } catch (error) {
      // The source body was flushed before the request, so there is nothing
      // to re-schedule; the editor keeps every word it held. Name the truth.
      const status = (error as { status?: number }).status;
      return status === 409
        ? "writing.workspace.split.conflict"
        : "writing.workspace.split.failed";
    }
  }

  /** Pin the current editor's scene across a rescue restore's cache
   *  refresh: the restored row is newest by updated_at, and a default
   *  selection (`selection === null`) would otherwise switch to it before
   *  the flush guard settles and retire an unsaved draft. Writing the
   *  active scene as the explicit selection keeps the draft and editor
   *  pinned until requestSelect's flush succeeds or the writer discards. */
  function pinActiveSelection() {
    const current = activeEntryRef.current;
    if (current === null) return;
    setSelection((previous) =>
      previous?.kind === "scene" && previous.id === current.scene.id
        ? previous
        : { kind: "scene", id: current.scene.id },
    );
  }

  /** A landed rescue restore: the new scene is selected in the chosen
   *  chapter through the page's flush-first switch, and the chapter opens
   *  so the new row is visible in the tree. The dialog closes first; the
   *  mutation's own success invalidation refreshed the scene family. */
  function handleDisplacedRestored(scene: Scene) {
    setDisplacedOpen(false);
    setCollapsed((previous) => {
      if (!previous.has(scene.chapter_id)) return previous;
      const next = new Set(previous);
      next.delete(scene.chapter_id);
      return next;
    });
    requestSelect({ kind: "scene", id: scene.id });
  }

  /** A landed version restore (2.4): the returned live scene replaces
   *  its cache row and the epoch remounts the editor on the restored
   *  body -- the undo's own landing, so the next save's stamp is the
   *  restored prose's, never the pre-restore body's. The in-flight
   *  refetch is cancelled first, or its pre-restore rows would land
   *  over the restored copy. */
  async function handleVersionRestored(restored: Scene) {
    // Belt to the editor lock's braces: any draft typed in the window
    // before the lock took effect is dropped with its debounce timer,
    // so it can never land over the restored text under the new stamp.
    // Only when the restored scene is still the active one: the shared
    // autosave may already hold another scene's pending draft (the
    // writer switched scenes while the restore flew), and discarding
    // that would silently lose its words (PR #1435 G2).
    if (restored.id === (activeEntryRef.current?.scene.id ?? null)) {
      autosave.discard();
    }
    // A failed cancel must not abort the landing: the restore already
    // succeeded on the server, so the cache write and epoch bump below
    // still run and the panel reports the landing, never a failed restore.
    try {
      await queryClient.cancelQueries({ queryKey: ["scenes", restored.chapter_id] });
    } catch {
      // Only a stale read is at stake; the invalidation below reconciles.
    }
    queryClient.setQueryData<Scene[]>(["scenes", restored.chapter_id], (rows) =>
      rows === undefined ? rows : rows.map((row) => (row.id === restored.id ? restored : row)),
    );
    void queryClient.invalidateQueries({ queryKey: ["scenes", restored.chapter_id] });
    if (restored.id === (activeEntryRef.current?.scene.id ?? null)) {
      setSceneEpoch((epoch) => epoch + 1);
    }
  }

  /** The offer's one door: the undo endpoint restores the original body and
   *  removes the created row. A refusal is honest — both scenes stay, the
   *  offer clears, and the alert names the truth. */
  async function handleUndoSplit() {
    const offer = splitUndo;
    if (offer === null || undoSplit.isPending) return;
    try {
      const restored = await undoSplit.mutateAsync({
        sceneId: offer.sceneId,
        chapterId: offer.chapterId,
        body: offer.originalBody,
        nextSceneId: offer.createdId,
        expectedVersion: offer.sceneVersion,
        nextExpectedVersion: offer.createdVersion,
      });
      // The split's confirm invalidated this scene key to reconcile, and that
      // read may still be in flight carrying the split rows. Cancel it before
      // the undo removes the created row, or its late answer would put the
      // created scene back and re-seed the editor with the split head. The
      // fresh invalidation below reconciles from the server's undo state.
      await queryClient.cancelQueries({ queryKey: ["scenes", offer.chapterId] });
      queryClient.setQueryData<Scene[]>(["scenes", offer.chapterId], (rows) =>
        rows === undefined ? rows : undoSplitScenesInCache(rows, restored, offer.createdId),
      );
      void queryClient.invalidateQueries({ queryKey: ["scenes", offer.chapterId] });
      // The undo put a new body and stamp into the row the user may ALREADY
      // be looking at. The selection id does not change, so only the epoch
      // can remount the live editor and re-capture the autosave stamp; without
      // it the next save would carry the pre-undo version over the tail.
      if (restored.id === (activeEntryRef.current?.scene.id ?? null)) {
        setSceneEpoch((epoch) => epoch + 1);
      }
      setSplitUndo(null);
      setSplitUndoError(false);
      requestEditorFocus();
      setSelection({ kind: "scene", id: restored.id });
    } catch {
      setSplitUndo(null);
      setSplitUndoError(true);
    }
  }

  /** The scene delete landed: the active scene's draft dies with it, the
   *  selection moves to the chapter's next scene (position order, the
   *  previous one when the deleted was the last) or the empty-chapter
   *  face. A non-active delete leaves the selection alone. */
  function afterSceneDelete(entry: SceneEntry) {
    if (activeEntry?.scene.id === entry.scene.id) {
      autosave.discard();
      const siblings = (scenesByChapterFrom(chapterList, sceneResults).get(entry.chapter.id) ?? [])
        .filter((scene) => scene.id !== entry.scene.id)
        .sort((a, b) => a.position - b.position);
      const next =
        siblings.find((scene) => scene.position > entry.scene.position) ??
        siblings[siblings.length - 1] ??
        null;
      setSelection(next !== null ? { kind: "scene", id: next.id } : { kind: "chapter", id: entry.chapter.id });
    } else if (selection?.kind === "scene" && selection.id === entry.scene.id) {
      setSelection(null);
    }
  }

  /** The chapter delete landed (its scenes cascaded): the draft of a scene
   *  inside it dies with it, the selection moves to the next chapter (its
   *  first scene or empty face) — or the empty book when the last chapter
   *  went. The dead chapter's scene list is retired by the mutation seam. */
  function afterChapterDelete(chapter: Chapter) {
    const activeInside = activeEntry?.chapter.id === chapter.id;
    const emptyFaceOnIt = activeEntry === null && activeChapter?.id === chapter.id;
    if (activeInside) autosave.discard();
    if (activeInside || emptyFaceOnIt) {
      const survivors = chapterList.filter((row) => row.id !== chapter.id);
      const next =
        survivors.find((row) => row.position > chapter.position) ?? survivors[survivors.length - 1] ?? null;
      setSelection(next !== null ? { kind: "chapter", id: next.id } : null);
    } else if (selection?.kind === "chapter" && selection.id === chapter.id) {
      setSelection(null);
    }
  }

  /** One arrangement on the wire: the optimistic whole-set order into the
   *  cache (positions renumbered), the PUT behind it. A 409 reverts to the
   *  stored ids the server named — or refetches when they name a row the
   *  cache lacks (the second tab's addition); any other refusal restores
   *  the pre-drag order. Both leave the honest notice; the retry re-runs
   *  the very ask (the conflict's retry asks the truth again). Returns
   *  whether the optimistic order was applied to the cache — false on every
   *  early return, so the caller holds no focus watch for an unrendered ask. */
  function commitReorder(
    level: "chapters" | "scenes",
    chapterId: string | null,
    ids: string[],
  ): boolean {
    if (reorderBusy) return false;
    setNotice(null);
    const key = level === "chapters" ? ["chapters", novelId] : ["scenes", chapterId];
    const base = level === "chapters" ? 0 : 1;
    const snapshot = queryClient.getQueryData<(Chapter | Scene)[]>(key);
    if (snapshot === undefined) return false;
    const snapshotIds = snapshot.map((row) => row.id);
    const optimistic = rowsInOrder(snapshot, ids, base);
    if (optimistic === null) {
      void queryClient.invalidateQueries({ queryKey: key });
      return false;
    }
    queryClient.setQueryData(key, optimistic);
    const write =
      level === "chapters"
        ? reorderChapters.mutateAsync(ids)
        : reorderScenes.mutateAsync({ chapterId: chapterId as string, ids });
    void write.catch((error: unknown) => {
      const status = (error as { status?: number }).status;
      const storedIds = (error as { storedIds?: string[] | null }).storedIds ?? null;
      // The current cache may carry fresher counts than the snapshot (a
      // save landed mid-flight) — restore the ORDER onto the freshest rows.
      const current = queryClient.getQueryData<(Chapter | Scene)[]>(key) ?? snapshot;
      if (status === 409) {
        const stored = storedIds !== null ? rowsInOrder(current, storedIds, base) : null;
        if (stored !== null) queryClient.setQueryData(key, stored);
        else void queryClient.invalidateQueries({ queryKey: key });
        setNotice({ kind: "reorderConflict" });
      } else {
        const restored = rowsInOrder(current, snapshotIds, base);
        if (restored !== null) queryClient.setQueryData(key, restored);
        else void queryClient.invalidateQueries({ queryKey: key });
        setNotice({ kind: "reorderFailed", level, chapterId, ids });
      }
    });
    return true;
  }

  function retryNotice() {
    if (notice === null) return;
    switch (notice.kind) {
      case "createChapterFailed":
        handleCreateChapter();
        break;
      case "createSceneFailed":
        handleCreateScene(notice.chapterId);
        break;
      case "reorderConflict":
        // The truth moved — ask it again, never re-send the stale order.
        setNotice(null);
        void queryClient.invalidateQueries({ queryKey: ["chapters", novelId] });
        void queryClient.invalidateQueries({ queryKey: ["scenes"] });
        break;
      case "reorderFailed":
        commitReorder(notice.level, notice.chapterId, notice.ids);
        break;
    }
  }

  // The retry keeps the error card on screen while the asks run (a v5
  // refetch clears the error into pending — the flag holds the panel, the
  // shelf's own discipline). Every read the page owns asks again.
  const [retrying, setRetrying] = useState(false);
  const lastError = useRef<unknown>(null);
  const failure = novel.error ?? chapters.error ?? sceneResults.find((result) => result.error)?.error;
  if (failure) lastError.current = failure;
  function retry() {
    setRetrying(true);
    void Promise.all([
      novel.refetch(),
      chapters.refetch(),
      ...sceneResults.map((result) => result.refetch()),
      activity.refetch(),
      storyboard.refetch(),
    ]).finally(() => setRetrying(false));
  }

  const readsReady = novel.isSuccess && chapters.isSuccess && !scenesPending && !scenesError;
  const failed = (novel.isError && novelStatus !== 404) || chapters.isError || scenesError;
  const showError = (failed || retrying) && !readsReady;
  const showLoading = !readsReady && !showError;

  if (novel.isError && novelStatus === 404) return null;
  if (showLoading) return <WorkspaceLoading />;
  if (showError) {
    return <WorkspaceError error={lastError.current} retrying={retrying} onRetry={retry} />;
  }
  if (novel.data == null) return null;

  // A menu split request belongs to the active scene's editor only — the
  // page hands it down once the selection has moved to the row that asked.
  const activeSplitRequest =
    splitRequest !== null && splitRequest.sceneId === (activeEntry?.scene.id ?? "")
      ? splitRequest
      : undefined;

  // Every prose edit rides the one path: typing dismisses the ghost (design
  // G4 — the writer's own words win over the proposal, a running stream
  // aborts with it), the autosave owns the wire. The zen room's editor and
  // the workspace's editor feed the same door.
  /** Immediate text export (the degraded face's first door): the exact
   *  in-memory text the editor holds, as UTF-8 bytes, without touching any
   *  server or the local draft store. */
  function exportSceneText() {
    const body = autosave.currentText() ?? activeEntry?.scene.body ?? "";
    const blob = new Blob([body], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${t("writing.workspace.recovery.exportFilename")}-${activeEntry?.scene.id}.txt`;
    anchor.click();
    anchor.remove();
    // The download takes the bytes first; the URL dies after a beat, as the
    // reader's own export hands them out.
    setTimeout(() => URL.revokeObjectURL(url), 500);
  }

  function handleBodyChange(body: string) {
    continuation.dismiss();
    // The writer's own words win over a standing sink proposal too (§8.5.2
    // — the plugin's docChanged auto-clear is the synchronous half).
    sink.dismiss();
    // The writer's own words end the split's offer: an undo after fresh
    // typing would restore a body that no longer matches what they wrote.
    setSplitUndo(null);
    setSplitUndoError(false);
    setSplitRequest(null);
    autosave.schedule(body);
  }


  return (
    <>
      {/* The pending-cleanup notice stands on its own: a failed local
          cleanup must stay visible and retryable even with no active scene,
          in the zen room, or while the reader and the protection switch say
          something else. */}
      {(!zen || activeEntry === null) && <CleanupNotice onRetry={retryCleanup} />}
      {/* The recovery strip is the degraded face (workspace-states 479–509's
          ribbon: the amber dot, the honest line, the doors beside it). A
          healthy writer sees none of it — typing never raises or flips an
          announcement; the note is the only live region and it stays hidden
          until the truth changes. */}
      {!zen && activeEntry &&
        (ready === false || autosave.localStatus === "degraded" || autosave.localStatus === "off") && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-center gap-x-3 border-b border-border bg-panel px-2 py-1 text-meta text-foreground"
        >
          <span className="inline-flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-warning" aria-hidden="true" />
            {autosave.localStatus === "off" ? t("writing.workspace.recovery.switchedOff") : null}
            {autosave.localStatus === "degraded" ? t("writing.workspace.recovery.unavailable") : null}
            {ready === false ? t("writing.workspace.recovery.limit") : null}
          </span>
          <a className="underline" href="/recovery/" target="_blank" rel="noopener">
            {t("writing.workspace.recovery.readerLink")} · /recovery/
          </a>
          <button
            type="button"
            onClick={exportSceneText}
            className="min-h-6 rounded-[var(--radius-sm)] border border-border px-2 py-0.5 transition-colors hover:bg-soft"
          >
            {t("writing.workspace.recovery.export")}
          </button>
        </div>
      )}
      {zen && activeEntry !== null ? (
        /* The zen room (Task 18) — mounted OVER the workspace: the columns
           yield (one live editor at a time — two would double the ghost's
           keyboard contract), the chrome stays covered beneath the fixed
           surface. The counters read the aggregate the page already owns. */
        <ZenMode
          novel={novel.data}
          entry={activeEntry}
          todayWords={activity.data?.today_words ?? null}
          continuation={continuation}
          overlayOpen={overlayOpen}
          documentEpoch={sceneEpoch}
          onBodyChange={handleBodyChange}
          onExit={requestZenExit}
          zenBusy={zenTransition}
          status={autosave.status}
          conflict={autosave.conflict}
          onOverwrite={() => void autosave.overwrite()}
          localStatus={autosave.localStatus}
          readerReady={ready}
          onRetryCleanup={retryCleanup}
          onExport={exportSceneText}
          onSplit={handleSplit}
          {...(activeSplitRequest !== undefined ? { splitRequest: activeSplitRequest } : {})}
        />
      ) : (
        /* The desk and the phone are one tree: below lg the mobile bar
           carries the structure and inspector doors, and the two side
           columns float over the editor as drawers (the row is their
           containing block) instead of squeezing it to nothing (#1011). At
           lg the same components are the static columns the desktop has
           always drawn. */
        /* The desk carries the page's overlay flag as an attribute: the E2E
           waits for the handover before pressing Escape, never for a timeout
           (#1135 review). The flag flips in the same commit as the menu. */
        <div className="flex h-full flex-col" data-overlay-open={overlayOpen ? "true" : "false"}>
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border bg-panel px-3 lg:hidden">
            <button
              type="button"
              aria-expanded={mobilePanel === "explorer"}
              aria-controls="workspace-explorer-panel"
              onClick={(event) => openMobilePanel("explorer", event.currentTarget)}
              className={`flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS}`}
            >
              <Icon name="viewList" size={13} />
              <span>{t("writing.workspace.mobile.structure")}</span>
            </button>
            <button
              type="button"
              aria-expanded={mobilePanel === "dock"}
              aria-controls="workspace-dock-panel"
              onClick={(event) => openMobilePanel("dock", event.currentTarget)}
              className={`flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground ${FOCUS}`}
            >
              <Icon name="checkCircle" size={13} />
              <span>{t("writing.workspace.mobile.inspector")}</span>
            </button>
          </div>
          <div className="relative flex min-h-0 flex-1 overflow-hidden">
            {mobilePanel !== null && (
              <div
                data-testid="mobile-panel-scrim"
                aria-hidden="true"
                onClick={closeMobilePanel}
                className="absolute inset-0 z-30 bg-scrim lg:hidden"
              />
            )}
            <div
              id="workspace-explorer-panel"
              ref={explorerPanelRef}
              tabIndex={-1}
              role={mobilePanel === "explorer" ? "dialog" : undefined}
              aria-label={
                mobilePanel === "explorer" ? t("writing.workspace.mobile.structure") : undefined
              }
              className={`${
                mobilePanel === "explorer"
                  ? "absolute inset-y-0 left-0 z-40 flex flex-col"
                  : "hidden lg:flex"
              } max-lg:w-[280px] max-lg:max-w-[85%] lg:static lg:z-auto lg:h-full lg:w-auto lg:flex-row lg:shrink-0`}
            >
              {/* The drawer's own header (#1011 review): a visible close is
                  the strongest of the three exits (scrim, Escape, repeat
                  press) on a touch surface, where Escape does not exist. */}
              <div className="flex h-11 shrink-0 items-center justify-between border-b border-border bg-panel px-3 lg:hidden">
                <span className="text-meta font-semibold text-foreground">
                  {t("writing.workspace.mobile.structure")}
                </span>
                <button
                  type="button"
                  data-drawer-close
                  onClick={closeMobilePanel}
                  aria-label={t("writing.workspace.mobile.close")}
                  className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] border border-border text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
                >
                  <Icon name="cross" size={15} />
                </button>
              </div>
              <div className="flex min-h-0 flex-1 lg:h-full">
                <ExplorerColumn
                  novel={novel.data}
                  chapters={chapterList}
                  sceneResults={sceneResults}
                  entries={entries}
                  activeSceneId={activeEntry?.scene.id ?? null}
                  activeChapterId={activeChapter?.id ?? null}
                  collapsed={collapsed}
                  onToggleChapter={(chapterId) => {
                    setCollapsed((previous) => {
                      const next = new Set(previous);
                      if (next.has(chapterId)) next.delete(chapterId);
                      else next.add(chapterId);
                      return next;
                    });
                  }}
                  onSelectChapter={(chapterId) => {
                    closeMobilePanel();
                    requestSelect({ kind: "chapter", id: chapterId });
                    // Selecting a chapter opens it — a collapsed card reveals its rows.
                    setCollapsed((previous) => {
                      if (!previous.has(chapterId)) return previous;
                      const next = new Set(previous);
                      next.delete(chapterId);
                      return next;
                    });
                  }}
                  onSelectScene={(sceneId) => {
                    closeMobilePanel();
                    requestSelect({ kind: "scene", id: sceneId });
                  }}
                  onCreateChapter={handleCreateChapter}
                  onCreateScene={handleCreateScene}
                  onEditChapter={(chapter, openerId) => setDialog({ kind: "editChapter", chapter, openerId })}
                  onEditScene={(entry, openerId) => setDialog({ kind: "editScene", entry, openerId })}
                  onDeleteChapter={(chapter, openerId) => setDialog({ kind: "deleteChapter", chapter, openerId })}
                  onDeleteScene={(entry, openerId) => setDialog({ kind: "deleteScene", entry, openerId })}
                  onSplitScene={(entry) => handleSplitScene(entry)}
                  onMenuOpenChange={handleRowMenuOpenChange}
                  onReorderChapters={(ids) => commitReorder("chapters", null, ids)}
                  onReorderScenes={(chapterId, ids) => commitReorder("scenes", chapterId, ids)}
                  reorderBusy={reorderBusy}
                  createBusy={createBusy}
                  notice={notice}
                  onNoticeRetry={retryNotice}
                  onNoticeDismiss={() => setNotice(null)}
                  onOpenSettings={() => setSettingsOpen(true)}
                  onEditGoal={() => setGoalDialog({ kind: "daily" })}
                  activity={activity}
                  storyboard={storyboard}
                  displacedCount={displacedScenes.data?.length ?? 0}
                  displacedError={displacedScenes.isError}
                  onOpenDisplacedScenes={() => setDisplacedOpen(true)}
                  onRetryDisplacedScenes={() => void displacedScenes.refetch()}
                />
              </div>
            </div>
            <EditorColumn
              novel={novel.data}
              entry={activeEntry}
              emptyChapter={chapterList.length > 0 && activeEntry === null}
              documentEpoch={sceneEpoch}
              status={autosave.status}
              conflict={autosave.conflict}
              onRetry={() => void autosave.flush()}
              onOverwrite={() => void autosave.overwrite()}
              onBodyChange={handleBodyChange}
              onCreateScene={() => {
                if (activeChapter !== null) handleCreateScene(activeChapter.id);
              }}
              onEnterZen={requestZenEntry}
              onEditTarget={() => {
                if (activeChapter !== null) setGoalDialog({ kind: "chapter", chapter: activeChapter });
              }}
              continuation={continuation}
              overlayOpen={overlayOpen}
              zenBusy={zenTransition}
              restoreBusy={restoreBusy}
              inert={mobilePanel !== null}
              onSplit={handleSplit}
              {...(activeSplitRequest !== undefined ? { splitRequest: activeSplitRequest } : {})}
              onReady={(instance) => {
                setEditor(instance);
                if (instance === null) setSplitLocked(false);
              }}
              onSplitPanel={setSplitLocked}
              sink={deskSink}
              onRewrite={handleRewrite}
              versions={{
                flush: autosave.flush,
                documentVersion: autosave.documentVersion,
                onRestored: handleVersionRestored,
                runSceneRestore,
                restoreFailure: (sceneId) =>
                  restoreFailureByScene.get(sceneId) ?? { notice: null, conflict: null },
                beginSceneWrite,
                setRestoreFailure,
              }}
              comments={{ flush: autosave.flush }}
            />
            <div
              id="workspace-dock-panel"
              ref={dockPanelRef}
              tabIndex={-1}
              role={mobilePanel === "dock" ? "dialog" : undefined}
              aria-label={
                mobilePanel === "dock" ? t("writing.workspace.mobile.inspector") : undefined
              }
              className={`${
                mobilePanel === "dock"
                  ? "absolute inset-y-0 right-0 z-40 flex flex-col"
                  : "hidden lg:flex"
              } max-lg:w-[320px] max-lg:max-w-[85%] lg:static lg:z-auto lg:h-full lg:w-auto lg:flex-row lg:shrink-0`}
            >
              <div className="flex h-11 shrink-0 items-center justify-between border-b border-border bg-panel px-3 lg:hidden">
                <span className="text-meta font-semibold text-foreground">
                  {t("writing.workspace.mobile.inspector")}
                </span>
                <button
                  type="button"
                  data-drawer-close
                  onClick={closeMobilePanel}
                  aria-label={t("writing.workspace.mobile.close")}
                  className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] border border-border text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
                >
                  <Icon name="cross" size={15} />
                </button>
              </div>
              <div className="flex min-h-0 flex-1 lg:h-full">
                <ChatHost key={novelId} novelId={novelId} sink={chatSink}>
                  <InspectorDock
                    novel={novel.data}
                    entry={activeEntry ?? undefined}
                    flushGate={proposalFlushGate}
                    onSceneAccepted={handleSceneAccepted}
                  />
                </ChatHost>
              </div>
            </div>
          </div>
        </div>
      )}
      {/* The guard and the dialogs ride over BOTH faces — a blocked route
          leave asks the same question whether the room is zen or the desk. */}
      {guard !== null && <LeaveGuardDialog onStay={guard.stay} onDiscard={guard.discard} />}
      {dialog?.kind === "editChapter" && (
        <TreeEditDialog
          novelId={novelId}
          target={{ kind: "chapter", chapter: dialog.chapter }}
          openerId={dialog.openerId}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "editScene" && (
        <TreeEditDialog
          novelId={novelId}
          target={{ kind: "scene", entry: dialog.entry }}
          openerId={dialog.openerId}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "deleteChapter" && (
        <DeleteTreeDialog
          novelId={novelId}
          target={{ kind: "chapter", chapter: dialog.chapter }}
          openerId={dialog.openerId}
          onClose={() => setDialog(null)}
          onDeleted={() => afterChapterDelete(dialog.chapter)}
        />
      )}
      {dialog?.kind === "deleteScene" && (
        <DeleteTreeDialog
          novelId={novelId}
          target={{ kind: "scene", entry: dialog.entry }}
          openerId={dialog.openerId}
          onClose={() => setDialog(null)}
          onDeleted={() => afterSceneDelete(dialog.entry)}
        />
      )}
      {/* Task 19: the book settings and the inline goal setters ride over
          BOTH faces too — the dialogs own their Esc before the room's. */}
      {settingsOpen && (
        <BookSettings novel={novel.data} openerId="book-settings-door" onClose={() => setSettingsOpen(false)} />
      )}
      {displacedOpen && (
        <DisplacedScenesDialog
          novelId={novelId}
          chapters={chapterList}
          activeChapterId={activeChapter?.id ?? null}
          openerId="displaced-scenes-door"
          onClose={() => setDisplacedOpen(false)}
          onRestoreStart={pinActiveSelection}
          onRestored={handleDisplacedRestored}
        />
      )}
      {goalDialog?.kind === "daily" && (
        <GoalSetterDialog
          kind="daily"
          initial={settings.data?.daily_goal_words ?? null}
          openerId="explorer-goal-door"
          onClose={() => setGoalDialog(null)}
        />
      )}
      {goalDialog?.kind === "chapter" && (
        <GoalSetterDialog
          kind="chapter"
          initial={goalDialog.chapter.target_words ?? null}
          novelId={novelId}
          chapterId={goalDialog.chapter.id}
          chapterName={t("writing.workspace.tree.chapterName", {
            number: goalDialog.chapter.position + 1,
            title: sceneTitle(goalDialog.chapter.title, t("writing.workspace.untitledChapter")),
          })}
          openerId="ribbon-target-door"
          onClose={() => setGoalDialog(null)}
        />
      )}
      {/* The split's one undo, over BOTH faces (desk and zen): the offer
          stands until the next prose edit or its own dismissal. A refused
          undo clears the offer and names the truth in an alert — the two
          scenes stay exactly as the server has them. */}
      {splitUndo !== null && (
        <div
          role="status"
          data-testid="split-undo"
          className="fixed bottom-6 right-4 z-[60] flex max-w-[22rem] flex-wrap items-center gap-x-3 gap-y-2 rounded-[var(--radius-control)] border border-border bg-card/95 px-3 py-2 text-meta text-foreground shadow-overlay backdrop-blur-md"
        >
          <span className="min-w-0 flex-1">{t("writing.workspace.split.undoBody")}</span>
          <button
            type="button"
            onClick={() => void handleUndoSplit()}
            disabled={undoSplit.isPending}
            className={`rounded-[var(--radius-sm)] bg-primary px-2.5 py-1 text-eyebrow font-semibold text-primary-foreground transition-[opacity] hover:opacity-95 ${FOCUS} ${undoSplit.isPending ? "cursor-not-allowed opacity-60" : ""}`}
          >
            {t("writing.workspace.split.undoAction")}
          </button>
          <button
            type="button"
            onClick={() => setSplitUndo(null)}
            className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1 text-eyebrow font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("writing.workspace.split.dismiss")}
          </button>
        </div>
      )}
      {splitUndoError && (
        <div
          role="alert"
          data-testid="split-undo-error"
          className="fixed bottom-6 right-4 z-[60] flex max-w-[22rem] flex-wrap items-center gap-3 rounded-[var(--radius-control)] border border-danger/40 bg-card/95 px-3 py-2 text-meta text-danger shadow-overlay backdrop-blur-md"
        >
          <span className="min-w-0 flex-1">{t("writing.workspace.split.undoFailed")}</span>
          <button
            type="button"
            onClick={() => setSplitUndoError(false)}
            className={`rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1 text-eyebrow font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
          >
            {t("writing.workspace.split.dismiss")}
          </button>
        </div>
      )}
    </>
  );
}
