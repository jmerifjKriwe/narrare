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
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import {
  CONFIRM_PANEL,
  DATE_MAX,
  FORM_PANEL,
  INPUT,
  SERIF,
  TITLE_MAX,
  ChapterOptions,
  ConfirmBadge,
  ConfirmFooter,
  ErrorLine,
  FormFooter,
  FormHeader,
  Modal,
  NamesEditor,
  ValidationLine,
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
    <Modal
      openerId={openerId}
      role="dialog"
      headingId={headingId}
      onDismiss={() => {
        if (!busy && !dirty) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      focusRef={titleRef}
      panelClassName={FORM_PANEL}
      backdropTestId="modal-scrim-create-event"
      {...(survivorFocusId !== undefined ? { survivorFocusId } : {})}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      <FormHeader headingId={headingId} title={t("planning.crud.createTitle")} busy={busy} dirty={dirty} onClose={onClose} />
      <EventFields form={form} onChange={(patch) => setForm((previous) => ({ ...previous, ...patch }))} chapters={chapters} titleRef={titleRef} />
      {attempted && form.title.trim() === "" && <ValidationLine message={t("planning.crud.titleRequired")} />}
      {attempted && positionInvalid && <ValidationLine message={t("planning.crud.positionInteger")} />}
      {error && <ErrorLine message={t("planning.crud.error")} onRetry={save} />}
      <FormFooter busy={busy} saveLabel={t("planning.crud.save")} onClose={onClose} onSave={save} />
    </Modal>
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
    <Modal
      openerId={openerId}
      role="dialog"
      headingId={headingId}
      onDismiss={() => {
        if (!busy && !dirty && !suspended) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      focusRef={titleRef}
      panelClassName={FORM_PANEL}
      backdropTestId="modal-scrim-edit-event"
      suspended={suspended}
      {...(survivorFocusId !== undefined ? { survivorFocusId } : {})}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      <FormHeader headingId={headingId} title={t("planning.crud.editTitle")} busy={busy} dirty={dirty} onClose={onClose} />
      <EventFields form={form} onChange={(patch) => setForm((previous) => ({ ...previous, ...patch }))} chapters={chapters} titleRef={titleRef} />
      {attempted && form.title.trim() === "" && <ValidationLine message={t("planning.crud.titleRequired")} />}
      {attempted && positionInvalid && <ValidationLine message={t("planning.crud.positionInteger")} />}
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
    </Modal>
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
}: {
  form: EventFormState;
  onChange: (patch: Partial<EventFormState>) => void;
  chapters: readonly Chapter[];
  titleRef: RefObject<HTMLInputElement | null>;
}) {
  const t = useTranslation();
  return (
    <>
      <div>
        <label htmlFor="event-title" className="mb-1 block text-meta font-medium text-foreground">
          {t("planning.crud.titleLabel")}
        </label>
        <input
          id="event-title"
          ref={titleRef}
          type="text"
          value={form.title}
          maxLength={TITLE_MAX}
          onChange={(event) => onChange({ title: event.target.value })}
          className={`${INPUT} font-semibold ${FOCUS}`}
        />
      </div>
      <div>
        <label htmlFor="event-date" className="mb-1 block text-meta font-medium text-foreground">
          {t("planning.crud.dateLabel")}
        </label>
        <input
          id="event-date"
          type="text"
          value={form.dateLabel}
          maxLength={DATE_MAX}
          onChange={(event) => onChange({ dateLabel: event.target.value })}
          className={`${INPUT} font-mono text-meta ${FOCUS}`}
        />
        <p className="mt-0.5 text-[11px] leading-snug text-muted">{t("planning.crud.dateHint")}</p>
      </div>
      <div>
        <label htmlFor="event-description" className="mb-1 block text-meta font-medium text-foreground">
          {t("planning.crud.descriptionLabel")}
        </label>
        <textarea
          id="event-description"
          rows={3}
          value={form.description}
          onChange={(event) => onChange({ description: event.target.value })}
          className={`${INPUT} resize-y leading-relaxed ${FOCUS}`}
        />
      </div>
      <div>
        <label htmlFor="event-chapter" className="mb-1 block text-meta font-medium text-foreground">
          {t("planning.crud.chapterLabel")}
        </label>
        <select
          id="event-chapter"
          value={form.chapterId}
          onChange={(event) => onChange({ chapterId: event.target.value })}
          className={`${INPUT} ${FOCUS}`}
        >
          <ChapterOptions chapters={chapters} />
        </select>
      </div>
      <div>
        <span className="mb-1 block text-meta font-medium text-foreground">{t("planning.crud.namesLabel")}</span>
        <NamesEditor
          names={form.names}
          draft={form.namesDraft}
          onDraftChange={(namesDraft) => onChange({ namesDraft })}
          onChange={(names) => onChange({ names })}
        />
      </div>
      <div>
        <label htmlFor="event-position" className="mb-1 block text-meta font-medium text-foreground">
          {t("planning.crud.positionLabel")}
        </label>
        <input
          id="event-position"
          type="number"
          step={1}
          value={form.positionInput}
          onChange={(event) => onChange({ positionInput: event.target.value })}
          className={`${INPUT} font-mono text-meta ${FOCUS}`}
        />
        <p className="mt-0.5 text-[11px] leading-snug text-muted">{t("planning.crud.positionHint")}</p>
      </div>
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
    <Modal
      openerId={openerId}
      role="alertdialog"
      headingId={headingId}
      bodyId={bodyId}
      onDismiss={() => {
        if (!busy) onCancel();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss={false}
      focusRef={cancelRef}
      panelClassName={CONFIRM_PANEL}
      backdropTestId="modal-scrim-delete-event"
      survivorFocusId={fallbackFocusId}
      {...(retiredRef !== undefined ? { retiredRef } : {})}
    >
      <ConfirmBadge icon="trash" />
      <div>
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("planning.crud.deleteTitle")}
        </h2>
        <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
          {t("planning.crud.deleteBody", { title: event.title })}
        </p>
      </div>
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
    </Modal>
  );
}
