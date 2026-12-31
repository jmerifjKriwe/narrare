// @vitest-environment jsdom
/**
 * The knowledge dock face (W5 Tasks 1/2) — the findings queue, the entity
 * chips and the extraction's suggestion review, all on the real API seam
 * (the shell's query hooks, the client mocked at its module boundary per
 * house pattern): the lists render the rows the server files, the review
 * decisions mutate with an honest pending face and name their refusal,
 * both triggers ride the 202 job lane with their honest busy until the
 * settle's refetch lands, and an empty queue reads as empty — never as an
 * outage. The entity chips are the novel's real rows, typed by the
 * contract's vocabulary; each is a door that opens the lore graph with the
 * row selected (Task 3 wired it). The #866/#867 interims are retired.
 *
 * The concurrency and lane pins (the PR #913 fixes): two review decisions
 * in flight keep BOTH cards' busy faces — the shared mutation observer
 * names only the last call, so the dock keeps its own per-row truth — and
 * a refusal names its own card alone. The job lanes live at module scope
 * keyed by novel: a dock closed mid-job resumes its busy face on reopen,
 * and a dead poll's click RESUMES the poll instead of enqueueing a second
 * job over work the server may still be running (a settled failure clears
 * the lane — only then is the next click a fresh enqueue — and so does a
 * poll that answered 404: the job row itself is gone, destroyed under the
 * session, and no resume can ever answer a dead id; 5xx and a dead wire
 * keep the resume, for the job may still live). Every test
 * that starts a job therefore settles its lane before ending, so the
 * module map hands the next test a clean novel.
 *
 * The face speaks du-tone in all three catalogs — each locale its own
 * copy, never a German fallback.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
  useSearch,
} from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

const operationsOverride = vi.hoisted(() => ({
  titleKey: null as string | null,
  purposeKey: null as string | null,
  limitsKey: null as string | null,
}));

vi.mock("@shell/lib/operations", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/operations")>();
  return {
    ...actual,
    operationById: (id: Parameters<typeof actual.operationById>[0]) => {
      const row = actual.operationById(id);
      return {
        ...row,
        titleKey: operationsOverride.titleKey ?? row.titleKey,
        purposeKey: operationsOverride.purposeKey ?? row.purposeKey,
        limitsKey: operationsOverride.limitsKey ?? row.limitsKey,
      };
    },
  };
});

import type {
  Accept,
  Chapter,
  Entity,
  Finding,
  Job,
  Run,
  RunDetail,
  Suggestion,
} from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";
import type { Catalog } from "@shell/lib/generated/catalogs";
import { formatNumber } from "@shell/lib/format";
import { t } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr, merged } from "@shell/lib/test/catalogs";

import { KnowledgeDock } from "./KnowledgeDock";

const api = apiMock();

// The full-suite run spawns one worker per file on a four-core box; the
// job poll's one-second beat needs a budget that survives the load (the
// workspace page test's own allowance).
configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";

function checkIsDisabled(trigger: HTMLElement): boolean {
  return trigger.getAttribute("aria-disabled") === "true";
}

/** The accessible description a browser computes from the markup the face
 *  emits: aria-describedby referenced text, or aria-description. */
function accessibleDescription(element: HTMLElement): string {
  const ids = (element.getAttribute("aria-describedby") ?? "")
    .split(/\s+/)
    .filter(Boolean);
  if (ids.length > 0) {
    return ids
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ")
      .trim();
  }
  return (element.getAttribute("aria-description") ?? "").trim();
}


/** The job ids the dock asked through `GET /api/jobs/{job_id}` — the
 *  poll's own record, so a test can pin which job an alert watches. */
function polledJobIds(): string[] {
  return api.GET.mock.calls
    .filter(([path]) => path === "/api/jobs/{job_id}")
    .map(([, init]) =>
      String((init as { params?: { path?: { job_id?: string } } } | undefined)?.params?.path?.job_id),
    );
}

/** How many times one GET path was read — the refetch's count. */
function reads(path: string): number {
  return api.GET.mock.calls.filter(([called]) => called === path).length;
}

/** The status a write mock answered at `index`, asserting it returned (not threw). */
async function returnedStatus(mock: typeof api.POST, index = 0): Promise<number> {
  const result = mock.mock.results[index];
  expect(result?.type).toBe("return");
  return ((await result!.value) as { response: Response }).response.status;
}

function findingRow(overrides: Partial<Finding> = {}): Finding {
  return {
    id: "f1",
    novel_id: NOVEL_ID,
    summary: "Stationsbezeichnung uneinheitlich",
    detail: "Die Bezeichnung schwankt zwischen „Forschungsstation 7“ und „Station 9“.",
    status: "pending",
    run_id: null,
    // The dock ignores the evidence list this wave: the card's face is unchanged.
    evidence: [],
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const F2 = findingRow({
  id: "f2",
  summary: "Atemluft-Wert widerspricht sich",
  detail: null,
});

function entityRow(overrides: Partial<Entity> = {}): Entity {
  return {
    id: "e1",
    novel_id: NOVEL_ID,
    name: "ARIA",
    type: "character",
    aliases: [],
    tags: [],
    content: "",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
    scope: overrides.scope ?? "volume",
  };
}

const E2 = entityRow({ id: "e2", name: "Horizon Station", type: "location" });

function suggestionRow(overrides: Partial<Suggestion> = {}): Suggestion {
  return {
    id: "s1",
    novel_id: NOVEL_ID,
    chapter_id: "c2",
    name: "Dr. Maya Chen",
    type: "character",
    description: "Chefingenieurin der Tiefraum-Mission.",
    relations: [{ target_name: "Horizon Station", relation_type: "located_in" }],
    status: "pending",
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const S2 = suggestionRow({
  id: "s2",
  name: "Resonanz-Transmitter",
  type: "object",
  description: null,
  relations: [],
});

function chapterRow(overrides: Partial<Chapter> = {}): Chapter {
  return {
    id: "c1",
    novel_id: NOVEL_ID,
    position: 0,
    title: "Die Frequenz",
    scene_count: 1,
    word_count: 4120,
    target_words: null,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-10T10:00:00Z",
    ...overrides,
  };
}

// The last-written chapter — the shell's dock fallback rule picks it.
const CH2 = chapterRow({
  id: "c2",
  position: 1,
  title: "Nevada Echoes",
  updated_at: "2026-11-18T10:00:00Z",
});

type AnalysisPlan = components["schemas"]["AnalysisPlanRead"];

const CHECK_DIGEST = "c".repeat(64);
const EXTRACT_DIGEST = "e".repeat(64);
const FRESH_DIGEST = "f".repeat(64);

function planRow(overrides: Partial<AnalysisPlan> = {}): AnalysisPlan {
  const analysis = overrides.analysis ?? "knowledge.check-consistency";
  return {
    analysis,
    planned_calls: 1,
    max_calls: 4,
    answer_retries: 1,
    job_attempts: 2,
    estimated_cost_usd: 0,
    segments: [
      {
        chapter_id: CH2.id,
        position: CH2.position,
        title: CH2.title,
        start: 0,
        end: 4000,
        chars: 4000,
        call: 0,
      },
    ],
    plan_digest: analysis === "knowledge.extract-entities" ? EXTRACT_DIGEST : CHECK_DIGEST,
    ...overrides,
  };
}

function jobRow(status: string, kind = "consistency", error: string | null = null): Job {
  return { id: "j1", kind, status, progress: null, result: null, error };
}

/** One run row in the contract-2.1 list shape (test_runs.py's seed). */
function runRow(overrides: Partial<Run> = {}): Run {
  return {
    id: "r1",
    analysis: "knowledge.check-consistency",
    novel_id: NOVEL_ID,
    job_id: "j1",
    status: "done",
    prompt_key: "knowledge.check-consistency",
    prompt_version: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
    schema_version: "findings-v1",
    provider_kind: "openai",
    model: "gpt-5-mini",
    model_revision: null,
    outcome: { findings: 2, run_id: "r1" },
    sources_count: 2,
    findings_count: 2,
    usage: {
      calls: 2,
      errors: 1,
      input_tokens: 1550,
      output_tokens: 310,
      cost_usd: 0.0042,
      latency_ms: 424,
    },
    created_at: "2026-12-15T09:41:00Z",
    ...overrides,
  };
}

const EXTRACT_RUN = runRow({
  id: "r2",
  analysis: "knowledge.extract-entities",
  prompt_key: "knowledge.extract-entities",
  outcome: { suggestions: 3, truncated: false, run_id: "r2" },
  sources_count: 1,
  findings_count: 0,
  created_at: "2026-12-14T18:02:00Z",
});

/** The pre-model run: no job status, no counted figures — honest nulls. */
const DETERMINISTIC_RUN = runRow({
  id: "r3",
  status: null,
  outcome: { findings: 0, run_id: "r3" },
  sources_count: 0,
  findings_count: 0,
  usage: {
    calls: 0,
    errors: 0,
    input_tokens: null,
    output_tokens: null,
    cost_usd: null,
    latency_ms: null,
  },
  created_at: "2026-12-14T11:15:00Z",
});

function checkDetail(): RunDetail {
  return {
    ...runRow(),
    sources: [
      {
        scene_id: "7f3a1111-2222-3333-4444-555555555555",
        content_hash: "9e1c2222222222222222222222222222222222222222222222222222222222222222",
        char_count: 12480,
      },
    ],
    findings: [{ id: "f1", summary: "Stationsbezeichnung uneinheitlich", status: "pending" }],
  };
}

function extractDetail(): RunDetail {
  return {
    ...EXTRACT_RUN,
    sources: [
      {
        scene_id: "7f3a1111-2222-3333-4444-555555555555",
        content_hash: "9e1c2222222222222222222222222222222222222222222222222222222222222222",
        char_count: 12480,
      },
    ],
    findings: [],
  };
}

function deterministicDetail(): RunDetail {
  return { ...DETERMINISTIC_RUN, sources: [], findings: [] };
}

/** The detail behind a finding card's door: a run the list never shows. */
function doorDetail(): RunDetail {
 return {
    ...checkDetail(),
    id: "r-door",
    outcome: { findings: 1, run_id: "r-door" },
  };
}

/** The face under the workspace route's own param — the harness mirrors
 *  the generated table's composition: the dock is a child of the
 *  workspace route, and the face reads the novel from the parent. A graph
 *  route stub stands at the real graph path so the chip's door (Task 3)
 *  lands somewhere observable: it shows the `entity` param it was handed. */
const harnessRoot = createRootRoute({ component: () => <Outlet /> });

function GraphTarget() {
  const { entity } = useSearch({ from: "/novels/$novelId/knowledge/graph" });
  return <div data-testid="graph-target">{entity ?? "none"}</div>;
}

async function renderDock(novelId: string = NOVEL_ID) {
  const workspace = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId",
    component: () => <Outlet />,
  });
  const dock = createRoute({
    getParentRoute: () => workspace,
    path: "knowledge",
    component: () => <KnowledgeDock />,
  });
  const graph = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId/knowledge/graph",
    validateSearch: (search: Record<string, unknown>): { entity?: string } =>
      typeof search.entity === "string" && search.entity !== "" ? { entity: search.entity } : {},
    component: GraphTarget,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([workspace.addChildren([dock]), graph]),
    history: createMemoryHistory({ initialEntries: [`/novels/${novelId}/knowledge`] }),
  });
  await router.load();
  const availabilityBefore = availabilityReads();
  const face = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(availabilityReads()).toBeGreaterThan(availabilityBefore));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  // The unmount handle: the job-lane tests close the dock mid-job and
  // reopen it, pinning that the lane outlives the mount that started it.
  return Object.assign(face, { router });
}

/** The answers the mock serves; the tests mutate them to model the
 *  server's rows after a review decision or a finished job. */
let queue: Finding[];
let entities: Entity[];
let suggestions: Suggestion[];
let chapters: Chapter[];
/** The job answer the mock serves; the tests advance it down the lane. */
let jobStatus: string;
let jobKind: string;
let jobError: string | null;
/** The runs the mock serves for the history section, newest first. */
let runs: Run[];
/** The detail answers by run id; an absent id answers 404, like the server. */
let runDetails: Record<string, RunDetail>;
/** The list outage switch: the history read fails while the rest stands. */
let runsFail: boolean;
/** The plan previews the mock serves; tests mutate them for multi-call flows. */
let checkPlan: AnalysisPlan;
let extractPlan: AnalysisPlan;
/** The scrollIntoView spy the runs describe installs per test. */
let scrollIntoViewSpy = vi.fn();

/** The base GET answer: every read the face makes, from the mutable
 *  state. A test driving one query by hand wraps this — the other faces
 *  keep their quiet answers, so one outage names itself alone. */
function baseGet(path: string, init?: unknown) {
  if (path === "/api/knowledge/novels/{novel_id}/findings") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/findings", 200, queue));
  }
  if (path === "/api/knowledge/novels/{novel_id}/entities") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, entities));
  }
  if (path === "/api/knowledge/novels/{novel_id}/suggestions") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/suggestions", 200, suggestions));
  }
  if (path === "/api/writing/novels/{novel_id}/chapters") {
    return Promise.resolve(reply.get("/api/writing/novels/{novel_id}/chapters", 200, chapters));
  }
  if (path === "/api/jobs/{job_id}") {
    return Promise.resolve(reply.get("/api/jobs/{job_id}", 200, jobRow(jobStatus, jobKind, jobError)));
  }
  if (path === "/api/knowledge/consistency/{novel_id}/plan") {
    return Promise.resolve(reply.get("/api/knowledge/consistency/{novel_id}/plan", 200, checkPlan));
  }
  if (path === "/api/knowledge/extraction/{novel_id}/plan") {
    return Promise.resolve(reply.get("/api/knowledge/extraction/{novel_id}/plan", 200, extractPlan));
  }
  if (path === "/api/knowledge/novels/{novel_id}/runs") {
    if (runsFail) {
      return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/runs", 500, undefined));
    }
    const analysis = (
      init as
        | { params?: { query?: { analysis?: string | null } } }
        | undefined
    )?.params?.query?.analysis;
    const rows = analysis ? runs.filter((run) => run.analysis === analysis) : runs;
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/runs", 200, rows));
  }
  if (path === "/api/operations/{operation_id}/availability") {
    return Promise.resolve(
      reply.get(
        "/api/operations/{operation_id}/availability",
        200,
        availabilityRow(),
      ),
    );
  }
  if (path === "/api/knowledge/runs/{run_id}") {
    const runId = (
      init as { params?: { path?: { run_id?: string } } } | undefined
    )?.params?.path?.run_id;
    const detail = runId ? runDetails[runId] : undefined;
    if (detail === undefined) {
      return Promise.resolve(
        reply.get("/api/knowledge/runs/{run_id}", 404, { detail: "run not found" }),
      );
    }
    return Promise.resolve(reply.get("/api/knowledge/runs/{run_id}", 200, detail));
  }
  throw new Error(`unexpected GET: ${path}`);
}

/** The job ids the mock hands out — one fresh id per enqueue, the
 *  server's own shape: a second job is a new row, never the settled one
 *  again (the client's query cache would serve the old answer and never
 *  ask). */
let jobSeq = 0;

function basePost(path: string, init?: unknown) {
  if (path === "/api/knowledge/consistency/{novel_id}") {
    jobSeq += 1;
    return Promise.resolve(strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 202, { job_id: `j${jobSeq}` }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: checkPlan.plan_digest } })(path, init));
  }
  if (path === "/api/knowledge/extraction/{novel_id}") {
    jobSeq += 1;
    return Promise.resolve(strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 202, { job_id: `j${jobSeq}` }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: extractPlan.segments[0]!.chapter_id, plan_digest: extractPlan.plan_digest } })(path, init));
  }
  if (path === "/api/knowledge/findings/{finding_id}/acknowledge") {
    return Promise.resolve(strictReply(reply.post("/api/knowledge/findings/{finding_id}/acknowledge", 200, findingRow({ status: "acknowledged" })), { params: { path: { finding_id: "f1" } }, body: undefined })(path, init));
  }
  if (path === "/api/knowledge/findings/{finding_id}/dismiss") {
    return Promise.resolve(strictReply(reply.post("/api/knowledge/findings/{finding_id}/dismiss", 200, findingRow({ status: "dismissed" })), { params: { path: { finding_id: "f1" } }, body: undefined })(path, init));
  }
  if (path === "/api/knowledge/suggestions/{suggestion_id}/accept") {
    const accepted: Accept = { entity: entityRow({ id: "e-new" }), skipped_relations: [] };
    return Promise.resolve(strictReply(reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 200, accepted), { params: { path: { suggestion_id: "s1" } }, body: undefined })(path, init));
  }
  if (path === "/api/knowledge/suggestions/{suggestion_id}/discard") {
    return Promise.resolve(strictReply(reply.post("/api/knowledge/suggestions/{suggestion_id}/discard", 200, suggestionRow({ status: "discarded" })), { params: { path: { suggestion_id: "s1" } }, body: undefined })(path, init));
  }
  throw new Error(`unexpected POST: ${path}`);
}


const AVAILABILITY_PATH = "/api/operations/{operation_id}/availability";

type AvailabilityAnswer = {
  operation_id: "knowledge.check-consistency";
  state: "ready" | "unavailable" | "forbidden";
  reason: "ai-disabled" | "llm-not-configured" | "key-unavailable" | null;
};

function availabilityRow(
  state: AvailabilityAnswer["state"] = "ready",
  reason: AvailabilityAnswer["reason"] = null,
): AvailabilityAnswer {
  return { operation_id: "knowledge.check-consistency", state, reason };
}

function availabilityRead(state: string, reason: string | null) {
  return reply.get("/api/operations/{operation_id}/availability", 200, {
    operation_id: "knowledge.check-consistency",
    state,
    reason,
  } as AvailabilityAnswer);
}

function availabilityReads(): number {
  return api.GET.mock.calls.filter(([path]) => path === AVAILABILITY_PATH).length;
}

beforeEach(() => {
  operationsOverride.titleKey = null;
  operationsOverride.purposeKey = null;
  operationsOverride.limitsKey = null;
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  queue = [findingRow(), F2];
  entities = [entityRow(), E2];
  suggestions = [];
  chapters = [chapterRow(), CH2];
  jobStatus = "done";
  jobKind = "consistency";
  jobError = null;
  jobSeq = 0;
  runs = [runRow(), EXTRACT_RUN];
  runDetails = {
    r1: checkDetail(),
    r2: extractDetail(),
    r3: deterministicDetail(),
    "r-door": doorDetail(),
  };
  runsFail = false;
  checkPlan = planRow({ analysis: "knowledge.check-consistency" });
  extractPlan = planRow({
    analysis: "knowledge.extract-entities",
    segments: [
      {
        chapter_id: CH2.id,
        position: CH2.position,
        title: CH2.title,
        start: 0,
        end: 4000,
        chars: 4000,
        call: 0,
      },
    ],
  });
  api.GET.mockImplementation(baseGet);
  api.POST.mockImplementation(basePost);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the findings face reads the real queue", () => {
  it("renders the rows the server files — summary, detail, conflict badge, severity rail", async () => {
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText("Stationsbezeichnung uneinheitlich")).toBeTruthy();
    expect(
      within(cards[0]!).getByText("Die Bezeichnung schwankt zwischen „Forschungsstation 7“ und „Station 9“."),
    ).toBeTruthy();
    expect(within(cards[0]!).getByText(catalogText(de, "knowledge.dock.conflict"))).toBeTruthy();
    // The draft's severity shaping: the warning rail and the warning ink.
    // FindingRead carries no severity field — every finding is a
    // consistency conflict, so the draft's conflict tone stands for all.
    expect(cards[0]!.querySelector("[data-severity-rail]")?.className).toContain("bg-warning");
    // A null detail renders no paragraph — never an invented evidence.
    expect(within(cards[1]!).getByText("Atemluft-Wert widerspricht sich")).toBeTruthy();
    expect(within(cards[1]!).queryByText(/schwankt/)).toBeNull();
    // The ask carries the novel and the pending question.
    const call = api.GET.mock.calls.find(([path]) => path === "/api/knowledge/novels/{novel_id}/findings");
    expect(call?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID }, query: { status: "pending" } },
    });
    // The diagnosis header counts the queue in the locale's own plural.
    expect(screen.getByText("2 offene Befunde")).toBeTruthy();
  });

  it("the singular count speaks the one form", async () => {
    queue = [findingRow()];
    await renderDock();
    expect(await screen.findByText("1 offener Befund")).toBeTruthy();
  });

  it("an empty queue reads as empty — the honest face, not an outage", async () => {
    queue = [];
    await renderDock();
    const empty = await screen.findByTestId("knowledge-empty");
    expect(within(empty).getByText(catalogText(de, "knowledge.dock.empty"))).toBeTruthy();
    expect(within(empty).getByText(catalogText(de, "knowledge.dock.emptyNote"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-finding")).toBeNull();
    expect(screen.getByText("0 offene Befunde")).toBeTruthy();
  });

  it("a pending ask shows the loading face, never an invented list", async () => {
    let resolveFindings: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/findings", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/findings") {
        return new Promise((resolve) => {
          resolveFindings = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    expect(await screen.findByText(catalogText(de, "knowledge.dock.loading"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-finding")).toBeNull();
    resolveFindings(reply.get("/api/knowledge/novels/{novel_id}/findings", 200, [findingRow()]));
    expect(await screen.findByTestId("knowledge-finding")).toBeTruthy();
  });

  it("an unavailable queue names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/findings") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/findings", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.loadFailed"))).toBeTruthy();
    queue = [findingRow()];
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.dock.retry") }));
    expect(await screen.findByTestId("knowledge-finding")).toBeTruthy();
  });
});

describe("the two review decisions are real mutations", () => {
  it("acknowledge posts the finding's own door and the queue refetches", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/knowledge/findings/{finding_id}/acknowledge",
          200,
          findingRow({ status: "acknowledged" }),
        ),
        { params: { path: { finding_id: "f1" } } },
      ),
    );
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    // The server consumes the row at the moment the POST lands: the
    // queue the refetch reads already lacks it — no race between the
    // decision and the answer it moves.
    queue = [F2];
    fireEvent.click(within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") }));
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/findings/{finding_id}/acknowledge",
      );
      expect(call?.[1]).toEqual({ params: { path: { finding_id: "f1" } } });
    });
    // The settled decision refetches the queue — the server's truth, not
    // an optimistic removal: the acknowledged row leaves when the answer
    // says it left.
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    expect(screen.getByText("Atemluft-Wert widerspricht sich")).toBeTruthy();
  });

  it("dismiss posts the finding's own door and the queue refetches", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/knowledge/findings/{finding_id}/dismiss",
          200,
          findingRow({ status: "dismissed" }),
        ),
        { params: { path: { finding_id: "f2" } } },
      ),
    );
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    queue = [findingRow()];
    fireEvent.click(within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.dismiss") }));
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/findings/{finding_id}/dismiss",
      );
      expect(call?.[1]).toEqual({ params: { path: { finding_id: "f2" } } });
    });
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    expect(screen.getByText("Stationsbezeichnung uneinheitlich")).toBeTruthy();
  });

  it("a pending decision wears the busy face — its own card alone", async () => {
    let resolveAck: (value: ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/acknowledge", 200>>) => void = () => {};
    const ackReply = strictReply(
      reply.post(
        "/api/knowledge/findings/{finding_id}/acknowledge",
        200,
        findingRow({ status: "acknowledged" }),
      ),
      { params: { path: { finding_id: "f1" } } },
    );
    let pendingAck: ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/acknowledge", 200>> | undefined;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      pendingAck = ackReply(path, init);
      return new Promise((resolve) => {
        resolveAck = resolve;
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    const ack = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    fireEvent.click(ack);
    await waitFor(() => expect((ack as HTMLButtonElement).disabled).toBe(true));
    expect(ack.getAttribute("aria-busy")).toBe("true");
    // The card's OTHER door locks with it — the server consumes the
    // finding once, so a sibling click would race the same row into a 409.
    const ownDismiss = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.dismiss") });
    expect((ownDismiss as HTMLButtonElement).disabled).toBe(true);
    // The sibling card's decisions stay live — one pending ask locks one
    // card, never the whole queue.
    const sibling = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    expect((sibling as HTMLButtonElement).disabled).toBe(false);
    const siblingDismiss = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.dismiss") });
    expect((siblingDismiss as HTMLButtonElement).disabled).toBe(false);
    queue = [F2];
    resolveAck(pendingAck!);
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const settled = await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(settled.response.status).toBe(200);
  });

  it("a pending dismiss locks its card's acknowledge too — the guard is symmetric", async () => {
    let resolveDismiss: (value: ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/dismiss", 200>>) => void = () => {};
    const dismissReply = strictReply(
      reply.post("/api/knowledge/findings/{finding_id}/dismiss", 200, findingRow({ id: "f2", status: "dismissed" })),
      { params: { path: { finding_id: "f2" } }, body: undefined },
    );
    let pendingDismiss: ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/dismiss", 200>> | undefined;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      pendingDismiss = dismissReply(path, init);
      return new Promise((resolve) => {
        resolveDismiss = resolve;
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    const dismiss = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.dismiss") });
    fireEvent.click(dismiss);
    await waitFor(() => expect((dismiss as HTMLButtonElement).disabled).toBe(true));
    expect(dismiss.getAttribute("aria-busy")).toBe("true");
    const ownAck = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    expect((ownAck as HTMLButtonElement).disabled).toBe(true);
    // The busy ink stays on the door whose ask is in flight — the locked
    // sibling is disabled, not busy.
    expect(ownAck.getAttribute("aria-busy")).toBe("false");
    const otherAck = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    expect((otherAck as HTMLButtonElement).disabled).toBe(false);
    queue = [findingRow()];
    resolveDismiss(pendingDismiss!);
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/findings/{finding_id}/dismiss", { params: { path: { finding_id: "f2" } } });
  });

  it("a refused decision names itself on its card and unlocks it again", async () => {
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/knowledge/findings/{finding_id}/acknowledge", 409, { detail: "finding already reviewed" }),
        { params: { path: { finding_id: "f1" } } },
      ),
    );
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    const ack = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    fireEvent.click(ack);
    const alert = await within(cards[0]!).findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.actionFailed"))).toBeTruthy();
    await waitFor(() => expect((ack as HTMLButtonElement).disabled).toBe(false));
    // The 409's refetch keeps the card standing — the queue is the truth.
    expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(2);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]!.value as { response: Response }).response.status,
    ).toBe(409);
  });

  it("two decisions in flight keep both cards busy — the observer's last call repaints neither idle", async () => {
    // Both acks hang, each on its own row: the shared mutation observer
    // holds only the LAST call's variables, so the second click is the
    // trap — the first card must stay busy on the dock's own per-row
    // truth, never on the observer's single slot.
    const answers = new Map<string, (value: ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/acknowledge", 200>> | ReturnType<typeof reply.post<"/api/knowledge/findings/{finding_id}/acknowledge", 409>>) => void>();
    const ackTemplate = reply.post("/api/knowledge/findings/{finding_id}/acknowledge", 200, findingRow({ status: "acknowledged" }));
    api.POST.mockImplementation((path: string, init: { params: { path: { finding_id: string } } }) => {
      if (path !== "/api/knowledge/findings/{finding_id}/acknowledge") throw new Error(`unexpected POST: ${path}`);
      const findingId = init.params.path.finding_id;
      strictReply(ackTemplate, { params: { path: { finding_id: findingId } }, body: undefined })(path, init);
      return new Promise((resolve) => {
        answers.set(findingId, (answer) => resolve(answer));
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-finding");
    const first = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    const second = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") });
    fireEvent.click(first);
    await waitFor(() => expect((first as HTMLButtonElement).disabled).toBe(true));
    fireEvent.click(second);
    await waitFor(() => expect((second as HTMLButtonElement).disabled).toBe(true));
    // BOTH busy faces stand under concurrency: a decision elsewhere never
    // repaints a card idle while its own ask still flies — an unlocked
    // door here would race the same row into a second POST.
    expect((first as HTMLButtonElement).disabled).toBe(true);
    expect(first.getAttribute("aria-busy")).toBe("true");
    expect(second.getAttribute("aria-busy")).toBe("true");
    // The first card's refusal names its own card alone: the sibling
    // keeps its busy face and wears no alert it did not earn.
    answers.get("f1")?.(reply.post("/api/knowledge/findings/{finding_id}/acknowledge", 409, { detail: "finding already reviewed" }));
    const refusal = await within(cards[0]!).findByRole("alert");
    expect(within(refusal).getByText(catalogText(de, "knowledge.dock.actionFailed"))).toBeTruthy();
    expect(within(cards[1]!).queryByRole("alert")).toBeNull();
    expect((second as HTMLButtonElement).disabled).toBe(true);
    expect(second.getAttribute("aria-busy")).toBe("true");
    // The sibling's answer settles its own card; the queue refetches.
    queue = [findingRow()];
    answers.get("f2")?.(reply.post("/api/knowledge/findings/{finding_id}/acknowledge", 200, findingRow({ id: "f2", status: "acknowledged" })));
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    expect(screen.getByText("Stationsbezeichnung uneinheitlich")).toBeTruthy();
  });
});

describe("the consistency trigger rides the job lane honestly", () => {
  it("labels the check control from the operation description", async () => {
    await renderDock();
    const trigger = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.check-consistency.title"),
    });
    expect(trigger.textContent).toContain(catalogText(de, "knowledge.check-consistency.title"));
  });

  it("a changed text reference reaches the check control", async () => {
    const changedTitle = catalogText(de, "knowledge.dock.runs");
    const changedPurpose = catalogText(de, "knowledge.dock.empty");
    const changedLimits = catalogText(de, "knowledge.dock.emptyNote");
    expect(changedTitle).not.toBe(catalogText(de, "knowledge.check-consistency.title"));
    expect(changedPurpose).not.toBe(catalogText(de, "knowledge.check-consistency.purpose"));
    expect(changedLimits).not.toBe(catalogText(de, "knowledge.check-consistency.limits"));
    operationsOverride.titleKey = "knowledge.dock.runs";
    operationsOverride.purposeKey = "knowledge.dock.empty";
    operationsOverride.limitsKey = "knowledge.dock.emptyNote";
    try {
      await renderDock();
      const trigger = await screen.findByRole("button", { name: changedTitle });
      expect(trigger.textContent).toContain(changedTitle);
      expect(accessibleDescription(trigger)).toBe(`${changedPurpose} ${changedLimits}`);
    } finally {
      operationsOverride.titleKey = null;
      operationsOverride.purposeKey = null;
      operationsOverride.limitsKey = null;
    }
  });

  it("describes the check by its purpose and limits", async () => {
    await renderDock();
    const trigger = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.check-consistency.title"),
    });
    const purpose = catalogText(de, "knowledge.check-consistency.purpose");
    const limits = catalogText(de, "knowledge.check-consistency.limits");
    expect(accessibleDescription(trigger)).toBe(`${purpose} ${limits}`);
  });

  it("posts the check, stands busy until the findings refetch, then counts the result", async () => {
    queue = [];
    // The job's answer is the test's to give: the busy face stands while
    // the poll is outstanding, and settles exactly when the lane answers.
    let resolveJob: (value: ReturnType<typeof reply.get<"/api/jobs/{job_id}", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return new Promise((resolve) => {
          resolveJob = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    expect(await screen.findByTestId("knowledge-empty")).toBeTruthy();
    const trigger = screen.getByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    // The check files its finding while the job runs: the queue the
    // settle's refetch reads already carries it (the race-free order —
    // the mutation lands before any awaited answer resolves).
    queue = [findingRow()];
    fireEvent.click(trigger);
    // The 202's job id opens the poll; the busy face stands in the
    // trigger's own place — no invented progress, no fake finding.
    await waitFor(() => {
      const call = api.POST.mock.calls.find(([path]) => path === "/api/knowledge/consistency/{novel_id}");
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { plan_digest: CHECK_DIGEST },
      });
    });
    expect(await screen.findByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeTruthy();
    expect(checkIsDisabled(trigger)).toBe(true);
    expect(screen.queryByTestId("knowledge-finding")).toBeNull();
    // The settled job refetches the queue; the count reads the result.
    resolveJob(reply.get("/api/jobs/{job_id}", 200, jobRow("done")));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull());
    expect(await screen.findByTestId("knowledge-finding")).toBeTruthy();
    expect(screen.getByText("1 offener Befund")).toBeTruthy();
    expect(checkIsDisabled(screen.getByRole("button", {
      name: catalogText(de, "knowledge.check-consistency.title"),
    }))).toBe(false);
    // The poll asked the job's own door.
    expect(api.GET.mock.calls.some(([path]) => path === "/api/jobs/{job_id}")).toBe(true);
  });

  it("a running job keeps the busy face across the poll's beat", async () => {
    jobStatus = "running";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    expect(await screen.findByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeTruthy();
    // The first poll answers running — the busy face holds. The lane's
    // one-second beat asks again; the second answer settles the job.
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([path]) => path === "/api/jobs/{job_id}").length).toBeGreaterThanOrEqual(1),
    );
    expect(screen.getByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeTruthy();
    jobStatus = "done";
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull(), {
      timeout: 5000,
    });
  });

  it("a refused enqueue names itself and keeps the trigger live", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: "setup required" }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeTruthy();
    expect(checkIsDisabled(trigger)).toBe(false);
    expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.calls[0]?.[1]).toEqual({ params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } });
  });

  it("a refused enqueue for a missing model shows the notice and the way to the AI rules", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: { code: "llm-not-configured" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.llmNotConfigured"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(link.className).toContain("min-h-6");
    expect(checkIsDisabled(trigger)).toBe(false);
  });

  it("a refused enqueue for the switched-off AI shows its own notice and the same way", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: { code: "ai-disabled" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(checkIsDisabled(trigger)).toBe(false);
  });

  it("a refused check whose key is lost names the key and offers no link", async () => {
    // The serving profile's key cannot be produced (503 key-unavailable):
    // the sentence is the key's own, and no settings page can remedy it.
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 503, {
          detail: { code: "key-unavailable", detail: "profile key unavailable" },
        }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.keyUnavailable"))).toBeTruthy();
    expect(within(alert).queryByRole("link")).toBeNull();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeNull();
    expect(checkIsDisabled(trigger)).toBe(false);
  });

  it("a lane-busy check explains the queued or running job", async () => {
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeNull();
  });

  it("a lane-busy check clears its alert when the blocking job settles", async () => {
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    // The alert watches the job the 409 named, not a lane of this dock's own.
    expect(polledJobIds()).toContain("j9");

    // The blocking job is watched by its refused id; its settle reloads the
    // queue its result landed in BEFORE the alert leaves — the refused
    // request itself was never accepted. Hold that refetch and prove the
    // order: while it is parked, the alert still stands.
    const findingsPath = "/api/knowledge/novels/{novel_id}/findings";
    const findingsBefore = reads(findingsPath);
    let releaseFindings: (() => void) | null = null;
    let holdFindings = true;
    api.GET.mockImplementation(async (path: string) => {
      if (path === findingsPath && holdFindings) {
        await new Promise<void>((resolve) => {
          releaseFindings = resolve;
        });
      }
      return baseGet(path);
    });
    jobStatus = "done";
    await waitFor(() => expect(reads(findingsPath)).toBe(findingsBefore + 1), { timeout: 5000 });
    expect(screen.queryByRole("alert")).not.toBeNull();
    holdFindings = false;
    releaseFindings!();
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull(), { timeout: 5000 });
    expect(checkIsDisabled(trigger)).toBe(false);
    // One reload, not one per render of the mutation object.
    expect(reads(findingsPath)).toBe(findingsBefore + 1);
  });

  it("a lane-busy check clears when the blocking job's row is gone", async () => {
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    api.GET.mockImplementation(async (path: string, init?: unknown) => {
      const jobId = (init as { params?: { path?: { job_id?: string } } } | undefined)?.params?.path
        ?.job_id;
      if (path === "/api/jobs/{job_id}" && jobId === "j9") {
        return reply.get("/api/jobs/{job_id}", 404, { detail: "job not found" });
      }
      return baseGet(path);
    });
    await renderDock();
    const findingsPath = "/api/knowledge/novels/{novel_id}/findings";
    const findingsBefore = reads(findingsPath);
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    // The job row itself is gone: no resume can ever answer, so the alert
    // leaves and the trigger is live again — and nothing is reloaded,
    // because that job filed no result this dock could show.
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull(), { timeout: 5000 });
    expect(checkIsDisabled(trigger)).toBe(false);
    expect(reads(findingsPath)).toBe(findingsBefore);
  });

  it("a failed job names itself after the settle — the queue still refetches", async () => {
    jobStatus = "failed";
    jobError = "internal exception details";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.checkFailed"))).toBeTruthy();
    expect(within(alert).queryByText(jobError)).toBeNull();
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull();
    // The settled failure cleared the lane — the next click is a fresh
    // enqueue, the retry contract's other half (only a live lane resumes),
    // and the fresh job is a new row the poll asks for and settles.
    jobStatus = "done";
    jobError = null;
    const findingsReads = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/knowledge/novels/{novel_id}/findings")
        .length;
    const before = findingsReads();
    fireEvent.click(trigger);
    await waitFor(() =>
      expect(
        api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
      ).toHaveLength(2),
    );
    // The second job's settle lands: the findings read again (the settle
    // beat's own refetch) and the lane clears behind it.
    await waitFor(() => expect(findingsReads()).toBeGreaterThan(before), { timeout: 5000 });
  });

  it("a dead poll's click resumes the lane — never a second enqueue over work that may still run", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.resolve(reply.get("/api/jobs/{job_id}", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.pollFailed"))).toBeTruthy();
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    // The lane still holds the job: the click must RESUME the poll, not
    // enqueue a second check the server may already be running (the API
    // guards nothing here — no endpoint refuses a concurrent job).
    api.GET.mockImplementation(baseGet);
    queue = [findingRow()];
    const polls = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/jobs/{job_id}").length;
    const before = polls();
    fireEvent.click(trigger);
    await waitFor(() => expect(polls()).toBeGreaterThan(before), { timeout: 5000 });
    // The resumed poll answers done: the settle lands, the queue refetches,
    // and the enqueue count never moved past one.
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(1);
    expect(await screen.findByText("1 offener Befund")).toBeTruthy();
  });

  it("a poll that answers 404 clears the lane — the click enqueues fresh, never resumes a dead row", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.resolve(reply.get("/api/jobs/{job_id}", 404, { detail: "job not found" }));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.pollFailed"))).toBeTruthy();
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    // The job row is gone — destroyed under the session, the server's
    // own answer for a dead id — so a resume would re-ask a door that
    // can never answer and only a reload could recover. The click must
    // enqueue FRESH over the cleared lane instead.
    api.GET.mockImplementation(baseGet);
    queue = [findingRow()];
    fireEvent.click(trigger);
    await waitFor(() =>
      expect(
        api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
      ).toHaveLength(2),
    );
    // The fresh job is a new row the poll asks for; the settle lands and
    // the lane clears behind it.
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(await screen.findByText("1 offener Befund")).toBeTruthy();
  });

  it("a network-dead poll keeps the resume contract — the job may still live server-side", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.reject(new TypeError("Failed to fetch"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.pollFailed"))).toBeTruthy();
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    // The wire died, not the row: a network failure carries no status,
    // and the click must still RESUME the poll — the job may still be
    // running server-side, and a fresh enqueue would pile onto it.
    api.GET.mockImplementation(baseGet);
    queue = [findingRow()];
    const polls = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/jobs/{job_id}").length;
    const before = polls();
    fireEvent.click(trigger);
    await waitFor(() => expect(polls()).toBeGreaterThan(before), { timeout: 5000 });
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(1);
    expect(await screen.findByText("1 offener Befund")).toBeTruthy();
  });

  it("closing the dock mid-job does not lose the lane — a reopened dock resumes and lands the settle", async () => {
    jobStatus = "running";
    const first = await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") });
    fireEvent.click(trigger);
    expect(await screen.findByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeTruthy();
    // The dock closes while the job runs; the server finishes unwatched.
    first.unmount();
    jobStatus = "done";
    queue = [findingRow()];
    await renderDock();
    // The reopened dock resumes the busy face — the trigger never went
    // idle, so no second enqueue can pile onto work the server ran.
    expect(await screen.findByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeTruthy();
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(1);
    // The resumed poll answers done; the settle lands — the queue
    // refetches and the count reads the result.
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.checkBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(await screen.findByText("1 offener Befund")).toBeTruthy();
  });
});


describe("the check control asks whether the check can run (U2)", () => {
  const TITLE = catalogText(de, "knowledge.check-consistency.title");
  const PURPOSE = catalogText(de, "knowledge.check-consistency.purpose");
  const LIMITS = catalogText(de, "knowledge.check-consistency.limits");

  it.each([
    [de, "Kapitel, die das Analyse-Limit überschreiten, werden in mehreren Abschnitten vollständig geprüft."],
    [en, "Chapters that exceed the analysis limit are checked in full, one section at a time."],
    [fr, "Les chapitres qui dépassent la limite d’analyse sont vérifiés en entier, section par section."],
  ] as const)("describes full segmented analysis in each catalog", (catalog, sentence) => {
    expect(catalogText(catalog, "knowledge.check-consistency.limits")).toBe(sentence);
  });

  it("enables the check only while the answer is ready", async () => {
    let release = (_value: unknown) => {};
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return new Promise((resolve) => {
          release = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    expect(checkIsDisabled(trigger)).toBe(true);
    await act(async () => {
      release(availabilityRead("ready", null));
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
  });

  it("an unavailable check keeps its control, disabled, and shows the existing setup sentence with its link", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return Promise.resolve(availabilityRead("unavailable", "ai-disabled"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    expect(screen.getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    const link = screen.getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("an unavailable check whose key is lost shows that sentence without a link", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return Promise.resolve(availabilityRead("unavailable", "key-unavailable"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    expect(screen.getByText(catalogText(de, "errors.keyUnavailable"))).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a failed first answer disables the check, says so and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return Promise.resolve(
          reply.get("/api/operations/{operation_id}/availability", 500, undefined),
        );
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    const failure = catalogText(de, "knowledge.dock.checkUnevaluated");
    const notice = await screen.findByRole("alert");
    expect(notice.textContent).toBe(failure);
    expect(trigger.getAttribute("aria-describedby")?.split(/\s+/)).toContain(notice.id);
    expect(accessibleDescription(trigger)).toBe(`${PURPOSE} ${LIMITS} ${failure}`);
    expect(
      screen.getByRole("button", { name: catalogText(de, "knowledge.dock.checkAgain") }),
    ).toBeTruthy();
  });

  it.each([
    ["ready", false], ["ready", true],
    ["unavailable", false], ["unavailable", true],
    ["forbidden", false], ["forbidden", true],
    ["error", false], ["error", true],
  ] as const)("the retry asks again without enqueueing: %s (focus moved: %s)", async (state, moveFocus) => {
    let calls = 0;
    let release = (_value: unknown) => {};
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(
            reply.get("/api/operations/{operation_id}/availability", 500, undefined),
          );
        }
        return new Promise((resolve) => {
          release = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    const retry = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.dock.checkAgain"),
    });
    await userEvent.click(retry);
    await waitFor(() => expect(retry.isConnected).toBe(false));
    const other = screen.getAllByRole("button", { name: catalogText(de, "knowledge.dock.dismiss") })[0]!;
    if (moveFocus) other.focus();
    const answer = state === "error"
      ? reply.get("/api/operations/{operation_id}/availability", 500, undefined)
      : availabilityRead(state, state === "unavailable" ? "ai-disabled" : null);
    await act(async () => release(answer));
    let target: HTMLElement = trigger;
    if (state === "error") {
      target = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.checkAgain") });
      expect(checkIsDisabled(trigger)).toBe(true);
    } else if (state === "forbidden") {
      await waitFor(() => expect(trigger.isConnected).toBe(false));
      target = screen.getByTestId("knowledge-diagnosis-heading");
    } else if (state === "unavailable") {
      await screen.findByText(t("errors.aiDisabled"));
      expect(checkIsDisabled(trigger)).toBe(true);
      expect(accessibleDescription(trigger)).toContain(t("errors.aiDisabled"));
    } else {
      await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
      expect(accessibleDescription(trigger)).toBe(`${PURPOSE} ${LIMITS}`);
      expect(screen.queryByRole("alert")).toBeNull();
    }
    expect(document.activeElement === (moveFocus ? other : target)).toBe(true);
    expect(reads("/api/knowledge/consistency/{novel_id}/plan")).toBe(0);
    expect(availabilityReads()).toBe(2);
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(0);
  });

  it("a failed refetch does not keep an older ready answer enabled", async () => {
    let calls = 0;
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(availabilityRead("ready", null));
        }
        return Promise.resolve(
          reply.get("/api/operations/{operation_id}/availability", 500, undefined),
        );
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    expect(
      await screen.findByText(catalogText(de, "knowledge.dock.checkUnevaluated")),
    ).toBeTruthy();
    expect(availabilityReads()).toBeGreaterThanOrEqual(2);
  });

  it("a pending refetch locks the control until the answer arrives", async () => {
    let calls = 0;
    let release = (_value: unknown) => {};
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(availabilityRead("ready", null));
        }
        return new Promise((resolve) => {
          release = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    expect(
      screen.queryByText(catalogText(de, "knowledge.dock.checkUnevaluated")),
    ).toBeNull();
    await act(async () => {
      release(availabilityRead("ready", null));
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
  });

  it("the answer is asked again after the ai switch and after a refused enqueue", async () => {
    api.GET.mockImplementation((path: string) => baseGet(path));
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    const beforeInvalidation = availabilityReads();
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["operations"] });
    });
    await waitFor(() => expect(availabilityReads()).toBeGreaterThan(beforeInvalidation));

    cleanup();
    queryClient.clear();
    vi.clearAllMocks();
    applyLocale("de");
    vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
    queue = [findingRow(), F2];
    entities = [entityRow(), E2];
    suggestions = [];
    chapters = [chapterRow(), CH2];
    jobStatus = "done";
    jobKind = "consistency";
    jobError = null;
    jobSeq = 0;
    runs = [runRow(), EXTRACT_RUN];
    runDetails = {
      r1: checkDetail(),
      r2: extractDetail(),
      r3: deterministicDetail(),
      "r-door": doorDetail(),
    };
    runsFail = false;

    let released: (() => void) | null = null;
    let calls = 0;
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(availabilityRead("ready", null));
        }
        return new Promise((resolve) => {
          released = () =>
            resolve(availabilityRead("unavailable", "ai-disabled"));
        });
      }
      return baseGet(path);
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return Promise.resolve(
          strictReply(
            reply.post("/api/knowledge/consistency/{novel_id}", 409, {
              detail: { code: "ai-disabled" },
            }),
            { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } },
          )(path, init),
        );
      }
      return Promise.resolve(basePost(path, init));
    });
    await renderDock();
    const refusedTrigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(refusedTrigger)).toBe(false));
    const invocationsBefore = api.POST.mock.calls.filter(
      ([path]) => path === "/api/knowledge/consistency/{novel_id}",
    ).length;
    fireEvent.click(refusedTrigger);
    await waitFor(() => expect(availabilityReads()).toBe(2));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    await act(async () => {
      released!();
    });
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getAllByText(catalogText(de, "errors.aiDisabled"))).toHaveLength(1);
    expect(checkIsDisabled(refusedTrigger)).toBe(true);
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(invocationsBefore + 1);
    expect(await returnedStatus(api.POST, api.POST.mock.results.length - 1)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
  });

  it("a recovered availability clears the refused enqueue's setup error", async () => {
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, {
          detail: { code: "ai-disabled" },
        }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init));
      }
      return Promise.resolve(basePost(path, init));
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    fireEvent.click(trigger);
    await waitFor(() => expect(availabilityReads()).toBe(2));
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    expect(screen.queryByText(catalogText(de, "errors.aiDisabled"))).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}")).toHaveLength(1);
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
  });

  it("resumes a failed poll without a new preview or enqueue when AI is unavailable", async () => {
    let failPoll = true;
    let available = true;
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return Promise.resolve(
          available ? availabilityRead("ready", null) : availabilityRead("unavailable", "ai-disabled"),
        );
      }
      if (path === "/api/jobs/{job_id}" && failPoll) {
        return Promise.reject(new TypeError("Failed to fetch"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    fireEvent.click(trigger);
    await screen.findByText(catalogText(de, "knowledge.dock.pollFailed"), {}, { timeout: 3000 });

    available = false;
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["operations"] });
    });
    expect(checkIsDisabled(trigger)).toBe(false);
    const before = polledJobIds().length;
    failPoll = false;
    await userEvent.click(trigger);
    await waitFor(() => expect(polledJobIds().length).toBeGreaterThan(before), { timeout: 1500 });
    await screen.findByText(catalogText(de, "errors.aiDisabled"));
    expect(reads("/api/knowledge/consistency/{novel_id}/plan")).toBe(1);
    expect(api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}")).toHaveLength(1);
  });

  it("offers an availability-only retry when a gone job's poll and the recheck both fail", async () => {
    let availabilityFails = false;
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.resolve(reply.get("/api/jobs/{job_id}", 404, { detail: "job not found" }));
      }
      if (path === AVAILABILITY_PATH && availabilityFails) {
        return Promise.resolve(reply.get(AVAILABILITY_PATH, 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    fireEvent.click(trigger);
    await screen.findByText(catalogText(de, "knowledge.dock.pollFailed"));

    availabilityFails = true;
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["operations"] });
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    expect(screen.getByRole("alert").textContent).toBe(catalogText(de, "knowledge.dock.checkUnevaluated"));
    const retry = screen.getByRole("button", { name: catalogText(de, "knowledge.dock.checkAgain") });
    expect(screen.queryByText(catalogText(de, "knowledge.dock.pollFailed"))).toBeNull();

    const pollsBeforeRetry = polledJobIds().length;
    api.GET.mockImplementation(baseGet);
    await userEvent.click(retry);
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    expect(polledJobIds()).toHaveLength(pollsBeforeRetry);
    expect(reads("/api/knowledge/consistency/{novel_id}/plan")).toBe(1);
    expect(api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}")).toHaveLength(1);

    await userEvent.click(trigger);
    await waitFor(() => expect(polledJobIds()).toContain("j2"));
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
  });

  it("rechecks availability after a stale refusal before showing the refreshed plan", async () => {
    const postPath = "/api/knowledge/consistency/{novel_id}";
    const planPath = "/api/knowledge/consistency/{novel_id}/plan";
    checkPlan = planRow({ planned_calls: 2, max_calls: 8 });
    let stale = false;
    let releaseAvailability = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH && stale) {
        return new Promise((resolve) => {
          releaseAvailability = () => resolve(availabilityRead("unavailable", "ai-disabled"));
        });
      }
      return baseGet(path);
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === postPath && !stale) {
        stale = true;
        checkPlan = planRow({ planned_calls: 1, plan_digest: FRESH_DIGEST });
        return strictReply(
          reply.post(postPath, 409, { detail: { code: "proposal-stale" } }),
          { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } },
        )(path, init);
      }
      return basePost(path, init);
    });

    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }));

    await waitFor(() => {
      expect(availabilityReads()).toBe(2);
      expect(reads(planPath)).toBe(1);
      expect(api.POST.mock.calls.filter(([path]) => path === postPath)).toHaveLength(1);
    }, { timeout: 1500 });
    await act(async () => releaseAvailability());
    await screen.findByText(catalogText(de, "errors.aiDisabled"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(reads(planPath)).toBe(1);
    expect(api.POST.mock.calls.filter(([path]) => path === postPath)).toHaveLength(1);
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith(postPath, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
  });

  it("does not submit a multi-call confirmation after availability is lost", async () => {
    checkPlan = planRow({ planned_calls: 2, max_calls: 8 });
    let available = true;
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH && !available) {
        return Promise.resolve(availabilityRead("unavailable", "ai-disabled"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("alertdialog");

    available = false;
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["operations"] });
    });
    const confirm = within(dialog).queryByRole("button", { name: t("knowledge.dock.planConfirm") });
    if (confirm !== null) await userEvent.click(confirm);
    expect(api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}")).toHaveLength(0);
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it.each(["start", "stale refresh"] as const)(
    "does not offer a single-call preview after a refetch locks its %s",
    async (pathToPreview) => {
      const planPath = "/api/knowledge/consistency/{novel_id}/plan";
      const postPath = "/api/knowledge/consistency/{novel_id}";
      const isRetry = pathToPreview === "stale refresh";
      checkPlan = planRow({ planned_calls: isRetry ? 2 : 1, max_calls: 8 });
      let available = true;
      let planReads = 0;
      let releasePlan = () => {};
      api.GET.mockImplementation((path: string) => {
        if (path === AVAILABILITY_PATH && !available) {
          return Promise.resolve(availabilityRead("unavailable", "ai-disabled"));
        }
        if (path === planPath && ++planReads === (isRetry ? 2 : 1)) {
          return new Promise((resolve) => {
            releasePlan = () => resolve(reply.get(planPath, 200, planRow({ planned_calls: 1 })));
          });
        }
        return baseGet(path);
      });
      if (isRetry) {
        api.POST.mockImplementation((path: string, init?: unknown) =>
          Promise.resolve(path === postPath
            ? strictReply(
                reply.post(postPath, 409, { detail: { code: "proposal-stale" } }),
                { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } },
              )(path, init)
            : basePost(path, init)),
        );
      }
      await renderDock();
      const trigger = await screen.findByRole("button", { name: TITLE });
      await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
      fireEvent.click(trigger);
      if (isRetry) {
        const dialog = await screen.findByRole("alertdialog");
        fireEvent.click(within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }));
      }
      await waitFor(() => expect(planReads).toBe(isRetry ? 2 : 1));

      available = false;
      await act(async () => {
        await queryClient.invalidateQueries({ queryKey: ["operations"] });
        releasePlan();
      });
      await screen.findByText(t("errors.aiDisabled"));
      expect(api.POST.mock.calls.filter(([path]) => path === postPath)).toHaveLength(isRetry ? 1 : 0);
      if (isRetry) {
        expect(await returnedStatus(api.POST)).toBe(409);
        expect(api.POST).toHaveBeenCalledWith(postPath, {
          params: { path: { novel_id: NOVEL_ID } },
          body: { plan_digest: CHECK_DIGEST },
        });
      }
    },
  );

  it("a late answer for the previous novel does not change the control", async () => {
    const OTHER_NOVEL = "22222222-2222-2222-2222-222222222222";
    let releasePrevious = (_value: unknown) => {};
    api.GET.mockImplementation((path: string, init?: unknown) => {
      if (path === AVAILABILITY_PATH) {
        const novelId = (
          init as { params?: { query?: { novel_id?: string } } } | undefined
        )?.params?.query?.novel_id;
        if (novelId === NOVEL_ID) {
          return new Promise((resolve) => {
            releasePrevious = resolve;
          });
        }
        return Promise.resolve(availabilityRead("ready", null));
      }
      return baseGet(path);
    });
    const rendered = await renderDock(NOVEL_ID);
    const trigger = await screen.findByRole("button", { name: TITLE });
    expect(checkIsDisabled(trigger)).toBe(true);
    await act(async () => {
      await rendered.router.navigate({
        to: "/novels/$novelId/knowledge",
        params: { novelId: OTHER_NOVEL },
      });
    });
    const newTrigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(newTrigger)).toBe(false));
    await act(async () => {
      releasePrevious(availabilityRead("unavailable", "ai-disabled"));
    });
    await waitFor(() => expect(availabilityReads()).toBeGreaterThanOrEqual(2));
    expect(checkIsDisabled(newTrigger)).toBe(false);
    expect(screen.queryByText(catalogText(de, "errors.aiDisabled"))).toBeNull();
  });

  it.each(["trigger", "dialog", "finding"])(
    "a forbidden check and its hints disappear while the findings stay (focus: %s)",
    async (focus) => {
      let release = (_value: unknown) => {};
      api.GET.mockImplementation((path: string) => {
        if (path !== AVAILABILITY_PATH) return baseGet(path);
        if (availabilityReads() === 1) return Promise.resolve(availabilityRead("ready", null));
        return new Promise((resolve) => {
          release = resolve;
        });
      });
      checkPlan = planRow({ planned_calls: 2 });
      await renderDock();
      const trigger = await screen.findByRole("button", { name: TITLE });
      await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
      const findings = await screen.findAllByTestId("knowledge-finding");
      const action = within(findings[0]!).getByRole("button", { name: t("knowledge.dock.dismiss") });
      trigger.focus();
      if (focus === "dialog") {
        await userEvent.keyboard("{Enter}");
        const dialog = await screen.findByRole("alertdialog");
        expect(dialog.contains(document.activeElement)).toBe(true);
      }
      await act(async () => {
        window.dispatchEvent(new Event("focus"));
      });
      await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
      if (focus === "finding") action.focus();
      await act(async () => release(availabilityRead("forbidden", null)));
      await waitFor(() => expect(trigger.isConnected).toBe(false));
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(screen.queryByText(PURPOSE, { exact: false })).toBeNull();
      expect(screen.queryByText(LIMITS, { exact: false })).toBeNull();
      expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(2);
      const heading = screen.getByTestId("knowledge-diagnosis-heading");
      expect(document.activeElement).toBe(focus === "finding" ? action : heading);
    },
  );

  it("focus stays on the control across a ready change, and the retry is the next tab stop", async () => {
    let calls = 0;
    let release = (_value: unknown) => {};
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(availabilityRead("ready", null));
        }
        if (calls === 2) {
          return new Promise((resolve) => {
            release = resolve;
          });
        }
        return Promise.resolve(
          reply.get("/api/operations/{operation_id}/availability", 500, undefined),
        );
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    trigger.focus();
    expect(document.activeElement).toBe(trigger);
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(calls).toBe(2));
    await act(async () => {
      release(availabilityRead("ready", null));
    });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(false));
    expect(document.activeElement).toBe(trigger);

    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    const retry = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.dock.checkAgain"),
    });
    expect(checkIsDisabled(trigger)).toBe(true);
    await userEvent.tab();
    expect(document.activeElement).toBe(retry);
  });

  it("the persistent reason is associated to the control and is not an alert", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === AVAILABILITY_PATH) {
        return Promise.resolve(availabilityRead("unavailable", "llm-not-configured"));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: TITLE });
    await waitFor(() => expect(checkIsDisabled(trigger)).toBe(true));
    const reasonText = catalogText(de, "errors.llmNotConfigured");
    const reasonBlock = screen.getByText(reasonText).parentElement;
    expect(reasonBlock).not.toBeNull();
    expect(reasonBlock!.getAttribute("role")).toBeNull();
    const describedBy = (trigger.getAttribute("aria-describedby") ?? "").split(/\s+/);
    expect(describedBy).toContain(reasonBlock!.id);
    const description = accessibleDescription(trigger);
    expect(description).toContain(reasonText);
    expect(description).toContain(PURPOSE);
    expect(description).toContain(LIMITS);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("the entity chips read the novel's real rows", () => {
  it("renders the entities the server files — name, type label, glyph, count", async () => {
    await renderDock();
    const chips = await screen.findAllByTestId("knowledge-entity-chip");
    expect(chips).toHaveLength(2);
    expect(within(chips[0]!).getByText("ARIA")).toBeTruthy();
    expect(within(chips[0]!).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(chips[1]!).getByText("Horizon Station")).toBeTruthy();
    expect(within(chips[1]!).getByText(catalogText(de, "knowledge.type.location"))).toBeTruthy();
    // The type's glyph rides the chip (the draft's entity-pill icon).
    expect(chips[0]!.querySelector("svg")).not.toBeNull();
    expect(chips[0]!.className).toContain("min-h-6");
    // The header counts the list in the locale's own plural.
    expect(screen.getByText("2 Entitäten")).toBeTruthy();
    // The ask carries the novel and no filter — the whole canon.
    const call = api.GET.mock.calls.find(([path]) => path === "/api/knowledge/novels/{novel_id}/entities");
    expect(call?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID }, query: { type: undefined, tag: undefined, q: undefined } },
    });
  });

  it("the singular count speaks the one form", async () => {
    entities = [entityRow()];
    await renderDock();
    expect(await screen.findByText("1 Entität")).toBeTruthy();
  });

  it("a type outside the contract falls back to the generic label — never a crash", async () => {
    entities = [entityRow({ type: "contraption" })];
    await renderDock();
    const chip = await screen.findByTestId("knowledge-entity-chip");
    expect(within(chip).getByText(catalogText(de, "knowledge.type.generic"))).toBeTruthy();
  });

  it("badges series canon and volume overlays on the chips (fix round 1, finding 10)", async () => {
    entities = [
      entityRow({ id: "c1", name: "Alpha Kanon", novel_id: null, series_id: "s1", scope: "series" }),
      entityRow({ id: "o1", name: "Alpha Kanon", overrides_entity_id: "c1" }),
      entityRow({ id: "e9", name: "Plain" }),
    ];
    await renderDock();
    await screen.findAllByTestId("knowledge-entity-chip");
    expect(screen.getByTestId("knowledge-chip-series-badge").textContent).toBe(
      catalogText(de, "knowledge.canon.seriesBadge"),
    );
    expect(screen.getByTestId("knowledge-chip-overlay-badge").textContent).toBe(
      catalogText(de, "knowledge.canon.overlayBadge"),
    );
    // The plain volume chip carries neither badge.
    const badges = screen.getAllByTestId(/knowledge-chip-(series|overlay)-badge/);
    expect(badges).toHaveLength(2);
  });

  it("the chip is a door — it opens the lore graph with the row selected (Task 3)", async () => {
    await renderDock();
    const chips = await screen.findAllByTestId("knowledge-entity-chip");
    // The inert interim retired: the chip is a button now, and its click
    // navigates to the graph with this row's id in the `entity` param.
    expect(chips[0]!.tagName).toBe("BUTTON");
    fireEvent.click(chips[0]!);
    const target = await screen.findByTestId("graph-target");
    expect(target.textContent).toBe("e1");
  });

  it("an empty list reads as empty — the honest face, not an outage", async () => {
    entities = [];
    await renderDock();
    const empty = await screen.findByTestId("knowledge-entities-empty");
    expect(within(empty).getByText(catalogText(de, "knowledge.dock.entitiesEmpty"))).toBeTruthy();
    expect(within(empty).getByText(catalogText(de, "knowledge.dock.entitiesEmptyNote"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-entity-chip")).toBeNull();
    expect(screen.getByText("0 Entitäten")).toBeTruthy();
  });

  it("a pending ask shows the loading face, never an invented chip", async () => {
    let resolveEntities: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/entities", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return new Promise((resolve) => {
          resolveEntities = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    expect(await screen.findByText(catalogText(de, "knowledge.dock.entitiesLoading"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-entity-chip")).toBeNull();
    resolveEntities(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, [entityRow()]));
    expect(await screen.findByTestId("knowledge-entity-chip")).toBeTruthy();
  });

  it("an unavailable list names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.entitiesFailed"))).toBeTruthy();
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.dock.retry") }));
    // The refetched canon: both rows the base answer carries.
    expect(await screen.findAllByTestId("knowledge-entity-chip")).toHaveLength(2);
  });
});

describe("the extraction trigger rides the job lane honestly", () => {
  it("posts the last-written chapter, stands busy until the suggestions refetch", async () => {
    jobKind = "extraction";
    suggestions = [];
    let resolveJob: (value: ReturnType<typeof reply.get<"/api/jobs/{job_id}", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return new Promise((resolve) => {
          resolveJob = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    // The target note names the chapter the extraction reads — the
    // shell's dock fallback: the last-written chapter, never a guess.
    expect(screen.getByText(catalogText(de, "knowledge.dock.extractTarget").replace("{title}", "Nevada Echoes"))).toBeTruthy();
    // The job files its suggestion while it runs: the queue the settle's
    // refetch reads already carries it (the race-free order).
    suggestions = [suggestionRow()];
    fireEvent.click(trigger);
    await waitFor(() => {
      const call = api.POST.mock.calls.find(([path]) => path === "/api/knowledge/extraction/{novel_id}");
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
      });
    });
    expect(await screen.findByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeTruthy();
    expect((trigger as HTMLButtonElement).disabled).toBe(true);
    expect(trigger.getAttribute("aria-busy")).toBe("true");
    expect(screen.queryByTestId("knowledge-suggestion")).toBeNull();
    // The settled job refetches the queue; the proposal stands for review.
    resolveJob(reply.get("/api/jobs/{job_id}", 200, jobRow("done", "extraction")));
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull());
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: catalogText(de, "knowledge.dock.extract") }) as HTMLButtonElement).disabled,
    ).toBe(false);
    expect(api.GET.mock.calls.some(([path]) => path === "/api/jobs/{job_id}")).toBe(true);
  });

  it("a running job keeps the busy face across the poll's beat", async () => {
    jobKind = "extraction";
    jobStatus = "running";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    expect(await screen.findByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeTruthy();
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([path]) => path === "/api/jobs/{job_id}").length).toBeGreaterThanOrEqual(1),
    );
    expect(screen.getByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeTruthy();
    jobStatus = "done";
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull(), {
      timeout: 5000,
    });
  });

  it("a refused enqueue names itself and keeps the trigger live", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, { detail: "setup required" }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeTruthy();
    expect((trigger as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.calls[0]?.[1]).toEqual({ params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } });
  });

  it("a lane-busy extraction explains the queued or running job", async () => {
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeNull();
  });

  it("a lane-busy extraction clears its alert when the blocking job settles", async () => {
    jobKind = "extraction";
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();

    // The alert watches the job the 409 named, not a lane of this dock's own.
    expect(polledJobIds()).toContain("j9");

    const suggestionsPath = "/api/knowledge/novels/{novel_id}/suggestions";
    const suggestionsBefore = reads(suggestionsPath);
    let releaseSuggestions: (() => void) | null = null;
    let holdSuggestions = true;
    api.GET.mockImplementation(async (path: string) => {
      if (path === suggestionsPath && holdSuggestions) {
        await new Promise<void>((resolve) => {
          releaseSuggestions = resolve;
        });
      }
      return baseGet(path);
    });
    jobStatus = "done";
    await waitFor(() => expect(reads(suggestionsPath)).toBe(suggestionsBefore + 1), {
      timeout: 5000,
    });
    expect(screen.queryByRole("alert")).not.toBeNull();
    holdSuggestions = false;
    releaseSuggestions!();
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull(), { timeout: 5000 });
    expect((trigger as HTMLButtonElement).disabled).toBe(false);
    expect(reads(suggestionsPath)).toBe(suggestionsBefore + 1);
  });

  it("a lane-busy extraction clears when the blocking job's row is gone", async () => {
    jobKind = "extraction";
    jobStatus = "running";
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, { detail: { code: "job-lane-busy", job_id: "j9" } }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    api.GET.mockImplementation(async (path: string, init?: unknown) => {
      const jobId = (init as { params?: { path?: { job_id?: string } } } | undefined)?.params?.path
        ?.job_id;
      if (path === "/api/jobs/{job_id}" && jobId === "j9") {
        return reply.get("/api/jobs/{job_id}", 404, { detail: "job not found" });
      }
      return baseGet(path);
    });
    await renderDock();
    const suggestionsPath = "/api/knowledge/novels/{novel_id}/suggestions";
    const suggestionsBefore = reads(suggestionsPath);
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.jobLaneBusy"))).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull(), { timeout: 5000 });
    expect((trigger as HTMLButtonElement).disabled).toBe(false);
    expect(reads(suggestionsPath)).toBe(suggestionsBefore);
  });

  it("a failed job names itself after the settle — the queue still refetches", async () => {
    jobKind = "extraction";
    jobStatus = "failed";
    jobError = "internal exception details";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeTruthy();
    expect(within(alert).queryByText(jobError)).toBeNull();
    await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull();
    // The settled failure cleared the lane — the next click is a fresh
    // enqueue, the retry contract's other half (only a live lane
    // resumes), and the fresh job is a new row the poll asks for and
    // settles. The check lane's own pin's twin: the lanes share the
    // code shape, so they share the pin.
    jobStatus = "done";
    jobError = null;
    const suggestionsReads = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/knowledge/novels/{novel_id}/suggestions")
        .length;
    const before = suggestionsReads();
    fireEvent.click(trigger);
    await waitFor(() =>
      expect(
        api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/extraction/{novel_id}"),
      ).toHaveLength(2),
    );
    // The second job's settle lands: the suggestions read again (the
    // settle beat's own refetch) and the lane clears behind it.
    await waitFor(() => expect(suggestionsReads()).toBeGreaterThan(before), { timeout: 5000 });
  });

  it("a failed job that names a missing model shows the notice and the way to the AI rules", async () => {
    jobKind = "extraction";
    jobStatus = "failed";
    jobError = "llm-not-configured";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.llmNotConfigured"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
  });

  it("a failed job that names the switched-off AI shows its own notice and the same way", async () => {
    // The race guard: the switch stood between enqueue and run, and the
    // failed job carries the code — the lane speaks it through the mapping.
    jobKind = "extraction";
    jobStatus = "failed";
    jobError = "ai-disabled";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "errors.aiDisabled"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeNull();
    const link = within(alert).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
    await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
  });

  it("a dead poll unlocks the trigger and names itself apart — and the click resumes the lane", async () => {
    jobKind = "extraction";
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.resolve(reply.get("/api/jobs/{job_id}", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.extractPollFailed"))).toBeTruthy();
    await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull();
    // The lane still holds the job: the click resumes the poll — never a
    // second enqueue over work the server may already be running.
    api.GET.mockImplementation(baseGet);
    suggestions = [suggestionRow()];
    const polls = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/jobs/{job_id}").length;
    const before = polls();
    fireEvent.click(trigger);
    await waitFor(() => expect(polls()).toBeGreaterThan(before), { timeout: 5000 });
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/extraction/{novel_id}"),
    ).toHaveLength(1);
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
  });

  it("a poll that answers 404 clears the lane — the click enqueues fresh, never resumes a dead row", async () => {
    jobKind = "extraction";
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/jobs/{job_id}") {
        return Promise.resolve(reply.get("/api/jobs/{job_id}", 404, { detail: "job not found" }));
      }
      return baseGet(path);
    });
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.extractPollFailed"))).toBeTruthy();
    await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
    // The check lane's own pin's twin: the job row is gone (404 — the
    // server's answer for a destroyed id), and a resume would re-ask a
    // door that can never answer. The click enqueues FRESH over the
    // cleared lane; the fresh job is a new row that settles.
    api.GET.mockImplementation(baseGet);
    suggestions = [suggestionRow()];
    fireEvent.click(trigger);
    await waitFor(() =>
      expect(
        api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/extraction/{novel_id}"),
      ).toHaveLength(2),
    );
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
  });

  it("closing the dock mid-job does not lose the lane — a reopened dock resumes and lands the settle", async () => {
    jobKind = "extraction";
    jobStatus = "running";
    const first = await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") });
    fireEvent.click(trigger);
    expect(await screen.findByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeTruthy();
    // The dock closes while the job runs; the server finishes unwatched.
    first.unmount();
    jobStatus = "done";
    suggestions = [suggestionRow()];
    await renderDock();
    // The reopened dock resumes the busy face — the trigger never went
    // idle, so no second enqueue can pile onto work the server ran.
    expect(await screen.findByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeTruthy();
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/extraction/{novel_id}"),
    ).toHaveLength(1);
    // The resumed poll answers done; the settle lands — the proposal
    // stands for review.
    await waitFor(() => expect(screen.queryByText(catalogText(de, "knowledge.dock.extractBusy"))).toBeNull(), {
      timeout: 5000,
    });
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
  });

  it("a novel without chapters keeps the trigger honest — the note, no ask", async () => {
    chapters = [];
    await renderDock();
    expect(await screen.findByText(catalogText(de, "knowledge.dock.noChapters"))).toBeTruthy();
    expect(screen.queryByRole("button", { name: catalogText(de, "knowledge.dock.extract") })).toBeNull();
    expect(api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/extraction/{novel_id}")).toHaveLength(0);
  });

  it("an unavailable chapter list names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/writing/novels/{novel_id}/chapters") {
        return Promise.resolve(reply.get("/api/writing/novels/{novel_id}/chapters", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.chaptersFailed"))).toBeTruthy();
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.dock.retry") }));
    expect(await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") })).toBeTruthy();
  });
});

describe("the suggestion review is real mutations", () => {
  it("renders the proposal — name, type badge, description, proposed relations", async () => {
    suggestions = [suggestionRow(), S2];
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-suggestion");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText("Dr. Maya Chen")).toBeTruthy();
    expect(within(cards[0]!).getByText(catalogText(de, "knowledge.dock.suggestion"))).toBeTruthy();
    expect(within(cards[0]!).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(cards[0]!).getByText("Chefingenieurin der Tiefraum-Mission.")).toBeTruthy();
    // The proposal's edges ride the card: the target's name and the
    // vocabulary's wording for the type.
    expect(within(cards[0]!).getByText(/Horizon Station/)).toBeTruthy();
    expect(within(cards[0]!).getByText(catalogText(de, "knowledge.relation.located_in"))).toBeTruthy();
    // A null description renders no paragraph; an empty edge list no block.
    expect(within(cards[1]!).getByText("Resonanz-Transmitter")).toBeTruthy();
    expect(within(cards[1]!).queryByText(/Chefingenieurin/)).toBeNull();
    expect(within(cards[1]!).queryByText(catalogText(de, "knowledge.dock.suggestionRelations"))).toBeNull();
    // The queue ask carries the pending question.
    const call = api.GET.mock.calls.find(([path]) => path === "/api/knowledge/novels/{novel_id}/suggestions");
    expect(call?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID }, query: { status: "pending" } },
    });
  });

  it("a free-text relation type reads as itself — the vocabulary is a suggestion, not a constraint", async () => {
    suggestions = [suggestionRow({ relations: [{ target_name: "ARIA", relation_type: "schwebt über" }] })];
    await renderDock();
    const card = await screen.findByTestId("knowledge-suggestion");
    expect(within(card).getByText(/schwebt über/)).toBeTruthy();
  });

  it("accept posts the suggestion's door — the entity is born and the chips refetch", async () => {
    suggestions = [suggestionRow()];
    entities = [];
    await renderDock();
    const card = await screen.findByTestId("knowledge-suggestion");
    // The server creates the entity at the moment the POST lands: the
    // list the refetch reads already carries it — no race.
    entities = [entityRow({ id: "e-new", name: "Dr. Maya Chen" })];
    suggestions = [];
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") }));
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/suggestions/{suggestion_id}/accept",
      );
      expect(call?.[1]).toEqual({ params: { path: { suggestion_id: "s1" } } });
    });
    // The chip reads the refetched list — the server's truth, never an
    // optimistic insert; the consumed proposal leaves the queue.
    const chips = await screen.findAllByTestId("knowledge-entity-chip");
    expect(chips).toHaveLength(1);
    expect(within(chips[0]!).getByText("Dr. Maya Chen")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("knowledge-suggestion")).toBeNull());
    expect(screen.getByText("1 Entität")).toBeTruthy();
  });

  it("discard posts the suggestion's door — the queue refetches, no entity born", async () => {
    suggestions = [suggestionRow()];
    await renderDock();
    const card = await screen.findByTestId("knowledge-suggestion");
    suggestions = [];
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.discard") }));
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/suggestions/{suggestion_id}/discard",
      );
      expect(call?.[1]).toEqual({ params: { path: { suggestion_id: "s1" } } });
    });
    await waitFor(() => expect(screen.queryByTestId("knowledge-suggestion")).toBeNull());
    // The canon is untouched — the two chips the novel already had.
    expect(screen.getAllByTestId("knowledge-entity-chip")).toHaveLength(2);
    expect(screen.queryByText("Dr. Maya Chen")).toBeNull();
  });

  it("a pending decision wears the busy face — its own card alone", async () => {
    suggestions = [suggestionRow(), S2];
    let resolveAccept: (value: ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/accept", 200>>) => void = () => {};
    const acceptReply = strictReply(
      reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 200, { entity: entityRow({ id: "e-new" }), skipped_relations: [] }),
      { params: { path: { suggestion_id: "s1" } }, body: undefined },
    );
    let pendingAccept: ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/accept", 200>> | undefined;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      pendingAccept = acceptReply(path, init);
      return new Promise((resolve) => {
        resolveAccept = resolve;
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-suggestion");
    const accept = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    fireEvent.click(accept);
    await waitFor(() => expect((accept as HTMLButtonElement).disabled).toBe(true));
    expect(accept.getAttribute("aria-busy")).toBe("true");
    // The card's OTHER door locks with it — the server consumes the
    // suggestion once, so a sibling click would race the same row into a 409.
    const ownDiscard = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.discard") });
    expect((ownDiscard as HTMLButtonElement).disabled).toBe(true);
    expect(ownDiscard.getAttribute("aria-busy")).toBe("false");
    // The sibling card's decisions stay live — one pending ask locks one
    // card, never the whole queue.
    const siblingAccept = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    expect((siblingAccept as HTMLButtonElement).disabled).toBe(false);
    const siblingDiscard = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.discard") });
    expect((siblingDiscard as HTMLButtonElement).disabled).toBe(false);
    suggestions = [S2];
    resolveAccept(pendingAccept!);
    await waitFor(() => expect(screen.getAllByTestId("knowledge-suggestion")).toHaveLength(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/suggestions/{suggestion_id}/accept", { params: { path: { suggestion_id: "s1" } } });
  });

  it("a pending discard locks its card's accept too — the guard is symmetric", async () => {
    suggestions = [suggestionRow(), S2];
    let resolveDiscard: (value: ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/discard", 200>>) => void = () => {};
    const discardReply = strictReply(
      reply.post("/api/knowledge/suggestions/{suggestion_id}/discard", 200, suggestionRow({ id: "s2", status: "discarded" })),
      { params: { path: { suggestion_id: "s2" } }, body: undefined },
    );
    let pendingDiscard: ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/discard", 200>> | undefined;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      pendingDiscard = discardReply(path, init);
      return new Promise((resolve) => {
        resolveDiscard = resolve;
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-suggestion");
    const discard = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.discard") });
    fireEvent.click(discard);
    await waitFor(() => expect((discard as HTMLButtonElement).disabled).toBe(true));
    expect(discard.getAttribute("aria-busy")).toBe("true");
    const ownAccept = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    expect((ownAccept as HTMLButtonElement).disabled).toBe(true);
    expect(ownAccept.getAttribute("aria-busy")).toBe("false");
    const otherAccept = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    expect((otherAccept as HTMLButtonElement).disabled).toBe(false);
    suggestions = [suggestionRow()];
    resolveDiscard(pendingDiscard!);
    await waitFor(() => expect(screen.getAllByTestId("knowledge-suggestion")).toHaveLength(1));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/suggestions/{suggestion_id}/discard", { params: { path: { suggestion_id: "s2" } } });
  });

  it("a refused decision names itself on its card and unlocks it again", async () => {
    suggestions = [suggestionRow()];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/suggestions/{suggestion_id}/accept") {
        return strictReply(reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 409, { detail: "suggestion already reviewed" }), { params: { path: { suggestion_id: "s1" } }, body: undefined })(path, init);
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderDock();
    const card = await screen.findByTestId("knowledge-suggestion");
    const accept = within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    fireEvent.click(accept);
    const alert = await within(card).findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.actionFailed"))).toBeTruthy();
    await waitFor(() => expect((accept as HTMLButtonElement).disabled).toBe(false));
    // The 409's refetch keeps the card standing — the queue is the truth.
    expect(screen.getAllByTestId("knowledge-suggestion")).toHaveLength(1);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/suggestions/{suggestion_id}/accept", { params: { path: { suggestion_id: "s1" } } });
  });

  it("two accepts in flight keep both cards busy — and a refusal names its own card alone", async () => {
    // The suggestion cards ride the same shared observers as the findings:
    // two accepts in flight must keep BOTH cards' faces honest, and the
    // refusal of one must never paint the other.
    suggestions = [suggestionRow(), S2];
    const answers = new Map<string, (value: ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/accept", 200>> | ReturnType<typeof reply.post<"/api/knowledge/suggestions/{suggestion_id}/accept", 409>>) => void>();
    const acceptTemplate = reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 200, { entity: entityRow({ id: "e-new" }), skipped_relations: [] });
    api.POST.mockImplementation((path: string, init: { params: { path: { suggestion_id: string } } }) => {
      if (path !== "/api/knowledge/suggestions/{suggestion_id}/accept") throw new Error(`unexpected POST: ${path}`);
      const suggestionId = init.params.path.suggestion_id;
      strictReply(acceptTemplate, { params: { path: { suggestion_id: suggestionId } }, body: undefined })(path, init);
      return new Promise((resolve) => {
        answers.set(suggestionId, (answer) => resolve(answer));
      });
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-suggestion");
    const first = within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    const second = within(cards[1]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") });
    fireEvent.click(first);
    await waitFor(() => expect((first as HTMLButtonElement).disabled).toBe(true));
    fireEvent.click(second);
    await waitFor(() => expect((second as HTMLButtonElement).disabled).toBe(true));
    // BOTH busy faces stand under concurrency — the second click repaints
    // neither card idle while its own accept still flies.
    expect((first as HTMLButtonElement).disabled).toBe(true);
    expect(first.getAttribute("aria-busy")).toBe("true");
    expect(second.getAttribute("aria-busy")).toBe("true");
    // The second card's refusal names its own card alone.
    answers.get("s2")?.(reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 409, { detail: "suggestion already reviewed" }));
    const refusal = await within(cards[1]!).findByRole("alert");
    expect(within(refusal).getByText(catalogText(de, "knowledge.dock.actionFailed"))).toBeTruthy();
    expect(within(cards[0]!).queryByRole("alert")).toBeNull();
    expect((first as HTMLButtonElement).disabled).toBe(true);
    // The first card's answer settles its own card; the queue refetches.
    suggestions = [S2];
    answers.get("s1")?.(reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 200, { entity: entityRow({ id: "e-new", name: "Dr. Maya Chen" }), skipped_relations: [] }));
    await waitFor(() => expect(screen.getAllByTestId("knowledge-suggestion")).toHaveLength(1));
    expect(screen.getByText("Resonanz-Transmitter")).toBeTruthy();
  });

  it("accept announces the relations it could not place — once, and the next decision clears it", async () => {
    suggestions = [suggestionRow(), S2];
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/suggestions/{suggestion_id}/accept") {
        const accepted: Accept = {
          entity: entityRow({ id: "e-new", name: "Dr. Maya Chen" }),
          skipped_relations: [{ target_name: "Horizon Station", relation_type: "located_in" }],
        };
        return strictReply(reply.post("/api/knowledge/suggestions/{suggestion_id}/accept", 200, accepted), { params: { path: { suggestion_id: "s1" } }, body: undefined })(path, init);
      }
      if (path === "/api/knowledge/suggestions/{suggestion_id}/discard") {
        return strictReply(reply.post("/api/knowledge/suggestions/{suggestion_id}/discard", 200, suggestionRow({ id: "s2", status: "discarded" })), { params: { path: { suggestion_id: "s2" } }, body: undefined })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    const cards = await screen.findAllByTestId("knowledge-suggestion");
    suggestions = [S2];
    fireEvent.click(within(cards[0]!).getByRole("button", { name: catalogText(de, "knowledge.dock.accept") }));
    // The skip is transient (D8): announced once, naming the target the
    // accept could not reach — persisted nowhere. The literal is the
    // catalog's own one-form with the name filled in.
    expect(await screen.findByText("Eine Beziehung konnte nicht gesetzt werden: Horizon Station")).toBeTruthy();
    // The next decision clears the note — it belongs to the one accept.
    suggestions = [];
    const remaining = await screen.findByTestId("knowledge-suggestion");
    fireEvent.click(within(remaining).getByRole("button", { name: catalogText(de, "knowledge.dock.discard") }));
    await waitFor(() => expect(screen.queryByText(/konnte nicht gesetzt werden/)).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/suggestions/{suggestion_id}/accept", { params: { path: { suggestion_id: "s1" } } });
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/suggestions/{suggestion_id}/discard", { params: { path: { suggestion_id: "s2" } } });
    expect(await returnedStatus(api.POST, 0)).toBe(200);
    expect(await returnedStatus(api.POST, 1)).toBe(200);
  });

  it("an empty queue reads as spent — the quiet empty face, not an outage", async () => {
    suggestions = [];
    await renderDock();
    expect(await screen.findByTestId("knowledge-suggestions-empty")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.dock.suggestionsEmpty"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-suggestion")).toBeNull();
  });

  it("a pending ask shows the loading face, never an invented card", async () => {
    let resolveSuggestions: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/suggestions", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/suggestions") {
        return new Promise((resolve) => {
          resolveSuggestions = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDock();
    expect(await screen.findByText(catalogText(de, "knowledge.dock.suggestionsLoading"))).toBeTruthy();
    expect(screen.queryByTestId("knowledge-suggestion")).toBeNull();
    resolveSuggestions(reply.get("/api/knowledge/novels/{novel_id}/suggestions", 200, [suggestionRow()]));
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
  });

  it("an unavailable queue names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/suggestions") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/suggestions", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDock();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.suggestionsFailed"))).toBeTruthy();
    suggestions = [suggestionRow()];
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.dock.retry") }));
    expect(await screen.findByTestId("knowledge-suggestion")).toBeTruthy();
  });
});

describe("the dock's heading outline stays beneath the inspector", () => {
  it("the finding and suggestion titles are level three — no skip from the dock's h2", async () => {
    suggestions = [suggestionRow()];
    await renderDock();
    const findings = await screen.findAllByTestId("knowledge-finding");
    const suggestion = await screen.findByTestId("knowledge-suggestion");
    for (const card of [...findings, suggestion]) {
      expect(within(card).getByRole("heading").tagName).toBe("H3");
    }
    // The whole knowledge subtree under the inspector's h2 carries no skip.
    const dock = screen.getByTestId("knowledge-dock");
    for (const heading of within(dock).getAllByRole("heading")) {
      expect(heading.tagName).toBe("H3");
    }
  });
});

describe("the face speaks du-tone in every catalog — no German fallback", () => {
  it("the English face speaks the English catalog's own copy", async () => {
    applyLocale("en");
    queue = [findingRow()];
    await renderDock();
    const card = await screen.findByTestId("knowledge-finding");
    expect(within(card).getByRole("button", { name: "Acknowledge" })).toBeTruthy();
    expect(within(card).getByRole("button", { name: "Dismiss" })).toBeTruthy();
    expect(within(card).getByText("Conflict")).toBeTruthy();
    expect(screen.getByRole("button", { name: en["knowledge.check-consistency.title"] })).toBeTruthy();
    expect(screen.getByText("1 open finding")).toBeTruthy();
    expect(screen.queryByText("Zur Kenntnis nehmen")).toBeNull();
    expect(screen.queryByText("Konsistenz prüfen")).toBeNull();
  });

  it("the English chips and review speak the English catalog too", async () => {
    applyLocale("en");
    suggestions = [suggestionRow()];
    await renderDock();
    const chips = await screen.findAllByTestId("knowledge-entity-chip");
    expect(within(chips[0]!).getByText("Character")).toBeTruthy();
    expect(screen.getByText("2 entities")).toBeTruthy();
    expect(screen.getByRole("button", { name: en["knowledge.dock.extract"] })).toBeTruthy();
    const card = await screen.findByTestId("knowledge-suggestion");
    expect(within(card).getByRole("button", { name: "Accept" })).toBeTruthy();
    expect(within(card).getByRole("button", { name: "Discard" })).toBeTruthy();
    expect(within(card).getByText("Suggestion")).toBeTruthy();
    expect(within(card).getByText("Located in")).toBeTruthy();
    expect(screen.queryByText("Übernehmen")).toBeNull();
    expect(screen.queryByText("Kapitel extrahieren")).toBeNull();
  });

  it("the French face speaks the French catalog's own copy", async () => {
    applyLocale("fr");
    queue = [];
    await renderDock();
    const empty = await screen.findByTestId("knowledge-empty");
    expect(within(empty).getByText("Aucune fracture ouverte")).toBeTruthy();
    expect(screen.getByRole("button", { name: catalogText(fr, "knowledge.check-consistency.title") })).toBeTruthy();
    // French plural rules count 0 as „one" — the locale's own rule, not
    // the German other-form (the i18n gate's per-locale plural pin).
    expect(screen.getByText("0 constat ouvert")).toBeTruthy();
    expect(screen.queryByText("Keine offenen Brüche")).toBeNull();
  });

  it("the French chips count zero as one — the locale's own plural rule", async () => {
    applyLocale("fr");
    entities = [];
    await renderDock();
    expect(await screen.findByText("0 entité")).toBeTruthy();
    expect(screen.getByRole("button", { name: catalogText(fr, "knowledge.dock.extract") })).toBeTruthy();
    const chipEmpty = await screen.findByTestId("knowledge-entities-empty");
    expect(within(chipEmpty).getByText("Aucune entité pour l'instant")).toBeTruthy();
    expect(screen.queryByText("Noch keine Entitäten")).toBeNull();
  });

  it("the three catalogs carry the face's keys in parity, each translated", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge."));
    expect(keys.length).toBeGreaterThan(0);
    for (const key of keys) {
      for (const locale of ["en", "fr"] as const) {
        expect(catalogText(merged[locale], key as keyof Catalog), `${locale}/${key}`).toBeTruthy();
      }
    }
    const translated = [
      "knowledge.dock.accept",
      "knowledge.dock.acknowledge",
      "knowledge.check-consistency.title",
      "knowledge.dock.checkBusy",
      "knowledge.dock.discard",
      "knowledge.dock.dismiss",
      "knowledge.dock.empty",
      "knowledge.dock.emptyNote",
      "knowledge.dock.entities",
      "knowledge.dock.entitiesEmpty",
      "knowledge.dock.extract",
      "knowledge.dock.extractBusy",
      "knowledge.dock.extraction",
      "knowledge.dock.planBody",
      "knowledge.dock.planBusy",
      "knowledge.dock.planCheckTitle",
      "knowledge.dock.planConfirm",
      "knowledge.dock.planCost",
      "knowledge.dock.planCostUnknown",
      "knowledge.dock.planExtractTitle",
      "knowledge.dock.planFrame",
      "knowledge.dock.planSegment",
      "knowledge.dock.planSegments",
      "knowledge.dock.runPartialNote",
      "knowledge.dock.suggestion",
      "knowledge.dock.suggestionsEmpty",
      "knowledge.dockTitle",
      "knowledge.heading",
      "knowledge.type.character",
      "knowledge.relation.located_in",
    ] as const;
    for (const key of translated) {
      expect(en[key], key).not.toBe(catalogText(de, key));
      expect(catalogText(fr, key), key).not.toBe(catalogText(de, key));
    }
  });

  it("the German copy keeps the du register — no Sie form sneaks in", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    for (const [key, value] of Object.entries(deCatalog)) {
      if (!key.startsWith("knowledge.")) continue;
      expect(value, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre)\b/);
    }
    // The du forms are present, not merely the absence of Sie.
    expect(catalogText(de, "knowledge.dock.emptyNote")).toContain("deinem");
    expect(catalogText(de, "knowledge.dock.actionFailed")).toContain("Versuche");
    expect(catalogText(de, "knowledge.dock.entitiesEmptyNote")).toContain("deinem");
    expect(catalogText(de, "knowledge.dock.extractFailed")).toContain("Versuche");
  });
});

describe("Task 7: the dock's decision doors meet the dense floor (D3, #1388)", () => {
  it("the finding decision buttons carry min-h-6 and name their transitions", async () => {
    queue = [findingRow()];
    entities = [entityRow()];
    suggestions = [];
    chapters = [CH2];
    jobStatus = "succeeded";
    await renderDock();
    const acknowledge = await screen.findByRole("button", { name: new RegExp(catalogText(de, "knowledge.dock.acknowledge")) });
    expect(acknowledge.className).toContain("min-h-6");
    expect(acknowledge.className).not.toContain("transition-all");
    const dismiss = screen.getByRole("button", { name: new RegExp(catalogText(de, "knowledge.dock.dismiss")) });
    expect(dismiss.className).toContain("min-h-6");
  });
});

describe("Task 2: the run history section", () => {
  beforeEach(() => {
    scrollIntoViewSpy = vi.fn();
    (window.HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView = scrollIntoViewSpy;
  });

  it("lists runs newest-first with the kind's count and usage line", async () => {
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain(catalogText(de, "knowledge.dock.runCheck"));
    expect(rows[0]!.textContent).toContain("2 Befunde");
    expect(rows[0]!.textContent).toContain("$0.0042");
    expect(rows[0]!.textContent).toContain("2 Aufrufe");
    // The extraction row carries its suggestions count — never a 0 findings.
    expect(rows[1]!.textContent).toContain(catalogText(de, "knowledge.dock.runExtract"));
    expect(rows[1]!.textContent).toContain("3 Vorschläge");
    expect(rows[1]!.textContent).not.toContain("0 Befunde");
  });

  it("filters by analysis chip via the literal analysis value", async () => {
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    fireEvent.click(
      within(section).getByRole("button", { name: catalogText(de, "knowledge.dock.runExtract") }),
    );
    await waitFor(() => {
      const calls = api.GET.mock.calls.filter(
        ([path]) => path === "/api/knowledge/novels/{novel_id}/runs",
      );
      const last = calls[calls.length - 1]?.[1] as
        | { params?: { query?: { analysis?: string | null; limit?: number } } }
        | undefined;
      expect(last?.params?.query?.analysis).toBe("knowledge.extract-entities");
      expect(last?.params?.query?.limit).toBe(200);
    });
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows).toHaveLength(1);
    expect(rows[0]!.textContent).toContain("3 Vorschläge");
  });

  it("shows no truncation note below the 200 cap", async () => {
    runs = Array.from({ length: 199 }, (_, i) => runRow({ id: `r${i}` }));
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    await within(section).findAllByTestId("knowledge-run");
    expect(
      within(section).queryByText(catalogText(de, "knowledge.dock.runsTruncated")),
    ).toBeNull();
  });

  it("shows the truncation note at the 200 cap", async () => {
    runs = Array.from({ length: 200 }, (_, i) => runRow({ id: `r${i}` }));
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    expect(
      await within(section).findByText(catalogText(de, "knowledge.dock.runsTruncated")),
    ).toBeTruthy();
  });

  it("opens a run's detail: outcome by kind, sources, snapshot usage, findings references", async () => {
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText("2 Befunde");
    expect(detail.textContent).toContain("2 Befunde");
    // Inline: the detail sits in the list, directly under its row.
    expect(detail.parentElement?.tagName).toBe("LI");
    // Fingerprints show shortened — the 64-char hash never floods the panel.
    expect(detail.textContent).toContain("a1b2c3d4…");
    expect(detail.textContent).not.toContain(
      "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
    );
    // Statuses speak the catalog, not backend tokens.
    expect(within(detail).getByText("offen")).toBeTruthy();
    expect(detail.textContent).toContain("knowledge.check-consistency");
    expect(detail.textContent).toContain("gpt-5-mini");
    expect(detail.textContent).toContain("7f3a1111");
    expect(detail.textContent).toContain("9e1c2222");
    expect(detail.textContent).toContain("12.480");
    // The short source labels expose the full identifiers (title).
    expect(within(detail).getByText("7f3a1111…").getAttribute("title")).toBe(
      "7f3a1111-2222-3333-4444-555555555555",
    );
    expect(within(detail).getByText("9e1c2222…").getAttribute("title")).toBe(
      "9e1c2222222222222222222222222222222222222222222222222222222222222222",
    );
    expect(detail.textContent).toContain("2 Aufrufe");
    expect(detail.textContent).toContain("1 Fehler");
    expect(detail.textContent).toContain("$0.0042");
    expect(detail.textContent).toContain("Stationsbezeichnung uneinheitlich");
    expect(screen.queryByText(/SECRET/)).toBeNull();
  });

  it("renders unrecorded figures as unrecorded, never 0", async () => {
    runs = [DETERMINISTIC_RUN];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows[0]!.textContent).toContain(catalogText(de, "knowledge.dock.runStatusUnknown"));
    expect(rows[0]!.textContent).toContain(catalogText(de, "knowledge.dock.runUnrecorded"));
    expect(rows[0]!.textContent).not.toContain("$0");
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText(/0 Aufrufe/);
    expect(detail.textContent).toContain("0 Aufrufe");
    expect(detail.textContent).toContain(catalogText(de, "knowledge.dock.runUnrecorded"));
    expect(detail.textContent).not.toContain("$0");
  });

  it("opens a run from the finding card even when it is not in the loaded list", async () => {
    queue = [findingRow({ run_id: "r-door" })];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    await within(section).findAllByTestId("knowledge-run");
    // The extraction filter hides check runs — the door still opens this one.
    fireEvent.click(
      within(section).getByRole("button", { name: catalogText(de, "knowledge.dock.runExtract") }),
    );
    const card = await screen.findByTestId("knowledge-finding");
    fireEvent.click(
      within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.viewRun") }),
    );
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText("1 Befund");
    expect(detail.textContent).toContain("1 Befund");
    // Not in the loaded list: the detail stands at the section's top,
    // and the door scrolled it into view.
    expect(detail.parentElement?.tagName).toBe("SECTION");
    await waitFor(() => expect(scrollIntoViewSpy).toHaveBeenCalled());
    const chip = within(section).getByRole("button", {
      name: catalogText(de, "knowledge.dock.runExtract"),
    });
    expect(chip.getAttribute("aria-pressed")).toBe("true");
  });

  it("the door still opens while the list itself is unavailable", async () => {
    queue = [findingRow({ run_id: "r-door" })];
    runsFail = true;
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    expect(
      await within(section).findByText(catalogText(de, "knowledge.dock.runsFailed")),
    ).toBeTruthy();
    const card = await screen.findByTestId("knowledge-finding");
    fireEvent.click(
      within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.viewRun") }),
    );
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText("1 Befund");
    expect(detail.textContent).toContain("1 Befund");
  });

  it("jumps from a findings reference to its card, and renders text when the card is gone", async () => {
    const face = await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText(/Stationsbezeichnung uneinheitlich/);
    fireEvent.click(
      within(detail).getByRole("button", { name: /Stationsbezeichnung uneinheitlich/ }),
    );
    const card = (await screen.findAllByTestId("knowledge-finding"))[0]!;
    await waitFor(() => expect(card.getAttribute("data-highlighted") ).toBe("true"));
    // The card this reference names was decided elsewhere; the dock is
    // opened fresh (the 30 s staleTime would otherwise replay the old
    // queue from the cache): the reference stays, as text.
    face.unmount();
    queryClient.clear();
    queue = [F2];
    await renderDock();
    const section2 = await screen.findByTestId("knowledge-runs");
    const rows2 = await within(section2).findAllByTestId("knowledge-run");
    fireEvent.click(rows2[0]!);
    const detail2 = await within(section2).findByTestId("knowledge-run-detail");
    await within(detail2).findByText(/Stationsbezeichnung uneinheitlich/);
    // The card left with the refetch (the cache still held it on mount).
    await waitFor(() => expect(screen.getAllByTestId("knowledge-finding")).toHaveLength(1));
    // No card to jump to: the reference is text, not a button that does nothing.
    expect(
      within(detail2).queryByRole("button", { name: /Stationsbezeichnung uneinheitlich/ }),
    ).toBeNull();
    expect(detail2.textContent).toContain("Stationsbezeichnung uneinheitlich");
    expect(detail2.textContent).toContain("offen");
  });

  it("names an extraction's truncation as an input limit, never a shortened result", async () => {
    runDetails.r2 = {
      ...extractDetail(),
      outcome: { suggestions: 3, truncated: true, run_id: "r2" },
    };
    runs = [{ ...EXTRACT_RUN, outcome: { suggestions: 3, truncated: true, run_id: "r2" } }];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows[0]!.textContent).toContain(catalogText(de, "knowledge.dock.runOutcomeTruncated"));
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText("3 Vorschläge");
    expect(detail.textContent).toContain(catalogText(de, "knowledge.dock.runOutcomeTruncated"));
    expect(catalogText(de, "knowledge.dock.runOutcomeTruncated")).not.toContain("Ergebnis");
  });

  it("names the chapters a check skipped instead of reading as clean", async () => {
    const skipped: Run = runRow({
      id: "r5",
      outcome: {
        findings: 0,
        skipped_chapters: [
          { position: 1, title: "Später" },
          { position: 2, title: "" },
        ],
        run_id: "r5",
      },
      findings_count: 0,
      sources_count: 0,
    });
    runs = [skipped];
    runDetails.r5 = { ...skipped, sources: [], findings: [] };
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    // The row itself says it: zero findings is not a clean book here.
    expect(rows[0]!.textContent).toContain("2 Kapitel nicht geprüft");
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText(/2 Kapitel nicht geprüft/);
    expect(detail.textContent).toContain("Kapitel 2: Später");
    // An untitled chapter shows its position and the honest fallback.
    expect(detail.textContent).toContain("Kapitel 3: Ohne Titel");
  });

  it("an older outcome without skipped chapters renders no skip note", async () => {
    runs = [DETERMINISTIC_RUN];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows[0]!.textContent).not.toMatch(/nicht geprüft/);
  });

  it("renders omitted figures as unrecorded beside recorded calls", async () => {
    runs = [
      runRow({
        id: "r4",
        usage: {
          calls: 1,
          errors: 0,
          input_tokens: null,
          output_tokens: null,
          cost_usd: null,
          latency_ms: 10,
        },
        outcome: { findings: 0, run_id: "r4" },
      }),
    ];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    expect(rows[0]!.textContent).toContain("1 Aufruf");
    expect(rows[0]!.textContent).toContain(catalogText(de, "knowledge.dock.runUnrecorded"));
    expect(rows[0]!.textContent).not.toContain("$0");
  });

  it("refreshes an open detail after a finding decision", async () => {
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const rows = await within(section).findAllByTestId("knowledge-run");
    fireEvent.click(rows[0]!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await within(detail).findByText(/Stationsbezeichnung uneinheitlich/);
    const before = reads("/api/knowledge/runs/{run_id}");
    const card = (await screen.findAllByTestId("knowledge-finding"))[0]!;
    fireEvent.click(
      within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.acknowledge") }),
    );
    await waitFor(() =>
      expect(reads("/api/knowledge/runs/{run_id}")).toBeGreaterThan(before),
    );
  });

  it("shows the empty face for the section only", async () => {
    runs = [];
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    expect(
      await within(section).findByText(catalogText(de, "knowledge.dock.runsEmpty")),
    ).toBeTruthy();
    expect(await screen.findAllByTestId("knowledge-finding")).toHaveLength(2);
  });

  it("shows the error face inside the detail on a stale run id (404)", async () => {
    queue = [findingRow({ run_id: "r-gone" })];
    await renderDock();
    const card = await screen.findByTestId("knowledge-finding");
    fireEvent.click(
      within(card).getByRole("button", { name: catalogText(de, "knowledge.dock.viewRun") }),
    );
    const section = await screen.findByTestId("knowledge-runs");
    const detail = await within(section).findByTestId("knowledge-run-detail");
    expect(
      await within(detail).findByText(catalogText(de, "knowledge.dock.runDetailFailed")),
    ).toBeTruthy();
    expect(await screen.findAllByTestId("knowledge-finding")).toHaveLength(1);
    // The error face closes like any other detail state.
    fireEvent.click(
      within(detail).getByRole("button", { name: catalogText(de, "knowledge.dock.runClose") }),
    );
    await waitFor(() => expect(screen.queryByTestId("knowledge-run-detail")).toBeNull());
  });
});

describe("the plan preview and confirmation flow", () => {
  it.each([
    [
      "consistency",
      "knowledge.check-consistency.title",
      "knowledge.dock.checkFailed",
      "/api/knowledge/consistency/{novel_id}",
    ],
    [
      "extraction",
      "knowledge.dock.extract",
      "knowledge.dock.extractFailed",
      "/api/knowledge/extraction/{novel_id}",
    ],
  ] as const)("names an unverifiable saved plan from the %s job", async (lane, title, generic, endpoint) => {
    jobKind = lane;
    jobStatus = "failed";
    jobError = "proposal-stale";
    await renderDock();
    const trigger = await screen.findByRole("button", { name: catalogText(de, title) });
    fireEvent.click(trigger);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dock.savedPlanUnverified"))).toBeTruthy();
    expect(within(alert).queryByText(catalogText(de, generic))).toBeNull();
    expect(within(alert).queryByText("proposal-stale")).toBeNull();
    await waitFor(() => {
      expect(checkIsDisabled(trigger)).toBe(false);
      expect((trigger as HTMLButtonElement).disabled).toBe(false);
    });
    expect(api.POST.mock.calls.filter(([path]) => path === endpoint)).toHaveLength(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a single-call check goes straight to enqueue with the digest and no dialog", async () => {
    await renderDock();
    const trigger = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.check-consistency.title"),
    });
    fireEvent.click(trigger);
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/consistency/{novel_id}",
      );
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { plan_digest: CHECK_DIGEST },
      });
    });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(reads("/api/knowledge/consistency/{novel_id}/plan")).toBe(1);
  });

  it("a single-call extraction goes straight to enqueue with the digest and no dialog", async () => {
    await renderDock();
    const trigger = await screen.findByRole("button", {
      name: catalogText(de, "knowledge.dock.extract"),
    });
    fireEvent.click(trigger);
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/extraction/{novel_id}",
      );
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
      });
    });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(reads("/api/knowledge/extraction/{novel_id}/plan")).toBe(1);
  });

  it("a multi-call check dialog shows the retry frame, cost and segments; cancel posts nothing", async () => {
    checkPlan = planRow({
      analysis: "knowledge.check-consistency",
      planned_calls: 2,
      max_calls: 8,
      estimated_cost_usd: 0.012345,
      segments: [
        {
          chapter_id: "c1",
          position: 0,
          title: "Die Frequenz",
          start: 0,
          end: 6000,
          chars: 6000,
          call: 0,
        },
        {
          chapter_id: CH2.id,
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planCheckTitle"))).toBeTruthy();
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planFrame", { max: 8, answerRetries: 1, jobAttempts: 2 }),
      ),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planCost", {
          cost:
            "$" +
            formatNumber(0.012345, { minimumFractionDigits: 2, maximumFractionDigits: 6 }),
        }),
      ),
    ).toBeTruthy();
    expect(within(dialog).getByText(t("knowledge.dock.planSegments"))).toBeTruthy();
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planSegment", {
          position: 1,
          title: "Die Frequenz",
          start: 0,
          end: 6000,
          call: 1,
        }),
      ),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planSegment", {
          position: 2,
          title: CH2.title,
          start: 0,
          end: 4000,
          call: 2,
        }),
      ),
    ).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(
      api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/consistency/{novel_id}"),
    ).toHaveLength(0);
  });

  it("a multi-call extraction dialog names an unknown price and confirm posts the digest", async () => {
    extractPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      estimated_cost_usd: null,
      segments: [
        {
          chapter_id: CH2.id,
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 5000,
          chars: 5000,
          call: 0,
        },
        {
          chapter_id: CH2.id,
          position: CH2.position,
          title: CH2.title,
          start: 5000,
          end: 9000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planExtractTitle"))).toBeTruthy();
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    expect(within(dialog).getByText(t("knowledge.dock.planCostUnknown"))).toBeTruthy();
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planSegment", {
          position: 2,
          title: CH2.title,
          start: 5000,
          end: 9000,
          call: 2,
        }),
      ),
    ).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/extraction/{novel_id}",
      );
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
      });
    });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("a stale enqueue refusal refetches the preview and reopens the dialog with the fresh plan", async () => {
    checkPlan = planRow({
      analysis: "knowledge.check-consistency",
      planned_calls: 2,
      max_calls: 8,
      segments: [
        {
          chapter_id: "c1",
          position: 0,
          title: "Die Frequenz",
          start: 0,
          end: 6000,
          chars: 6000,
          call: 0,
        },
        {
          chapter_id: CH2.id,
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    let posts = 0;
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        posts += 1;
        if (posts === 1) {
          checkPlan = planRow({
            analysis: "knowledge.check-consistency",
            planned_calls: 3,
            max_calls: 12,
            plan_digest: FRESH_DIGEST,
            segments: [
              {
                chapter_id: "c1",
                position: 0,
                title: "Die Frequenz",
                start: 0,
                end: 6000,
                chars: 6000,
                call: 0,
              },
              {
                chapter_id: CH2.id,
                position: CH2.position,
                title: CH2.title,
                start: 0,
                end: 4000,
                chars: 4000,
                call: 1,
              },
              {
                chapter_id: CH2.id,
                position: CH2.position,
                title: CH2.title,
                start: 4000,
                end: 8000,
                chars: 4000,
                call: 2,
              },
            ],
          });
          return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, {
            detail: { code: "proposal-stale", detail: "scope changed" },
          }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
        }
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 202, { job_id: "j-new" }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: FRESH_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => {
      dialog = screen.getByRole("alertdialog");
      expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 3 }))).toBeTruthy();
    });
    expect(posts).toBe(1);
    expect(reads("/api/knowledge/consistency/{novel_id}/plan")).toBe(2);
    expect(reads("/api/jobs/{job_id}")).toBe(0);
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
    expect(
      within(dialog).getByText(
        t("knowledge.dock.planSegment", {
          position: 2,
          title: CH2.title,
          start: 4000,
          end: 8000,
          call: 3,
        }),
      ),
    ).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => {
      const calls = api.POST.mock.calls.filter(
        ([path]) => path === "/api/knowledge/consistency/{novel_id}",
      );
      expect(calls).toHaveLength(2);
      expect(calls[1]?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { plan_digest: FRESH_DIGEST },
      });
    });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("a budget-refused preview shows the localized budget sentence and enqueues nothing", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (
        path === "/api/knowledge/consistency/{novel_id}/plan" ||
        path === "/api/knowledge/extraction/{novel_id}/plan"
      ) {
        const target =
          path === "/api/knowledge/consistency/{novel_id}/plan"
            ? reply.get("/api/knowledge/consistency/{novel_id}/plan", 409, {
                detail: { code: "budget-refused", detail: "no room" },
              })
            : reply.get("/api/knowledge/extraction/{novel_id}/plan", 409, {
                detail: { code: "budget-refused", detail: "no room" },
              });
        return target;
      }
      return baseGet(path);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    await waitFor(() => {
      expect(screen.getAllByText(catalogText(de, "errors.budgetRefused")).length).toBeGreaterThan(0);
    });
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    await waitFor(() => {
      expect(screen.getAllByText(catalogText(de, "errors.budgetRefused"))).toHaveLength(2);
    });
    expect(
      api.POST.mock.calls.filter(
        ([path]) =>
          path === "/api/knowledge/consistency/{novel_id}" ||
          path === "/api/knowledge/extraction/{novel_id}",
      ),
    ).toHaveLength(0);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a prompt-refused preview shows the prompt sentence for both triggers and enqueues nothing", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/knowledge/consistency/{novel_id}/plan") {
        return reply.get("/api/knowledge/consistency/{novel_id}/plan", 409, {
          detail: { code: "prompt-refused", detail: "bad override" },
        });
      }
      if (path === "/api/knowledge/extraction/{novel_id}/plan") {
        return reply.get("/api/knowledge/extraction/{novel_id}/plan", 409, {
          detail: { code: "prompt-refused", detail: "bad override" },
        });
      }
      return baseGet(path);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    await waitFor(() => {
      expect(
        screen.getAllByText(catalogText(de, "errors.promptUnavailable")).length,
      ).toBeGreaterThan(0);
    });
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    await waitFor(() => {
      expect(screen.getAllByText(catalogText(de, "errors.promptUnavailable"))).toHaveLength(2);
    });
    expect(
      api.POST.mock.calls.filter(
        ([path]) =>
          path === "/api/knowledge/consistency/{novel_id}" ||
          path === "/api/knowledge/extraction/{novel_id}",
      ),
    ).toHaveLength(0);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a prompt-refused enqueue shows the prompt sentence for both triggers", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 409, {
          detail: { code: "prompt-refused", detail: "bad override" },
        }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
      }
      if (path === "/api/knowledge/extraction/{novel_id}") {
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, {
          detail: { code: "prompt-refused", detail: "bad override" },
        }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    await waitFor(() => {
      expect(
        screen.getAllByText(catalogText(de, "errors.promptUnavailable")).length,
      ).toBeGreaterThan(0);
    });
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    await waitFor(() => {
      expect(screen.getAllByText(catalogText(de, "errors.promptUnavailable"))).toHaveLength(2);
    });
    expect(
      api.POST.mock.calls.filter(
        ([path]) =>
          path === "/api/knowledge/consistency/{novel_id}" ||
          path === "/api/knowledge/extraction/{novel_id}",
      ),
    ).toHaveLength(2);
    expect(await returnedStatus(api.POST, 0)).toBe(409);
    expect(await returnedStatus(api.POST, 1)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/extraction/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
    });
  });

  it("an extraction confirmation posts the previewed chapter even if the active chapter changes", async () => {
    extractPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      segments: [
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 0,
        },
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 4000,
          end: 8000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planExtractTitle"))).toBeTruthy();
    chapters = [
      chapterRow(),
      CH2,
      chapterRow({
        id: "c3",
        position: 2,
        title: "Neues Kapitel",
        updated_at: "2026-11-20T10:00:00Z",
      }),
    ];
    void queryClient.invalidateQueries({ queryKey: ["chapters", NOVEL_ID] });
    await waitFor(() =>
      expect(
        screen.getByText(t("knowledge.dock.extractTarget", { title: "Neues Kapitel" })),
      ).toBeTruthy(),
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => {
      const call = api.POST.mock.calls.find(
        ([path]) => path === "/api/knowledge/extraction/{novel_id}",
      );
      expect(call?.[1]).toEqual({
        params: { path: { novel_id: NOVEL_ID } },
        body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
      });
    });
  });

  it("a stale extraction retry refetches the confirmed chapter, never the active one", async () => {
    const c2MultiPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      segments: [
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 0,
        },
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 4000,
          end: 8000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    extractPlan = c2MultiPlan;
    const freshPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      plan_digest: FRESH_DIGEST,
      segments: c2MultiPlan.segments,
    });
    const previewedChapterIds: string[] = [];
    let posts = 0;
    api.GET.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}/plan") {
        const chapterId = (
          init as { params?: { query?: { chapter_id?: string } } } | undefined
        )?.params?.query?.chapter_id;
        previewedChapterIds.push(String(chapterId));
      }
      return baseGet(path, init);
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        posts += 1;
        if (posts === 1) {
          extractPlan = freshPlan;
          return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, {
            detail: { code: "proposal-stale", detail: "scope changed" },
          }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
        }
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 202, { job_id: "j-fresh" }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: FRESH_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planExtractTitle"))).toBeTruthy();
    chapters = [
      chapterRow(),
      CH2,
      chapterRow({
        id: "c3",
        position: 2,
        title: "Neues Kapitel",
        updated_at: "2026-11-20T10:00:00Z",
      }),
    ];
    void queryClient.invalidateQueries({ queryKey: ["chapters", NOVEL_ID] });
    await waitFor(() =>
      expect(
        screen.getByText(t("knowledge.dock.extractTarget", { title: "Neues Kapitel" })),
      ).toBeTruthy(),
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => expect(posts).toBe(1));
    await waitFor(() => expect(previewedChapterIds).toEqual(["c2", "c2"]));
    dialog = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => expect(posts).toBe(2));
    const extractionCalls = api.POST.mock.calls.filter(
      ([path]) => path === "/api/knowledge/extraction/{novel_id}",
    );
    expect(extractionCalls).toHaveLength(2);
    expect(extractionCalls[0]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
    });
    expect(extractionCalls[1]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: FRESH_DIGEST },
    });
    expect(previewedChapterIds).not.toContain("c3");
    expect(await returnedStatus(api.POST, 0)).toBe(409);
    expect(await returnedStatus(api.POST, 1)).toBe(202);
  });

  it("a stale extraction refusal shows a shrunk one-call plan for confirmation and never resends it", async () => {
    const postPath = "/api/knowledge/extraction/{novel_id}";
    const planPath = "/api/knowledge/extraction/{novel_id}/plan";
    extractPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      segments: [
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 0,
        },
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 4000,
          end: 8000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    const fresh = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 1,
      max_calls: 4,
      plan_digest: FRESH_DIGEST,
    });
    let posts = 0;
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === postPath) {
        posts += 1;
        if (posts === 1) {
          extractPlan = fresh;
          return strictReply(reply.post(postPath, 409, {
            detail: { code: "proposal-stale", detail: "scope changed" },
          }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
        }
        return strictReply(reply.post(postPath, 202, { job_id: "j-fresh" }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: FRESH_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    // An ordinary open carries no refusal hint and announces nothing.
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    // The refreshed plan shrank to one call: it is shown again, never sent —
    // and the dialog says why the first confirmation did not start.
    await waitFor(() => {
      dialog = screen.getByRole("alertdialog");
      expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 1 }))).toBeTruthy();
      // The note arrives in place, in a status region that announces it.
      expect(within(dialog).getByRole("status").textContent).toBe(t("knowledge.dock.planRefreshed"));
    });
    const calls = () => api.POST.mock.calls.filter(([path]) => path === postPath);
    expect(calls()).toHaveLength(1);
    expect(reads(planPath)).toBe(2);
    // Only the explicit confirmation sends the refreshed plan — once.
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => expect(calls()).toHaveLength(2));
    expect(calls()[1]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: FRESH_DIGEST },
    });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls()).toHaveLength(2);
    expect(await returnedStatus(api.POST, 0)).toBe(409);
    expect(await returnedStatus(api.POST, 1)).toBe(202);
    expect(calls()[0]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
    });
  });

  it("the extraction refusal hint leaves with the closed dialog and stays away on the next ordinary open", async () => {
    const postPath = "/api/knowledge/extraction/{novel_id}";
    const extractButton = catalogText(de, "knowledge.dock.extract");
    // Both plans read alike: two calls, the same chapter. Only the digest differs.
    extractPlan = planRow({ analysis: "knowledge.extract-entities", planned_calls: 2, max_calls: 8 });
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      Promise.resolve(path === postPath
        ? strictReply(
            reply.post(postPath, 409, { detail: { code: "proposal-stale", detail: "scope changed" } }),
            { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } },
          )(path, init)
        : basePost(path, init)),
    );
    await renderDock();
    fireEvent.click(await screen.findByRole("button", { name: extractButton }));
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    fireEvent.click(within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }));
    await waitFor(() =>
      expect(within(dialog).getByRole("status").textContent).toBe(t("knowledge.dock.planRefreshed")),
    );
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    // Closing the dialog drops the hint; the next ordinary open shows the plan alone.
    fireEvent.click(within(dialog).getByRole("button", { name: t("knowledge.crud.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: extractButton }));
    dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    expect(api.POST.mock.calls.filter(([path]) => path === postPath)).toHaveLength(1);
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith(postPath, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
    });
  });

  it("a stale extraction retry fails without switching when the confirmed chapter is gone", async () => {
    extractPlan = planRow({
      analysis: "knowledge.extract-entities",
      planned_calls: 2,
      max_calls: 8,
      segments: [
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 0,
          end: 4000,
          chars: 4000,
          call: 0,
        },
        {
          chapter_id: "c2",
          position: CH2.position,
          title: CH2.title,
          start: 4000,
          end: 8000,
          chars: 4000,
          call: 1,
        },
      ],
    });
    const previewedChapterIds: string[] = [];
    let posts = 0;
    api.GET.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}/plan") {
        const chapterId = (
          init as { params?: { query?: { chapter_id?: string } } } | undefined
        )?.params?.query?.chapter_id;
        previewedChapterIds.push(String(chapterId));
        if (chapterId === "c2" && posts === 1) {
          return reply.get("/api/knowledge/extraction/{novel_id}/plan", 404, {
            detail: "novel or chapter not found",
          });
        }
      }
      return baseGet(path, init);
    });
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === "/api/knowledge/extraction/{novel_id}") {
        posts += 1;
        return strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 409, {
          detail: { code: "proposal-stale", detail: "scope changed" },
        }), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.dock.extract") }),
    );
    const dialog = await screen.findByRole("alertdialog");
    chapters = [
      chapterRow(),
      CH2,
      chapterRow({
        id: "c3",
        position: 2,
        title: "Neues Kapitel",
        updated_at: "2026-11-20T10:00:00Z",
      }),
    ];
    void queryClient.invalidateQueries({ queryKey: ["chapters", NOVEL_ID] });
    await waitFor(() =>
      expect(
        screen.getByText(t("knowledge.dock.extractTarget", { title: "Neues Kapitel" })),
      ).toBeTruthy(),
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => expect(posts).toBe(1));
    await waitFor(() => expect(previewedChapterIds).toEqual(["c2", "c2"]));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByText(catalogText(de, "knowledge.dock.extractFailed"))).toBeTruthy();
    expect(posts).toBe(1);
    expect(previewedChapterIds).not.toContain("c3");
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/extraction/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_id: "c2", plan_digest: EXTRACT_DIGEST },
    });
  });

  it("a stale refusal shows a shrunk one-call check for confirmation and never resends it", async () => {
    const postPath = "/api/knowledge/consistency/{novel_id}";
    const planPath = "/api/knowledge/consistency/{novel_id}/plan";
    checkPlan = planRow({ planned_calls: 2, max_calls: 8 });
    let posts = 0;
    api.POST.mockImplementation(async (path: string, init?: unknown) => {
      if (path === postPath) {
        posts += 1;
        if (posts === 1) {
          checkPlan = planRow({ planned_calls: 1, plan_digest: FRESH_DIGEST });
          return strictReply(reply.post(postPath, 409, {
            detail: { code: "proposal-stale", detail: "scope changed" },
          }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } })(path, init);
        }
        return strictReply(reply.post(postPath, 202, { job_id: "j-fresh" }), { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: FRESH_DIGEST } })(path, init);
      }
      return basePost(path, init);
    });
    await renderDock();
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "knowledge.check-consistency.title") }),
    );
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    // An ordinary open carries no refusal hint and announces nothing.
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    // The refreshed plan shrank to one call: it is shown again, never sent —
    // and the dialog says why the first confirmation did not start.
    await waitFor(() => {
      dialog = screen.getByRole("alertdialog");
      expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 1 }))).toBeTruthy();
      // The note arrives in place, in a status region that announces it.
      expect(within(dialog).getByRole("status").textContent).toBe(t("knowledge.dock.planRefreshed"));
    });
    const calls = () => api.POST.mock.calls.filter(([path]) => path === postPath);
    expect(calls()).toHaveLength(1);
    expect(availabilityReads()).toBe(2);
    expect(reads(planPath)).toBe(2);
    // Only the explicit confirmation sends the refreshed plan — once.
    fireEvent.click(
      within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }),
    );
    await waitFor(() => expect(calls()).toHaveLength(2));
    expect(calls()[1]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: FRESH_DIGEST },
    });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls()).toHaveLength(2);
    expect(await returnedStatus(api.POST, 0)).toBe(409);
    expect(await returnedStatus(api.POST, 1)).toBe(202);
    expect(calls()[0]?.[1]).toEqual({
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
  });

  it("the check refusal hint leaves with the closed dialog and stays away on the next ordinary open", async () => {
    const postPath = "/api/knowledge/consistency/{novel_id}";
    const checkButton = catalogText(de, "knowledge.check-consistency.title");
    // Both plans read alike: two calls. Only the digest differs.
    checkPlan = planRow({ planned_calls: 2, max_calls: 8 });
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      Promise.resolve(path === postPath
        ? strictReply(
            reply.post(postPath, 409, { detail: { code: "proposal-stale", detail: "scope changed" } }),
            { params: { path: { novel_id: NOVEL_ID } }, body: { plan_digest: CHECK_DIGEST } },
          )(path, init)
        : basePost(path, init)),
    );
    await renderDock();
    fireEvent.click(await screen.findByRole("button", { name: checkButton }));
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    fireEvent.click(within(dialog).getByRole("button", { name: t("knowledge.dock.planConfirm") }));
    await waitFor(() =>
      expect(within(dialog).getByRole("status").textContent).toBe(t("knowledge.dock.planRefreshed")),
    );
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    // Closing the dialog drops the hint; the next ordinary open shows the plan alone.
    fireEvent.click(within(dialog).getByRole("button", { name: t("knowledge.crud.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: checkButton }));
    dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(t("knowledge.dock.planBody", { count: 2 }))).toBeTruthy();
    expect(within(dialog).queryByText(t("knowledge.dock.planRefreshed"))).toBeNull();
    expect(within(dialog).queryByRole("status")?.textContent ?? "").toBe("");
    expect(api.POST.mock.calls.filter(([path]) => path === postPath)).toHaveLength(1);
    expect(await returnedStatus(api.POST)).toBe(409);
    expect(api.POST).toHaveBeenCalledWith(postPath, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { plan_digest: CHECK_DIGEST },
    });
  });
});

describe("Task 2: partial outcome notes", () => {
  it("a complete run with segments shows no skip, truncation or partial note", async () => {
    const complete = runRow({
      id: "r9",
      outcome: {
        findings: 1,
        run_id: "r9",
        calls: 2,
        segments: [
          { chapter_id: "c1", start: 0, end: 10, call: 0 },
          { chapter_id: "c1", start: 10, end: 20, call: 1 },
        ],
      },
      findings_count: 1,
    });
    runs = [complete];
    runDetails.r9 = { ...complete, sources: [], findings: [] };
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const [row] = await within(section).findAllByTestId("knowledge-run");
    expect(row!.textContent).not.toContain(catalogText(de, "knowledge.dock.runOutcomeTruncated"));
    expect(row!.textContent).not.toContain(t("knowledge.dock.runSkippedCount", { count: 1 }));
    expect(row!.textContent).not.toContain(
      t("knowledge.dock.runPartialNote", { failed: 2, completed: 1, planned: 2 }),
    );
    fireEvent.click(row!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    expect(detail.textContent).not.toContain(catalogText(de, "knowledge.dock.runOutcomeTruncated"));
    expect(detail.textContent).not.toMatch(/nicht geprüft/);
    expect(detail.textContent).not.toMatch(/Teilweise/);
  });

  it("a partial outcome shows the failed badge and the partial note in the row and detail", async () => {
    const partial = runRow({
      id: "r-partial",
      status: "failed",
      outcome: {
        partial: true,
        failed_call: 1,
        completed_calls: 1,
        planned_calls: 2,
        findings: 0,
        segments: [],
      },
      findings_count: 0,
      sources_count: 1,
    });
    runs = [partial];
    runDetails["r-partial"] = { ...partial, sources: [], findings: [] };
    await renderDock();
    const section = await screen.findByTestId("knowledge-runs");
    const [row] = await within(section).findAllByTestId("knowledge-run");
    expect(row!.textContent).toContain(catalogText(de, "knowledge.dock.runStatusFailed"));
    expect(row!.textContent).toContain(
      t("knowledge.dock.runPartialNote", { failed: 2, completed: 1, planned: 2 }),
    );
    fireEvent.click(row!);
    const detail = await within(section).findByTestId("knowledge-run-detail");
    await waitFor(() =>
      expect(detail.textContent).toContain(
        t("knowledge.dock.runPartialNote", { failed: 2, completed: 1, planned: 2 }),
      ),
    );
  });
});
