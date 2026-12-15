/**
 * The run-history section of the knowledge dock (issue #1417): the fifth
 * section below the extraction review, over contract 2.1's two reads.
 * The list is one capped read (newest 200, stated when hit); the detail
 * keys by run id alone, so the finding cards' door opens a run the list
 * may not hold. Every figure the server did not record renders as
 * unrecorded — never a zero the data did not say.
 */
import { useState } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { CARD_EYEBROW, FOCUS } from "@shell/ui/card";

import type { Run } from "@shell/lib/api/client";

import { RUN_ANALYSES, useRunDetailQuery, useRunsQuery } from "./knowledgeQuery";

type T = ReturnType<typeof useTranslation>;

/** The badge word for a job status — the honest unknown when the run
 *  carries none (pre-record rows), never a guessed state. */
function statusBadge(t: T, status: string | null): { label: string; ink: string } {
  switch (status) {
    case "done":
      return { label: t("knowledge.dock.runStatusDone"), ink: "text-success" };
    case "failed":
      return { label: t("knowledge.dock.runStatusFailed"), ink: "text-danger" };
    case "running":
      return { label: t("knowledge.dock.runStatusRunning"), ink: "text-foreground/80" };
    case "queued":
      return { label: t("knowledge.dock.runStatusQueued"), ink: "text-foreground/80" };
    case null:
      return { label: t("knowledge.dock.runStatusUnknown"), ink: "text-foreground/80" };
    default:
      return { label: status, ink: "text-foreground/80" };
  }
}

function kindLabel(t: T, analysis: string): string {
  return analysis === RUN_ANALYSES.extraction
    ? t("knowledge.dock.runExtract")
    : t("knowledge.dock.runCheck");
}

/** The result count a row shows by kind: findings for a check, the
 *  outcome's suggestions for an extraction (its findings_count is 0 by
 *  construction — the meaningful number lives in the outcome). */
function resultCount(t: T, run: Run): string {
  if (run.analysis === RUN_ANALYSES.extraction) {
    const suggestions = run.outcome?.["suggestions"];
    return t("knowledge.dock.runSuggestionsCount", {
      count: typeof suggestions === "number" ? suggestions : 0,
    });
  }
  return t("knowledge.dock.runFindingsCount", { count: run.findings_count });
}

/** One usage segment: the recorded figure, or the unrecorded word —
 *  a null the server sent is never printed as a zero. */
function costText(t: T, cost: number | null): string {
  return cost === null ? t("knowledge.dock.runUnrecorded") : "$" + cost.toFixed(4);
}

function usageLine(t: T, usage: Run["usage"]): string {
  return (
    t("knowledge.dock.runCallsCount", { count: usage.calls }) +
    " · " +
    t("knowledge.dock.runErrorsCount", { count: usage.errors }) +
    " · " +
    t("knowledge.dock.runCostLabel") +
    " " +
    costText(t, usage.cost_usd)
  );
}

function tokensText(t: T, input: number | null, output: number | null): string {
  if (input === null || output === null) return t("knowledge.dock.runUnrecorded");
  return t("knowledge.dock.runTokens", { input, output });
}

/** The outage face one read wears — the dock's own geometry (named
 *  failure, retry that asks again), mirrored here so the section stands
 *  alone of the dock's unexported face. */
function RunsOutage({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  const t = useTranslation();
  return (
    <div
      role="alert"
      className="space-y-1.5 rounded-[var(--radius-control)] border border-danger/40 bg-panel p-3 text-center"
    >
      <p className="text-meta text-danger">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className={`min-h-6 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1 text-eyebrow font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
      >
        {t("knowledge.dock.retry")}
      </button>
    </div>
  );
}

export function RunHistory({
  novelId,
  selectedRunId,
  onSelectRun,
  onJumpToFinding,
}: {
  novelId: string;
  selectedRunId: string | null;
  onSelectRun: (runId: string | null) => void;
  onJumpToFinding: (findingId: string) => void;
}) {
  const t = useTranslation();
  const [analysis, setAnalysis] = useState<string | null>(RUN_ANALYSES.all);
  const runs = useRunsQuery(novelId, analysis);
  const detail = useRunDetailQuery(selectedRunId);

  const filters = [
    { value: RUN_ANALYSES.all, label: t("knowledge.dock.runsAll") },
    { value: RUN_ANALYSES.check, label: t("knowledge.dock.runCheck") },
    { value: RUN_ANALYSES.extraction, label: t("knowledge.dock.runExtract") },
  ];

  const data = detail.data;
  const outcomeFindings =
    data !== undefined && typeof (data.outcome?.["findings"] as unknown) === "number"
      ? (data.outcome?.["findings"] as number)
      : data?.findings_count;
  const outcomeSuggestions =
    data !== undefined && typeof (data.outcome?.["suggestions"] as unknown) === "number"
      ? (data.outcome?.["suggestions"] as number)
      : undefined;

  return (
    <section aria-label={t("knowledge.dock.runs")} data-testid="knowledge-runs" className="space-y-2">
      <span className={CARD_EYEBROW}>{t("knowledge.dock.runs")}</span>

      <div role="group" aria-label={t("knowledge.dock.runs")} className="flex flex-wrap gap-1.5">
        {filters.map((filter) => {
          const active = analysis === filter.value;
          return (
            <button
              key={filter.label}
              type="button"
              aria-pressed={active}
              onClick={() => setAnalysis(filter.value)}
              className={`inline-flex min-h-6 items-center rounded-full px-2.5 py-0.5 text-eyebrow font-medium transition-colors ${active ? "bg-primary text-primary-foreground" : "bg-surface-container-high text-foreground/80 hover:text-foreground"} ${FOCUS}`}
            >
              {filter.label}
            </button>
          );
        })}
      </div>

      {runs.isPending ? (
        <p role="status" className="py-1 text-center text-meta text-muted">
          {t("knowledge.dock.runsLoading")}
        </p>
      ) : runs.isError ? (
        <RunsOutage message={t("knowledge.dock.runsFailed")} onRetry={() => void runs.refetch()} />
      ) : runs.data.length === 0 ? (
        <p data-testid="knowledge-runs-empty" className="text-meta text-muted">
          {t("knowledge.dock.runsEmpty")}
        </p>
      ) : (
        <>
          <ul className="space-y-1.5">
            {runs.data.map((run) => {
              const badge = statusBadge(t, run.status);
              const selected = run.id === selectedRunId;
              return (
                <li key={run.id}>
                  <button
                    type="button"
                    data-testid="knowledge-run"
                    aria-pressed={selected}
                    onClick={() => onSelectRun(selected ? null : run.id)}
                    className={`w-full rounded-[var(--radius-control)] border p-2.5 text-left transition-colors ${selected ? "border-primary bg-panel" : "border-border bg-panel hover:border-primary/60"} ${FOCUS}`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-eyebrow font-medium text-muted">
                        {new Date(run.created_at).toLocaleString()} · {kindLabel(t, run.analysis)}
                      </span>
                      <span
                        className={`shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider ${badge.ink}`}
                      >
                        {badge.label}
                      </span>
                    </span>
                    <span className="mt-1 block text-meta text-foreground">
                      {resultCount(t, run)} · {t("knowledge.dock.runSourcesCount", { count: run.sources_count })}
                    </span>
                    <span className="mt-0.5 block text-eyebrow text-muted">{usageLine(t, run.usage)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          {runs.data.length >= 200 && (
            <p className="text-eyebrow text-muted">{t("knowledge.dock.runsTruncated")}</p>
          )}
        </>
      )}

      {selectedRunId !== null && (
        <div
          data-testid="knowledge-run-detail"
          className="space-y-2 rounded-[var(--radius-control)] border border-border bg-panel p-3"
        >
          {detail.isPending ? (
            <p role="status" className="py-1 text-center text-meta text-muted">
              {t("knowledge.dock.runsLoading")}
            </p>
          ) : detail.isError || data === undefined ? (
            <p role="alert" className="text-meta text-danger">
              {t("knowledge.dock.runDetailFailed")}
            </p>
          ) : (
            <>
              <div className="flex items-center justify-between gap-2">
                <span className="text-meta font-semibold text-foreground">
                  {kindLabel(t, data.analysis)} · {new Date(data.created_at).toLocaleString()}
                </span>
                <button
                  type="button"
                  onClick={() => onSelectRun(null)}
                  className={`min-h-6 shrink-0 rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
                >
                  {t("knowledge.dock.runClose")}
                </button>
              </div>

              <p className="text-meta text-foreground">
                {data.analysis === RUN_ANALYSES.extraction
                  ? t("knowledge.dock.runSuggestionsCount", { count: outcomeSuggestions ?? 0 }) +
                    (data.outcome?.["truncated"] === true
                      ? " · " + t("knowledge.dock.runOutcomeTruncated")
                      : "")
                  : t("knowledge.dock.runFindingsCount", { count: outcomeFindings ?? data.findings_count })}
              </p>

              <div className="space-y-0.5 text-eyebrow text-muted">
                <p>
                  {t("knowledge.dock.runPrompt")}{" "}
                  {data.prompt_key ?? t("knowledge.dock.runUnrecorded")}
                  {data.prompt_version !== null && " · " + data.prompt_version}
                </p>
                <p>
                  {t("knowledge.dock.runModel")}{" "}
                  {data.model ?? t("knowledge.dock.runUnrecorded")}
                  {data.provider_kind !== null && " · " + data.provider_kind}
                  {data.model_revision !== null && " · " + data.model_revision}
                </p>
              </div>

              {data.sources.length > 0 && (
                <div>
                  <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                    {t("knowledge.dock.runSources")}
                  </span>
                  <ul className="mt-1 space-y-0.5">
                    {data.sources.map((source) => (
                      <li key={source.scene_id} className="text-eyebrow text-muted">
                        {t("knowledge.dock.runScene")} {source.scene_id.slice(0, 8)}… ·{" "}
                        {t("knowledge.dock.runHash")} {source.content_hash.slice(0, 8)}… ·{" "}
                        {t("knowledge.dock.runCharCount", { count: source.char_count })}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {data.calls.length > 0 && (
                <div>
                  <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                    {t("knowledge.dock.runCallsHeading")}
                  </span>
                  <ul className="mt-1 space-y-1">
                    {data.calls.map((call, index) => (
                      <li
                        key={index}
                        className="rounded-[var(--radius-sm)] bg-surface-container-low px-2 py-1.5 text-eyebrow text-muted"
                      >
                        <span className="font-medium text-foreground">{call.model}</span>
                        {" · "}
                        {call.status}
                        {call.error_code !== null && " (" + call.error_code + ")"}
                        {" · "}
                        {tokensText(t, call.input_tokens, call.output_tokens)}
                        {" · "}
                        {t("knowledge.dock.runLatency", { ms: call.latency_ms })}
                        {" · "}
                        {costText(t, call.cost_usd)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div>
                <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                  {t("knowledge.dock.runUsage")}
                </span>
                <p className="mt-1 text-meta text-foreground">
                  {usageLine(t, data.usage)} · {tokensText(t, data.usage.input_tokens, data.usage.output_tokens)}
                </p>
              </div>

              {data.findings.length > 0 && (
                <div>
                  <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                    {t("knowledge.dock.runFindingsHeading")}
                  </span>
                  <ul className="mt-1 space-y-1">
                    {data.findings.map((finding) => (
                      <li key={finding.id}>
                        <button
                          type="button"
                          onClick={() => onJumpToFinding(finding.id)}
                          className={`flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] bg-surface-container-low px-2 py-1.5 text-left text-eyebrow text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
                        >
                          <span>{finding.summary}</span>
                          <span className="shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 font-bold uppercase tracking-wider text-foreground/80">
                            {finding.status}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
