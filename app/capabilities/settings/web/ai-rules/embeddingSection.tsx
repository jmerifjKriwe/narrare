/**
 * The „3. Einbettung" section (PR 2b Task 4) — the approved Stitch boards
 * (narrare-embedding-settings, owner checkpoint 2026-12-06) ported onto the
 * shell's tokens, under the W8 header authority: the draft's chrome is not
 * ported, the section's own cards are. The port follows the plan's i18n
 * table where a draft text differs (deviation b), and owner decision 3
 * over the main board's button where the active card is concerned
 * (deviation a): the active entry's card reads „Aktiv" on a disabled
 * button, never a second activation.
 *
 * The section takes no props and owns its three reads (the catalog
 * listing, the profile rows, the corpus's embedding state) and their
 * writes; it gates its own rendering on them, so the page's reads
 * conjunction for the four shipped sections stays untouched. Honest
 * states throughout:
 *
 * - The download card tracks the section's own ask: the enqueue's 202
 *   hands back the job, the card polls it, and the catalog listing is
 *   re-asked when the job settles. A download the section never asked is
 *   not drawn — no read answers „a download is running“ beyond the job
 *   the section itself holds.
 * - No wire answer serves the current file of a running download, the
 *   free/needed/reserve numbers of a full disk, or the document title a
 *   stopped re-embed stopped at — the draft's lines claiming them are not
 *   ported; the failed download and the standing stale warning carry the
 *   consequence in the read's own words.
 * - The stamp is one check's truth (A6, decision 6): „Noch nicht geprüft“,
 *   „geprüft vor …“ / „Nicht erreicht · vor …“, absolute after 24 h —
 *   never a health badge.
 * - Deletes ride the confirm dialog; the two refusal families (the count
 *   guard, the active guard — owner decision 3) appear in the app's usual
 *   notice form on the row that asked.
 */
import { useEffect, useRef, useState, type FormEvent } from "react";

import { queryClient } from "@shell/lib/query";
import { useLocalizedError } from "@shell/lib/api/errors";
import { formatDate, formatNumber } from "@shell/lib/format";
import { formatRelative } from "@shell/lib/time";
import { catalogs } from "@shell/lib/generated/catalogs";
import { useTranslation } from "@shell/lib/i18n";
import type { MessageKey } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";

import {
  EMBEDDING_KEYS,
  formatSize,
  useActivateEmbeddingProfile,
  useCreateEmbeddingProfile,
  useDeleteEmbeddingProfile,
  useEmbeddingActivateEntry,
  useEmbeddingCatalog,
  useEmbeddingDownload,
  useEmbeddingDownloadJob,
  useEmbeddingProfiles,
  useEmbeddingProbe,
  useEmbeddingState,
  useReembed,
  useTestEmbeddingProfile,
  type CatalogEntry,
  type EmbeddingProfile,
  type EmbeddingTestResult,
  type WireError,
} from "../embeddingQuery";

import { DeleteConfirmDialog } from "./DeleteConfirmDialog";
import { FamilyFace } from "./providersSection";

const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

const INPUT =
  "h-9 w-full rounded border border-border bg-surface-container-lowest px-3 text-body text-foreground outline-none transition-shadow focus:border-focus focus:ring-1 focus:ring-focus";

const BUTTON =
  `inline-flex items-center gap-1.5 rounded border border-border bg-card px-3 py-1 text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;

const PRIMARY_BUTTON =
  `inline-flex items-center gap-1.5 rounded bg-primary px-3.5 py-1 text-label font-semibold text-primary-foreground shadow-sm transition-colors hover:opacity-95 ${FOCUS}`;

const GHOST_BUTTON =
  `inline-flex items-center gap-1 rounded border border-danger/40 px-2.5 py-1 text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`;

const CHIP = "inline-flex items-center gap-1 rounded px-2 py-0.5 text-meta font-medium";

/** The licence notice key rides the wire as a string; the catalog's own key
 *  union is the gate (the presets' note-key precedent): a key the catalogs
 *  do not carry renders as the wire's raw id rather than a broken lookup. */
function isCatalogKey(key: string): key is MessageKey {
  return key in catalogs.en;
}

function entryName(entry: CatalogEntry, t: (key: MessageKey, params?: Record<string, string | number>) => string): string {
  return entry.label_key !== null && isCatalogKey(entry.label_key) ? t(entry.label_key) : entry.id;
}

/** The activation refusal's sentence is the localized family — the helper
 *  above is gone; the notice-form face the section renders speaks the
 *  code's own name (the sources page's nameRefusal pattern). */

/** One check's stamp (A6): the wire's pair answers, never a badge. */
function CheckStamp({ profile }: { profile: EmbeddingProfile }) {
  const t = useTranslation();
  if (profile.last_checked_at === null) {
    return (
      <span data-testid="embedding-stamp" className="text-meta text-muted">
        {t("settings.ai.embedding.profiles.neverChecked")}
      </span>
    );
  }
  const absolute = Date.now() - Date.parse(profile.last_checked_at) >= 24 * 60 * 60 * 1000;
  if (absolute) {
    return (
      <span data-testid="embedding-stamp" className="text-meta text-muted">
        {t("settings.ai.embedding.profiles.lastCheckedAt", {
          date: formatDate(profile.last_checked_at, {
            day: "2-digit",
            month: "2-digit",
            year: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          }),
        })}
      </span>
    );
  }
  return (
    <span data-testid="embedding-stamp" className="text-meta text-muted">
      {profile.last_check_ok
        ? t("settings.ai.embedding.profiles.lastChecked", { time: formatRelative(profile.last_checked_at) })
        : t("settings.ai.embedding.profiles.lastCheckFailed", { time: formatRelative(profile.last_checked_at) })}
    </span>
  );
}

/** The delete guards' refusal family, discriminated by the wire's own
 *  shapes (embedding_service.py / router.py): the count object is the
 *  in-use guard's coded 409; the active guard answers the plain-string 409
 *  (owner decision 3's fixed sentence); everything else — the 404, the key
 *  store's 503, the FK backstop's countless object — wears its localized
 *  family, never a guessed sentence. */
function DeleteRefusalFace({ error }: { error: WireError }) {
  const t = useTranslation();
  const nameRefusal = useLocalizedError();
  const detail = error.detail as { count?: unknown } | undefined;
  const count = typeof detail === "object" && detail !== null && typeof detail.count === "number" ? detail.count : null;
  const activeGuard = error.status === 409 && typeof error.detail === "string";
  return (
    <div role="alert" data-testid="embedding-delete-refusal" className="rounded border border-danger/40 bg-panel px-3 py-2">
      <p className="text-meta text-danger">
        {count !== null
          ? t("settings.ai.embedding.profiles.deleteRefused", { count })
          : activeGuard
            ? t("settings.ai.embedding.profiles.deleteActive")
            : nameRefusal(error)}
      </p>
    </div>
  );
}

/** A stored-profile test's refusal: the notice form on the row that asked,
 *  named by the same localized reader as every other family. */
function TestRefusalFace({ error }: { error: WireError }) {
  const nameRefusal = useLocalizedError();
  return (
    <div role="alert" data-testid="embedding-test-refusal" className="rounded border border-danger/40 bg-panel px-3 py-2">
      <p className="text-meta text-danger">{nameRefusal(error)}</p>
    </div>
  );
}

/** The busy face's spinner: a ring with one transparent quarter, turning
 *  (the sources archive's own shape). */
function Spinner() {
  return <span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-current border-t-transparent" />;
}

/** One catalogue card: the entry's facts, its state's footer, and the
 *  section's own download ask with its job poll. An activation refusal
 *  bubbles to the section's notice form — one face for the family, fed by
 *  the localized reader (the sources page's pattern). */
function CatalogCard({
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
      className={`flex flex-col justify-between gap-3 rounded-[var(--radius-surface)] border bg-card p-5 shadow-sm ${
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
            className={`inline-flex items-center gap-1 text-meta text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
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
            <label className="flex cursor-pointer select-none items-center gap-2">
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
              <button type="button" disabled className={`cursor-not-allowed rounded bg-surface-container px-3.5 py-1 text-label text-muted opacity-70 ${FOCUS}`}>
                {t("settings.ai.embedding.catalog.active")}
              </button>
            ) : entry.state === "ready" ? (
              <button
                type="button"
                data-testid={`embedding-activate-${entry.id}`}
                disabled={busy}
                aria-busy={busy}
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
                className={PRIMARY_BUTTON}
              >
                {busy && <Spinner />}
                {busy ? t("settings.ai.embedding.catalog.activating") : t("settings.ai.embedding.catalog.activate")}
              </button>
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
          className="rounded border border-danger/40 bg-panel px-3 py-2"
        >
          <p className="text-meta text-danger">{nameRefusal(download.error)}</p>
        </div>
      )}
    </article>
  );
}

/** One profile row: name, source, the snapshot's facts, the stamp, and the
 *  asks a non-active row owes — activate and, behind the question, delete. */
function ProfileRow({
  profile,
  testingId,
  onTest,
  onActivate,
  onDelete,
  deleteError,
  testError,
  activatingId,
}: {
  profile: EmbeddingProfile;
  testingId: string | null;
  onTest: (id: string) => void;
  onActivate: (id: string) => void;
  onDelete: (profile: EmbeddingProfile) => void;
  deleteError: WireError | null;
  testError: WireError | null;
  activatingId: string | null;
}) {
  const t = useTranslation();
  const sourceKey: MessageKey =
    profile.kind === "onnx" ? "settings.ai.embedding.active.sourceApp" : "settings.ai.embedding.active.sourceEndpoint";
  const metaSegments = [
    profile.model,
    profile.dimensions !== null ? t("settings.ai.embedding.active.dimensions", { count: profile.dimensions }) : null,
    t("settings.ai.embedding.profiles.embeddedCount", { count: profile.embedded_documents }),
  ].filter((segment): segment is string => segment !== null);

  return (
    <div
      data-testid={`embedding-profile-${profile.id}`}
      className={`flex flex-col justify-between gap-3 rounded-[var(--radius-surface)] border bg-card px-4 py-3.5 sm:flex-row sm:items-center ${
        deleteError !== null || testError !== null ? "border-danger/40" : "border-border"
      }`}
    >
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-emph font-semibold text-foreground">{profile.name}</h3>
          {profile.is_active && (
            <span className={`${CHIP} bg-success/10 text-success`}>{t("settings.ai.embedding.profiles.active")}</span>
          )}
          <span className={`${CHIP} bg-surface-container text-muted`}>{t(sourceKey)}</span>
        </div>
        <p className="text-meta tabular-nums text-muted">{metaSegments.join(" · ")}</p>
        {deleteError !== null && <DeleteRefusalFace error={deleteError} />}
        {testError !== null && <TestRefusalFace error={testError} />}
      </div>
      <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
        <button
          type="button"
          data-testid={`embedding-test-${profile.id}`}
          disabled={testingId === profile.id}
          onClick={() => onTest(profile.id)}
          className={BUTTON}
        >
          {testingId === profile.id && <Spinner />}
          {testingId === profile.id
            ? t("settings.ai.embedding.profiles.testing")
            : profile.last_checked_at !== null && profile.last_check_ok === false
              ? t("settings.ai.embedding.profiles.retest")
              : t("settings.ai.embedding.profiles.test")}
        </button>
        <CheckStamp profile={profile} />
        {!profile.is_active && (
          <button
            type="button"
            data-testid={`embedding-profile-activate-${profile.id}`}
            disabled={activatingId === profile.id}
            onClick={() => onActivate(profile.id)}
            className={BUTTON}
          >
            {activatingId === profile.id && <Spinner />}
            {activatingId === profile.id
              ? t("settings.ai.embedding.catalog.activating")
              : t("settings.ai.embedding.profiles.activate")}
          </button>
        )}
        <button
          type="button"
          id={`embedding-profile-delete-${profile.id}`}
          data-testid={`embedding-profile-delete-${profile.id}`}
          onClick={() => onDelete(profile)}
          className={GHOST_BUTTON}
        >
          <Icon name="trash" size={13} />
          {t("settings.ai.embedding.profiles.delete")}
        </button>
      </div>
    </div>
  );
}

/** The endpoint form: the fields, the by-value probe, the immediate
 *  create. Nothing else — the snapshot is born whole. */
function EndpointFormCard() {
  const t = useTranslation();
  const probe = useEmbeddingProbe();
  const create = useCreateEmbeddingProfile();
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("");
  const [dimensions, setDimensions] = useState("");
  const [probeResult, setProbeResult] = useState<EmbeddingTestResult | null>(null);

  function body() {
    const trimmed = dimensions.trim();
    const parsed = trimmed === "" ? null : Number(trimmed);
    return {
      name: name.trim(),
      kind: "openai-compatible" as const,
      base_url: baseUrl.trim(),
      // The key field is write-only `str` on the wire — the empty string is
      // "no key", never null.
      api_key: apiKey,
      model: model.trim(),
      dimensions: parsed !== null && Number.isFinite(parsed) && parsed > 0 ? Math.trunc(parsed) : null,
    };
  }

  function askProbe() {
    probe.mutate(body(), { onSuccess: (outcome) => setProbeResult(outcome) });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(body(), {
      onSuccess: () => {
        setName("");
        setBaseUrl("");
        setApiKey("");
        setModel("");
        setDimensions("");
        setProbeResult(null);
      },
    });
  }

  return (
    <div className="space-y-4 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-sm">
      <div className="space-y-0.5">
        <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.endpoint.title")}</h3>
        <p className="text-meta text-muted">{t("settings.ai.embedding.endpoint.subtitle")}</p>
      </div>
      <form data-testid="embedding-endpoint-form" className="space-y-4" onSubmit={submit}>
        <label className="block space-y-1">
          <span className="block text-label font-medium text-foreground">{t("settings.ai.embedding.endpoint.name")}</span>
          <input
            type="text"
            value={name}
            required
            maxLength={120}
            onChange={(event) => setName(event.target.value)}
            className={INPUT}
          />
        </label>
        <label className="block space-y-1">
          <span className="block text-label font-medium text-foreground">{t("settings.ai.embedding.endpoint.baseUrl")}</span>
          <input
            type="text"
            value={baseUrl}
            required
            onChange={(event) => setBaseUrl(event.target.value)}
            className={`${INPUT} font-mono text-meta`}
          />
        </label>
        <label className="block space-y-1">
          <span className="block text-label font-medium text-foreground">{t("settings.ai.embedding.endpoint.apiKey")}</span>
          <input
            type="password"
            value={apiKey}
            autoComplete="off"
            onChange={(event) => setApiKey(event.target.value)}
            className={INPUT}
          />
        </label>
        <span className="block text-[11px] text-muted">{t("settings.ai.embedding.endpoint.apiKeyHint")}</span>
        <label className="block space-y-1">
          <span className="block text-label font-medium text-foreground">{t("settings.ai.embedding.endpoint.model")}</span>
          <input
            type="text"
            value={model}
            required
            onChange={(event) => setModel(event.target.value)}
            className={INPUT}
          />
        </label>
        <label className="block space-y-1">
          <span className="block text-label font-medium text-foreground">{t("settings.ai.embedding.endpoint.dimensions")}</span>
          <input
            type="text"
            inputMode="numeric"
            value={dimensions}
            onChange={(event) => setDimensions(event.target.value)}
            className={INPUT}
          />
        </label>
        <p className="text-meta leading-relaxed text-muted">{t("settings.ai.embedding.endpoint.containerHint")}</p>
        {probe.isError && <FamilyFace error={probe.error} />}
        {create.isError && <FamilyFace error={create.error} />}
        {probeResult !== null && (
          <div
            data-testid="endpoint-probe-result"
            role="status"
            className={`flex flex-wrap items-center gap-2 rounded border px-3 py-2 ${
              probeResult.ok ? "border-success/40 bg-success/5" : "border-danger/40 bg-panel"
            }`}
          >
            {probeResult.ok ? (
              <>
                <span className="text-success">
                  <Icon name="checkCircle" size={15} />
                </span>
                <span className="text-meta font-medium text-foreground">{t("settings.ai.embedding.profiles.reached")}</span>
                {probeResult.dimension !== null && (
                  <span className="text-meta tabular-nums text-muted">
                    {t("settings.ai.embedding.active.dimensions", { count: probeResult.dimension })}
                  </span>
                )}
                <span className="text-meta tabular-nums text-muted">{formatNumber(probeResult.latency_ms)} ms</span>
              </>
            ) : (
              <>
                <span className="text-danger">
                  <Icon name="warning" size={15} />
                </span>
                <span className="text-meta font-medium text-danger">{t("settings.ai.embedding.profiles.unreachable")}</span>
                <button type="button" onClick={askProbe} className={BUTTON}>
                  <Icon name="refresh" size={13} />
                  {t("settings.ai.embedding.profiles.retest")}
                </button>
              </>
            )}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-3 border-t border-rule pt-3">
          <button
            type="button"
            data-testid="endpoint-probe"
            disabled={probe.isPending}
            aria-busy={probe.isPending}
            onClick={askProbe}
            className={BUTTON}
          >
            {probe.isPending && <Spinner />}
            {probe.isPending ? t("settings.ai.embedding.profiles.testing") : t("settings.ai.embedding.profiles.test")}
          </button>
          <button
            type="submit"
            data-testid="endpoint-submit"
            disabled={create.isPending}
            aria-busy={create.isPending}
            className={PRIMARY_BUTTON}
          >
            {create.isPending && <Spinner />}
            {create.isPending ? t("settings.saving") : t("settings.ai.embedding.endpoint.submit")}
          </button>
        </div>
      </form>
    </div>
  );
}

export function EmbeddingSection() {
  const t = useTranslation();
  const catalog = useEmbeddingCatalog();
  const profiles = useEmbeddingProfiles();
  const state = useEmbeddingState();

  const test = useTestEmbeddingProfile();
  const activateProfile = useActivateEmbeddingProfile();
  const deleteProfile = useDeleteEmbeddingProfile();
  const reembed = useReembed();
  const nameRefusal = useLocalizedError();

  const [deleteTarget, setDeleteTarget] = useState<EmbeddingProfile | null>(null);
  // The refusals name the row that asked — keyed by id, so one refused
  // delete or test never paints a neighbour (the notice form on the row
  // itself). The activation refusal is the section's own face: the flip
  // moves the generation, not one card's fate.
  const [deleteError, setDeleteError] = useState<{ id: string; error: WireError } | null>(null);
  const [testError, setTestError] = useState<{ id: string; error: WireError } | null>(null);
  const [activationRefusal, setActivationRefusal] = useState<WireError | null>(null);

  const data =
    catalog.data !== undefined && profiles.data !== undefined && state.data !== undefined
      ? { catalog: catalog.data, profiles: profiles.data, state: state.data }
      : null;
  const active = data?.profiles.find((profile) => profile.is_active) ?? null;

  function retry() {
    for (const read of [catalog, profiles, state]) {
      if (read.isError) void read.refetch();
    }
    for (const key of EMBEDDING_KEYS.slice(0, 3)) {
      void queryClient.invalidateQueries({ queryKey: key });
    }
  }

  const job = data?.state.job ?? null;
  const jobTotal = job?.total_documents ?? 0;
  const jobMoved = job !== null && jobTotal > 0 ? Math.round(((job.progress ?? 0) * jobTotal) / 100) : 0;

  // A settled re-embed retires its effect once per completion: the rows'
  // embedded_documents are computed live per read, so they went stale while
  // the walk ran (the sources page's own settle pattern — the job id is the
  // once-guard, the profiles key the re-ask).
  const settledJobRef = useRef<string | null>(null);
  useEffect(() => {
    const settled = state.data?.job ?? null;
    if (settled === null || (settled.status !== "done" && settled.status !== "failed")) return;
    if (settledJobRef.current === settled.id) return;
    settledJobRef.current = settled.id;
    void queryClient.invalidateQueries({ queryKey: ["settings-embedding-profiles"] });
  }, [state.data?.job]);

  return (
    <section id="sektion-einbettung" aria-labelledby="ai-rules-embedding-heading" data-testid="embedding-section" className="space-y-4">
      <div className="space-y-1">
        <h2 id="ai-rules-embedding-heading" tabIndex={-1} className="text-title font-semibold text-foreground">
          {t("settings.ai.section.embedding")}
        </h2>
        <p className="text-body text-muted">{t("settings.ai.embedding.subtitle")}</p>
      </div>

      {data === null ? (
        catalog.isError || profiles.isError || state.isError ? (
          <div role="alert" data-testid="embedding-error" className="flex items-center justify-between gap-3 rounded-lg border border-danger/40 bg-panel px-4 py-3">
            <p className="text-meta text-danger">{t("settings.loadFailed")}</p>
            <button type="button" onClick={retry} className={BUTTON}>
              {t("settings.retry")}
            </button>
          </div>
        ) : (
          <p role="status" data-testid="embedding-loading" className="text-meta text-muted">
            {t("settings.loading")}
          </p>
        )
      ) : (
        <div className="space-y-8">
          {/* The stale and job faces — the corpus's own word, above every
              card: a switched profile names the count, the one collected
              ask rides it (decision 5), the last job's face stands beneath. */}
          {data.state.stale_documents > 0 && (
            <div
              data-testid="embedding-stale"
              className="space-y-3 rounded-[var(--radius-surface)] border border-warning/40 border-t-2 border-t-warning bg-surface-container-low p-5"
            >
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 text-warning">
                  <Icon name="warning" size={20} />
                </span>
                <div className="space-y-1">
                  <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.stale.title")}</h3>
                  <p className="text-body text-muted">{t("settings.ai.embedding.stale.body", { count: data.state.stale_documents })}</p>
                </div>
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  data-testid="embedding-reembed"
                  disabled={reembed.isPending}
                  aria-busy={reembed.isPending}
                  onClick={() => reembed.mutate()}
                  className={PRIMARY_BUTTON}
                >
                  {reembed.isPending && <Spinner />}
                  {t("settings.ai.embedding.stale.action", { count: data.state.stale_documents })}
                </button>
              </div>
            </div>
          )}
          {job !== null && (job.status === "running" || job.status === "queued") && (
            <div data-testid="embedding-job-running" className="space-y-2.5 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-sm">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <span className="text-primary">
                    <Spinner />
                  </span>
                  <h3 className="text-emph font-semibold text-foreground">
                    {t("settings.ai.embedding.job.running", { moved: formatNumber(jobMoved), total: jobTotal })}
                  </h3>
                </div>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-surface-container">
                <div className="h-full rounded-full bg-primary" style={{ width: `${job.progress ?? 0}%` }} />
              </div>
              <p className="text-meta text-muted">{t("settings.ai.embedding.job.runningBody")}</p>
            </div>
          )}
          {job !== null && job.status === "done" && jobTotal > 0 && (
            <div data-testid="embedding-job-done" className="space-y-1 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-sm">
              <div className="flex items-center gap-2.5">
                <span className="text-success">
                  <Icon name="checkCircle" size={20} />
                </span>
                <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.job.done")}</h3>
              </div>
              <p className="pl-8 text-body text-muted">{t("settings.ai.embedding.job.doneBody", { total: jobTotal })}</p>
            </div>
          )}
          {job !== null && job.status === "failed" && (
            <div data-testid="embedding-job-stopped" className="space-y-3 rounded-[var(--radius-surface)] border border-danger/40 border-t-2 border-t-danger bg-card p-5 shadow-sm">
              <div className="flex items-center gap-2.5">
                <span className="text-danger">
                  <Icon name="warning" size={20} />
                </span>
                <h3 className="text-emph font-semibold text-danger">{t("settings.ai.embedding.job.stopped")}</h3>
              </div>
              {/* The stopped document's title is the draft's line — no read
                  answers it; the standing stale card names the consequence. */}
              <div className="flex justify-end">
                <button
                  type="button"
                  data-testid="embedding-restart"
                  disabled={reembed.isPending}
                  aria-busy={reembed.isPending}
                  onClick={() => reembed.mutate()}
                  className={BUTTON}
                >
                  {reembed.isPending && <Spinner />}
                  {t("settings.ai.embedding.job.restart")}
                </button>
              </div>
            </div>
          )}
          {reembed.isError && (
            /* The ask's refusal in the usual notice form (decision 3's
               precedent): the coded 409 families the sources page names the
               same way — a dead click is not an answer. */
            <div
              role="alert"
              data-testid="embedding-reembed-refusal"
              className="flex items-start gap-1.5 rounded-[var(--radius-surface)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-3"
            >
              <span className="mt-0.5 shrink-0 text-danger">
                <Icon name="warning" size={14} />
              </span>
              <p className="text-meta leading-tight text-danger">{nameRefusal(reembed.error)}</p>
            </div>
          )}

          {/* 1. The active card — or its honest empty and environment faces. */}
          {data.state.source === "profile" && active !== null ? (
            <div data-testid="embedding-active-card" className="flex flex-col justify-between gap-4 rounded-[var(--radius-surface)] border border-border bg-card p-6 shadow-sm sm:flex-row sm:items-center">
              <div className="space-y-1.5">
                <span className="block text-eyebrow uppercase tracking-wider text-muted">{t("settings.ai.embedding.active.title")}</span>
                <h3 className="text-emph font-semibold text-foreground">{data.state.profile_name ?? active.name}</h3>
                <p className="text-meta text-muted">
                  {[active.model, active.dimensions !== null ? t("settings.ai.embedding.active.dimensions", { count: active.dimensions }) : null]
                    .filter((segment): segment is string => segment !== null)
                    .join(" · ")}
                </p>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <span className={`${CHIP} bg-surface-container-high text-foreground`}>
                    {active.kind === "onnx"
                      ? t("settings.ai.embedding.active.sourceApp")
                      : t("settings.ai.embedding.active.sourceEndpoint")}
                  </span>
                  {active.license_accepted_at !== null && (
                    <span className={`${CHIP} border border-outline-variant/60 bg-surface-container-low text-muted`}>
                      {t("settings.ai.embedding.active.licenseAccepted", {
                        date: formatDate(active.license_accepted_at, { day: "2-digit", month: "2-digit", year: "numeric" }),
                      })}
                    </span>
                  )}
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <button
                  type="button"
                  data-testid="embedding-active-test"
                  disabled={test.isPending && test.variables?.id === active.id}
                  onClick={() => {
                    setTestError(null);
                    test.mutate(
                      { id: active.id },
                      { onError: (cause) => setTestError({ id: active.id, error: cause }) },
                    );
                  }}
                  className={BUTTON}
                >
                  {test.isPending && test.variables?.id === active.id && <Spinner />}
                  {test.isPending && test.variables?.id === active.id
                    ? t("settings.ai.embedding.profiles.testing")
                    : active.last_checked_at !== null && active.last_check_ok === false
                      ? t("settings.ai.embedding.profiles.retest")
                      : t("settings.ai.embedding.profiles.test")}
                </button>
                <CheckStamp profile={active} />
              </div>
              {testError?.id === active.id && (
                <div className="w-full">
                  <TestRefusalFace error={testError.error} />
                </div>
              )}
            </div>
          ) : data.state.source === "environment" ? (
            <div data-testid="embedding-active-environment" className="space-y-2 rounded-[var(--radius-surface)] border border-outline-variant bg-card p-5 shadow-sm">
              <div className="flex flex-wrap items-center gap-3">
                <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.profiles.environment")}</h3>
                <span className={`${CHIP} border border-outline-variant/60 bg-surface-container text-muted`}>
                  {t("settings.ai.embedding.active.sourceEnvironment")}
                </span>
              </div>
              <p className="text-meta text-muted">{t("settings.ai.embedding.profiles.environmentNote")}</p>
              <p className="text-body text-muted">{t("settings.ai.embedding.active.environmentNote")}</p>
            </div>
          ) : (
            <div
              data-testid="embedding-active-none"
              className="flex flex-col items-center justify-center gap-1 rounded-[var(--radius-surface)] border border-dashed border-border bg-surface-container-lowest px-6 py-7 text-center"
            >
              <span className="text-muted">
                <Icon name="archive" size={26} />
              </span>
              <p className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.active.none")}</p>
              <p className="text-meta text-muted">{t("settings.ai.embedding.active.noneBody")}</p>
            </div>
          )}

          {/* 2. The model catalog — the shipped entries in catalog order. */}
          <div className="space-y-3">
            <div className="space-y-0.5">
              <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.catalog.title")}</h3>
              <p className="text-meta text-muted">{t("settings.ai.embedding.catalog.subtitle")}</p>
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {data.catalog.map((entry, index) => (
                <CatalogCard
                  key={entry.id}
                  entry={entry}
                  position={index}
                  activeModel={active?.model ?? null}
                  onActivateAsk={setActivationRefusal}
                />
              ))}
            </div>
            {activationRefusal !== null && (
              /* The activation ask's refusal — the section's own notice
                 form, the localized family (a flip moves the generation). */
              <div
                role="alert"
                data-testid="embedding-activation-refusal"
                className="rounded border border-danger/40 bg-panel px-3 py-2"
              >
                <p className="text-meta text-danger">{nameRefusal(activationRefusal)}</p>
              </div>
            )}
          </div>

          {/* 3. The profile rows, the environment row last — read-only,
              greyed once a profile serves (owner decision 2: no delete). */}
          <div className="space-y-3">
            <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.profiles.title")}</h3>
            <div className="space-y-3">
              {data.profiles.map((profile) => (
                <ProfileRow
                  key={profile.id}
                  profile={profile}
                  testingId={test.isPending ? test.variables?.id ?? null : null}
                  activatingId={activateProfile.isPending ? activateProfile.variables?.id ?? null : null}
                  onTest={(id) => {
                    setTestError(null);
                    test.mutate(
                      { id },
                      { onError: (cause) => setTestError({ id, error: cause }) },
                    );
                  }}
                  onActivate={(id) => {
                    setDeleteError(null);
                    setTestError(null);
                    activateProfile.mutate({ id });
                  }}
                  onDelete={(profile) => {
                    setDeleteError(null);
                    setTestError(null);
                    setDeleteTarget(profile);
                  }}
                  deleteError={deleteError?.id === profile.id ? deleteError.error : null}
                  testError={testError?.id === profile.id ? testError.error : null}
                />
              ))}
              <div
                data-testid="embedding-environment-row"
                className="flex flex-col justify-between gap-2 rounded-[var(--radius-surface)] border border-border bg-card px-4 py-3.5 sm:flex-row sm:items-center"
              >
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-label font-medium text-foreground">{t("settings.ai.embedding.profiles.environment")}</span>
                  <span className={`${CHIP} bg-surface-container-high text-foreground`}>
                    {t("settings.ai.embedding.active.sourceEnvironment")}
                  </span>
                  {/* Greyed once a profile serves — the dimmer chips carry the
                      grey, never an opacity that would sink the ink below AA. */}
                  {active !== null && (
                    <span className={`${CHIP} bg-surface-container text-muted`}>
                      {t("settings.ai.embedding.profiles.environmentUnused")}
                    </span>
                  )}
                </div>
                <span className="text-meta text-muted">{t("settings.ai.embedding.profiles.environmentNote")}</span>
              </div>
            </div>
          </div>

          {/* 4. The endpoint form. */}
          <EndpointFormCard />

          {/* The section's footnote (D9) — the snapshot's own rule. */}
          <p className="border-t border-rule pt-3 text-meta text-muted">{t("settings.ai.embedding.profiles.snapshotNote")}</p>
        </div>
      )}

      {deleteTarget !== null && (
        <DeleteConfirmDialog
          kind="profile"
          name={deleteTarget.name}
          openerId={`embedding-profile-delete-${deleteTarget.id}`}
          onClose={() => setDeleteTarget(null)}
          onConfirm={() => {
            const target = deleteTarget;
            setDeleteTarget(null);
            setDeleteError(null);
            deleteProfile.mutate(
              { id: target.id },
              { onError: (cause) => setDeleteError({ id: target.id, error: cause }) },
            );
          }}
        />
      )}
    </section>
  );
}
