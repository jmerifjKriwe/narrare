/**
 * The run-history section of the knowledge dock (issue #1417): the fifth
 * section below the extraction review, over contract 2.1's two reads.
 * The list is one capped read (newest 200, stated when hit); the detail
 * keys by run id alone, so the finding cards' door opens a run the list
 * may not hold. Every figure the server did not record renders as
 * unrecorded — never a zero the data did not say.
 */
import { Fragment, useState } from "react";

import type { Run } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { CARD_EYEBROW, FOCUS } from "@shell/ui/card";

import { RUN_ANALYSES, useRunDetailQuery, useRunsQuery } from "./knowledgeQuery";

type T = ReturnType<typeof useTranslation>;

/** The badge word for a job status — the honest unknown when the run
 *  carries none (pre-record rows), never a guessed state. The neutral
 *  ink rides foreground/80: muted on the chip's container-high ground
 *  measures 4.33:1, below AA (the entity chip's own precedent). */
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

/** A call's status in the catalog's words — the backend's token stays
 *  the fallback for a status no key maps yet. */
function callStatusLabel(t: T, status: string): string {
  switch (status) {
    case "ok":
      return t("knowledge.dock.runCallOk");
    case "error":
      return t("knowledge.dock.runCallError");
    case "done":
      return t("knowledge.dock.runStatusDone");
    case "failed":
      return t("knowledge.dock.runStatusFailed");
    case "running":
      return t("knowledge.dock.runStatusRunning");
    case "queued":
      return t("knowledge.dock.runStatusQueued");
    default:
      return status;
  }
}

/** A finding reference's status in the catalog's words, same fallback. */
function findingStatusLabel(t: T, status: string): string {
  switch (status) {
    case "pending":
      return t("knowledge.dock.runFindingPending");
    case "acknowledged":
      return t("knowledge.dock.runFindingAcknowledged");
    case "dismissed":
      return t("knowledge.dock.runFindingDismissed");
    default:
      return status;
  }
}

function kindLabel(t: T, analysis: string): string {
  return analysis === RUN_ANALYSES.extraction
    ? t("knowledge.dock.runExtract")
    : t("knowledge.dock.runCheck");
}

/** The result count a row shows by kind: findings for a check, the
 *  outcome's suggestions for an extraction (its findings_count is 0 by
 *  construction — the meaningful number lives in the outcome). An
 *  absent number reads as unrecorded, never as an invented 0. */
function resultCount(t: T, run: Run): string {
  if (run.analysis === RUN_ANALYSES.extraction) {
    const suggestions = run.outcome?.["suggestions"];
    return typeof suggestions === "number"
      ? t("knowledge.dock.runSuggestionsCount", { count: suggestions })
      : t("knowledge.dock.runUnrecorded");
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

/** A fingerprint's short face — the full value rides the title. */
function shortHash(value: string): string {
  return value.slice(0, 8) + "…";
}

type SkippedChapter = { position: number; title: string };

/** The chapters a check left out because they exceed the prompt bound
 *  (`outcome.skipped_chapters`, written by `consistency.py`). An outcome
 *  without the field — an older run — skips nothing. Malformed entries
 *  are dropped, never guessed into a chapter. */
function skippedChapters(run: Run): SkippedChapter[] {
  const value = run.outcome?.["skipped_chapters"];
  if (!Array.isArray(value)) return [];
  return value.filter(
    (entry): entry is SkippedChapter =>
      typeof entry === "object" &&
      entry !== null &&
      typeof (entry as { position?: unknown }).position === "number" &&
      typeof (entry as { title?: unknown }).title === "string",
  );
}

/** The trust notes an outcome carries beside its count: the chapters a
 *  check did not read, and an extraction's cut input. A run that filed
 *  nothing because whole chapters went unchecked must not read as clean. */
function outcomeNotes(t: T, run: Run): string[] {
  const notes: string[] = [];
  const skipped = skippedChapters(run);
  if (skipped.length > 0) {
    notes.push(t("knowledge.dock.runSkippedCount", { count: skipped.length }));
  }
  if (run.outcome?.["truncated"] === true) {
    notes.push(t("knowledge.dock.runOutcomeTruncated"));
  }
  return notes;
}

/** The outcome's notes, appended to a result line in the warning ink the
 *  dock's conflict badge wears on the same panel ground (5.01:1 light,
 *  8.37:1 dark — measured for that pair). */
function OutcomeNotes({ notes }: { notes: string[] }) {
  return notes.map((note) => (
    <span key={note} className="text-warning">
      {" · " + note}
    </span>
  ));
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
  presentFindingIds,
}: {
  novelId: string;
  selectedRunId: string | null;
  onSelectRun: (runId: string | null) => void;
  onJumpToFinding: (findingId: string) => void;
  /** The finding cards the dock renders right now: only a reference with
   *  a card is a door; one whose card is gone (decided, or queued out of
   *  the pending view) is text. */
  presentFindingIds: ReadonlySet<string>;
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
  const skipped = data === undefined ? [] : skippedChapters(data);
  const outcomeFindings =
    data !== undefined && typeof (data.outcome?.["findings"] as unknown) === "number"
      ? (data.outcome?.["findings"] as number)
      : data?.findings_count;
  const outcomeSuggestions =
    data !== undefined && typeof (data.outcome?.["suggestions"] as unknown) === "number"
      ? (data.outcome?.["suggestions"] as number)
      : undefined;

  // The detail renders inline under its row when the row is in the
  // loaded list; a run the list does not hold (the finding door past
  // the cap, behind the filter, or during a list outage) stands at the
  // section's top instead — visible either way, closable in every state.
  const inList =
    selectedRunId !== null &&
    runs.isSuccess &&
    runs.data.some((run) => run.id === selectedRunId);
  const standalone = selectedRunId !== null && !inList;

  const detailBlock =
    selectedRunId === null ? null : (
      <div
        data-testid="knowledge-run-detail"
        className="space-y-2 rounded-[var(--radius-control)] border border-border bg-panel p-3"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-meta font-semibold text-foreground">
            {data === undefined
              ? ""
              : kindLabel(t, data.analysis) + " · " + new Date(data.created_at).toLocaleString()}
          </span>
          <button
            type="button"
            onClick={() => onSelectRun(null)}
            className={`min-h-6 shrink-0 rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("knowledge.dock.runClose")}
          </button>
        </div>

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
            <p className="text-meta text-foreground">
              {data.analysis === RUN_ANALYSES.extraction
                ? outcomeSuggestions === undefined
                  ? t("knowledge.dock.runUnrecorded")
                  : t("knowledge.dock.runSuggestionsCount", { count: outcomeSuggestions })
                : t("knowledge.dock.runFindingsCount", { count: outcomeFindings ?? data.findings_count })}
              <OutcomeNotes notes={outcomeNotes(t, data)} />
            </p>

            {skipped.length > 0 && (
              <div data-testid="knowledge-run-skipped">
                <span className="text-eyebrow font-bold uppercase tracking-wider text-warning">
                  {t("knowledge.dock.runSkippedHeading")}
                </span>
                <ul className="mt-1 space-y-0.5">
                  {skipped.map((chapter) => (
                    // Positions are unique per run; an untitled chapter
                    // names its position and the honest fallback.
                    <li key={chapter.position} className="text-eyebrow text-muted">
                      {t("knowledge.dock.runSkippedChapter", {
                        position: chapter.position + 1,
                        title:
                          chapter.title.trim() !== ""
                            ? chapter.title
                            : t("knowledge.dock.runUntitledChapter"),
                      })}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="space-y-0.5 break-words text-eyebrow text-muted">
              <p>
                {t("knowledge.dock.runPrompt")}{" "}
                {data.prompt_key ?? t("knowledge.dock.runUnrecorded")}
                {data.prompt_version !== null && (
                  <span title={data.prompt_version}> · {shortHash(data.prompt_version)}</span>
                )}
              </p>
              <p>
                {t("knowledge.dock.runModel")}{" "}
                {data.model ?? t("knowledge.dock.runUnrecorded")}
                {data.provider_kind !== null && " · " + data.provider_kind}
                {data.model_revision !== null && (
                  <span title={data.model_revision}> · {shortHash(data.model_revision)}</span>
                )}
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
                      {t("knowledge.dock.runScene")}{" "}
                      <span title={source.scene_id}>{shortHash(source.scene_id)}</span> ·{" "}
                      {t("knowledge.dock.runHash")}{" "}
                      <span title={source.content_hash}>{shortHash(source.content_hash)}</span> ·{" "}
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
                      {callStatusLabel(t, call.status)}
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
                  {data.findings.map((finding) => {
                    const body = (
                      <>
                        <span>{finding.summary}</span>
                        <span className="shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 font-bold uppercase tracking-wider text-foreground/80">
                          {findingStatusLabel(t, finding.status)}
                        </span>
                      </>
                    );
                    return (
                      <li key={finding.id}>
                        {presentFindingIds.has(finding.id) ? (
                          <button
                            type="button"
                            onClick={() => onJumpToFinding(finding.id)}
                            className={`flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] bg-surface-container-low px-2 py-1.5 text-left text-eyebrow text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
                          >
                            {body}
                          </button>
                        ) : (
                          // No card to jump to: the same line as text — never a button
                          // that does nothing (the design's missing-card rule).
                          <div className="flex w-full items-center justify-between gap-2 px-2 py-1.5 text-eyebrow text-foreground">
                            {body}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </>
        )}
      </div>
    );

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

      {standalone && detailBlock}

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
                <Fragment key={run.id}>
                  <li>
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
                        <OutcomeNotes notes={outcomeNotes(t, run)} />
                      </span>
                      <span className="mt-0.5 block text-eyebrow text-muted">{usageLine(t, run.usage)}</span>
                    </button>
                  </li>
                  {selected && <li>{detailBlock}</li>}
                </Fragment>
              );
            })}
          </ul>
          {runs.data.length >= 200 && (
            <p className="text-eyebrow text-muted">{t("knowledge.dock.runsTruncated")}</p>
          )}
        </>
      )}
    </section>
  );
}