/**
 * The proposals seam's pure pieces (contract 2.2, Task 3): the rewrite
 * request the selection popover hands the page, the tone the popover's
 * segment carries, and the wire refusals' faces.
 *
 * Tone has no backend field — the contract's instruction is free text
 * (toneInstruction is the one mapping: neutral sends the writer's words
 * untouched, the two marked tones prefix one English sentence the model
 * reads; the prompt language stays English whatever the UI shows). The
 * stored proposal therefore records the tone inside its instruction.
 */

import { codeOf, statusOf } from "@shell/lib/api/errors";
import type { MessageKey } from "@shell/lib/i18n";

/** The popover segment's values, in the drafted order. */
export type RewriteTone = "neutral" | "laconic" | "poetic";

/** One Generate press: the captured canonical passage, the tone and the
 *  writer's optional words. The page owns the wire (flush-first, stamp). */
export interface RewriteRequest {
  passage: string;
  tone: RewriteTone;
  instruction: string | null;
}

/** The page's answer to one Generate press. created closes the popover
 *  onto the panel; no-change is the honest face for a generation that
 *  returned the passage unchanged (the server stores nothing); error
 *  keeps the popover open on its localized sentence. */
export type RewriteOutcome =
  | { kind: "created" }
  | { kind: "no-change" }
  | { kind: "error"; messageKey: MessageKey };

/** The flush-first gate every proposal mutation answers to: settle the
 *  autosave, then hand back the live document's stamp (null when the
 *  save refused — nothing may be sent). The page owns the autosave; the
 *  panel and the create door both ask through this one seam. */
export type ProposalFlushGate = () => Promise<string | null>;

/** The tone leads the instruction carries ahead of the writer's words. */
const TONE_LEADS: Record<RewriteTone, string> = {
  neutral: "",
  laconic: "Rewrite in a laconic tone.",
  poetic: "Rewrite in a poetic tone.",
};

/** The writer-instruction ceiling below the server's own 2000: the longest
 *  tone lead plus its separating space rides ahead of the words, so the
 *  composed instruction can never cross the body's bound. */
export const REWRITE_INSTRUCTION_MAX_LENGTH =
  2000 - Math.max(...Object.values(TONE_LEADS).map((lead) => lead.length + 1));

/** The tone segment as the create body's instruction: neutral is the
 *  writer's text alone; laconic and poetic carry their sentence ahead of
 *  it. An empty result stays null — the body omits the field. */
export function toneInstruction(tone: RewriteTone, instruction: string | null): string | null {
  const words = instruction?.trim() ?? "";
  const combined = [TONE_LEADS[tone], words].filter((part) => part !== "").join(" ");
  return combined === "" ? null : combined;
}

/** The proposals faces' refusal sentences, by the wire's stable code (the
 *  ghost faces' own discipline): a moved stamp names the conflict, a stale
 *  proposal answers with the panel's stale sentence, an unconfigured or
 *  dead provider names its cause, and the create door's plain 409 — the
 *  passage resolving nowhere or twice, which carries no code — is the
 *  selection sentence. Anything else is the generic honest refusal. */
export function proposalErrorKey(error: unknown): MessageKey {
  const code = codeOf(error);
  if (code === "scene_conflict") return "writing.workspace.proposals.errorSceneConflict";
  if (code === "proposal-stale") return "writing.workspace.proposals.staleBody";
  if (code === "hunk_already_decided") return "writing.workspace.proposals.errorAlreadyDecided";
  if (code === "ai-disabled") return "errors.aiDisabled";
  if (code === "key-unavailable") return "errors.keyUnavailable";
  if (code === "llm-not-configured") {
    return "writing.workspace.proposals.errorNotConfigured";
  }
  if (code === "provider-error" || code === "provider-unavailable" || code === "provider-auth") {
    return "writing.workspace.proposals.errorProvider";
  }
  if (statusOf(error) === 409) return "writing.workspace.proposals.errorSelection";
  return "writing.workspace.proposals.errorGeneric";
}
