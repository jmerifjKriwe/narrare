/**
 * The Modelle section (W8 Task 9) — the approved draft's second section on
 * the shell's tokens: the registered models' grid with the default badge
 * and its handover, the connection test's running/ok/fail faces, the delete
 * for the non-default models, and the register form with the discovery
 * door.
 *
 * Honest states throughout:
 * - The stat tiles answer the model's own stored columns — an unset column
 *   is the honest „—“ („Keine Angabe“), never a drafted sample number. A
 *   model whose provider is the fake answers local: its inference tile says
 *   so, the provider row's kind being the fact's source.
 * - `in_catalog` and `last_error_code` are read-only marks: the catalog's
 *   check beside the name, the newest failed audit under the card — no
 *   invented „verifiziert“ beyond the fact's own name.
 * - The default model carries no Entfernen: the backend refuses it (409),
 *   and a button that can only ever fail is not drawn. Its assignments'
 *   count is the honest „Gebunden an: N“; a freed model says so.
 * - The draft's header discovery button is not ported: discovery asks ONE
 *   provider's endpoint, and the header named none — the door lives in the
 *   register form, beside the provider select it asks about (the 409 fake
 *   face, the 502 unreachable face, the empty answer's own line).
 * - The register form's provider select resolves its selection against
 *   the CURRENT list: a selection that names nothing (the first visit's
 *   empty answer before any provider existed, a provider since deleted)
 *   falls to the first available one — the shown first row is the value
 *   the submit and the discovery door send, never a ghost the guards
 *   silently swallow. The discovery's answers ride the provider they
 *   were asked about: a selection change hides them by derivation.
 */
import { useState, type FormEvent } from "react";

import type { Assignment, Model, Preset, Provider } from "@shell/lib/api/client";
import { codeOf } from "@shell/lib/api/errors";
import { useProviderFailureText } from "@shell/lib/api/providerFailure";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import type { MessageKey } from "@shell/lib/i18n";
import { Button } from "@shell/ui/button";
import { Icon } from "@shell/ui/icons";

import {
  useCreateModel,
  useDeleteModel,
  useProviderModels,
  useSetDefaultModel,
  useTestModel,
  type WireError,
} from "../aiRulesQuery";
import { FamilyFace, familyKey } from "./providersSection";
import { DeleteConfirmDialog } from "./DeleteConfirmDialog";
import { FOCUS } from "@shell/ui/card";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";

/** The discovery's own family map: a 409 here is the fake's no-endpoint
 *  face, never the delete guard's — the same code means a different refusal
 *  under a different door. */
function discoverFamily(status: number | undefined): MessageKey {
  if (status === 409) return "settings.ai.errors.noEndpoint";
  return familyKey(status);
}

const PRIMARY_BUTTON =
  `inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-4 py-1.5 text-label font-semibold text-primary-foreground shadow-card transition-colors hover:opacity-95 ${FOCUS}`;

/** One tile of the draft's four-cell grid: the eyebrow label over the
 *  stored value, the honest unset where the row answers none. */
function Stat({ label, value, tone }: { label: string; value: string; tone?: "ok" }) {
  return (
    <div className="rounded-[var(--radius-sm)] bg-surface p-2">
      <span className="block text-eyebrow uppercase tracking-wider text-muted">{label}</span>
      <span className={`font-semibold ${tone === "ok" ? "text-success" : "text-foreground"}`}>{value}</span>
    </div>
  );
}

export function ModelsSection({
  models,
  providers,
  presets,
  assignments,
}: {
  models: Model[];
  providers: Provider[];
  presets: Preset[];
  assignments: Assignment[];
}) {
  const t = useTranslation();
  const failureText = useProviderFailureText();
  const createModel = useCreateModel();
  const setDefault = useSetDefaultModel();
  const deleteModel = useDeleteModel();
  const testModel = useTestModel();
  const discover = useProviderModels();

  // The register form's answers and its faces. `open` is the draft's
  // „Modell registrieren“ door; the discovery state lives beside the
  // provider select it asks about.
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [providerId, setProviderId] = useState(providers[0]?.id ?? "");
  const [modelId, setModelId] = useState("");
  // The discovery's answers, keyed to the provider they were asked about:
  // a face never outlives the selection it belongs to — a provider change
  // (the select, or the list moving beneath the form) hides the stale
  // ids and the stale refusal by derivation, nothing cleared by hand.
  const [discovered, setDiscovered] = useState<{ providerId: string; ids: string[] } | null>(null);
  const [discoverError, setDiscoverError] = useState<{ providerId: string; error: WireError } | null>(null);
  const [formError, setFormError] = useState<WireError | null>(null);

  // The test faces and the delete's refusals, per model id — one card's
  // face never bleeds into its neighbours'.
  const [runningId, setRunningId] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [deleteErrors, setDeleteErrors] = useState<Record<string, WireError>>({});
  // The model whose remove button asked: the confirmation stands until its
  // own answer, and no delete rides the button's first click.
  const [deleteTarget, setDeleteTarget] = useState<Model | null>(null);
  const [defaultError, setDefaultError] = useState<WireError | null>(null);

  // The honest bound count: the stored assignments pointing at each model,
  // read once for the grid.
  const boundByModel = new Map<string, number>();
  for (const assignment of assignments) {
    if (assignment.profile_id !== null) {
      boundByModel.set(assignment.profile_id, (boundByModel.get(assignment.profile_id) ?? 0) + 1);
    }
  }

  // The selection, resolved against the current list: a stored selection
  // that names nothing — the empty answer the form was opened under (the
  // first visit, before any provider existed), a provider since deleted —
  // falls to the first available one. The select's visible first row IS
  // the value the submit and the discovery door send: a shown selection
  // that silently returns is the dishonest face this surface does not
  // wear.
  const selectedId = providers.some((entry) => entry.id === providerId)
    ? providerId
    : (providers[0]?.id ?? "");
  const provider = providers.find((entry) => entry.id === selectedId);
  // The chosen provider's vendor row in the kernel's preset table: its
  // catalog vocabulary feeds the model-id datalist, the snapshot date is
  // the mark that says how old that knowledge is.
  const vendorPreset = presets.find((entry) => entry.vendor === provider?.vendor) ?? null;
  // The discovery faces, read only for the provider they belong to.
  const discoveredIds = discovered !== null && discovered.providerId === selectedId ? discovered.ids : null;
  const discoverErrorForForm =
    discoverError !== null && discoverError.providerId === selectedId ? discoverError.error : null;

  function askEndpoint() {
    if (provider === undefined) return;
    setDiscoverError(null);
    discover.mutate(
      { id: provider.id },
      {
        onSuccess: (ids) => {
          setDiscovered({ providerId: provider.id, ids });
        },
        onError: (cause) => {
          setDiscovered(null);
          setDiscoverError({ providerId: provider.id, error: cause });
        },
      },
    );
  }

  function submitRegister(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    if (provider === undefined) return;
    createModel.mutate(
      { name: name.trim(), provider_id: provider.id, model: modelId.trim() },
      {
        onSuccess: () => {
          setOpen(false);
          setName("");
          setModelId("");
          setDiscovered(null);
        },
        onError: (cause) => setFormError(cause),
      },
    );
  }

  function runTest(id: string) {
    setRunningId(id);
    testModel.mutate(
      { id },
      {
        onSuccess: (result) => {
          setRunningId(null);
          setResults((current) => ({
            ...current,
            [id]: {
              ok: result.ok,
              text: result.ok
                ? t("settings.ai.models.testOk", { ms: formatNumber(result.latency_ms) })
                : t("settings.ai.models.testFail", { error: failureText(result.error) }),
            },
          }));
        },
        onError: () => setRunningId(null),
      },
    );
  }

  const registerBusy = createModel.isPending;

  return (
    <section id="sektion-modelle" aria-labelledby="ai-rules-models-heading" className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-0.5">
          <h2 id="ai-rules-models-heading" tabIndex={-1} className="text-title font-semibold text-foreground">
            {t("settings.ai.section.models")}
          </h2>
          <p className="text-meta text-muted">{t("settings.ai.models.sub")}</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setOpen((current) => !current)}
            aria-expanded={open}
            className={PRIMARY_BUTTON}
          >
            <Icon name="plus" size={15} />
            {t("settings.ai.models.register")}
          </button>
        </div>
      </div>

      {models.length === 0 ? (
        <p className="rounded-[var(--radius-control)] border border-border bg-card p-4 text-meta text-muted">
          {t("settings.ai.models.empty")}
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {models.map((model) => {
            const isDefault = model.is_default;
            const bound = boundByModel.get(model.id) ?? 0;
            const result = results[model.id];
            const deleteError = deleteErrors[model.id];
            // The inference tile's truth: a fake-kind provider answers on
            // this machine — the provider row's kind is the fact's source,
            // every other model wears its stored temperature.
            const local = providers.find((entry) => entry.id === model.provider_id)?.kind === "fake";
            return (
              <article
                key={model.id}
                data-testid="model-card"
                className="flex flex-col justify-between space-y-4 rounded-[var(--radius-control)] border border-border bg-card p-5 shadow-card"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5">
                        <h3 className="text-emph font-semibold text-foreground">{model.name}</h3>
                        {model.in_catalog && (
                          <span title={t("settings.ai.models.inCatalog")} className="text-success">
                            <Icon name="checkCircle" size={15} />
                          </span>
                        )}
                      </div>
                      <p className="text-meta text-muted">
                        {t("settings.ai.models.via", { provider: model.provider_name })}
                      </p>
                    </div>
                    {isDefault ? (
                      <span className="rounded-[var(--radius-sm)] bg-primary px-2 py-0.5 text-eyebrow uppercase tracking-wider text-primary-foreground">
                        {t("settings.ai.models.default")}
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setDefaultError(null);
                          setDefault.mutate({ id: model.id }, { onError: (cause) => setDefaultError(cause) });
                        }}
                        className={`inline-flex min-h-6 items-center rounded-[var(--radius-control)] bg-soft px-2 py-0.5 text-label text-foreground transition-colors hover:bg-surface-container-high ${FOCUS}`}
                      >
                        {t("settings.ai.models.makeDefault")}
                      </button>
                    )}
                  </div>

                  <div
                    className="truncate rounded-[var(--radius-sm)] bg-background px-2 py-1 font-mono text-meta text-muted"
                    title={model.model}
                  >
                    {model.model}
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1 text-meta text-muted">
                    <Stat
                      label={t("settings.ai.stat.context")}
                      value={
                        model.context_window === null
                          ? "—"
                          : `${formatNumber(model.context_window)} ${t("settings.ai.stat.tokens")}`
                      }
                    />
                    <Stat
                      label={t("settings.ai.stat.maxOut")}
                      value={
                        model.max_output_tokens === null
                          ? "—"
                          : `${formatNumber(model.max_output_tokens)} ${t("settings.ai.stat.tokens")}`
                      }
                    />
                    <Stat
                      label={t("settings.ai.stat.timeout")}
                      value={
                        model.request_timeout === null
                          ? "—"
                          : t("settings.ai.stat.seconds", { n: formatNumber(model.request_timeout) })
                      }
                    />
                    {local ? (
                      <Stat
                        label={t("settings.ai.stat.local")}
                        value={t("settings.ai.stat.localValue")}
                        tone="ok"
                      />
                    ) : (
                      <Stat
                        label={t("settings.ai.stat.temperature")}
                        value={model.temperature === null ? "—" : String(model.temperature)}
                      />
                    )}
                  </div>
                </div>

                <div className="space-y-2 border-t border-rule pt-3">
                  {model.last_error_code !== null && (
                    <p className="inline-flex items-center gap-1 text-meta font-medium text-danger">
                      <Icon name="warning" size={14} />
                      {t("settings.ai.models.lastError", { code: model.last_error_code })}
                    </p>
                  )}
                  {result !== undefined && (
                    <p className={`text-meta font-medium ${result.ok ? "text-success" : "text-danger"}`}>
                      {result.text}
                    </p>
                  )}
                  <div className="flex items-center justify-between text-meta">
                    <span className={bound > 0 ? "font-medium text-primary" : "text-muted"}>
                      {bound > 0
                        ? t("settings.ai.models.bound", { count: bound })
                        : t("settings.ai.models.unbound")}
                    </span>
                    <span className="flex items-center gap-2">
                      {/* Task 6 (§3(a)): shared Button secondary at dense —
                          bespoke 25.94px (text-label 17.94 + py-1 8) -> 24px;
                          the radar/refresh lead stands per face, the spinner
                          joins it while running. */}
                      <Button
                        type="button"
                        variant="secondary"
                        size="dense"
                        busy={runningId === model.id}
                        busyLabel={
                          <>
                            <Icon name="refresh" size={14} />
                            {t("settings.ai.models.testing")}
                          </>
                        }
                        disabled={runningId === model.id}
                        onClick={() => runTest(model.id)}
                      >
                        <Icon name="radar" size={14} />
                        {t("settings.ai.models.test")}
                      </Button>
                      {!isDefault && (
                        <button
                          type="button"
                          id={`model-remove-${model.id}`}
                          title={t("settings.ai.models.removeNote")}
                          onClick={() => setDeleteTarget(model)}
                          className={`rounded-[var(--radius-sm)] px-2.5 py-1 text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
                        >
                          {t("settings.ai.models.remove")}
                        </button>
                      )}
                    </span>
                  </div>
                  {deleteError !== undefined && <FamilyFace error={deleteError} />}
                </div>
              </article>
            );
          })}
        </div>
      )}
      {defaultError !== null && <FamilyFace error={defaultError} />}

      {/* The register form: name, provider, model id — with the discovery
          door and the catalog datalist beside the provider select. */}
      {open && (
        <form
          className="space-y-4 rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card"
          onSubmit={submitRegister}
        >
          <div className="space-y-0.5">
            <span className="text-emph font-semibold text-foreground">{t("settings.ai.models.registerTitle")}</span>
            <p className="text-meta text-muted">{t("settings.ai.models.registerSub")}</p>
          </div>
          {providers.length === 0 ? (
            <p className="text-meta text-muted">{t("settings.ai.models.registerNoProvider")}</p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <Select
                label={t("settings.ai.models.registerProvider")}
                value={selectedId}
                options={providers.map((entry) => ({ value: entry.id, label: entry.name }))}
                onChange={setProviderId}
              />
              <Input
                label={t("settings.ai.models.registerName")}
                type="text"
                value={name}
                maxLength={120}
                required
                onChange={(event) => setName(event.target.value)}
              />
              <div className="space-y-1 md:col-span-2">
                <Input
                  label={t("settings.ai.models.registerModel")}
                  type="text"
                  value={modelId}
                  maxLength={200}
                  required
                  list="ai-rules-model-ids"
                  placeholder={t("settings.ai.models.registerModelPlaceholder")}
                  onChange={(event) => setModelId(event.target.value)}
                  className="font-mono"
                />
                <datalist id="ai-rules-model-ids">
                  {(discoveredIds ?? vendorPreset?.models ?? []).map((id) => (
                    <option key={id} value={id} />
                  ))}
                </datalist>
                <div className="flex items-center gap-2 pt-1">
                  {/* Task 6 (§3(a)): shared Button secondary at dense — bespoke
                      25.94px -> 24px; radar/refresh lead per face as beside. */}
                  <Button
                    type="button"
                    variant="secondary"
                    size="dense"
                    busy={discover.isPending}
                    busyLabel={
                      <>
                        <Icon name="refresh" size={14} />
                        {t("settings.ai.models.discovering")}
                      </>
                    }
                    disabled={discover.isPending}
                    onClick={askEndpoint}
                  >
                    <Icon name="radar" size={14} />
                    {t("settings.ai.models.discover")}
                  </Button>
                </div>
                {vendorPreset !== null && vendorPreset.snapshot_date !== null && (
                  <span className="block text-meta text-muted">
                    {t("settings.ai.models.snapshot", { date: vendorPreset.snapshot_date })}
                  </span>
                )}
                {discoverErrorForForm !== null && (
                  <FamilyFace
                    error={discoverErrorForForm}
                    // The discovery's own family speaks only for a refusal
                    // without a code: an explicit `family` would mask the
                    // sentence a first coded discovery refusal carries. Under
                    // exactOptionalPropertyTypes a coded refusal omits the
                    // prop instead of carrying undefined into it.
                    {...(codeOf(discoverErrorForForm) === null
                      ? { family: discoverFamily(discoverErrorForForm.status) }
                      : {})}
                  />
                )}
                {discoveredIds !== null && discoveredIds.length === 0 && discoverErrorForForm === null && (
                  <span className="block text-meta text-muted">{t("settings.ai.models.discoverEmpty")}</span>
                )}
                {discoveredIds !== null && discoveredIds.length > 0 && (
                  <span className="block text-meta text-muted">{t("settings.ai.models.discoverNote")}</span>
                )}
              </div>
            </div>
          )}
          {formError !== null && <FamilyFace error={formError} />}
          <div className="flex items-center justify-end gap-2 pt-2">
            {/* Task 6 (§3(a)): the pair rides the shared Button at xs — row
                29.94px (submit py-1.5) -> 28px; the cancel door 25.94px -> 28px
                (+2.06 mixed-pair overshoot), its historic soft face as
                secondary, its never-disabled gating unchanged. */}
            <Button type="button" variant="secondary" size="xs" onClick={() => setOpen(false)}>
              {t("settings.ai.cancel")}
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="xs"
              busy={registerBusy}
              busyLabel={
                <>
                  <Icon name="plus" size={15} />
                  {t("settings.saving")}
                </>
              }
              disabled={registerBusy || providers.length === 0}
            >
              <Icon name="plus" size={15} />
              {t("settings.ai.models.registerSubmit")}
            </Button>
          </div>
        </form>
      )}
      {deleteTarget !== null && (
        <DeleteConfirmDialog
          kind="model"
          name={deleteTarget.name}
          openerId={`model-remove-${deleteTarget.id}`}
          onClose={() => setDeleteTarget(null)}
          onConfirm={() => {
            const target = deleteTarget;
            setDeleteTarget(null);
            // The retry clears the old cause; opening or cancelling the
            // question never does, because no write happened.
            setDeleteErrors((current) => {
              const next = { ...current };
              delete next[target.id];
              return next;
            });
            deleteModel.mutate(
              { id: target.id },
              {
                // The card is gone after the write: the section heading is
                // the next honest place for the keyboard reader's focus.
                onSuccess: () => document.getElementById("ai-rules-models-heading")?.focus(),
                onError: (cause) =>
                  setDeleteErrors((current) => ({ ...current, [target.id]: cause })),
              },
            );
          }}
        />
      )}
    </section>
  );
}
