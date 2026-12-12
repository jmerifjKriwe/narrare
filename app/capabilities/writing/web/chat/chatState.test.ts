// @vitest-environment jsdom
/**
 * The free chat's pure state (stage 1, spec \u00a78.8): every wire code maps to
 * its drawn face, the undrawn codes wear the generic failed face, the
 * stopped/failed question's draft round-trips through sessionStorage, and
 * the entry resume picks the newest open conversation.
 */
import { afterEach, describe, expect, it } from "vitest";

import {
  chatFailureFace,
  clearChatDraft,
  draftKey,
  loadChatDraft,
  loadChatSessionPointer,
  saveChatSessionPointer,
  newestOpenSessionId,
  resolveEntrySession,
  saveChatDraft,
} from "./chatState";

describe("chatFailureFace — every drawn code maps to its face (spec §8.8)", () => {
  it("provider-error retries with no door", () => {
    expect(chatFailureFace("provider-error")).toEqual({
      code: "provider-error",
      messageKey: "writing.chat.failedProviderError",
      retry: true,
      doorLabelKey: null,
      doorHref: null,
    });
  });

  it("provider-unavailable retries and opens the AI rules", () => {
    expect(chatFailureFace("provider-unavailable")).toEqual({
      code: "provider-unavailable",
      messageKey: "writing.chat.failedProviderUnavailable",
      retry: true,
      doorLabelKey: "writing.chat.aiRulesDoor",
      doorHref: "/settings/ai-regeln",
    });
  });

  it("prompt-refused retries AND opens the prompts (the drawn pair)", () => {
    expect(chatFailureFace("prompt-refused")).toEqual({
      code: "prompt-refused",
      messageKey: "writing.chat.failedPromptRefused",
      retry: true,
      doorLabelKey: "writing.chat.promptsDoor",
      doorHref: "/settings/prompts",
    });
  });

  it("llm-not-configured carries both actions", () => {
    const face = chatFailureFace("llm-not-configured");
    expect(face.messageKey).toBe("writing.chat.failedLlmNotConfigured");
    expect(face.retry).toBe(true);
    expect(face.doorLabelKey).toBe("writing.chat.aiRulesDoor");
    expect(face.doorHref).toBe("/settings/ai-regeln");
  });

  it("embedding-not-configured and ai-disabled open the settings, door-only as drawn (tile 7b/7c)", () => {
    for (const code of ["embedding-not-configured", "ai-disabled"] as const) {
      const face = chatFailureFace(code);
      expect(face.retry).toBe(false);
      expect(face.doorLabelKey).toBe("writing.chat.settingsDoor");
      expect(face.doorHref).toBe("/settings/ai-regeln");
    }
    expect(chatFailureFace("embedding-not-configured").messageKey).toBe(
      "writing.chat.failedEmbeddingNotConfigured",
    );
    expect(chatFailureFace("ai-disabled").messageKey).toBe("writing.chat.failedAiDisabled");
  });

  it("embedding-mismatch keeps its own sentence and retries", () => {
    expect(chatFailureFace("embedding-mismatch")).toEqual({
      code: "embedding-mismatch",
      messageKey: "writing.chat.failedEmbeddingMismatch",
      retry: true,
      doorLabelKey: null,
      doorHref: null,
    });
  });

  it("the undrawn codes wear the generic failed face with retry", () => {
    for (const code of ["key-unavailable", "interrupted", "network", "unknown", "http-500"]) {
      const face = chatFailureFace(code);
      expect(face.messageKey).toBe("writing.chat.failedGeneric");
      expect(face.retry).toBe(true);
      expect(face.doorHref).toBeNull();
    }
  });
});

describe("the chat draft (spec §8.3)", () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it("is keyed by the session under the pinned name", () => {
    expect(draftKey("abc")).toBe("narrare.chatDraft.abc");
  });

  it("round-trips a stopped question and clears on a successful send", () => {
    saveChatDraft("s1", "Welche Station?");
    expect(loadChatDraft("s1")).toBe("Welche Station?");
    clearChatDraft("s1");
    expect(loadChatDraft("s1")).toBeNull();
  });

  it("keeps one session's draft out of another", () => {
    saveChatDraft("s1", "Frage A");
    expect(loadChatDraft("s2")).toBeNull();
  });
});

describe("the session pointer (the turn-less reload)", () => {
  afterEach(() => sessionStorage.clear());
  it("round-trips the last session beside its draft", () => {
    saveChatSessionPointer("n1", "s9");
    expect(loadChatSessionPointer("n1")).toBe("s9");
    expect(loadChatSessionPointer("n2")).toBeNull();
  });
});

describe("newestOpenSessionId — the entry resume (spec §8.8 tile 1)", () => {
  it("returns the first open row (open first, newest first — the wire's order)", () => {
    expect(
      newestOpenSessionId([
        { id: "newest", closed_at: null },
        { id: "older", closed_at: null },
        { id: "ended", closed_at: "2026-12-11T10:00:00Z" },
      ]),
    ).toBe("newest");
  });

  it("skips ended rows and answers null when none is open", () => {
    expect(newestOpenSessionId([{ id: "ended", closed_at: "2026-12-11T10:00:00Z" }])).toBeNull();
    expect(newestOpenSessionId([])).toBeNull();
  });
});

describe("resolveEntrySession — the entry choice (I3 lifecycle)", () => {
  const open = { id: "listed-open", closed_at: null };
  const closed = { id: "listed-closed", closed_at: "2026-12-11T10:00:00Z" };

  it("a draft-carrying open pointer wins over the listed open row", () => {
    expect(
      resolveEntrySession({
        sessions: [open],
        pointerId: "turnless",
        pointerClosed: false,
        pointerHasDraft: true,
      }),
    ).toBe("turnless");
  });

  it("a plain pointer fills in only when no conversation is open", () => {
    expect(
      resolveEntrySession({ sessions: [open], pointerId: "p", pointerClosed: false, pointerHasDraft: false }),
    ).toBe("listed-open");
    expect(
      resolveEntrySession({ sessions: [closed], pointerId: "p", pointerClosed: false, pointerHasDraft: false }),
    ).toBe("p");
  });

  it("a closed pointer adopts nothing — the empty face rule", () => {
    expect(
      resolveEntrySession({ sessions: [closed], pointerId: "ended", pointerClosed: true, pointerHasDraft: true }),
    ).toBeNull();
    expect(
      resolveEntrySession({ sessions: [open], pointerId: "ended", pointerClosed: true, pointerHasDraft: false }),
    ).toBe("listed-open");
  });

  it("no pointer and no open row answers null", () => {
    expect(
      resolveEntrySession({ sessions: [], pointerId: null, pointerClosed: false, pointerHasDraft: false }),
    ).toBeNull();
  });
});
