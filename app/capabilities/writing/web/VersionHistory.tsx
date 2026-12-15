/**
 * The scene's version history (2.4 Task 2, design 6.1/6.2/6.4): the list
 * newest first -- kind, the author's label, time, the character count
 * and the hash-derived live flag -- a manual snapshot with an optional
 * label, and a whole-version restore behind a confirmation.
 *
 * Snapshot and restore race the editor's dirty state exactly like the
 * split does, so both follow its guard verbatim: flush the autosave,
 * gate on the outcome being clean/saved, then carry the flushed
 * document stamp (`WorkspacePage`'s handleSplit pattern, `useAutosave`
 * unchanged). A restore clicked while the editor held unsaved text
 * confirms first, with "snapshot current text, then restore" as the
 * default door -- the author refuses that door explicitly or the
 * discarded text exists as a version. A refused restore (409: another
 * writer saved first) surfaces the stored scene here; save conflicts
 * meanwhile ride the foot's own indicator in EditorColumn.
 */
import type { Scene } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { useEffect, useState } from "react";

import type { FlushOutcome } from "./useAutosave";
import { VersionDiff } from "./VersionDiff";
import {
  useRestoreSceneVersion,
  useSceneVersionsQuery,
  useSnapshotSceneVersion,
  type SceneVersion,
} from "./structure";

/** The closed kind vocabulary's display names (design 6.1). */
const KIND_KEYS: Readonly<Record<string, MessageKey>> = {
  manual: "writing.versions.kind.manual",
  restore: "writing.versions.kind.restore",
  "comment-anchor": "writing.versions.kind.comment-anchor",
  split: "writing.versions.kind.split",
  "import-replace": "writing.versions.kind.import-replace",
};

const DOOR_BUTTON =
  "flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground";

/** The snapshot-first door is the confirmation's primary action: the
 *  filled primary face (the passage dialogs' own primary), so the eye
 *  lands on the door that keeps the unsaved text. */
const PRIMARY_BUTTON =
  "flex items-center gap-1 rounded-[var(--radius-control)] border border-primary bg-primary px-2.5 py-1 text-meta font-semibold text-primary-foreground transition-opacity hover:opacity-95";

export function VersionHistory({
  sceneId,
  chapterId,
  novelId,
  dirty = false,
  flush,
  documentVersion,
  onRestored,
  onRestoreBusyChange,
}: {
  /** The active scene whose history this panel reads. */
  sceneId: string;
  /** The scene's chapter and book -- the restore's cache family. */
  chapterId?: string;
  novelId?: string;
  /** The editor held unsaved text when the restore door was clicked. */
  dirty?: boolean;
  /** Settle the autosave now (the page's flush-first rule). */
  flush: () => Promise<FlushOutcome>;
  /** The live document's prose stamp, read after the flush. */
  documentVersion: () => string | null;
  /** A landed restore: the page writes the returned scene into its
   *  cache and remounts the editor on the restored body. */
  onRestored?: (scene: Scene) => void;
  /** The restore window (flush through landing): the host locks the
   *  editor for exactly this span, so typing cannot queue an autosave
   *  draft that resurrects over the restored text (PR #1435 F2). */
  onRestoreBusyChange?: (busy: boolean) => void;
}) {
  const t = useTranslation();
  const versions = useSceneVersionsQuery(sceneId);
  const snapshot = useSnapshotSceneVersion(sceneId);
  const restore = useRestoreSceneVersion(sceneId, chapterId, novelId);
  const [label, setLabel] = useState("");
  // The dirty answer is captured at the click that opens the
  // confirmation: the autosave may land while it stands, and the
  // snapshot-first offer must not vanish under the author's eye.
  const [pendingRestore, setPendingRestore] = useState<{
    row: SceneVersion;
    dirty: boolean;
  } | null>(null);
  const [storedScene, setStoredScene] = useState<Scene | null>(null);
  // The version whose derived diff stands open below the list (Task 3):
  // it compares against the saved live text, labelled as such. The row
  // itself is kept so a restore asked from inside the diff pane hands
  // back to this face's confirmation with the same row and dirty cap.
  const [diffRow, setDiffRow] = useState<SceneVersion | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [restoreBusy, setRestoreBusy] = useState(false);
  const busy = restoreBusy || snapshot.isPending || restore.isPending;

  // A panel unmounted mid-restore (the epoch remount) must not leave the
  // host's editor locked forever.
  useEffect(() => {
    return () => onRestoreBusyChange?.(false);
  }, [onRestoreBusyChange]);

  /** The split's flush gate: only a clean or landed flush may carry the
   *  next write -- a failed save took nothing over, and the face says so
   *  instead of snapshotting the previous text. */
  async function flushGate(): Promise<boolean> {
    const outcome = await flush();
    if (outcome !== "clean" && outcome !== "saved") {
      setNotice(t("writing.versions.flushFailed"));
      return false;
    }
    return true;
  }

  async function handleSnapshot() {
    setNotice(null);
    if (!(await flushGate())) return;
    try {
      await snapshot.mutateAsync({ label: label.trim() || null });
      setLabel("");
    } catch {
      setNotice(t("writing.versions.snapshotFailed"));
    }
  }

  async function handleRestore(snapshotFirst: boolean) {
    const row = pendingRestore?.row;
    if (row === undefined) return;
    // Lock before the first await: from here through the landing the
    // host editor is read-only, so no new pending autosave draft can
    // be queued against the pre-restore stamp (PR #1435 F2).
    setRestoreBusy(true);
    onRestoreBusyChange?.(true);
    setNotice(null);
    try {
      if (!(await flushGate())) return;
      if (snapshotFirst) {
        await snapshot.mutateAsync({});
      }
      const restored = await restore.mutateAsync({
        versionId: row.id,
        expectedVersion: documentVersion(),
      });
      setPendingRestore(null);
      setStoredScene(null);
      onRestored?.(restored);
    } catch (error) {
      const stored = (error as { storedScene?: Scene | null }).storedScene;
      if (stored) {
        // The 409's stored scene: another writer's text is the truth
        // the refused restore raced -- show it, never a silent retry.
        setStoredScene(stored);
        setPendingRestore(null);
      } else {
        setNotice(t("writing.versions.restoreFailed"));
      }
    } finally {
      setRestoreBusy(false);
      onRestoreBusyChange?.(false);
    }
  }

  const kindName = (kind: string): string => {
    const key = KIND_KEYS[kind];
    return key === undefined ? kind : t(key);
  };

  return (
    <section
      data-testid="version-history"
      aria-label={t("writing.versions.title")}
      className="mb-6 rounded-[var(--radius-surface)] border border-border bg-surface-container-low/40 p-4 text-left"
    >
      <h2 className="text-meta font-semibold text-foreground">{t("writing.versions.title")}</h2>

      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="flex min-w-52 flex-1 flex-col gap-1 text-meta text-muted">
          <span>{t("writing.versions.labelLabel")}</span>
          <input
            type="text"
            value={label}
            maxLength={120}
            placeholder={t("writing.versions.labelPlaceholder")}
            onChange={(event) => setLabel(event.target.value)}
            className="rounded-[var(--radius-control)] border border-border bg-panel px-2 py-1 text-foreground"
          />
        </label>
        <button
          type="button"
          data-testid="version-snapshot"
          onClick={() => void handleSnapshot()}
          disabled={busy}
          className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
        >
          {t("writing.versions.save")}
        </button>
      </div>

      {notice !== null && (
        <p role="alert" className="mt-3 text-meta text-danger">
          {notice}
        </p>
      )}

      {storedScene !== null && (
        <div
          role="alert"
          data-testid="version-restore-conflict"
          className="mt-3 rounded-[var(--radius-surface)] border border-danger/30 bg-danger/10 p-3 text-meta"
        >
          <p className="font-semibold text-danger">{t("writing.versions.conflictTitle")}</p>
          <p className="mt-1 text-muted">{t("writing.versions.conflictBody")}</p>
          <p className="mt-2 whitespace-pre-wrap text-foreground">{storedScene.body}</p>
        </div>
      )}

      {pendingRestore !== null && (
        <div
          data-testid="version-restore-confirm"
          role="group"
          aria-label={t("writing.versions.restoreConfirm")}
          className="mt-3 rounded-[var(--radius-surface)] border border-border bg-panel p-3"
        >
          <p className="text-meta font-semibold text-foreground">
            {t("writing.versions.restoreConfirm")}
          </p>
          <p className="mt-1 text-meta text-muted">
            {pendingRestore.dirty
              ? t("writing.versions.restoreDirtyBody")
              : t("writing.versions.restoreBody")}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {pendingRestore.dirty ? (
              <>
                <button
                  type="button"
                  data-testid="version-restore-snapshot-first"
                  onClick={() => void handleRestore(true)}
                  disabled={busy}
                  className={`${PRIMARY_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
                >
                  {t("writing.versions.snapshotThenRestore")}
                </button>
                <button
                  type="button"
                  data-testid="version-restore-now"
                  onClick={() => void handleRestore(false)}
                  disabled={busy}
                  className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
                >
                  {t("writing.versions.restoreNow")}
                </button>
              </>
            ) : (
              <button
                type="button"
                data-testid="version-restore-confirm-button"
                onClick={() => void handleRestore(false)}
                disabled={busy}
                className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
              >
                {t("writing.versions.restore")}
              </button>
            )}
            <button
              type="button"
              onClick={() => setPendingRestore(null)}
              disabled={busy}
              className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
            >
              {t("writing.versions.cancel")}
            </button>
          </div>
        </div>
      )}

      <div className="mt-4">
        {versions.isPending ? (
          <p className="text-meta text-muted">{t("writing.versions.loading")}</p>
        ) : versions.isError ? (
          <div className="flex items-center gap-2 text-meta text-danger">
            <span>{t("writing.versions.unavailable")}</span>
            <button
              type="button"
              onClick={() => void versions.refetch()}
              className={`${DOOR_BUTTON} ${FOCUS}`}
            >
              {t("writing.versions.retry")}
            </button>
          </div>
        ) : versions.data.length === 0 ? (
          <p className="text-meta text-muted">{t("writing.versions.empty")}</p>
        ) : (
          <ul className="space-y-2">
            {versions.data.map((row) => (
              <li
                key={row.id}
                data-testid="version-row"
                data-version-id={row.id}
                className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[var(--radius-control)] border border-border/70 bg-panel px-3 py-2 text-meta"
              >
                <span className="rounded-full border border-border bg-surface-container-low px-2 py-0.5 font-medium text-foreground">
                  {kindName(row.kind)}
                </span>
                {row.is_live && (
                  <span
                    data-testid="version-live-flag"
                    className="rounded-full bg-success/15 px-2 py-0.5 font-semibold text-success"
                  >
                    {t("writing.versions.live")}
                  </span>
                )}
                {row.label ? <span className="font-medium text-foreground">{row.label}</span> : null}
                <span className="text-muted">
                  {formatDate(row.created_at, { dateStyle: "medium", timeStyle: "short" })}
                </span>
                <span className="text-muted">{t("writing.versions.chars", { count: row.char_count })}</span>
                <button
                  type="button"
                  data-testid="version-diff-door"
                  aria-label={t("writing.diff.title")}
                  onClick={() => setDiffRow(row)}
                  className={`${DOOR_BUTTON} ${FOCUS} ml-auto`}
                >
                  {t("writing.diff.title")}
                </button>
                {!row.is_live && (
                  <button
                    type="button"
                    data-testid="version-restore-door"
                    aria-label={t("writing.versions.restore")}
                    onClick={() => {
                      setStoredScene(null);
                      setNotice(null);
                      setPendingRestore({ row, dirty });
                    }}
                    className={`${DOOR_BUTTON} ${FOCUS}`}
                  >
                    {t("writing.versions.restore")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {diffRow !== null && (
        <VersionDiff
          sceneId={sceneId}
          versionId={diffRow.id}
          against="live"
          onRestoreRequest={() => {
            setStoredScene(null);
            setNotice(null);
            setPendingRestore({ row: diffRow, dirty });
          }}
          onClose={() => setDiffRow(null)}
        />
      )}
    </section>
  );
}