/**
 * The tree's dialogs (W4 Task 13) — the rename/metadata edit and the delete
 * confirm, on the modal discipline the workspace already speaks: the
 * NewBookDialog's form weight for the edit (labelled fields, focus on the
 * first input, Tab wraps, busy holds every close path, a refusal keeps the
 * answers and names the loss-free error with a retry), the LeaveGuardDialog's
 * destructive calm for the delete (role="alertdialog", focus on the safe
 * answer, Escape cancels, the scrim does NOT dismiss — only the named
 * answers leave, the consequence on the delete control's own title, the
 * drafted second step). The keyboard discipline rides the shell's one home
 * (`@shell/ui/modalKeys`, #895) — the trap and the wrap shared, the Escape
 * answer the dialog's own, and a held answer spoken instead of swallowed
 * (#1024).
 *
 * The edit carries the DIRTY-STATE RULE (the whole-branch review's ruling):
 * pristine — every field reads its stored value — keeps the scrim/Escape
 * close; any typed change refuses both silent paths and holds the cross
 * unavailable, so only Abbrechen and Speichern answer while edits stand.
 * Typed input is never lost to a press outside the question.
 *
 * The edit dialog carries the chapter's title alone, or the scene's three
 * fields — title, setting, story_time. The two labels are
 * present-and-nullable (the SceneUpdate contract): an empty input clears
 * to `null`, the honest unset; a non-empty one is trimmed and carried. The
 * body is never a field this door carries — the autosave owns the prose.
 * An empty title is the honest unnamed („" stored, the placeholder a
 * rendering), never a refused answer.
 *
 * The delete confirm names the loss before it happens: the chapter's
 * cascade with its own scene count (the zero honest — D16), the scene's
 * words with the chapter remaining. Success tells the page (the selection
 * moves, a dead scene's draft is dropped) and closes; the read family's
 * refetch carries the new truth.
 *
 * Every close returns focus to the opener — the row menu's trigger, whose
 * id the page carried in. A trigger the write itself retired (the deleted
 * row) is simply not focused, the shelf's own rule.
 */

import { useEffect, useId, useRef, useState, type Ref } from "react";

import type { Chapter } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Dialog } from "@shell/ui/dialog";
import { Button } from "@shell/ui/button";

import {
  sceneTitle,
  useDeleteChapter,
  useDeleteScene,
  useUpdateChapter,
  useUpdateScene,
  type SceneEntry,
} from "./workspace";
import { FOCUS, SERIF } from "@shell/ui/card";

/** The schema's one length refusal, mirrored on the inputs so the writer
 *  meets the bound before the wire does. */
const TITLE_MAX = 200;

/** The shell's busy face (the quick menu's spinner): a ring with one
 *  transparent quarter, turning. No glyph — the motion is the mark.
 *  Exported: the goal setters and the book settings ride the same face;
 *  the zen swap's doors ride the muted tone (their own ink, not a CTA's). */
export function Spinner({ tone = "primary" }: { tone?: "primary" | "danger" | "muted" }) {
  const ring = tone === "danger" ? "border-danger" : tone === "muted" ? "border-muted" : "border-primary-foreground";
  return (
    <span
      aria-hidden="true"
      className={`h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-t-transparent ${ring}`}
    />
  );
}

/** The loss-free error line with the retry that re-runs the very ask —
 *  the shelf quick menu's gentle error, inside the panel. Exported: the
 *  goal setters and the book settings speak the same family. */
export function ErrorLine({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return (
    <div
      role="alert"
      className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5 text-left"
    >
      <div className="flex items-start gap-1.5">
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={14} />
        </span>
        <div className="flex-1">
          <p className="text-meta leading-tight text-foreground">{message}</p>
          <button
            type="button"
            onClick={onRetry}
            className={`mt-1 inline-flex items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("writing.shelf.error.retry")}
            <Icon name="refresh" size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}

/** One labelled field — the dialog's input geometry. */
function Field({
  label,
  value,
  onChange,
  inputRef,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  inputRef?: Ref<HTMLInputElement>;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-meta font-medium text-foreground">
        {label}
      </label>
      <input
        id={id}
        ref={inputRef}
        type="text"
        value={value}
        maxLength={TITLE_MAX}
        onChange={(event) => onChange(event.target.value)}
        className={`w-full rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1.5 text-body text-foreground ${FOCUS}`}
      />
    </div>
  );
}

export type EditTarget =
  | { kind: "chapter"; chapter: Chapter }
  | { kind: "scene"; entry: SceneEntry };

/** The rename/metadata edit — one dialog, two shapes: the chapter carries
 *  the title alone, the scene the two nullable labels beside it. */
export function TreeEditDialog({
  novelId,
  target,
  openerId,
  onClose,
}: {
  novelId: string;
  target: EditTarget;
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const chapter = target.kind === "chapter" ? target.chapter : target.entry.chapter;
  const scene = target.kind === "scene" ? target.entry.scene : null;
  // The stored values the fields open on — the dirty rule's own baseline.
  const storedTitle = scene?.title ?? chapter.title;
  const storedSetting = scene?.setting ?? "";
  const storedStoryTime = scene?.story_time ?? "";
  const [title, setTitle] = useState(storedTitle);
  const [setting, setSetting] = useState(storedSetting);
  const [storyTime, setStoryTime] = useState(storedStoryTime);
  const [error, setError] = useState(false);
  const updateChapter = useUpdateChapter(novelId);
  const updateScene = useUpdateScene(novelId);
  const busy = updateChapter.isPending || updateScene.isPending;
  // The dirty-state rule (the whole-branch review's ruling): any field that
  // differs from its stored value holds the dialog against the silent paths
  // — scrim and Escape answer only while every field reads pristine, and
  // the cross is honestly unavailable; only Abbrechen and Speichern leave
  // with edits standing. A comparison, not a latch: a field returned to its
  // stored value is pristine again.
  const dirty =
    title !== storedTitle || setting !== storedSetting || storyTime !== storedStoryTime;

  const titleRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();

  // The shared Dialog lands focus on the title field (the rename's own
  // answer) and returns it to the opener; the edit only keeps the opened
  // title selected, as bespoke did.
  useEffect(() => {
    titleRef.current?.select();
  }, []);

  // The edit's Escape hold (#1024): a running write or standing answers
  // speak the reason instead of holding the key silently.
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  function save() {
    setError(false);
    const trimmed = title.trim();
    const settle = { onSuccess: onClose, onError: () => setError(true) };
    if (scene === null) {
      updateChapter.mutate({ chapterId: chapter.id, title: trimmed }, settle);
    } else {
      // The labels are present-and-nullable: an empty input clears to null
      // (the honest unset), a non-empty one rides trimmed. The body stays
      // the autosave's — never a field this door carries.
      updateScene.mutate(
        {
          sceneId: scene.id,
          chapterId: chapter.id,
          changes: {
            title: trimmed,
            setting: setting.trim() === "" ? null : setting.trim(),
            story_time: storyTime.trim() === "" ? null : storyTime.trim(),
          },
        },
        settle,
      );
    }
  }

  // The shared Dialog shell (Issue #1397 Task 8): the bespoke panel
  // face verbatim plus the sanctioned overscroll gain; the Dialog cross
  // carries the bespoke string and the busy/dirty hold, the dirty rule
  // holds the scrim, and the refusal speaks on Escape. The footer pair
  // rides the shared Button at sm (measured bespoke row 31.04px -> the
  // h-8 rung, §3(a)) — the save's busy word swaps through busyLabel.
  return (
    <Dialog
      title={t(scene === null ? "writing.workspace.crud.editChapterTitle" : "writing.workspace.crud.editSceneTitle")}
      headingId={headingId}
      headingClassName={`${SERIF} text-body font-semibold text-foreground`}
      closeLabel={t("writing.workspace.crud.close")}
      closeDisabled={busy || dirty}
      crossClassName={`rounded-[var(--radius-sm)] p-0.5 text-muted transition-colors hover:text-foreground ${FOCUS} ${busy || dirty ? "cursor-not-allowed opacity-50" : ""}`}
      panelClassName="w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]"
      scrimDismiss={!busy && !dirty}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      openerId={openerId}
      onClose={onClose}
      initialFocusRef={titleRef}
    >
        <Field
          label={t("writing.workspace.crud.titleLabel")}
          value={title}
          onChange={setTitle}
          inputRef={titleRef}
        />
        {scene !== null && (
          <>
            <Field label={t("writing.workspace.crud.settingLabel")} value={setting} onChange={setSetting} />
            <Field label={t("writing.workspace.crud.storyTimeLabel")} value={storyTime} onChange={setStoryTime} />
            <p className="text-eyebrow leading-snug text-muted">{t("writing.workspace.crud.labelsHint")}</p>
          </>
        )}
        {error && <ErrorLine message={t("writing.workspace.crud.error")} onRetry={save} />}
        <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
          <Button variant="secondary" size="sm" disabled={busy} onClick={onClose}>
            {t("writing.workspace.crud.cancel")}
          </Button>
          <Button variant="primary" size="sm" busy={busy} busyLabel={t("writing.workspace.crud.busy")} onClick={save}>
            {t("writing.workspace.crud.save")}
          </Button>
        </div>
    </Dialog>
  );
}

export type DeleteTarget =
  | { kind: "chapter"; chapter: Chapter }
  | { kind: "scene"; entry: SceneEntry };

/** The delete confirm — the loss named before it happens, the safe answer
 *  first, the consequence on the destructive control (Kachel 10's calm). */
export function DeleteTreeDialog({
  novelId,
  target,
  openerId,
  onClose,
  onDeleted,
}: {
  novelId: string;
  target: DeleteTarget;
  openerId: string;
  onClose: () => void;
  /** The write landed: the page moves the selection and drops a dead
   *  scene's draft before the dialog closes. */
  onDeleted: () => void;
}) {
  const t = useTranslation();
  const chapter = target.kind === "chapter" ? target.chapter : target.entry.chapter;
  const scene = target.kind === "scene" ? target.entry.scene : null;
  const [error, setError] = useState(false);
  const deleteChapter = useDeleteChapter(novelId);
  const deleteScene = useDeleteScene(novelId);
  const busy = deleteChapter.isPending || deleteScene.isPending;

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  const name =
    scene === null
      ? sceneTitle(chapter.title, t("writing.workspace.untitledChapter"))
      : sceneTitle(scene.title, t("writing.workspace.untitledScene"));

  // A running delete outranks Escape with its own sentence (#1024).
  const escapeRefusal = useEscapeRefusal(busy, false);

  function confirm() {
    setError(false);
    const settle = {
      onSuccess: () => {
        onDeleted();
        onClose();
      },
      onError: () => setError(true),
    };
    if (scene === null) deleteChapter.mutate(chapter.id, settle);
    else deleteScene.mutate({ sceneId: scene.id, chapterId: chapter.id }, settle);
  }

  // The shared Dialog shell (Issue #1397 Task 8): the bespoke panel
  // face verbatim plus the sanctioned overscroll gain, the danger
  // roundel above the heading/body group, no cross, and no scrim answer
  // as bespoke. The footer pair rides the shared Button at sm (the same
  // measured row as the edit pair, §3(a)): the safe answer keeps the
  // primary face it always wore, the destructive answer goes destructive
  // with its busy word through busyLabel.
  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
            {t(scene === null ? "writing.workspace.crud.deleteChapterTitle" : "writing.workspace.crud.deleteSceneTitle")}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {scene === null
              ? t("writing.workspace.crud.deleteChapterBody", { title: name, count: chapter.scene_count })
              : t("writing.workspace.crud.deleteSceneBody", { title: name })}
          </p>
        </div>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={
        <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger">
          <Icon name="trash" size={17} />
        </div>
      }
      closeLabel={t("writing.workspace.crud.close")}
      showCloseButton={false}
      panelClassName="w-full max-w-xs space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]"
      role="alertdialog"
      scrimDismiss={false}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      openerId={openerId}
      onClose={onClose}
      initialFocusRef={cancelRef}
    >
        {error && <ErrorLine message={t("writing.workspace.crud.deleteError")} onRetry={confirm} />}
        <div className="flex items-center justify-center gap-2 pt-1">
          <Button variant="primary" size="sm" ref={cancelRef} disabled={busy} onClick={onClose}>
            {t("writing.workspace.crud.cancel")}
          </Button>
          <Button
            variant="destructive"
            size="sm"
            busy={busy}
            busyLabel={t("writing.workspace.crud.deleteBusy")}
            title={t(scene === null ? "writing.workspace.crud.deleteChapterNote" : "writing.workspace.crud.deleteSceneNote")}
            onClick={confirm}
          >
            {t("writing.workspace.crud.deleteConfirm")}
          </Button>
        </div>
    </Dialog>
  );
}
