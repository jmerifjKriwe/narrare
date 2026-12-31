// @vitest-environment jsdom
/**
 * The proposals panel (contract 2.2, Task 3) — the right inspector column's
 * section: pending hunks with base over replacement, decided badges, the
 * stale face with only discard/regenerate, the empty hint, and the
 * flush-first gate every mutation answers to (nothing is sent on an
 * unsaved document; an accept hands its scene to the page).
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: heavy editor-adjacent surface; see SceneEditor.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { ProposalHunkRead, ProposalRead, Scene } from "@shell/lib/api/client";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { ProposalsPanel } from "./ProposalsPanel";

const api = apiMock();

/** The visible word every per-hunk action's accessible name starts with
 *  (WCAG 2.5.3 label in name), as a prefix matcher. */
function actionPrefix(action: "accept" | "discard"): RegExp {
  const word =
    action === "accept"
      ? catalogText(de, "writing.workspace.proposals.accept")
      : catalogText(de, "writing.workspace.proposals.discard");
  return new RegExp(`^${word}`);
}

const LIST_PATH = "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals";
const ACCEPT_PATH =
  "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept";
const DISCARD_HUNK_PATH =
  "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/discard";
const DISCARD_PROPOSAL_PATH =
  "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/discard";

function hunkRow(overrides: Partial<ProposalHunkRead> = {}): ProposalHunkRead {
  return {
    id: "h1",
    proposal_id: "p1",
    ordinal: 0,
    base_start: 0,
    base_end: 18,
    replacement: "ein Hauptrelais",
    quote: "ein Schutzrelais",
    prefix: "",
    suffix: "",
    status: "pending",
    decided_at: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

function proposalRow(overrides: Partial<ProposalRead> = {}): ProposalRead {
  return {
    id: "p1",
    novel_id: "n1",
    scene_id: "s1",
    kind: "rewrite",
    status: "pending",
    body_version: "v1",
    base_passage: "ein Schutzrelais, einmal",
    base_start: 0,
    instruction: null,
    prompt_version: "prompt-1",
    schema_version: "schema-1",
    model_config_hash: "hash-1",
    job_id: null,
    run_id: null,
    source_version_id: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    hunks: [hunkRow()],
    ...overrides,
  };
}

function sceneRow(overrides: Partial<Scene> = {}): Scene {
  return {
    id: "s1",
    chapter_id: "c1",
    title: "Szene",
    body: "ein Hauptrelais, einmal",
    setting: null,
    story_time: null,
    position: 0,
    word_count: 3,
    body_version: "v2",
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

/** The three list answers the panel merges, mutable per test. */
let listsByStatus: Record<string, ProposalRead[]>;

function serveLists(): void {
  api.GET.mockImplementation(async (path: string, init?: { params?: { query?: { status?: string } } }) => {
    if (path === LIST_PATH) {
      const status = init?.params?.query?.status ?? "pending";
      return reply.get(LIST_PATH, 200, listsByStatus[status] ?? []);
    }
    throw new Error(`unexpected GET: ${path}`);
  });
}

function renderPanel(props: {
  flushGate?: () => Promise<string | null>;
  onSceneAccepted?: (scene: Scene) => void;
} = {}) {
  return render(
    <QueryClientProvider client={queryClient}>
      <ProposalsPanel
        novelId="n1"
        sceneId="s1"
        flushGate={props.flushGate ?? (async () => "v1")}
        {...(props.onSceneAccepted !== undefined
          ? { onSceneAccepted: props.onSceneAccepted }
          : {})}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  listsByStatus = { pending: [], partially_applied: [], stale: [] };
  serveLists();
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the proposals panel faces", () => {
  it("stands on the empty hint while nothing pends", async () => {
    renderPanel();
    expect(screen.getByRole("heading", { name: catalogText(de, "writing.workspace.proposals.title") })).toBeTruthy();
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.emptyHint")),
    ).toBeTruthy();
    expect(screen.queryAllByTestId("proposal-hunk-card")).toHaveLength(0);
  });

  it("draws base over replacement per pending hunk, badges for the decided — no accept-all", async () => {
    listsByStatus.pending = [
      proposalRow({
        hunks: [
          hunkRow(),
          hunkRow({
            id: "h2",
            ordinal: 1,
            status: "accepted",
            decided_at: "2026-12-01T11:00:00Z",
            quote: "zwei",
            replacement: "drei",
          }),
        ],
      }),
    ];
    renderPanel();
    const cards = await screen.findAllByTestId("proposal-hunk-card");
    expect(cards).toHaveLength(2);
    // Base struck over replacement on the pending card, with its two doors.
    expect(cards[0]!.textContent).toContain("ein Schutzrelais");
    expect(cards[0]!.textContent).toContain("ein Hauptrelais");
    expect(
      within(cards[0]!).getByRole("button", {
        name: t("writing.workspace.proposals.acceptHunk", {
          number: 1,
          proposal: 1,
          excerpt: "ein Schutzrelais",
        }),
      }),
    ).toBeTruthy();
    expect(
      within(cards[0]!).getByRole("button", {
        name: t("writing.workspace.proposals.discardHunk", {
          number: 1,
          proposal: 1,
          excerpt: "ein Schutzrelais",
        }),
      }),
    ).toBeTruthy();
    // The decided hunk wears its badge and offers no second decision.
    expect(
      within(cards[1]!).getByText(catalogText(de, "writing.workspace.proposals.hunkAccepted")),
    ).toBeTruthy();
    expect(
      within(cards[1]!).queryByRole("button", { name: actionPrefix("accept") }),
    ).toBeNull();
    // Exactly-once is per hunk: one accept door on the whole panel, never all.
    expect(screen.getAllByTestId("proposal-hunk-accept")).toHaveLength(1);
  });

  it("names each per-hunk action after its own hunk and proposal, not all alike", async () => {
    // Past the 40-code-point cut, with an astral character exactly at the
    // boundary: a UTF-16 slice would split the emoji into a lone surrogate.
    const longQuote = `${"a".repeat(39)}😀𝔛`;
    const longExcerpt = `${"a".repeat(39)}😀…`;
    const sharedQuote = "ein Schutzrelais";
    const cases = [
      // The excerpt-shaping branches.
      { proposal: 1, number: 1, hunk: hunkRow({ id: "h1", ordinal: 0, quote: sharedQuote }), excerpt: sharedQuote },
      { proposal: 1, number: 2, hunk: hunkRow({ id: "h2", ordinal: 1, quote: "der zweite Absatz" }), excerpt: "der zweite Absatz" },
      { proposal: 1, number: 3, hunk: hunkRow({ id: "h3", ordinal: 2, quote: longQuote }), excerpt: longExcerpt },
      { proposal: 1, number: 4, hunk: hunkRow({ id: "h4", ordinal: 3, quote: "ein  Schutzrelais\n\nmit\tTabs" }), excerpt: "ein Schutzrelais mit Tabs" },
      { proposal: 1, number: 5, hunk: hunkRow({ id: "h5", ordinal: 4, quote: "", replacement: "ein neuer Satz" }), excerpt: "ein neuer Satz" },
      // Neither quote nor replacement has readable text: numbers only.
      { proposal: 1, number: 6, hunk: hunkRow({ id: "h6", ordinal: 5, quote: "   ", replacement: "\n\t" }), excerpt: "" },
      // The second proposal shares the first hunk's quote and ordinal: only
      // the proposal number keeps the names apart.
      { proposal: 2, number: 1, hunk: hunkRow({ id: "h7", ordinal: 0, quote: sharedQuote }), excerpt: sharedQuote },
    ];
    listsByStatus.pending = [
      proposalRow({ id: "p1", hunks: cases.slice(0, 6).map((entry) => entry.hunk) }),
      proposalRow({
        id: "p2",
        created_at: "2026-12-01T11:00:00Z",
        hunks: cases.slice(6).map((entry) => entry.hunk),
      }),
    ];
    renderPanel();
    await screen.findAllByTestId("proposal-hunk-card");
    for (const [action, word] of [
      ["accept", catalogText(de, "writing.workspace.proposals.accept")],
      ["discard", catalogText(de, "writing.workspace.proposals.discard")],
    ] as const) {
      const buttons = screen.getAllByTestId(`proposal-hunk-${action}`);
      expect(buttons).toHaveLength(cases.length);
      const names = buttons.map((button) => button.getAttribute("aria-label") ?? "");
      // Pairwise distinct: identical names anywhere fail here.
      expect(new Set(names).size).toBe(names.length);
      names.forEach((name, index) => {
        const entry = cases[index]!;
        // Every label branch: excerpt, or numbers only.
        expect(name).toBe(
          entry.excerpt === ""
            ? t(
                action === "accept"
                  ? "writing.workspace.proposals.acceptHunkNoText"
                  : "writing.workspace.proposals.discardHunkNoText",
                { number: entry.number, proposal: entry.proposal },
              )
            : t(
                action === "accept"
                  ? "writing.workspace.proposals.acceptHunk"
                  : "writing.workspace.proposals.discardHunk",
                { number: entry.number, proposal: entry.proposal, excerpt: entry.excerpt },
              ),
        );
        // Label in name: the visible word still opens the accessible name.
        expect(name.startsWith(word)).toBe(true);
      });
    }
    const acceptNames = screen
      .getAllByTestId("proposal-hunk-accept")
      .map((button) => button.getAttribute("aria-label") ?? "");
    // The cut keeps exactly the first 40 code points and never the 41st.
    expect(acceptNames[2]).toContain(longExcerpt);
    expect(acceptNames[2]).not.toContain("𝔛");
    // Whitespace runs read as single spaces, never the raw newline.
    expect(acceptNames[3]).toContain("ein Schutzrelais mit Tabs");
    expect(acceptNames[3]).not.toContain("\n");
    expect(acceptNames[3]).not.toContain("  ");
    // The same hunk in a second proposal gets a second name.
    expect(acceptNames[6]).toContain(sharedQuote);
    expect(acceptNames[6]).not.toBe(acceptNames[0]);
    // A textless hunk still names its hunk and proposal.
    expect(acceptNames[5]).toBe(
      t("writing.workspace.proposals.acceptHunkNoText", { number: 6, proposal: 1 }),
    );
  });

  it("the stale face names the moved scene and offers only discard/regenerate", async () => {
    listsByStatus.stale = [proposalRow({ status: "stale" })];
    renderPanel();
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.staleBody")),
    ).toBeTruthy();
    expect(screen.queryByTestId("proposal-hunk-accept")).toBeNull();
    // Per-hunk discard stays offered on the stale card (it writes no scene
    // text); only Accept is stamp-refused and hidden.
    const card = screen.getByTestId("proposal-hunk-card");
    expect(within(card).getByTestId("proposal-hunk-discard")).toBeTruthy();
    expect(screen.getByTestId("proposal-regenerate")).toBeTruthy();
    expect(screen.getByTestId("proposal-discard")).toBeTruthy();
  });
});

describe("the flush-first gate", () => {
  it("accept flushes before the POST and hands the scene to the page", async () => {
    listsByStatus.pending = [proposalRow()];
    const order: string[] = [];
    const accepted = sceneRow();
    const strictAccept = strictReply(reply.post(ACCEPT_PATH, 200, accepted), { params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1", hunk_id: "h1" } } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      order.push("post");
      return strictAccept(path, init);
    });
    const onSceneAccepted = vi.fn();
    renderPanel({
      flushGate: async () => {
        order.push("flush");
        return "v1";
      },
      onSceneAccepted,
    });
    const card = await screen.findByTestId("proposal-hunk-card");
    fireEvent.click(within(card).getByTestId("proposal-hunk-accept"));
    await waitFor(() => expect(onSceneAccepted).toHaveBeenCalledWith(accepted));
    expect(order).toEqual(["flush", "post"]);
    expect(api.POST).toHaveBeenCalledWith(ACCEPT_PATH, {
      params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1", hunk_id: "h1" } },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
  });

  it("a refused flush sends nothing and names the save", async () => {
    listsByStatus.pending = [proposalRow()];
    let posts = 0;
    api.POST.mockImplementation(async () => {
      posts += 1;
      throw new Error("must not be sent");
    });
    renderPanel({ flushGate: async () => null });
    const card = await screen.findByTestId("proposal-hunk-card");
    fireEvent.click(within(card).getByTestId("proposal-hunk-accept"));
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.errorFlush")),
    ).toBeTruthy();
    expect(posts).toBe(0);
  });

  it("an already-decided refusal refreshes the panel onto its notice", async () => {
    listsByStatus.pending = [proposalRow()];
    api.POST.mockImplementation(strictReply(reply.post(DISCARD_HUNK_PATH, 409, { detail: { code: "hunk_already_decided", proposal_id: "p1", hunk_id: "h1" } }), { params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1", hunk_id: "h1" } } }));
    renderPanel({ flushGate: async () => "v1" });
    const card = await screen.findByTestId("proposal-hunk-card");
    fireEvent.click(within(card).getByTestId("proposal-hunk-discard"));
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.errorAlreadyDecided")),
    ).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith(DISCARD_HUNK_PATH, {
      params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1", hunk_id: "h1" } },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });
});

describe("regenerate — create first, discard the stale row on success only", () => {
  it("creates over the stored base before discarding the stale proposal", async () => {
    listsByStatus.stale = [proposalRow({ status: "stale" })];
    const order: string[] = [];
    const strictCreate = strictReply(reply.post(LIST_PATH, 201, { proposal: proposalRow({ id: "p2" }) }), { params: { path: { novel_id: "n1", scene_id: "s1" } }, body: { passage: "ein Schutzrelais, einmal", expected_version: "v1" } });
    const strictDiscard = strictReply(reply.post(DISCARD_PROPOSAL_PATH, 200, proposalRow({ status: "discarded" })), { params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1" } } });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === LIST_PATH) {
        order.push("create");
        return strictCreate(path, init);
      }
      if (path === DISCARD_PROPOSAL_PATH) {
        order.push("discard");
        return strictDiscard(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    renderPanel();
    fireEvent.click(await screen.findByTestId("proposal-regenerate"));
    await waitFor(() => expect(order).toEqual(["create", "discard"]));
    expect(api.POST).toHaveBeenCalledWith(LIST_PATH, {
      params: { path: { novel_id: "n1", scene_id: "s1" } },
      body: { passage: "ein Schutzrelais, einmal", expected_version: "v1" },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(201);
    expect(api.POST.mock.results[1]?.type).toBe("return");
    expect(
      (api.POST.mock.results[1]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
  });

  it("a refused create keeps the stale card standing and discards nothing", async () => {
    listsByStatus.stale = [proposalRow({ status: "stale" })];
    let discards = 0;
    const strictCreate = strictReply(reply.post(LIST_PATH, 409, { detail: "selection does not match the scene exactly once" }), { params: { path: { novel_id: "n1", scene_id: "s1" } }, body: { passage: "ein Schutzrelais, einmal", expected_version: "v1" } });
    const strictDiscard = strictReply(
      reply.post(DISCARD_PROPOSAL_PATH, 200, proposalRow({ status: "discarded" })),
      { params: { path: { novel_id: "n1", scene_id: "s1", proposal_id: "p1" } } },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === DISCARD_PROPOSAL_PATH) {
        discards += 1;
        return strictDiscard(path, init);
      }
      return strictCreate(path, init);
    });
    renderPanel();
    fireEvent.click(await screen.findByTestId("proposal-regenerate"));
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.errorSelection")),
    ).toBeTruthy();
    // The stale card itself survives the refused create — nothing was lost
    // by asking, and the row was never discarded.
    expect(screen.getByTestId("proposal-stale")).toBeTruthy();
    expect(discards).toBe(0);
    expect(api.POST).toHaveBeenCalledWith(LIST_PATH, {
      params: { path: { novel_id: "n1", scene_id: "s1" } },
      body: { passage: "ein Schutzrelais, einmal", expected_version: "v1" },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });

  it("offers no regenerate once a hunk was accepted — the base can no longer resolve", async () => {
    listsByStatus.stale = [
      proposalRow({
        status: "stale",
        hunks: [
          hunkRow({ status: "accepted", decided_at: "2026-12-01T11:00:00Z" }),
          hunkRow({ id: "h2", ordinal: 1 }),
        ],
      }),
    ];
    renderPanel();
    expect(await screen.findByTestId("proposal-stale")).toBeTruthy();
    expect(screen.queryByTestId("proposal-regenerate")).toBeNull();
    expect(screen.getByTestId("proposal-discard")).toBeTruthy();
  });
});
