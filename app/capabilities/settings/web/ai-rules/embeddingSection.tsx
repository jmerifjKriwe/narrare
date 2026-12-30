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

import { useEffect, useRef, useState } from "react";
import { queryClient } from "@shell/lib/query";
import { useLocalizedError } from "@shell/lib/api/errors";
import { formatDate, formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { Button } from "@shell/ui/button";
import { Icon } from "@shell/ui/icons";
import { Spinner } from "@shell/ui/spinner";
import {
  EMBEDDING_KEYS,
  useActivateEmbeddingProfile,
  useDeleteEmbeddingProfile,
  useEmbeddingCatalog,
  useEmbeddingProfiles,
  useEmbeddingState,
  useReembed,
  useTestEmbeddingProfile,
  type EmbeddingProfile,
  type WireError,
} from "../embeddingQuery";
import { DeleteConfirmDialog } from "./DeleteConfirmDialog";
import { CatalogCard } from "./catalogCard";
import { EndpointFormCard } from "./endpointFormCard";
import { ProfileRow } from "./profileRow";
import { BUTTON, CHIP, PRIMARY_BUTTON, CheckStamp, TestRefusalFace } from "./embeddingShared";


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
  // The refusals name the row that asked — keyed by id AND surface, so one
  // refused delete or test never paints a neighbour (the notice form on the
  // row itself) and an active profile's card and row stay one alert apart.
  const [deleteError, setDeleteError] = useState<{ id: string; error: WireError } | null>(null);
  const [testError, setTestError] = useState<{ id: string; surface: "card" | "row"; error: WireError } | null>(null);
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
          <div role="alert" data-testid="embedding-error" className="flex items-center justify-between gap-3 rounded-[var(--radius-control)] border border-danger/40 bg-panel px-4 py-3">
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
            <div data-testid="embedding-job-running" className="space-y-2.5 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-card">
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
            <div data-testid="embedding-job-done" className="space-y-1 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-card">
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
            <div data-testid="embedding-job-stopped" className="space-y-3 rounded-[var(--radius-surface)] border border-danger/40 border-t-2 border-t-danger bg-card p-5 shadow-card">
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
            <div data-testid="embedding-active-card" className="flex flex-col justify-between gap-4 rounded-[var(--radius-surface)] border border-border bg-card p-6 shadow-card sm:flex-row sm:items-center">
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
                <Button
                  type="button"
                  variant="secondary"
                  size="xs"
                  data-testid="embedding-active-test"
                  busy={test.isPending && test.variables?.id === active.id}
                  busyLabel={t("settings.ai.embedding.profiles.testing")}
                  disabled={test.isPending && test.variables?.id === active.id}
                  onClick={() => {
                    setTestError(null);
                    test.mutate(
                      { id: active.id },
                      { onError: (cause) => setTestError({ id: active.id, surface: "card", error: cause }) },
                    );
                  }}
                >
                  {active.last_checked_at !== null && active.last_check_ok === false
                    ? t("settings.ai.embedding.profiles.retest")
                    : t("settings.ai.embedding.profiles.test")}
                </Button>
                <CheckStamp profile={active} />
              </div>
              {testError?.id === active.id && testError.surface === "card" && (
                <div className="w-full">
                  <TestRefusalFace error={testError.error} />
                </div>
              )}
            </div>
          ) : data.state.source === "environment" ? (
            <div data-testid="embedding-active-environment" className="space-y-2 rounded-[var(--radius-surface)] border border-outline-variant bg-card p-5 shadow-card">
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
                className="rounded-[var(--radius-sm)] border border-danger/40 bg-panel px-3 py-2"
              >
                <p className="text-meta text-danger">
                  {activationRefusal.status === 409 && typeof activationRefusal.detail === "string"
                    ? t("settings.ai.embedding.profiles.activateConflict")
                    : nameRefusal(activationRefusal)}
                </p>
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
                      { onError: (cause) => setTestError({ id, surface: "row", error: cause }) },
                    );
                  }}
                  onActivate={(id) => {
                    setDeleteError(null);
                    setTestError(null);
                    setActivationRefusal(null);
                    activateProfile.mutate(
                      { id },
                      { onError: (cause) => setActivationRefusal(cause) },
                    );
                  }}
                  onDelete={(profile) => {
                    setDeleteError(null);
                    setTestError(null);
                    setDeleteTarget(profile);
                  }}
                  deleteError={deleteError?.id === profile.id ? deleteError.error : null}
                  testError={testError?.id === profile.id && testError.surface === "row" ? testError.error : null}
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
