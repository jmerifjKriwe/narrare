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
import { Button } from "@shell/ui/button";
import { Input } from "@shell/ui/input";
import { BUTTON } from "./embeddingShared";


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
    <div className="space-y-4 rounded-[var(--radius-surface)] border border-border bg-card p-5 shadow-card">
      <div className="space-y-0.5">
        <h3 className="text-emph font-semibold text-foreground">{t("settings.ai.embedding.endpoint.title")}</h3>
        <p className="text-meta text-muted">{t("settings.ai.embedding.endpoint.subtitle")}</p>
      </div>
      <form data-testid="embedding-endpoint-form" className="space-y-4" onSubmit={submit}>
        <Input
          label={t("settings.ai.embedding.endpoint.name")}
          type="text"
          value={name}
          required
          maxLength={120}
          onChange={(event) => setName(event.target.value)}
        />
        <Input
          label={t("settings.ai.embedding.endpoint.baseUrl")}
          type="text"
          value={baseUrl}
          required
          onChange={(event) => setBaseUrl(event.target.value)}
          className="font-mono"
        />
        <Input
          id="embedding-endpoint-api-key"
          label={t("settings.ai.embedding.endpoint.apiKey")}
          hint={t("settings.ai.embedding.endpoint.apiKeyHint")}
          type="password"
          value={apiKey}
          autoComplete="off"
          onChange={(event) => setApiKey(event.target.value)}
        />
        <Input
          label={t("settings.ai.embedding.endpoint.model")}
          type="text"
          value={model}
          required
          onChange={(event) => setModel(event.target.value)}
        />
        <Input
          label={t("settings.ai.embedding.endpoint.dimensions")}
          type="text"
          inputMode="numeric"
          value={dimensions}
          onChange={(event) => setDimensions(event.target.value)}
        />
        <p className="text-meta leading-relaxed text-muted">{t("settings.ai.embedding.endpoint.containerHint")}</p>
        {probe.isError && <FamilyFace error={probe.error} />}
        {create.isError && <FamilyFace error={create.error} />}
        {probeResult !== null && (
          <div
            data-testid="endpoint-probe-result"
            role="status"
            className={`flex flex-wrap items-center gap-2 rounded-[var(--radius-sm)] border px-3 py-2 ${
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
          {/* Task 6 (§3(a)): the pair rides the shared Button at xs — row
              27.94px (bordered probe) -> 28px; the borderless submit 25.94px
              -> 28px (+2.06 mixed-border overshoot), its primary face whole.
              The hand-rolled Spinner/aria-busy become Button busy. */}
          <Button
            type="button"
            variant="secondary"
            size="xs"
            data-testid="endpoint-probe"
            busy={probe.isPending}
            busyLabel={t("settings.ai.embedding.profiles.testing")}
            disabled={probe.isPending}
            onClick={askProbe}
          >
            {t("settings.ai.embedding.profiles.test")}
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="xs"
            data-testid="endpoint-submit"
            busy={create.isPending}
            busyLabel={t("settings.saving")}
            disabled={create.isPending}
          >
            {t("settings.ai.embedding.endpoint.submit")}
          </Button>
        </div>
      </form>
    </div>
  );
}
