/**
 * The timeline event dialogs, split out of timelineDialogs.tsx: create,
 * edit and delete over the primitives and the shared form state.
 */

import { useId, useRef, useState, type RefObject } from "react";
import type { Chapter, TimelineEvent } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import {
  useCreateTimelineEvent,
  useDeleteTimelineEvent,
  useUpdateTimelineEvent,
} from "./planningQuery";
import { FOCUS } from "@shell/ui/card";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Dialog } from "@shell/ui/dialog";
import {
  CONFIRM_PANEL,
  DATE_MAX,
  FORM_HEADING_CLASS,
  FORM_PANEL,
  TITLE_MAX,
  ConfirmBadge,
  ConfirmFooter,
  ErrorLine,
  FormFooter,
  NamesEditor,
  formCrossClassName,
} from "./timelinePrimitives";
import type { EventFormState } from "./eventForm";
import { committedNames, eventChanges, eventFormState, parsePosition } from "./eventForm";


// --- The event create ------------------------------------------------------

export function CreateEventDialog({
  novelId,
  chapters,
  openerId,
  onClose,
  survivorFocusId,
  retiredRef,
}: {
  novelId: string;
  chapters: readonly Chapter[];
  openerId: string;
  onClose: () => void;
  /** The switch-close path's survivor landing: the create's openers are
   *  page chrome (the header door always stands), but the board-anchored
   *  ones leave the DOM behind the loading face — a close that retired
   *  the opener lands on the survivor instead. */
  survivorFocusId?: string;
  retiredRef?: RefObject<boolean>;
}) {
  const t = useTranslation();
  const [form, setForm] = useState<EventFormState>(() => eventFormState(null));
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState(false);
  const create = useCreateTimelineEvent(novelId);
  const busy = create.isPending;
  const dirty =
    form.title !== "" || form.dateLabel !== "" || form.description !== "" ||
    form.chapterId !== "" || form.positionInput !== "" || form.names.length > 0 ||
    form.namesDraft.trim() !== "";
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  const titleRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();

  const positionText = form.positionInput.trim();
  const positionInvalid = positionText !== "" && parsePosition(positionText) === null;

  function save() {
    setError(false);
    setAttempted(true);
    if (form.title.trim() === "" || positionInvalid) return;
    create.mutate(
      {
        title: form.title.trim(),
        description: form.description,
        date_label: form.dateLabel,
        // The names cross the wire with any pending draft committed — the
        // save itself is a commit, exactly as Enter, comma and blur are.
        character_names: committedNames(form),
        chapter_id: form.chapterId === "" ? null : form.chapterId,
        position: parsePosition(positionText),
      },
      { onSuccess: onClose, onError: () => setError(true) },
    );
  }

  return (
    <Dialog
      title={t("planning.crud.createTitle")}
      headingId={headingId}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("planning.crud.close")}
      closeDisabled={busy || dirty}
      crossClassName={formCrossClassName(busy || dirty)}
      openerId={openerId}
      onClose={() => {
        if (!busy && !dirty) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      initialFocusRef={titleRef}
      scrimTestId="modal-scrim-create-event"
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
      {...(survivorFocusId !== undefined ? { survivorFocusId } : {})}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      <EventFields
        form={form}
        onChange={(patch) => setForm((previous) => ({ ...previous, ...patch }))}
        chapters={chapters}
        titleRef={titleRef}
        titleError={attempted && form.title.trim() === "" ? t("planning.crud.titleRequired") : undefined}
        positionError={attempted && positionInvalid ? t("planning.crud.positionInteger") : undefined}
      />
      {error && <ErrorLine message={t("planning.crud.error")} onRetry={save} />}
      <FormFooter busy={busy} saveLabel={t("planning.crud.save")} onClose={onClose} onSave={save} />
    </Dialog>
  );
}


// --- The event edit --------------------------------------------------------

export function EditEventDialog({
  event,
  chapters,
  openerId,
  onClose,
  onRemove,
  suspended = false,
  survivorFocusId,
  retiredRef,
}: {
  event: TimelineEvent;
  chapters: readonly Chapter[];
  openerId: string;
  onClose: () => void;
  /** The destructive hand-off: the page opens the confirm. */
  onRemove: (event: TimelineEvent) => void;
  /** The confirm stands over this form: it keeps its state and waits. */
  suspended?: boolean;
  /** The destructive path's survivor landing: when the page's confirm
   *  retired the opener (retiredRef), this edit's own focus-return lands
   *  on the survivor instead — the landing never depends on which
   *  sibling modal's cleanup runs last. */
  survivorFocusId?: string;
  retiredRef?: RefObject<boolean>;
}) {
  const t = useTranslation();
  const [form, setForm] = useState<EventFormState>(() => eventFormState(event));
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState(false);
  const update = useUpdateTimelineEvent(event.novel_id);
  const busy = update.isPending;
  // The draft never crosses the wire (eventChanges ignores it), but it
  // holds the close paths: an answer in progress is a dirty form.
  const dirty = Object.keys(eventChanges(event, form)).length > 0 || form.namesDraft.trim() !== "";
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  const titleRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();

  const positionText = form.positionInput.trim();
  const positionInvalid = positionText !== "" && parsePosition(positionText) === null;

  function save() {
    setError(false);
    setAttempted(true);
    if (form.title.trim() === "" || positionInvalid) return;
    update.mutate(
      // The names cross the wire with any pending draft committed — the
      // save itself is a commit, exactly as Enter, comma and blur are.
      { eventId: event.id, changes: eventChanges(event, { ...form, names: committedNames(form) }) },
      { onSuccess: onClose, onError: () => setError(true) },
    );
  }

  return (
    <Dialog
      title={t("planning.crud.editTitle")}
      headingId={headingId}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("planning.crud.close")}
      closeDisabled={busy || dirty}
      crossClassName={formCrossClassName(busy || dirty)}
      openerId={openerId}
      onClose={() => {
        if (!busy && !dirty && !suspended) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      initialFocusRef={titleRef}
      scrimTestId="modal-scrim-edit-event"
      panelClassName={`${FORM_PANEL} [overscroll-behavior:contain]`}
      suspended={suspended}
      {...(survivorFocusId !== undefined ? { survivorFocusId } : {})}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      <EventFields
        form={form}
        onChange={(patch) => setForm((previous) => ({ ...previous, ...patch }))}
        chapters={chapters}
        titleRef={titleRef}
        titleError={attempted && form.title.trim() === "" ? t("planning.crud.titleRequired") : undefined}
        positionError={attempted && positionInvalid ? t("planning.crud.positionInteger") : undefined}
      />
      {error && <ErrorLine message={t("planning.crud.error")} onRetry={save} />}
      <FormFooter busy={busy} saveLabel={t("planning.crud.saveChanges")} onClose={onClose} onSave={save} />
      {/* The draft's inspector carries the destructive remove at the form's
          foot; it hands the row to the page, which opens the confirm. Busy
          holds it — a write and a delete must not race. */}
      <button
        type="button"
        disabled={busy}
        onClick={() => onRemove(event)}
        className={`mx-auto block py-1 text-meta text-danger underline-offset-2 transition-colors hover:underline ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
      >
        {t("planning.crud.remove")}
      </button>
    </Dialog>
  );
}


// --- The shared fields -----------------------------------------------------

/** The row's real fields in the draft's order: title, free-text date with
 *  its hint, description, the chapter select, the names chips, the manual
 *  position with its hint. */
function EventFields({
  form,
  onChange,
  chapters,
  titleRef,
  titleError,
  positionError,
}: {
  form: EventFormState;
  onChange: (patch: Partial<EventFormState>) => void;
  chapters: readonly Chapter[];
  titleRef: RefObject<HTMLInputElement | null>;
  titleError: string | undefined;
  positionError: string | undefined;
}) {
  const t = useTranslation();
  return (
    <>
      <Input
        id="event-title"
        ref={(el) => {
          titleRef.current = el instanceof HTMLInputElement ? el : null;
        }}
        type="text"
        label={t("planning.crud.titleLabel")}
        {...(titleError !== undefined ? { error: titleError } : {})}
        value={form.title}
        maxLength={TITLE_MAX}
        onChange={(event) => onChange({ title: event.target.value })}
        className="font-semibold"
      />
      <Input
        id="event-date"
        type="text"
        label={t("planning.crud.dateLabel")}
        hint={t("planning.crud.dateHint")}
        value={form.dateLabel}
        maxLength={DATE_MAX}
        onChange={(event) => onChange({ dateLabel: event.target.value })}
        className="font-mono text-meta"
      />
      <Input
        multiline
        id="event-description"
        rows={3}
        label={t("planning.crud.descriptionLabel")}
        value={form.description}
        onChange={(event) => onChange({ description: event.target.value })}
        className="resize-y leading-relaxed"
      />
      <Select
        id="event-chapter"
        label={t("planning.crud.chapterLabel")}
        value={form.chapterId}
        noneLabel={t("planning.crud.noChapterOption")}
        options={chapters.map((chapter) => ({
          value: chapter.id,
          label: t("planning.crud.chapterOption", {
            position: chapter.position + 1,
            title: chapter.title.trim() === "" ? t("planning.crud.untitledChapter") : chapter.title,
          }),
        }))}
        onChange={(chapterId) => onChange({ chapterId })}
      />
      <div>
        <span className="mb-1 block text-meta font-medium text-foreground">{t("planning.crud.namesLabel")}</span>
        <NamesEditor
          names={form.names}
          draft={form.namesDraft}
          onDraftChange={(namesDraft) => onChange({ namesDraft })}
          onChange={(names) => onChange({ names })}
        />
      </div>
      <Input
        id="event-position"
        type="number"
        step={1}
        label={t("planning.crud.positionLabel")}
        hint={t("planning.crud.positionHint")}
        {...(positionError !== undefined ? { error: positionError } : {})}
        value={form.positionInput}
        onChange={(event) => onChange({ positionInput: event.target.value })}
        className="font-mono text-meta"
      />
    </>
  );
}


// --- The event delete ------------------------------------------------------

export function DeleteEventDialog({
  event,
  novelId,
  openerId,
  onCancel,
  onDeleted,
  fallbackFocusId = "timeline-page",
  retiredRef,
}: {
  event: TimelineEvent;
  novelId: string;
  openerId: string;
  /** The safe answer: the confirm stands, the row stays, focus returns. */
  onCancel: () => void;
  /** The write landed: the page folds whatever pointed at the row. */
  onDeleted: () => void;
  /** The container that survives the delete, for focus when the opener goes. */
  fallbackFocusId?: string;
  /** The page's opener-retirement flag, set before the closing unmount
   *  (delete success or novel switch): the return lands on the survivor
   *  exactly then, never on an opener the close retired. Standalone, the
   *  return keeps the opener. */
  retiredRef?: RefObject<boolean>;
}) {
  const t = useTranslation();
  const [error, setError] = useState(false);
  const remove = useDeleteTimelineEvent(novelId);
  const busy = remove.isPending;
  const escapeRefusal = useEscapeRefusal(busy, false);

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  function confirm() {
    setError(false);
    remove.mutate(event.id, {
      onSuccess: () => onDeleted(),
      onError: () => setError(true),
    });
  }

  return (
    <Dialog
      heading={
        <div>
          <h2 id={headingId} className={FORM_HEADING_CLASS}>
            {t("planning.crud.deleteTitle")}
          </h2>
          <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
            {t("planning.crud.deleteBody", { title: event.title })}
          </p>
        </div>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={<ConfirmBadge icon="trash" />}
      showCloseButton={false}
      closeLabel={t("planning.crud.close")}
      role="alertdialog"
      openerId={openerId}
      onClose={() => {
        if (!busy) onCancel();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss={false}
      initialFocusRef={cancelRef}
      scrimTestId="modal-scrim-delete-event"
      panelClassName={`${CONFIRM_PANEL} [overscroll-behavior:contain]`}
      survivorFocusId={fallbackFocusId}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      {error && <ErrorLine message={t("planning.crud.deleteError")} onRetry={confirm} />}
      <ConfirmFooter
        busy={busy}
        confirmTitle={t("planning.crud.deleteNote")}
        busyLabel={t("planning.crud.deleteBusy")}
        confirmLabel={t("planning.crud.deleteConfirm")}
        onCancel={onCancel}
        onConfirm={confirm}
        cancelRef={cancelRef}
      />
    </Dialog>
  );
}
