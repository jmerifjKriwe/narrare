/**
 * The embedding catalog card, split out of embeddingSection.tsx: the
 * model catalog browser the section mounts above the profiles.
 */

import { useEffect, useRef, useState } from "react";
import { queryClient } from "@shell/lib/query";
import { useLocalizedError } from "@shell/lib/api/errors";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { Button } from "@shell/ui/button";
import { Icon } from "@shell/ui/icons";
import { Spinner } from "@shell/ui/spinner";
import {
  formatSize,
  useEmbeddingActivateEntry,
  useEmbeddingDownload,
  useEmbeddingDownloadJob,
  type CatalogEntry,
  type WireError,
} from "../embeddingQuery";
import { BUTTON, CHIP, FOCUS, entryName, isCatalogKey } from "./embeddingShared";


/** One catalogue card: the entry's facts, its state's footer, and the
 *  section's own download ask with its job poll. An activation refusal
 *  bubbles to the section's notice form — one face for the family, fed by
 *  the localized reader (the sources page's pattern). */
export function CatalogCard({
  entry,
  position,
  activeModel,
  onActivateAsk,
}: {
  entry: CatalogEntry;
  position: number;
  activeModel: string | null;
  /** The ask's own answer, null when a new attempt starts: a refusal names
   *  the failure of THE attempt, and the next attempt replaces it. */
  onActivateAsk: (error: WireError | null) => void;
}) {
  const t = useTranslation();
  const [licence, setLicence] = useState(false);
  // The card's own download ask: the enqueue's job id, polled until it
  // settles. A card the section never asked shows no downloading face.
  const [jobId, setJobId] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  // The F2 face rides the partial→verified transition through the card's
  // own ask: the card said „von Hand gelegt“, the ask checked and adopted
  // it — the card's own story, restated.
  const [adopted, setAdopted] = useState(false);
  const wasPartial = useRef(false);
  const download = useEmbeddingDownload();
  const activate = useEmbeddingActivateEntry();
  const nameRefusal = useLocalizedError();
  const job = useEmbeddingDownloadJob(jobId);

  useEffect(() => {
    const row = job.data;
    if (row === undefined) return;
    if (row.status === "done") {
      setJobId(null);
      setAdopted(wasPartial.current);
      void queryClient.invalidateQueries({ queryKey: ["settings-embedding-catalog"] });
    } else if (row.status === "failed") {
      setJobId(null);
      setFailed(true);
    }
  }, [job.data]);

  const downloading = download.isPending || jobId !== null;
  const licensed = entry.license_accepted_at !== null;
  const gated = entry.license_requires_acceptance && !licensed;
  const blocked = entry.state === "unavailable" || (gated && !licence);
  const isActive = activeModel !== null && activeModel === entry.id;
  const busy = activate.isPending;

  function askDownload() {
    setFailed(false);
    wasPartial.current = entry.state === "partial";
    download.mutate(
      { entryId: entry.id, acceptLicense: licence || licensed },
      { onSuccess: ({ job_id }) => setJobId(job_id) },
    );
  }

  const name = entryName(entry, t);
  const metaSegments =
    entry.variant !== null
      ? [t("settings.ai.embedding.catalog.meta", { variant: entry.variant, size: formatSize(entry.bytes), count: entry.dimensions })]
      : [formatSize(entry.bytes), t("settings.ai.embedding.active.dimensions", { count: entry.dimensions })];

  return (
    <article
      data-testid={`embedding-catalog-${entry.id}`}
      className={`flex flex-col justify-between gap-3 rounded-[var(--radius-surface)] border bg-card p-5 shadow-card ${
        position === 0 ? "border-primary" : "border-border"
      }`}
    >
      <div className="space-y-1.5">
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-emph font-semibold text-foreground">{name}</h3>
          {position === 0 && (
            <span className={`shrink-0 bg-secondary-container text-secondary-container-foreground ${CHIP}`}>
              {t("settings.ai.embedding.catalog.recommended")}
            </span>
          )}
        </div>
        <p className="text-meta tabular-nums text-muted">{metaSegments.join(" · ")}</p>
        {(entry.languages_key !== null && isCatalogKey(entry.languages_key)) || entry.languages.length > 0 ? (
          <p className="text-body text-muted">
            {entry.languages_key !== null && isCatalogKey(entry.languages_key)
              ? t(entry.languages_key)
              : entry.languages.join(", ")}
          </p>
        ) : null}
        {entry.min_ram_mb !== null && entry.min_disk_mb !== null && (
          <p className="text-meta tabular-nums text-muted">
            {t("settings.ai.embedding.catalog.minimums", {
              ram: formatSize(entry.min_ram_mb * 1024 * 1024),
              disk: formatSize(entry.min_disk_mb * 1024 * 1024),
            })}
          </p>
        )}
        {entry.license_url !== null ? (
          <a
            href={entry.license_url}
            target="_blank"
            rel="noreferrer"
            className={`inline-flex min-h-6 items-center gap-1 text-meta text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            <Icon name="openInNew" size={12} />
            {entry.license_key !== null && isCatalogKey(entry.license_key) ? t(entry.license_key) : entry.license_id}
          </a>
        ) : (
          <p className="text-meta text-muted">
            {entry.license_key !== null && isCatalogKey(entry.license_key) ? t(entry.license_key) : entry.license_id}
          </p>
        )}
        {gated && (
          <div className="flex flex-wrap items-center gap-2 pt-1.5">
            <label className="flex min-h-6 cursor-pointer select-none items-center gap-2">
              <input
                type="checkbox"
                data-testid={`embedding-license-${entry.id}`}
                checked={licence}
                onChange={(event) => setLicence(event.target.checked)}
                className={`h-4 w-4 accent-primary ${FOCUS}`}
              />
              <span className="text-meta text-foreground">{t("settings.ai.embedding.catalog.acceptLicense")}</span>
            </label>
            <span className={`${CHIP} bg-surface-container text-muted`}>{t("settings.ai.embedding.catalog.licenseMissing")}</span>
          </div>
        )}
        {licensed && (
          <p className="pt-1.5">
            <span className={`${CHIP} bg-success/10 text-success`}>{t("settings.ai.embedding.catalog.licenseAccepted")}</span>
          </p>
        )}
        {adopted && entry.state === "ready" && (
          <p className="pt-1.5">
            <span className={`${CHIP} bg-success/10 text-success`}>{t("settings.ai.embedding.catalog.adopted")}</span>
          </p>
        )}
      </div>

      <div className="flex items-center justify-between gap-3 border-t border-rule pt-3">
        {downloading ? (
          <div className="w-full space-y-1.5" data-testid={`embedding-downloading-${entry.id}`}>
            {/* The state line — the card IS downloading while its job runs. */}
            <div className="flex items-center gap-2">
              <span className="text-primary">
                <Spinner />
              </span>
              <span className="text-meta text-muted">{t("settings.ai.embedding.catalog.downloading")}</span>
            </div>
            <div className="flex items-center gap-2.5">
              <div className="h-2 flex-1 overflow-hidden rounded-full bg-surface-container">
                <div className="h-full rounded-full bg-primary" style={{ width: `${job.data?.progress ?? 0}%` }} />
              </div>
              <span className="text-meta font-medium tabular-nums text-foreground">
                {t("settings.ai.embedding.catalog.progress", {
                  percent: formatNumber(job.data?.progress ?? 0),
                  done: Math.round((entry.bytes * (job.data?.progress ?? 0)) / 100 / 1_000_000),
                  total: Math.round(entry.bytes / 1_000_000),
                })}
              </span>
            </div>
          </div>
        ) : (
          <>
            {failed ? (
              <span className={`${CHIP} bg-danger/10 text-danger`}>{t("settings.ai.embedding.catalog.failed")}</span>
            ) : entry.state === "ready" ? (
              isActive ? (
                <span className={`${CHIP} bg-success/10 text-success`}>
                  <Icon name="checkCircle" size={14} />
                  {t("settings.ai.embedding.catalog.active")}
                </span>
              ) : (
                <span className={`${CHIP} bg-success/10 text-success`}>
                  <Icon name="checkCircle" size={14} />
                  {t("settings.ai.embedding.catalog.verified", { size: formatSize(entry.bytes) })}
                </span>
              )
            ) : entry.state === "partial" ? (
              <span className={`${CHIP} bg-warning/10 text-warning`}>{t("settings.ai.embedding.catalog.partial")}</span>
            ) : (
              <span className={`${CHIP} bg-surface-container text-muted`}>{t("settings.ai.embedding.catalog.notDownloaded")}</span>
            )}
            {isActive ? (
              <button type="button" disabled className={`cursor-not-allowed rounded-[var(--radius-sm)] bg-surface-container px-3.5 py-1 text-label text-muted opacity-70 ${FOCUS}`}>
                {t("settings.ai.embedding.catalog.active")}
              </button>
            ) : entry.state === "ready" ? (
              <Button
                type="button"
                variant="primary"
                size="xs"
                data-testid={`embedding-activate-${entry.id}`}
                busy={busy}
                busyLabel={t("settings.ai.embedding.catalog.activating")}
                disabled={busy}
                onClick={() => {
                  // The new ask retires the standing refusal before the wire
                  // answers it — a refusal names THE attempt, the next
                  // attempt replaces it.
                  onActivateAsk(null);
                  activate.mutate(
                    { entryId: entry.id, name },
                    { onSuccess: () => setAdopted(false), onError: (cause) => onActivateAsk(cause) },
                  );
                }}
              >
                {t("settings.ai.embedding.catalog.activate")}
              </Button>
            ) : (
              <button
                type="button"
                data-testid={`embedding-download-${entry.id}`}
                disabled={blocked}
                onClick={askDownload}
                className={BUTTON}
              >
                {t("settings.ai.embedding.catalog.download")}
              </button>
            )}
          </>
        )}
      </div>
      {failed && !downloading && (
        <div className="flex justify-end">
          <button type="button" onClick={askDownload} className={BUTTON}>
            <Icon name="refresh" size={13} />
            {t("settings.ai.embedding.catalog.retry")}
          </button>
        </div>
      )}
      {download.isError && (
        /* The enqueue's refusal in the usual notice form — a dead click is
           not an answer, the same rule the collected re-embed ask obeys. */
        <div
          role="alert"
          data-testid={`embedding-download-refusal-${entry.id}`}
          className="rounded-[var(--radius-sm)] border border-danger/40 bg-panel px-3 py-2"
        >
          <p className="text-meta text-danger">{nameRefusal(download.error)}</p>
        </div>
      )}
    </article>
  );
}
