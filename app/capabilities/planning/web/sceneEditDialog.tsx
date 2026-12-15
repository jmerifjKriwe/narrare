/**
 * The scene edit dialog and its beats editor, split out of
 * storyboardDialogs.tsx.
 */

import { useId, useRef, useState } from "react";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { type SceneDraft } from "./planningQuery";
import { FOCUS } from "@shell/ui/card";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";
import { Icon } from "@shell/ui/icons";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Dialog } from "@shell/ui/dialog";
import { FORM_HEADING_CLASS, FORM_PANEL, SCENE_STATUSES, TITLE_MAX, formCrossClassName } from "./storyboardPrimitives";


// --- The scene edit ---------------------------------------------------------

/** The beats editor (the names box's pattern): the input commits one beat
 *  on Enter, a comma or a blur, and each beat carries its own remove
 *  control — by ROW, so two equal strings keep their twins (the server's
 *  rows may carry doubles; only this editor's commit refuses new ones).
 *  A beat already standing is not doubled; an empty trim commits
 *  nothing. */
function BeatsEditor({
  beats,
  onChange,
}: {
  beats: readonly string[];
  onChange: (beats: string[]) => void;
}) {
  const t = useTranslation();
  const [draft, setDraft] = useState("");

  function commit() {
    const beat = draft.trim();
    setDraft("");
    if (beat === "" || beats.includes(beat)) return;
    onChange([...beats, beat]);
  }

  return (
    <div>
      <div className="flex flex-col gap-1 pb-1">
        {beats.map((beat, at) => (
          <span
            key={`${at}-${beat}`}
            className="flex items-center gap-1.5 rounded-[var(--radius-control)] bg-surface-container px-2 py-0.5 text-meta text-foreground"
          >
            <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary/60" />
            <span className="flex-1">{beat}</span>
            <button
              type="button"
              aria-label={t("planning.crud.removeName", { name: beat })}
              onClick={() => onChange(beats.filter((_, index) => index !== at))}
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-control)] text-muted transition-colors hover:text-danger ${FOCUS}`}
            >
              <Icon name="cross" size={12} />
            </button>
          </span>
        ))}
      </div>
      <Input
        type="text"
        value={draft}
        aria-label={t("planning.storyboard.beats")}
        hint={t("planning.storyboard.beatsHint")}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === ",") {
            event.preventDefault();
            commit();
          }
        }}
        onBlur={commit}
      />
    </div>
  );
}


/** The scene form's fields: the state a fresh scene seeds empty and an
 *  edit prefills from the working copy's row. */
interface SceneFormState {
  title: string;
  purpose: string;
  conflict: string;
  resolution: string;
  beats: string[];
  status: string;
}


/**
 * The scene edit: the drill-in's working-copy editor. Saving applies the
 * answers into the copy — the aggregate PUT stays the dock's own save, so
 * the dialog never writes and never guards a version it cannot see. The
 * title's emptiness is honest (the dock shows its own placeholder); the
 * status select offers the lifecycle's three states only.
 */
export function SceneEditDialog({
  scene,
  titleLocked,
  manuscriptTitle,
  openerId,
  onClose,
  onApply,
}: {
  scene: SceneDraft;
  /** A linked row's title is the manuscript scene's: it is shown, never
   *  edited here — the plan's own title is not the entry's title. */
  titleLocked: boolean;
  /** The written scene's title the locked field displays. Display only: the
   *  form's own title stays the plan's and is what `onApply` returns, so a
   *  save never writes the manuscript title into the plan. */
  manuscriptTitle?: string;
  openerId: string;
  onClose: () => void;
  /** The answers land in the dock's working copy. */
  onApply: (fields: SceneFormState) => void;
}) {
  const t = useTranslation();
  const [form, setForm] = useState<SceneFormState>({
    title: scene.title,
    purpose: scene.purpose,
    conflict: scene.conflict,
    resolution: scene.resolution,
    beats: [...scene.beats],
    status: scene.status,
  });
  const dirty =
    form.title !== scene.title ||
    form.purpose !== scene.purpose ||
    form.conflict !== scene.conflict ||
    form.resolution !== scene.resolution ||
    form.beats.join("\u0000") !== scene.beats.join("\u0000") ||
    form.status !== scene.status;
  const escapeRefusal = useEscapeRefusal(false, dirty);

  const titleRef = useRef<HTMLInputElement | null>(null);
  const purposeRef = useRef<HTMLTextAreaElement | null>(null);
  const headingId = useId();
  const suffix = useId();
  // The locked field reads the manuscript's title; `form.title` remains the
  // plan's own and is what the apply hands back unchanged.
  const shownLockedTitle = manuscriptTitle ?? scene.title;
  const lockedTitle =
    shownLockedTitle.trim() === "" ? t("planning.storyboard.untitledScene") : shownLockedTitle;

  return (
    <Dialog
      title={t("planning.storyboard.editScene")}
      headingId={headingId}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("planning.crud.close")}
      closeDisabled={dirty}
      crossClassName={formCrossClassName(dirty)}
      openerId={openerId}
      onClose={() => {
        if (!dirty) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      initialFocusRef={titleLocked ? purposeRef : titleRef}
      scrimTestId="modal-scrim-scene-edit"
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
    >
      <div>
        {titleLocked ? (
          <>
            <span className="mb-1 block text-meta font-medium text-foreground">
              {t("planning.storyboard.sceneTitleField")}
            </span>
            <p
              data-testid="scene-title-locked"
              className="rounded-[var(--radius-sm)] border border-rule bg-surface-container-low px-2.5 py-1.5 text-body font-semibold text-foreground"
            >
              {lockedTitle}
            </p>
          </>
        ) : (
          <>
            <Input
              id={`scene-title-${suffix}`}
              ref={(el) => {
                titleRef.current = el instanceof HTMLInputElement ? el : null;
              }}
              type="text"
              label={t("planning.storyboard.sceneTitleField")}
              hint={t("planning.storyboard.sceneTitleHint")}
              value={form.title}
              maxLength={TITLE_MAX}
              onChange={(event) => setForm((previous) => ({ ...previous, title: event.target.value }))}
              className="font-semibold"
            />
          </>
        )}
      </div>
      <Input
        multiline
        id={`scene-purpose-${suffix}`}
        ref={(el) => {
          purposeRef.current = el instanceof HTMLTextAreaElement ? el : null;
        }}
        rows={2}
        label={t("planning.storyboard.purpose")}
        value={form.purpose}
        onChange={(event) => setForm((previous) => ({ ...previous, purpose: event.target.value }))}
        className="resize-y leading-relaxed"
      />
      <Input
        multiline
        id={`scene-conflict-${suffix}`}
        rows={2}
        label={t("planning.storyboard.conflict")}
        value={form.conflict}
        onChange={(event) => setForm((previous) => ({ ...previous, conflict: event.target.value }))}
        className="resize-y leading-relaxed"
      />
      <Input
        multiline
        id={`scene-resolution-${suffix}`}
        rows={2}
        label={t("planning.storyboard.resolutionField")}
        value={form.resolution}
        onChange={(event) => setForm((previous) => ({ ...previous, resolution: event.target.value }))}
        className="resize-y leading-relaxed"
      />
      <Select
        id={`scene-status-${suffix}`}
        label={t("planning.storyboard.statusLabel")}
        value={form.status}
        options={SCENE_STATUSES.map((status) => ({
          value: status,
          label: t(`planning.sceneStatus.${status}` as MessageKey),
        }))}
        onChange={(status) => setForm((previous) => ({ ...previous, status }))}
      />
      <div>
        <span className="mb-1 block text-meta font-medium text-foreground">{t("planning.storyboard.beats")}</span>
        <BeatsEditor beats={form.beats} onChange={(beats) => setForm((previous) => ({ ...previous, beats }))} />
      </div>
      <div className="flex items-center justify-end gap-2 border-t border-rule pt-3">
        <button
          type="button"
          onClick={onClose}
          className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS}`}
        >
          {t("planning.crud.cancel")}
        </button>
        <button
          type="button"
          onClick={() => {
            onApply({ ...form, title: form.title, beats: [...form.beats] });
            onClose();
          }}
          className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS}`}
        >
          {t("planning.crud.saveChanges")}
        </button>
      </div>
    </Dialog>
  );
}
