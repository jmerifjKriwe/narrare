/**
 * The knowledge dock face (W5 Tasks 1/2) — the workspace's dock registry
 * mounts this under the writing workspace's route; the generated table
 * (web/lib/generated/routes.ts) is the one composition point, and this
 * file imports no other capability (rule 1). The face reads the real
 * knowledge API through the shell's query seam:
 *
 * - The findings queue: the pending rows the consistency check filed,
 *   oldest first, each card in the draft's conflict shaping (the warning
 *   rail, the rule badge, the evidence beneath the summary). FindingRead
 *   carries no severity field — every finding IS a consistency conflict,
 *   so the draft's conflict tone stands for all rows; no tier is invented.
 *   Acknowledge and dismiss are the API's two real decisions (the draft's
 *   harmonize buttons are mock rewrites no endpoint serves): each mutates
 *   with an honest pending face on its own card — faces the dock keeps
 *   per row, because the shared mutation observer names only the last
 *   call, and two cards deciding at once would repaint the first idle
 *   while its ask still flies. A refusal names its own row alone, and
 *   the settled queue refetches — the server's truth, never an optimistic
 *   removal.
 * - The consistency trigger: POST enqueues the whole-novel check (202,
 *   the job lane). The lane belongs to the session, not the mount: the
 *   outstanding job id lives at module scope keyed by novel, so a dock
 *   closed mid-job resumes the busy face when it reopens (the API offers
 *   no way to list a novel's running jobs — only a known id answers).
 *   The face stands busy — „Prüfung läuft…" — while the job is
 *   outstanding, polls the row (never a connection to the work), and on
 *   the settle refetches the findings: the count then reads the result.
 *   A refused enqueue and a failed job each name themselves apart from
 *   the queue's own outage. A dead poll unlocks the trigger and names
 *   itself — and while the lane still holds that job, the trigger RESUMES
 *   the poll instead of enqueueing again: a fresh check would pile onto
 *   work the server may already be running, and nothing refuses it
 *   server-side. Only a settled failure — or a poll that answered 404,
 *   the job row itself destroyed under the session, where no resume
 *   could ever answer — clears the lane; the next click after either
 *   is a fresh enqueue, as it should be.
 * - The entity chips (W5 Task 2 — #867 retired; Task 3 wires the door): the
 *   novel's real rows, typed by the extraction contract's vocabulary — the
 *   type is the chip's honest label, the glyph the app's own face for the
 *   concept. The chip is a door now: its click opens the lore graph with the
 *   row selected (the `entity` search param), the dossier the graph panel
 *   shows. The inert-chip interim is retired.
 * - The extraction trigger and its review (W5 Task 2 — #866's family):
 *   POST enqueues the last-written chapter's extraction (202, its own job
 *   lane under the check's session discipline — the shell's dock fallback
 *   picks the chapter, and the target note names it). The settle refetches
 *   the suggestion queue; each proposal renders as a card with its name,
 *   type, description and proposed relations. Accept creates the entity
 *   (the chips refetch the born row) and announces the relations it could
 *   not place — once, transient (D8); discard consumes the proposal
 *   without creating anything. Both decisions lock their card's two doors
 *   together while one is in flight (the server consumes the row once),
 *   with the same per-row faces as the findings — concurrency repaints
 *   no card idle, and a refusal names its own row.
 *
 * The draft's „Verifizierte Entitäten" list is mock data (no per-entity
 * consistency status exists on any model) — the chips carry the row's
 * own name and type, never an invented verified state.
 */
import { useNavigate, useParams } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";

import type { Accept, Finding, Suggestion } from "@shell/lib/api/client";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import {
  activeChapterFallback,
  queryClient,
  useChaptersQuery,
  useEntitiesQuery,
  useFindingsQuery,
} from "@shell/lib/query";
import {
  useAcceptSuggestion,
  useAcknowledgeFinding,
  useConsistencyPlanQuery,
  useDiscardSuggestion,
  useDismissFinding,
  useEnqueueCheck,
  useEnqueueExtraction,
  fetchExtractionPlan,
  useJobQuery,
  operationAvailabilityKey,
  useOperationAvailability,
  type OperationAvailability,
  usePendingSuggestionsQuery,
  type AnalysisPlan,
} from "./knowledgeQuery";
import { CODE_KEY, aiSetupPath, codeOf } from "@shell/lib/api/errors";
import { operationById } from "@shell/lib/operations";
import type { ErrorCode } from "@shell/lib/generated/errorCodes";
import { CARD_EYEBROW, FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

import {
  ConfirmBadge,
  ConfirmFooter,
  KnowledgeConfirmDialog,
} from "./dialogPrimitives";
import { entityTypeIcon, entityTypeLabel } from "./entityTypes";
import { relationTypeLabel } from "./relations";
import { RunHistory } from "./RunHistory";

/** The job a lane-busy refusal names, or null for any other failure. The
 *  coded 409 carries the id, so the dock can watch that job without
 *  adopting it: the refused request was never accepted. */
function laneBusyJobId(error: unknown): string | null {
  if (codeOf(error) !== "job-lane-busy") return null;
  const detail = (error as { detail?: unknown } | null | undefined)?.detail;
  const jobId = (detail as { job_id?: unknown } | null | undefined)?.job_id;
  return typeof jobId === "string" ? jobId : null;
}

/** The session's job lanes, keyed by novel: the outstanding check and
 *  extraction job ids a dock adopted. The map lives at module scope on
 *  purpose — the lane is the session's, not the mount's: a dock closed
 *  mid-job must not orphan its poll (a reopened dock would read an idle
 *  trigger and enqueue a second job onto work the server may already be
 *  running, and the API offers no way to list a novel's running jobs —
 *  only a known id answers). A settled lane clears its entry; the map
 *  holds nothing but ids. */
const sessionLanes = new Map<string, { check: string | null; extract: string | null }>();

/** The lane's outstanding job id, or null when the novel's lane is idle. */
function laneJob(novelId: string, lane: "check" | "extract"): string | null {
  return sessionLanes.get(novelId)?.[lane] ?? null;
}

/** Adopt (or clear) the lane's job id — module scope and component state
 *  move together, so a remount picks the lane up where it stands. */
function setLaneJob(novelId: string, lane: "check" | "extract", jobId: string | null): void {
  const lanes = sessionLanes.get(novelId) ?? { check: null, extract: null };
  sessionLanes.set(novelId, { ...lanes, [lane]: jobId });
}

/** The poll's one unrecoverable failure: the job row itself is gone.
 *  The server answers a dead id with a 404 — destroyed under the
 *  session, or another user's — and no resume can ever settle such a
 *  lane; every click would re-ask a door that cannot answer, so the
 *  lane clears instead and the next click enqueues fresh. 5xx and
 *  network failures keep the resume contract: the job may still live
 *  server-side. The status rides the query's throw (the novel read's
 *  own carry); a network failure throws before any status exists and
 *  carries none. */
function jobGone(error: unknown): boolean {
  return (error as { status?: number } | null | undefined)?.status === 404;
}

/** The per-row faces of one shared decision. TanStack's mutation observer
 *  holds only the last call's variables, so two rows deciding at once
 *  would repaint the first as idle while its ask still flies — and its
 *  unlocked door would race the same row a second time. The dock keeps
 *  its own truth instead: a pending set entered when the ask leaves and
 *  left when its answer lands, and a refused set that names the row the
 *  refusal belongs to (cleared by that row's next attempt, never by
 *  another row's). */
function useDecisionRows() {
  const [pending, setPending] = useState<ReadonlySet<string>>(() => new Set());
  const [refused, setRefused] = useState<ReadonlySet<string>>(() => new Set());

  /** The ask leaves for one row: busy from here until its own answer. */
  function begin(rowId: string): void {
    setPending((rows) => (rows.has(rowId) ? rows : new Set(rows).add(rowId)));
    setRefused((rows) => {
      if (!rows.has(rowId)) return rows;
      const next = new Set(rows);
      next.delete(rowId);
      return next;
    });
  }

  /** The answer landed for one row: busy lifts, and only this row's
   *  refusal face follows the verdict. */
  function settle(rowId: string, ok: boolean): void {
    setPending((rows) => {
      if (!rows.has(rowId)) return rows;
      const next = new Set(rows);
      next.delete(rowId);
      return next;
    });
    setRefused((rows) => {
      if (ok ? !rows.has(rowId) : rows.has(rowId)) return rows;
      const next = new Set(rows);
      if (ok) next.delete(rowId);
      else next.add(rowId);
      return next;
    });
  }

  return { pending, refused, begin, settle };
}

/** One finding card — the draft's conflict geometry on the row's own
 *  words. The two decisions' faces arrive per card from the dock's own
 *  per-row truth (never the shared observer's single variables slot), so
 *  one outstanding decision never locks the queue and two at once
 *  repaint neither idle. */
function FindingCard({
  finding,
  t,
  ackBusy,
  dismissBusy,
  failed,
  highlighted,
  onAcknowledge,
  onDismiss,
  onViewRun,
}: {
  finding: Finding;
  t: ReturnType<typeof useTranslation>;
  ackBusy: boolean;
  dismissBusy: boolean;
  failed: boolean;
  highlighted?: boolean;
  onAcknowledge: (findingId: string) => void;
  onDismiss: (findingId: string) => void;
  onViewRun?: (runId: string) => void;
}) {
  // One outstanding decision locks BOTH doors on its card: the server
  // consumes the finding once, so the sibling click would race the same
  // row into a 409. The busy ink stays on the door whose ask is in flight.
  const busy = ackBusy || dismissBusy;
  // The provenance door: only a finding its run recorded carries one.
  const runDoor =
    finding.run_id !== null && onViewRun !== undefined
      ? () => onViewRun(finding.run_id as string)
      : null;
  return (
    <li
      data-testid="knowledge-finding"
      data-finding-id={finding.id}
      data-highlighted={highlighted === true ? "true" : undefined}
      className={`relative overflow-hidden rounded-[var(--radius-control)] border ${highlighted === true ? "border-primary" : "border-border"} bg-panel p-3 shadow-card`}
    >
      {/* The draft's severity rail: the conflict's warning ink. No
          severity field exists — the tone is the finding kind's own. */}
      <div data-severity-rail aria-hidden="true" className="absolute bottom-0 left-0 top-0 w-1 bg-warning" />
      <div className="mb-1.5 flex items-start justify-between gap-2 pl-2">
        <h3 className="flex items-start gap-1 text-meta font-semibold text-primary">
          <span className="mt-0.5 shrink-0 text-warning">
            <Icon name="warning" size={13} />
          </span>
          {finding.summary}
        </h3>
        {/* The conflict badge stands untinted on the card's panel ground:
            warning on bg-panel measures 5.01:1 light / 8.37:1 dark, while
            the 10% tinted ground dropped the light face to 4.4:1. */}
        <span className="shrink-0 rounded-[var(--radius-sm)] px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider text-warning">
          {t("knowledge.dock.conflict")}
        </span>
      </div>
      {finding.detail !== null && (
        <p className="mb-2 pl-2 text-meta leading-relaxed text-muted">{finding.detail}</p>
      )}
      <div className="flex items-center gap-1.5 pl-2">
        <button
          type="button"
          disabled={busy}
          aria-busy={ackBusy}
          onClick={() => onAcknowledge(finding.id)}
          className={`flex min-h-6 items-center gap-1 rounded-[var(--radius-sm)] bg-primary px-2.5 py-1 text-eyebrow font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
        >
          <Icon name="check" size={12} />
          <span>{t("knowledge.dock.acknowledge")}</span>
        </button>
        <button
          type="button"
          disabled={busy}
          aria-busy={dismissBusy}
          onClick={() => onDismiss(finding.id)}
          className={`min-h-6 rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
        >
          {t("knowledge.dock.dismiss")}
        </button>
        {runDoor !== null && (
          <button
            type="button"
            onClick={runDoor}
            className={`min-h-6 rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium text-primary transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("knowledge.dock.viewRun")}
          </button>
        )}
      </div>
      {failed && (
        <p role="alert" className="mt-1.5 pl-2 text-eyebrow text-danger">
          {t("knowledge.dock.actionFailed")}
        </p>
      )}
    </li>
  );
}

/** One suggestion card — the proposal's own words in the finding card's
 *  geometry (a proposal is not a conflict: no warning rail, the type
 *  badge wears neutral ink). The two decisions lock together exactly as
 *  the finding's do — the server consumes the suggestion once — with the
 *  same per-row faces: concurrency repaints no card idle, and a refusal
 *  names its own row. Accept's answer is the dock's (the skipped
 *  relations are announced once, D8); discard's clears the note on its
 *  way out. */
function SuggestionCard({
  suggestion,
  t,
  acceptBusy,
  discardBusy,
  failed,
  onAccept,
  onDiscard,
}: {
  suggestion: Suggestion;
  t: ReturnType<typeof useTranslation>;
  acceptBusy: boolean;
  discardBusy: boolean;
  failed: boolean;
  onAccept: (suggestionId: string) => void;
  onDiscard: (suggestionId: string) => void;
}) {
  const busy = acceptBusy || discardBusy;
  return (
    <li
      data-testid="knowledge-suggestion"
      className="rounded-[var(--radius-control)] border border-border bg-panel p-3 shadow-card"
    >
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className={CARD_EYEBROW}>{t("knowledge.dock.suggestion")}</span>
        {/* The type label rides foreground/80, not muted: muted on the
            chip's container-high ground measures 4.33:1 light / 4.25:1
            dark (below AA on both faces); the blend clears 4.5:1 on both,
            the entity chip's own type-label precedent. */}
        <span className="shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider text-foreground/80">
          {entityTypeLabel(t, suggestion.type)}
        </span>
      </div>
      <h3 className="text-meta font-semibold text-foreground">{suggestion.name}</h3>
      {suggestion.description !== null && (
        <p className="mt-1 text-meta leading-relaxed text-muted">{suggestion.description}</p>
      )}
      {suggestion.relations.length > 0 && (
        <div className="mt-1.5">
          <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
            {t("knowledge.dock.suggestionRelations")}
          </span>
          <ul className="mt-0.5 space-y-0.5">
            {suggestion.relations.map((relation, index) => (
              <li
                // The index rides the key: a proposal may name the same
                // (target, type) pair twice, and the pair alone would
                // collide — the position makes every row's key its own.
                key={`${relation.target_name}\u0000${relation.relation_type}\u0000${index}`}
                className="text-eyebrow text-muted"
              >
                → {relation.target_name} · <span>{relationTypeLabel(t, relation.relation_type)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mt-2 flex items-center gap-1.5">
        <button
          type="button"
          disabled={busy}
          aria-busy={acceptBusy}
          onClick={() => onAccept(suggestion.id)}
          className={`flex min-h-6 items-center gap-1 rounded-[var(--radius-sm)] bg-primary px-2.5 py-1 text-eyebrow font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
        >
          <Icon name="check" size={12} />
          <span>{t("knowledge.dock.accept")}</span>
        </button>
        <button
          type="button"
          disabled={busy}
          aria-busy={discardBusy}
          onClick={() => onDiscard(suggestion.id)}
          className={`min-h-6 rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
        >
          {t("knowledge.dock.discard")}
        </button>
      </div>
      {failed && (
        <p role="alert" className="mt-1.5 text-eyebrow text-danger">
          {t("knowledge.dock.actionFailed")}
        </p>
      )}
    </li>
  );
}

/** The face a missing model wears: the shared notice and, where one exists,
 *  the door to the AI rules. The catalogue's own sentence names what is
 *  missing, so the dock does not repeat it in capability copy. A lost key
 *  keeps its own sentence and offers no link: no settings page can remedy it. */
function SetupNotice({
  code,
  persistent = false,
  id,
}: {
  code: ErrorCode;
  persistent?: boolean;
  id?: string;
}) {
  const t = useTranslation();
  const path = aiSetupPath(code);
  if (path === null && code !== "key-unavailable") return null;
  const body = (
    <>
      <p>{t(CODE_KEY[code])}</p>
      {path !== null && (
        <a
          href={path}
          className={`inline-flex min-h-6 items-center font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
        >
          {t("errors.aiSetup")}
        </a>
      )}
    </>
  );
  if (persistent) {
    // A persistent reason stays associated to the control through
    // aria-describedby; it is not an alert, so the extraction's own alert
    // stays the card's one live announcement.
    return (
      <div id={id} className="space-y-1 text-meta text-danger">
        {body}
      </div>
    );
  }
  return (
    <div role="alert" className="space-y-1 text-meta text-danger">
      {body}
    </div>
  );
}

/** The code of the setup family a failure carried — the codes whose fix
 *  lives in the AI rules or, for a lost key, the sentence without a link —
 *  or null for every other failure (the generic face keeps those). */
function setupCodeOf(code: ErrorCode | string | null | undefined): ErrorCode | null {
  return code !== null &&
    code !== undefined &&
    (code === "key-unavailable" || aiSetupPath(code as ErrorCode) !== null)
    ? (code as ErrorCode)
    : null;
}

/** The outage face one read wears: the named failure and the retry that
 *  asks again — the findings queue's own geometry, shared by the entity
 *  list, the chapter list and the suggestion queue so every outage reads
 *  the same way and names its own answer. */
function OutageFace({ message, onRetry }: { message: string; onRetry: () => void }) {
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

/** The multi-call confirmation: the planned calls, the retry frame, the
 *  estimated cost (or its unknown sentence) and every reading slice, using
 *  the knowledge confirm dialog's own chrome. Cancel closes without an
 *  enqueue; confirm posts the preview's digest. */
/** A plan shown for confirmation. `refreshed` marks the plan read again after a
 *  stale refusal: its dialog says why the earlier confirmation did not start. */
type ExtractDialogPlan = {
  plan: AnalysisPlan;
  chapterId: string;
  refreshed?: true;
};

function PlanConfirmDialog({
  plan,
  kind,
  openerId,
  busy,
  confirmDisabled = false,
  refreshed = false,
  onClose,
  onConfirm,
}: {
  plan: AnalysisPlan;
  kind: "check" | "extract";
  openerId: string;
  busy: boolean;
  confirmDisabled?: boolean;
  /** The plan answers a stale refusal: the description says so. */
  refreshed?: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const t = useTranslation();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const isCheck = kind === "check";
  const cost =
    plan.estimated_cost_usd === null
      ? t("knowledge.dock.planCostUnknown")
      : t("knowledge.dock.planCost", {
          cost:
            "$" +
            formatNumber(plan.estimated_cost_usd, {
              minimumFractionDigits: 2,
              maximumFractionDigits: 6,
            }),
        });
  return (
    <KnowledgeConfirmDialog
      title={t(isCheck ? "knowledge.dock.planCheckTitle" : "knowledge.dock.planExtractTitle")}
      body={
        <>
          {t("knowledge.dock.planBody", { count: plan.planned_calls })}
          {/* Part of the description, like the plan sentence — and a status region that
              exists from the first render, empty: the dialog stays mounted while a stale
              plan is read again, so the note arriving here is announced rather than
              silently swapped in. */}
          <span role="status" className="block text-foreground">
            {refreshed && t("knowledge.dock.planRefreshed")}
          </span>
        </>
      }
      badge={<ConfirmBadge icon={isCheck ? "refresh" : "spark"} />}
      openerId={openerId}
      busy={busy}
      onClose={onClose}
      cancelRef={cancelRef}
    >
      <div className="space-y-2 text-left">
        <p className="text-meta text-foreground">
          {t("knowledge.dock.planFrame", {
            max: plan.max_calls,
            answerRetries: plan.answer_retries,
            jobAttempts: plan.job_attempts,
          })}
        </p>
        <p className="text-meta text-foreground">{cost}</p>
        <div>
          <span className="block text-eyebrow font-bold uppercase tracking-wider text-muted">
            {t("knowledge.dock.planSegments")}
          </span>
          <ul className="mt-1 space-y-0.5">
            {plan.segments.map((segment) => (
              <li
                key={`${segment.call}\u0000${segment.chapter_id}\u0000${segment.start}`}
                className="text-eyebrow text-muted"
              >
                {t("knowledge.dock.planSegment", {
                  position: segment.position + 1,
                  title:
                    segment.title.trim() !== ""
                      ? segment.title
                      : t("knowledge.dock.runUntitledChapter"),
                  start: segment.start,
                  end: segment.end,
                  call: segment.call + 1,
                })}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <ConfirmFooter
        busy={busy}
        confirmDisabled={confirmDisabled}
        confirmTitle={t("knowledge.dock.planConfirm")}
        busyLabel={t("knowledge.dock.planBusy")}
        confirmLabel={t("knowledge.dock.planConfirm")}
        onCancel={onClose}
        onConfirm={onConfirm}
        cancelRef={cancelRef}
      />
    </KnowledgeConfirmDialog>
  );
}

export function KnowledgeDock() {
  // A new novel opens its own dock state, including the dialog and job lanes.
  const { novelId } = useParams({ from: "/novels/$novelId" });
  return <NovelKnowledgeDock key={novelId} novelId={novelId} />;
}

function NovelKnowledgeDock({ novelId }: { novelId: string }) {
  const t = useTranslation();
  const checkOperation = operationById("knowledge.check-consistency");
  const checkDescriptionId = useId();
  const checkReasonId = useId();
  const checkTriggerRef = useRef<HTMLButtonElement>(null);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const retryHadFocus = useRef<boolean | null>(null);
  const diagnosisHeadingRef = useRef<HTMLSpanElement>(null);
  const checkDescription = [
    t(checkOperation.purposeKey),
    ...(checkOperation.limitsKey !== null ? [t(checkOperation.limitsKey)] : []),
  ].join(" ");
  const availability = useOperationAvailability(checkOperation.id, novelId);
  const availabilitySettled = availability.fetchStatus === "idle";
  const availabilityFailed = availabilitySettled && availability.isError;
  // A refetch locks execution, but its predecessor still drives visibility
  // and focus until the new answer arrives.
  const availabilityState = availability.data?.state ?? null;
  const checkReady = availabilitySettled && availability.isSuccess && availabilityState === "ready";
  const unavailableReason =
    availabilityState === "unavailable" && !availabilityFailed ? availability.data?.reason ?? null : null;
  const checkSetupErrorVersion = useRef<number | null>(null);
  const checkMounted = useRef(false);
  useEffect(() => {
    checkMounted.current = true;
    return () => {
      checkMounted.current = false;
    };
  }, []);
  const navigate = useNavigate();
  const findings = useFindingsQuery(novelId);
  const enqueue = useEnqueueCheck(novelId);
  // The preview is read on the trigger's click (the hook stays disabled
  // here and the handler refetches it), so the click -> preview -> dialog
  // order holds before any enqueue.
  const checkPlanQuery = useConsistencyPlanQuery(novelId, false);
  const [checkPlanError, setCheckPlanError] = useState<unknown>(null);
  const [checkDialogPlan, setCheckDialogPlan] = useState<AnalysisPlan | null>(null);
  // The refresh after a stale refusal: the preview is read again under the
  // busy face, and the refreshed plan waits for a new confirmation.
  const [checkRefreshing, setCheckRefreshing] = useState(false);
  // The refreshed plan's dialog names the refusal it answers; an ordinary
  // open clears the mark.
  const [checkDialogRefreshed, setCheckDialogRefreshed] = useState(false);
  const acknowledge = useAcknowledgeFinding(novelId);
  const dismiss = useDismissFinding(novelId);
  // The decisions' per-row faces: the observer's own isPending/variables
  // pair cannot answer "which rows are busy" under concurrency, so the
  // dock enters and settles its own rows around each mutateAsync.
  const ackRows = useDecisionRows();
  const dismissRows = useDecisionRows();

  // The run detail's selection lives with the dock: the history list and
  // the finding cards' door open the same view, and the detail fetches
  // by run id alone — wherever the list stands.
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [highlightedFindingId, setHighlightedFindingId] = useState<string | null>(null);

  /** The door's answer: select the run and bring its section into view. */
  function viewRun(runId: string): void {
    setSelectedRunId(runId);
    requestAnimationFrame(() => {
      document
        .querySelector('[data-testid="knowledge-run-detail"]')
        ?.scrollIntoView({ block: "start" });
    });
  }

  /** A findings reference's jump: the card scrolls into view and stands
   *  highlighted a moment; a card already decided away jumps nowhere. */
  function jumpToFinding(findingId: string): void {
    const card = document.querySelector(
      `[data-testid="knowledge-finding"][data-finding-id="${findingId}"]`,
    );
    if (card === null) return;
    card.scrollIntoView({ block: "center" });
    setHighlightedFindingId(findingId);
    window.setTimeout(() => {
      setHighlightedFindingId((current) => (current === findingId ? null : current));
    }, 2000);
  }

  /** Acknowledge one finding — the row's face enters before the ask
   *  leaves and settles when its own answer lands. */
  async function acknowledgeFinding(findingId: string): Promise<void> {
    ackRows.begin(findingId);
    try {
      await acknowledge.mutateAsync(findingId);
      ackRows.settle(findingId, true);
    } catch {
      ackRows.settle(findingId, false);
    }
  }

  /** Dismiss one finding, on its row's own face. */
  async function dismissFinding(findingId: string): Promise<void> {
    dismissRows.begin(findingId);
    try {
      await dismiss.mutateAsync(findingId);
      dismissRows.settle(findingId, true);
    } catch {
      dismissRows.settle(findingId, false);
    }
  }

  // The lane adopts the session's outstanding job on mount (null when
  // idle), so a dock closed mid-job resumes the busy face when it
  // reopens instead of offering an idle trigger over running work.
  const [checkJobId, setCheckJobId] = useState<string | null>(() => laneJob(novelId, "check"));
  const [checkJobFailed, setCheckJobFailed] = useState(false);
  // The failed row's own code, kept when the settle clears the lane id: the
  // alert must still name a missing model after the poll's row is gone.
  const [checkJobFailure, setCheckJobFailure] = useState<string | null>(null);
  const checkJob = useJobQuery(checkJobId);
  // The lane-busy refusal names another tab's job. Poll it separately — it
  // was not adopted — so its settle clears the alert that named the wait.
  const [checkBlockedJobId, setCheckBlockedJobId] = useState<string | null>(null);
  const checkBlockedJob = useJobQuery(checkBlockedJobId);
  // `reset` is the observer's bound method (stable across renders); depending
  // on it directly keeps the settle effect from re-running — and invalidating
  // again — on every render the mutation object's own identity changes.
  const checkEnqueueReset = enqueue.reset;

  /** Adopt the check's job for polling — the session lane and the mount
   *  move together. */
  function adoptCheckJob(jobId: string): void {
    setLaneJob(novelId, "check", jobId);
    setCheckJobId(jobId);
  }

  // The honest busy: the enqueue in flight, or a job outstanding whose
  // poll still answers. A dead poll cannot keep the promise of movement
  // — it unlocks the trigger and names itself instead.
  const checkPollFailed = checkJob.isError;
  const canResumeCheckPoll = checkPollFailed && !jobGone(checkJob.error);
  const checkPlanBusy = checkPlanQuery.isFetching;
  const checkSubmitting = enqueue.isPending || checkPlanBusy || checkRefreshing;
  const checkBusy = checkSubmitting || (checkJobId !== null && !checkPollFailed);
  const checkLocked = checkBusy || (!checkReady && !canResumeCheckPoll);
  const checkFailed = checkPlanError !== null || enqueue.isError || checkJobFailed;
  // A lane-busy refusal is not a failure: another tab's check is queued or
  // already reading the novel, so the honest face names that wait.
  const checkLaneBusy = codeOf(enqueue.error) === "job-lane-busy";
  // The setup family — the codes whose fix lives in the AI rules — names
  // its own face, whichever door carried it: the preview's refusal, the
  // enqueue's 409 or the race guard's failed job. `ai-disabled` is the
  // user's own switch, and it speaks its own sentence through the same
  // mapping.
  const checkSetupCode: ErrorCode | null =
    setupCodeOf(codeOf(checkPlanError)) ??
    setupCodeOf(codeOf(enqueue.error)) ??
    setupCodeOf(checkJobFailure);
  const checkBudgetRefused =
    codeOf(checkPlanError) === "budget-refused" || codeOf(enqueue.error) === "budget-refused";
  const checkPromptRefused =
    codeOf(checkPlanError) === "prompt-refused" || codeOf(enqueue.error) === "prompt-refused";
  const checkLaneFace = checkFailed && checkLaneBusy;
  // A gone job cannot be polled again. If availability failed, its retry
  // is the only way to unlock a fresh start.
  const checkPollFace = checkPollFailed && !checkFailed && (canResumeCheckPoll || !availabilityFailed);
  const canShowReason = !checkBusy && !checkLaneFace && !checkPollFace;
  const showAvailabilityFailure = canShowReason && availabilityFailed;
  const showReason = canShowReason && (unavailableReason !== null || availabilityFailed);
  const previousAvailabilityState = useRef<string | null>(null);

  useEffect(() => {
    if (!availabilitySettled) return;
    const previous = previousAvailabilityState.current;
    previousAvailabilityState.current = availabilityState;

    // Refetch removes the retry button. Restore only focus lost with it;
    // a deliberate move during the request wins even on a forbidden answer.
    const fromRetry = retryHadFocus.current;
    retryHadFocus.current = null;
    if (fromRetry !== null) {
      if (!fromRetry || document.activeElement !== document.body) return;
      const target = availabilityState === "forbidden"
        ? diagnosisHeadingRef
        : availabilityFailed ? retryButtonRef : checkTriggerRef;
      target.current?.focus({ preventScroll: true });
    } else if (
      availabilityState === "forbidden" &&
      previous !== null &&
      previous !== "forbidden" &&
      document.activeElement === document.body
    ) {
      // The trigger and its dialog are gone. Keep focus on any surviving action.
      diagnosisHeadingRef.current?.focus({ preventScroll: true });
    }
  }, [availabilitySettled, availabilityState, availabilityFailed]);

  useEffect(() => {
    if (availabilitySettled && !checkReady) setCheckDialogPlan(null);
  }, [availabilitySettled, checkReady]);

  // A newer ready answer supersedes setup refusals from either door, but
  // cannot say anything about a refusal from the lane or a failed job.
  useEffect(() => {
    const version = checkSetupErrorVersion.current;
    if (!checkReady || version === null) return;
    const answer = queryClient.getQueryState(operationAvailabilityKey(checkOperation.id, novelId));
    if (answer?.dataUpdatedAt !== availability.dataUpdatedAt || answer.dataUpdateCount === version) {
      return;
    }
    checkSetupErrorVersion.current = null;
    if (setupCodeOf(codeOf(enqueue.error)) !== null) checkEnqueueReset();
    if (setupCodeOf(codeOf(checkPlanError)) !== null) setCheckPlanError(null);
  }, [
    availability.dataUpdatedAt,
    checkEnqueueReset,
    checkOperation.id,
    checkPlanError,
    checkReady,
    enqueue.error,
    novelId,
  ]);

  function latestAvailability() {
    return queryClient.getQueryState<OperationAvailability>(
      operationAvailabilityKey(checkOperation.id, novelId),
    );
  }

  // Async previews must re-read the gate, rather than reuse the render's
  // readiness from before the request.
  function canStartCheck(): boolean {
    const answer = latestAvailability();
    return (
      checkMounted.current &&
      answer?.status === "success" &&
      answer.fetchStatus === "idle" &&
      !answer.isInvalidated &&
      answer.data?.state === "ready"
    );
  }

  function refreshAfterCheckRefusal(error: unknown): void {
    if (setupCodeOf(codeOf(error)) !== null) {
      checkSetupErrorVersion.current = latestAvailability()?.dataUpdateCount ?? 0;
    }
    if (checkMounted.current) void availability.refetch();
  }

  // The wait's end: when the job the refusal named settles, its result is
  // reloaded into the queue it lands in (findings), then the alert leaves.
  // A row that is gone (404) has no result to load. The refused request
  // stays unaccepted — nothing here adopts the job or polls it into a lane
  // of this dock's own.
  useEffect(() => {
    if (checkBlockedJobId === null) return;
    const status = checkBlockedJob.data?.status;
    const settled = status === "done" || status === "failed";
    if (!settled && !jobGone(checkBlockedJob.error)) return;
    let cancelled = false;
    void (async () => {
      if (settled) {
        await queryClient.invalidateQueries({ queryKey: ["knowledge", "findings", novelId] });
        await queryClient.invalidateQueries({ queryKey: ["knowledge", "runs", novelId] });
        if (cancelled) return;
      }
      setCheckBlockedJobId(null);
      checkEnqueueReset();
    })();
    return () => {
      cancelled = true;
    };
  }, [
    checkBlockedJobId,
    checkBlockedJob.data?.status,
    checkBlockedJob.error,
    checkEnqueueReset,
    novelId,
  ]);

  // The settle beat: a done or failed row refetches the pending findings
  // (the check's result IS the queue), and only then does the busy face
  // lift — the count the writer reads next is the refetched truth. The
  // lane retires with the jobId; no timer outlives the answer. A dock
  // closed before the settle cancels only the state writes: the lane
  // keeps the id, and the reopened dock re-runs this beat.
  useEffect(() => {
    const status = checkJob.data?.status;
    if (checkJobId === null || (status !== "done" && status !== "failed")) return;
    let cancelled = false;
    void (async () => {
      await queryClient.invalidateQueries({ queryKey: ["knowledge", "findings", novelId] });
      await queryClient.invalidateQueries({ queryKey: ["knowledge", "runs", novelId] });
      if (cancelled) return;
      setCheckJobFailed(status === "failed");
      setCheckJobFailure(status === "failed" ? (checkJob.data?.error ?? null) : null);
      setLaneJob(novelId, "check", null);
      setCheckJobId(null);
    })();
    return () => {
      cancelled = true;
    };
  }, [checkJobId, checkJob.data?.status, checkJob.data?.error, novelId]);

  /** The preview's fresh answer, or null after naming its refusal. */
  async function fetchCheckPlan(): Promise<AnalysisPlan | null> {
    const result = await checkPlanQuery.refetch();
    if (result.isError || result.data === undefined) {
      const error = result.error ?? new Error("no consistency plan");
      setCheckPlanError(error);
      if (setupCodeOf(codeOf(error)) !== null) refreshAfterCheckRefusal(error);
      return null;
    }
    setCheckPlanError(null);
    return result.data;
  }

  /** Send a confirmed plan. After a stale refusal, check availability and
   *  read the preview again; the refreshed plan is shown for a new confirmation
   *  — a single-call plan too, never resent on its own. When availability is
   *  lost or the preview fails meanwhile, the refusal surfaces instead. Other
   *  refusals keep their alert face. */
  async function submitCheck(planDigest: string): Promise<void> {
    if (!canStartCheck()) return;
    try {
      const accepted = await enqueue.mutateAsync({ plan_digest: planDigest });
      adoptCheckJob(accepted.job_id);
      setCheckDialogPlan(null);
    } catch (error) {
      if (codeOf(error) === "proposal-stale") {
        enqueue.reset();
        if (!checkMounted.current) return;
        setCheckRefreshing(true);
        try {
          const current = await availability.refetch();
          const fresh = current.isSuccess && current.data.state === "ready" && canStartCheck()
            ? await fetchCheckPlan()
            : null;
          if (fresh === null || !canStartCheck()) {
            setCheckDialogPlan(null);
          } else {
            // The refreshed plan awaits a new explicit confirmation, at one call too.
            setCheckDialogPlan(fresh);
            setCheckDialogRefreshed(true);
          }
        } finally {
          setCheckRefreshing(false);
        }
        return;
      }
      setCheckDialogPlan(null);
      // A lane-busy refusal names the job to wait for; its settle clears the
      // alert. Any other refusal keeps the mutation's own error face.
      setCheckBlockedJobId(laneBusyJobId(error));
      refreshAfterCheckRefusal(error);
    }
  }

  /** The trigger's one contract: while the lane holds a job whose poll
   *  failed, the click RESUMES the poll — the job may still be running
   *  server-side, and a fresh enqueue would pile a second check onto it
   *  (nothing refuses it there) — unless the poll answered 404: the row
   *  itself is gone, no resume could ever answer, and the click clears
   *  the lane and enqueues fresh. A fresh enqueue also when the lane is
   *  idle or the job settled failed; a refused enqueue keeps the
   *  trigger live (the lane never heard of it — the retry is the same
   *  button again). A multi-call plan asks the preview first and opens
   *  the confirmation dialog; a one-call plan enqueues at once. */
  async function check(): Promise<void> {
    if (checkBusy || availabilityState === "forbidden") return;
    if (canResumeCheckPoll) {
      void checkJob.refetch();
      return;
    }
    if (!canStartCheck()) return;
    if (checkJobId !== null && checkPollFailed) {
      setLaneJob(novelId, "check", null);
      setCheckJobId(null);
    }
    setCheckJobFailed(false);
    setCheckJobFailure(null);
    setCheckBlockedJobId(null);
    setCheckPlanError(null);
    enqueue.reset();
    const plan = await fetchCheckPlan();
    if (plan === null || !canStartCheck()) return;
    if (plan.planned_calls >= 2) {
      setCheckDialogPlan(plan);
      setCheckDialogRefreshed(false);
      return;
    }
    await submitCheck(plan.plan_digest);
  }

  // The entity chips' read: the novel's whole canon, unfiltered — the
  // graph and the dossiers (Tasks 3/5) narrow the same key; the dock
  // names what the book has.
  const entities = useEntitiesQuery(novelId);

  // The extraction's target: the shell's dock fallback — the chapter
  // last written in, from the same cached list the workspace rail reads
  // (one truth, deduped). The target note names it, so the writer sees
  // exactly what the extraction will read; no chapter, no trigger.
  const chapters = useChaptersQuery(novelId);
  const chapterId = activeChapterFallback(chapters.data ?? []);
  const chapter = chapters.data?.find((row) => row.id === chapterId) ?? null;
  // Click-driven like the check preview: fetched explicitly for the chapter
  // the writer confirmed, so a later active-chapter change cannot move it.
  const [extractPlanError, setExtractPlanError] = useState<unknown>(null);
  const [extractPlanFetching, setExtractPlanFetching] = useState(false);
  const [extractDialogPlan, setExtractDialogPlan] = useState<ExtractDialogPlan | null>(null);

  const suggestions = usePendingSuggestionsQuery(novelId);
  const extractEnqueue = useEnqueueExtraction(novelId);
  const accept = useAcceptSuggestion(novelId);
  const discard = useDiscardSuggestion(novelId);
  // The review decisions' per-row faces, the findings' own discipline.
  const acceptRows = useDecisionRows();
  const discardRows = useDecisionRows();

  /** Accept one proposal: the entity is born, and the relations the
   *  accept could not place are announced once, on the row's own settle. */
  async function acceptSuggestion(suggestionId: string): Promise<void> {
    acceptRows.begin(suggestionId);
    try {
      const accepted = await accept.mutateAsync(suggestionId);
      onAccepted(accepted);
      acceptRows.settle(suggestionId, true);
    } catch {
      acceptRows.settle(suggestionId, false);
    }
  }

  /** Discard one proposal: the standing note leaves with the decision,
   *  and the row's face settles on its own answer. */
  async function discardSuggestion(suggestionId: string): Promise<void> {
    setSkippedNote(null);
    discardRows.begin(suggestionId);
    try {
      await discard.mutateAsync(suggestionId);
      discardRows.settle(suggestionId, true);
    } catch {
      discardRows.settle(suggestionId, false);
    }
  }

  // The extraction lane — the check's own discipline, one job at a time
  // on its own lane, adopted from the session on mount like the check's:
  // the settle refetches the suggestion queue (the extraction's result IS
  // the proposals), never the entities (only an accept creates one).
  const [extractJobId, setExtractJobId] = useState<string | null>(() =>
    laneJob(novelId, "extract"),
  );
  const [extractJobFailed, setExtractJobFailed] = useState(false);
  // The failed row's own code, the check lane's carry: the alert outlives
  // the id the settle clears.
  const [extractJobFailure, setExtractJobFailure] = useState<string | null>(null);
  const extractJob = useJobQuery(extractJobId);
  // The extraction lane's own blocked wait, the check's discipline: the 409
  // names the job, and its settle lifts the alert without adopting it.
  const [extractBlockedJobId, setExtractBlockedJobId] = useState<string | null>(null);
  const extractBlockedJob = useJobQuery(extractBlockedJobId);
  // The observer's bound `reset`, stable across renders — the settle effect's
  // dependency, so it does not re-run on the mutation object's new identity.
  const extractEnqueueReset = extractEnqueue.reset;
  // The accept's skipped relations (D8): announced once, transient —
  // the next decision or extraction clears the note; nothing persists it.
  const [skippedNote, setSkippedNote] = useState<string | null>(null);

  const extractPollFailed = extractJob.isError;
  const extractPlanBusy = extractPlanFetching;
  const extractBusy =
    extractEnqueue.isPending || extractPlanBusy || (extractJobId !== null && !extractPollFailed);
  const extractFailed =
    extractPlanError !== null || extractEnqueue.isError || extractJobFailed;
  // The lane-busy 409 is the same wait the check trigger names: another tab
  // holds the novel's extraction lane; retry after it settles.
  const extractLaneBusy = codeOf(extractEnqueue.error) === "job-lane-busy";
  // The check lane's setup family, the extraction lane's own read.
  const extractSetupCode: ErrorCode | null =
    setupCodeOf(codeOf(extractPlanError)) ??
    setupCodeOf(codeOf(extractEnqueue.error)) ??
    setupCodeOf(extractJobFailure);
  const extractBudgetRefused =
    codeOf(extractPlanError) === "budget-refused" ||
    codeOf(extractEnqueue.error) === "budget-refused";
  const extractPromptRefused =
    codeOf(extractPlanError) === "prompt-refused" ||
    codeOf(extractEnqueue.error) === "prompt-refused";

  useEffect(() => {
    if (extractBlockedJobId === null) return;
    const status = extractBlockedJob.data?.status;
    const settled = status === "done" || status === "failed";
    if (!settled && !jobGone(extractBlockedJob.error)) return;
    let cancelled = false;
    void (async () => {
      if (settled) {
        await queryClient.invalidateQueries({ queryKey: ["knowledge", "suggestions", novelId] });
        await queryClient.invalidateQueries({ queryKey: ["knowledge", "runs", novelId] });
        if (cancelled) return;
      }
      setExtractBlockedJobId(null);
      extractEnqueueReset();
    })();
    return () => {
      cancelled = true;
    };
  }, [
    extractBlockedJobId,
    extractBlockedJob.data?.status,
    extractBlockedJob.error,
    extractEnqueueReset,
    novelId,
  ]);

  useEffect(() => {
    const status = extractJob.data?.status;
    if (extractJobId === null || (status !== "done" && status !== "failed")) return;
    let cancelled = false;
    void (async () => {
      await queryClient.invalidateQueries({ queryKey: ["knowledge", "suggestions", novelId] });
      await queryClient.invalidateQueries({ queryKey: ["knowledge", "runs", novelId] });
      if (cancelled) return;
      setExtractJobFailed(status === "failed");
      setExtractJobFailure(status === "failed" ? (extractJob.data?.error ?? null) : null);
      setLaneJob(novelId, "extract", null);
      setExtractJobId(null);
    })();
    return () => {
      cancelled = true;
    };
  }, [extractJobId, extractJob.data?.status, extractJob.data?.error, novelId]);

  /** The extraction preview's fresh answer for one chapter, or null after
   *  naming its refusal. The target is explicit so a stale confirmation's
   *  replacement plan stays bound to the chapter the writer confirmed. */
  async function fetchExtractPlan(targetChapterId: string): Promise<AnalysisPlan | null> {
    setExtractPlanFetching(true);
    try {
      const plan = await fetchExtractionPlan(novelId, targetChapterId);
      setExtractPlanError(null);
      return plan;
    } catch (error) {
      setExtractPlanError(error);
      return null;
    } finally {
      setExtractPlanFetching(false);
    }
  }

  /** Confirm and enqueue the extraction for the chapter the dialog
   *  previewed — never a later active-chapter change. A stale refusal
   *  refetches the preview and shows the fresh plan again for a new
   *  confirmation — a single-call plan too, never resent on its own. When the
   *  refetch fails, the refusal surfaces instead and the dialog closes. Any
   *  other refusal closes the dialog and keeps the alert face. */
  async function submitExtract(planDigest: string, targetChapterId: string): Promise<void> {
    try {
      const accepted = await extractEnqueue.mutateAsync({
        chapterId: targetChapterId,
        plan_digest: planDigest,
      });
      setLaneJob(novelId, "extract", accepted.job_id);
      setExtractJobId(accepted.job_id);
      setExtractDialogPlan(null);
    } catch (error) {
      if (codeOf(error) === "proposal-stale") {
        extractEnqueue.reset();
        const fresh = await fetchExtractPlan(targetChapterId);
        if (fresh === null) {
          setExtractDialogPlan(null);
        } else {
          // The refreshed plan awaits a new explicit confirmation, at one call too.
          setExtractDialogPlan({ plan: fresh, chapterId: targetChapterId, refreshed: true });
        }
        return;
      }
      setExtractDialogPlan(null);
      // The lane-busy refusal names the job to wait for; its settle clears
      // the alert. Any other refusal keeps the mutation's own error face.
      setExtractBlockedJobId(laneBusyJobId(error));
    }
  }

  /** The extraction trigger's contract, the check's own: while the lane
   *  holds a job whose poll failed, the click resumes the poll — never a
   *  second enqueue over work the server may still be running — unless
   *  the poll answered 404 (the row itself is gone; the click clears the
   *  lane and enqueues fresh, the check's own 404 discipline). No
   *  chapter is a no-op (the trigger is not offered); a refused enqueue
   *  keeps the trigger live. A multi-call plan asks the preview first and
   *  opens the confirmation dialog; a one-call plan enqueues at once. */
  async function extract(): Promise<void> {
    if (extractJobId !== null && extractJob.isError) {
      if (!jobGone(extractJob.error)) {
        void extractJob.refetch();
        return;
      }
      setLaneJob(novelId, "extract", null);
      setExtractJobId(null);
    }
    if (chapterId === null) return;
    setExtractJobFailed(false);
    setExtractJobFailure(null);
    setSkippedNote(null);
    setExtractBlockedJobId(null);
    setExtractPlanError(null);
    extractEnqueue.reset();
    const plan = await fetchExtractPlan(chapterId);
    if (plan === null) return;
    if (plan.planned_calls >= 2) {
      setExtractDialogPlan({ plan, chapterId });
      return;
    }
    await submitExtract(plan.plan_digest, chapterId);
  }

  /** The accept's answer: the skipped relations are announced once, in
   *  the locale's own plural, naming the targets accept could not reach.
   *  A clean accept clears any standing note — the note belongs to the
   *  one decision that earned it. */
  function onAccepted(accepted: Accept) {
    const skipped = accepted.skipped_relations;
    setSkippedNote(
      skipped.length > 0
        ? t("knowledge.dock.relationSkipped", {
            count: skipped.length,
            names: skipped.map((skip) => skip.target_name).join(", "),
          })
        : null,
    );
  }

  const count = findings.data?.length ?? 0;
  const entityCount = entities.data?.length ?? 0;

  return (
    <div data-testid="knowledge-dock" className="space-y-3">
      {/* The consistency section — the draft's diagnosis header (the
          eyebrow left, the open count right) and the check's trigger.
          The count is a live region: the settle's result announces
          itself without stealing focus. */}
      <section aria-label={t("knowledge.dock.diagnosis")} className="space-y-2">
        <div className="flex items-center justify-between">
          <span
            ref={diagnosisHeadingRef}
            tabIndex={-1}
            data-testid="knowledge-diagnosis-heading"
            className={CARD_EYEBROW}
          >
            {t("knowledge.dock.diagnosis")}
          </span>
          <span
            role="status"
            className={`text-eyebrow font-semibold ${count > 0 ? "text-warning" : "text-muted"}`}
          >
            {findings.isSuccess ? t("knowledge.dock.openCount", { count }) : "—"}
          </span>
        </div>
        {availabilityState !== "forbidden" && (
          <div
            className={
              showAvailabilityFailure
                ? "flex flex-col gap-2.5 rounded-[var(--radius-surface)] bg-surface p-4 shadow-card"
                : "space-y-2"
            }
          >
            <button
              id="knowledge-check-trigger"
              ref={checkTriggerRef}
              type="button"
              onClick={() => void check()}
              aria-disabled={checkLocked}
              aria-busy={checkBusy}
              aria-describedby={[
                checkDescriptionId,
                ...(showReason ? [checkReasonId] : []),
              ].join(" ")}
              className={`flex w-full items-center justify-center gap-1.5 border font-medium transition-colors aria-disabled:cursor-not-allowed ${FOCUS} ${
                showAvailabilityFailure
                  ? "min-h-8 rounded-[var(--radius-control)] border-outline-variant bg-surface-container-high text-label text-muted opacity-70"
                  : "rounded-[var(--radius-sm)] border-border bg-surface-container-low px-2 py-1.5 text-meta text-foreground hover:bg-surface-container aria-disabled:opacity-60"
              }`}
            >
              {showAvailabilityFailure ? <Icon name="lock" size={15} /> : <Icon name="refresh" size={13} />}
              <span>{checkBusy ? t("knowledge.dock.checkBusy") : t(checkOperation.titleKey)}</span>
            </button>
            <span id={checkDescriptionId} className="sr-only">
              {checkDescription}
            </span>
            {!checkBusy &&
              (checkLaneFace ? (
                <p role="alert" className="text-meta text-danger">
                  {t("errors.jobLaneBusy")}
                </p>
              ) : checkPollFace ? (
                <p role="alert" className="text-meta text-danger">
                  {t("knowledge.dock.pollFailed")}
                </p>
              ) : unavailableReason !== null ? (
                <SetupNotice
                  persistent
                  id={checkReasonId}
                  code={unavailableReason}
                />
              ) : showAvailabilityFailure ? (
                <>
                  <p id={checkReasonId} role="alert" className="text-meta leading-relaxed text-muted">
                    {t("knowledge.dock.checkUnevaluated")}
                  </p>
                  <button
                    ref={retryButtonRef}
                    type="button"
                    onClick={(event) => {
                      retryHadFocus.current = document.activeElement === event.currentTarget;
                      void availability.refetch();
                    }}
                    className={`inline-flex min-h-7 items-center justify-center gap-1.5 self-start rounded-[var(--radius-control)] border border-outline-variant bg-surface px-3 text-label font-medium text-foreground shadow-card transition-colors hover:bg-surface-container-high ${FOCUS}`}
                  >
                    <Icon name="refresh" size={14} />
                    {t("knowledge.dock.checkAgain")}
                  </button>
                </>
              ) : checkFailed ? (
                checkBudgetRefused ? (
                  <p role="alert" className="text-meta text-danger">{t(CODE_KEY["budget-refused"])}</p>
                ) : checkPromptRefused ? (
                  <p role="alert" className="text-meta text-danger">{t(CODE_KEY["prompt-refused"])}</p>
                ) : checkSetupCode !== null ? (
                  <SetupNotice code={checkSetupCode} />
                ) : (
                  <p role="alert" className="text-meta text-danger">
                    {t(
                      checkJobFailure === "proposal-stale"
                        ? "knowledge.dock.savedPlanUnverified"
                        : "knowledge.dock.checkFailed",
                    )}
                  </p>
                )
              ) : null)}
          </div>
        )}
      </section>

      {/* The findings queue — the rows the server files, the honest
          loading, outage and empty faces apart from each other. */}
      {findings.isPending ? (
        <p role="status" className="py-3 text-center text-meta text-muted">
          {t("knowledge.dock.loading")}
        </p>
      ) : findings.isError ? (
        <OutageFace message={t("knowledge.dock.loadFailed")} onRetry={() => void findings.refetch()} />
      ) : findings.data.length === 0 ? (
        <div
          data-testid="knowledge-empty"
          className="space-y-1 rounded-[var(--radius-control)] border border-border bg-panel py-4 text-center"
        >
          <span className="inline-block text-success">
            <Icon name="checkCircle" size={20} />
          </span>
          <p className="text-meta font-medium text-muted">{t("knowledge.dock.empty")}</p>
          <p className="px-3 text-eyebrow text-muted">{t("knowledge.dock.emptyNote")}</p>
        </div>
      ) : (
        <ul className="space-y-2.5">
          {findings.data.map((finding) => (
            <FindingCard
              key={finding.id}
              finding={finding}
              t={t}
              ackBusy={ackRows.pending.has(finding.id)}
              dismissBusy={dismissRows.pending.has(finding.id)}
              failed={ackRows.refused.has(finding.id) || dismissRows.refused.has(finding.id)}
              highlighted={highlightedFindingId === finding.id}
              onAcknowledge={(findingId) => void acknowledgeFinding(findingId)}
              onDismiss={(findingId) => void dismissFinding(findingId)}
              onViewRun={(runId) => viewRun(runId)}
            />
          ))}
        </ul>
      )}

      {/* The entity chips — the novel's real canon (W5 Task 2; the #867
          spotlight retired). The draft's chip geometry: the type's glyph,
          the row's own name, the type as the honest label. No verified
          state is invented — the row carries none. */}
      <section aria-label={t("knowledge.dock.entities")} className="space-y-2">
        <div className="flex items-center justify-between">
          <span className={CARD_EYEBROW}>{t("knowledge.dock.entities")}</span>
          <span role="status" className="text-eyebrow font-semibold text-muted">
            {entities.isSuccess ? t("knowledge.dock.entityCount", { count: entityCount }) : "—"}
          </span>
        </div>
        {entities.isPending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("knowledge.dock.entitiesLoading")}
          </p>
        ) : entities.isError ? (
          <OutageFace message={t("knowledge.dock.entitiesFailed")} onRetry={() => void entities.refetch()} />
        ) : entities.data.length === 0 ? (
          <div
            data-testid="knowledge-entities-empty"
            className="space-y-1 rounded-[var(--radius-control)] border border-border bg-panel py-4 text-center"
          >
            <span className="inline-block text-muted">
              <Icon name="knowledge" size={20} />
            </span>
            <p className="text-meta font-medium text-muted">{t("knowledge.dock.entitiesEmpty")}</p>
            <p className="px-3 text-eyebrow text-muted">{t("knowledge.dock.entitiesEmptyNote")}</p>
          </div>
        ) : (
          <ul className="flex flex-wrap gap-1.5">
            {entities.data.map((entity) => (
              // The chip is a door (W5 Task 3 — the inert interim retired):
              // its click opens the lore graph with this row selected, the
              // `entity` search param the graph's dossier reads on arrival.
              <li key={entity.id}>
                <button
                  type="button"
                  data-testid="knowledge-entity-chip"
                  onClick={() =>
                    void navigate({
                      to: "/novels/$novelId/knowledge/graph",
                      params: { novelId },
                      search: { entity: entity.id },
                    })
                  }
                  className={`inline-flex min-h-6 items-center gap-1 rounded-full bg-surface-container-high px-2 py-0.5 text-eyebrow transition-colors hover:bg-surface-container-highest ${FOCUS}`}
                >
                  <span className="text-muted">
                    <Icon name={entityTypeIcon(entity.type)} size={12} />
                  </span>
                  <span className="font-medium text-foreground">{entity.name}</span>
                  {/* The type label rides foreground/80, not muted: the
                      chip's container-high ground leaves muted below the
                      AA floor on both faces (4.33 light / 4.25 dark — the
                      E2E's axe gate caught what jsdom cannot lay out); the
                      blend keeps the label one step under the name and
                      clears 4.5:1 on both halves, the zen idle-preset
                      precedent. The icon stays muted — decoration, not
                      text, and beside the name it names. */}
                  <span className="text-eyebrow text-foreground/80">
                    {entityTypeLabel(t, entity.type)}
                  </span>
                  {entity.scope === "series" && (
                    <span
                      data-testid="knowledge-chip-series-badge"
                      className="rounded-full bg-secondary/15 px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider text-foreground"
                    >
                      {t("knowledge.canon.seriesBadge")}
                    </span>
                  )}
                  {entity.overrides_entity_id != null && (
                    <span
                      data-testid="knowledge-chip-overlay-badge"
                      className="rounded-full bg-surface-container-highest px-1.5 py-0.5 text-eyebrow font-bold uppercase tracking-wider text-foreground"
                    >
                      {t("knowledge.canon.overlayBadge")}
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* The extraction and its review — the trigger rides the check's
          own job lane; the proposals it files stand for review below,
          and the queue outlives the job that filled it (a dock reopened
          later still owes the writer the decisions). */}
      <section aria-label={t("knowledge.dock.extraction")} className="space-y-2">
        <span className={CARD_EYEBROW}>{t("knowledge.dock.extraction")}</span>
        {chapters.isPending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("knowledge.dock.chaptersLoading")}
          </p>
        ) : chapters.isError ? (
          <OutageFace message={t("knowledge.dock.chaptersFailed")} onRetry={() => void chapters.refetch()} />
        ) : chapterId === null ? (
          <p className="text-meta text-muted">{t("knowledge.dock.noChapters")}</p>
        ) : (
          <>
            <button
              id="knowledge-extract-trigger"
              type="button"
              onClick={() => void extract()}
              disabled={extractBusy}
              aria-busy={extractBusy}
              className={`flex w-full items-center justify-center gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
            >
              <Icon name="spark" size={13} />
              <span>{extractBusy ? t("knowledge.dock.extractBusy") : t("knowledge.dock.extract")}</span>
            </button>
            {chapter !== null && (
              <p className="text-eyebrow text-muted">
                {t("knowledge.dock.extractTarget", { title: chapter.title })}
              </p>
            )}
          </>
        )}
        {extractFailed &&
          (extractLaneBusy ? (
            <p role="alert" className="text-meta text-danger">
              {t("errors.jobLaneBusy")}
            </p>
          ) : extractBudgetRefused ? (
            <p role="alert" className="text-meta text-danger">
              {t(CODE_KEY["budget-refused"])}
            </p>
          ) : extractPromptRefused ? (
            <p role="alert" className="text-meta text-danger">
              {t(CODE_KEY["prompt-refused"])}
            </p>
          ) : extractSetupCode !== null ? (
            <SetupNotice code={extractSetupCode} />
          ) : (
            <p role="alert" className="text-meta text-danger">
              {t(
                extractJobFailure === "proposal-stale"
                  ? "knowledge.dock.savedPlanUnverified"
                  : "knowledge.dock.extractFailed",
              )}
            </p>
          ))}
        {extractPollFailed && !extractFailed && (
          <p role="alert" className="text-meta text-danger">
            {t("knowledge.dock.extractPollFailed")}
          </p>
        )}

        {suggestions.isPending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("knowledge.dock.suggestionsLoading")}
          </p>
        ) : suggestions.isError ? (
          <OutageFace
            message={t("knowledge.dock.suggestionsFailed")}
            onRetry={() => void suggestions.refetch()}
          />
        ) : suggestions.data.length === 0 ? (
          <p data-testid="knowledge-suggestions-empty" className="text-meta text-muted">
            {t("knowledge.dock.suggestionsEmpty")}
          </p>
        ) : (
          <ul className="space-y-2.5">
            {suggestions.data.map((suggestion) => (
              <SuggestionCard
                key={suggestion.id}
                suggestion={suggestion}
                t={t}
                acceptBusy={acceptRows.pending.has(suggestion.id)}
                discardBusy={discardRows.pending.has(suggestion.id)}
                failed={acceptRows.refused.has(suggestion.id) || discardRows.refused.has(suggestion.id)}
                onAccept={(suggestionId) => void acceptSuggestion(suggestionId)}
                onDiscard={(suggestionId) => void discardSuggestion(suggestionId)}
              />
            ))}
          </ul>
        )}
        {skippedNote !== null && (
          <p role="status" className="text-eyebrow text-muted">
            {skippedNote}
          </p>
        )}
      </section>

      {/* The run history — the fifth section: every check and extraction
          run this novel recorded, its detail on selection, and the
          finding cards' door landing in the same view. */}
      <RunHistory
        novelId={novelId}
        selectedRunId={selectedRunId}
        onSelectRun={(runId) => setSelectedRunId(runId)}
        onJumpToFinding={(findingId) => jumpToFinding(findingId)}
        presentFindingIds={new Set(findings.data?.map((finding) => finding.id) ?? [])}
      />

      {checkDialogPlan !== null && availabilityState !== "forbidden" && (
        <PlanConfirmDialog
          plan={checkDialogPlan}
          kind="check"
          openerId="knowledge-check-trigger"
          busy={checkSubmitting}
          confirmDisabled={!checkReady}
          refreshed={checkDialogRefreshed}
          onClose={() => {
            if (!checkSubmitting) setCheckDialogPlan(null);
          }}
          onConfirm={() => void submitCheck(checkDialogPlan.plan_digest)}
        />
      )}
      {extractDialogPlan !== null && (
        <PlanConfirmDialog
          plan={extractDialogPlan.plan}
          kind="extract"
          openerId="knowledge-extract-trigger"
          busy={extractEnqueue.isPending || extractPlanBusy}
          refreshed={extractDialogPlan.refreshed === true}
          onClose={() => {
            if (!extractEnqueue.isPending && !extractPlanBusy) setExtractDialogPlan(null);
          }}
          onConfirm={() =>
            void submitExtract(extractDialogPlan.plan.plan_digest, extractDialogPlan.chapterId)
          }
        />
      )}
    </div>
  );
}
