import { useCallback, useEffect, useRef, useState } from "react";

import { client } from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";
import { formatNumber } from "@shell/lib/format";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { catalogs } from "@shell/lib/generated/catalogs";
import { Icon } from "@shell/ui/icons";

import { peekSecrets, setSecrets } from "../../connectionSecrets";
import type { WizardPatch, WizardState } from "../../wizardState";

/**
 * The connection step's embedding face (spec §5.6, boards 1–4 and 7 of the
 * `narrare-connection-step` round): the catalogue cards from
 * `GET /api/settings/embedding-catalog` — the catalogue's first entry is the
 * preselected card, its radio riding the selection dot (a radio that wrapped
 * the whole card would nest the licence link, the acceptance checkbox and
 * the buttons inside an interactive role; the card itself stays the pointer
 * click surface) —, the acceptance checkbox that always shows on a gated,
 * selected card (owner decision 2026-12-07, D2 — face 2 is the canonical
 * gate drawing), the download through the wizard's own doors
 * (`POST /api/setup/embeddings/{entry_id}/download`, progress polled on
 * `GET /api/setup/embeddings/downloads/{job_id}`), and the green probe via
 * the catalogue branch of the by-value probe — the activation's own check,
 * dimension and latency, nothing stored. „Benutzerdefiniert" (owner
 * decision D4, both halves of this step) offers the endpoint form instead —
 * base URL, optional key, model, optional dimensions — probed by value.
 *
 * Every non-secret answer rides the wizard's address through `update`; the
 * endpoint key lives only in `connectionSecrets.ts`. The green verdict is
 * voided the moment any of its inputs moves — the selection, the mode, the
 * endpoint fields, the key — so the step's "Weiter" gate can never stand on
 * a stale probe; it reports upward through `onGreen`, the gate's second
 * half alongside `LlmFace`'s.
 *
 * Honest states throughout (the settings section's rules, same boards'
 * authority): a download the face never asked is not drawn; the download
 * board's „aktuelle Datei" line is not ported — no wire answer serves the
 * current file; the catalogue read's failure notice belongs to the
 * catalogue mode — the own endpoint form stays usable whatever the read
 * answered; a running download is its entry's own face, and the other
 * cards keep theirs while it runs; failures and the failed presets-style
 * reads appear in the app's usual notice form.
 */

/** The shell's focus ring, every control this face offers. */
const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

/** The form's input face, the settings provider form's own. */
const INPUT =
  "h-9 w-full rounded border border-border bg-surface-container-lowest px-3 text-body text-foreground outline-none transition-shadow focus:border-focus focus:ring-1 focus:ring-focus";

/** The secondary button: the probes and the download, the boards' bordered
 *  card-colored shape in the app's tokens. */
const SECONDARY = `inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-label font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;

const CHIP = "inline-flex items-center gap-1 rounded px-2 py-0.5 text-meta font-medium";

/** The catalogue card's row, the wire's own shape. */
type CatalogEntry = components["schemas"]["CatalogEntryRead"];

/** How often the installation job's progress is polled. */
const POLL_MS = 800;

/** The presets' note-key precedent: a wire-carried catalog key renders as
 *  catalog text; a key the catalogs do not carry renders as nothing rather
 *  than as a broken lookup. */
function isCatalogKey(key: string): key is MessageKey {
  return key in catalogs.en;
}

/** The decimal byte formatter the boards' sizes speak (2,4 GB · 599 MB) —
 *  the settings section's own `formatSize`, copied per rule 1 (setup never
 *  imports settings); a future consolidation can move it to the shell. */
function formatSize(bytes: number): string {
  if (bytes < 1000) return `${formatNumber(bytes)} B`;
  if (bytes < 1_000_000) return `${formatNumber(bytes / 1000, { maximumFractionDigits: 1 })} KB`;
  if (bytes < 1_000_000_000) return `${formatNumber(Math.round(bytes / 1_000_000))} MB`;
  return `${formatNumber(bytes / 1_000_000_000, { maximumFractionDigits: 1 })} GB`;
}

/** A probe's answer: nothing, running, green with its dimension and latency,
 *  or red with the endpoint's own sentence when it named one. */
type Probe =
  | { status: "idle" }
  | { status: "probing" }
  | { status: "ok"; dim: number | null; ms: number }
  | { status: "failed"; error: string | null };

const IDLE: Probe = { status: "idle" };

export function EmbeddingFace({
  state,
  update,
  onGreen,
}: {
  state: WizardState;
  update: (patch: WizardPatch) => void;
  /** The step's gate listens here: true only while the last probe stands. */
  onGreen: (green: boolean) => void;
}) {
  const t = useTranslation();
  const [catalog, setCatalog] = useState<CatalogEntry[] | null>(null);
  const [catalogFailed, setCatalogFailed] = useState(false);
  const [probe, setProbe] = useState<Probe>(IDLE);
  // The running download is anchored to its entry — id and the entry it is
  // about — so the progress face renders on that card, selected or not,
  // with that entry's bytes; selection stays free during the job.
  const [job, setJob] = useState<{ id: string; entryId: string } | null>(null);
  const [failedEntryId, setFailedEntryId] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  // The download ask's own in-flight flag, anchored the same way: the clicked
  // button closes the moment its ask fires, so a double click cannot enqueue
  // two jobs — the poll takes over once the 202 names the job.
  const [busyEntryId, setBusyEntryId] = useState<string | null>(null);
  const [licence, setLicence] = useState(false);
  const mountedRef = useRef(true);
  const probeSeq = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  /** The catalogue read: the one GET the cards need. No user rows sit
   *  behind it, so it answers on a pre-setup instance. Re-run when a
   *  download settles so the card's state chip tells the fresh truth. */
  const reload = useCallback(async () => {
    try {
      const { data, response } = await client.GET("/api/settings/embedding-catalog");
      if (!mountedRef.current) return;
      if (response.ok && data && data.length > 0) setCatalog(data);
      else setCatalogFailed(true);
    } catch {
      if (mountedRef.current) setCatalogFailed(true);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  // The address holds no default entry: once the catalogue stands, the first
  // one is materialized into it (the canon-default pattern) — a refresh lands
  // on the selection the cards show. The arrival ref keeps StrictMode's
  // double effect to one write.
  const arrivalRef = useRef(false);
  useEffect(() => {
    if (arrivalRef.current || state.catalog !== null) return;
    const first = catalog?.[0];
    if (first === undefined) return;
    arrivalRef.current = true;
    update({ catalog: first.id });
  }, [catalog, state.catalog, update]);

  const selected = catalog?.find((entry) => entry.id === state.catalog) ?? null;

  /** A green verdict covers exactly the inputs it probed; any move re-arms
   *  the strip and closes the gate's embedding half. */
  function clearProbe() {
    probeSeq.current += 1;
    setProbe((current) => (current.status === "idle" ? current : IDLE));
    onGreen(false);
  }

  function choose(entryId: string) {
    // The tick is consent to one entry's licence terms — it must not ride
    // the selection to another gated entry's download, so a different
    // choice starts unticked.
    if (entryId !== state.catalog) setLicence(false);
    clearProbe();
    update({ catalog: entryId });
  }

  function chooseMode(mode: "catalog" | "endpoint") {
    if (mode === state.embedMode) return;
    clearProbe();
    update({ embedMode: mode });
  }

  /** The endpoint key field's only destination — the DOM holds the typing,
   *  the store holds the value; no React state, no address, no storage. */
  function writeKey(value: string) {
    setSecrets({ embedKey: value === "" ? undefined : value });
    clearProbe();
  }

  const catalogMode = state.embedMode === "catalog";
  const gated = selected !== null && selected.license_requires_acceptance && selected.license_accepted_at === null;
  const downloadBlocked = gated && !licence;
  // One download at a time: every download button closes behind any ask or
  // running job. The faces themselves are per-entry (see `downloadingHere`).
  const downloading = job !== null || busyEntryId !== null;

  /** The by-value probe. Catalogue mode posts the entry's id — the check is
   *  the activation's own; endpoint mode posts the form by value. The key
   *  rides from the store, never from state; a refusal (422) and any other
   *  fault land on the red face with the backend's own sentence when it
   *  named one. A late answer to an abandoned check is dropped. */
  async function runProbe() {
    const at = ++probeSeq.current;
    setProbe({ status: "probing" });
    const key = peekSecrets().embedKey;
    const body = catalogMode
      ? { catalog_id: state.catalog ?? "" }
      : {
          kind: "openai-compatible" as const,
          base_url: state.embedUrl.trim(),
          api_key: key ?? "",
          model: state.embedModel.trim(),
          // The create schema's name gate demands a non-empty label
          // (min_length 1); the probe stores nothing, so the localized
          // entry name is a throwaway label, never a saved row's.
          name: t("setup.connection.embed.probeName"),
          // Under exactOptionalPropertyTypes an unset truncation hint omits
          // the key instead of carrying undefined into the probe body —
          // absent is the wire's own meaning of "no hint".
          ...(state.embedDimensions !== null ? { dimensions: state.embedDimensions } : {}),
        };
    try {
      const { data, error, response } = await client.POST("/api/settings/embedding-profiles/probe", { body });
      if (!mountedRef.current || probeSeq.current !== at) return;
      if (response.ok && data?.ok === true) {
        setProbe({ status: "ok", dim: data.dimension, ms: data.latency_ms });
        onGreen(true);
        return;
      }
      // The real reason is data, not a guess: the catalogue probe's refusals
      // and the activation check's own failure arrive as the refusal's
      // sentence (HTTP error body's `detail`), the endpoint branch's failed
      // probe as the 200-carried `error`.
      const errorBody = error as unknown as { detail?: unknown } | undefined;
      const named =
        !response.ok && typeof errorBody?.detail === "string"
          ? errorBody.detail
          : response.ok && data
            ? data.error
            : null;
      setProbe({ status: "failed", error: named ?? null });
      onGreen(false);
    } catch {
      if (!mountedRef.current || probeSeq.current !== at) return;
      setProbe({ status: "failed", error: null });
      onGreen(false);
    }
  }

  /** The wizard's own download: the acceptance rides the ask, the 202 hands
   *  back the job — anchored to the entry it installs — and the card polls
   *  it until it settles. The ask closes the button behind itself; a failed
   *  ask names itself on that entry's card; a settled job re-asks the
   *  catalogue, so the card's chip tells the fresh truth. */
  function askDownload(entry: CatalogEntry) {
    setFailedEntryId(null);
    setBusyEntryId(entry.id);
    void (async () => {
      try {
        const { data, response } = await client.POST("/api/setup/embeddings/{entry_id}/download", {
          params: { path: { entry_id: entry.id } },
          body: { accept_license: licence || entry.license_accepted_at !== null },
        });
        if (!mountedRef.current) return;
        if (response.ok && data) setJob({ id: data.job_id, entryId: entry.id });
        else setFailedEntryId(entry.id);
      } catch {
        if (mountedRef.current) setFailedEntryId(entry.id);
      } finally {
        if (mountedRef.current) setBusyEntryId(null);
      }
    })();
  }

  // The installation job's poll: one ask on set, then on a timer, until the
  // job settles. done re-asks the catalogue (the state flips to ready);
  // failed names itself on the job's own card and keeps the card's story. A
  // poll that outlives the face is dropped.
  useEffect(() => {
    if (job === null) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const poll = async () => {
      try {
        const { data, response } = await client.GET("/api/setup/embeddings/downloads/{job_id}", {
          params: { path: { job_id: job.id } },
        });
        if (gone) return;
        if (!response.ok || !data) {
          setJob(null);
          setFailedEntryId(job.entryId);
          return;
        }
        if (data.status === "done") {
          setJob(null);
          setProgress(100);
          void reload();
        } else if (data.status === "failed") {
          setJob(null);
          setFailedEntryId(job.entryId);
        } else {
          if (data.progress !== null) setProgress(data.progress);
          timer = setTimeout(() => void poll(), POLL_MS);
        }
      } catch {
        if (!gone) {
          setJob(null);
          setFailedEntryId(job.entryId);
        }
      }
    };
    void poll();
    return () => {
      gone = true;
      if (timer !== null) clearTimeout(timer);
    };
  }, [job, reload]);

  return (
    <div className="space-y-4">
      {/* The source segment — the app's own segmented idiom (aria-pressed
          buttons; the draft's tablist had no panels to own, and the repo
          keeps no tabs precedent). D4 names the own entry
          „Benutzerdefiniert" in both halves of this step. */}
      <div className="inline-flex self-start rounded-lg border border-border bg-surface-container-low p-0.5">
        <button
          type="button"
          aria-pressed={catalogMode}
          onClick={() => chooseMode("catalog")}
          className={`rounded px-3 py-1 text-label transition-colors ${
            catalogMode
              ? "border border-border bg-card text-foreground"
              : `text-muted hover:text-foreground ${FOCUS}`
          }`}
        >
          {t("setup.connection.embed.mode.catalog")}
        </button>
        <button
          type="button"
          aria-pressed={!catalogMode}
          onClick={() => chooseMode("endpoint")}
          className={`rounded px-3 py-1 text-label transition-colors ${
            !catalogMode
              ? "border border-border bg-card text-foreground"
              : `text-muted hover:text-foreground ${FOCUS}`
          }`}
        >
          {t("setup.connection.embed.mode.endpoint")}
        </button>
      </div>

      {catalogMode && catalogFailed ? (
        // The catalogue read failed: the app's usual notice, not silence —
        // in catalogue mode. The own endpoint form below stays usable
        // regardless of the read's outcome.
        <div role="alert" className="rounded border border-danger/40 bg-panel px-3 py-2">
          <p className="text-meta text-danger">{t("setup.connection.embed.readFailed")}</p>
        </div>
      ) : catalogMode ? (
        <div
          role="radiogroup"
          aria-label={t("setup.connection.embed.title")}
          className="grid grid-cols-1 gap-4 md:grid-cols-2"
        >
          {(catalog ?? []).map((entry, position) => {
            const isSelected = selected !== null && selected.id === entry.id;
            const licensed = entry.license_accepted_at !== null;
            const entryGated = entry.license_requires_acceptance && !licensed;
            const downloadable = entry.state === "absent" || entry.state === "partial";
            // The faces are the entry's own: the progress block and the
            // failure chip belong to the card they are about, selected or
            // not — selection stays free while a download runs.
            const downloadingHere =
              (job !== null && job.entryId === entry.id) || busyEntryId === entry.id;
            const failedHere = failedEntryId === entry.id;
            return (
              <article
                key={entry.id}
                data-testid={`embed-card-${entry.id}`}
                onClick={() => choose(entry.id)}
                className={`flex cursor-pointer flex-col justify-between gap-3 rounded-xl border bg-card p-4 shadow-sm transition-colors ${
                  isSelected
                    ? "border-primary ring-1 ring-primary/15"
                    : "border-border hover:bg-panel"
                } ${downloadingHere ? "cursor-default" : ""}`}
              >
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      {/* The selection control is the card's radio — the dot,
                          named by the card title — not the whole card: a radio
                          wrapping the card would nest the licence link, the
                          acceptance checkbox and the download/probe buttons
                          inside an interactive role (axe nested-interactive).
                          The card stays the pointer click surface; this is its
                          keyboard-reachable radio. */}
                      <div
                        role="radio"
                        aria-checked={isSelected}
                        aria-labelledby={`embed-card-${entry.id}-name`}
                        tabIndex={0}
                        data-testid={`embed-choice-${entry.id}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          choose(entry.id);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            choose(entry.id);
                          }
                        }}
                        className={`flex h-4 w-4 shrink-0 cursor-pointer items-center justify-center rounded-full border ${FOCUS} ${
                          isSelected ? "border-primary" : "border-outline-variant"
                        }`}
                      >
                        {isSelected && (
                          <span aria-hidden="true" className="h-2 w-2 rounded-full bg-primary" />
                        )}
                      </div>
                      <h3
                        id={`embed-card-${entry.id}-name`}
                        className="text-emph font-semibold text-foreground"
                      >
                        {entry.label_key !== null && isCatalogKey(entry.label_key)
                          ? t(entry.label_key)
                          : entry.id}
                      </h3>
                    </div>
                    {position === 0 && (
                      <span className={`shrink-0 bg-secondary-container text-secondary-container-foreground ${CHIP}`}>
                        {t("setup.connection.embed.recommended")}
                      </span>
                    )}
                  </div>
                  <p className="text-meta tabular-nums text-muted">
                    {entry.variant !== null
                      ? t("setup.connection.embed.meta", {
                          variant: entry.variant,
                          size: formatSize(entry.bytes),
                          count: entry.dimensions,
                        })
                      : `${formatSize(entry.bytes)} · ${t("setup.connection.embed.dimensionsLabel", { count: entry.dimensions })}`}
                  </p>
                  {(entry.languages_key !== null && isCatalogKey(entry.languages_key)) ||
                  entry.languages.length > 0 ? (
                    <p className="text-body text-muted">
                      {entry.languages_key !== null && isCatalogKey(entry.languages_key)
                        ? t(entry.languages_key)
                        : entry.languages.join(", ")}
                    </p>
                  ) : null}
                  {entry.min_ram_mb !== null && entry.min_disk_mb !== null && (
                    <p className="text-meta tabular-nums text-muted">
                      {t("setup.connection.embed.minimums", {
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
                      onClick={(event) => event.stopPropagation()}
                      className={`inline-flex items-center gap-1 text-meta text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
                    >
                      <Icon name="openInNew" size={12} />
                      {entry.license_key !== null && isCatalogKey(entry.license_key)
                        ? t(entry.license_key)
                        : entry.license_id}
                    </a>
                  ) : (
                    <p className="text-meta text-muted">
                      {entry.license_key !== null && isCatalogKey(entry.license_key)
                        ? t(entry.license_key)
                        : entry.license_id}
                    </p>
                  )}
                  {/* D2: the checkbox always shows on a gated, selected card
                      that has a download to gate — face 2 is the canonical
                      gate drawing. A hand-installed ready card carries no
                      download, so no unlock stands waiting on the tick (the
                      probe is the card's own door and stays enabled). */}
                  {isSelected && entryGated && downloadable && (
                    <label className="flex cursor-pointer select-none items-center gap-2 pt-1.5">
                      <input
                        type="checkbox"
                        data-testid={`embed-licence-${entry.id}`}
                        checked={licence}
                        onChange={(event) => setLicence(event.target.checked)}
                        onClick={(event) => event.stopPropagation()}
                        className={`h-4 w-4 accent-primary ${FOCUS}`}
                      />
                      <span className="text-meta text-foreground">
                        {t("setup.connection.embed.acceptLicense")}
                      </span>
                    </label>
                  )}
                  {isSelected && licensed && (
                    <p className="pt-1.5">
                      <span className={`${CHIP} bg-success/10 text-success`}>
                        {t("setup.connection.embed.licenceAccepted")}
                      </span>
                    </p>
                  )}
                </div>

                <div className="flex flex-col items-start gap-1.5 border-t border-rule pt-3">
                  {downloadingHere ? (
                    <div className="w-full space-y-1.5" data-testid={`embed-downloading-${entry.id}`}>
                      <div className="flex items-center gap-2.5">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-surface-container">
                          <div
                            className="h-full rounded-full bg-primary transition-[width]"
                            style={{ width: `${progress}%` }}
                          />
                        </div>
                        <span className="text-label tabular-nums text-foreground">
                          {formatNumber(progress)} %
                        </span>
                      </div>
                      <span className="text-meta tabular-nums text-foreground">
                        {t("setup.connection.embed.progress", {
                          done: Math.round((entry.bytes * progress) / 100 / 1_000_000),
                          total: Math.round(entry.bytes / 1_000_000),
                        })}
                      </span>
                    </div>
                  ) : (
                    <>
                      {failedHere && (
                        <span className={`${CHIP} bg-danger/10 text-danger`}>
                          {t("setup.connection.embed.downloadFailed")}
                        </span>
                      )}
                      {entry.state === "ready" ? (
                        <span className={`${CHIP} bg-success/10 text-success`}>
                          <Icon name="checkCircle" size={14} />
                          {t("setup.connection.embed.verified", { size: formatSize(entry.bytes) })}
                        </span>
                      ) : entry.state === "partial" ? (
                        <span className={`${CHIP} bg-warning/10 text-warning`}>
                          {t("setup.connection.embed.partial")}
                        </span>
                      ) : (
                        <span className={`${CHIP} bg-surface-container text-muted`}>
                          {t("setup.connection.embed.notDownloaded")}
                        </span>
                      )}
                      {/* The download is the selected card's own ask, and only
                          while something is missing — a ready card shows only
                          its verified chip (board 4). The licence gates it
                          (board 2's hint under the disabled button). */}
                      {isSelected && downloadable ? (
                        <button
                          type="button"
                          data-testid={`embed-download-${entry.id}`}
                          disabled={downloadBlocked || downloading}
                          onClick={(event) => {
                            event.stopPropagation();
                            askDownload(entry);
                          }}
                          className={`${SECONDARY} self-start disabled:cursor-not-allowed disabled:opacity-60`}
                        >
                          {t("setup.connection.embed.download")}
                        </button>
                      ) : (
                        !isSelected && (
                          <button
                            type="button"
                            disabled
                            className={`${SECONDARY} cursor-not-allowed self-start opacity-60`}
                          >
                            {t("setup.connection.embed.download")}
                          </button>
                        )
                      )}
                      {isSelected && entryGated && !licence && downloadable && (
                        <span className="text-meta text-muted">
                          {t("setup.connection.embed.licenceHint")}
                        </span>
                      )}
                    </>
                  )}

                  {/* The probe strip on the selected card — the boards'
                      three states; the entry must be on disk to be probed.
                      An unrelated card's download does not close it. */}
                  {isSelected && !downloadingHere && (
                    <div className="mt-1 flex w-full items-center border-t border-rule pt-3">
                      {probe.status === "failed" ? (
                        <div className="flex w-full flex-col gap-3 rounded-lg border border-danger/35 bg-danger/10 px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                          <div className="flex items-start gap-2.5 text-danger sm:items-center">
                            <span className="mt-0.5 shrink-0 sm:mt-0">
                              <Icon name="warning" size={18} />
                            </span>
                            <span className="flex flex-col gap-0.5">
                              <span className="text-label text-danger">
                                {t("setup.connection.embed.failed")}
                              </span>
                              {probe.error !== null && probe.error !== "" && (
                                <span className="text-meta text-danger">{probe.error}</span>
                              )}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              void runProbe();
                            }}
                            className={`${SECONDARY} shrink-0`}
                          >
                            {t("setup.connection.embed.retry")}
                          </button>
                        </div>
                      ) : probe.status === "ok" ? (
                        <p className="flex items-center gap-1.5 text-meta font-medium text-success tabular-nums">
                          <Icon name="checkCircle" size={16} />
                          <span>
                            {probe.dim !== null
                              ? t("setup.connection.embed.ok", { dim: probe.dim, ms: probe.ms })
                              : t("setup.connection.embed.okNoDim", { ms: probe.ms })}
                          </span>
                        </p>
                      ) : (
                        <button
                          type="button"
                          data-testid={`embed-probe-${entry.id}`}
                          onClick={(event) => {
                            event.stopPropagation();
                            void runProbe();
                          }}
                          disabled={entry.state !== "ready" || probe.status === "probing"}
                          className={`${SECONDARY} ${entry.state !== "ready" || probe.status === "probing" ? "cursor-not-allowed opacity-60" : ""}`}
                        >
                          <span className="text-primary">
                            <Icon name="spark" size={16} />
                          </span>
                          <span>
                            {probe.status === "probing"
                              ? t("setup.connection.embed.probing")
                              : t("setup.connection.embed.probe")}
                          </span>
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        /* „Benutzerdefiniert" (D4): the endpoint form, board 7 — the fields,
           the container and mask hints, the by-value probe. The hints sit
           outside their labels, so a field's accessible name stays its own. */
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-x-6 gap-y-4 md:grid-cols-2">
            <div className="space-y-1">
              <label>
                <span className="mb-1 block text-label font-medium text-foreground">
                  {t("setup.connection.embed.endpoint.baseUrl")}
                </span>
                <input
                  id="embed-base-url"
                  type="text"
                  value={state.embedUrl}
                  onChange={(event) => {
                    clearProbe();
                    update({ embedUrl: event.target.value });
                  }}
                  className={`${INPUT} font-mono text-meta`}
                />
              </label>
              <span className="block text-meta leading-relaxed text-muted">
                {t("setup.connection.embed.endpoint.containerHint")}
              </span>
            </div>

            <div className="space-y-1">
              <label>
                <span className="mb-1 block text-label font-medium text-foreground">
                  {t("setup.connection.embed.endpoint.apiKey")}
                </span>
                <input
                  id="embed-api-key"
                  type="password"
                  autoComplete="off"
                  onChange={(event) => writeKey(event.target.value)}
                  className={INPUT}
                />
              </label>
              <span className="block text-meta leading-relaxed text-muted">
                {t("setup.connection.embed.endpoint.keyHint")}
              </span>
            </div>

            <div className="space-y-1">
              <label>
                <span className="mb-1 block text-label font-medium text-foreground">
                  {t("setup.connection.embed.endpoint.model")}
                </span>
                <input
                  id="embed-model"
                  type="text"
                  value={state.embedModel}
                  onChange={(event) => {
                    clearProbe();
                    update({ embedModel: event.target.value });
                  }}
                  className={INPUT}
                />
              </label>
              <span className="block text-meta leading-relaxed text-muted">
                {t("setup.connection.embed.endpoint.modelHint")}
              </span>
            </div>

            <div className="space-y-1">
              <label>
                <span className="mb-1 block text-label font-medium text-foreground">
                  {t("setup.connection.embed.endpoint.dimensions")}
                </span>
                <input
                  id="embed-dimensions"
                  type="number"
                  min={1}
                  value={state.embedDimensions ?? ""}
                  onChange={(event) => {
                    clearProbe();
                    const parsed = Number.parseInt(event.target.value, 10);
                    update({ embedDimensions: Number.isNaN(parsed) || parsed < 1 ? null : parsed });
                  }}
                  className={INPUT}
                />
              </label>
            </div>
          </div>

          <div className="flex items-center border-t border-rule pt-4">
            {probe.status === "failed" ? (
              <div className="flex w-full flex-col gap-3 rounded-lg border border-danger/35 bg-danger/10 px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-2.5 text-danger sm:items-center">
                  <span className="mt-0.5 shrink-0 sm:mt-0">
                    <Icon name="warning" size={18} />
                  </span>
                  <span className="flex flex-col gap-0.5">
                    <span className="text-label text-danger">
                      {t("setup.connection.embed.failed")}
                    </span>
                    {probe.error !== null && probe.error !== "" && (
                      <span className="text-meta text-danger">{probe.error}</span>
                    )}
                  </span>
                </div>
                <button type="button" onClick={() => void runProbe()} className={`${SECONDARY} shrink-0`}>
                  {t("setup.connection.embed.retry")}
                </button>
              </div>
            ) : probe.status === "ok" ? (
              <p className="flex items-center gap-1.5 text-meta font-medium text-success tabular-nums">
                <Icon name="checkCircle" size={16} />
                <span>
                  {probe.dim !== null
                    ? t("setup.connection.embed.ok", { dim: probe.dim, ms: probe.ms })
                    : t("setup.connection.embed.okNoDim", { ms: probe.ms })}
                </span>
              </p>
            ) : (
              <button
                type="button"
                data-testid="embed-endpoint-probe"
                onClick={() => void runProbe()}
                disabled={
                  state.embedUrl.trim() === "" ||
                  state.embedModel.trim() === "" ||
                  probe.status === "probing"
                }
                className={`${SECONDARY} ${
                  state.embedUrl.trim() === "" ||
                  state.embedModel.trim() === "" ||
                  probe.status === "probing"
                    ? "cursor-not-allowed opacity-60"
                    : ""
                }`}
              >
                <span className="text-primary">
                  <Icon name="spark" size={16} />
                </span>
                <span>
                  {probe.status === "probing"
                    ? t("setup.connection.embed.probing")
                    : t("setup.connection.embed.probe")}
                </span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
