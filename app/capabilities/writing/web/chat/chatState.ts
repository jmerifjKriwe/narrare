/**
 * The free chat's pure state (stage 1, spec §8.8): which face a wire code
 * draws, where a stopped or failed question waits for its writer, and which
 * conversation the dock tab resumes on entry. The controller
 * (useFreeChat) owns the conversation's life; this module owns only the
 * mapping, so the face's ten drawn faces are pinned without a stream.
 */
import type { AssistantSessionSummary, AssistantTurnRead } from "@shell/lib/api/client";
import { aiSetupPath } from "@shell/lib/api/errors";
import type { MessageKey } from "@shell/lib/i18n";

/** One passage of the sources prelude, as the wire carries it. */
export interface ChatSource {
  chunk_id: string;
  document_title: string;
  text: string;
}

/** The running answer's overlay: sources above the text while it streams.
 *  `question` stands only for a normal send — a regenerate answers the
 *  already-stored question, which the transcript shows once. */
export interface ChatStreamState {
  sessionId: string;
  phase: "thinking" | "streaming";
  sources: ChatSource[] | null;
  text: string;
  question: string | null;
  regenerate: boolean;
}

/** A stopped answer's client-side partial: visible, never stored. */
export interface ChatStoppedState {
  sessionId: string;
  text: string;
  question: string;
  regenerate: boolean;
}

/** A failed turn's face beside the question its retry re-sends, keeping any
 *  partial answer received before the failure visible for review (never stored). */
export interface ChatFailureState {
  sessionId: string;
  code: string;
  question: string;
  regenerate: boolean;
  partial: string;
}

/** The surface the dock face consumes (the host owns it above the route). */
export interface ChatController {
  view: "chat" | "list";
  sessionId: string | null;
  novelId: string;
  turns: readonly AssistantTurnRead[];
  stream: ChatStreamState | null;
  stopped: ChatStoppedState | null;
  failure: ChatFailureState | null;
  /** The just-finished answer's own sources, kept client-side until the
   *  next stream or session switch: the stored transcript carries no
   *  sources, so the finished block stands from this memory. */
  finishedAnswer: { text: string; sources: ChatSource[] } | null;
  composer: string;
  /** Entry resume has not settled (sessions query neither success nor
   *  error, or the pointer read pending) while no session is shown and
   *  resume is not suppressed: composer and send stand down, so typing
   *  cannot land in the new slot and strand when adoption switches. */
  entryPending: boolean;
  /** A stream is active for a different session than the shown slot:
   *  send/regenerate/retry stand down visibly (typing stays, per slot). */
  busyElsewhere: boolean;
  /** A first send's create is in flight: send/composer stand down until
   *  it settles (the creation race's guard). */
  creating: boolean;
  setComposer: (value: string) => void;
  send: () => void;
  stop: () => void;
  regenerate: () => void;
  retry: () => void;
  openConversation: (id: string) => void;
  endConversation: (id: string) => void;
  newConversation: () => void;
  showList: () => void;
  showChat: () => void;
  sessions: readonly AssistantSessionSummary[];
  sessionsPending: boolean;
  sessionsFailed: boolean;
  retrySessions: () => void;
  ended: boolean;
  /** A sink proposal stands somewhere in the prose (stage 2, spec 8.1):
   *  the whole actions row stands down while one does — one proposal
   *  ever, so no second door and no regenerate can strand it. */
  sinkStanding: boolean;
  /** The two drawn doors' faces (spec 8.7's predicate, read live): insert
   *  needs a live editable editor outside both locks; replace needs a
   *  non-empty selection besides. */
  sinkCanInsert: boolean;
  sinkCanReplace: boolean;
  /** The sink doors (spec 8.2.4): the stored turn's text rides the click;
   *  ChatHost binds them to the page-owned sink controller. */
  sinkInsertAtCursor: (text: string) => void;
  sinkReplaceSelection: (text: string) => void;
}

/** What one failure code draws (spec §8.8): its sentence, whether the
 *  retry stands, and the one settings door it carries when it has one. */
export interface ChatFailureFace {
  code: string;
  messageKey: MessageKey;
  retry: boolean;
  doorLabelKey: MessageKey | null;
  doorHref: string | null;
}

/**
 * Every drawn code maps to its face. `prompt-refused` carries retry AND
 * its door — the drawn pair, deliberately unlike the interview's no-retry
 * rule. `llm-not-configured` carries both actions. The codes the sheet
 * does not draw (`key-unavailable`, the reader's `interrupted`/`network`,
 * and anything unknown) wear the generic failed face with retry.
 */
export function chatFailureFace(code: string): ChatFailureFace {
  switch (code) {
    case "provider-error":
      return { code, messageKey: "writing.chat.failedProviderError", retry: true, doorLabelKey: null, doorHref: null };
    case "provider-unavailable":
      return { code, messageKey: "writing.chat.failedProviderUnavailable", retry: true, doorLabelKey: "writing.chat.aiRulesDoor", doorHref: "/settings/ai-regeln" };
    case "prompt-refused":
      return { code, messageKey: "writing.chat.failedPromptRefused", retry: true, doorLabelKey: "writing.chat.promptsDoor", doorHref: "/settings/prompts" };
    case "llm-not-configured":
      return { code, messageKey: "writing.chat.failedLlmNotConfigured", retry: true, doorLabelKey: "writing.chat.aiRulesDoor", doorHref: aiSetupPath("llm-not-configured") };
    case "embedding-not-configured":
      return { code, messageKey: "writing.chat.failedEmbeddingNotConfigured", retry: false, doorLabelKey: "writing.chat.settingsDoor", doorHref: aiSetupPath("embedding-not-configured") };
    case "ai-disabled":
      // Tile 7c drawn door-only (no retry — tile 7a proves retry is drawn
      // where wanted): the restored composer question re-sends instead.
      return { code, messageKey: "writing.chat.failedAiDisabled", retry: false, doorLabelKey: "writing.chat.settingsDoor", doorHref: aiSetupPath("ai-disabled") };
    case "embedding-mismatch":
      return { code, messageKey: "writing.chat.failedEmbeddingMismatch", retry: true, doorLabelKey: null, doorHref: null };
    default:
      return { code, messageKey: "writing.chat.failedGeneric", retry: true, doorLabelKey: null, doorHref: null };
  }
}

/** The draft's sessionStorage key: the stopped or failed question waits
 *  here so a reload finds it in the composer again (spec §8.3). */
export function draftKey(sessionId: string): string {
  return "narrare.chatDraft." + sessionId;
}

export function saveChatDraft(sessionId: string, text: string): void {
  try { sessionStorage.setItem(draftKey(sessionId), text); } catch { /* in-memory composer still holds it */ }
}

export function loadChatDraft(sessionId: string): string | null {
  try { return sessionStorage.getItem(draftKey(sessionId)); } catch { return null; }
}

export function clearChatDraft(sessionId: string): void {
  try { sessionStorage.removeItem(draftKey(sessionId)); } catch { /* nothing to clear */ }
}

/** The entry resume (spec §8.8 tile 1): the filtered list's first open
 *  row — open first, newest first, the wire's own order. */
export function newestOpenSessionId(
  sessions: readonly Pick<AssistantSessionSummary, "id" | "closed_at">[],
): string | null {
  return sessions.find((s) => s.closed_at === null)?.id ?? null;
}

/** The last-session pointer: a stopped or refused first send leaves a
 *  turn-less session the list never shows (the lazy guarantee), so the
 *  draft's key alone cannot find it after a reload. The pointer names
 *  the session beside its draft; on entry a draft-carrying pointer wins
 *  over the list's newest open row (see resolveEntrySession), otherwise
 *  the newest open row wins. */
export function sessionPointerKey(novelId: string): string {
  return "narrare.chatSession." + novelId;
}

export function saveChatSessionPointer(novelId: string, sessionId: string): void {
  try { sessionStorage.setItem(sessionPointerKey(novelId), sessionId); } catch { /* in-memory state still holds it */ }
}

export function loadChatSessionPointer(novelId: string): string | null {
  try { return sessionStorage.getItem(sessionPointerKey(novelId)); } catch { return null; }
}

export function clearChatSessionPointer(novelId: string): void {
  try { sessionStorage.removeItem(sessionPointerKey(novelId)); } catch { /* nothing to clear */ }
}

/** The entry choice (spec §8.8 tile 1 + §8.3): a draft-carrying pointer
 *  wins over the listed open row — it alone rescues a stopped first
 *  send's question — unless its session reads closed. Otherwise the
 *  newest open row wins, and a plain open pointer fills in only when
 *  no conversation is open. A closed (or absent) pointer adopts
 *  nothing, so ending the sole conversation lands on the empty face. */
export function resolveEntrySession(input: {
  sessions: readonly Pick<AssistantSessionSummary, "id" | "closed_at">[];
  pointerId: string | null;
  pointerClosed: boolean;
  pointerHasDraft: boolean;
}): string | null {
  const pointed = input.pointerId !== null && !input.pointerClosed ? input.pointerId : null;
  if (pointed !== null && input.pointerHasDraft) return pointed;
  return newestOpenSessionId(input.sessions) ?? pointed;
}
