/**
 * The prompt editor's live test, split out of PromptEditor.tsx: running
 * the draft against a novel and showing the answer, its context line
 * and its failure face.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
export { SERIF };
import { Icon } from "@shell/ui/icons";
import { startLiveTest, type LiveTestContext, type WireError } from "./promptsQuery";
import { RefusalFace } from "./refusal";



export const TOOLBAR_BUTTON =
  `inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-border bg-panel px-3 py-1.5 text-meta font-semibold text-foreground shadow-card transition-colors hover:bg-soft disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;


export const PRIMARY_BUTTON =
  `inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3.5 py-1.5 text-meta font-semibold text-primary-foreground shadow-card transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;


/** The context frame's fact keys the catalogs localize; anything else the
 *  frame names prints raw — the backend's own word, never a wrong label. */
const FACT_KEYS: ReadonlySet<string> = new Set([
  "novel",
  "chapter",
  "scene",
  "question",
  "passages",
  "chars",
  "chapters",
  "entities",
  "type",
  "turns",
  "roster",
]);


/** The live test's phases: idle, running (context + the arriving answer),
 *  done, and the failure faces — the coded pre-stream answers localized by
 *  code, the mid-stream error frame, the refused draft. */
type LivePhase =
  | { phase: "idle" }
  | { phase: "running"; context: LiveTestContext | null; answer: string }
  | { phase: "done"; context: LiveTestContext | null; answer: string }
  | { phase: "failed"; kind: "rateLimited" | "noContext" | "embeddingMismatch" | "keyUnavailable" | "provider" | "interrupted" | "network" | "client" | "generic"; code?: string; retryAfter?: number }
  | { phase: "refused"; failure: WireError };


export function LiveTest({ promptKey, novelId, seriesId, dirty, draft, disabled }: { promptKey: string; novelId: string | null; seriesId: string | null; dirty: boolean; draft: string | null; disabled: boolean }) {
  const t = useTranslation();
  const [phase, setPhase] = useState<LivePhase>({ phase: "idle" });
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => () => controllerRef.current?.abort(), []);

  function run(): void {
    if (disabled) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setPhase({ phase: "running", context: null, answer: "" });
    void startLiveTest(
      promptKey,
      {
        content: dirty ? draft : null,
        novel_id: novelId,
        ...(seriesId ? { series_id: seriesId } : {}),
      },
      controller.signal,
      {
        context: (context) =>
          setPhase((current) =>
            current.phase === "running" || current.phase === "done" ? { ...current, context } : current,
          ),
        delta: (text) =>
          setPhase((current) => {
            if (current.phase !== "running" && current.phase !== "done") return current;
            return { ...current, phase: "running", answer: current.answer + text };
          }),
        done: () =>
          setPhase((current) =>
            current.phase === "running" || current.phase === "done"
              ? { ...current, phase: "done" }
              : current,
          ),
        error: (code, retryAfter, status) =>
          setPhase({
            phase: "failed",
            kind:
              code === "rate-limited"
                ? "rateLimited"
                : code === "no-context"
                  ? "noContext"
                  : code === "embedding-mismatch"
                    ? "embeddingMismatch"
                    : code === "key-unavailable"
                      ? "keyUnavailable"
                      : code === "interrupted"
                        ? "interrupted"
                        : code === "network"
                          ? "network"
                          : // A coded 502 is the provider dying before its
                            // first token; its code names the cause in the
                            // audit, the face names the failure family.
                            status === 502
                            ? "provider"
                            : "generic",
            code,
            // Under exactOptionalPropertyTypes an undefined retry hint omits
            // the key instead of carrying undefined into the phase.
            ...(retryAfter !== undefined ? { retryAfter } : {}),
          }),
        refused: (body) =>
          setPhase({ phase: "refused", failure: Object.assign(new Error("live test refused"), { status: 422, body }) }),
        failed: (status) => setPhase({ phase: "failed", kind: status === 502 ? "provider" : "generic", code: `http-${status}` }),
        network: () => setPhase({ phase: "failed", kind: "network" }),
        crashed: () => setPhase({ phase: "failed", kind: "client" }),
      },
    );
  }

  function cancel(): void {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setPhase({ phase: "idle" });
  }

  const running = phase.phase === "running";
  const answerText = phase.phase === "running" || phase.phase === "done" ? phase.answer : "";
  const context = phase.phase === "running" || phase.phase === "done" ? phase.context : null;

  return (
    <div className="rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card" data-testid="live-card">
      <div className="flex items-start gap-2.5 border-b border-border/60 pb-2">
        <span className="mt-0.5 text-primary">
          <Icon name="shield" size={18} />
        </span>
        <div>
          <h3 className="text-label font-semibold text-foreground">{t("prompts.live.title")}</h3>
          {/* The warning precedes the call: it stands in every phase, above
              the trigger, exactly where the states reference draws it. */}
          <p data-testid="live-warning" className="mt-0.5 max-w-2xl text-xs leading-relaxed text-muted">
            {t("prompts.live.warning")}
          </p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" data-testid="live-button" onClick={run} disabled={running || disabled} className={PRIMARY_BUTTON}>
          <Icon name="play" size={15} />
          <span>{t("prompts.live.test")}</span>
        </button>
        {running && (
          <button type="button" data-testid="live-cancel" onClick={cancel} className={TOOLBAR_BUTTON}>
            {t("prompts.live.cancel")}
          </button>
        )}
        {phase.phase === "done" && (
          <span className="inline-flex items-center gap-1.5 text-meta font-medium text-success" data-testid="live-done">
            <Icon name="checkCircle" size={15} />
            {t("prompts.live.done")}
          </span>
        )}
        {phase.phase === "refused" && <RefusalFace failure={phase.failure} prefix={t("prompts.live.error.draftRefused")} />}
        {phase.phase === "failed" && <LiveErrorFace phase={phase} />}
      </div>
      {(running || phase.phase === "done") && (
        <div className="mt-3 rounded-[var(--radius-sm)] border border-border bg-surface p-3" data-testid="live-answer-region">
          {context !== null && <LiveContextLine context={context} />}
          <div className="mt-1 flex items-center justify-between text-xs">
            <span className="font-semibold text-primary">{t("prompts.live.context.title")}</span>
            {running && <span className="text-muted">{t("prompts.live.running")}</span>}
          </div>
          <div aria-live="polite" data-testid="live-answer" className={`${SERIF} mt-1 text-sm italic leading-relaxed text-foreground`}>
            {answerText}
          </div>
        </div>
      )}
    </div>
  );
}


function LiveContextLine({ context }: { context: LiveTestContext }) {
  const t = useTranslation();
  const facts = useMemo(() => {
    const entries = Object.entries(context.facts);
    return entries
      .map(([key, value]) => `${FACT_KEYS.has(key) ? t(`prompts.live.facts.${key}` as Parameters<typeof t>[0]) : key}: ${value}`)
      .join(" · ");
  }, [context.facts, t]);
  return (
    <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border/60 pb-1 text-xs text-muted" data-testid="live-context">
      <span className="font-semibold text-muted">
        {context.provider === "fake" ? t("prompts.live.provider.fake") : t("prompts.live.provider.kind", { kind: context.provider })}
      </span>
      {context.provider === "fake" && <span>{t("prompts.live.provider.fakeNote")}</span>}
      <span>
        {t("prompts.live.context.source.draft")} / {t("prompts.live.context.source.effective")}:{" "}
        {context.source === "draft" ? t("prompts.live.context.source.draft") : t("prompts.live.context.source.effective")}
      </span>
      <span>{t("prompts.live.context.label")} {facts}</span>
    </div>
  );
}


function LiveErrorFace({ phase }: { phase: Extract<LivePhase, { phase: "failed" }> }) {
  const t = useTranslation();
  const copy = (() => {
    switch (phase.kind) {
      case "rateLimited":
        return t("prompts.live.error.rateLimited");
      case "noContext":
        return t("prompts.live.error.noContext");
      case "embeddingMismatch":
        return t("prompts.live.error.embeddingMismatch");
      case "keyUnavailable":
        return t("prompts.live.error.keyUnavailable");
      case "provider":
        return t("prompts.live.error.provider");
      case "interrupted":
        return t("prompts.live.error.interrupted");
      case "network":
        return t("prompts.live.error.network");
      case "client":
        return t("prompts.live.error.client");
      default:
        return t("prompts.live.error.generic", { code: phase.code ?? "unknown" });
    }
  })();
  return (
    <span role="alert" data-testid="live-error" className="inline-flex flex-col rounded-[var(--radius-sm)] border border-danger/40 bg-panel p-2.5 text-meta text-danger">
      <span>{copy}</span>
      {phase.kind === "rateLimited" && phase.retryAfter !== undefined && (
        <span className="text-foreground">{t("prompts.live.cooldown", { count: phase.retryAfter })}</span>
      )}
    </span>
  );
}
