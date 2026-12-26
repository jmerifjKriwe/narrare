/**
 * The Replaced scenes dialog: rescue copies kept by a replacing import.
 *
 * Entries arrive grouped by import (newest first from the server, source
 * position order inside one import), selecting one loads its stored text on
 * demand into a paragraph-preserving preview, and restore appends a new
 * scene to the chosen chapter of the same book. The shared Dialog owns the
 * focus trap, Escape, opener return and inert/suspended discipline; a busy
 * restore holds the close paths and speaks its refusal instead of swallowing
 * Escape.
 */
import { useId, useMemo, useState } from "react";

import type { Chapter, Scene } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { Button } from "@shell/ui/button";
import { FOCUS } from "@shell/ui/card";
import { Dialog, FORM_HEADING_CLASS, formCrossClassName } from "@shell/ui/dialog";
import { ErrorLine as SharedErrorLine } from "@shell/ui/feedback";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Select } from "@shell/ui/select";

import {
  useDisplacedSceneDetailQuery,
  useDisplacedScenesQuery,
  useRestoreDisplacedScene,
  type DisplacedScene,
} from "./structure";

interface DisplacedImportGroup {
  importId: string;
  createdAt: string;
  entries: DisplacedScene[];
}

/** Group entries by import id, preserving the server's newest-first order
 *  and its source-position order inside each import. */
function groupDisplacedScenes(entries: readonly DisplacedScene[]): DisplacedImportGroup[] {
  const groups: DisplacedImportGroup[] = [];
  const byImport = new Map<string, DisplacedImportGroup>();
  for (const entry of entries) {
    let group = byImport.get(entry.import_id);
    if (group === undefined) {
      group = { importId: entry.import_id, createdAt: entry.created_at, entries: [] };
      byImport.set(entry.import_id, group);
      groups.push(group);
    }
    group.entries.push(entry);
    if (entry.created_at > group.createdAt) group.createdAt = entry.created_at;
  }
  return groups;
}

/** Stored scene text as its paragraphs, keeping each paragraph's internal
 *  line breaks (rendered with whitespace-pre-wrap). */
function previewParagraphs(text: string): string[] {
  return text.split(/\n{2,}/);
}

export function DisplacedScenesDialog({
  novelId,
  chapters,
  activeChapterId,
  openerId,
  onClose,
  onRestoreStart,
  onRestored,
}: {
  novelId: string;
  chapters: readonly Chapter[];
  activeChapterId: string | null;
  openerId: string;
  onClose: () => void;
  onRestoreStart?: () => void;
  onRestored: (scene: Scene) => void;
}) {
  const t = useTranslation();
  const headingId = useId();
  const list = useDisplacedScenesQuery(novelId);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [chapterId, setChapterId] = useState(() => {
    if (activeChapterId !== null && chapters.some((chapter) => chapter.id === activeChapterId)) {
      return activeChapterId;
    }
    return chapters[0]?.id ?? "";
  });
  const [restoreError, setRestoreError] = useState(false);
  const detail = useDisplacedSceneDetailQuery(novelId, selectedId);
  const restore = useRestoreDisplacedScene(novelId);
  const busy = restore.isPending;
  const escapeRefusal = useEscapeRefusal(busy, false);
  const groups = useMemo(() => groupDisplacedScenes(list.data ?? []), [list.data]);
  const selectedEntry = list.data?.find((entry) => entry.id === selectedId) ?? null;
  const canRestore = selectedEntry !== null && chapterId !== "" && !busy;

  function selectEntry(entry: DisplacedScene) {
    setSelectedId(entry.id);
    setRestoreError(false);
  }

  function restoreSelected() {
    if (selectedId === null || chapterId === "") return;
    setRestoreError(false);
    onRestoreStart?.();
    restore.mutate(
      { versionId: selectedId, chapterId },
      {
        onSuccess: (scene) => onRestored(scene),
        onError: () => setRestoreError(true),
      },
    );
  }

  const chapterOptions = chapters.map((chapter) => ({
    value: chapter.id,
    label: t("writing.workspace.tree.chapterName", {
      number: chapter.position + 1,
      title: chapter.title || t("writing.workspace.untitledChapter"),
    }),
  }));

  return (
    <Dialog
      title={t("writing.displaced.title")}
      headingId={headingId}
      description={t("writing.displaced.scopeNote")}
      headingClassName={FORM_HEADING_CLASS}
      closeLabel={t("writing.workspace.crud.close")}
      closeDisabled={busy}
      crossClassName={formCrossClassName(busy, true)}
      panelClassName="flex max-h-[calc(100dvh-2rem)] w-full max-w-2xl flex-col overflow-hidden rounded-[var(--radius-control)] border border-border bg-panel shadow-overlay [overscroll-behavior:contain]"
      scrimDismiss={!busy}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      openerId={openerId}
      onClose={onClose}
      layout="pinned"
      panelTestId="displaced-scenes-dialog"
      footer={
        <>
          <Button variant="secondary" size="sm" disabled={busy} onClick={onClose}>
            {t("writing.workspace.crud.cancel")}
          </Button>
          <Button
            variant="primary"
            size="sm"
            data-testid="displaced-restore-button"
            busy={busy}
            busyLabel={t("writing.displaced.restoring")}
            disabled={!canRestore}
            onClick={restoreSelected}
          >
            {t("writing.displaced.restore")}
          </Button>
        </>
      }
    >
      {list.isPending ? (
        <p role="status" data-testid="displaced-loading" className="text-meta text-muted">
          {t("writing.displaced.loadingList")}
        </p>
      ) : list.isError ? (
        <div data-testid="displaced-list-error">
          <SharedErrorLine
            message={t("writing.displaced.listFailed")}
            retryLabel={t("writing.displaced.retry")}
            onRetry={() => void list.refetch()}
          />
        </div>
      ) : groups.length === 0 ? (
        <p data-testid="displaced-empty" className="text-meta text-muted">
          {t("writing.displaced.empty")}
        </p>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          <div data-testid="displaced-groups" className="min-w-0 space-y-3">
            {groups.map((group) => {
              const groupTime = formatDate(group.createdAt, {
                dateStyle: "medium",
                timeStyle: "short",
              });
              const groupTitle = t("writing.displaced.importGroup", {
                time: groupTime,
                count: group.entries.length,
              });
              return (
                <section
                  key={group.importId}
                  data-testid="displaced-import-group"
                  data-import-id={group.importId}
                  className="space-y-1.5"
                >
                  <h3 className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                    {groupTitle}
                  </h3>
                  <ul className="space-y-1.5">
                    {group.entries.map((entry) => {
                      const entryTime = formatDate(entry.created_at, {
                        dateStyle: "medium",
                        timeStyle: "short",
                      });
                      const title =
                        entry.title?.trim() || t("writing.workspace.untitledScene");
                      const chapterTitle =
                        entry.chapter_title?.trim() || t("writing.workspace.untitledChapter");
                      const selected = selectedId === entry.id;
                      return (
                        <li key={entry.id}>
                          <button
                            type="button"
                            data-testid="displaced-entry"
                            data-version-id={entry.id}
                            aria-pressed={selected}
                            disabled={busy}
                            onClick={() => selectEntry(entry)}
                            className={`block w-full rounded-[var(--radius-control)] border px-2.5 py-2 text-left transition-colors ${FOCUS} ${
                              selected
                                ? "border-primary bg-surface-container-low"
                                : "border-border bg-surface-container-lowest hover:bg-surface-container-low"
                            } ${busy ? "cursor-not-allowed opacity-60" : ""}`}
                          >
                            <span className="block truncate text-meta font-semibold text-foreground">
                              {title}
                            </span>
                            <span className="mt-0.5 block text-eyebrow leading-snug text-muted">
                              {t("writing.displaced.sourceChapter", { chapter: chapterTitle })}
                              {entry.position !== null
                                ? ` · ${t("writing.displaced.position", { position: entry.position })}`
                                : ""}
                              {` · ${t("writing.displaced.chars", { count: entry.char_count })}`}
                            </span>
                            <span className="mt-0.5 block text-eyebrow text-muted">
                              <time dateTime={entry.created_at}>
                                {t("writing.displaced.importedAt", { time: entryTime })}
                              </time>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              );
            })}
          </div>
          <section
            aria-label={t("writing.displaced.previewLabel")}
            className="min-w-0 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest/60 p-3"
          >
            <h3 className="mb-2 text-eyebrow font-bold uppercase tracking-wider text-muted">
              {t("writing.displaced.previewLabel")}
            </h3>
            {selectedId === null ? (
              <p data-testid="displaced-preview-empty" className="text-meta text-muted">
                {t("writing.displaced.previewEmpty")}
              </p>
            ) : detail.isPending ? (
              <p role="status" className="text-meta text-muted">
                {t("writing.displaced.loadingPreview")}
              </p>
            ) : detail.isError ? (
              <div data-testid="displaced-preview-error">
                <SharedErrorLine
                  message={t("writing.displaced.previewFailed")}
                  retryLabel={t("writing.displaced.retry")}
                  onRetry={() => void detail.refetch()}
                />
              </div>
            ) : detail.data !== undefined ? (
              <div
                data-testid="displaced-preview"
                className="max-h-64 space-y-2 overflow-y-auto text-meta leading-relaxed text-foreground [overscroll-behavior:contain]"
              >
                {previewParagraphs(detail.data.text).map((paragraph, index) => (
                  <p
                    key={index}
                    data-testid="displaced-preview-paragraph"
                    className="whitespace-pre-wrap"
                  >
                    {paragraph}
                  </p>
                ))}
              </div>
            ) : null}
          </section>
        </div>
      )}

      <div className="mt-4 space-y-2 border-t border-rule pt-3">
        <Select
          id="displaced-target-chapter"
          label={t("writing.displaced.targetChapter")}
          noneLabel={t("writing.displaced.chapterPlaceholder")}
          value={chapterId}
          options={chapterOptions}
          onChange={setChapterId}
          disabled={busy || chapters.length === 0}
        />
        {restoreError && (
          <div data-testid="displaced-restore-error">
            <SharedErrorLine
              message={t("writing.displaced.restoreFailed")}
              retryLabel={t("writing.displaced.retry")}
              onRetry={restoreSelected}
            />
          </div>
        )}
      </div>
    </Dialog>
  );
}
