/**
 * The embedding endpoint form card, split out of embeddingSection.tsx:
 * the connection settings form.
 */

import { useState, type FormEvent } from "react";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import {
  useCreateEmbeddingProfile,
  useEmbeddingProbe,
  type EmbeddingTestResult,
} from "../embeddingQuery";
import { FamilyFace } from "./providersSection";
import { BUTTON, INPUT, PRIMARY_BUTTON, Spinner } from "./embeddingShared";


/** The endpoint form: the fields, the by-value probe, the immediate
 *  create. Nothing else — the snapshot is born whole. */
export function EndpointFormCard() {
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
            aria-describedby="embedding-endpoint-api-key-hint"
            onChange={(event) => setApiKey(event.target.value)}
            className={INPUT}
          />
        </label>
        <span id="embedding-endpoint-api-key-hint" className="block text-[11px] text-muted">
          {t("settings.ai.embedding.endpoint.apiKeyHint")}
        </span>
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
