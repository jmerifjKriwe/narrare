/**
 * The proposals panel (contract 2.2, Task 3) — the right inspector column's
 * section the Stitch round drew (workspace-proposals): the scene's pending
 * rewrites as per-hunk cards, base struck and dimmed over its replacement,
 * each hunk accepted or discarded explicitly (never accept-all). A stale
 * proposal wears the honest notice and offers only discard/regenerate;
 * regenerate discards the stale row and creates anew over its stored base
 * passage under the flushed stamp — no new backend semantics, and a base
 * that no longer resolves refuses honestly in place.
 *
 * Every mutation answers to the flush gate first (the page's autosave
 * seam): nothing is sent on an unsaved document. An accept's SceneRead is
 * handed to the page, which adopts body and stamp through the editor's
 * remount path; refusals refresh the lists — a stale accept lands here as
 * the stale face, an already-decided hunk as the refreshed cards.
 */

import { useState } from "react";

import type { ProposalHunkRead, ProposalRead, Scene } from "@shell/lib/api/client";
import { canonicalize, SCENE_PROFILE_ID } from "@shell/lib/content";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

import { type ProposalFlushGate, proposalErrorKey } from "./proposals";
import { SceneProse } from "./SceneProse";
import {
  useAcceptProposalHunk,
  useCreateProposal,
  useDiscardProposal,
  useDiscardProposalHunk,
  useProposalsQuery,
} from "./writingQuery";

/** One hunk's canonical face — the parsed scene-prose/2 document, never the
 *  raw markers (the ghost preview's own discipline). */
function HunkText({ text, muted }: { text: string; muted: boolean }) {
  const { document } = canonicalize(text, SCENE_PROFILE_ID);
  return (
    <div className={muted ? "leading-relaxed text-muted line-through" : "leading-relaxed"}>
      <SceneProse document={document} />
    </div>
  );
}

/** A short, single-line excerpt of a hunk for its per-hunk button's
 *  accessible name: the quoted base text when it has any, else the
 *  replacement, cut at 40 characters. */
function hunkExcerpt(hunk: ProposalHunkRead): string {
  const source = hunk.quote.trim() !== "" ? hunk.quote : hunk.replacement;
  const collapsed = source.replace(/\s+/g, " ").trim();
  // Cut by code point, never by UTF-16 unit: a split astral character would
  // leave a lone surrogate in the accessible name.
  const points = Array.from(collapsed);
  return points.length > 40 ? `${points.slice(0, 40).join("").trimEnd()}…` : collapsed;
}

/** A per-hunk action's accessible name: the hunk and proposal numbers plus
 *  the hunk's excerpt, or just the numbers when it has no text to quote. */
function hunkActionLabel(
  translate: ReturnType<typeof useTranslation>,
  action: "accept" | "discard",
  hunk: ProposalHunkRead,
  proposal: number,
): string {
  const excerpt = hunkExcerpt(hunk);
  const number = hunk.ordinal + 1;
  if (excerpt === "") {
    return translate(
      action === "accept"
        ? "writing.workspace.proposals.acceptHunkNoText"
        : "writing.workspace.proposals.discardHunkNoText",
      { number, proposal },
    );
  }
  return translate(
    action === "accept"
      ? "writing.workspace.proposals.acceptHunk"
      : "writing.workspace.proposals.discardHunk",
    { number, proposal, excerpt },
  );
}

const ACCEPT_BUTTON =
  "rounded-[var(--radius-control)] bg-primary px-2.5 py-1 text-meta font-semibold text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60";
const DISCARD_BUTTON =
  "rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-muted transition-colors hover:bg-surface-container-low hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60";

export function ProposalsPanel({
  novelId,
  sceneId,
  sceneLabel,
  flushGate,
  onSceneAccepted,
}: {
  novelId: string;
  sceneId: string;
  /** The scene-code pill the draft draws beside the title (K1 · S2). */
  sceneLabel?: string | null;
  /** Flush-first before every mutation; resolves the live stamp or null.
   *  Required: no proposal call may be sent over an unsaved document, so
   *  the type itself refuses a gateless panel. */
  flushGate: ProposalFlushGate;
  /** An accept's updated scene — the page adopts body and stamp. */
  onSceneAccepted?: (scene: Scene) => void;
}) {
  const t = useTranslation();
  const pending = useProposalsQuery(novelId, sceneId, "pending");
  const partially = useProposalsQuery(novelId, sceneId, "partially_applied");
  const stale = useProposalsQuery(novelId, sceneId, "stale");
  const createProposal = useCreateProposal();
  const acceptHunk = useAcceptProposalHunk();
  const discardHunk = useDiscardProposalHunk();
  const discardProposal = useDiscardProposal();

  const [noticeKey, setNoticeKey] = useState<MessageKey | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const queries = [pending, partially, stale];
  const loading = queries.some((query) => query.isPending);
  const failed = queries.some((query) => query.isError);
  const proposals: ProposalRead[] = [
    ...(pending.data ?? []),
    ...(partially.data ?? []),
    ...(stale.data ?? []),
  ]
    .filter((proposal, index, all) => all.findIndex((other) => other.id === proposal.id) === index)
    .sort((a, b) => a.created_at.localeCompare(b.created_at));

  /** The flush gate: settle the autosave before anything is sent. A failed
   *  save names itself and stops the mutation — the editor keeps the words
   *  and its own failure face. */
  async function gate(): Promise<string | null> {
    const stamp = await flushGate();
    if (stamp === null) setNoticeKey("writing.workspace.proposals.errorFlush");
    return stamp;
  }

  function refresh(): void {
    for (const query of queries) void query.refetch();
  }

  async function handleAccept(proposal: ProposalRead, hunk: ProposalHunkRead): Promise<void> {
    if (busyId !== null) return;
    setBusyId(hunk.id);
    setNoticeKey(null);
    try {
      if ((await gate()) === null) return;
      const scene = await acceptHunk.mutateAsync({
        novelId,
        sceneId,
        proposalId: proposal.id,
        hunkId: hunk.id,
      });
      onSceneAccepted?.(scene);
    } catch (error) {
      // A stale refusal lands as the stale card itself after the refresh —
      // the same sentence as a notice above it would say it twice.
      const key = proposalErrorKey(error);
      if (key !== "writing.workspace.proposals.staleBody") setNoticeKey(key);
      refresh();
    } finally {
      setBusyId(null);
    }
  }

  async function handleDiscardHunk(
    proposal: ProposalRead,
    hunk: ProposalHunkRead,
  ): Promise<void> {
    if (busyId !== null) return;
    setBusyId(hunk.id);
    setNoticeKey(null);
    try {
      if ((await gate()) === null) return;
      await discardHunk.mutateAsync({
        novelId,
        sceneId,
        proposalId: proposal.id,
        hunkId: hunk.id,
      });
    } catch (error) {
      setNoticeKey(proposalErrorKey(error));
      refresh();
    } finally {
      setBusyId(null);
    }
  }

  async function handleDiscardProposal(proposal: ProposalRead): Promise<void> {
    if (busyId !== null) return;
    setBusyId(proposal.id);
    setNoticeKey(null);
    try {
      if ((await gate()) === null) return;
      await discardProposal.mutateAsync({ novelId, sceneId, proposalId: proposal.id });
    } catch (error) {
      setNoticeKey(proposalErrorKey(error));
      refresh();
    } finally {
      setBusyId(null);
    }
  }

  /** Regenerate a stale proposal: create FIRST over the stored base passage
   *  under the freshly flushed stamp — only a landed create discards the
   *  stale row. A refused create keeps the stale card standing with its
   *  honest error; the writer loses nothing by asking. (A create that
   *  lands while the discard then refuses leaves both rows visible —
   *  recoverable by hand, never silent.) */
  async function handleRegenerate(proposal: ProposalRead): Promise<void> {
    if (busyId !== null) return;
    setBusyId(proposal.id);
    setNoticeKey(null);
    try {
      const stamp = await gate();
      if (stamp === null) return;
      const created = await createProposal.mutateAsync({
        novelId,
        sceneId,
        passage: proposal.base_passage,
        instruction: proposal.instruction,
        expectedVersion: stamp,
      });
      await discardProposal.mutateAsync({ novelId, sceneId, proposalId: proposal.id });
      if (created === null) setNoticeKey("writing.workspace.proposals.noChange");
    } catch (error) {
      setNoticeKey(proposalErrorKey(error));
      refresh();
    } finally {
      setBusyId(null);
    }
  }
  return (
    <section
      data-testid="proposals-panel"
      aria-label={t("writing.workspace.proposals.title")}
      className="space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-3 shadow-card"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-primary" aria-hidden="true">
            <Icon name="editNote" size={15} />
          </span>
          <h3 className={`${SERIF} text-body font-bold text-foreground`}>
            {t("writing.workspace.proposals.title")}
          </h3>
        </div>
        {sceneLabel != null && sceneLabel !== "" && (
          <span className="rounded-full border border-border bg-surface-container-low px-2 py-0.5 font-mono text-eyebrow text-muted">
            {sceneLabel}
          </span>
        )}
      </div>

      {noticeKey !== null && (
        <p
          role="alert"
          data-testid="proposals-notice"
          className="rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1.5 text-meta text-foreground"
        >
          {t(noticeKey)}
        </p>
      )}

      {loading ? (
        <p role="status" className="px-0.5 py-2 text-center text-meta text-muted">
          {t("writing.workspace.proposals.loading")}
        </p>
      ) : failed ? (
        <div className="space-y-2 px-0.5 py-2 text-center">
          <p role="alert" className="text-meta text-muted">
            {t("writing.workspace.proposals.loadError")}
          </p>
          <button
            type="button"
            onClick={refresh}
            className={`rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("writing.workspace.proposals.retry")}
          </button>
        </div>
      ) : proposals.length === 0 ? (
        <div className="flex flex-col items-center justify-center px-2 py-6 text-center">
          <p className="max-w-[240px] text-meta leading-relaxed text-muted">
            {t("writing.workspace.proposals.emptyHint")}
          </p>
        </div>
      ) : (
        proposals.map((proposal, proposalIndex) => {
          const isStale = proposal.status === "stale";
          // 1-based, in the order the panel renders the proposals: two
          // proposals over the same passage must not share a button name.
          const proposalNumber = proposalIndex + 1;
          const pendingHunks = (proposal.hunks ?? []).filter(
            (hunk) => hunk.status === "pending",
          ).length;
          const labelKey: MessageKey = isStale
            ? "writing.workspace.proposals.staleLabel"
            : proposal.status === "partially_applied"
              ? "writing.workspace.proposals.partiallyApplied"
              : "writing.workspace.proposals.pendingLabel";
          return (
            <div key={proposal.id} data-testid="proposal-card" className="space-y-2">
              <div className="flex items-center justify-between px-0.5">
                <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
                  {t(labelKey)}
                </span>
                <span className="font-mono text-eyebrow text-muted">
                  {t("writing.workspace.proposals.hunkCount", { count: pendingHunks })}
                </span>
              </div>

              {isStale && (
                <div
                  role="alert"
                  data-testid="proposal-stale"
                  className="flex items-start gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1.5"
                >
                  <span aria-hidden="true" className="mt-0.5 shrink-0 text-warning">
                    <Icon name="warning" size={14} />
                  </span>
                  <p className="text-meta leading-relaxed text-foreground">
                    {t("writing.workspace.proposals.staleBody")}
                  </p>
                </div>
              )}

              {(proposal.hunks ?? []).map((hunk) => (
                <div
                  key={hunk.id}
                  data-testid="proposal-hunk-card"
                  data-hunk-id={hunk.id}
                  className="space-y-2 rounded-[var(--radius-control)] border border-border p-3 shadow-card"
                >
                  {isStale && <div aria-hidden="true" className="h-0.5 w-full bg-warning" />}
                  <div className={isStale ? "space-y-1.5 text-meta text-muted" : "space-y-1.5 text-meta text-foreground"}>
                    {hunk.quote !== "" && (
                      <HunkText text={hunk.quote} muted />
                    )}
                    <HunkText text={hunk.replacement} muted={isStale || hunk.status === "discarded"} />
                  </div>

                  {hunk.status === "accepted" && (
                    <span className="inline-flex rounded-full border border-border bg-surface-container-low px-2 py-0.5 text-eyebrow font-semibold text-success">
                      {t("writing.workspace.proposals.hunkAccepted")}
                    </span>
                  )}
                  {hunk.status === "discarded" && (
                    <span className="inline-flex rounded-full border border-border bg-surface-container-low px-2 py-0.5 text-eyebrow font-medium text-muted">
                      {t("writing.workspace.proposals.hunkDiscarded")}
                    </span>
                  )}

                  {hunk.status === "pending" && (
                    <div className="flex items-center justify-end gap-1.5 border-t border-border pt-2">
                      {/* Discard writes no scene text, so it stays offered
                          on a stale card; only Accept is stamp-refused
                          there and is not offered at all. */}
                      <button
                        type="button"
                        data-testid="proposal-hunk-discard"
                        aria-label={hunkActionLabel(t, "discard", hunk, proposalNumber)}
                        disabled={busyId !== null}
                        onClick={() => void handleDiscardHunk(proposal, hunk)}
                        className={`${DISCARD_BUTTON} ${FOCUS}`}
                      >
                        {t("writing.workspace.proposals.discard")}
                      </button>
                      {!isStale && (
                        <button
                          type="button"
                          data-testid="proposal-hunk-accept"
                          aria-label={hunkActionLabel(t, "accept", hunk, proposalNumber)}
                          disabled={busyId !== null}
                          onClick={() => void handleAccept(proposal, hunk)}
                          className={`${ACCEPT_BUTTON} ${FOCUS}`}
                        >
                          {t("writing.workspace.proposals.accept")}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              ))}

              <div className="flex items-center justify-end gap-1.5 px-0.5">
                <button
                  type="button"
                  data-testid="proposal-discard"
                  disabled={busyId !== null}
                  onClick={() => void handleDiscardProposal(proposal)}
                  className={`text-meta font-medium text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
                >
                  {t("writing.workspace.proposals.discardProposal")}
                </button>
                {isStale &&
                  // An accepted hunk already moved the scene past the base
                  // passage — regenerating over it could only refuse, so
                  // the door is not offered at all.
                  !(proposal.hunks ?? []).some((hunk) => hunk.status === "accepted") && (
                  <button
                    type="button"
                    data-testid="proposal-regenerate"
                    disabled={busyId !== null}
                    onClick={() => void handleRegenerate(proposal)}
                    className={`rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-foreground transition-colors hover:bg-surface-container-low disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
                  >
                    {t("writing.workspace.proposals.regenerate")}
                  </button>
                )}
              </div>
            </div>
          );
        })
      )}
    </section>
  );
}
