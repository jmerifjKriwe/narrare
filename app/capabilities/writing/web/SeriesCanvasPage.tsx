/**
 * The series canvas (Contract 2.6 Task 1): the shelf-adjacent overview
 * at `/series/$seriesId`, reached from the shelf hero and cards and the
 * book settings' "Open series" door — never from the nav rail (P10).
 *
 * What stands here is the lifecycle surface the contract needs: the
 * series' editable title and description, its volumes in number order
 * with word progress, the volume-number editor and the unlink, the
 * shared-canon summary (Task 3, read through the typed client), and
 * the safe delete with its explicit canon choice (books remain
 * standalone). The series voice/prompt section (Task 5) carries the
 * series-level ``writing.continuation`` override through the prompts
 * door: volumes inherit it unless their own row or their opt-out
 * says otherwise. No Wave 3.8 placeholder data is invented here.
 *
 * Token utilities only, on the shell's primitives (Dialog, Button,
 * Input). Duplicate feedback is honest: a 409 title and a 409 volume
 * each speak their own sentence, and nothing is silently saved.
 */

import { useRef, useState, type ReactNode } from "react";

import { getRouteApi, Link, useNavigate } from "@tanstack/react-router";

import type { SeriesDetail, SeriesVolume } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { usePageTitle } from "@shell/lib/pageTitle";
import { queryClient } from "@shell/lib/query";
import { Button } from "@shell/ui/button";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Dialog } from "@shell/ui/dialog";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";

import { parseVolume } from "./bookSettings";
import { progress } from "./shelf";
import { ProgressTrack, StatusPill } from "./ShelfBookCard";
import {
  canonBlockerCount,
  useDeleteSeries,
  useResetSeriesPrompt,
  useSaveSeriesPrompt,
  useSeriesCanonQuery,
  useSeriesDetailQuery,
  useSeriesPromptQuery,
  useUpdateNovel,
  useUpdateSeries,
} from "./workspace";

const routeApi = getRouteApi("/series/$seriesId");

/** The refusal's HTTP status off the workspace hooks' refused() error. */
function refusalStatus(error: Error): number | undefined {
  return (error as { status?: number }).status;
}

export function SeriesCanvasPage() {
  const { seriesId } = routeApi.useParams();
  // The deleted series and the detail it last showed: keyed by id so a
  // route param change never inherits a stale gate or stale retained
  // canvas. While it matches, the reads stand gated and the pending
  // navigation window keeps rendering the canvas instead of a loading
  // flash (#1460).
  const [deletedState, setDeletedState] = useState<{
    seriesId: string;
    detail: SeriesDetail;
  } | null>(null);
  const retained = deletedState?.seriesId === seriesId ? deletedState.detail : null;
  const deleted = retained !== null;
  const detail = useSeriesDetailQuery(seriesId, deleted);
  const shownDetail = retained ?? detail.data;
  const t = useTranslation();
  usePageTitle(shownDetail?.title ?? t("writing.series.titleLabel"));

  function handleDeleted(deletedDetail: SeriesDetail) {
    setDeletedState({ seriesId, detail: deletedDetail });
  }

  let body: ReactNode;
  if (retained !== null) {
    body = (
      <SeriesCanvas
        key={retained.id}
        detail={retained}
        deleted={deleted}
        onDeleted={handleDeleted}
      />
    );
  } else if (detail.isPending) {
    body = (
      <div role="status" className="space-y-3">
        <p className="text-meta text-muted">{t("writing.series.loading")}</p>
      </div>
    );
  } else if (detail.isError || detail.data === undefined) {
    body = (
      <div
        role="alert"
        className="flex items-start gap-3 rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-6"
      >
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={22} />
        </span>
        <div className="space-y-3">
          <p className="text-body text-foreground">{t("writing.series.loadError")}</p>
          <Button variant="secondary" size="sm" disabled={detail.isFetching} onClick={() => void detail.refetch()}>
            {detail.isFetching ? t("writing.shelf.error.retrying") : t("writing.shelf.error.retry")}
          </Button>
        </div>
      </div>
    );
  } else {
    body = (
      <SeriesCanvas
        key={detail.data.id}
        detail={detail.data}
        deleted={deleted}
        onDeleted={handleDeleted}
      />
    );
  }

  return (
    <div className="flex min-h-full w-full flex-col selection:bg-secondary-container selection:text-secondary-container-foreground">
      <div className="mx-auto w-full max-w-6xl flex-1 space-y-8 px-4 py-8 lg:px-8">
        <p>
          <Link
            to="/"
            className={`inline-flex items-center gap-1.5 text-label font-medium text-primary transition-colors hover:text-foreground ${FOCUS} rounded-[var(--radius-sm)]`}
          >
            <Icon name="arrowLeft" size={14} />
            {t("writing.series.backToShelf")}
          </Link>
        </p>
        {body}
      </div>
    </div>
  );
}

function SeriesCanvas({
  detail,
  deleted,
  onDeleted,
}: {
  detail: SeriesDetail;
  deleted: boolean;
  onDeleted: (detail: SeriesDetail) => void;
}) {
  const t = useTranslation();
  const navigate = useNavigate();
  const updateSeries = useUpdateSeries();
  const deleteSeries = useDeleteSeries();

  const [title, setTitle] = useState(detail.title);
  const [description, setDescription] = useState(detail.description ?? "");
  const [saveError, setSaveError] = useState<"duplicate" | "failed" | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteError, setDeleteError] = useState(false);
  const canon = useSeriesCanonQuery(detail.id, deleted);
  const lastCanon = useRef(canon.data);
  if (canon.data !== undefined) lastCanon.current = canon.data;
  const shownCanon = deleted ? (lastCanon.current ?? canon.data) : canon.data;
  const [canonChoice, setCanonChoice] = useState<"demote" | "delete">("demote");
  const [demoteTargetId, setDemoteTargetId] = useState(detail.volumes?.[0]?.id ?? "");
  const [deleteBlocked, setDeleteBlocked] = useState<{
    count: number;
    targetOnly: boolean;
    targetTitle?: string | undefined;
  } | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);

  const trimmedTitle = title.trim();
  const trimmedDescription = description.trim() === "" ? null : description.trim();
  const dirty = trimmedTitle !== detail.title || trimmedDescription !== (detail.description ?? null);

  function save() {
    // The save stands disabled on an empty title, so no empty-title
    // branch can be reached here; the carried title is the trimmed one.
    setSaveError(null);
    const variables: { seriesId: string; title?: string; description?: string | null } = {
      seriesId: detail.id,
    };
    if (trimmedTitle !== detail.title) variables.title = trimmedTitle;
    if (trimmedDescription !== (detail.description ?? null)) {
      variables.description = trimmedDescription;
    }
    updateSeries.mutate(variables, {
      onError: (error) =>
        setSaveError(refusalStatus(error) === 409 ? "duplicate" : "failed"),
    });
  }

  function openDelete() {
    setDeleteError(false);
    setDeleteBlocked(null);
    // Without volumes there is no demote target: deleting is the only
    // honest default, and the demote option itself hides below.
    setCanonChoice((detail.volumes?.length ?? 0) === 0 ? "delete" : "demote");
    setDemoteTargetId(detail.volumes?.[0]?.id ?? "");
    setConfirmOpen(true);
  }

  function confirmDelete() {
    setDeleteError(false);
    setDeleteBlocked(null);
    // With canon standing, the choice is explicit (Decision 3 = A): the
    // demote target volume or the canon's deletion - never a bare call
    // the server would refuse. Without canon the delete stays bare.
    const variables: {
      seriesId: string;
      canonAction?: "demote" | "delete";
      demoteToNovelId?: string;
    } = { seriesId: detail.id };
    if (detail.canon_count > 0) {
      variables.canonAction = canonChoice;
      if (canonChoice === "demote" && demoteTargetId !== "") {
        variables.demoteToNovelId = demoteTargetId;
      }
    }
    deleteSeries.mutate(variables, {
      onSuccess: () => {
        // Gate the reads and retain this canvas detail before the dialog
        // close re-renders mounted observers and before navigation
        // unmounts them (#1460).
        onDeleted(detail);
        setConfirmOpen(false);
        void navigate({ to: "/" });
      },
      onError: (error, variables) => {
        const blockers = (
          error as { blockers?: { novel_id?: string; count: number }[] }
        ).blockers;
        const count = blockers?.reduce((sum, row) => sum + row.count, 0) ?? 0;
        const canonCount = (error as { canonCount?: number }).canonCount ?? 0;
        if (count > 0) {
          // Target-only blockers read the target catalog line
          // (Greptile round 2 NEW-2, localized round 3; HeyDeer N1): it
          // names the target's own overlay(s) — plural by count — where
          // the mixed case renders the neutral count line covering every
          // blocking volume. Rule 5: the
          // words are catalog copy, never the API's English detail.
          const targetId = variables.demoteToNovelId ?? demoteTargetId;
          const targetOnly =
            targetId !== "" &&
            blockers !== undefined &&
            blockers.length > 0 &&
            blockers.every((row) => row.novel_id === targetId);
          const targetTitle = targetOnly
            ? (detail.volumes ?? []).find((volume) => volume.id === targetId)?.title
            : undefined;
          setDeleteBlocked({ count, targetOnly, targetTitle });
        } else if (canonCount > 0) {
          // A bare delete met canon this detail did not show: refetch so
          // the demote-or-delete choice appears in this same dialog.
          void queryClient.invalidateQueries({ queryKey: ["series", detail.id] });
        } else {
          setDeleteError(true);
        }
      },
    });
  }

  const volumes = detail.volumes ?? [];

  return (
    <>
      <h1 className="sr-only">{detail.title}</h1>

      {/* The series header — the editable title and description. */}
      <header className="space-y-4 rounded-[var(--radius-surface)] border border-border bg-surface-container-low p-6 shadow-card">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
          <div className="md:col-span-7">
            <Input
              id="series-title"
              label={t("writing.series.titleLabel")}
              type="text"
              maxLength={200}
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                setSaveError(null);
              }}
              className={`${SERIF} text-lg text-primary`}
            />
          </div>
          <div className="md:col-span-5">
            <Input
              id="series-description"
              label={t("writing.series.descriptionLabel")}
              multiline
              rows={3}
              value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                setSaveError(null);
              }}
              className="resize-y leading-relaxed"
            />
          </div>
        </div>
        {saveError !== null && (
          <p role="alert" className="text-meta text-danger">
            {saveError === "duplicate"
              ? t("writing.settings.seriesDuplicate")
              : t("writing.series.error")}
          </p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-meta text-muted">
            {t("writing.shelf.metrics.books", { count: detail.volume_count })}
          </span>
          <Button
            variant="primary"
            size="md"
            busy={updateSeries.isPending}
            busyLabel={t("writing.settings.busy")}
            disabled={!dirty || trimmedTitle === ""}
            onClick={save}
          >
            <Icon name="check" size={14} />
            {t("writing.workspace.crud.save")}
          </Button>
        </div>
      </header>

      {/* The volumes in number order. */}
      <section aria-labelledby="series-volumes-heading" className="space-y-4">
        <h2 id="series-volumes-heading" className={`${SERIF} text-title font-semibold text-primary`}>
          {t("writing.series.volumes.heading")}
        </h2>
        {volumes.length === 0 ? (
          <p className="rounded-[var(--radius-surface)] border border-dashed border-border bg-surface-container-lowest p-6 text-body text-muted">
            {t("writing.series.empty")}
          </p>
        ) : (
          <ul className="space-y-3">
            {volumes.map((volume) => (
              <VolumeRow key={`${volume.id}:${volume.series_volume ?? "x"}`} volume={volume} seriesId={detail.id} />
            ))}
          </ul>
        )}
      </section>

      {/* The shared canon summary (Contract 2.6 Task 3): every canon row
          of the series, read through the knowledge door, each linking
          into the first volume's dossiers where the row stands as
          series canon. Honest empty and error faces, never a placeholder
          list. */}
      <section aria-labelledby="series-canon-heading" className="space-y-3 border-t border-rule pt-6">
        <h2 id="series-canon-heading" className={`${SERIF} text-title font-semibold text-primary`}>
          {t("writing.series.canon.heading")}
        </h2>
        {deleted && shownCanon === undefined ? null : !deleted && canon.isPending ? (
          <p role="status" className="text-meta text-muted">
            {t("writing.series.loading")}
          </p>
        ) : !deleted && canon.isError ? (
          <p role="alert" className="text-meta text-danger">
            {t("writing.series.canon.loadError")}
          </p>
        ) : (Array.isArray(shownCanon) ? shownCanon : []).length === 0 ? (
          <p data-testid="series-canon-empty" className="text-body text-muted">
            {t("writing.series.canon.empty")}
          </p>
        ) : (
          <ul className="space-y-2">
            {(Array.isArray(shownCanon) ? shownCanon : []).map((row) => (
              <li
                key={row.id}
                data-testid="series-canon-row"
                className="flex flex-wrap items-center gap-2 rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-3 shadow-card"
              >
                {volumes[0] !== undefined ? (
                  <Link
                    to="/novels/$novelId/knowledge/dossiers"
                    params={{ novelId: volumes[0].id }}
                    className={`text-emph font-medium text-foreground transition-colors hover:text-primary ${FOCUS} rounded-[var(--radius-sm)]`}
                  >
                    {row.name}
                  </Link>
                ) : (
                  <span className="text-emph font-medium text-foreground">{row.name}</span>
                )}
                <span
                  data-testid="series-canon-badge"
                  className="rounded-[var(--radius-sm)] bg-secondary/15 px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider text-foreground"
                >
                  {t("writing.series.canon.badge")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <SeriesVoicePanel seriesId={detail.id} deleted={deleted} />

      <footer className="border-t border-rule pt-6">
        <Button variant="destructive" size="md" onClick={openDelete}>
          {t("writing.series.delete")}
        </Button>
      </footer>

      {confirmOpen && (
        <Dialog
          role="alertdialog"
          title={t("writing.series.delete.title")}
          closeLabel={t("writing.workspace.crud.close")}
          onClose={() => setConfirmOpen(false)}
          closeDisabled={deleteSeries.isPending}
          scrimDismiss={!deleteSeries.isPending}
          initialFocusRef={cancelRef}
          footer={
            <>
              <Button
                ref={cancelRef}
                variant="secondary"
                size="sm"
                disabled={deleteSeries.isPending}
                onClick={() => setConfirmOpen(false)}
              >
                {t("writing.workspace.crud.cancel")}
              </Button>
              <Button
                variant="destructive"
                size="sm"
                busy={deleteSeries.isPending}
                busyLabel={t("writing.workspace.crud.deleteBusy")}
                onClick={confirmDelete}
              >
                {t("writing.series.deleteConfirm")}
              </Button>
            </>
          }
        >
          <p className="text-body leading-relaxed text-foreground">
            {t("writing.series.delete.body", { title: detail.title })}
          </p>
          {detail.canon_count > 0 && (
            <fieldset className="mt-4 space-y-3">
              <legend className="text-label font-semibold text-foreground">
                {t("writing.series.delete.canonHeading", { count: detail.canon_count })}
              </legend>
              <div className="space-y-2">
                {volumes.length > 0 && (
                  <label className="flex items-center gap-2 text-body text-foreground">
                    <input
                      type="radio"
                      name="series-canon-action"
                      data-testid="series-delete-canon-demote"
                      checked={canonChoice === "demote"}
                      onChange={() => setCanonChoice("demote")}
                    />
                    {t("writing.series.delete.demoteOption")}
                  </label>
                )}
                {canonChoice === "demote" && volumes.length > 0 && (
                  <label className="block pl-6 text-body text-foreground">
                    {t("writing.series.delete.demoteTarget")}{" "}
                    <select
                      data-testid="series-delete-demote-target"
                      value={demoteTargetId}
                      onChange={(event) => setDemoteTargetId(event.target.value)}
                      className="rounded-[var(--radius-control)] border border-border bg-card px-2 py-1 text-body text-foreground"
                    >
                      {volumes.map((volume) => (
                        <option key={volume.id} value={volume.id}>
                          {volume.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <label className="flex items-center gap-2 text-body text-foreground">
                  <input
                    type="radio"
                    name="series-canon-action"
                    data-testid="series-delete-canon-delete"
                    checked={canonChoice === "delete"}
                    onChange={() => setCanonChoice("delete")}
                  />
                  {t("writing.series.delete.deleteOption")}
                </label>
                {canonChoice === "delete" && (
                  <p className="pl-6 text-meta text-muted">
                    {t("writing.series.delete.deleteWarning")}
                  </p>
                )}
              </div>
            </fieldset>
          )}
          {deleteBlocked !== null && (
            <p role="alert" data-testid="series-delete-blocked" className="mt-3 text-meta text-danger">
              {deleteBlocked.targetOnly && deleteBlocked.targetTitle
                ? t("writing.series.delete.blockedTarget", {
                    count: deleteBlocked.count,
                    title: deleteBlocked.targetTitle,
                  })
                : t("writing.series.delete.blocked", { count: deleteBlocked.count })}
            </p>
          )}
          {deleteError && (
            <p role="alert" className="text-meta text-danger">
              {t("writing.series.deleteError")}
            </p>
          )}
        </Dialog>
      )}
    </>
  );
}

function VolumeRow({ volume, seriesId }: { volume: SeriesVolume; seriesId: string }) {
  const t = useTranslation();
  const updateNovel = useUpdateNovel(volume.id);
  const [volumeRaw, setVolumeRaw] = useState(
    volume.series_volume != null ? String(volume.series_volume) : "",
  );
  const [volumeError, setVolumeError] = useState<"invalid" | "duplicate" | "failed" | null>(null);
  const [unlinkBlockedCount, setUnlinkBlockedCount] = useState<number | null>(null);

  const parsed = parseVolume(volumeRaw);
  const result = progress(volume.word_count, volume.target_words);
  const volumeDirty = parsed !== "invalid" && parsed !== volume.series_volume;

  // A volume write moves the canvas' own read (number, order, progress):
  // refetch this series' detail beside the novels family the hook frees.
  function refetchSeries() {
    void queryClient.invalidateQueries({ queryKey: ["series", seriesId] });
  }

  function saveVolume() {
    if (parsed === "invalid") {
      setVolumeError("invalid");
      return;
    }
    setVolumeError(null);
    setUnlinkBlockedCount(null);
    updateNovel.mutate(
      { series_volume: parsed },
      {
        onSuccess: refetchSeries,
        onError: (error) =>
          setVolumeError(refusalStatus(error) === 409 ? "duplicate" : "failed"),
      },
    );
  }

  function unlink() {
    setVolumeError(null);
    setUnlinkBlockedCount(null);
    updateNovel.mutate(
      { series_id: null, series_volume: null },
      {
        onSuccess: refetchSeries,
        onError: (error) => {
          // A canon-blocked unlink names its blockers by their 409 shape;
          // only the duplicate-volume 409 keeps the duplicate sentence.
          const blocked = canonBlockerCount(error);
          if (blocked > 0) setUnlinkBlockedCount(blocked);
          else setVolumeError(refusalStatus(error) === 409 ? "duplicate" : "failed");
        },
      },
    );
  }

  return (
    <li className="space-y-3 rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-4 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Link
            to="/novels/$novelId"
            params={{ novelId: volume.id }}
            className={`text-emph font-medium text-foreground transition-colors hover:text-primary ${FOCUS} rounded-[var(--radius-sm)]`}
          >
            {volume.title}
          </Link>
          <StatusPill status={volume.status} />
        </div>
        <Button
          variant="ghost"
          size="sm"
          aria-label={t("writing.series.unlinkLabel", { title: volume.title })}
          busy={updateNovel.isPending}
          busyLabel={t("writing.workspace.crud.deleteBusy")}
          onClick={unlink}
        >
          {t("writing.series.unlink")}
        </Button>
      </div>
      {volume.blurb != null && (
        <p className={`${SERIF} line-clamp-2 text-body italic leading-relaxed text-muted`}>
          {volume.blurb}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-32">
          <Input
            id={`volume-${volume.id}`}
            label={`${t("writing.settings.volumeLabel")}: ${volume.title}`}
            {...(volumeError === "invalid" ? { error: t("writing.settings.volumeInvalid") } : {})}
            type="text"
            inputMode="numeric"
            value={volumeRaw}
            onChange={(event) => {
              setVolumeRaw(event.target.value);
              setVolumeError(null);
              setUnlinkBlockedCount(null);
            }}
            className="text-center font-mono tabular-nums"
          />
        </div>
        <Button
          variant="secondary"
          size="sm"
          aria-label={t("writing.series.volumeSaveLabel", { title: volume.title })}
          busy={updateNovel.isPending}
          busyLabel={t("writing.settings.busy")}
          disabled={!volumeDirty}
          onClick={saveVolume}
        >
          {t("writing.workspace.crud.save")}
        </Button>
        <div className="min-w-40 flex-1 space-y-1.5">
          <div className="flex items-center gap-3">
            <span className="text-meta tabular-nums text-muted">
              {volume.target_words != null
                ? t("writing.shelf.words.pair", { count: volume.word_count, target: volume.target_words })
                : t("writing.shelf.words.count", { count: volume.word_count })}
            </span>
            {result !== null && (
              <span className="text-label font-semibold tabular-nums text-foreground">
                {t("writing.shelf.card.percent", { percent: result.percent })}
              </span>
            )}
          </div>
          <ProgressTrack
            wordCount={volume.word_count}
            targetWords={volume.target_words}
            trackClass="h-1.5 bg-surface-container-highest"
          />
        </div>
      </div>
      {volumeError !== null && volumeError !== "invalid" && (
        <p role="alert" className="text-meta text-danger">
          {volumeError === "duplicate"
            ? t("writing.series.errorDuplicateVolume")
            : t("writing.series.error")}
        </p>
      )}
      {unlinkBlockedCount !== null && (
        <p role="alert" data-testid="series-volume-unlink-blocked" className="text-meta text-danger">
          {t("writing.series.unlinkBlocked", { count: unlinkBlockedCount })}
        </p>
      )}
    </li>
  );
}

/** The series voice panel (Contract 2.6 Task 5): the series-level
 *  ``writing.continuation`` override, read and written through the
 *  prompts door at the series scope. Volumes inherit it behind their
 *  own row and ahead of the global tier — unless a volume opted out
 *  in its book settings. The draft stands local until Speichern; a
 *  gate refusal keeps it and shows the error line. */
function SeriesVoicePanel({ seriesId, deleted }: { seriesId: string; deleted: boolean }) {
  const t = useTranslation();
  const prompt = useSeriesPromptQuery(seriesId, deleted);
  const lastPrompt = useRef(prompt.data);
  if (prompt.data !== undefined) lastPrompt.current = prompt.data;
  const savePrompt = useSaveSeriesPrompt();
  const resetPrompt = useResetSeriesPrompt();
  const [draft, setDraft] = useState<string | null>(null);
  const [notice, setNotice] = useState<"saved" | "failed" | null>(null);

  const detail = deleted ? (lastPrompt.current ?? prompt.data) : prompt.data;
  const seriesContent =
    detail?.override?.scope === "series" ? detail.override.content : null;
  // Seeded from the effective template (Greptile F4): with no series
  // override the draft starts at what a render would use now - the
  // global tier, else bundled - never at an empty field a blind save
  // would replace the whole continuation template from. Dirty is
  // measured against this seeded baseline, so the untouched seed never
  // enables Save; a reset clears the local draft (and deletes any
  // series override), returning the field to the inherited effective.
  const seeded = seriesContent ?? detail?.effective_content ?? "";
  const text = draft ?? seeded;
  const dirty = text !== seeded && text.trim() !== "";
  const busy = savePrompt.isPending || resetPrompt.isPending;

  function save() {
    if (!dirty || busy) return;
    setNotice(null);
    savePrompt.mutate(
      { seriesId, content: text },
      {
        onSuccess: () => {
          setDraft(null);
          setNotice("saved");
        },
        onError: () => setNotice("failed"),
      },
    );
  }

  function reset() {
    if (busy) return;
    setNotice(null);
    resetPrompt.mutate(
      { seriesId },
      {
        onSuccess: () => setDraft(null),
        onError: () => setNotice("failed"),
      },
    );
  }

  return (
    <section aria-labelledby="series-voice-heading" className="space-y-3 border-t border-rule pt-6">
      <h2 id="series-voice-heading" className={`${SERIF} text-title font-semibold text-primary`}>
        {t("writing.series.voice.heading")}
      </h2>
      <p className="text-body text-muted">{t("writing.series.voice.description")}</p>
      {!deleted && prompt.isPending ? (
        <p className="text-meta text-muted">{t("writing.series.loading")}</p>
      ) : !deleted && (prompt.isError || detail === undefined) ? (
        <div className="space-y-2">
          <p role="alert" className="text-meta text-danger">
            {t("writing.series.voice.error")}
          </p>
          <Button variant="secondary" size="sm" onClick={() => void prompt.refetch()}>
            {t("writing.series.voice.retry")}
          </Button>
        </div>
      ) : detail === undefined ? null : (
        <div className="space-y-3">
          <p data-testid="series-voice-state" className="text-meta text-muted">
            {seriesContent !== null
              ? t("writing.series.voice.active")
              : t("writing.series.voice.none")}
          </p>
          <div className="space-y-1.5">
            <label htmlFor="series-voice-prompt" className="block text-label font-medium text-foreground">
              {t("writing.series.voice.label")}
            </label>
            <textarea
              id="series-voice-prompt"
              rows={6}
              value={text}
              placeholder={detail.bundled_content.slice(0, 240)}
              disabled={busy}
              onChange={(event) => {
                setDraft(event.target.value);
                setNotice(null);
              }}
              className={`w-full rounded-[var(--radius-control)] border border-border bg-card px-3 py-2 font-mono text-body text-foreground ${FOCUS}`}
            />
            <p className="text-meta text-muted">{t("writing.series.voice.replacesNote")}</p>
          </div>
          {notice === "saved" && (
            <p role="status" className="text-meta text-muted">
              {t("writing.series.voice.saved")}
            </p>
          )}
          {notice === "failed" && (
            <p role="alert" className="text-meta text-danger">
              {t("writing.series.voice.error")}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              size="md"
              busy={savePrompt.isPending}
              busyLabel={t("writing.settings.busy")}
              disabled={!dirty || busy}
              onClick={save}
            >
              {t("writing.series.voice.save")}
            </Button>
            {seriesContent !== null && (
              <Button
                variant="secondary"
                size="md"
                busy={resetPrompt.isPending}
                busyLabel={t("writing.settings.busy")}
                disabled={busy}
                onClick={reset}
              >
                {t("writing.series.voice.reset")}
              </Button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}