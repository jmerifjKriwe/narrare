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
import { useEffect, useState } from "react";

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

import { DeleteNoteDialog } from "./notesDialogs";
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
  const [preview, setPreview] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [bodyError, setBodyError] = useState<string | undefined>(undefined);
  const [form, setForm] = useState<NoteForm>(blankForm);

  // The form follows the selection, never the refetch: resyncing on a new
  // list identity would clobber the writer's typing under a settle.
  const formKey = creating ? "new" : (selectedId ?? "none");
  const [syncedKey, setSyncedKey] = useState(formKey);
  if (syncedKey !== formKey) {
    setSyncedKey(formKey);
    setPreview(false);
    setSaveError(false);
    setBodyError(undefined);
    setForm(creating || snapshot === null ? blankForm() : formFromNote(snapshot));
  }

  // An untouched page opens on the newest note, like the draft's face.
  useEffect(() => {
    if (!creating && selectedId === null && notes.length > 0) {
      const first = notes[0]!;
      setSelectedId(first.id);
      setSnapshot(first);
    }
  }, [creating, notes, selectedId]);

  const filtered =
    typeFilter !== "" || tagText.trim() !== "" || searchText.trim() !== "";
  const pending = notesQuery.isPending;
  const failed = notesQuery.isError;

  function startNew() {
    setCreating(true);
    setSelectedId(null);
    setSnapshot(null);
    window.setTimeout(() => document.getElementById("note-body")?.focus(), 0);
  }

  function select(note: Note) {
    setCreating(false);
    setSelectedId(note.id);
    setSnapshot(note);
  }

  function save() {
    setSaveError(false);
    if (form.body.trim() === "") {
      setBodyError(t("notes.bodyRequired"));
      return;
    }
    setBodyError(undefined);
    const fields = {
      title: form.title.trim() === "" ? null : form.title.trim(),
      note_type: form.noteType,
      body: form.body,
      tags: parseTags(form.tagsText),
    };
    if (creating) {
      create.mutate(fields, {
        onSuccess: (note) => {
          setCreating(false);
          setSelectedId(note.id);
          setSnapshot(note);
        },
        onError: () => setSaveError(true),
      });
    } else if (selectedId !== null) {
      update.mutate(
        { noteId: selectedId, changes: fields },
        {
          onSuccess: (note) => setSnapshot(note),
          onError: () => setSaveError(true),
        },
      );
    }
  }

  const editorOpen = creating || snapshot !== null;

  return (
    <div
      data-testid="notes-page"
      className="flex h-full flex-col overflow-hidden bg-surface-container-low/30"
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
          <Button data-testid="notes-new" onClick={startNew}>
            <Icon name="plus" size={14} /> {t("notes.newNote")}
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className="mx-auto flex min-h-full max-w-6xl flex-col gap-4">
          <p className="text-meta text-muted">{t("notes.subline")}</p>

          {pending ? (
            <LoadingState label={t("notes.loading")} testId="notes-loading" />
          ) : failed ? (
            <ErrorState
              title={t("notes.loadFailed")}
              retryLabel={t("notes.retry")}
              onRetry={() => void notesQuery.refetch()}
            />
          ) : (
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

                {notes.length === 0 ? (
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
                      <Button onClick={startNew}>{t("notes.emptyDoor")}</Button>
                    </EmptyState>
                  )
                ) : (
                  <div className="flex flex-col gap-3">
                    {notes.map((note) => (
                      <button
                        key={note.id}
                        type="button"
                        data-testid={`note-card-${note.id}`}
                        aria-pressed={selectedId === note.id && !creating}
                        onClick={() => select(note)}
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
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {deleting !== null && (
        <DeleteNoteDialog
          note={deleting}
          openerId="notes-delete"
          onCancel={() => setDeleting(null)}
          onDeleted={() => {
            setDeleting(null);
            setCreating(false);
            setSelectedId(null);
            setSnapshot(null);
          }}
        />
      )}
    </div>
  );
}