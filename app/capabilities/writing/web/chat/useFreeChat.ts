/**
 * The free chat's controller (stage 1): the session, the stream, the
 * drafts. The host (ChatDock.tsx's ChatHost) owns this hook above the
 * dock route, so hiding the face or switching tabs never unmounts the
 * stream — the reader keeps consuming while hidden, and on done the turn
 * is already stored (Task 1), so returning shows the landed pair.
 *
 * Lazy creation: a conversation is created on the first send
 * (create-then-turn); "Neues Gespräch" only clears to the empty face.
 * Stop aborts, keeps the partial with its mark, and restores the question
 * to the composer and into sessionStorage; a successful send clears it.
 * Ending a streaming conversation aborts first, then closes.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { wireCode } from "@shell/lib/api/errors";
import { readAnswer } from "@shell/lib/api/sse";
import {
  queryClient,
  useAssistantSessionQuery,
  useAssistantSessionsQuery,
  useCloseAssistantSession,
  useOpenAssistantSession,
} from "@shell/lib/query";

import {
  clearChatDraft,
  clearChatSessionPointer,
  loadChatDraft,
  loadChatSessionPointer,
  resolveEntrySession,
  saveChatDraft,
  saveChatSessionPointer,
  type ChatController,
  type ChatFailureState,
  type ChatSource,
  type ChatStoppedState,
  type ChatStreamState,
} from "./chatState";

/** The composer's bound: the turn lane's own (FreeTurnCreate, 4000). */
export const CHAT_TEXT_MAX = 4000;

const NEW_SLOT = "__new__";

interface Slot {
  composer: string;
  stopped: ChatStoppedState | null;
  failure: ChatFailureState | null;
  finishedAnswer: { text: string; sources: ChatSource[] } | null;
}

const EMPTY_SLOT: Slot = { composer: "", stopped: null, failure: null, finishedAnswer: null };

interface ActiveStream {
  token: number;
  sessionId: string;
  question: string;
  regenerate: boolean;
}

function sourcesOf(data: string): ChatSource[] | null {
  try {
    const payload = JSON.parse(data) as { sources?: unknown };
    if (!Array.isArray(payload.sources)) return null;
    const sources: ChatSource[] = [];
    for (const row of payload.sources as Record<string, unknown>[]) {
      if (typeof row.chunk_id === "string" && typeof row.document_title === "string" && typeof row.text === "string") {
        sources.push({ chunk_id: row.chunk_id, document_title: row.document_title, text: row.text });
      }
    }
    return sources;
  } catch {
    return null;
  }
}

function deltaOf(data: string): string | null {
  try {
    const payload = JSON.parse(data) as { delta?: unknown };
    return typeof payload.delta === "string" ? payload.delta : null;
  } catch {
    return null;
  }
}

export function useFreeChat(novelId: string): ChatController {
  const sessions = useAssistantSessionsQuery(novelId, "chat.free");
  const open = useOpenAssistantSession();
  const close = useCloseAssistantSession();

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [suppressResume, setSuppressResume] = useState(false);
  const [view, setView] = useState<"chat" | "list">("chat");
  const [slots, setSlots] = useState<Record<string, Slot>>({});
  const [stream, setStream] = useState<ChatStreamState | null>(null);
  const [creating, setCreating] = useState(false);

  const session = useAssistantSessionQuery(sessionId);
  // The pointer's own read: entry adopts it only once its session
  // verifiably reads open (a closed pointer adopts nothing).
  const pointerId = loadChatSessionPointer(novelId);
  const pointerSession = useAssistantSessionQuery(pointerId);
  const pointerVerifiedOpen = pointerSession.data?.closed_at === null;
  const pointerPending =
    pointerId !== null && pointerSession.data === undefined && !pointerSession.isError;
  // Entry has not settled: the sessions query is neither success nor
  // error, or the pointer read is still pending, while no session is
  // shown and resume is not suppressed. It settles on error too (either
  // query), so the empty/failed faces stay reachable.
  const entryPending =
    sessionId === null &&
    !suppressResume &&
    ((!sessions.isSuccess && !sessions.isError) || pointerPending);

  const abortRef = useRef<AbortController | null>(null);
  const activeRef = useRef<ActiveStream | null>(null);
  const activeTextRef = useRef("");
  const activeSourcesRef = useRef<ChatSource[] | null>(null);
  const tokenRef = useRef(0);
  // The first-send creation guard (armed synchronously, before any
  // await) and its supersede token: a switch or a fresh conversation
  // during the create invalidates the token, so the late resolution
  // never hijacks the face into streaming.
  const creatingRef = useRef(false);
  const sendTokenRef = useRef(0);

  const slotKey = sessionId ?? NEW_SLOT;
  const slot = slots[slotKey] ?? EMPTY_SLOT;

  const updateSlot = useCallback((key: string, update: (slot: Slot) => Slot) => {
    setSlots((all) => ({ ...all, [key]: update(all[key] ?? EMPTY_SLOT) }));
  }, []);

  const composerFor = useCallback(
    (key: string, all: Record<string, Slot>): string => {
      const existing = all[key];
      if (existing && existing.composer !== "") return existing.composer;
      if (key !== NEW_SLOT) {
        const draft = loadChatDraft(key);
        if (draft !== null && draft !== "") return draft;
      }
      return existing?.composer ?? "";
    },
    [],
  );

  // Entry resume: the newest open conversation once the list answers —
  // or the pointer when it verifiably reads open, winning outright when
  // it carries a stopped question's draft (resolveEntrySession). The
  // writer's explicit fresh face suppresses the resume.
  const sessionRows = sessions.data ?? [];
  useEffect(() => {
    if (sessionId !== null || suppressResume || !sessions.isSuccess) return;
    if (pointerPending) return; // the pointer's read decides first
    const id = resolveEntrySession({
      sessions: sessionRows,
      pointerId: pointerVerifiedOpen ? pointerId : null,
      pointerClosed: false,
      pointerHasDraft: pointerId !== null && loadChatDraft(pointerId) !== null,
    });
    if (id !== null) {
      saveChatSessionPointer(novelId, id);
      setSessionId(id);
      setSlots((all) => {
        if (all[id]) return all;
        const draft = loadChatDraft(id);
        return { ...all, [id]: { ...EMPTY_SLOT, composer: draft ?? "" } };
      });
    }
  }, [novelId, pointerId, pointerPending, pointerVerifiedOpen, sessionRows, sessions.isSuccess, sessionId, suppressResume]);

  // No unmount abort: the router remounts this subtree's effects when a
  // dock tab switches, and the stream must survive exactly that (spec
  // §8.3 background running). A real document unload kills the fetch
  // with the page, and the server writes nothing for it.

  const fail = useCallback(
    (key: string, code: string, question: string, regenerate: boolean, partial = "") => {
      updateSlot(key, (s) => ({
        ...s,
        failure: { sessionId: key, code, question, regenerate, partial },
        stopped: null,
        composer: regenerate ? s.composer : question,
      }));
      if (!regenerate && key !== NEW_SLOT) saveChatDraft(key, question);
    },
    [updateSlot],
  );

  const runStream = useCallback(
    (key: string, question: string, regenerate: boolean) => {
      const token = ++tokenRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      activeRef.current = { token, sessionId: key, question, regenerate };
      activeTextRef.current = "";
      activeSourcesRef.current = null;
      updateSlot(key, (s) => ({ ...s, failure: null, stopped: null, finishedAnswer: null }));
      // A reload mid-stream loses the answer but not the question: it
      // waits as this session's draft from the first send on.
      if (!regenerate) saveChatDraft(key, question);
      setStream({
        sessionId: key,
        phase: "thinking",
        sources: null,
        text: "",
        question: regenerate ? null : question,
        regenerate,
      });

      void (async () => {
        let doneSeen = false;
        let errorCode: string | null = null;
        try {
          const response = await fetch(
            "/api/chat/sessions/" + encodeURIComponent(key) + "/turns/stream",
            {
              method: "POST",
              signal: controller.signal,
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ text: regenerate ? "" : question, regenerate }),
            },
          );
          if (controller.signal.aborted) return;
          if (!response.ok || response.body === null) {
            const body: unknown = await response.json().catch(() => null);
            if (controller.signal.aborted) return;
            void response.body?.cancel();
            const code = wireCode(body);
            if (code === "session-closed") {
              // Ended elsewhere: the refetch brings closed_at; the ended
              // face stands, never a session-closed face from this seat.
              void queryClient.invalidateQueries({ queryKey: ["chat", "session", key] });
              void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
              activeRef.current = null;
              abortRef.current = null;
              setStream(null);
              return;
            }
            errorCode = code ?? "http-" + response.status;
          } else {
            await readAnswer(response.body, controller.signal, {
              frame: (data) => {
                const sources = sourcesOf(data);
                if (sources !== null) {
                  activeSourcesRef.current = sources;
                  setStream((prev) => (prev && activeRef.current?.token === token ? { ...prev, sources } : prev));
                  return;
                }
                const delta = deltaOf(data);
                if (delta !== null) {
                  activeTextRef.current += delta;
                  const text = activeTextRef.current;
                  setStream((prev) =>
                    prev && activeRef.current?.token === token ? { ...prev, phase: "streaming", text } : prev,
                  );
                }
              },
              done: () => {
                doneSeen = true;
              },
              error: (code) => {
                errorCode = code;
              },
            });
          }
        } catch {
          if (!controller.signal.aborted) errorCode = "network";
        }

        if (activeRef.current?.token !== token) return; // stopped: stop() settled it
        activeRef.current = null;
        abortRef.current = null;
        setStream(null);
        if (doneSeen && errorCode === null) {
          const text = activeTextRef.current;
          const sources = activeSourcesRef.current ?? [];
          updateSlot(key, (s) => ({
            ...s,
            failure: null,
            stopped: null,
            finishedAnswer: { text, sources },
            composer: regenerate ? s.composer : "",
          }));
          if (!regenerate) clearChatDraft(key);
          void queryClient.invalidateQueries({ queryKey: ["chat", "session", key] });
          void queryClient.invalidateQueries({ queryKey: ["chat", "sessions", novelId, "chat.free"] });
        } else {
          fail(key, errorCode ?? "interrupted", question, regenerate, activeTextRef.current);
        }
      })();
    },
    [fail, novelId, updateSlot],
  );

  const stop = useCallback(() => {
    const active = activeRef.current;
    if (active === null) return;
    activeRef.current = null;
    abortRef.current?.abort();
    abortRef.current = null;
    const partial = activeTextRef.current;
    const key = active.sessionId;
    updateSlot(key, (s) => ({
      ...s,
      stopped: { sessionId: key, text: partial, question: active.question, regenerate: active.regenerate },
      failure: null,
      composer: active.regenerate ? s.composer : active.question,
    }));
    if (!active.regenerate) saveChatDraft(key, active.question);
    setStream(null);
  }, [updateSlot]);

  const send = useCallback(() => {
    if (entryPending || activeRef.current !== null || creatingRef.current) return;
    const question = (slots[slotKey] ?? EMPTY_SLOT).composer;
    if (question.trim() === "" || [...question].length > CHAT_TEXT_MAX) return;
    const run = (key: string) => runStream(key, question, false);
    if (sessionId !== null) {
      if (session.data?.closed_at != null) return;
      run(sessionId);
      return;
    }
    // Lazy creation, guarded synchronously: the ref arms before the
    // await, so a second send (double-click, held Enter) cannot create
    // a second session; the token lets a switch or a fresh conversation
    // supersede this create before it resolves.
    creatingRef.current = true;
    setCreating(true);
    const token = ++sendTokenRef.current;
    void (async () => {
      try {
        const opened = await open.mutateAsync({ mode: "chat.free", novel_id: novelId });
        if (sendTokenRef.current !== token) return; // superseded mid-create
        creatingRef.current = false;
        setCreating(false);
        const existing = slots[NEW_SLOT];
        saveChatSessionPointer(novelId, opened.id);
        setSessionId(opened.id);
        setSuppressResume(false);
        setSlots((all) => {
          const carried = all[opened.id] ?? existing ?? EMPTY_SLOT;
          return { ...all, [opened.id]: { ...carried, composer: question } };
        });
        runStream(opened.id, question, false);
      } catch {
        if (sendTokenRef.current !== token) return;
        creatingRef.current = false;
        setCreating(false);
        fail(NEW_SLOT, "network", question, false);
      }
    })();
  }, [entryPending, fail, novelId, open, runStream, session.data?.closed_at, sessionId, slotKey, slots]);

  const regenerate = useCallback(() => {
    if (sessionId === null || activeRef.current !== null || creatingRef.current) return;
    if (session.data?.closed_at != null) return;
    // The server resolves the last completed question itself, independent
    // of the displayed (bounded) window; its no-context refusal reaches
    // fail() — no client-side pre-scan of the shown turns.
    runStream(sessionId, "", true);
  }, [runStream, session.data?.closed_at, sessionId]);

  const retry = useCallback(() => {
    const failure = slot.failure;
    if (!failure || activeRef.current !== null || creatingRef.current) return;
    if (failure.regenerate) {
      runStream(sessionId ?? NEW_SLOT, failure.question, true);
    } else if (sessionId !== null) {
      runStream(sessionId, failure.question, false);
    } else {
      // The create itself failed before any session existed: the retry is
      // a fresh first send of the question standing in the composer.
      send();
    }
  }, [runStream, send, sessionId, slot.failure]);

  const switchTo = useCallback(
    (key: string | null) => {
      const from = slotKey;
      const current = slots[from] ?? EMPTY_SLOT;
      setSlots((all) => {
        const nextKey = key ?? NEW_SLOT;
        const target = all[nextKey] ?? EMPTY_SLOT;
        return {
          ...all,
          [from]: current,
          [nextKey]: { ...target, composer: composerFor(nextKey, all) },
        };
      });
      setSessionId(key);
    },
    [composerFor, slotKey, slots],
  );

  const supersedeCreate = useCallback(() => {
    sendTokenRef.current += 1;
    creatingRef.current = false;
    setCreating(false);
  }, []);

  const openConversation = useCallback(
    (id: string) => {
      supersedeCreate();
      saveChatSessionPointer(novelId, id);
      setSuppressResume(false);
      setView("chat");
      switchTo(id);
    },
    [novelId, supersedeCreate, switchTo],
  );

  const newConversation = useCallback(() => {
    supersedeCreate();
    clearChatSessionPointer(novelId);
    setSuppressResume(true);
    setView("chat");
    switchTo(null);
    setSlots((all) => ({ ...all, [NEW_SLOT]: { ...EMPTY_SLOT } }));
  }, [novelId, supersedeCreate, switchTo]);

  const endConversation = useCallback(
    (id: string) => {
      // Ending mid-stream acts as stop first, then closes (decision 11) —
      // never a session-closed face from this seat.
      if (activeRef.current?.sessionId === id) stop();
      updateSlot(id, () => ({ ...EMPTY_SLOT }));
      clearChatDraft(id);
      if (loadChatSessionPointer(novelId) === id) clearChatSessionPointer(novelId);
      void (async () => {
        try {
          await close.mutateAsync(id);
        } catch {
          // The settle invalidation already refreshes the row's state.
        }
      })();
    },
    [close, novelId, stop, updateSlot],
  );

  const setComposer = useCallback(
    (value: string) => {
      updateSlot(slotKey, (s) => ({ ...s, composer: value }));
      // An explicitly cleared question stays cleared: drop the persisted
      // draft composerFor() would otherwise resurrect on switch/reload.
      // An untouched slot (never set to "") still restores its draft.
      if (value === "" && slotKey !== NEW_SLOT) clearChatDraft(slotKey);
    },
    [slotKey, updateSlot],
  );

  const showList = useCallback(() => setView("list"), []);
  const showChat = useCallback(() => setView("chat"), []);
  const retrySessions = useCallback(() => void sessions.refetch(), [sessions]);
  const shownStream = stream !== null && stream.sessionId === slotKey ? stream : null;
  const busyElsewhere = stream !== null && stream.sessionId !== slotKey;
  const ended = session.data?.closed_at != null;

  const controller_value: ChatController = {
    view,
    sessionId,
    novelId,
    turns: session.data?.turns ?? [],
    stream: shownStream,
    stopped: slot.stopped,
    failure: slot.failure,
    finishedAnswer: slot.finishedAnswer,
    composer: slot.composer,
    entryPending,
    busyElsewhere,
    creating,
    setComposer,
    send,
    stop,
    regenerate,
    retry,
    openConversation,
    endConversation,
    newConversation,
    showList,
    showChat,
    sessions: sessionRows,
    sessionsPending: sessions.isPending,
    sessionsFailed: sessions.isError && sessions.data === undefined,
    retrySessions,
    ended,
    // The sink rides ChatHost's merge, never this hook (stage 2, spec
    // 8.2.4): inert until a host binds the page-owned controller.
    sinkStanding: false,
    sinkCanInsert: false,
    sinkCanReplace: false,
    sinkInsertAtCursor: () => undefined,
    sinkReplaceSelection: () => undefined,
  };
  return controller_value;
}
