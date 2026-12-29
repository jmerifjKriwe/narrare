/**
 * The scratchpad page (2.7, ported from the owner-visible `scratchpad`
 * draft, light and dark): the global home for thoughts that belong to no
 * novel. A filter row (text search, tag, type chips) over the note list,
 * and the editor panel beside it — optional title, type select, free-form
 * tags as one comma field, and the Markdown body with a Write/Preview
 * toggle over the shared renderer. There is no novel or series field,
 * no AI affordance, and no invented chrome: the draft's fictional
 * top-bar badge was never ported. The subbar stands in every state; only
 * the body below it varies. The page reads and writes the real API
 * through this capability's query hooks and imports no other capability
 * (rule 1).
 */
import { useBlocker } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { MarkdownPreview } from "@shell/components/MarkdownPreview";
import type { Note } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { Button } from "@shell/ui/button";
import { FOCUS } from "@shell/ui/card";
import { EmptyState, ErrorLine, ErrorState, LoadingState } from "@shell/ui/feedback";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";
import { SubBar } from "@shell/ui/subBar";

import { DeleteNoteDialog, DiscardNoteDialog } from "./notesDialogs";
import { useCreateNote, useNotes, useUpdateNote } from "./notesQuery";

const NOTE_TYPES = ["idea", "concept", "question", "other"] as const;
type NoteType = (typeof NOTE_TYPES)[number];

const TYPE_FILTERS: readonly ("" | NoteType)[] = ["", ...NOTE_TYPES];

const TYPE_KEYS: Record<NoteType, MessageKey> = {
  idea: "notes.type.idea",
  concept: "notes.type.concept",
  question: "notes.type.question",
  other: "notes.type.other",
};

const FILTER_KEYS: Record<"" | NoteType, MessageKey> = {
  "": "notes.typeAll",
  ...TYPE_KEYS,
};

interface NoteForm {
  title: string;
  noteType: NoteType;
  tagsText: string;
  body: string;
}

function blankForm(): NoteForm {
  return { title: "", noteType: "other", tagsText: "", body: "" };
}

function formFromNote(note: Note): NoteForm {
  return {
    title: note.title ?? "",
    noteType: (NOTE_TYPES as readonly string[]).includes(note.note_type)
      ? (note.note_type as NoteType)
      : "other",
    tagsText: note.tags.join(", "),
    body: note.body,
  };
}

/** The card excerpt: the body's first words with its whitespace folded,
 *  the Markdown syntax left as written — a preview, not a second render. */
function excerpt(body: string): string {
  const folded = body.replace(/\s+/g, " ").trim();
  return folded.length > 180 ? `${folded.slice(0, 180)}…` : folded;
}

/** The comma field's parse: the server normalizes again (trim, lowercase,
 *  dedupe), this only splits what the writer typed. */
function parseTags(text: string): string[] {
  return text
    .split(",")
    .map((tag) => tag.trim())
    .filter((tag) => tag !== "");
}

export function NotesPage() {
  const t = useTranslation();
  const [typeFilter, setTypeFilter] = useState<"" | NoteType>("");
  const [tagText, setTagText] = useState("");
  const [searchText, setSearchText] = useState("");

  const notesQuery = useNotes({
    ...(typeFilter !== "" ? { noteType: typeFilter } : {}),
    ...(tagText.trim() !== "" ? { tag: tagText.trim() } : {}),
    ...(searchText.trim() !== "" ? { text: searchText.trim() } : {}),
  });
  const notes = notesQuery.data ?? [];

  const create = useCreateNote();
  const update = useUpdateNote();
  const saving = create.isPending || update.isPending;

  const [creating, setCreating] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Note | null>(null);
  const [deleting, setDeleting] = useState<Note | null>(null);
  const [pendingSwitch, setPendingSwitch] = useState<
    | { kind: "select"; note: Note; openerId: string }
    | { kind: "new"; openerId: string }
    | null
  >(null);
  const [queuedSelect, setQueuedSelect] = useState<Note | null>(null);
  const [preview, setPreview] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [bodyError, setBodyError] = useState<string | undefined>(undefined);
  const [form, setForm] = useState<NoteForm>(blankForm);

  // Dirty is derived, never stored: the form against the snapshot it was
  // filled from (or against blank while capturing). It guards switches,
  // arms the leave warning, and decides whether a refetched row may
  // reconcile the snapshot (clean) or must leave the typing alone (dirty).
  const snapshotForm = snapshot !== null ? formFromNote(snapshot) : null;
  const dirty = creating
    ? form.title.trim() !== "" ||
      form.noteType !== "other" ||
      form.tagsText.trim() !== "" ||
      form.body.trim() !== ""
    : snapshotForm !== null &&
      (form.title !== snapshotForm.title ||
        form.noteType !== snapshotForm.noteType ||
        form.tagsText !== snapshotForm.tagsText ||
        form.body !== snapshotForm.body);

  // The form follows the selection, never the refetch: resyncing on a new
  // list identity would clobber the writer's typing under a settle. The
  // key carries the snapshot's stamp, so a reconciled (clean) newer row —
  // or a just-saved one — resyncs the form, and nothing else does.
  const formKey = creating
    ? "new"
    : selectedId !== null && snapshot !== null
      ? `${selectedId}@${snapshot.updated_at}`
      : "none";
  const [syncedKey, setSyncedKey] = useState(formKey);
  if (syncedKey !== formKey) {
    setSyncedKey(formKey);
    setPreview(false);
    setSaveError(false);
    setBodyError(undefined);
    setForm(creating || snapshot === null ? blankForm() : formFromNote(snapshot));
  }

  // The list is a trustworthy source only when the last answer succeeded
  // and is not the previous filter's placeholder: after a failed refetch
  // the cache still holds the pre-save rows, and adopting one would roll
  // the editor back over a successful edit (the round-2 H1 finding).
  const listSettledOk =
    notesQuery.isSuccess && !notesQuery.isPlaceholderData && !notesQuery.isFetching;

  // An untouched page opens on the newest note, like the draft's face —
  // but only from a trustworthy list: adopting a row while its query
  // refetches (or after it failed) would open the cached (stale) version
  // and blind-save over the fresh one (the H1 stale-snapshot shape).
  useEffect(() => {
    if (!creating && selectedId === null && listSettledOk && notes[0] !== undefined) {
      const first = notes[0];
      setSelectedId(first.id);
      setSnapshot(first);
    }
  }, [creating, listSettledOk, notes, selectedId]);

  // A clean editor reconciles with the refreshed row: if the server's
  // version moved (another tab, a settle after a save), the snapshot —
  // and through formKey the form — follows it. A dirty editor is never
  // clobbered; its writer's text wins until they save or discard.
  useEffect(() => {
    // A trustworthy list only, and only forward: during the invalidate
    // refetch after a save the list still carries the pre-save row, and a
    // failed refetch keeps it cached indefinitely — reconciling against
    // either would roll the just-saved snapshot back, and the form reset
    // would then let the next save overwrite the successful edit (the
    // round-2 H1 finding). A row is never adopted over a newer snapshot.
    if (creating || snapshot === null || dirty || !listSettledOk) return;
    const fresh = notes.find((note) => note.id === snapshot.id);
    if (
      fresh !== undefined &&
      new Date(fresh.updated_at).getTime() > new Date(snapshot.updated_at).getTime()
    ) {
      setSnapshot(fresh);
    }
  }, [creating, dirty, listSettledOk, notes, snapshot]);

  // The route-leave guard: any navigation away (rail door, back button)
  // with a dirty editor asks first, and the browser's own beforeunload
  // rides along for a refresh — the storyboard/workspace blocker shape.
  // The blocker reads dirtiness through a ref so its callbacks stay stable.
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  // Never disabled: the guard (and its beforeunload) must hold while the
  // delete confirm stands too, or Back/refresh could discard the edits
  // before the writer decided. The dialogs serialize instead: the leave
  // dialog renders only once the delete confirm is gone (round-2 M).
  const blocker = useBlocker({
    shouldBlockFn: () => dirtyRef.current,
    enableBeforeUnload: () => dirtyRef.current,
    withResolver: true,
  });
  // The delete dialog binds its callbacks at click time, so a leave held
  // while the DELETE flies would read a stale idle state; the ref is the
  // live blocker (review round 2, low).
  const blockerRef = useRef(blocker);
  blockerRef.current = blocker;

  const filtered =
    typeFilter !== "" || tagText.trim() !== "" || searchText.trim() !== "";
  const pending = notesQuery.isPending;
  const failed = notesQuery.isError;

  function startNew() {
    setQueuedSelect(null);
    setCreating(true);
    setSelectedId(null);
    setSnapshot(null);
    window.setTimeout(() => document.getElementById("note-body")?.focus(), 0);
  }

  function select(note: Note) {
    setQueuedSelect(null);
    setCreating(false);
    setSelectedId(note.id);
    setSnapshot(note);
  }

  // Switching away from a dirty editor asks first — the draft exists only
  // in this form state, so an unguarded switch silently discards writing.
  // A click during a refetch queues instead of adopting the placeholder
  // row: it applies, through the same guard, once the data settles.
  function requestSelect(note: Note) {
    if (!creating && note.id === selectedId) {
      setQueuedSelect(null);
      return;
    }
    if (notesQuery.isFetching) {
      setQueuedSelect(note);
      return;
    }
    if (dirty) {
      setPendingSwitch({
        kind: "select",
        note,
        openerId: `note-card-btn-${note.id}`,
      });
      return;
    }
    select(note);
  }

  function requestNew(openerId: string) {
    if (creating) return;
    if (dirty) {
      setPendingSwitch({ kind: "new", openerId });
      return;
    }
    startNew();
  }

  function performSwitch() {
    if (pendingSwitch === null) return;
    if (pendingSwitch.kind === "new") startNew();
    else select(pendingSwitch.note);
    setPendingSwitch(null);
    // A held route leave asked for the same loss; release it — the next
    // leave from the folded editor walks clean (the storyboard rule).
    if (blocker.status === "blocked") blocker.reset();
  }

  // A queued select applies once the refetch settles, through the guard.
  // biome-ignore lint/correctness/useExhaustiveDependencies: requestSelect reads live render state (dirty, selection, fetching) on purpose — the queue must apply through the current guard, never a stale closure.
  useEffect(() => {
    if (queuedSelect === null) return;
    if (notesQuery.isError) {
      // A failed refresh leaves only cached rows: the queued intent is
      // dropped rather than opening stale text.
      setQueuedSelect(null);
      return;
    }
    if (!listSettledOk) return;
    const queued = queuedSelect;
    setQueuedSelect(null);
    // Resolve against the settled list: the queued row is a placeholder
    // snapshot from during the fetch, and a row the settled list no
    // longer holds (filtered away, deleted) drops the queued intent
    // instead of opening stale text.
    const fresh = notes.find((note) => note.id === queued.id);
    if (fresh !== undefined) requestSelect(fresh);
  }, [listSettledOk, notes, notesQuery.isError, queuedSelect]);

  function save() {
    setSaveError(false);
    if (form.body.trim() === "") {
      // Show the refusal where it can be fixed: back to Write, focused.
      setBodyError(t("notes.bodyRequired"));
      setPreview(false);
      window.setTimeout(() => document.getElementById("note-body")?.focus(), 0);
      return;
    }
    setBodyError(undefined);
    const fields = {
      title: form.title.trim() === "" ? null : form.title.trim(),
      note_type: form.noteType,
      body: form.body,
      tags: parseTags(form.tagsText),
    };
    // Resync from the saved row when the form is still what was submitted
    // (a no-op save can leave updated_at unchanged, which would otherwise
    // leave the editor falsely dirty against the normalized server row);
    // typing that landed during the flight is never clobbered.
    const submittedForm = form;
    const resyncIfUntouched = (prev: NoteForm, note: Note): NoteForm =>
      prev === submittedForm ? formFromNote(note) : prev;
    if (creating) {
      create.mutate(fields, {
        onSuccess: (note) => {
          setCreating(false);
          setSelectedId(note.id);
          setSnapshot(note);
          setForm((prev) => resyncIfUntouched(prev, note));
        },
        onError: () => setSaveError(true),
      });
    } else if (selectedId !== null) {
      update.mutate(
        { noteId: selectedId, changes: fields },
        {
          onSuccess: (note) => {
            setSnapshot(note);
            setForm((prev) => resyncIfUntouched(prev, note));
          },
          onError: () => setSaveError(true),
        },
      );
    }
  }

  const editorOpen = creating || snapshot !== null;

  return (
    <div
      id="notes-page"
      tabIndex={-1}
      data-testid="notes-page"
      className="flex h-full flex-col overflow-hidden bg-surface-container-low/30 focus:outline-none"
    >
      <SubBar
        heading
        label={
          <>
            <span className="text-primary">
              <Icon name="document" size={15} />
            </span>
            {t("notes.heading")}
          </>
        }
        actions={
          <Button id="notes-new" data-testid="notes-new" onClick={() => requestNew("notes-new")}>
            <Icon name="plus" size={14} /> {t("notes.newNote")}
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className="mx-auto flex min-h-full max-w-6xl flex-col gap-4">
          <p className="text-meta text-muted">{t("notes.subline")}</p>

          <div className="flex min-h-0 flex-1 flex-col gap-4 lg:flex-row">
              <div className="flex min-w-0 flex-1 flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Input
                    data-testid="notes-search"
                    aria-label={t("notes.searchPlaceholder")}
                    placeholder={t("notes.searchPlaceholder")}
                    value={searchText}
                    onChange={(event) => setSearchText(event.target.value)}
                    className="min-w-48 flex-1"
                  />
                  <Input
                    data-testid="notes-tag-filter"
                    aria-label={t("notes.tagFilterPlaceholder")}
                    placeholder={t("notes.tagFilterPlaceholder")}
                    value={tagText}
                    onChange={(event) => setTagText(event.target.value)}
                    className="min-w-40 flex-1"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {TYPE_FILTERS.map((value) => (
                    <button
                      key={value || "all"}
                      type="button"
                      data-testid={`notes-type-${value || "all"}`}
                      aria-pressed={typeFilter === value}
                      onClick={() => setTypeFilter(value)}
                      className={`inline-flex h-7 items-center rounded-full px-2.5 text-meta transition-colors ${FOCUS} ${
                        typeFilter === value
                          ? "bg-primary font-semibold text-primary-foreground"
                          : "border border-border bg-card text-foreground hover:bg-soft"
                      }`}
                    >
                      {t(FILTER_KEYS[value])}
                    </button>
                  ))}
                </div>

                {pending ||
                (notesQuery.isPlaceholderData && notesQuery.isFetching && notes.length === 0) ? (
                  <LoadingState label={t("notes.loading")} testId="notes-loading" />
                ) : failed ? (
                  <ErrorState
                    title={t("notes.loadFailed")}
                    retryLabel={t("notes.retry")}
                    onRetry={() => void notesQuery.refetch()}
                  />
                ) : notes.length === 0 ? (
                  filtered ? (
                    <EmptyState
                      title={t("notes.noResultsTitle")}
                      description={t("notes.noResultsDescription")}
                      icon={<Icon name="document" size={24} />}
                    />
                  ) : (
                    <EmptyState
                      title={t("notes.emptyTitle")}
                      description={t("notes.emptyDescription")}
                      icon={<Icon name="document" size={24} />}
                    >
                      <Button id="notes-empty-door" onClick={() => requestNew("notes-empty-door")}>
                        {t("notes.emptyDoor")}
                      </Button>
                    </EmptyState>
                  )
                ) : (
                  <div className="flex flex-col gap-3">
                    {notes.map((note) => (
                      <button
                        key={note.id}
                        id={`note-card-btn-${note.id}`}
                        type="button"
                        data-testid={`note-card-${note.id}`}
                        aria-pressed={selectedId === note.id && !creating}
                        onClick={() => requestSelect(note)}
                        className={`flex w-full flex-col gap-2 rounded-[var(--radius-surface)] border bg-card p-4 text-left shadow-card transition-colors hover:bg-soft ${FOCUS} ${
                          selectedId === note.id && !creating
                            ? "border-primary"
                            : "border-border"
                        }`}
                      >
                        <span className="flex items-center justify-between gap-2">
                          <span className="rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 text-eyebrow font-semibold uppercase tracking-wide text-muted">
                            {t(TYPE_KEYS[note.note_type as NoteType] ?? "notes.type.other")}
                          </span>
                          <span className="text-meta text-muted">
                            {t("notes.updated", {
                              when: formatDate(note.updated_at, {
                                dateStyle: "medium",
                                timeStyle: "short",
                              }),
                            })}
                          </span>
                        </span>
                        {note.title !== null && note.title.trim() !== "" && (
                          <span className="text-title font-semibold text-foreground">
                            {note.title}
                          </span>
                        )}
                        <span className="line-clamp-2 text-body leading-relaxed text-foreground">
                          {excerpt(note.body)}
                        </span>
                        {note.tags.length > 0 && (
                          <span className="flex flex-wrap gap-1.5">
                            {note.tags.map((tag) => (
                              <span
                                key={tag}
                                className="rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 text-meta text-muted"
                              >
                                {tag}
                              </span>
                            ))}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {editorOpen && (
                <div className="flex w-full shrink-0 flex-col gap-3 rounded-[var(--radius-surface)] border border-border bg-card p-4 shadow-card lg:w-[26rem]">
                  {/* While a save is in flight the editor is disabled: the
                      resync on its answer must never clobber typing that
                      landed mid-flight (the re-review's low). */}
                  <fieldset disabled={saving} className="contents">
                  <Input
                    id="note-title"
                    label={t("notes.titleLabel")}
                    value={form.title}
                    maxLength={200}
                    onChange={(event) =>
                      setForm((previous) => ({ ...previous, title: event.target.value }))
                    }
                  />
                  <div className="flex items-start gap-2">
                    <Select
                      id="note-type"
                      label={t("notes.typeLabel")}
                      value={form.noteType}
                      options={NOTE_TYPES.map((value) => ({
                        value,
                        label: t(TYPE_KEYS[value]),
                      }))}
                      onChange={(noteType) =>
                        setForm((previous) => ({
                          ...previous,
                          noteType: noteType as NoteType,
                        }))
                      }
                      wrapperClassName="flex-1"
                    />
                    <Input
                      id="note-tags"
                      label={t("notes.tagsLabel")}
                      hint={t("notes.tagsHint")}
                      value={form.tagsText}
                      onChange={(event) =>
                        setForm((previous) => ({ ...previous, tagsText: event.target.value }))
                      }
                      wrapperClassName="flex-1"
                    />
                  </div>
                  <div>
                    <div className="mb-1 flex items-center justify-between">
                      <span className="text-meta font-medium text-foreground">
                        {t("notes.bodyLabel")}
                      </span>
                      <span className="flex items-center gap-1">
                        <button
                          type="button"
                          data-testid="notes-tab-write"
                          aria-pressed={!preview}
                          onClick={() => setPreview(false)}
                          className={`inline-flex h-7 items-center rounded-[var(--radius-control)] px-2.5 text-meta transition-colors ${FOCUS} ${
                            !preview
                              ? "bg-primary font-semibold text-primary-foreground"
                              : "text-muted hover:bg-soft hover:text-foreground"
                          }`}
                        >
                          {t("notes.write")}
                        </button>
                        <button
                          type="button"
                          data-testid="notes-tab-preview"
                          aria-pressed={preview}
                          onClick={() => setPreview(true)}
                          className={`inline-flex h-7 items-center rounded-[var(--radius-control)] px-2.5 text-meta transition-colors ${FOCUS} ${
                            preview
                              ? "bg-primary font-semibold text-primary-foreground"
                              : "text-muted hover:bg-soft hover:text-foreground"
                          }`}
                        >
                          {t("notes.preview")}
                        </button>
                      </span>
                    </div>
                    {preview ? (
                      <div
                        data-testid="notes-preview"
                        className="min-h-40 rounded-[var(--radius-control)] border border-border bg-surface-container-low/40 p-3"
                      >
                        {form.body.trim() === "" ? (
                          <p className="text-meta text-muted">{t("notes.previewEmpty")}</p>
                        ) : (
                          <MarkdownPreview>{form.body}</MarkdownPreview>
                        )}
                      </div>
                    ) : (
                      <Input
                        multiline
                        id="note-body"
                        rows={10}
                        aria-label={t("notes.bodyLabel")}
                        {...(bodyError !== undefined ? { error: bodyError } : {})}
                        value={form.body}
                        onChange={(event) => {
                          setBodyError(undefined);
                          setForm((previous) => ({ ...previous, body: event.target.value }));
                        }}
                        className="resize-y leading-relaxed"
                      />
                    )}
                  </div>
                  {saveError && (
                    <ErrorLine
                      message={t("notes.saveError")}
                      retryLabel={t("notes.retry")}
                      onRetry={save}
                    />
                  )}
                  <div className="mt-auto flex items-center justify-between pt-2">
                    {!creating && snapshot !== null ? (
                      <Button
                        id="notes-delete"
                        data-testid="notes-delete"
                        variant="ghost"
                        onClick={() => setDeleting(snapshot)}
                      >
                        {t("notes.delete")}
                      </Button>
                    ) : (
                      <span />
                    )}
                    <Button busy={saving} onClick={save}>
                      {t("notes.save")}
                    </Button>
                  </div>
                  </fieldset>
                </div>
              )}
          </div>
        </div>
      </div>

      {pendingSwitch !== null ? (
        <DiscardNoteDialog
          openerId={pendingSwitch.openerId}
          onCancel={() => setPendingSwitch(null)}
          onConfirm={performSwitch}
        />
      ) : blocker.status === "blocked" && deleting === null ? (
        <DiscardNoteDialog
          openerId="notes-page"
          onCancel={() => blocker.reset()}
          onConfirm={() => blocker.proceed()}
        />
      ) : null}

      {deleting !== null && (
        <DeleteNoteDialog
          note={deleting}
          openerId="notes-delete"
          onCancel={() => setDeleting(null)}
          onDeleted={() => {
            setQueuedSelect(null);
            setDeleting(null);
            // The edits are gone with the row: a leave held while the
            // delete was open has nothing left to protect, so it proceeds
            // rather than silently evaporating.
            if (blockerRef.current.status === "blocked") blockerRef.current.proceed();
            setCreating(false);
            setSelectedId(null);
            setSnapshot(null);
          }}
        />
      )}
    </div>
  );
}