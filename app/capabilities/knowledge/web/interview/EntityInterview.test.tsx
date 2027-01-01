// @vitest-environment jsdom
/**
 * The interview panel (W9 Task 10) — the conversation and its faces, driven
 * through the real API seam (the client mocked at its module boundary, the
 * house pattern) and the real catalogs. The panel opens on the graph's
 * search parameter; this suite pins the controller and the faces it draws:
 * the chooser starts a typed session, every chip sends the act the wire
 * names, a failed typed answer keeps its text and a failed button keeps its
 * body for the retry, hiding the panel never closes the session, and ending
 * it removes the composer while the proposal stays readable.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type {
  AssistantSession,
  AssistantSessionSummary,
  AssistantTurnRead,
  AssistantTurnReadback,
  Proposal,
} from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { EntityInterview } from "./EntityInterview";

const api = apiMock();

const expectReturnedStatus = async (index: number, status: number): Promise<void> => {
  expect(api.POST.mock.results[index]?.type).toBe("return");
  const delivered = await ((api.POST.mock.results[index]?.value as Promise<{ response: Response }> | undefined) ?? Promise.reject(new Error("missing POST mock result")));
  expect(delivered.response.status).toBe(status);
};

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const SESSION_ID = "s1";
const SECOND_ID = "s2";


function proposal(overrides: Partial<Proposal> = {}): Proposal {
  return {
    name: null,
    name_suggested: false,
    aliases: [],
    tags: [],
    content: "",
    relations: [],
    ...overrides,
  };
}

function turn(overrides: Partial<AssistantTurnRead> & { seq: number }): AssistantTurnRead {
  return {
    role: "assistant",
    text: "",
    act: null,
    suggestion: null,
    suggestion_state: null,
    created_at: "2026-11-24T14:02:00Z",
    ...overrides,
  };
}

let detail: AssistantSession;
let sessions: AssistantSessionSummary[];

function sessionDetail(overrides: Partial<AssistantSession> = {}): AssistantSession {
  return {
    id: SESSION_ID,
    novel_id: NOVEL_ID,
    mode: "knowledge.entity",
    entity_type: "object",
    target_id: null,
    proposal: null,
    turns: [],
    closed_at: null,
    created_at: "2026-11-24T14:00:00Z",
    updated_at: "2026-11-24T14:00:00Z",
    ...overrides,
  };
}

function summary(overrides: Partial<AssistantSessionSummary> = {}): AssistantSessionSummary {
  return {
    id: SESSION_ID,
    novel_id: NOVEL_ID,
    mode: "knowledge.entity",
    entity_type: "object",
    target_id: null,
    name: null,
    closed_at: null,
    created_at: "2026-11-24T14:00:00Z",
    updated_at: "2026-11-24T14:00:00Z",
    ...overrides,
  };
}

function detailGet(path: string) {
  if (path === "/api/chat/sessions") {
    return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }));
  }
  if (path === "/api/chat/sessions/{session_id}") {
    return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, detail));
  }
  throw new Error(`unexpected GET: ${path}`);
}

/** Two interviews at once: the read answers each id with its own row, so a
 *  switch can never pass A's transcript off as B's. */
function readsById(second: AssistantSession) {
  return (path: string, init?: { params?: { path?: { session_id?: string } } }) => {
    if (path === "/api/chat/sessions") {
      return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }));
    }
    if (path === "/api/chat/sessions/{session_id}") {
      const id = init?.params?.path?.session_id ?? "";
      return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, id === second.id ? second : detail));
    }
    throw new Error(`unexpected GET: ${path}`);
  };
}

/** How often the panel asked for one session: the counter the settle's
 *  invalidation and the show's own ask are read by. */
function sessionReads(): number {
  return api.GET.mock.calls.filter(([path]) => path === "/api/chat/sessions/{session_id}").length;
}

function readback(overrides: Partial<AssistantTurnReadback> = {}): AssistantTurnReadback {
  return {
    reply: "Notiert.",
    proposal: detail.proposal,
    suggestion: null,
    seq: 9,
    ...overrides,
  };
}

/** A response the test settles exactly once, so a turn's flight is decided
 *  by the test and never by timing. */
function deferred<T>(): { promise: Promise<T>; settle: (value: T) => void } {
  let settle: (value: T) => void = () => {};
  const promise = new Promise<T>((resolve) => {
    settle = resolve;
  });
  return { promise, settle };
}

type TurnAnswer = ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 200>>;

function renderPanel(
  sessionId: string | null | undefined = SESSION_ID,
  options: { handedOver?: boolean; onEnded?: (sessionId: string) => void } = {},
) {
  const onSelectSession = vi.fn();
  const onClose = vi.fn();
  const onManual = vi.fn();
  const onSave = vi.fn();
  const onEnded = options.onEnded ?? vi.fn();
  let shown: string | null | undefined = sessionId;
  let handed = options.handedOver ?? false;
  const handlers = { onSelectSession, onClose, onManual, onSave, onEnded };
  const view = render(
    <QueryClientProvider client={queryClient}>
      <EntityInterview novelId={NOVEL_ID} sessionId={shown} handedOver={handed} {...handlers} />
    </QueryClientProvider>,
  );
  /** Hide (undefined), reopen a session (its id) or show the chooser (null);
   *  the handover flag travels with the page's own state, so a reopen keeps it
   *  unless the test ends the interview. */
  const show = (next: string | null | undefined, handedOver = handed) => {
    shown = next;
    handed = handedOver;
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <EntityInterview novelId={NOVEL_ID} sessionId={shown} handedOver={handed} {...handlers} />
      </QueryClientProvider>,
    );
  };
  return { ...handlers, show };
}

function composer(): HTMLTextAreaElement {
  return screen.getByPlaceholderText(catalogText(de, "knowledge.interview.placeholder")) as HTMLTextAreaElement;
}

/** The textarea even while a turn runs and its placeholder names the wait. */
function composerField(): HTMLTextAreaElement {
  const field = within(screen.getByTestId("entity-interview-composer")).getByRole("textbox");
  return field as HTMLTextAreaElement;
}

async function readySession(): Promise<void> {
  await screen.findByTestId("entity-interview-proposal");
  await waitFor(() => expect(screen.getByTestId("entity-interview-no-idea")).toBeTruthy());
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  detail = sessionDetail();
  sessions = [summary()];
  api.GET.mockImplementation(detailGet);
  api.POST.mockImplementation(async (path: string, init?: unknown) => {
    const body = (init as { body?: { act?: string | null } } | undefined)?.body;
    const byAct: Record<string, { text: string; act: string }> = {
      "no-idea": { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" },
      "fill-all": { text: catalogText(de, "knowledge.interview.fillAll"), act: "fill-all" },
      "accept-suggestion": { text: "", act: "accept-suggestion" },
      "reject-suggestion": { text: catalogText(de, "knowledge.interview.reject"), act: "reject-suggestion" },
      "drop-suggestions": { text: catalogText(de, "knowledge.interview.dropSuggestions"), act: "drop-suggestions" },
    };
    const expected = byAct[body?.act ?? ""];
    if (expected === undefined) throw new Error(`unexpected POST body: ${JSON.stringify(body ?? null)}`);
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    return strictReply(answer, {
      params: { path: { session_id: SESSION_ID } },
      body: expected,
    })(path, init);
  });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the door's type chooser", () => {
  it("starts a session on the chosen type and hands its id back", async () => {
    const onSelect = vi.fn();
    const answer = reply.post("/api/chat/sessions", 201, sessionDetail());
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(answer, {
        body: { novel_id: NOVEL_ID, mode: "knowledge.entity", entity_type: "object" },
      })(path, init),
    );
    render(
      <QueryClientProvider client={queryClient}>
        <EntityInterview
          novelId={NOVEL_ID}
          sessionId={null}
          onSelectSession={onSelect}
          onClose={vi.fn()}
          onManual={vi.fn()}
          onSave={vi.fn()}
          onEnded={vi.fn()}
        />
      </QueryClientProvider>,
    );

    // Deliberately unselected on arrival — no type is «the» default, so the
    // start stays disabled until the writer picks one. The illustrated tile
    // draws «Objekt» selected; that divergence is in the wave's gap ledger and
    // is not a bug to "fix" back toward the tile.
    const start = screen.getByTestId("entity-interview-start") as HTMLButtonElement;
    expect(start.disabled).toBe(true);
    expect(screen.getByTestId("entity-interview-type-object").getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(screen.getByTestId("entity-interview-type-object"));
    expect((screen.getByTestId("entity-interview-start") as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByTestId("entity-interview-start"));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions", {
        body: { novel_id: NOVEL_ID, mode: "knowledge.entity", entity_type: "object" },
      }),
    );
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(SESSION_ID));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(201);
  });

  it("offers the quiet manual path beside the interview", async () => {
    const { onManual } = renderPanel(null);
    fireEvent.click(screen.getByTestId("entity-interview-manual"));
    expect(onManual).toHaveBeenCalledTimes(1);
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("a start the wire refuses names its failure under the type grid", async () => {
    const answer = reply.post("/api/chat/sessions", 404, { detail: { code: "not-found", detail: "novel not found" } });
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(answer, {
        body: { novel_id: NOVEL_ID, mode: "knowledge.entity", entity_type: "object" },
      })(path, init),
    );
    renderPanel(null);
    fireEvent.click(screen.getByTestId("entity-interview-type-object"));
    fireEvent.click(screen.getByTestId("entity-interview-start"));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(catalogText(de, "knowledge.interview.startFailed"));
    // The chosen type still stands and the start can be tried again.
    expect(screen.getByTestId("entity-interview-type-object").getAttribute("aria-pressed")).toBe("true");
    expect((screen.getByTestId("entity-interview-start") as HTMLButtonElement).disabled).toBe(false);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(404);
  });
});

describe("the list closes on the row it opens", () => {
  it("«Neues Interview» on the chooser closes the list at once", async () => {
    const { onSelectSession } = renderPanel(null);
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");
    fireEvent.click(within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.newInterview") }));

    expect(onSelectSession).toHaveBeenCalledWith("new");
    expect(screen.queryByTestId("entity-interview-list")).toBeNull();
  });

  it("«Fortsetzen» on the session already shown closes the list at once", async () => {
    const { onSelectSession } = renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");
    fireEvent.click(within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.resume") }));

    expect(onSelectSession).toHaveBeenCalledWith(SESSION_ID);
    expect(screen.queryByTestId("entity-interview-list")).toBeNull();
  });
});

describe("the list counts its interviews", () => {
  it("says «2 Interviews» for two open rows, never «Sitzungen»", async () => {
    sessions = [summary(), summary({ id: SECOND_ID, entity_type: "location" })];
    renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");

    expect(list.textContent).toContain("2 Interviews");
    expect(list.textContent).not.toContain("Sitzung");
  });

  it("says «1 Interview» for one open row", async () => {
    renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");

    expect(list.textContent).toContain("1 Interview");
  });

  it("shows the loading line, not a zero, while the list is still unread", async () => {
    let release: (value: ReturnType<typeof reply.get<"/api/chat/sessions", 200>>) => void = () => {};
    const held = new Promise((resolve) => {
      release = resolve;
    });
    api.GET.mockImplementation((path: string, _init?: { params?: unknown }) =>
      path === "/api/chat/sessions" ? held : detailGet(path),
    );
    renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");

    // The wire has said nothing yet: no count and no row may stand, and the
    // list says that it is loading instead — its own sentence, since it reads
    // a list of interviews and not one interview.
    expect(list.textContent).toContain(catalogText(de, "knowledge.interview.listLoading"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.loading"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.openTitle"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.noName"));
    expect(within(list).queryAllByRole("button")).toHaveLength(2);

    release(reply.get("/api/chat/sessions", 200, { items: sessions }));
    await waitFor(() => expect(list.textContent).toContain("1 Interview"));
    expect(list.textContent).toContain(catalogText(de, "knowledge.interview.noName"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.listLoading"));
  });

  it("a failed list read names its failure with a retry, never a zero", async () => {
    let fail = true;
    api.GET.mockImplementation((path: string) =>
      path === "/api/chat/sessions"
        ? fail
          ? Promise.reject(new Error("list read failed"))
          : Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }))
        : detailGet(path),
    );
    renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");

    // The wire refused the read: its own sentence and the retry stand, and
    // neither a count nor a row may claim what the read never answered.
    const alert = await within(list).findByRole("alert");
    expect(alert.textContent).toBe(catalogText(de, "knowledge.interview.listFailed"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.openTitle"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.noName"));
    expect(list.textContent).not.toContain("1 Interview");
    expect(within(list).queryByRole("button", { name: catalogText(de, "knowledge.interview.resume") })).toBeNull();

    // The retry asks the list again, and its answer restores counts and rows.
    fail = false;
    fireEvent.click(within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.retry") }));
    await waitFor(() => expect(list.textContent).toContain("1 Interview"));
    expect(list.textContent).toContain(catalogText(de, "knowledge.interview.noName"));
    expect(list.textContent).not.toContain(catalogText(de, "knowledge.interview.listFailed"));
  });

  it("a failed background refresh keeps the cached rows and their counts", async () => {
    let fail = false;
    api.GET.mockImplementation((path: string) =>
      path === "/api/chat/sessions"
        ? fail
          ? Promise.reject(new Error("refresh failed"))
          : Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }))
        : detailGet(path),
    );
    renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");
    await within(list).findByText(catalogText(de, "knowledge.interview.noName"));
    expect(list.textContent).toContain("1 Interview");

    // A turn or a close invalidates the list; when that background refresh
    // fails, the rows the writer already sees must stay — a stale list beats
    // an empty one — and the failure face may not claim there is nothing.
    fail = true;
    await act(async () => {
      await queryClient.refetchQueries({
        queryKey: ["chat", "sessions", NOVEL_ID, "knowledge.entity"],
      });
    });
    // The observer's notification is scheduled, not rendered inside the
    // refetch's own promise: give that turn its flush before reading the list.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(list.textContent).toContain("1 Interview");
    expect(list.textContent).toContain(catalogText(de, "knowledge.interview.noName"));
    expect(within(list).queryByTestId("entity-interview-list-failed")).toBeNull();
    expect(within(list).queryByRole("alert")).toBeNull();
    expect(
      within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.resume") }),
    ).toBeTruthy();
  });
});

describe("each chip sends its act", () => {
  it("no-idea and fill-all send their labels with their acts", async () => {
    renderPanel();
    await readySession();

    const noIdea = screen.getByTestId("entity-interview-no-idea") as HTMLButtonElement;
    fireEvent.click(noIdea);
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" },
      }),
    );
    await expectReturnedStatus(0, 200);
    await waitFor(() => expect(noIdea.disabled).toBe(false));

    fireEvent.click(screen.getByTestId("entity-interview-fill-all"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: catalogText(de, "knowledge.interview.fillAll"), act: "fill-all" },
      }),
    );
    await expectReturnedStatus(1, 200);
  });

  it("accept sends an empty text; the server stores the suggestion", async () => {
    detail = sessionDetail({
      turns: [
        turn({ seq: 1, role: "user", text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" }),
        turn({ seq: 2, suggestion: "Ein Vorschlag.", suggestion_state: "pending" }),
      ],
    });
    renderPanel();
    await screen.findByTestId("entity-interview-suggestion");
    fireEvent.click(screen.getByTestId("entity-interview-suggestion-accept"));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: "", act: "accept-suggestion" },
      }),
    );
    await expectReturnedStatus(0, 200);
  });

  it("edit fills the composer and sends nothing", async () => {
    detail = sessionDetail({
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "pending" })],
    });
    renderPanel();
    await screen.findByTestId("entity-interview-suggestion");
    fireEvent.click(screen.getByTestId("entity-interview-suggestion-edit"));

    expect(composer().value).toBe("Ein Vorschlag.");
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("reject and drop send their labels with their acts", async () => {
    detail = sessionDetail({
      proposal: proposal({
        name: "Resonanz-Transponder LC-89",
        tags: ["Technologie"],
        suggested: { aliases: [], tags: ["Technologie"], content: false },
      }),
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "pending" })],
    });
    renderPanel();
    await screen.findByTestId("entity-interview-suggestion");

    fireEvent.click(screen.getByTestId("entity-interview-suggestion-reject"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: catalogText(de, "knowledge.interview.reject"), act: "reject-suggestion" },
      }),
    );
    await expectReturnedStatus(0, 200);

    fireEvent.click(screen.getByTestId("entity-interview-drop-suggestions"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: catalogText(de, "knowledge.interview.dropSuggestions"), act: "drop-suggestions" },
      }),
    );
    await expectReturnedStatus(1, 200);
  });
});

describe("only the newest standing suggestion is actionable", () => {
  it("draws the three actions on the newest card and leaves the older as a plain turn", async () => {
    detail = sessionDetail({
      turns: [
        turn({ seq: 1, role: "user", text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" }),
        turn({
          seq: 2,
          text: "Hier ist ein Vorschlag.",
          suggestion: "Der ältere Vorschlag.",
          suggestion_state: "pending",
        }),
        turn({ seq: 3, role: "user", text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" }),
        turn({
          seq: 4,
          text: "Hier ist noch ein Vorschlag.",
          suggestion: "Der neuere Vorschlag.",
          suggestion_state: "pending",
        }),
      ],
    });
    renderPanel();

    // The server settles the newest pending suggestion, so the actions stand
    // on that card alone: an older pending suggestion is the assistant's
    // plain turn, its text standing and no action of its own.
    await readySession();
    const cards = screen.getAllByTestId("entity-interview-suggestion");
    expect(cards).toHaveLength(1);
    const card = cards[0]!;
    expect(card.textContent).toContain("Der neuere Vorschlag.");
    for (const action of ["accept", "edit", "reject"]) {
      expect(within(card).getByTestId(`entity-interview-suggestion-${action}`)).toBeTruthy();
    }
    const transcript = screen.getByTestId("entity-interview-transcript");
    expect(transcript.textContent).toContain("Hier ist ein Vorschlag.");
    expect(transcript.textContent).not.toContain("Der ältere Vorschlag.");
    expect(screen.getAllByTestId("entity-interview-suggestion-accept")).toHaveLength(1);
  });

  it("moves the actions to the older suggestion once the newer one is settled", async () => {
    detail = sessionDetail({
      turns: [
        turn({
          seq: 1,
          text: "Hier ist ein Vorschlag.",
          suggestion: "Der ältere Vorschlag.",
          suggestion_state: "pending",
        }),
        turn({
          seq: 2,
          text: "Hier ist noch ein Vorschlag.",
          suggestion: "Der neuere Vorschlag.",
          suggestion_state: "accepted",
        }),
      ],
    });
    renderPanel();

    const card = await screen.findByTestId("entity-interview-suggestion");
    expect(card.textContent).toContain("Der ältere Vorschlag.");
    expect(card.textContent).toContain(catalogText(de, "knowledge.interview.accept"));
    expect(screen.getByTestId("entity-interview-transcript").textContent).toContain(
      catalogText(de, "knowledge.interview.accepted"),
    );
  });
});

describe("a failed turn keeps the writer's text", () => {
  it("names the failure, keeps the text and sends it again on retry", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "extraction-failed", detail: "Die Antwort war nicht auswertbar." } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } })(path, init));
    renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    await screen.findByText(catalogText(de, "knowledge.interview.failedExtraction"));
    expect(composer().value).toBe("Es stammt aus dem Labor von Lin.");
    expect(screen.getByPlaceholderText(catalogText(de, "knowledge.interview.placeholder"))).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } });
    await expectReturnedStatus(0, 502);

    const retryAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(retryAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } })(path, init));
    fireEvent.click(screen.getByTestId("entity-interview-retry"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenLastCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: "Es stammt aus dem Labor von Lin." },
      }),
    );
    await expectReturnedStatus(1, 200);
    await waitFor(() => expect(screen.queryByTestId("entity-interview-retry")).toBeNull());
  });
});

describe("a chip's failed turn promises no text", () => {
  it("names the failure without the composer clause and retries the chip's label", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" } })(path, init));
    renderPanel();
    await readySession();

    // The plain path: the field was never typed in — the chip sends its own
    // label, so the typed answer's «Dein Text ist noch im Eingabefeld» would
    // name a text that never existed.
    fireEvent.click(screen.getByTestId("entity-interview-no-idea"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(failure.textContent).not.toContain("Dein Text ist noch im Eingabefeld.");
    expect(within(failure).getByText(catalogText(de, "knowledge.interview.failedProviderChip"))).toBeTruthy();
    expect(composer().value).toBe("");
    expect(screen.getByTestId("entity-interview-retry")).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" } });
    await expectReturnedStatus(0, 502);

    // «Erneut versuchen» re-sends the failed body exactly: the chip's label
    // and its act, never the composer's (empty) draft.
    const retryAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(retryAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" } })(path, init));
    fireEvent.click(screen.getByTestId("entity-interview-retry"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenLastCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" },
      }),
    );
    await expectReturnedStatus(1, 200);
  });

  it("an unparseable chip answer wears its own sentence, without the composer clause", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "extraction-failed", detail: "unparseable" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: catalogText(de, "knowledge.interview.fillAll"), act: "fill-all" } })(path, init));
    renderPanel();
    await readySession();

    fireEvent.click(screen.getByTestId("entity-interview-fill-all"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(failure.textContent).not.toContain("Dein Text ist noch im Eingabefeld.");
    expect(within(failure).getByText(catalogText(de, "knowledge.interview.failedExtractionChip"))).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: catalogText(de, "knowledge.interview.fillAll"), act: "fill-all" } });
    await expectReturnedStatus(0, 502);
  });
});

describe("hiding is not ending", () => {
  it("the close button hides the panel and never closes the session", async () => {
    const { onClose } = renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-close"));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.POST).not.toHaveBeenCalled();
  });
});

describe("the conversation outlives the panel's hide", () => {
  it("a reply landing while hidden is there on reopen, and a reopened turn still thinks", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const first = deferred<TurnAnswer>();
    const strictFirst = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SESSION_ID } },
      body: { text: "Es stammt aus dem Labor von Lin." },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictFirst(path, init);
      return first.promise;
    });
    const { show } = renderPanel();
    await readySession();

    // Half one: the turn is released while the panel is hidden. Reopening
    // shows the answer and a free composer — not a turn that looks running.
    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));
    show(undefined);
    expect(screen.queryByTestId("entity-interview")).toBeNull();

    detail = sessionDetail({
      proposal: proposal({ name: "Resonanz-Transponder LC-89" }),
      turns: [
        turn({ seq: 1, role: "user", text: "Es stammt aus dem Labor von Lin." }),
        turn({ seq: 2, text: "Notiert." }),
      ],
    });
    const reads = sessionReads();
    first.settle(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()));
    // The settle's own refetch is the marker that the reply landed — and the
    // panel is still hidden while it does.
    await waitFor(() => expect(sessionReads()).toBeGreaterThan(reads));
    expect(screen.queryByTestId("entity-interview")).toBeNull();

    show(SESSION_ID);
    await waitFor(() => expect(composerField().disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    await waitFor(() =>
      expect(screen.getByTestId("entity-interview-transcript").textContent).toContain("Notiert."),
    );

    // Half two: reopened before its release, the turn still runs and the
    // panel must not look idle. The save waits for the same answer.
    const second = deferred<TurnAnswer>();
    const strictSecond = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SESSION_ID } },
      body: { text: "Noch ein Detail." },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictSecond(path, init);
      return second.promise;
    });
    fireEvent.change(composer(), { target: { value: "Noch ein Detail." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    show(undefined);
    expect(screen.queryByTestId("entity-interview")).toBeNull();

    show(SESSION_ID);
    expect(screen.getByText(catalogText(de, "knowledge.interview.thinking"))).toBeTruthy();
    expect(composerField().disabled).toBe(true);
    expect((screen.getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(true);

    // The settle's refetch is the transcript's own truth: the reply stands
    // there, not merely as the mutation's answer.
    detail = sessionDetail({
      proposal: proposal({ name: "Resonanz-Transponder LC-89" }),
      turns: [
        turn({ seq: 1, role: "user", text: "Es stammt aus dem Labor von Lin." }),
        turn({ seq: 2, text: "Notiert." }),
        turn({ seq: 3, role: "user", text: "Noch ein Detail." }),
        turn({ seq: 4, text: "Notiert, noch ein Detail." }),
      ],
    });
    second.settle(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback({ seq: 4 })));
    await waitFor(() => expect(composerField().disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    await waitFor(() =>
      expect(screen.getByTestId("entity-interview-transcript").textContent).toContain(
        "Notiert, noch ein Detail.",
      ),
    );
  });

  it("a turn that fails while hidden keeps its face and the sent text", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const failureAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } });
    let fail: (value: typeof failureAnswer) => void = () => {};
    const held = new Promise<typeof failureAnswer>((resolve) => {
      fail = resolve;
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictReply(failureAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } })(path, init);
      return held;
    });
    const { show } = renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    show(undefined);
    fail(failureAnswer);

    show(SESSION_ID);
    const failure = await screen.findByTestId("entity-interview-failure");
    expect(failure.textContent).toContain(catalogText(de, "knowledge.interview.failedProvider"));
    expect(composer().value).toBe("Es stammt aus dem Labor von Lin.");
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const refused = await (api.POST.mock.results[0]?.value as Promise<typeof failureAnswer>);
    expect(refused).toBe(failureAnswer);
    expect(refused.response.status).toBe(502);

    // «Erneut versuchen» re-sends the body the hidden turn failed with.
    const retryAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(retryAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } })(path, init));
    fireEvent.click(screen.getByTestId("entity-interview-retry"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenLastCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: "Es stammt aus dem Labor von Lin." },
      }),
    );
    await expectReturnedStatus(1, 200);
  });

  it("an unsent draft survives hiding", async () => {
    const { show } = renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Ein Name für später." } });
    show(undefined);
    show(SESSION_ID);

    await waitFor(() => expect(composer().value).toBe("Ein Name für später."));
  });

  it("each interview keeps its own draft and failure across a switch", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(
      readsById(sessionDetail({ id: SECOND_ID, entity_type: "location" })),
    );
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Bleibt hier." } })(path, init));
    const { show } = renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Bleibt hier." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByTestId("entity-interview-failure");
    expect(composer().value).toBe("Bleibt hier.");
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Bleibt hier." } });
    await expectReturnedStatus(0, 502);

    // The other interview starts clean: nothing of A's failure or text.
    show(SECOND_ID);
    await readySession();
    expect(screen.queryByTestId("entity-interview-failure")).toBeNull();
    expect(composer().value).toBe("");

    // The first one still holds its own failure and the text it was sent with.
    show(SESSION_ID);
    await readySession();
    await screen.findByTestId("entity-interview-failure");
    expect(composer().value).toBe("Bleibt hier.");
  });

  it("an unsent draft is each interview's own across a switch", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(
      readsById(sessionDetail({ id: SECOND_ID, entity_type: "location" })),
    );
    const { show } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Ein Name für später." } });

    show(SECOND_ID);
    await readySession();
    expect(composer().value).toBe("");
    fireEvent.change(composer(), { target: { value: "Für B." } });

    show(SESSION_ID);
    await readySession();
    expect(composer().value).toBe("Ein Name für später.");

    show(SECOND_ID);
    await readySession();
    expect(composer().value).toBe("Für B.");
  });

  it("a hidden session's 404 waits for the panel to be shown again", async () => {
    const { show, onSelectSession } = renderPanel();
    await readySession();
    const sessionReads = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/chat/sessions/{session_id}").length;
    const before = sessionReads();

    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions") {
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }));
      }
      return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 404, { detail: { code: "not-found", detail: "no such session" } }));
    });

    show(undefined);
    void queryClient.invalidateQueries({ queryKey: ["chat", "session", SESSION_ID] });
    await waitFor(() => expect(sessionReads()).toBeGreaterThan(before));
    await waitFor(() =>
      expect(queryClient.getQueryState(["chat", "session", SESSION_ID])?.status).toBe("error"),
    );
    // The hidden read must not take the writer to the chooser behind their back.
    expect(onSelectSession).not.toHaveBeenCalled();

    show(SESSION_ID);
    await waitFor(() => expect(onSelectSession).toHaveBeenCalledWith("new"));
  });

  it("a turn's 404 that lands while hidden does not open the chooser", async () => {
    let fail: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 404>>) => void = () => {};
    const held = new Promise((resolve) => {
      fail = resolve;
    });
    const strictHeld = strictReply(
      reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }),
      { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictHeld(path, init);
      return held;
    });
    const { show, onSelectSession } = renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));
    show(undefined);

    // The session vanished mid-turn: the settle refetch answers the same 404
    // the read would, and neither may open the panel behind the writer.
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions") {
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }));
      }
      return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 404, { detail: { code: "not-found", detail: "no such session" } }));
    });
    fail(reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }));
    await waitFor(() =>
      expect(queryClient.getQueryState(["chat", "session", SESSION_ID])?.status).toBe("error"),
    );
    expect(onSelectSession).not.toHaveBeenCalled();

    show(SESSION_ID);
    await waitFor(() => expect(onSelectSession).toHaveBeenCalledWith("new"));
  });
});

describe("a turn belongs to the session it was sent for", () => {
  /** The interview the writer moves on to: nothing of A's may appear in it. */
  function secondSession(): AssistantSession {
    return sessionDetail({
      id: SECOND_ID,
      entity_type: "location",
      proposal: proposal({ name: "Forschungsstation" }),
    });
  }

  it("a reply for the interview the writer left leaves this one quiet", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(readsById(secondSession()));
    let release: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 200>>) => void = () => {};
    const held = new Promise((resolve) => {
      release = resolve;
    });
    const strictHeld = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SESSION_ID } },
      body: { text: "Es stammt aus dem Labor von Lin." },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictHeld(path, init);
      return held;
    });

    const { show } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    // The writer moves on while A's answer is still on its way: A's turn is
    // no reason for B to look busy or to keep B's composer closed.
    show(SECOND_ID);
    await readySession();
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    expect(composerField().disabled).toBe(false);

    fireEvent.change(composer(), { target: { value: "Gehört zu B." } });
    const reads = sessionReads();
    detail = sessionDetail({
      proposal: proposal({ name: "Resonanz-Transponder LC-89" }),
      turns: [
        turn({ seq: 1, role: "user", text: "Es stammt aus dem Labor von Lin." }),
        turn({ seq: 2, text: "Notiert." }),
      ],
    });
    release(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()));
    // The settle invalidates the family; B's own read is the anchor.
    await waitFor(() => expect(sessionReads()).toBeGreaterThan(reads));

    // A's answer is A's: it neither reaches B's transcript nor its composer.
    expect(composer().value).toBe("Gehört zu B.");
    expect(screen.getByTestId("entity-interview-transcript").textContent).not.toContain("Notiert.");

    // The interview the writer left kept its own answer: its transcript holds
    // the reply, its composer is empty and no failure stands.
    show(SESSION_ID);
    await readySession();
    expect(composer().value).toBe("");
    expect(screen.queryByTestId("entity-interview-failure")).toBeNull();
    await waitFor(() =>
      expect(screen.getByTestId("entity-interview-transcript").textContent).toContain("Notiert."),
    );
  });

  it("a failure of the interview the writer left shows no face here", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(readsById(secondSession()));
    let fail: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 502>>) => void = () => {};
    const held = new Promise((resolve) => {
      fail = resolve;
    });
    const strictHeld = strictReply(
      reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } }),
      { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictHeld(path, init);
      return held;
    });

    const { show } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    show(SECOND_ID);
    await readySession();
    const reads = sessionReads();
    fail(reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } }));
    await waitFor(() => expect(sessionReads()).toBeGreaterThan(reads));

    // A's failure (and A's failed body) never land in B: no face, and no
    // retry that would send A's text through B's session.
    expect(screen.queryByTestId("entity-interview-failure")).toBeNull();
    expect(screen.queryByTestId("entity-interview-retry")).toBeNull();
  });

  it("a 404 of the interview the writer left does not open the chooser here", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(readsById(secondSession()));
    let fail: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 404>>) => void = () => {};
    const held = new Promise((resolve) => {
      fail = resolve;
    });
    const strictHeld = strictReply(
      reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }),
      { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictHeld(path, init);
      return held;
    });

    const { show, onSelectSession } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    show(SECOND_ID);
    await readySession();
    const reads = sessionReads();
    fail(reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }));
    await waitFor(() => expect(sessionReads()).toBeGreaterThan(reads));

    // A vanished; B did not. The chooser is not B's answer.
    expect(onSelectSession).not.toHaveBeenCalled();
    expect(screen.getByTestId("entity-interview-proposal").textContent).toContain("Forschungsstation");
  });

  it("an answer still out marks its own interview when the writer returns to it", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const second = secondSession();
    api.GET.mockImplementation(readsById(second));
    let releaseA: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 200>>) => void = () => {};
    let releaseB: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 200>>) => void = () => {};
    const heldA = new Promise((resolve) => {
      releaseA = resolve;
    });
    const heldB = new Promise((resolve) => {
      releaseB = resolve;
    });
    const strictA = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SESSION_ID } },
      body: { text: "Es stammt aus dem Labor von Lin." },
    });
    const strictB = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SECOND_ID } },
      body: { text: "Gehört zu B." },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictA(path, init);
      return heldA;
    }).mockImplementationOnce((path: string, init?: unknown) => {
      strictB(path, init);
      return heldB;
    });

    const { show } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    // A's answer is still out; the writer answers B meanwhile.
    show(SECOND_ID);
    await readySession();
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    fireEvent.change(composer(), { target: { value: "Gehört zu B." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    // Back in A before its answer lands: A's own turn still runs, whoever
    // was sent after it. Its composer, save door and end button wait.
    show(SESSION_ID);
    await readySession();
    expect(screen.getByText(catalogText(de, "knowledge.interview.thinking"))).toBeTruthy();
    expect(composerField().disabled).toBe(true);
    expect((screen.getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("entity-interview-end") as HTMLButtonElement).disabled).toBe(true);

    detail = sessionDetail({
      proposal: proposal({ name: "Resonanz-Transponder LC-89" }),
      turns: [
        turn({ seq: 1, role: "user", text: "Es stammt aus dem Labor von Lin." }),
        turn({ seq: 2, text: "Notiert." }),
      ],
    });
    releaseA(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()));
    await waitFor(() => expect(composerField().disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    await waitFor(() =>
      expect(screen.getByTestId("entity-interview-transcript").textContent).toContain("Notiert."),
    );

    // A's settle leaves B alone: B's own turn is still out.
    show(SECOND_ID);
    await readySession();
    expect(screen.getByText(catalogText(de, "knowledge.interview.thinking"))).toBeTruthy();
    expect(composerField().disabled).toBe(true);

    second.turns = [
      turn({ seq: 1, role: "user", text: "Gehört zu B." }),
      turn({ seq: 2, text: "Notiert." }),
    ];
    releaseB(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()));
    await waitFor(() => expect(composerField().disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    // B's own answer landed in B's transcript, exactly as A's did in A's:
    // the release is the refetch's truth, not just the mutation's promise.
    await waitFor(() =>
      expect(screen.getByTestId("entity-interview-transcript").textContent).toContain("Notiert."),
    );

    // The count cannot leak: after both answers landed, both are idle.
    show(SESSION_ID);
    await readySession();
    expect(screen.queryByText(catalogText(de, "knowledge.interview.thinking"))).toBeNull();
    expect(composerField().disabled).toBe(false);
  });

  it("a failure of the interview the writer left is there when they return", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const second = secondSession();
    api.GET.mockImplementation(readsById(second));
    const failureAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } });
    const sent = "Es stammt aus dem Labor von Lin.";
    const strictA = strictReply(failureAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: sent } });
    let releaseA: (value: typeof failureAnswer) => void = () => {};
    const heldA = new Promise<typeof failureAnswer>((resolve) => {
      releaseA = resolve;
    });
    const strictB = strictReply(
      reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "offline" } }),
      { params: { path: { session_id: SECOND_ID } }, body: { text: "Gehört zu B." } },
    );
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictA(path, init);
      return heldA;
    }).mockImplementation((path: string, init?: unknown) => {
      strictB(path, init);
      return new Promise<never>(() => {});
    });

    const { show } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: sent } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    // The writer moves on; B holds a draft of its own.
    show(SECOND_ID);
    await readySession();
    fireEvent.change(composer(), { target: { value: "Gehört zu B." } });

    // A fails while B is shown: nothing of it lands in B.
    releaseA(failureAnswer);
    await waitFor(() => expect(composer().value).toBe("Gehört zu B."));
    expect(screen.queryByTestId("entity-interview-failure")).toBeNull();
    expect(screen.queryByTestId("entity-interview-retry")).toBeNull();

    // Back in A: its own failure, its own text — the switch did not erase the
    // turn that failed while the writer was away.
    show(SESSION_ID);
    await readySession();
    const failure = await screen.findByTestId("entity-interview-failure");
    expect(failure.textContent).toContain(catalogText(de, "knowledge.interview.failedProvider"));
    expect(composer().value).toBe(sent);
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: sent } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const failed = await (api.POST.mock.results[0]?.value as Promise<typeof failureAnswer>);
    expect(failed).toBe(failureAnswer);
    expect(failed.response.status).toBe(502);

    // «Erneut versuchen» sends A's body to A, not to the interview shown
    // when the turn failed.
    const retryAnswer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(retryAnswer, { params: { path: { session_id: SESSION_ID } }, body: { text: sent } })(path, init));
    fireEvent.click(screen.getByTestId("entity-interview-retry"));
    await waitFor(() =>
      expect(api.POST).toHaveBeenLastCalledWith("/api/chat/sessions/{session_id}/turns", {
        params: { path: { session_id: SESSION_ID } },
        body: { text: sent },
      }),
    );
    await expectReturnedStatus(1, 200);
  });

  it("a 404 of the interview the writer returned to sends it to the chooser", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const second = secondSession();
    api.GET.mockImplementation(readsById(second));
    let releaseA: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/turns", 404>>) => void = () => {};
    const heldA = new Promise((resolve) => {
      releaseA = resolve;
    });
    const strictA = strictReply(
      reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }),
      { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } },
    );
    const strictB = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SECOND_ID } },
      body: { text: "Gehört zu B." },
    });
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictA(path, init);
      return heldA;
    }).mockImplementation((path: string, init?: unknown) => {
      strictB(path, init);
      return new Promise<never>(() => {});
    });

    const { show, onSelectSession } = renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    show(SECOND_ID);
    await readySession();
    fireEvent.change(composer(), { target: { value: "Gehört zu B." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByText(catalogText(de, "knowledge.interview.thinking"));

    // A vanished while the writer was in B; back in A, its own failure is
    // the one that hands this panel back to the chooser.
    show(SESSION_ID);
    await readySession();
    releaseA(reply.post("/api/chat/sessions/{session_id}/turns", 404, { detail: { code: "not-found", detail: "no such session" } }));
    await waitFor(() => expect(onSelectSession).toHaveBeenCalledWith("new"));
  });

  it("a close of the other interview reports nothing here, while this one still does", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.GET.mockImplementation(readsById(secondSession()));
    const closeAnswer = reply.post("/api/chat/sessions/{session_id}/close", 500, undefined);
    const strictCloseA = strictReply(closeAnswer, { params: { path: { session_id: SESSION_ID } } });
    const strictCloseB = strictReply(closeAnswer, { params: { path: { session_id: SECOND_ID } } });
    const strictTurn = strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
      params: { path: { session_id: SECOND_ID } },
    });
    let closes = 0;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/chat/sessions/{session_id}/close") {
        const strict = closes === 0 ? strictCloseA : strictCloseB;
        closes += 1;
        return Promise.resolve(strict(path, init));
      }
      return Promise.resolve(strictTurn(path, init));
    });
    const { show } = renderPanel();
    await readySession();
    fireEvent.click(screen.getByTestId("entity-interview-end"));
    await screen.findByText(catalogText(de, "knowledge.interview.endFailed"));
    await expectReturnedStatus(0, 500);

    // A's failed close is A's; B's footer owes no explanation for it.
    show(SECOND_ID);
    await readySession();
    expect(screen.queryByText(catalogText(de, "knowledge.interview.endFailed"))).toBeNull();

    // B's own failed close still names itself.
    fireEvent.click(screen.getByTestId("entity-interview-end"));
    await screen.findByText(catalogText(de, "knowledge.interview.endFailed"));
    await expectReturnedStatus(1, 500);
  });
});

describe("showing the panel asks its session read again", () => {
  it("a session hidden for a while is read again when the panel is shown", async () => {
    const { show } = renderPanel();
    await readySession();
    const before = sessionReads();

    show(undefined);
    show(SESSION_ID);

    await waitFor(() => expect(sessionReads()).toBe(before + 1));
  });

  it("the chooser has no session to ask for", async () => {
    const { show } = renderPanel();
    await readySession();
    const before = sessionReads();

    show(undefined);
    show(null);
    await screen.findByTestId("entity-interview-type-object");

    expect(sessionReads()).toBe(before);
  });
});

describe("the wire's refusals find their own face", () => {
  it("a session closed elsewhere answers 409 and becomes the ended face", async () => {
    const closed = { ...detail, closed_at: "2026-11-24T14:30:00Z" };
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 409, { detail: { code: "session-closed", detail: "the interview ended" } });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const delivered = strictReply(answer, {
        params: { path: { session_id: SESSION_ID } },
        body: { text: "Noch eine Antwort." },
      })(path, init);
      detail = closed;
      return delivered;
    });
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));
    expect(screen.queryByPlaceholderText(catalogText(de, "knowledge.interview.placeholder"))).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  });

  it("a stale suggestion wears its own face, offers no retry and refetches the session", async () => {
    detail = sessionDetail({
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "pending" })],
    });
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 422, { detail: { code: "suggestion-mismatch", detail: "there is no pending suggestion to accept" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "", act: "accept-suggestion" } })(path, init));
    renderPanel();
    await screen.findByTestId("entity-interview-suggestion");
    const reads = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/chat/sessions/{session_id}").length;
    const before = reads();

    // The other tab settled it first: the next read carries the settled state,
    // so the panel must show that rather than re-send the stale acceptance.
    detail = sessionDetail({
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "accepted" })],
    });
    fireEvent.click(screen.getByTestId("entity-interview-suggestion-accept"));

    await screen.findByText(catalogText(de, "knowledge.interview.failure.suggestion-mismatch"));
    expect(screen.queryByTestId("entity-interview-retry")).toBeNull();
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    await waitFor(() => expect(screen.queryByTestId("entity-interview-suggestion")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "", act: "accept-suggestion" } });
    await expectReturnedStatus(0, 422);
  });

  it("a missing model names the settings door beside the retry", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-unavailable", detail: "no serving tier for chat.ask" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(within(failure).getByText(catalogText(de, "knowledge.interview.failedUnavailable"))).toBeTruthy();
    const door = screen.getByTestId("entity-interview-settings-door");
    expect(door.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(door.textContent).toBe(catalogText(de, "knowledge.interview.settingsDoor"));
    // The model may be there by the time the writer returns: the retry stands.
    expect(screen.getByTestId("entity-interview-retry")).toBeTruthy();
    expect(screen.queryByTestId("entity-interview-prompt-door")).toBeNull();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 502);
  });

  it("a turn refused for a missing model keeps its code and shows the notice", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 409, { detail: { code: "llm-not-configured" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(within(failure).getByText(catalogText(de, "errors.llmNotConfigured"))).toBeTruthy();
    // The code stayed `llm-not-configured` — not the generic provider face.
    expect(within(failure).queryByText(catalogText(de, "knowledge.interview.failedProvider"))).toBeNull();
    const link = within(failure).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(screen.getByTestId("entity-interview-retry")).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 409);
  });

  it("a turn refused for the switched-off AI keeps its code and shows the notice", async () => {
    // The user's own switch answers the coded 409; the panel speaks the
    // mapped sentence, not the generic provider face, beside the AI rules
    // door and the retry.
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 409, { detail: { code: "ai-disabled" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(within(failure).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    expect(within(failure).queryByText(catalogText(de, "knowledge.interview.failedProvider"))).toBeNull();
    const link = within(failure).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(screen.getByTestId("entity-interview-retry")).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 409);
  });

  it("a refused prompt opens the prompt editor and offers no retry", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "prompt-refused", detail: "the override renders no text" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    const failure = await screen.findByTestId("entity-interview-failure");
    expect(within(failure).getByText(catalogText(de, "knowledge.interview.failedPrompt"))).toBeTruthy();
    const door = screen.getByTestId("entity-interview-prompt-door");
    expect(door.getAttribute("href")).toBe("/settings/prompts");
    expect(door.textContent).toBe(catalogText(de, "knowledge.interview.promptDoor"));
    // Sending the same body again cannot repair the prompt.
    expect(screen.queryByTestId("entity-interview-retry")).toBeNull();
    expect(screen.queryByTestId("entity-interview-settings-door")).toBeNull();
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 502);
  });

  it("a provider-error refusal keeps the generic copy, the text and the retry", async () => {
    // The turn lane's 502 codes are a closed set (provider-error among
    // them); the rate-limited code this test once sent is one the lane
    // never answers with — a provider call failure wears provider-error.
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-error", detail: "the provider asked us to wait" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();

    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));

    const failure = await screen.findByTestId("entity-interview-failure");
    // A code the panel names wears the generic sentence without a raw-code
    // chip beside it, and never the wire's English detail.
    expect(within(failure).getByText(catalogText(de, "knowledge.interview.failedProvider"))).toBeTruthy();
    expect(within(failure).queryByText("provider-error")).toBeNull();
    expect(failure.textContent).not.toContain("the provider asked us to wait");
    expect(screen.getByTestId("entity-interview-retry")).toBeTruthy();
    expect(composer().value).toBe("Noch eine Antwort.");
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 502);
  });

  it("a missing session hands the panel back to the chooser", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions") {
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: sessions }));
      }
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 404, { detail: { code: "not-found", detail: "no such session" } }));
      }
      throw new Error(`unexpected GET: ${path}`);
    });
    const { onSelectSession } = renderPanel();
    await waitFor(() => expect(onSelectSession).toHaveBeenCalledWith("new"));
  });
});

describe("ending makes it read-only", () => {
  it("removes the composer, keeps the proposal and closes the session", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const closed = { ...detail, closed_at: "2026-11-24T14:30:00Z" };
    const closeAnswer = reply.post("/api/chat/sessions/{session_id}/close", 200, closed);
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const delivered = strictReply(closeAnswer, {
        params: { path: { session_id: SESSION_ID } },
      })(path, init);
      detail = closed;
      return delivered;
    });
    renderPanel();
    await readySession();

    fireEvent.click(screen.getByTestId("entity-interview-end"));

    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));
    expect(screen.queryByPlaceholderText(catalogText(de, "knowledge.interview.placeholder"))).toBeNull();
    expect(screen.getByTestId("entity-interview-proposal").textContent).toContain("Resonanz-Transponder LC-89");
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/close", {
      params: { path: { session_id: SESSION_ID } },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof closeAnswer>);
    expect(delivered).toBe(closeAnswer);
    expect(delivered.response.status).toBe(200);
  });

  it("a failed close reports beside the footer and leaves the action standing", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const refusedClose = reply.post("/api/chat/sessions/{session_id}/close", 500, undefined);
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(refusedClose, { params: { path: { session_id: SESSION_ID } } })(path, init),
    );
    renderPanel();
    await readySession();
    const end = screen.getByTestId("entity-interview-end") as HTMLButtonElement;
    fireEvent.click(end);

    await screen.findByText(catalogText(de, "knowledge.interview.endFailed"));
    expect(end.disabled).toBe(false);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const refusedDelivered = await (api.POST.mock.results[0]?.value as Promise<typeof refusedClose>);
    expect(refusedDelivered).toBe(refusedClose);
    expect(refusedDelivered.response.status).toBe(500);

    const closed = { ...detail, closed_at: "2026-11-24T14:30:00Z" };
    const closeAnswer = reply.post("/api/chat/sessions/{session_id}/close", 200, closed);
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      const delivered = strictReply(closeAnswer, {
        params: { path: { session_id: SESSION_ID } },
      })(path, init);
      detail = closed;
      return delivered;
    });
    fireEvent.click(end);
    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));
    expect(screen.queryByText(catalogText(de, "knowledge.interview.endFailed"))).toBeNull();
    expect(api.POST.mock.results[1]?.type).toBe("return");
    const closeDelivered = await (api.POST.mock.results[1]?.value as Promise<typeof closeAnswer>);
    expect(closeDelivered).toBe(closeAnswer);
    expect(closeDelivered.response.status).toBe(200);
  });
});

describe("the proposal becomes an entity", () => {
  it("the save door is enabled only by a ready proposal and hands the prefill over", async () => {
    detail = sessionDetail({ proposal: proposal({ name: null }) });
    const { onSave } = renderPanel();
    await readySession();

    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(save.textContent).toBe(catalogText(de, "knowledge.interview.saveAsEntity"));

    // The proposal gains its name: the door opens and maps the whole draft.
    detail = sessionDetail({
      proposal: proposal({
        name: "Resonanz-Transponder LC-89",
        aliases: ["LC-89"],
        tags: ["Technologie"],
        content: "Ein Relais.",
        suggested: { aliases: ["LC-89"], tags: ["Technologie"], content: true },
        relations: [{ target: "Forschungsstation", type: "related_to", note: "", suggested: true }],
      }),
    });
    await queryClient.invalidateQueries({ queryKey: ["chat", "session", SESSION_ID] });
    await waitFor(() => expect((screen.getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId("entity-interview-save"));

    expect(onSave).toHaveBeenCalledWith({
      name: "Resonanz-Transponder LC-89",
      type: "object",
      aliases: ["LC-89"],
      tags: ["Technologie"],
      content: "Ein Relais.",
      suggested: { aliases: ["LC-89"], tags: ["Technologie"], content: true },
      relations: [
        { target: "Forschungsstation", relation_type: "related_to", note: undefined, suggested: true },
      ],
    });
  });

  it("the save waits for the running turn", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 200, readback());
    const strictTurn = strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } });
    let release: (value: typeof answer) => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictTurn(path, init);
      return new Promise((resolve) => { release = resolve; });
    });
    renderPanel();
    await readySession();

    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    expect(save.disabled).toBe(false);

    // A turn is in flight: the proposal can still change under the save, so
    // the door waits until the landing answer has settled.
    fireEvent.change(composer(), { target: { value: "Es stammt aus dem Labor von Lin." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await waitFor(() => expect(save.disabled).toBe(true));

    release(answer);
    await waitFor(() => expect(save.disabled).toBe(false));
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Es stammt aus dem Labor von Lin." } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(200);
  });

  it("an ended interview keeps the proposal savable", async () => {
    detail = sessionDetail({
      closed_at: "2026-11-24T14:30:00Z",
      proposal: proposal({ name: "Resonanz-Transponder LC-89" }),
    });
    renderPanel();
    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));

    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    expect(save.disabled).toBe(false);
    expect(screen.getByTestId("entity-interview-new")).toBeTruthy();
    expect(screen.queryByTestId("entity-interview-end")).toBeNull();
  });

  it("an ended interview offers no write beside the save", async () => {
    detail = sessionDetail({
      closed_at: "2026-11-24T14:30:00Z",
      proposal: proposal({
        name: "Resonanz-Transponder LC-89",
        tags: ["Technologie"],
        suggested: { aliases: [], tags: ["Technologie"], content: false },
      }),
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "pending" })],
    });
    renderPanel();
    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));

    // The transcript is read-only: every action that would write or edit is
    // disabled, while the save door and «Neues Interview» stay open.
    for (const action of ["accept", "edit", "reject"]) {
      const button = screen.getByTestId(
        `entity-interview-suggestion-${action}`,
      ) as HTMLButtonElement;
      expect(button.disabled).toBe(true);
    }
    const drop = screen.getByTestId("entity-interview-drop-suggestions") as HTMLButtonElement;
    expect(drop.disabled).toBe(true);
    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    expect(save.disabled).toBe(false);
    expect(screen.getByTestId("entity-interview-new")).toBeTruthy();
  });
});

describe("the door is shut for the interview the handover saved", () => {
  it("stays shut until the interview is ended, then the ended face re-livens it", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/chat/sessions/{session_id}/close") {
        detail = { ...detail, closed_at: "2026-11-24T14:30:00Z" };
        return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 200, detail), {
          params: { path: { session_id: SESSION_ID } },
        })(path, init));
      }
      return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/turns", 200, readback()), {
        params: { path: { session_id: SESSION_ID } },
      })(path, init));
    });
    const onEnded = vi.fn();
    renderPanel(SESSION_ID, { handedOver: true, onEnded });
    await readySession();

    // The proposal became a row: the door the writer would press again is shut
    // while the interview still stands, and the page hears nothing yet.
    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(onEnded).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("entity-interview-end"));
    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));
    // The design's residue: an ended interview's proposal stays savable, and
    // the ended face tells the page the handover's mark is spent.
    expect(save.disabled).toBe(false);
    expect(onEnded).toHaveBeenCalledWith(SESSION_ID);
  });

  it("stays shut when the same interview is hidden and reopened", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const { show } = renderPanel(SESSION_ID, { handedOver: true });
    await readySession();
    expect((screen.getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(true);

    // Hiding never closes the session; the page keeps its mark, so reopening
    // the same interview finds the door still shut.
    show(undefined);
    show(SESSION_ID);
    await readySession();
    expect((screen.getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(true);
  });

  it("a door shut while it holds focus hands focus to «Interview beenden»", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    const { show } = renderPanel(SESSION_ID, { handedOver: false });
    await readySession();
    const save = screen.getByTestId("entity-interview-save") as HTMLButtonElement;
    save.focus();
    expect(document.activeElement).toBe(save);

    show(SESSION_ID, true);

    // The door is a dead control now: the one live action beside the banner
    // takes the focus instead of letting it fall to the body.
    const end = screen.getByTestId("entity-interview-end");
    await waitFor(() => expect(document.activeElement).toBe(end));
    expect((save as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("the transcript stamps its turns in the app's language", () => {
  it("asks Intl for the chosen catalogue, never for the browser's", async () => {
    // A browser in English must not decide a French app's clock. The host's
    // default locale would hide that in a unit test, so the stamp is read at
    // Intl's door: the formatter it builds must name the app's language.
    const real = Intl.DateTimeFormat;
    const asked: Array<{ locale: string; options?: Intl.DateTimeFormatOptions }> = [];
    const spy = vi.spyOn(Intl, "DateTimeFormat").mockImplementation(function (
      this: unknown,
      locale?: Intl.LocalesArgument,
      options?: Intl.DateTimeFormatOptions,
    ) {
      asked.push(options === undefined ? { locale: String(locale) } : { locale: String(locale), options });
      return new real(locale, options);
    } as unknown as typeof Intl.DateTimeFormat);
    try {
      vi.stubGlobal("navigator", { language: "en-US", languages: ["en-US"] });
      applyLocale("fr");
      detail = sessionDetail({
        turns: [
          turn({
            seq: 1,
            role: "user",
            text: "Bonjour.",
            created_at: "2026-11-24T14:02:00Z",
          }),
        ],
      });
      renderPanel();
      await readySession();

      const stamp = asked.find(
        (call) => call.options?.hour === "2-digit" && call.options?.minute === "2-digit",
      );
      expect(stamp?.locale).toBe("fr");
    } finally {
      spy.mockRestore();
    }
  });
});

describe("the scrollable regions stay on the keyboard", () => {
  it("the proposal's bounded body is a focusable scroll region", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89" }) });
    renderPanel();
    await readySession();

    // The disclosure body scrolls inside the card. Its tabIndex keeps the
    // scroll container itself in the tab ring; no widget role is invented.
    const body = screen.getByTestId("entity-interview-proposal-body");
    expect(body.getAttribute("role")).toBeNull();
    expect(body.getAttribute("aria-label")).toBeNull();
    expect(body.tabIndex).toBe(0);
    body.focus();
    expect(document.activeElement).toBe(body);
  });

  it("the transcript is one named log scroll region that takes focus", async () => {
    detail = sessionDetail({
      turns: [
        turn({ seq: 1, role: "user", text: catalogText(de, "knowledge.interview.noIdea"), act: "no-idea" }),
        turn({ seq: 2, text: "Notiert." }),
      ],
    });
    renderPanel();
    await readySession();

    // The scroll container is the live region: one role="log", one name, and
    // no nested duplicate wrapper around it.
    const transcript = screen.getByTestId("entity-interview-transcript");
    const log = screen.getByRole("log", { name: catalogText(de, "knowledge.interview.transcriptAria") });
    expect(log).toBe(transcript);
    expect(log.tabIndex).toBe(0);
    expect(screen.getAllByRole("log")).toHaveLength(1);
    log.focus();
    expect(document.activeElement).toBe(log);
  });
});

describe("every interview target clears the 24px floor (#1398)", () => {
  // jsdom lays nothing out: the box is the class contract, as the toast's
  // own test reads it (WCAG 2.2 §2.5.8, #1398). The assertion is sizing-only:
  // max(24px, 1.5rem) keeps 24 CSS px even at a root font size below 16px,
  // where a bare rem minimum would shrink under the floor, and equivalent
  // centering layouts stay welcome — the rendered E2E measurement proves
  // the size where it visits. Glyph and text sizes stay; only the hit
  // area grew.
  const BLOCKIFYING = ["inline-flex", "flex", "inline-grid", "grid", "inline-block", "block"];
  function expectFloor(element: HTMLElement, inline = false) {
    const classes = element.className.split(/\s+/);
    expect(classes).toEqual(expect.arrayContaining(["min-h-[max(24px,1.5rem)]"]));
    // An anchor is an inline box: min-height is inert until a display
    // utility blockifies it, so the doors pin a blockifying display too.
    // Any equivalent qualifies; the sizing token stays the contract.
    if (inline) expect(classes.some((c) => BLOCKIFYING.includes(c))).toBe(true);
  }

  it("the composer chips carry the floor", async () => {
    renderPanel();
    await readySession();
    expectFloor(screen.getByTestId("entity-interview-no-idea") as HTMLElement);
    expectFloor(screen.getByTestId("entity-interview-fill-all") as HTMLElement);
  });

  it("the suggestion row's three actions carry the floor", async () => {
    detail = sessionDetail({
      turns: [turn({ seq: 1, suggestion: "Ein Vorschlag.", suggestion_state: "pending" })],
    });
    renderPanel();
    await screen.findByTestId("entity-interview-suggestion");
    for (const action of ["accept", "edit", "reject"]) {
      expectFloor(screen.getByTestId(`entity-interview-suggestion-${action}`) as HTMLElement);
    }
  });

  it("the failure face's retry and settings door carry the floor", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "provider-unavailable", detail: "no serving tier" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByTestId("entity-interview-failure");
    expectFloor(screen.getByTestId("entity-interview-retry") as HTMLElement);
    expectFloor(screen.getByTestId("entity-interview-settings-door") as HTMLElement, true);
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 502);
  });

  it("the ai-setup door carries the floor", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 409, { detail: { code: "llm-not-configured" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByTestId("entity-interview-failure");
    expectFloor(screen.getByTestId("entity-interview-ai-setup") as HTMLElement, true);
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 409);
  });

  it("the prompt door carries the floor", async () => {
    const answer = reply.post("/api/chat/sessions/{session_id}/turns", 502, { detail: { code: "prompt-refused", detail: "the override renders no text" } });
    api.POST.mockImplementationOnce(async (path: string, init?: unknown) => strictReply(answer, { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } })(path, init));
    renderPanel();
    await readySession();
    fireEvent.change(composer(), { target: { value: "Noch eine Antwort." } });
    fireEvent.click(screen.getByTestId("entity-interview-send"));
    await screen.findByTestId("entity-interview-failure");
    expectFloor(screen.getByTestId("entity-interview-prompt-door") as HTMLElement, true);
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/turns", { params: { path: { session_id: SESSION_ID } }, body: { text: "Noch eine Antwort." } });
    await expectReturnedStatus(0, 502);
  });

  it("«Vorschläge verwerfen» and a session row's open button carry the floor", async () => {
    detail = sessionDetail({ proposal: proposal({ name: "Resonanz-Transponder LC-89", name_suggested: true }) });
    renderPanel();
    await readySession();
    expectFloor(screen.getByTestId("entity-interview-drop-suggestions") as HTMLElement);

    fireEvent.click(screen.getByTestId("entity-interview-sessions"));
    const list = await screen.findByTestId("entity-interview-list");
    expectFloor(within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.resume") }) as HTMLElement);
  });

  it("the manual path carries the floor guarantee", async () => {
    // Already ~25px by construction (text-meta line plus py-1); the floor
    // class pins the guarantee without changing the quiet text-button layout.
    renderPanel(null);
    expectFloor(screen.getByTestId("entity-interview-manual") as HTMLElement);
  });
});
