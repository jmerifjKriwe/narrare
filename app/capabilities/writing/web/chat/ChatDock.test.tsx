// @vitest-environment jsdom
/**
 * The dock face's role/aria pins (stage 1, spec §8.10) and the empty-sources
 * honesty pin (Review Focus 4): an empty sources frame renders «Quellen (0)»
 * with no excerpt rows invented.
 */
import { cleanup, configure, render, screen, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyLocale } from "@shell/lib/locale";

import { ChatDockView } from "./ChatDock";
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
          failure: { sessionId: "s1", code: "provider-error", question: "Frage?", regenerate: false },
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
