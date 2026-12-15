/**
 * The storyboard confirm dialogs, split out of storyboardDialogs.tsx:
 * discard-draft and remove-scene.
 */

import { useId, useRef } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { type SceneDraft } from "./planningQuery";
import { Icon } from "@shell/ui/icons";
import { FOCUS } from "@shell/ui/card";
import { Dialog } from "@shell/ui/dialog";
import { CONFIRM_PANEL, FORM_HEADING_CLASS } from "./storyboardPrimitives";


// --- The dirty-copy discard guard -------------------------------------------

/**
 * The chapter-switch guard over a dirty working copy (the review's
 * Important fix): leaving the chapter through a card asks before the copy
 * folds — the same destructive calm the scene remove speaks. Confirming
 * folds the copy into the new chapter's clean rows; cancelling keeps the
 * copy and the chapter it belongs to. The scrim does not dismiss; focus
 * lands on the safe answer.
 */
export function DiscardDraftDialog({
  chapterTitle,
  openerId,
  onCancel,
  onDiscard,
}: {
  chapterTitle: string;
  openerId: string;
  /** The safe answer: the guard stands down, the copy keeps standing. */
  onCancel: () => void;
  /** The writer named the loss: the switch proceeds and the copy folds. */
  onDiscard: () => void;
}) {
  const t = useTranslation();
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={FORM_HEADING_CLASS}>
            {t("planning.storyboard.discardDraftTitle")}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {t("planning.storyboard.discardDraftBody", { title: chapterTitle })}
          </p>
        </div>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={
        <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-warning/40 bg-warning/10 text-warning">
          <Icon name="warning" size={17} />
        </div>
      }
      showCloseButton={false}
      closeLabel={t("planning.crud.close")}
      role="alertdialog"
      openerId={openerId}
      onClose={onCancel}
      scrimDismiss={false}
      initialFocusRef={cancelRef}
      scrimTestId="modal-scrim-discard-draft"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
    >
      <div className="flex items-center justify-center gap-2 pt-1">
        <button
          type="button"
          ref={cancelRef}
          onClick={onCancel}
          className={`rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS}`}
        >
          {t("planning.crud.cancel")}
        </button>
        <button
          type="button"
          onClick={onDiscard}
          title={t("planning.storyboard.discardDraftTitle")}
          className={`rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
        >
          {t("planning.storyboard.discardDraftConfirm")}
        </button>
      </div>
    </Dialog>
  );
}


// --- The scene remove -------------------------------------------------------

/** The display title a scene carries on the dock: a linked row's
 *  manuscript title when the caller supplies it, else the plan's own — or
 *  the placeholder an untitled scene reads. The confirm names the row it
 *  takes, never an empty string. Display only; the draft keeps the plan's
 *  title. */
export function sceneDisplayTitle(
  t: ReturnType<typeof useTranslation>,
  scene: SceneDraft,
  manuscriptTitle?: string,
): string {
  const title = manuscriptTitle ?? scene.title;
  return title.trim() === "" ? t("planning.storyboard.untitledScene") : title;
}


/**
 * The scene remove: the destructive calm over the working copy — the row
 * leaves the copy (and with it the next PUT's body, where an absent id is
 * the delete), nothing written yet. The scrim does not dismiss; focus
 * lands on the safe answer.
 */
export function RemoveSceneDialog({
  scene,
  manuscriptTitle,
  openerId,
  onCancel,
  onRemoved,
}: {
  scene: SceneDraft;
  /** The written scene's title a linked row displays; display only. */
  manuscriptTitle?: string;
  openerId: string;
  onCancel: () => void;
  onRemoved: () => void;
}) {
  const t = useTranslation();
  const displayTitle = sceneDisplayTitle(t, scene, manuscriptTitle);
  // A linked plan sheds only its plan row; the written scene survives as
  // unplanned, so the copy must not say the scene vanishes.
  const linked = scene.scene_id !== null;
  const titleKey = linked
    ? "planning.storyboard.deleteLinkedPlanTitle"
    : "planning.storyboard.deleteSceneTitle";
  const bodyKey = linked
    ? "planning.storyboard.deleteLinkedPlanBody"
    : "planning.storyboard.deleteSceneBody";
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={FORM_HEADING_CLASS}>
            {t(titleKey)}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {t(bodyKey, { title: displayTitle })}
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
      showCloseButton={false}
      closeLabel={t("planning.crud.close")}
      role="alertdialog"
      openerId={openerId}
      onClose={onCancel}
      scrimDismiss={false}
      initialFocusRef={cancelRef}
      scrimTestId="modal-scrim-scene-remove"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
    >
      <div className="flex items-center justify-center gap-2 pt-1">
        <button
          type="button"
          ref={cancelRef}
          onClick={onCancel}
          className={`rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS}`}
        >
          {t("planning.crud.cancel")}
        </button>
        <button
          type="button"
          onClick={onRemoved}
          title={t(titleKey)}
          className={`rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
        >
          {t("planning.storyboard.deleteSceneConfirm")}
        </button>
      </div>
    </Dialog>
  );
}
