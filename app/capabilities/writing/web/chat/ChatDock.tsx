/**
 * The free chat's dock face (stage 1): the header, the transcript with its
 * sources and failure faces, the ended read-only face, the conversations
 * list, and the composer. The route face only consumes the host above it
 * (ChatHost, mounted by WorkspacePage above the dock), so hiding the face
 * or switching tabs never unmounts the streaming state.
 *
 * The answer bubble's actions row is the stage-2 seam (ChatAnswerActions):
 * stage 1 renders "Neu generieren" alone; stage 2 adds the sink doors
 * there without re-shaping the transcript.
 */
import { useNavigate } from "@tanstack/react-router";
import { createContext, useCallback, useContext, useEffect, useRef, type ReactNode } from "react";

import type { AssistantTurnRead } from "@shell/lib/api/client";
import { formatDate } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

import type { SinkController } from "../workspace";
import { chatFailureFace, type ChatController, type ChatSource } from "./chatState";
import { CHAT_TEXT_MAX, useFreeChat } from "./useFreeChat";

const ChatContext = createContext<ChatController | null>(null);

/** The workspace-level host: owns the streaming state above the route.
 *  The page-owned sink controller rides this one context (stage 2, spec
 *  8.2.4 — props cannot cross the lazy dock route), merged over
 *  useFreeChat's controller; absent, the sink fields stay inert. */
export function ChatHost({ novelId, sink, children }: { novelId: string; sink?: SinkController; children: ReactNode }) {
  const base = useFreeChat(novelId);
  const controller: ChatController = {
    ...base,
    sinkStanding: sink !== undefined && sink.proposal !== null,
    sinkCanInsert: sink?.canInsert ?? false,
    sinkCanReplace: sink?.canReplace ?? false,
    sinkInsertAtCursor: (text: string) => sink?.propose("insert", text),
    sinkReplaceSelection: (text: string) => sink?.propose("replace", text),
  };
  return <ChatContext.Provider value={controller}>{children}</ChatContext.Provider>;
}

function useChatHost(): ChatController {
  const controller = useContext(ChatContext);
  if (controller === null) throw new Error("ChatDock renders outside its ChatHost");
  return controller;
}

function timeOf(createdAt: string): string {
  const date = new Date(createdAt);
  if (Number.isNaN(date.getTime())) return "";
  return formatDate(date, { hour: "2-digit", minute: "2-digit" });
}

/** The sources block: collapsible, counted from the frame's own length,
 *  excerpts scrolling inside the 35%-of-panel cap (spec §8.8 tile 10). */
export function ChatSources({ sources }: { sources: readonly ChatSource[] }) {
  const t = useTranslation();
  return (
    <details data-testid="chat-sources" open className="rounded-[var(--radius-sm)] border border-rule bg-card px-2.5 py-2">
      <summary className={`cursor-pointer text-eyebrow font-semibold text-primary ${FOCUS}`}>
        {t("writing.chat.sources", { count: sources.length })}
      </summary>
      {sources.length > 0 && (
        <div
          className="mt-1.5 flex max-h-[35vh] flex-col gap-1.5 overflow-y-auto"
          // biome-ignore lint/a11y/noNoninteractiveTabindex: the tab stop is the keyboard's way into scrolling this region (axe scrollable-region-focusable); no interactive role fits a scroll area.
          tabIndex={0}
        >
          {sources.map((source) => (
            <div key={source.chunk_id} data-testid="chat-source-row" className="min-w-0">
              <span className="block truncate text-eyebrow font-semibold text-foreground">{source.document_title}</span>
              <span className="block text-eyebrow leading-snug text-muted">{source.text}</span>
            </div>
          ))}
        </div>
      )}
    </details>
  );
}

/** The finished answer's actions — the stage-2 seam (spec 8.1): the two
 *  drawn sink doors beside »Neu generieren«, in drawn order and dress
 *  (insert primary-filled, replace secondary-outlined, regenerate plain).
 *  Callers never reach a door while a proposal stands: the showActions
 *  gate in ChatDockView hides the whole row then. */
export function ChatAnswerActions({
  onRegenerate,
  onInsertAtCursor,
  onReplaceSelection,
  canInsert,
  canReplace,
}: {
  onRegenerate: () => void;
  onInsertAtCursor: () => void;
  onReplaceSelection: () => void;
  canInsert: boolean;
  canReplace: boolean;
}) {
  const t = useTranslation();
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        data-testid="chat-insert-at-cursor"
        disabled={!canInsert}
        onClick={onInsertAtCursor}
        className={`rounded-[var(--radius-sm)] bg-primary px-2 py-1 text-eyebrow font-semibold text-primary-foreground transition-colors hover:opacity-95 disabled:cursor-not-allowed disabled:bg-surface-container disabled:text-muted ${FOCUS}`}
      >
        {t("writing.chat.insertAtCursor")}
      </button>
      <button
        type="button"
        data-testid="chat-replace-selection"
        disabled={!canReplace}
        onClick={onReplaceSelection}
        className={`rounded-[var(--radius-sm)] border border-rule bg-card px-2 py-1 text-eyebrow font-semibold text-primary transition-colors hover:bg-surface-container-low disabled:cursor-not-allowed disabled:text-muted ${FOCUS}`}
      >
        {t("writing.chat.replaceSelection")}
      </button>
      <button
        type="button"
        data-testid="chat-regenerate"
        onClick={onRegenerate}
        className={`rounded-[var(--radius-sm)] border border-rule bg-card px-2 py-1 text-eyebrow font-semibold text-primary transition-colors hover:bg-surface-container-low ${FOCUS}`}
      >
        {t("writing.chat.regenerate")}
      </button>
    </div>
  );
}

function UserBubble({ text, createdAt }: { text: string; createdAt?: string }) {
  const t = useTranslation();
  return (
    <div data-testid="chat-user-bubble" className="flex flex-col items-end gap-1">
      <div className="flex items-center gap-1.5">
        <span className="text-eyebrow font-semibold text-foreground">{t("writing.chat.you")}</span>
        {createdAt !== undefined && <span className="text-eyebrow text-muted">· {timeOf(createdAt)}</span>}
      </div>
      <div className="max-w-[92%] whitespace-pre-wrap rounded-[var(--radius-sm)] border border-primary/20 bg-secondary-container/30 p-2 text-body leading-relaxed text-foreground">
        {text}
      </div>
    </div>
  );
}

function AssistantBubble({
  children,
}: {
  children: ReactNode;
}) {
  const t = useTranslation();
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-1.5">
        <span className="text-eyebrow font-semibold text-primary">{t("writing.chat.assistant")}</span>
      </div>
      {children}
    </div>
  );
}

function StoredTurn({
  turn,
  isLastAssistant,
  showSources,
  finishedSources,
  onRegenerate,
  onInsertAtCursor,
  onReplaceSelection,
  canInsert,
  canReplace,
}: {
  turn: AssistantTurnRead;
  isLastAssistant: boolean;
  showSources: boolean;
  finishedSources: readonly ChatSource[] | null;
  onRegenerate: () => void;
  onInsertAtCursor: (text: string) => void;
  onReplaceSelection: (text: string) => void;
  canInsert: boolean;
  canReplace: boolean;
}) {
  const t = useTranslation();
  if (turn.role === "user") return <UserBubble text={turn.text} createdAt={turn.created_at} />;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-1.5">
        <span className="text-eyebrow font-semibold text-primary">{t("writing.chat.assistant")}</span>
        <span className="text-eyebrow text-muted">· {timeOf(turn.created_at)}</span>
      </div>
      <div>
        <div role="status" className="whitespace-pre-wrap rounded-[var(--radius-sm)] border border-rule bg-surface-container-low p-2 text-body leading-relaxed text-foreground">
          {turn.text}
        </div>
        {showSources && finishedSources !== null && (
          <div className="mt-1.5">
            <ChatSources sources={finishedSources} />
          </div>
        )}
        {isLastAssistant && (
          <ChatAnswerActions
            onRegenerate={onRegenerate}
            onInsertAtCursor={() => onInsertAtCursor(turn.text)}
            onReplaceSelection={() => onReplaceSelection(turn.text)}
            canInsert={canInsert}
            canReplace={canReplace}
          />
        )}
      </div>
    </div>
  );
}

function FailureFace({ controller }: { controller: ChatController }) {
  const t = useTranslation();
  const failure = controller.failure;
  if (failure === null) return null;
  const face = chatFailureFace(failure.code);
  return (
    <div
      data-testid="chat-failure"
      role="alert"
      className="flex flex-col gap-2 rounded-[var(--radius-sm)] border border-warning/40 bg-surface-container p-2.5"
    >
      <div className="flex items-start gap-2">
        <span className="mt-0.5 shrink-0 text-warning">
          <Icon name="warning" size={18} />
        </span>
        <p className="min-w-0 text-eyebrow leading-snug text-foreground">{t(face.messageKey)}</p>
      </div>
      <div className="flex flex-wrap justify-end gap-1.5">
        {face.doorHref !== null && face.doorLabelKey !== null && (
          <a
            href={face.doorHref}
            data-testid="chat-failure-door"
            className={`inline-flex min-h-6 items-center rounded-[var(--radius-sm)] border border-rule bg-card px-2 py-1 text-eyebrow text-primary transition-colors hover:bg-surface-container-low ${FOCUS}`}
          >
            {t(face.doorLabelKey)}
          </a>
        )}
        {face.retry && (
          <button
            type="button"
            data-testid="chat-retry"
            disabled={controller.busyElsewhere}
            onClick={controller.retry}
            className={`inline-flex min-h-6 items-center rounded-[var(--radius-sm)] border border-rule bg-card px-2 py-1 text-eyebrow font-semibold text-primary transition-colors hover:bg-surface-container-low ${FOCUS}`}
          >
            {t("writing.chat.retry")}
          </button>
        )}
      </div>
    </div>
  );
}

export function ChatDockView({ controller, onHide }: { controller: ChatController; onHide: () => void }) {
  const t = useTranslation();
  const logRef = useRef<HTMLDivElement | null>(null);
  const streamText = controller.stream?.text ?? "";
  // The transcript follows the growing answer to its foot; the composer
  // stays pinned below it (spec §8.8 tile 10). The deps are the scroll's
  // triggers, not values the effect reads.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the listed turns/stream values trigger the scroll; the effect itself reads only the log ref.
  useEffect(() => {
    const el = logRef.current;
    if (el !== null) el.scrollTop = el.scrollHeight;
  }, [controller.turns.length, streamText, controller.stopped, controller.failure]);
  const stream = controller.stream;
  const streaming = stream !== null;
  const lastAssistantSeq = (() => {
    let seq: number | null = null;
    for (const turn of controller.turns) if (turn.role === "assistant") seq = turn.seq;
    return seq;
  })();
  const showActions = !controller.ended && !streaming && !controller.busyElsewhere && !controller.sinkStanding;
  const showFinishedSources =
    controller.finishedAnswer !== null &&
    lastAssistantSeq !== null &&
    controller.turns.some((turn) => turn.seq === lastAssistantSeq && turn.text === controller.finishedAnswer?.text);

  return (
    <div data-testid="chat-dock" className="flex h-full min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between border-b border-rule px-3">
        <h2 className="text-label font-semibold text-foreground">{t("writing.narratrixDockTitle")}</h2>
        <div className="flex items-center gap-1">
          <button
            type="button"
            data-testid="chat-history"
            aria-label={t("writing.chat.history")}
            aria-pressed={controller.view === "list"}
            onClick={controller.view === "list" ? controller.showChat : controller.showList}
            className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
          >
            <Icon name="historyEdu" size={15} />
          </button>
          <button
            type="button"
            data-testid="chat-hide"
            aria-label={t("writing.chat.hide")}
            onClick={onHide}
            className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
          >
            <Icon name="close" size={15} />
          </button>
        </div>
      </div>

      {controller.view === "list" ? (
        <ChatListView controller={controller} />
      ) : (
        <>
          <div
            ref={logRef}
            data-testid="chat-transcript"
            role="log"
            aria-label={t("writing.chat.transcriptAria")}
            // biome-ignore lint/a11y/noNoninteractiveTabindex: the tab stop is the keyboard's way into scrolling this region (axe scrollable-region-focusable); no interactive role fits a scroll area.
            tabIndex={0}
            className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-3 py-3"
          >
            {controller.turns.length === 0 && stream === null && controller.stopped === null && controller.failure === null && (
              <p className="px-1 text-meta text-muted">{t("writing.chat.empty")}</p>
            )}
            {controller.turns.map((turn) => (
              <StoredTurn
                key={turn.seq}
                turn={turn}
                isLastAssistant={showActions && turn.seq === lastAssistantSeq}
                showSources={showFinishedSources && turn.seq === lastAssistantSeq}
                finishedSources={controller.finishedAnswer?.sources ?? null}
                onRegenerate={controller.regenerate}
                onInsertAtCursor={controller.sinkInsertAtCursor}
                onReplaceSelection={controller.sinkReplaceSelection}
                canInsert={controller.sinkCanInsert}
                canReplace={controller.sinkCanReplace}
              />
            ))}

            {stream !== null && stream.question !== null && <UserBubble text={stream.question} />}

            {stream !== null && stream.phase === "thinking" && (
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-1.5 text-primary">
                  <span className="text-eyebrow font-semibold">{t("writing.chat.assistant")}</span>
                  <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary/40" />
                </div>
                <div role="status" className="inline-flex items-center gap-2 rounded-[var(--radius-sm)] border border-rule bg-surface-container-low px-2.5 py-1.5 text-meta text-muted">
                  <span aria-hidden="true" className="h-3 w-3 animate-spin rounded-full border-2 border-primary/30 border-t-primary" />
                  <span>{t("writing.chat.thinking")}</span>
                </div>
              </div>
            )}

            {stream !== null && stream.sources !== null && <ChatSources sources={stream.sources} />}

            {stream !== null && stream.phase === "streaming" && (
              <AssistantBubble>
                <div role="status" className="whitespace-pre-wrap rounded-[var(--radius-sm)] border border-rule bg-surface-container-low p-2 text-body leading-relaxed text-foreground">
                  {stream.text}
                </div>
              </AssistantBubble>
            )}

            {controller.stopped !== null && (
              <AssistantBubble>
                <div role="status" className="whitespace-pre-wrap rounded-[var(--radius-sm)] border border-rule bg-surface-container-low p-2 text-body leading-relaxed text-foreground">
                  {controller.stopped.text}
                  <span data-testid="chat-stopped-mark" className="mt-1 block text-eyebrow font-semibold text-danger">
                    {t("writing.chat.stoppedMark")}
                  </span>
                </div>
              </AssistantBubble>
            )}

            {controller.failure !== null && controller.failure.partial !== "" && (
              <AssistantBubble>
                <div role="status" data-testid="chat-partial" className="whitespace-pre-wrap rounded-[var(--radius-sm)] border border-rule bg-surface-container-low p-2 text-body leading-relaxed text-foreground">
                  {controller.failure.partial}
                  <span data-testid="chat-partial-mark" className="mt-1 block text-eyebrow font-semibold text-warning">
                    {t("writing.chat.partialMark")}
                  </span>
                </div>
              </AssistantBubble>
            )}

            <FailureFace controller={controller} />
          </div>

          <div data-testid="chat-composer" className="shrink-0 border-t border-rule px-3 py-2">
            {controller.ended && <p role="status" className="mb-1.5 text-meta text-muted">{t("writing.chat.ended")}</p>}
            <div className="flex items-end gap-1.5 rounded-[var(--radius-control)] border border-rule bg-card px-2 py-1 shadow-card">
              <label className="sr-only" htmlFor="chat-composer-field">{t("writing.chat.placeholder")}</label>
              <textarea
                id="chat-composer-field"
                aria-label={t("writing.chat.placeholder")}
                placeholder={t("writing.chat.placeholder")}
                rows={2}
                maxLength={CHAT_TEXT_MAX}
                disabled={streaming || controller.ended || controller.creating || controller.entryPending}
                value={controller.composer}
                onChange={(event) => controller.setComposer(event.target.value)}
                onKeyDown={(event) => {
                  if (event.nativeEvent.isComposing) return;
                  if (event.key !== "Enter" || event.shiftKey || event.repeat) return;
                  event.preventDefault();
                  if (!streaming && !controller.ended && !controller.creating && !controller.entryPending && !controller.busyElsewhere && controller.composer.trim() !== "") controller.send();
                }}
                className="min-h-8 flex-1 resize-none bg-transparent px-1 py-1 text-body text-foreground placeholder:text-muted focus:outline-none disabled:cursor-not-allowed disabled:text-muted"
              />
              {streaming ? (
                <button
                  type="button"
                  data-testid="chat-stop"
                  onClick={controller.stop}
                  className={`flex h-7 shrink-0 items-center gap-1 rounded-[var(--radius-control)] border border-danger bg-card px-2 text-label font-semibold text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
                >
                  <Icon name="stopCircle" size={15} />
                  {t("writing.chat.stop")}
                </button>
              ) : (
                <button
                  type="button"
                  data-testid="chat-send"
                  disabled={controller.ended || controller.creating || controller.entryPending || controller.busyElsewhere || controller.composer.trim() === ""}
                  onClick={controller.send}
                  className={`flex h-7 shrink-0 items-center gap-1 rounded-[var(--radius-control)] bg-primary px-2 text-label font-semibold text-primary-foreground transition-colors hover:opacity-95 disabled:cursor-not-allowed disabled:bg-surface-container disabled:text-muted ${FOCUS}`}
                >
                  <Icon name="arrowRight" size={15} />
                  {t("writing.chat.send")}
                </button>
              )}
            </div>
            <p className="mt-1 text-eyebrow text-muted">{t("writing.chat.hint")}</p>
          </div>
        </>
      )}
    </div>
  );
}

function ChatListView({ controller }: { controller: ChatController }) {
  const t = useTranslation();
  return (
    <div data-testid="chat-list" className="flex min-h-0 flex-1 flex-col overflow-y-auto px-3 py-3">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-label font-semibold text-foreground">{t("writing.chat.listTitle")}</h3>
        <button
          type="button"
          aria-label={t("writing.chat.backToChat")}
          onClick={controller.showChat}
          className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
        >
          <Icon name="cross" size={15} />
        </button>
      </div>
      <button
        type="button"
        data-testid="chat-new-conversation"
        onClick={controller.newConversation}
        className={`mb-4 flex h-8 w-full items-center justify-center gap-1.5 rounded-[var(--radius-control)] bg-primary text-label font-semibold text-primary-foreground shadow-card transition-colors hover:opacity-95 ${FOCUS}`}
      >
        <Icon name="plus" size={15} />
        {t("writing.chat.newConversation")}
      </button>

      {controller.sessionsPending ? (
        <p role="status" data-testid="chat-list-loading" className="px-1 text-meta text-muted">
          {t("writing.chat.listLoading")}
        </p>
      ) : controller.sessionsFailed ? (
        <div data-testid="chat-list-failed" className="rounded-[var(--radius-sm)] border border-danger/40 bg-panel p-3 text-center">
          <p role="alert" className="text-meta text-danger">{t("writing.chat.listFailed")}</p>
          <button
            type="button"
            onClick={controller.retrySessions}
            className={`mt-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
          >
            {t("writing.chat.retry")}
          </button>
        </div>
      ) : (
        <div className="flex flex-col gap-1.5">
          {controller.sessions.map((session) => {
            const open = session.closed_at === null;
            return (
              <div
                key={session.id}
                data-testid={`chat-row-${session.id}`}
                className="flex items-center justify-between gap-2 rounded-[var(--radius-sm)] border border-rule bg-card p-2.5 transition-colors hover:border-primary/40"
              >
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-label font-semibold text-foreground">{session.name ?? ""}</span>
                  <span className={`text-eyebrow ${(open ? "text-warning" : "text-muted")}`}>
                    {open ? t("writing.chat.openState") : t("writing.chat.closedState")}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    data-testid="chat-session-open"
                    onClick={() => controller.openConversation(session.id)}
                    className={`text-eyebrow font-semibold text-primary hover:underline ${FOCUS}`}
                  >
                    {open ? t("writing.chat.resume") : t("writing.chat.view")}
                  </button>
                  {open && (
                    <button
                      type="button"
                      data-testid="chat-session-end"
                      onClick={() => controller.endConversation(session.id)}
                      className={`text-eyebrow font-medium text-danger hover:underline ${FOCUS}`}
                    >
                      {t("writing.chat.endConversation")}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** The dock route's face: consumes the host; hiding navigates back to the
 *  workspace base and never ends a stream or a conversation. */
export function ChatDock() {
  const controller = useChatHost();
  const navigate = useNavigate();
  const onHide = useCallback(() => {
    void navigate({ to: "/novels/$novelId", params: { novelId: controller.novelId } });
  }, [controller.novelId, navigate]);
  return <ChatDockView controller={controller} onHide={onHide} />;
}

export default ChatDock;
