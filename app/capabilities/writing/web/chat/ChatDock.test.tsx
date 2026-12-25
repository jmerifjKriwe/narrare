// @vitest-environment jsdom
/**
 * The dock face's role/aria pins (stage 1, spec §8.10) and the empty-sources
 * honesty pin (Review Focus 4): an empty sources frame renders «Quellen (0)»
 * with no excerpt rows invented.
 */
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyLocale } from "@shell/lib/locale";
import type { AssistantSessionSummary } from "@shell/lib/api/client";

// The host's query seam (useFreeChat): an empty, answered list. The dock
// face tests below drive ChatDockView through a hand-built controller;
// only the ChatHost/ChatDock route test at the end rides this mock.
vi.mock("@shell/lib/query", () => ({
  queryClient: { invalidateQueries: vi.fn() },
  useAssistantSessionsQuery: () => ({
    data: [],
    isSuccess: true,
    isPending: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useAssistantSessionQuery: () => ({ data: undefined, isPending: false, isError: false, refetch: vi.fn() }),
  useOpenAssistantSession: () => ({ mutateAsync: vi.fn().mockResolvedValue({ id: "created-1" }) }),
  useCloseAssistantSession: () => ({ mutateAsync: vi.fn().mockResolvedValue({}) }),
}));

import { ChatDock, ChatDockView, ChatHost } from "./ChatDock";
import type { ChatController } from "./chatState";

function turn(overrides: Record<string, unknown> = {}) {
  return {
    seq: 1,
    role: "user" as const,
    text: "Frage?",
    act: null,
    proposal: null,
    suggestion: null,
    suggestion_state: null,
    created_at: "2026-12-11T10:00:00Z",
    ...overrides,
  };
}

function sessionRow(overrides: Partial<AssistantSessionSummary> = {}): AssistantSessionSummary {
  return {
    id: "s-open",
    name: "Erste Frage",
    closed_at: null,
    created_at: "2026-12-11T10:00:00Z",
    updated_at: "2026-12-11T10:00:00Z",
    entity_type: null,
    mode: "chat.free",
    novel_id: "n1",
    target_id: null,
    ...overrides,
  };
}

function controller(overrides: Partial<ChatController> = {}): ChatController {
  return {
    view: "chat",
    sessionId: "s1",
    novelId: "n1",
    turns: [],
    stream: null,
    stopped: null,
    failure: null,
    finishedAnswer: null,
    composer: "",
    entryPending: false,
    busyElsewhere: false,
    creating: false,
    setComposer: vi.fn(),
    send: vi.fn(),
    stop: vi.fn(),
    regenerate: vi.fn(),
    retry: vi.fn(),
    openConversation: vi.fn(),
    endConversation: vi.fn(),
    newConversation: vi.fn(),
    showList: vi.fn(),
    showChat: vi.fn(),
    sessions: [],
    sessionsPending: false,
    sessionsFailed: false,
    retrySessions: vi.fn(),
    ended: false,
    sinkStanding: false,
    sinkCanInsert: true,
    sinkCanReplace: false,
    sinkInsertAtCursor: vi.fn(),
    sinkReplaceSelection: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  applyLocale("de");
});

afterEach(() => {
  cleanup();
});

describe("the empty sources frame (spec §8.8, Review Focus 4)", () => {
  it("renders «Quellen (0)» with no excerpt rows while streaming", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: {
            sessionId: "s1",
            phase: "streaming",
            sources: [],
            text: "Antwort",
            question: "Frage?",
            regenerate: false,
          },
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByText("Quellen (0)")).toBeTruthy();
    // No excerpt row is invented for an empty corpus.
    expect(screen.queryByTestId("chat-source-row")).toBeNull();
  });

  it("a non-empty frame lists its passages and counts from the frame itself", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: {
            sessionId: "s1",
            phase: "streaming",
            sources: [
              { chunk_id: "c1", document_title: "Notizen", text: "Beleg eins" },
              { chunk_id: "c2", document_title: "Kapitel 1", text: "Beleg zwei" },
            ],
            text: "Antwort",
            question: "Frage?",
            regenerate: false,
          },
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByText("Quellen (2)")).toBeTruthy();
    expect(screen.getAllByTestId("chat-source-row")).toHaveLength(2);
    expect(screen.getByText("Beleg eins")).toBeTruthy();
  });
});

describe("the transcript and composer roles (spec §8.10)", () => {
  it("the thinking row is a status with an aria-hidden spinner before the first delta", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: {
            sessionId: "s1",
            phase: "thinking",
            sources: null,
            text: "",
            question: "Frage?",
            regenerate: false,
          },
        })}
        onHide={() => {}}
      />,
    );
    const row = screen.getByRole("status");
    expect(row.textContent).toContain("Narratrix überlegt …");
    const spinner = row.querySelector('[aria-hidden="true"]');
    expect(spinner).not.toBeNull();
  });

  it("the log is focusable and named; the composer is labelled and disabled while streaming", () => {
    const { container } = render(
      <ChatDockView
        controller={controller({
          turns: [turn({ seq: 1, role: "user", text: "Frage?" })],
          composer: "Entwurf",
        })}
        onHide={() => {}}
      />,
    );
    const log = screen.getByRole("log", { name: "Gesprächsverlauf" });
    expect(log.getAttribute("tabindex")).toBe("0");
    const field = screen.getByLabelText("Frag, diskutier, teste …");
    expect(field.getAttribute("placeholder")).toBe("Frag, diskutier, teste …");
    expect(screen.getByText("Enter sendet, Shift + Enter für eine neue Zeile")).toBeTruthy();
    expect(container.querySelector("[data-testid='chat-dock']")).not.toBeNull();
  });

  it("while streaming the send button is a real stop button and the field is disabled", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: {
            sessionId: "s1",
            phase: "streaming",
            sources: [],
            text: "Teil",
            question: "Frage?",
            regenerate: false,
          },
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: /Stopp/ })).toBeTruthy();
    expect(screen.getByLabelText("Frag, diskutier, teste …")).toHaveProperty("disabled", true);
  });

  it("the empty face speaks its one honest line", () => {
    render(<ChatDockView controller={controller({ sessionId: null })} onHide={() => {}} />);
    expect(
      screen.getByText("Stell deine Frage — Narratrix sucht die Belege in deinen Quellen."),
    ).toBeTruthy();
    expect(within(screen.getByTestId("chat-dock")).getByRole("button", { name: /Senden/ })).toBeTruthy();
  });

  it("a failure is an alert with its retry; the stopped mark stands inside the log", () => {
    const { rerender } = render(
      <ChatDockView
        controller={controller({
          failure: {
            sessionId: "s1",
            code: "provider-error",
            question: "Frage?",
            regenerate: false,
            partial: "Teilantwort",
          },
          composer: "Frage?",
        })}
        onHide={() => {}}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain(
      "Der KI-Anbieter meldet einen internen Ausfall. Deine Anfrage konnte nicht verarbeitet werden.",
    );
    expect(within(alert).getByRole("button", { name: "Erneut versuchen" })).toBeTruthy();
    expect(screen.getByTestId("chat-partial").textContent).toContain("Teilantwort");
    expect(screen.getByTestId("chat-partial-mark").textContent).toBe("Nicht gespeichert · unvollständig");

    rerender(
      <ChatDockView
        controller={controller({
          failure: {
            sessionId: "s1",
            code: "provider-error",
            question: "Frage?",
            regenerate: false,
            partial: "",
          },
          composer: "Frage?",
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.queryByTestId("chat-partial")).toBeNull();

    rerender(
      <ChatDockView
        controller={controller({
          stopped: { sessionId: "s1", text: "Teilantwort", question: "Frage?", regenerate: false },
          composer: "Frage?",
        })}
        onHide={() => {}}
      />,
    );
    const log = screen.getByRole("log", { name: "Gesprächsverlauf" });
    expect(within(log).getByText("Abgebrochen · nicht gespeichert")).toBeTruthy();
    expect(within(log).getByText("Teilantwort")).toBeTruthy();
  });
});

describe("the stored transcript", () => {
  const storedPair = [
    turn({ seq: 1, role: "user", text: "Frage?" }),
    turn({ seq: 2, role: "assistant", text: "Gespeicherte Antwort" }),
  ];

  it("the finished answer's sources stand below it — and only for its own text", () => {
    const c = controller({
      turns: storedPair,
      finishedAnswer: {
        text: "Gespeicherte Antwort",
        sources: [{ chunk_id: "c1", document_title: "Notizen", text: "Beleg eins" }],
      },
    });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const answer = screen.getByText("Gespeicherte Antwort");
    const sources = screen.getByTestId("chat-sources");
    // Placement, not just presence: the sources follow the finished answer.
    expect(answer.compareDocumentPosition(sources) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(sources).getByText("Beleg eins")).toBeTruthy();
    // The last assistant speaks with its regenerate door.
    fireEvent.click(screen.getByTestId("chat-regenerate"));
    expect(c.regenerate).toHaveBeenCalledTimes(1);
  });

  it("a finished answer whose text is not stored shows no sources below the stored turn", () => {
    render(
      <ChatDockView
        controller={controller({
          turns: storedPair,
          finishedAnswer: {
            text: "Ein anderer, noch nicht gespeicherter Text",
            sources: [{ chunk_id: "c1", document_title: "Notizen", text: "Beleg" }],
          },
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByText("Gespeicherte Antwort")).toBeTruthy();
    expect(screen.queryByTestId("chat-sources")).toBeNull();
  });

  it("an undated stored turn renders without a time instead of crashing the face", () => {
    const { container } = render(
      <ChatDockView
        controller={controller({ turns: [turn({ seq: 1, role: "user", text: "Frage?", created_at: "kein-datum" })] })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByText("Frage?")).toBeTruthy();
    const stamp = Array.from(container.querySelectorAll("span")).find((el) => el.textContent?.trim() === "·");
    expect(stamp?.textContent?.trim()).toBe("·");
  });
});

describe("the sink doors on the finished answer (stage 2, spec 8.1)", () => {
  const pair = [
    turn({ seq: 1, role: "user", text: "Frage?" }),
    turn({ seq: 2, role: "assistant", text: "Gespeicherte Antwort" }),
  ];

  it("both doors stand beside Neu generieren in drawn order, replace disabled at an empty selection", () => {
    render(<ChatDockView controller={controller({ turns: pair })} onHide={() => {}} />);
    const insert = screen.getByTestId("chat-insert-at-cursor");
    const replace = screen.getByTestId("chat-replace-selection");
    const regenerate = screen.getByTestId("chat-regenerate");
    expect(insert.textContent).toContain("Am Cursor einfügen");
    expect(replace.textContent).toContain("Auswahl ersetzen");
    expect(regenerate.textContent).toContain("Neu generieren");
    expect(insert).toHaveProperty("disabled", false);
    expect(replace).toHaveProperty("disabled", true);
    const row = screen.getByTestId("chat-transcript").textContent ?? "";
    const insertAt = row.indexOf("Am Cursor einfügen");
    const replaceAt = row.indexOf("Auswahl ersetzen");
    const regenerateAt = row.indexOf("Neu generieren");
    expect(insertAt).toBeGreaterThanOrEqual(0);
    expect(insertAt).toBeLessThan(replaceAt);
    expect(replaceAt).toBeLessThan(regenerateAt);
  });

  it("replace enables with a selection; insert closes without a target", () => {
    render(
      <ChatDockView controller={controller({ turns: pair, sinkCanReplace: true })} onHide={() => {}} />,
    );
    expect(screen.getByTestId("chat-replace-selection")).toHaveProperty("disabled", false);
    cleanup();
    render(
      <ChatDockView controller={controller({ turns: pair, sinkCanInsert: false })} onHide={() => {}} />,
    );
    expect(screen.getByTestId("chat-insert-at-cursor")).toHaveProperty("disabled", true);
  });

  it("door clicks call back with the finished answer's own text", () => {
    const c = controller({
      turns: pair,
      sinkCanReplace: true,
      sinkInsertAtCursor: vi.fn(),
      sinkReplaceSelection: vi.fn(),
    });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    fireEvent.click(screen.getByTestId("chat-insert-at-cursor"));
    expect(c.sinkInsertAtCursor).toHaveBeenCalledWith("Gespeicherte Antwort");
    fireEvent.click(screen.getByTestId("chat-replace-selection"));
    expect(c.sinkReplaceSelection).toHaveBeenCalledWith("Gespeicherte Antwort");
  });

  it("the whole actions row stands down while a proposal stands", () => {
    render(<ChatDockView controller={controller({ turns: pair, sinkStanding: true })} onHide={() => {}} />);
    expect(screen.queryByTestId("chat-regenerate")).toBeNull();
    expect(screen.queryByTestId("chat-insert-at-cursor")).toBeNull();
    expect(screen.queryByTestId("chat-replace-selection")).toBeNull();
  });
});
describe("the ended conversation (read-only)", () => {
  it("stands behind its ended sentence: composer and send disabled, no regenerate", () => {
    render(
      <ChatDockView
        controller={controller({
          ended: true,
          composer: "Entwurf",
          turns: [
            turn({ seq: 1, role: "user", text: "Frage?" }),
            turn({ seq: 2, role: "assistant", text: "Gespeicherte Antwort" }),
          ],
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByText("Dieses Gespräch ist beendet.")).toBeTruthy();
    expect(screen.getByLabelText("Frag, diskutier, teste …")).toHaveProperty("disabled", true);
    expect(screen.getByTestId("chat-send")).toHaveProperty("disabled", true);
    expect(screen.queryByTestId("chat-regenerate")).toBeNull();
  });
});

describe("failure faces per code", () => {
  const cases = [
    {
      code: "ai-disabled",
      message: "Der KI-Assistent ist derzeit ausgeschaltet.",
      doorHref: "/settings/ai-regeln",
      doorLabel: "Einstellungen öffnen",
      retry: false,
    },
    {
      code: "prompt-refused",
      message: "Diese Aufgabe wurde vom System-Prompt oder den Sicherheitsregeln abgelehnt.",
      doorHref: "/settings/prompts",
      doorLabel: "Prompts öffnen",
      retry: true,
    },
    {
      code: "provider-unavailable",
      message: "Der Anbieter ist gerade nicht erreichbar. Prüfe deine Verbindung oder versuche es gleich noch einmal.",
      doorHref: "/settings/ai-regeln",
      doorLabel: "KI-Regeln öffnen",
      retry: true,
    },
  ];
  for (const face of cases) {
    it(`${face.code} draws its door ${face.doorHref} ${face.retry ? "and its retry" : "without a retry"}`, () => {
      const c = controller({
        failure: { sessionId: "s1", code: face.code, question: "Frage?", regenerate: false, partial: "" },
        composer: "Frage?",
      });
      render(<ChatDockView controller={c} onHide={() => {}} />);
      const alert = screen.getByRole("alert");
      expect(alert.textContent).toContain(face.message);
      expect(screen.queryByTestId("chat-partial")).toBeNull();
      const door = screen.getByTestId("chat-failure-door");
      expect(door.getAttribute("href")).toBe(face.doorHref);
      expect(door.textContent).toBe(face.doorLabel);
      if (face.retry) {
        fireEvent.click(screen.getByTestId("chat-retry"));
        expect(c.retry).toHaveBeenCalledTimes(1);
      } else {
        expect(screen.queryByTestId("chat-retry")).toBeNull();
      }
    });
  }
});

describe("entry pending and busy elsewhere (T1/T2)", () => {
  it("entryPending disables the textarea and the send button", () => {
    render(<ChatDockView controller={controller({ entryPending: true, composer: "Entwurf" })} onHide={() => {}} />);
    expect(screen.getByLabelText("Frag, diskutier, teste …")).toHaveProperty("disabled", true);
    expect(screen.getByTestId("chat-send")).toHaveProperty("disabled", true);
  });

  it("busyElsewhere disables send (no Stop for the other session) but typing stays enabled", () => {
    render(
      <ChatDockView
        controller={controller({
          busyElsewhere: true,
          composer: "Entwurf in dieser Sitzung",
          turns: [
            turn({ seq: 1, role: "user", text: "Frage?" }),
            turn({ seq: 2, role: "assistant", text: "Gespeicherte Antwort" }),
          ],
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByTestId("chat-send")).toHaveProperty("disabled", true);
    expect(screen.queryByTestId("chat-stop")).toBeNull();
    expect(screen.getByLabelText("Frag, diskutier, teste …")).toHaveProperty("disabled", false);
    expect(screen.queryByTestId("chat-regenerate")).toBeNull();
  });

  it("busyElsewhere disables the failure retry visibly", () => {
    render(
      <ChatDockView
        controller={controller({
          busyElsewhere: true,
          failure: { sessionId: "s1", code: "provider-error", question: "Frage?", regenerate: false, partial: "" },
          composer: "Frage?",
        })}
        onHide={() => {}}
      />,
    );
    expect(screen.getByTestId("chat-retry")).toHaveProperty("disabled", true);
  });
});

describe("line breaks stand in every bubble (T4)", () => {
  function exactTextDiv(text: string): HTMLElement {
    return screen.getByText((_content, element) => element?.tagName === "DIV" && element.textContent === text) as HTMLElement;
  }

  it("stored user and assistant turns keep their line breaks under whitespace-pre-wrap", () => {
    render(
      <ChatDockView
        controller={controller({
          turns: [
            turn({ seq: 1, role: "user", text: "Frage Zeile eins\nFrage Zeile zwei" }),
            turn({ seq: 2, role: "assistant", text: "Antwort Zeile eins\nAntwort Zeile zwei" }),
          ],
        })}
        onHide={() => {}}
      />,
    );
    const user = exactTextDiv("Frage Zeile eins\nFrage Zeile zwei");
    expect(user.className).toContain("whitespace-pre-wrap");
    expect(user.textContent).toBe("Frage Zeile eins\nFrage Zeile zwei");
    const assistant = exactTextDiv("Antwort Zeile eins\nAntwort Zeile zwei");
    expect(assistant.className).toContain("whitespace-pre-wrap");
    expect(assistant.textContent).toBe("Antwort Zeile eins\nAntwort Zeile zwei");
  });

  it("a streaming question and answer keep their line breaks under whitespace-pre-wrap", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: {
            sessionId: "s1",
            phase: "streaming",
            sources: null,
            text: "Streaming Antwort\nzweite Zeile",
            question: "Streaming Frage\nzweite Zeile",
            regenerate: false,
          },
        })}
        onHide={() => {}}
      />,
    );
    const question = exactTextDiv("Streaming Frage\nzweite Zeile");
    expect(question.className).toContain("whitespace-pre-wrap");
    const answer = exactTextDiv("Streaming Antwort\nzweite Zeile");
    expect(answer.className).toContain("whitespace-pre-wrap");
    expect(answer.textContent).toBe("Streaming Antwort\nzweite Zeile");
  });

  it("a stopped partial keeps its line breaks under whitespace-pre-wrap", () => {
    render(
      <ChatDockView
        controller={controller({
          stopped: { sessionId: "s1", text: "Teil eins\nTeil zwei", question: "Frage?", regenerate: false },
          composer: "Frage?",
        })}
        onHide={() => {}}
      />,
    );
    const partial = screen.getByText((_content, element) =>
      element?.tagName === "DIV" && (element.textContent ?? "").startsWith("Teil eins\nTeil zwei"),
    ) as HTMLElement;
    expect(partial.className).toContain("whitespace-pre-wrap");
    expect(partial.textContent).toContain("Teil eins\nTeil zwei");
  });
});

describe("the composer", () => {
  it("typing reaches the controller; Enter sends, Shift+Enter and repeat do not", () => {
    const c = controller({ composer: "Entwurf" });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const field = screen.getByLabelText("Frag, diskutier, teste …");
    fireEvent.change(field, { target: { value: "Neu getippt" } });
    expect(c.setComposer).toHaveBeenCalledWith("Neu getippt");
    fireEvent.keyDown(field, { key: "Enter" });
    expect(c.send).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(field, { key: "Enter", shiftKey: true });
    fireEvent.keyDown(field, { key: "Enter", repeat: true });
    expect(c.send).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId("chat-send"));
    expect(c.send).toHaveBeenCalledTimes(2);
  });

  it("an empty composer sends neither by Enter nor by button", () => {
    const c = controller({ composer: "" });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const field = screen.getByLabelText("Frag, diskutier, teste …");
    fireEvent.keyDown(field, { key: "Enter" });
    expect(c.send).not.toHaveBeenCalled();
    expect(screen.getByTestId("chat-send")).toHaveProperty("disabled", true);
  });

  it("a composition-confirming Enter is text input, not a send (T5)", () => {
    const c = controller({ composer: "Entwurf" });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const field = screen.getByLabelText("Frag, diskutier, teste …");
    fireEvent.keyDown(field, { key: "Enter", isComposing: true });
    expect(c.send).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Enter" });
    expect(c.send).toHaveBeenCalledTimes(1);
  });

  it("the stop button reaches the controller while streaming", () => {
    const c = controller({
      stream: { sessionId: "s1", phase: "streaming", sources: null, text: "Teil", question: "Frage?", regenerate: false },
    });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    fireEvent.click(screen.getByTestId("chat-stop"));
    expect(c.stop).toHaveBeenCalledTimes(1);
  });

  it("while streaming, the order stands: question, sources, then the answer text", () => {
    render(
      <ChatDockView
        controller={controller({
          stream: { sessionId: "s1", phase: "streaming", sources: [{ chunk_id: "c1", document_title: "Notizen", text: "Beleg" }], text: "Laufende Antwort", question: "Frage?", regenerate: false },
        })}
        onHide={() => {}}
      />,
    );
    const question = screen.getByText("Frage?");
    const sources = screen.getByTestId("chat-sources");
    const answer = screen.getByText("Laufende Antwort");
    expect(question.compareDocumentPosition(sources) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(sources.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("header and list view", () => {
  it("the history button toggles the list and says so pressed; hide reaches onHide", () => {
    const onHide = vi.fn();
    const c = controller();
    const { rerender } = render(<ChatDockView controller={c} onHide={onHide} />);
    const history = screen.getByTestId("chat-history");
    expect(history.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(history);
    expect(c.showList).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId("chat-hide"));
    expect(onHide).toHaveBeenCalledTimes(1);

    const listController = controller({ view: "list" });
    rerender(<ChatDockView controller={listController} onHide={onHide} />);
    const listHistory = screen.getByTestId("chat-history");
    expect(listHistory.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("chat-list")).toBeTruthy();
    fireEvent.click(listHistory);
    expect(listController.showChat).toHaveBeenCalledTimes(1);
  });

  it("the loading line stands while the list is in flight", () => {
    const c = controller({ view: "list", sessionsPending: true });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    expect(screen.getByTestId("chat-list-loading").textContent).toContain("Gespräche werden geladen …");
    fireEvent.click(screen.getByTestId("chat-new-conversation"));
    expect(c.newConversation).toHaveBeenCalledTimes(1);
  });

  it("a failed list stands behind its retry", () => {
    const c = controller({ view: "list", sessionsFailed: true });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const failed = screen.getByTestId("chat-list-failed");
    expect(within(failed).getByText("Die Gespräche konnten nicht geladen werden.")).toBeTruthy();
    fireEvent.click(within(failed).getByRole("button", { name: "Erneut versuchen" }));
    expect(c.retrySessions).toHaveBeenCalledTimes(1);
  });

  it("open rows resume and end; ended rows only view", () => {
    const c = controller({
      view: "list",
      sessions: [
        sessionRow({ id: "s-open", name: "Offene Frage" }),
        sessionRow({ id: "s-done", name: "Alte Frage", closed_at: "2026-12-11T11:00:00Z" }),
      ],
    });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    const openRow = screen.getByTestId("chat-row-s-open");
    expect(within(openRow).getByText("Offene Frage")).toBeTruthy();
    expect(within(openRow).getByText("offen")).toBeTruthy();
    fireEvent.click(within(openRow).getByTestId("chat-session-open"));
    expect(c.openConversation).toHaveBeenCalledWith("s-open");
    fireEvent.click(within(openRow).getByTestId("chat-session-end"));
    expect(c.endConversation).toHaveBeenCalledWith("s-open");
    expect(within(openRow).getByRole("button", { name: "Fortsetzen" })).toBeTruthy();
    expect(within(openRow).getByRole("button", { name: "Beenden" })).toBeTruthy();

    const doneRow = screen.getByTestId("chat-row-s-done");
    expect(within(doneRow).getByText("beendet")).toBeTruthy();
    expect(within(doneRow).getByRole("button", { name: "Ansehen" })).toBeTruthy();
    expect(within(doneRow).queryByTestId("chat-session-end")).toBeNull();
    fireEvent.click(within(doneRow).getByTestId("chat-session-open"));
    expect(c.openConversation).toHaveBeenCalledWith("s-done");
  });

  it("the list's back door returns to the chat face", () => {
    const c = controller({ view: "list" });
    render(<ChatDockView controller={c} onHide={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Zum Gespräch" }));
    expect(c.showChat).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("chat-new-conversation").textContent).toContain("Neues Gespräch");
  });
});

describe("the host and the dock route", () => {
  it("renders outside its ChatHost with its honest error", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<ChatDock />)).toThrow("ChatDock renders outside its ChatHost");
    error.mockRestore();
  });

  it("the host feeds the dock face, and hide navigates back to the workspace base", async () => {
    const root = createRootRoute();
    const hostRoute = createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <ChatHost novelId="n1">
          <ChatDock />
        </ChatHost>
      ),
    });
    const workspaceRoute = createRoute({
      getParentRoute: () => root,
      path: "/novels/$novelId",
      component: () => <p>workspace base</p>,
    });
    const router = createRouter({
      routeTree: root.addChildren([hostRoute, workspaceRoute]),
      history: createMemoryHistory({ initialEntries: ["/"] }),
    });
    render(<RouterProvider router={router} />);
    expect(await screen.findByTestId("chat-dock")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Narratrix" })).toBeTruthy();
    fireEvent.click(screen.getByTestId("chat-hide"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/novels/n1"));
    expect(await screen.findByText("workspace base")).toBeTruthy();
  });
});
