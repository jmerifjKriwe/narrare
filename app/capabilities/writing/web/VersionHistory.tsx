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
 * unchanged). Both dirty confirmation actions flush edits. A direct
 * restore preserves the outgoing text in the restore transaction.
 * The primary action saves a version separately first, so it remains
 * available even if the restore fails. A refused restore (409: another
 * writer saved first) surfaces the stored scene here; save conflicts
 * meanwhile ride the foot's own indicator in EditorColumn. The failure
 * itself -- notice and stored scene -- is not this face's state (#1478):
 * the page keeps one entry per scene, so a scene switch or a closed
 * door unmounts the panel without losing the failure it showed.
 */
import type { Scene } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { operationById } from "@shell/lib/operations";
import { FOCUS } from "@shell/ui/card";
import { useState } from "react";

import type { FlushOutcome } from "./useAutosave";
import { VersionDiff } from "./VersionDiff";
import {
  useRestoreSceneVersion,
  useSceneVersionsQuery,
  useSnapshotSceneVersion,
  type SceneVersion,
} from "./structure";

/** A restore that failed, kept with its scene across unmounts (#1478).
 *  Two independent slots -- the notice and the 409's conflict -- so the
 *  page's writes mirror the face's old setters one for one: a notice
 *  write never touches the conflict and vice versa. The status is
 *  stored, never the translated string, so a locale switch re-renders
 *  the persisted notice in the current language. */
export type RestoreFailure = {
  /** The plain failure notice's status (null: none standing). */
  notice: "restore_failed" | "flush_failed" | "snapshot_failed" | null;
  /** The 409's stored scene, when the refusal was the scene conflict. */
  conflict: Scene | null;
};

/** The closed kind vocabulary's display names (design 6.1). */
const KIND_KEYS: Readonly<Record<string, MessageKey>> = {
  manual: "writing.versions.kind.manual",
  restore: "writing.versions.kind.restore",
  "comment-anchor": "writing.versions.kind.comment-anchor",
  split: "writing.versions.kind.split",
  "import-replace": "writing.versions.kind.import-replace",
};

/** The plain failure notices' keys, by the persisted discriminant (#1478). */
const FAILURE_KEYS = {
  restore_failed: "writing.versions.restoreFailed",
  flush_failed: "writing.versions.flushFailed",
  snapshot_failed: "writing.versions.snapshotFailed",
} as const satisfies Record<Exclude<RestoreFailure["notice"], null>, MessageKey>;

const DOOR_BUTTON =
  "flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground";

/** Saving a version before restoring is the primary action. */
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
  restoreBusy,
  runRestore,
  failure,
  onFailure,
  beginWrite,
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
  onRestored?: (scene: Scene) => void | Promise<void>;
  /** The workspace holds the scene read-only through flush and landing. */
  restoreBusy: boolean;
  runRestore: (restore: () => Promise<void>) => Promise<void>;
  /** The scene's persisted restore failure (#1478): the page owns the
   *  store, this face only projects it -- a scene switch or a closed
   *  door unmounts the panel, the failure stays with the scene. */
  failure: RestoreFailure;
  /** The page's patch-style setter (#1478): each write patches its slot
   *  only, mirroring the old setters one for one -- a notice write never
   *  touches the conflict and vice versa. It carries the flight's write
   *  stamp: a flight that lost its scene's newest-action race writes
   *  nothing. */
  onFailure: (patch: Partial<RestoreFailure>, stamp: number) => void;
  /** Begins this scene's next write flight and returns its stamp (#1478):
   *  taken once per user action, before the flight's first write. */
  beginWrite: () => number;
}) {
  const t = useTranslation();
  const restoreOperation = operationById("writing.restore-scene-version");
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
  // The version whose derived diff stands open below the list (Task 3):
  // it compares against the saved live text, labelled as such. The row
  // itself is kept so a restore asked from inside the diff pane hands
  // back to this face's confirmation with the same row and dirty cap.
  const [diffRow, setDiffRow] = useState<SceneVersion | null>(null);
  // The notice and the 409's stored scene derive from the page's
  // persisted entry (#1478), never from local state: the face unmounts
  // on a scene switch, the entry does not. The slots read independently,
  // so a notice beside a standing conflict keeps both standing.
  const notice = failure.notice !== null ? t(FAILURE_KEYS[failure.notice]) : null;
  const storedScene = failure.conflict;
  const busy = restoreBusy || snapshot.isPending || restore.isPending;

  /** The split's flush gate: only a clean or landed flush may carry the
   *  next write -- a failed save took nothing over, and the face says so
   *  instead of snapshotting the previous text. */
  async function flushGate(stamp: number): Promise<boolean> {
    const outcome = await flush();
    if (outcome !== "clean" && outcome !== "saved") {
      onFailure({ notice: "flush_failed" }, stamp);
      return false;
    }
    return true;
  }

  async function handleSnapshot() {
    const stamp = beginWrite();
    onFailure({ notice: null }, stamp);
    if (!(await flushGate(stamp))) return;
    try {
      await snapshot.mutateAsync({ label: label.trim() || null });
      setLabel("");
    } catch {
      onFailure({ notice: "snapshot_failed" }, stamp);
    }
  }

  async function handleRestore(snapshotFirst: boolean) {
    const row = pendingRestore?.row;
    if (row === undefined || busy) return;
    await runRestore(async () => {
      // The stamp is taken after the lock: a competing restore for this
      // scene returns from the lock without running, so it never
      // supersedes ours -- the newest flight per scene wins.
      const stamp = beginWrite();
      onFailure({ notice: null }, stamp);
      try {
        if (!(await flushGate(stamp))) return;
        // Read this scene's flushed stamp before the snapshot can yield to
        // navigation and the shared autosave starts tracking another scene.
        const expectedVersion = documentVersion();
        if (snapshotFirst) {
          await snapshot.mutateAsync({});
        }
        const restored = await restore.mutateAsync({ versionId: row.id, expectedVersion });
        await onRestored?.(restored);
        setPendingRestore(null);
        // Faithful to the old setter: only the conflict slot clears
        // (the notice is already null since the restore's start); with
        // both slots null the page drops the entry.
        onFailure({ conflict: null }, stamp);
      } catch (error) {
        const stored = (error as { storedScene?: Scene | null }).storedScene;
        if (stored) {
          // The 409's stored scene: another writer's text is the truth
          // the refused restore raced -- show it, never a silent retry.
          onFailure({ conflict: stored }, stamp);
          setPendingRestore(null);
        } else {
          onFailure({ notice: "restore_failed" }, stamp);
        }
      }
    });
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
              : t(restoreOperation.purposeKey)}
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
                {t(restoreOperation.titleKey)}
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
                    className="rounded-full border border-border bg-surface-container-low px-2 py-0.5 font-semibold text-success"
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
                    aria-label={t(restoreOperation.titleKey)}
                    disabled={busy}
                    onClick={() => {
                      // A new user action: a fresh stamp clears both
                      // slots, dropping a pending older flight's future
                      // writes -- the newest action wins.
                      onFailure({ notice: null, conflict: null }, beginWrite());
                      setPendingRestore({ row, dirty });
                    }}
                    className={`${DOOR_BUTTON} ${FOCUS} disabled:cursor-not-allowed disabled:opacity-60`}
                  >
                    {t(restoreOperation.titleKey)}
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
          {...(!busy ? {
            onRestoreRequest: () => {
              onFailure({ notice: null, conflict: null }, beginWrite());
              setPendingRestore({ row: diffRow, dirty });
            },
          } : {})}
          onClose={() => setDiffRow(null)}
        />
      )}
    </section>
  );
}
