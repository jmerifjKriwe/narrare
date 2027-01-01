// @vitest-environment jsdom
/**
 * The workspace page (W4 Task 11) — the read-only scene-centric surface
 * under the real root route and the capability's own route table: the
 * setup gate, the three columns on the rows' own data, the last-edited
 * active scene, scene/chapter selection, the empty faces, the loading
 * skeleton, the error retry and the 404 degrade to the shelf. Only the
 * API client is mocked at its module boundary; the chrome stays real and
 * its book face reads the route param (Task 11's chrome seam).
 *
 * Task 13's CRUD legs: the create flow (empty book → chapter → empty
 * chapter face → scene → editor, D16's canonical path), the delete flows
 * (last scene → empty chapter; active scene → the neighbour; chapter →
 * the cascade and the next chapter), rename/metadata round-trips through
 * the dialogs, and the reorder contract (optimistic order, the 409's
 * stored-ids revert, the refusal's restore, the honest notice + retry).
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

// Full-suite load: each test file gets its own isolated worker, capped to
// half the box's parallelism locally and two on CI, while driving the whole
// chrome + TipTap + router in jsdom. This 5 s budget is a load allowance for
// every wait after the initial workspace heading, not lenience — a heading
// that never renders still fails the assertion (the solo runs and the E2E
// prove the render).
configure({ asyncUtilTimeout: 5000 });
// The populated workspace mounts the router, full chrome and TipTap, then
// waits on six independent reads. The default 5 s test budget can expire
// between two successful findBy calls when the full suite runs in parallel.
vi.setConfig({ testTimeout: 25_000 });
// The first populated-workspace heading in a fresh mount carries the whole
// cold chain: the setup-status query in beforeLoad, the lazy page chunk
// (preloaded in beforeAll), the novel/chapters/scenes reads and the first
// chrome + TipTap render. Every test clears the queryClient, so every mount
// pays the data/render chain. Measured under four CPU hogs on the four-core
// dev box (2026-12-14): 2.2-3.0 s after the preload, down from 3.3-4.9 s
// with the lazy module inside the wait; the preload itself takes 2.7-4.0 s.
// 12 s gives ~4x headroom over the measured post-preload wait and stays well
// below the 25 s test timeout; subsequent waits keep the 5 s budget.
const COLD_READY_TIMEOUT_MS = 12_000;

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

/** The overlay-contract probe (#1012): the page hands the editor its
 *  `overlayOpen` state, and the ghost's capture listener reads exactly that
 *  flag. Capture the latest props so one page-level leg can pin that the
 *  leave guard is part of it; the wrapper renders the real editor, so every
 *  other leg keeps its behavior. */
const editorProps = vi.hoisted(() => ({
  current: null as { overlayOpen?: boolean } | null,
  instance: null as unknown,
}));

vi.mock("./SceneEditor", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./SceneEditor")>();
  const RealSceneEditor = actual.SceneEditor;
  return {
    ...actual,
    SceneEditor: (props: Parameters<typeof RealSceneEditor>[0]) => {
      editorProps.current = props;
      return (
        <RealSceneEditor
          {...props}
          onReady={(editor) => {
            editorProps.instance = editor;
            props.onReady?.(editor);
          }}
        />
      );
    },
  };
});

import type {
  Activity,
  Chapter,
  Novel,
  ProposalRead,
  Scene,
  Storyboard,
} from "@shell/lib/api/client";
import { capabilityRoutes } from "@shell/lib/generated/routes";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { takeNovelDeletedElsewhere } from "./writingQuery";
import { rootRoute } from "@shell/routes/__root";
import { apiMock, reply, strictReply, type ExpectedCall } from "@shell/lib/test/api";
import { settings } from "@shell/lib/test/fixtures";
import { catalogText, de, en } from "@shell/lib/test/catalogs";

import { queueCleanup } from "./recoveryPrepare";
import { AUTOSAVE_DELAY_MS } from "./useAutosave";
import { requestDeskFocus, splitScenesInCache, undoSplitScenesInCache } from "./workspace";

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";

/** The words the held-clock case types and then hunts for on the wire: one
 *  literal. The keyboard gets it as typed, leading space and period included;
 *  the leak needle is its distinctive word, so a leaked body is caught
 *  whatever happens to its spacing or its period. */
const DRAFT_WORDS = " Ungesichert.";
const DRAFT_NEEDLE = DRAFT_WORDS.trim().replace(/\.$/, "");

// jsdom lays out nothing: Element geometry reports zeros, but Range geometry
// is simply missing — and ProseMirror reads Range rects whenever it scrolls
// a selection into view (after typing, after focus). Hand it the same zeros
// the elements already claim, so „nothing to scroll" is the only answer
// (the pre-rebuild ChapterEditor test's own polyfill).
const zeroRect = { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 } as DOMRect;
Range.prototype.getClientRects = (): DOMRectList => [zeroRect] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => zeroRect;

const api = apiMock();

function strictAt<T extends object>(path: string, init: unknown, answer: T, expected: ExpectedCall): T {
  return strictReply(answer, expected)(path, init);
}
async function expectReturned(mock: Mock, index: number, status: number, answer?: object) {
  expect(mock.mock.results[index]?.type).toBe("return");
  const delivered = await (mock.mock.results[index]?.value as Promise<{ response: Response }>);
  expect(delivered.response.status).toBe(status);
  if (answer !== undefined) expect(delivered).toBe(answer);
}

const NOVEL: Novel = {
  id: NOVEL_ID,
  title: "Dead Signal",
  genre: "Hard Sci-Fi / Mystery",
  blurb: null,
  author: "H. Calder",
  language: null,
  chapter_count: 2,
  word_count: 1855,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-14T10:00:00Z",
  last_exported_at: null,
  status: "draft",
  series_title: null,
  series_volume: null,
  inherit_series_voice: true,
  archived_at: null,
  target_words: 85000,
};

const CH1: Chapter = {
  id: "c1",
  novel_id: NOVEL_ID,
  title: "Ghost in the Machine",
  position: 0,
  scene_count: 2,
  target_words: null,
  word_count: 765,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-12T10:00:00Z",
};
const CH2: Chapter = {
  id: "c2",
  novel_id: NOVEL_ID,
  title: "Nevada Echoes",
  position: 1,
  scene_count: 1,
  target_words: null,
  word_count: 1090,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-11T10:00:00Z",
};

const S11: Scene = {
  id: "s11",
  chapter_id: "c1",
  title: "An Bord der Vanguard",
  body: "Die Vanguard glitt durch den Permafrost.",
  setting: null,
  story_time: null,
  position: 1,
  word_count: 342,
  body_version: "v-s11",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-11T08:00:00Z",
};
const S12: Scene = {
  id: "s12",
  chapter_id: "c1",
  title: "Das Signal im Permafrost",
  body: "Ich kalibrierte die Sensoren.\n\n»Quelle triangulieren«, befahl ich.",
  setting: "Forschungsstation 7",
  story_time: "27. Oktober 2094, 03:14 UTC",
  position: 2,
  word_count: 423,
  body_version: "v-s12",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-14T09:30:00Z",
};
const S21: Scene = {
  id: "s21",
  chapter_id: "c2",
  title: "Sub-Basement",
  body: "Unter der Station lag der Schacht.",
  setting: null,
  story_time: null,
  position: 1,
  word_count: 1090,
  body_version: "v-s21",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-12T07:00:00Z",
};

const DISPLACED_ENTRY = {
  id: "disp-v1",
  import_id: "imp-1",
  source_scene_id: "old-s",
  title: "Gerettete Szene",
  chapter_id: "c1",
  chapter_title: "Ghost in the Machine",
  position: 1,
  char_count: 35,
  content_hash: "hash-displaced",
  created_at: "2026-12-25T10:00:00Z",
};
const DISPLACED_DETAIL = {
  ...DISPLACED_ENTRY,
  text: "Geretteter Absatz.\n\nZweiter Absatz.",
};
const RESTORED_SCENE: Scene = {
  ...S11,
  id: "s-restored",
  chapter_id: "c2",
  title: "Gerettete Szene",
  body: "Geretteter Absatz.\n\nZweiter Absatz.",
  position: 2,
  word_count: 5,
  body_version: "v-restored",
  created_at: "2026-11-10T08:00:00Z",
  updated_at: "2026-11-10T09:00:00Z",
};
const RESTORED_LATEST: Scene = {
  ...RESTORED_SCENE,
  created_at: "2026-12-25T11:00:00Z",
  updated_at: "2026-12-25T11:00:00Z",
};

const ACTIVITY: Activity = {
  points: [],
  streak_days: 0,
  weekly_average: 0,
  today_words: 412,
  daily_goal_words: 500,
  goal_met: false,
  goal_remaining: 88,
  novels: [],
};

const STORYBOARD: Storyboard = {
  novel_id: NOVEL_ID,
  structure_id: "three-act",
  stages: [
    {
      key: "setup",
      title_key: "storyboard.stage.setup",
      from: 0,
      to: 0.25,
      chapters: [
        {
          chapter_id: "c1",
          title: "Ghost in the Machine",
          position: 0,
          stage_key: "setup",
          assignment_source: "suggested",
          sync_status: "planned",
          word_count: 765,
        },
      ],
    },
    { key: "confrontation", title_key: "storyboard.stage.confrontation", from: 0.25, to: 0.75, chapters: [] },
    { key: "resolution", title_key: "storyboard.stage.resolution", from: 0.75, to: 1, chapters: [] },
  ],
};

/** What each read answers; a test scripts failures or other populations. */
let novelAnswer: () => Promise<
  | ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}", 200>>
  | ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}", 404>>
  | ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}", 500>>
>;
let chaptersAnswer: () => Promise<ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}/chapters", 200>>>;
let scenesAnswer: (chapterId: string) => Promise<
  | ReturnType<typeof reply.get<"/api/writing/chapters/{chapter_id}/scenes", 200>>
  | ReturnType<typeof reply.get<"/api/writing/chapters/{chapter_id}/scenes", 500>>
>;
let activityAnswer: () => Promise<
  | ReturnType<typeof reply.get<"/api/writing/activity", 200>>
  | ReturnType<typeof reply.get<"/api/writing/activity", 422>>
>;
let storyboardAnswer: () => Promise<ReturnType<typeof reply.get<"/api/planning/novels/{novel_id}/storyboard", 200>>>;
let displacedAnswer: () => Promise<
  | ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}/displaced-scenes", 200>>
  | ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}/displaced-scenes", 404>>
>;
let displacedDetailAnswer: (
  versionId: string,
) => Promise<
  ReturnType<
    typeof reply.get<
      "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}",
      200
    >
  >
>;
let setupComplete: boolean;

// Task 13's write doors — each test scripts the answers it asserts on.
let postChapterAnswer: (init?: unknown) => Promise<
  | ReturnType<typeof reply.post<"/api/writing/novels/{novel_id}/chapters", 201>>
  | ReturnType<typeof reply.post<"/api/writing/novels/{novel_id}/chapters", 409>>
>;
let postSceneAnswer: (chapterId: string, init?: unknown) => Promise<ReturnType<typeof reply.post<"/api/writing/chapters/{chapter_id}/scenes", 201>>>;
let putChapterAnswer: (chapterId: string, body: unknown, init?: unknown) => Promise<ReturnType<typeof reply.put<"/api/writing/chapters/{chapter_id}", 200>>>;
let putSceneAnswer: (sceneId: string, body: unknown, init?: unknown) => Promise<
  | ReturnType<typeof reply.put<"/api/writing/scenes/{scene_id}", 200>>
  | ReturnType<typeof reply.put<"/api/writing/scenes/{scene_id}", 409>>
  | ReturnType<typeof reply.put<"/api/writing/scenes/{scene_id}", 500>>
>;
let chapterOrderAnswer: (body: { chapter_ids: string[] }, init?: unknown) => Promise<
  | ReturnType<typeof reply.put<"/api/writing/novels/{novel_id}/chapter-order", 204>>
  | ReturnType<typeof reply.put<"/api/writing/novels/{novel_id}/chapter-order", 409>>
  | ReturnType<typeof reply.put<"/api/writing/novels/{novel_id}/chapter-order", 404>>
>;
let sceneOrderAnswer: (chapterId: string, body: { ids: string[] }, init?: unknown) => Promise<ReturnType<typeof reply.put<"/api/writing/chapters/{chapter_id}/scene-order", 204>>>;
let deleteChapterAnswer: (chapterId: string, init?: unknown) => Promise<ReturnType<typeof reply.delete<"/api/writing/chapters/{chapter_id}", 204>>>;
let deleteSceneAnswer: (sceneId: string, init?: unknown) => Promise<ReturnType<typeof reply.delete<"/api/writing/scenes/{scene_id}", 204>>>;
let splitSceneAnswer: (
  sceneId: string,
  body: { title: string; before: string; after: string; expected_version?: string },
  init?: unknown,
) => Promise<
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split", 201>>
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split", 409>>
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split", 404>>
>;
let undoSplitAnswer: (
  sceneId: string,
  body: { body: string; next_scene_id: string },
  init?: unknown,
) => Promise<
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split/undo", 200>>
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split/undo", 409>>
  | ReturnType<typeof reply.post<"/api/writing/scenes/{scene_id}/split/undo", 404>>
>;

let proposalsAnswer: (
  sceneId: string,
  status: string,
) => Promise<
  ReturnType<typeof reply.get<"/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals", 200>>
>;
let acceptHunkAnswer: (init?: unknown) => Promise<
  ReturnType<
    typeof reply.post<
      "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept",
      200
    >
  >
>;
/** Chapter c1's rows as the server holds them — a test's accept lands here
 *  before its answer resolves, exactly like the real write. */
let liveScenes: Scene[];

const CH3: Chapter = { ...CH2, id: "c3", position: 2, title: "Drittes Kapitel", scene_count: 0, word_count: 0 };
const NEW_CHAPTER: Chapter = { ...CH1, id: "c-new", position: 0, title: "", scene_count: 0, word_count: 0 };
const NEW_SCENE: Scene = { ...S11, id: "s-new", chapter_id: "c-new", position: 1, title: "", body: "", word_count: 0 };

function scriptApi() {
  api.GET.mockImplementation(
    async (
      path: string,
      init?: { params?: { path?: Record<string, string>; query?: Record<string, string> } },
    ) => {
    if (path === "/api/settings") {
      return reply.get("/api/settings", 200, settings({ locale: "de", daily_goal_words: 500 }));
    }
    if (path === "/api/writing/series") return reply.get("/api/writing/series", 200, []);
    if (path === "/api/setup/status") return reply.get("/api/setup/status", 200, { complete: setupComplete });
    if (path === "/api/writing/novels") return reply.get("/api/writing/novels", 200, [NOVEL]);
    if (path === "/api/writing/novels/{novel_id}") return novelAnswer();
    if (path === "/api/writing/novels/{novel_id}/chapters") return chaptersAnswer();
    if (path === "/api/writing/chapters/{chapter_id}/scenes") {
      return scenesAnswer(init?.params?.path?.chapter_id ?? "");
    }
    if (path === "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals") {
      return proposalsAnswer(
        init?.params?.path?.scene_id ?? "",
        init?.params?.query?.status ?? "pending",
      );
    }
    if (path === "/api/writing/activity") return activityAnswer();
    if (path === "/api/writing/novels/{novel_id}/displaced-scenes") return displacedAnswer();
    if (path === "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}") {
      return displacedDetailAnswer(init?.params?.path?.version_id ?? "");
    }
    if (path === "/api/planning/novels/{novel_id}/storyboard") return storyboardAnswer();
    // The dock header badge's findings read (W5 Task 2) — the shell's
    // seam, answered quiet so the workspace pins stay about the workspace.
    if (path === "/api/knowledge/novels/{novel_id}/findings") return reply.get("/api/knowledge/novels/{novel_id}/findings", 200, []);
    throw new Error(`unexpected request: ${path}`);
    },
  );
  api.POST.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string> }; body?: Record<string, unknown> }) => {
    if (path === "/api/writing/novels/{novel_id}/chapters") return postChapterAnswer(init);
    if (path === "/api/writing/chapters/{chapter_id}/scenes") {
      return postSceneAnswer(init?.params?.path?.chapter_id ?? "", init);
    }
    if (path === "/api/writing/scenes/{scene_id}/split") {
      return splitSceneAnswer(
        init?.params?.path?.scene_id ?? "",
        (init?.body ?? {}) as { title: string; before: string; after: string; expected_version?: string },
        init,
      );
    }
    if (
      path ===
      "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept"
    ) {
      return acceptHunkAnswer(init);
    }
    if (path === "/api/writing/scenes/{scene_id}/split/undo") {
      return undoSplitAnswer(
        init?.params?.path?.scene_id ?? "",
        (init?.body ?? {}) as { body: string; next_scene_id: string },
        init,
      );
    }
    if (path === "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}/restore") {
      return strictAt(path, init, reply.post(path, 201, RESTORED_SCENE), { params: { path: { novel_id: NOVEL_ID, version_id: DISPLACED_ENTRY.id } }, body: { chapter_id: "c2" } });
    }
    throw new Error(`unexpected POST: ${path}`);
  });
  api.PUT.mockImplementation(
    async (path: string, init?: { params?: { path?: Record<string, string> }; body?: Record<string, unknown> }) => {
      const params = init?.params?.path ?? {};
      const body = init?.body ?? {};
      if (path === "/api/writing/scenes/{scene_id}") return putSceneAnswer(params.scene_id ?? "", body, init);
      if (path === "/api/writing/chapters/{chapter_id}") return putChapterAnswer(params.chapter_id ?? "", body, init);
      if (path === "/api/writing/novels/{novel_id}/chapter-order") {
        return chapterOrderAnswer(body as { chapter_ids: string[] }, init);
      }
      if (path === "/api/writing/chapters/{chapter_id}/scene-order") {
        return sceneOrderAnswer(params.chapter_id ?? "", body as { ids: string[] }, init);
      }
      throw new Error(`unexpected PUT: ${path}`);
    },
  );
  api.DELETE.mockImplementation(async (path: string, init?: { params?: { path?: Record<string, string> } }) => {
    const params = init?.params?.path ?? {};
    if (path === "/api/writing/chapters/{chapter_id}") return deleteChapterAnswer(params.chapter_id ?? "", init);
    if (path === "/api/writing/scenes/{scene_id}") return deleteSceneAnswer(params.scene_id ?? "", init);
    throw new Error(`unexpected DELETE: ${path}`);
  });
}

async function renderWorkspace(novelId: string = NOVEL_ID) {
  const router = createRouter({
    routeTree: rootRoute.addChildren([...capabilityRoutes]),
    history: createMemoryHistory({ initialEntries: [`/novels/${novelId}`] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** Wait for a workspace face's first heading — the cold-readiness assertion
 *  on the initial mount (populated, empty or error face), or the first
 *  populated heading reached by a retry on the same cold mount — inside the
 *  documented cold budget. */
async function findColdWorkspaceHeading(name: string) {
  return screen.findByRole("heading", { level: 1, name }, { timeout: COLD_READY_TIMEOUT_MS });
}

/** A zen key at the page. The page's keydown listener is installed by the
 *  passive phase of its mount commit. A cold mount — every test's first, the
 *  query cache cleared after each — cannot lose the key: the node the caller
 *  awaits is painted by a later data commit, and React flushes the mount's
 *  pending passive phase at that commit's start, so the listener is in place
 *  before the await returns (solo trace: listener 697, awaited heading painted
 *  784). The cached remount is the one that races: this file's focus-flag case
 *  mounts a second page with the cache warm, its ribbon door is painted before
 *  that mount's passive phase, and a key sent as soon as the door is found can
 *  arrive first (solo trace: door 390, listener 423; captured: the F9 148 ms
 *  before the phase, lost, the wait polling a room that never opened until the
 *  budget ran out). One flush here covers every zen key the file sends at a
 *  page a just-mounted caller awaited, so no caller has to work out which
 *  mount is cached; the Esc exits after a press need none of their own. */
async function pressZenKey(key: string) {
  await act(async () => {});
  fireEvent.keyDown(document, { key });
}

const TEST_NAVIGATOR = { language: "de-DE", languages: ["de-DE"], userAgent: "jsdom" };

// The route table loads the page through React.lazy. Preload the module once,
// outside any test or findBy wait, so Vite's transform and module init never
// ride inside the cold-ready assertion; the stub mirrors beforeEach's browser
// so module-level platform detection sees the same jsdom.
beforeAll(async () => {
  vi.stubGlobal("navigator", TEST_NAVIGATOR);
  await import("./WorkspacePage");
}, COLD_READY_TIMEOUT_MS);

beforeEach(() => {
  applyLocale("de");
  // TipTap's platform detection reads userAgent — the stub must carry it.
  vi.stubGlobal("navigator", TEST_NAVIGATOR);
  setupComplete = true;
  novelAnswer = async () => reply.get("/api/writing/novels/{novel_id}", 200, NOVEL);
  chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [CH1, CH2]);
  liveScenes = [S11, S12];
  scenesAnswer = async (chapterId) =>
    reply.get(
      "/api/writing/chapters/{chapter_id}/scenes",
      200,
      chapterId === "c1" ? liveScenes : chapterId === "c2" ? [S21] : [],
    );
  proposalsAnswer = async () =>
    reply.get("/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals", 200, []);
  acceptHunkAnswer = async (init) => strictAt("/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept", init, reply.post("/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept", 200, S12), { params: { path: { novel_id: NOVEL_ID, scene_id: "s12", proposal_id: "p1", hunk_id: "h1" } }, body: undefined });
  activityAnswer = async () => reply.get("/api/writing/activity", 200, ACTIVITY);
  displacedAnswer = async () =>
    reply.get("/api/writing/novels/{novel_id}/displaced-scenes", 200, []);
  displacedDetailAnswer = async () =>
    reply.get(
      "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}",
      200,
      DISPLACED_DETAIL,
    );
  storyboardAnswer = async () => reply.get("/api/planning/novels/{novel_id}/storyboard", 200, STORYBOARD);
  postChapterAnswer = async (init) => strictAt("/api/writing/novels/{novel_id}/chapters", init, reply.post("/api/writing/novels/{novel_id}/chapters", 201, NEW_CHAPTER), { params: { path: { novel_id: NOVEL_ID } }, body: { title: "" } });
  postSceneAnswer = async (_chapterId, init) => strictAt("/api/writing/chapters/{chapter_id}/scenes", init, reply.post("/api/writing/chapters/{chapter_id}/scenes", 201, NEW_SCENE), { params: { path: { chapter_id: "c1" } }, body: { title: "", body: "" } });
  putChapterAnswer = async (_chapterId, _body, init) => strictAt("/api/writing/chapters/{chapter_id}", init, reply.put("/api/writing/chapters/{chapter_id}", 200, { ...CH1, title: "Der neue Name" }), { params: { path: { chapter_id: "c1" } }, body: { title: "Der neue Name" } });
  putSceneAnswer = async (sceneId, body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: sceneId, ...(body as Partial<Scene>) }), { params: { path: { scene_id: S12.id } }, body: { title: S12.title } });
  chapterOrderAnswer = async (_body, init) => strictAt("/api/writing/novels/{novel_id}/chapter-order", init, reply.put("/api/writing/novels/{novel_id}/chapter-order", 204, undefined), { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_ids: ["c2", "c1"] } });
  sceneOrderAnswer = async (_chapterId, _body, init) => strictAt("/api/writing/chapters/{chapter_id}/scene-order", init, reply.put("/api/writing/chapters/{chapter_id}/scene-order", 204, undefined), { params: { path: { chapter_id: "c1" } }, body: { ids: ["s12", "s11"] } });
  let deleteChapterStep = 0;
  deleteChapterAnswer = async (_chapterId, init) => strictAt("/api/writing/chapters/{chapter_id}", init, reply.delete("/api/writing/chapters/{chapter_id}", 204, undefined), { params: { path: { chapter_id: deleteChapterStep++ === 0 ? "c1" : "c2" } }, body: undefined });
  deleteSceneAnswer = async (_sceneId, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.delete("/api/writing/scenes/{scene_id}", 204, undefined), { params: { path: { scene_id: S12.id } }, body: undefined });
  splitSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}/split", init, reply.post("/api/writing/scenes/{scene_id}/split", 404, { detail: "scene not found" }), { params: { path: { scene_id: S12.id } }, body: { title: "", before: S12.body, after: "", expected_version: S12.body_version } });
  undoSplitAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}/split/undo", init, reply.post("/api/writing/scenes/{scene_id}/split/undo", 404, { detail: "scene not found" }), { params: { path: { scene_id: S12.id } }, body: { body: S12.body, next_scene_id: "s12-split", expected_version: "v-split-old", next_expected_version: "v-split-new" } });
  editorProps.current = null;
  editorProps.instance = null;
  scriptApi();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the populated workspace", () => {
  it("renders the three columns on the rows' own data — the last-edited scene active", async () => {
    await renderWorkspace();
    // The editor opens on the last-edited scene (S12, updated_at leads).
    expect(await findColdWorkspaceHeading("Das Signal im Permafrost")).toBeTruthy();
    expect(screen.getByText("Ich kalibrierte die Sensoren.")).toBeTruthy();
    expect(screen.getByText("Forschungsstation 7 · 27. Oktober 2094, 03:14 UTC")).toBeTruthy();
    expect(screen.getByTestId("workspace-running-head").textContent).toBe("Dead Signal — H. Calder");
    // The tree carries the chapters, scenes and the active marker.
    expect(screen.getByText("Kapitel 1 — Ghost in the Machine")).toBeTruthy();
    expect(screen.getByText("Szene 1 · An Bord der Vanguard")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /Szene 2 · Das Signal im Permafrost/ }).getAttribute("aria-current"),
    ).toBe("true");
    // The ring and the tension label read their real sources — independent
    // asks, so the assertions wait for them (the scene heading only proves
    // the novel/chapters/scenes reads).
    expect(await screen.findByText("412")).toBeTruthy();
    expect(await screen.findByText("/ 500 W.")).toBeTruthy();
    expect(await screen.findByText("Exposition")).toBeTruthy();
    // The dock's cover miniature is real.
    expect(await screen.findByText("2 % Gesamt")).toBeTruthy();
    // The chrome's book face: the breadcrumb names the route's book, the
    // word chip the book's own count (the param seam, not a pathname parse).
    // The chrome's novels list is its own ask — wait for the chip.
    const topbar = screen.getByRole("banner");
    expect(within(topbar).getByText("Dead Signal")).toBeTruthy();
    expect(await within(topbar).findByText("1.855 Wörter")).toBeTruthy();
    // The tab names the book.
    // The tab's name is pushed by `usePageTitle`'s effect, one commit after the
    // heading exists — and the shell's `applyBaseTitle` effect re-composes it
    // once the German catalog is active (`web/routes/__root.tsx`, on the
    // locale). Under load either lands a tick after `findByText` returns, so
    // the title is awaited instead of racing the effect.
    await waitFor(() => expect(document.title).toBe("Dead Signal — Narrare"));
  });

  it("selecting another scene moves the editor and the marker", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
    // The editor body is TipTap's async render — it lands a tick after the
    // heading (the scene title is cache-immediate). Wait for it, don't race it.
    expect(await screen.findByText("Unter der Station lag der Schacht.")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }).getAttribute("aria-current"),
    ).toBe("true");
    expect(
      screen.getByRole("button", { name: /Szene 2 · Das Signal im Permafrost/ }).getAttribute("aria-current"),
    ).toBeNull();
  });

  it("selecting a chapter opens its first scene", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: "Kapitel 2 — Nevada Echoes" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
  });

  it("the chevron collapses a chapter without touching the selection", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: "Kapitel 1 einklappen" }));
    expect(screen.queryByText("Szene 1 · An Bord der Vanguard")).toBeNull();
    // The editor keeps its scene — collapsing is a tree affordance only.
    expect(screen.getByRole("heading", { level: 1, name: "Das Signal im Permafrost" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Kapitel 1 ausklappen" }));
    expect(screen.getByText("Szene 1 · An Bord der Vanguard")).toBeTruthy();
  });
});

describe("the phone drawers (#1011)", () => {
  const STRUCTURE = catalogText(de, "writing.workspace.mobile.structure");
  const INSPECTION = catalogText(de, "writing.workspace.mobile.inspector");
  const CLOSE = catalogText(de, "writing.workspace.mobile.close");

  it("one drawer at a time, Escape closes and returns focus", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const structure = screen.getByRole("button", { name: STRUCTURE });
    fireEvent.click(structure);
    const explorer = screen.getByRole("dialog", { name: STRUCTURE });
    // The covered editor is inert while the drawer owns the keyboard; the
    // drawer is a dialog for its trap, not a second aria-modal surface.
    expect(
      document
        .querySelector(`section[aria-label="${catalogText(de, "writing.workspace.editor.label")}"]`)
        ?.getAttribute("inert"),
    ).not.toBeNull();
    expect(explorer.getAttribute("aria-modal")).toBeNull();
    // The visible close takes the focus, so Shift+Tab wraps inside the
    // drawer instead of walking back to the mobile bar's next door.
    const close = within(explorer).getByRole("button", { name: CLOSE });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(explorer.contains(document.activeElement)).toBe(true);
    expect(document.activeElement).not.toBe(close);
    expect(document.activeElement).not.toBe(structure);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
    expect(document.activeElement).toBe(structure);

    const inspector = screen.getByRole("button", { name: INSPECTION });
    fireEvent.click(inspector);
    expect(screen.getByRole("dialog", { name: INSPECTION })).toBeTruthy();
    // The structure wrapper is no longer a dialog: one drawer at a time.
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: INSPECTION })).toBeNull();
    expect(document.activeElement).toBe(inspector);
  });

  it("the scrim and the drawer's own close both return focus to the door", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const structure = screen.getByRole("button", { name: STRUCTURE });

    fireEvent.click(structure);
    fireEvent.click(screen.getByTestId("mobile-panel-scrim"));
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
    expect(document.activeElement).toBe(structure);

    fireEvent.click(structure);
    fireEvent.click(
      within(screen.getByRole("dialog", { name: STRUCTURE })).getByRole("button", {
        name: CLOSE,
      }),
    );
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
    expect(document.activeElement).toBe(structure);
  });

  it("a dialog opened from the drawer owns Tab and Escape — the drawer yields", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: STRUCTURE }));
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.identity.settings") }),
    );
    const title = await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    const settings = screen.getByRole("dialog", { name: catalogText(de, "writing.settings.title") });
    title.focus();
    // The drawer's trap must stand down. This assertion bites: with the old
    // double trap, Tab first pulls focus to the drawer's close, the settings
    // trap then pulls it to ITS first control (the dialog close); only the
    // drawer standing down leaves the focused field where it was.
    fireEvent.keyDown(title, { key: "Tab" });
    expect(document.activeElement).toBe(title);
    expect(settings.contains(document.activeElement)).toBe(true);
    // Escape closes only the dialog; the structure drawer still stands.
    fireEvent.keyDown(document.activeElement ?? document, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("heading", { name: catalogText(de, "writing.settings.title") }),
      ).toBeNull(),
    );
    expect(screen.getByRole("dialog", { name: STRUCTURE })).toBeTruthy();
  }, 15000);

  it("a window that reaches the desk breakpoint closes the drawer", async () => {
    const listeners: Array<() => void> = [];
    const query = {
      matches: false,
      media: "(min-width: 64rem)",
      addEventListener: (_: string, callback: () => void) => listeners.push(callback),
      removeEventListener: () => {},
    };
    vi.stubGlobal("matchMedia", vi.fn(() => query));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: STRUCTURE }));
    expect(screen.getByRole("dialog", { name: STRUCTURE })).toBeTruthy();
    act(() => {
      query.matches = true;
      for (const callback of listeners) callback();
    });
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
  });

  it("selecting a scene closes the structure drawer", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: STRUCTURE }));
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: STRUCTURE })).toBeNull();
  });
});

describe("the empty faces", () => {
  it("the empty book invites the first chapter — the door live (Task 13)", async () => {
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, []);
    await renderWorkspace();
    expect(
      await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyBook.editorTitle")),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.emptyBook.title"))).toBeTruthy();
    const first = screen.getByRole("button", { name: catalogText(de, "writing.workspace.emptyBook.action") });
    expect(first.hasAttribute("disabled")).toBe(false);
    // The identity card and the dock stand — the book is real, only empty.
    expect(screen.getByTestId("explorer-identity")).toBeTruthy();
    expect(screen.getByTestId("dock-cover")).toBeTruthy();
  });

  it("the empty chapter explains the scene — D16's real state, the door live", async () => {
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, scene_count: 0, word_count: 0 }]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
    await renderWorkspace();
    expect(
      await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyChapter.title")),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.tree.emptyChapter"))).toBeTruthy();
    const create = screen.getByRole("button", { name: catalogText(de, "writing.workspace.emptyChapter.action") });
    expect(create.hasAttribute("disabled")).toBe(false);
  });

  it("an empty chapter beside a populated one opens on the last-edited scene, and selects empty on click", async () => {
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [CH1, { ...CH2, scene_count: 0, word_count: 0 }]);
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, S12] : []);
    await renderWorkspace();
    expect(await findColdWorkspaceHeading("Das Signal im Permafrost")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Kapitel 2 — Nevada Echoes" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyChapter.title") }),
    ).toBeTruthy();
  });
});

describe("loading, error and the 404 degrade", () => {
  it("the loading skeleton stands while the reads are in flight — no invented content", async () => {
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    novelAnswer = async () => {
      await gate;
      return reply.get("/api/writing/novels/{novel_id}", 200, NOVEL);
    };
    await renderWorkspace();
    expect(await screen.findByRole("status")).toBeTruthy();
    expect(screen.queryByRole("heading", { level: 1, name: "Das Signal im Permafrost" })).toBeNull();
    release?.();
    expect(await findColdWorkspaceHeading("Das Signal im Permafrost")).toBeTruthy();
  });

  it("the error face retries into the populated workspace", async () => {
    let failures = 1;
    novelAnswer = async () => {
      if (failures > 0) {
        failures -= 1;
        return reply.get("/api/writing/novels/{novel_id}", 500, undefined);
      }
      return reply.get("/api/writing/novels/{novel_id}", 200, NOVEL);
    };
    await renderWorkspace();
    // The round-2 corrected tile's copy, VERBATIM (d8e51c9d, PR #889 —
    // #887's ruling): the library's timeout named, the autosave reassurance
    // the coordinator ruled ships ahead of Task 12's engine (PR 3, this
    // wave), the retry alone.
    expect(
      await findColdWorkspaceHeading("Die Bibliothek antwortet im Moment nicht rechtzeitig."),
    ).toBeTruthy();
    expect(
      screen.getByText("Deine Änderungen bleiben im Editor, bis sie gesichert sind."),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.error.body"))).toBeTruthy();
    // The catalog's sentence rides the card — never the seam's own English.
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "errors.server"));
    expect(alert.textContent).not.toContain("novel unavailable");
    // The offline door is gone — the retry stands alone.
    expect(screen.queryByText(/Offline/)).toBeNull();
    expect(within(alert).getAllByRole("button")).toHaveLength(1);
    fireEvent.click(within(alert).getByRole("button", { name: "Erneut versuchen" }));
    expect(await findColdWorkspaceHeading("Das Signal im Permafrost")).toBeTruthy();
  });

  it("a language switch re-renders the novel failure that is on screen", async () => {
    novelAnswer = async () => reply.get("/api/writing/novels/{novel_id}", 500, undefined);
    await renderWorkspace();

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "errors.server"));
    act(() => applyLocale("en"));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain(en["errors.server"]));
  });

  it("a scene-list server fault names the server — never something unexpected", async () => {
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 500, undefined);
    await renderWorkspace();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "errors.server"));
    expect(alert.textContent).not.toContain(catalogText(de, "errors.unexpected"));
    expect(alert.textContent).not.toContain("scenes unavailable");
  });

  it("a 404 degrades to the shelf with the deleted-elsewhere note", async () => {
    novelAnswer = async () => reply.get("/api/writing/novels/{novel_id}", 404, { detail: "novel not found" });
    const router = await renderWorkspace();
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    // The shelf itself renders (its own reads answer from the script) and
    // carries the note the workspace's degrade recorded — taken once, in
    // the shelf's mount effect (the text waits for that effect's render).
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.shelf.title") }),
    ).toBeTruthy();
    expect(await screen.findByText(catalogText(de, "writing.shelf.deletedElsewhere"))).toBeTruthy();
    expect(takeNovelDeletedElsewhere()).toBe(false);
  });
});

describe("the setup gate", () => {
  it("an unconfigured instance is handed to the welcome before the workspace mounts", async () => {
    setupComplete = false;
    const router = await renderWorkspace();
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup"));
  });
});

describe("the leave guard (Kachel 10) — flush first, ask only on a failed write", () => {
  /** Focus the live editor and type — the real TipTap path. The leave action
   *  under test flushes (clearing the debounce), so no timer wait is owed:
   *  the unsaved pill stands the instant a keystroke lands. */
  async function typeIntoScene(text: string) {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const prose = catalogText(de, "writing.workspace.editor.proseLabel");
    await screen.findByRole("textbox", { name: prose });
    await waitFor(() => expect(screen.getByRole("textbox", { name: prose }).textContent).not.toBe(""));
    screen.getByRole("textbox", { name: prose }).focus();
    await user.keyboard(text);
    expect(await screen.findByText(catalogText(de, "writing.workspace.ribbon.unsaved"))).toBeTruthy();
  }

  it("a healthy pending body flushes on a scene switch — no dialog", async () => {
    putSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: ` Ein neuer Satz.${S12.body}` }), { params: { path: { scene_id: S12.id } }, body: { body: ` Ein neuer Satz.${S12.body}`, expected_version: "v-s12" } });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Ein neuer Satz.");
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Ein neuer Satz.");
    await expectReturned(api.PUT, 0, 200);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
  });

  it("a failed save raises the guard on a switch — Bleiben stays, Verwerfen goes", async () => {
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(
      strictReply(answer, {
        params: { path: { scene_id: S12.id } },
        body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version },
      }),
    );
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Ungesichert.");

    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.guard.title"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.foot.failed"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    const delivered = api.PUT.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(500);

    // Bleiben stays on the same scene, the failed body intact.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByRole("heading", { level: 1, name: "Das Signal im Permafrost" })).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.foot.failed"))).toBeTruthy();

    // Verwerfen und verlassen drops the draft and switches.
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.discard") }));
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a failed save blocks a route leave — the resolver holds navigation until the answer", async () => {
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(
      strictReply(answer, {
        params: { path: { scene_id: S12.id } },
        body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version },
      }),
    );
    const router = await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Ungesichert.");

    // A route leave (the topbar's Atelier link path) flushes, fails, blocks.
    // The blocker holds the navigate promise until the dialog is answered, so
    // it is fired, not awaited — the resolver raises the guard meanwhile.
    void router.navigate({ to: "/" });
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}`);
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    const delivered = api.PUT.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(500);

    // Bleiben resets the leave — still on the workspace.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}`);

    // Verwerfen discards and proceeds to the shelf.
    void router.navigate({ to: "/" });
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.discard") }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("a clean workspace leaves without a dialog", async () => {
    const router = await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await router.navigate({ to: "/" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(api.PUT).not.toHaveBeenCalled();
  });
});

// --- Task 13: the tree's CRUD goes live ------------------------------------

describe("the create flow — D16's canonical new chapter", () => {
  it("empty book → first chapter → the empty-chapter face → first scene → the editor", async () => {
    // The world the refetch reads after each write — switched before the
    // click, so the invalidation's ask lands on the post-write truth.
    let chapterCreated = false;
    let sceneCreated = false;
    postSceneAnswer = async (_chapterId, init) => strictAt("/api/writing/chapters/{chapter_id}/scenes", init, reply.post("/api/writing/chapters/{chapter_id}/scenes", 201, NEW_SCENE), { params: { path: { chapter_id: "c-new" } }, body: { title: "", body: "" } });
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, chapterCreated ? [NEW_CHAPTER] : []);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, sceneCreated ? [NEW_SCENE] : []);
    await renderWorkspace();
    await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyBook.editorTitle"));

    // The invitation door creates the chapter — zero scenes, the honest
    // empty title — and the page selects it: the empty-chapter face.
    chapterCreated = true;
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.emptyBook.action") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}/chapters");
    expect(api.POST.mock.calls[0]![1].body).toEqual({ title: "" });
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyChapter.title") }),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.tree.emptyChapter"))).toBeTruthy();

    // Kachel 4's door creates the scene under the empty chapter and opens
    // the editor on it — born empty, ready for the first word.
    sceneCreated = true;
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.emptyChapter.action") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(2));
    expect(api.POST.mock.calls[1]![0]).toBe("/api/writing/chapters/{chapter_id}/scenes");
    expect(api.POST.mock.calls[1]![1].params.path.chapter_id).toBe("c-new");
    expect(api.POST.mock.calls[1]![1].body).toEqual({ title: "", body: "" });
    expect(await screen.findByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") })).toBeTruthy();
    expect(
      screen.getByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.untitledScene") }),
    ).toBeTruthy();
  });

  it("the tree's scene door creates under the active chapter and selects the new scene", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    // A collapsed chapter opens for its new scene — the active row stands
    // visible (the select-a-chapter rule's discipline).
    fireEvent.click(screen.getByRole("button", { name: "Kapitel 1 einklappen" }));
    expect(screen.queryByText("Szene 1 · An Bord der Vanguard")).toBeNull();
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, S12, { ...NEW_SCENE, id: "s-new", chapter_id: "c1" }] : [S21]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.newScene") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.calls[0]![1].params.path.chapter_id).toBe("c1");
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.untitledScene") }),
    ).toBeTruthy();
    expect(screen.getByText("Szene 1 · An Bord der Vanguard")).toBeTruthy();
  });

  it("a refused create names the loss-free notice under the tree — the retry re-runs it", async () => {
    const basePost = api.POST.getMockImplementation();
    const refusedAnswer = reply.post("/api/writing/novels/{novel_id}/chapters", 409, { detail: "setup required" });
    const acceptedAnswer = reply.post("/api/writing/novels/{novel_id}/chapters", 201, NEW_CHAPTER);
    const strictRefused = strictReply(refusedAnswer, { params: { path: { novel_id: NOVEL_ID } }, body: { title: "" } });
    const strictAccepted = strictReply(acceptedAnswer, { params: { path: { novel_id: NOVEL_ID } }, body: { title: "" } });
    let attempts = 0;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path !== "/api/writing/novels/{novel_id}/chapters") return basePost!(path, init);
      attempts += 1;
      return Promise.resolve(attempts === 1 ? strictRefused(path, init) : strictAccepted(path, init));
    });
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, []);
    await renderWorkspace();
    await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyBook.editorTitle"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.emptyBook.action") }));
    const notice = await screen.findByTestId("explorer-notice");
    expect(within(notice).getByText(catalogText(de, "writing.workspace.crud.createChapterError"))).toBeTruthy();
    // The retry re-runs the very create; the landed chapter opens its face.
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [NEW_CHAPTER]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
    fireEvent.click(within(notice).getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    // (the answers above were switched before the retry click — the
    // invalidation's refetch reads the post-create world)
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyChapter.title") }),
    ).toBeTruthy();
    expect(screen.queryByTestId("explorer-notice")).toBeNull();
    expect(attempts).toBe(2);
    expect(api.POST.mock.calls.map((call) => call[1].body)).toEqual([{ title: "" }, { title: "" }]);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const refused = await (api.POST.mock.results[0]?.value as Promise<typeof refusedAnswer>);
    expect(refused).toBe(refusedAnswer);
    expect(refused.response.status).toBe(409);
    expect(api.POST.mock.results[1]?.type).toBe("return");
    const accepted = await (api.POST.mock.results[1]?.value as Promise<typeof acceptedAnswer>);
    expect(accepted).toBe(acceptedAnswer);
    expect(accepted.response.status).toBe(201);
  });
});

describe("the delete flows — always allowed, the cascade honest", () => {
  async function openSceneMenu(sceneLabel: RegExp) {
    const row = screen.getByRole("button", { name: sceneLabel }).closest("[data-testid^='tree-scene-']");
    const trigger = within(row as HTMLElement).getByRole("button", {
      name: catalogText(de, "writing.workspace.tree.sceneOptions"),
    });
    fireEvent.click(trigger);
  }

  it("the last scene goes — the chapter stands empty (D16), the counts read zero", async () => {
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, scene_count: 1, word_count: 342 }]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S11]);
    deleteSceneAnswer = async (_sceneId, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.delete("/api/writing/scenes/{scene_id}", 204, undefined), { params: { path: { scene_id: S11.id } }, body: undefined });
    await renderWorkspace();
    await findColdWorkspaceHeading("An Bord der Vanguard");

    await openSceneMenu(/Szene 1 · An Bord der Vanguard/);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText("«An Bord der Vanguard» wird endgültig gelöscht. Das Kapitel bleibt bestehen."),
    ).toBeTruthy();
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, scene_count: 0, word_count: 0 }]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalled());
    expect(api.DELETE.mock.calls[0]![0]).toBe("/api/writing/scenes/{scene_id}");
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyChapter.title") }),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.tree.emptyChapter"))).toBeTruthy();
    expect(screen.getByText("Kapitel 1 — Ghost in the Machine")).toBeTruthy();
  });

  it("deleting the active scene selects its neighbour — and drops the dead scene's draft", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    // The draft's wire waits on the autosave's 800 ms debounce. Hold that
    // clock from the first keystroke, so the delete sequence cannot race it,
    // then advance it only after the DELETE has landed. The window opens after
    // the render settles, and the render path arms no timer of its own: the
    // autosave's debounce is armed by the first keystroke, after the clock is
    // held, so no sub-second real timer can outlive the switch into it.
    vi.useFakeTimers();
    try {
      // Testing Library detects fake timers through a Jest-style global; with
      // Vitest's clock it then advances the held timers inside `waitFor`.
      // Without the shim, waitFor's own interval never fires and the test
      // stalls — the clock is held, its waits still have to move.
      vi.stubGlobal("jest", { advanceTimersByTime: vi.advanceTimersByTime.bind(vi) });
      // A pending body on the active scene — the delete must discard it,
      // never flush it into a row that no longer exists.
      const user = userEvent.setup({
        pointerEventsCheck: 0,
        advanceTimers: vi.advanceTimersByTime.bind(vi),
      });
      screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).focus();
      await user.keyboard(DRAFT_WORDS);
      expect(await screen.findByText(catalogText(de, "writing.workspace.ribbon.unsaved"))).toBeTruthy();

      await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
      fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
      chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, scene_count: 1, word_count: 342 }, CH2]);
      scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11] : [S21]);
      fireEvent.click(
        await screen.findByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }),
      );
      await waitFor(() => expect(api.DELETE).toHaveBeenCalled());
      // The neighbour (the previous scene — the deleted one was the last).
      expect(await screen.findByRole("heading", { level: 1, name: "An Bord der Vanguard" })).toBeTruthy();

      // The DELETE landed, so its discard has retired the armed timer. Advance
      // the held clock past the debounce the draft was waiting out: a draft
      // that survived the delete would now leave — for the dead scene, or for
      // the neighbour the dead draft was mistakenly re-aimed at.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(AUTOSAVE_DELAY_MS + 1);
      });

      const deleteCall = api.DELETE.mock.calls.findIndex(
        ([path, init]) =>
          path === "/api/writing/scenes/{scene_id}" && init?.params?.path?.scene_id === "s12",
      );
      expect(deleteCall, "the s12 DELETE").toBeGreaterThanOrEqual(0);
      const deleteOrder = api.DELETE.mock.invocationCallOrder[deleteCall];
      expect(deleteOrder).toBeDefined();
      const putsAfterDelete = api.PUT.mock.calls.filter(
        (_call, index) => api.PUT.mock.invocationCallOrder[index]! > deleteOrder!,
      );
      // The named contract: no PUT for the dead scene after the DELETE.
      const deadPutsAfterDelete = putsAfterDelete.filter(
        (call) => call[0] === "/api/writing/scenes/{scene_id}" && call[1].params.path.scene_id === "s12",
      );
      expect(deadPutsAfterDelete).toEqual([]);
      // The stronger fact the case exists for: the draft dies with the row, so
      // advancing its clock cannot put those words on any scene's wire.
      const draftLeaks = putsAfterDelete.filter((call) =>
        ((call[1]?.body as { body?: string } | undefined)?.body ?? "").includes(DRAFT_NEEDLE),
      );
      expect(draftLeaks).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("deleting a chapter cascades its scenes and opens the neighbour — the last chapter leaves the empty book", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const trigger = screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })[0]!;
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText("«Ghost in the Machine» wird mit 2 Szenen endgültig gelöscht."),
    ).toBeTruthy();
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH2, position: 0 }]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S21]);
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalled());
    expect(api.DELETE.mock.calls[0]![0]).toBe("/api/writing/chapters/{chapter_id}");
    // The neighbour chapter's first scene opens; the dead chapter's scene
    // list is retired from the cache.
    expect(await screen.findByRole("heading", { level: 1, name: "Sub-Basement" })).toBeTruthy();
    expect(screen.queryByText("Kapitel 1 — Ghost in the Machine")).toBeNull();
    expect(queryClient.getQueryData(["scenes", "c1"])).toBeUndefined();

    // The last chapter goes — the empty book's invitation stands.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, []);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyBook.editorTitle") }),
    ).toBeTruthy();
  });

  it("Abbrechen keeps the chapter — no write, the tree stands", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })[0]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    fireEvent.click(await screen.findByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
    expect(screen.getByText("Kapitel 1 — Ghost in the Machine")).toBeTruthy();
  });
});

describe("rename and metadata — the dialog round-trips", () => {
  it("a chapter rename lands the title and the tree speaks it", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })[0]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") }));
    const input = await screen.findByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") });
    fireEvent.change(input, { target: { value: "Der neue Name" } });
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, title: "Der neue Name" }, CH2]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.calls[0]![0]).toBe("/api/writing/chapters/{chapter_id}");
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ title: "Der neue Name" });
    expect(await screen.findByText("Kapitel 1 — Der neue Name")).toBeTruthy();
  });

  it("a scene edit carries the labels — the overline appears, a clear removes it", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    // S12 carries both labels; clear them — the overline goes (null carried).
    const row = screen
      .getByRole("button", { name: /Szene 2 · Das Signal im Permafrost/ })
      .closest("[data-testid^='tree-scene-']") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.editScene") }));
    const setting = await screen.findByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") });
    const storyTime = screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.storyTimeLabel") });
    fireEvent.change(setting, { target: { value: "" } });
    fireEvent.change(storyTime, { target: { value: "" } });
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, { ...S12, setting: null, story_time: null }] : [S21]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.calls[0]![1].body).toEqual({
      title: "Das Signal im Permafrost",
      setting: null,
      story_time: null,
    });
    await expectReturned(api.PUT, 0, 200);
    await waitFor(() => expect(screen.queryByTestId("workspace-overline")).toBeNull());

    // And back: a carried label rides trimmed, the overline returns.
    fireEvent.click(within(row).getByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.editScene") }));
    fireEvent.change(
      await screen.findByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") }),
      { target: { value: "  Hafen bei Nacht  " } },
    );
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, { ...S12, setting: "Hafen bei Nacht", story_time: null }] : [S21]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(2));
    expect(api.PUT.mock.calls[1]![1].body.setting).toBe("Hafen bei Nacht");
    await expectReturned(api.PUT, 1, 200);
    expect(await screen.findByTestId("workspace-overline")).toBeTruthy();
    expect(screen.getByText("Hafen bei Nacht")).toBeTruthy();
  });
});

describe("the reorder contract — optimistic, the 409 honest, the retry real", () => {
  function chapterOrderOnScreen(): string[] {
    return screen
      .getAllByText(/^Kapitel \d+ — /)
      .map((node) => (node.textContent ?? "").replace(/^Kapitel \d+ — /, ""));
  }

  it("a keyboard step PUTs the whole rail — the tree flips before the answer", async () => {
    const basePut = api.PUT.getMockImplementation();
    const answer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 204, undefined);
    const strictOrder = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_ids: ["c2", "c1"] },
    });
    let release: (() => void) | undefined;
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      if (path !== "/api/writing/novels/{novel_id}/chapter-order") return basePut!(path, init);
      const delivered = strictOrder(path, init);
      return new Promise((resolve) => {
        release = () => resolve(delivered);
      });
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowDown" });
    // The optimistic order stands while the PUT is on the wire — the
    // positions renumbered (Nevada Echoes leads as Kapitel 1). The cache
    // notification lands a microtask later; the gated PUT has not answered.
    await waitFor(() =>
      expect(chapterOrderOnScreen()).toEqual(["Nevada Echoes", "Ghost in the Machine"]),
    );
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}/chapter-order");
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ chapter_ids: ["c2", "c1"] });
    release?.();
    await waitFor(() => expect(screen.queryByTestId("explorer-notice")).toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    const delivered = await (api.PUT.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(204);
  });

  it("a scene step PUTs the whole chapter under its own door", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.keyDown(screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" }), {
      key: "ArrowDown",
    });
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.calls[0]![0]).toBe("/api/writing/chapters/{chapter_id}/scene-order");
    expect(api.PUT.mock.calls[0]![1].params.path.chapter_id).toBe("c1");
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ ids: ["s12", "s11"] });
  });

  it("a 409 whose stored ids the cache holds reverts to them — no refetch, the notice stands", async () => {
    const answer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 409, {
      detail: { code: "order_mismatch", chapter_ids: ["c1", "c2"] },
    });
    api.PUT.mockImplementation(strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_ids: ["c2", "c1"] },
    }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const getsBefore = api.GET.mock.calls.filter(
      (call) => call[0] === "/api/writing/novels/{novel_id}/chapters",
    ).length;
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowDown" });
    const notice = await screen.findByTestId("explorer-notice");
    expect(within(notice).getByText(catalogText(de, "writing.workspace.crud.reorderConflict"))).toBeTruthy();
    // The stored order is back — the arrangement the server named.
    expect(chapterOrderOnScreen()).toEqual(["Ghost in the Machine", "Nevada Echoes"]);
    const getsAfter = api.GET.mock.calls.filter(
      (call) => call[0] === "/api/writing/novels/{novel_id}/chapters",
    ).length;
    expect(getsAfter).toBe(getsBefore);
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/novels/{novel_id}/chapter-order", { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_ids: ["c2", "c1"] } });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    const delivered = api.PUT.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(409);
  });

  it("a 409 naming a row the cache lacks refetches the truth — the second tab's chapter appears", async () => {
    const answer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 409, {
      detail: { code: "order_mismatch", chapter_ids: ["c1", "c2", "c3"] },
    });
    api.PUT.mockImplementation(strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_ids: ["c2", "c1"] },
    }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [CH1, CH2, CH3]);
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, S12] : chapterId === "c2" ? [S21] : []);
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowDown" });
    expect(await screen.findByText("Kapitel 3 — Drittes Kapitel")).toBeTruthy();
    expect(screen.getByTestId("explorer-notice")).toBeTruthy();
    // The conflict's retry asks the truth again — a refetch, never the
    // stale arrangement re-sent.
    const putsBefore = api.PUT.mock.calls.length;
    fireEvent.click(
      within(screen.getByTestId("explorer-notice")).getByRole("button", {
        name: catalogText(de, "writing.shelf.error.retry"),
      }),
    );
    await waitFor(() =>
      expect(
        api.GET.mock.calls.filter((call) => call[0] === "/api/writing/novels/{novel_id}/chapters").length,
      ).toBeGreaterThan(1),
    );
    expect(api.PUT.mock.calls.length).toBe(putsBefore);
    expect(screen.queryByTestId("explorer-notice")).toBeNull();
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/novels/{novel_id}/chapter-order", { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_ids: ["c2", "c1"] } });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("a refused reorder restores the order and the retry re-sends the very arrangement", async () => {
    const basePut = api.PUT.getMockImplementation();
    const refusedAnswer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 404, { detail: "not found" });
    const acceptedAnswer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 204, undefined);
    const strictRefused = strictReply(refusedAnswer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_ids: ["c2", "c1"] },
    });
    const strictAccepted = strictReply(acceptedAnswer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { chapter_ids: ["c2", "c1"] },
    });
    let failures = 1;
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      if (path !== "/api/writing/novels/{novel_id}/chapter-order") return basePut!(path, init);
      if (failures > 0) {
        failures -= 1;
        return strictRefused(path, init);
      }
      return strictAccepted(path, init);
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowDown" });
    const notice = await screen.findByTestId("explorer-notice");
    expect(within(notice).getByText(catalogText(de, "writing.workspace.crud.reorderError"))).toBeTruthy();
    // The pre-drag order stands again — nothing lost.
    expect(chapterOrderOnScreen()).toEqual(["Ghost in the Machine", "Nevada Echoes"]);
    fireEvent.click(within(notice).getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(2));
    expect(api.PUT.mock.calls[1]![1].body).toEqual({ chapter_ids: ["c2", "c1"] });
    await waitFor(() => expect(screen.queryByTestId("explorer-notice")).toBeNull());
    expect(chapterOrderOnScreen()).toEqual(["Nevada Echoes", "Ghost in the Machine"]);
    expect(api.PUT.mock.calls.map((call) => call[1].body)).toEqual([
      { chapter_ids: ["c2", "c1"] },
      { chapter_ids: ["c2", "c1"] },
    ]);
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(refusedAnswer);
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(404);
    expect(api.PUT.mock.results[1]?.type).toBe("return");
    expect(api.PUT.mock.results[1]?.value).toBe(acceptedAnswer);
    expect((api.PUT.mock.results[1]!.value as { response: Response }).response.status).toBe(204);
  });

  it("the notice dismisses — the tree stands as it is", async () => {
    const answer = reply.put("/api/writing/novels/{novel_id}/chapter-order", 404, { detail: "not found" });
    api.PUT.mockImplementation(strictReply(answer, { params: { path: { novel_id: NOVEL_ID } }, body: { chapter_ids: ["c2", "c1"] } }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowDown" });
    const notice = await screen.findByTestId("explorer-notice");
    await expectReturned(api.PUT, 0, 404);
    fireEvent.click(
      within(notice).getByRole("button", { name: catalogText(de, "writing.workspace.crud.noticeClose") }),
    );
    expect(screen.queryByTestId("explorer-notice")).toBeNull();
  });
});

describe("the continuation wiring (Task 16) — the page's own doors", () => {
  /** The SSE door stubbed at the global boundary — the frames are the
   *  kernel's own bytes, the typed client stays mocked for the reads. */
  function stubStream(chunks: readonly string[]) {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    });
    const fetchMock = vi.fn(async () =>
      new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  const PROSE = catalogText(de, "writing.workspace.editor.proseLabel");
  const PILL = /Vorschlag übernehmen/;

  /** Type into the live prose — the real TipTap path, the unsaved pill the
   *  proof the draft stands (the leave guard's own helper discipline). The
   *  ask under test flushes (clearing the debounce), so no timer wait is
   *  owed. */
  async function typeIntoScene(text: string) {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(screen.getByRole("textbox", { name: PROSE }).textContent).not.toBe(""));
    screen.getByRole("textbox", { name: PROSE }).focus();
    await user.keyboard(text);
    expect(await screen.findByText(catalogText(de, "writing.workspace.ribbon.unsaved"))).toBeTruthy();
  }

  async function openWithPendingGhost() {
    stubStream(['data: {"delta": "Der Nebel hob sich."}\n\n', "event: done\ndata: {}\n\n"]);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    expect(await screen.findByRole("button", { name: PILL })).toBeTruthy();
  }

  it("typing dismisses the pending ghost — the writer's words win", async () => {
    await openWithPendingGhost();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    screen.getByRole("textbox", { name: PROSE }).focus();
    await user.keyboard("X");
    await waitFor(() => expect(screen.queryByRole("button", { name: PILL })).toBeNull());
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
    // The typed word stands in the prose — the dismissal dropped the
    // proposal, never the writer's own edit.
    expect(screen.getByRole("textbox", { name: PROSE }).textContent).toContain("X");
  });

  it("Esc dismisses the pending ghost — the ghost owns it first", async () => {
    await openWithPendingGhost();
    fireEvent.keyDown(screen.getByRole("textbox", { name: PROSE }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("button", { name: PILL })).toBeNull());
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("an open dialog owns Esc — it closes first, the ghost waits (#1012)", async () => {
    await openWithPendingGhost();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.identity.settings") }));
    const title = await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    title.focus();
    fireEvent.keyDown(title, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("heading", { name: catalogText(de, "writing.settings.title") })).toBeNull(),
    );
    // The foreground dialog answered; the proposal still stands.
    expect(screen.getByRole("button", { name: PILL })).toBeTruthy();
    // The next Esc is the ghost's own.
    fireEvent.keyDown(screen.getByRole("textbox", { name: PROSE }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
  }, 15000);

  it("an open row menu owns Esc — it closes first, the ghost waits (#1012)", async () => {
    await openWithPendingGhost();
    fireEvent.click(
      screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })[0]!,
    );
    expect(await screen.findByRole("dialog")).toBeTruthy();
    fireEvent.keyDown(document.activeElement ?? document, { key: "Escape" });
    // The portaled menu answered first; the proposal still stands.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("button", { name: PILL })).toBeTruthy();
    // The next Esc is the ghost's own.
    fireEvent.keyDown(screen.getByRole("textbox", { name: PROSE }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
  }, 15000);

  it("an open drawer owns Esc — the ghost waits, the drawer closes (#1012/#1011)", async () => {
    await openWithPendingGhost();
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.mobile.structure") }),
    );
    expect(
      screen.getByRole("dialog", { name: catalogText(de, "writing.workspace.mobile.structure") }),
    ).toBeTruthy();
    // The editor's overlay contract sees the drawer: the ghost's capture
    // listener and F9 stand down while it stands.
    await waitFor(() => expect(editorProps.current?.overlayOpen).toBe(true));
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: catalogText(de, "writing.workspace.mobile.structure") }),
      ).toBeNull(),
    );
    // The drawer answered; the proposal still stands.
    expect(screen.getByRole("button", { name: PILL })).toBeTruthy();
    // The next Esc is the ghost's own.
    fireEvent.keyDown(screen.getByRole("textbox", { name: PROSE }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
  }, 15000);

  it("a shell menu over an open drawer owns Esc — the drawer waits (#1135)", async () => {
    await openWithPendingGhost();
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.mobile.structure") }),
    );
    expect(
      screen.getByRole("dialog", { name: catalogText(de, "writing.workspace.mobile.structure") }),
    ).toBeTruthy();

    fireEvent.click(
      within(screen.getByRole("banner")).getByRole("button", {
        name: catalogText(de, "shell.rail.user.named").replace("{name}", catalogText(de, "shell.rail.user")),
      }),
    );
    expect(await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeTruthy();

    // The shell menu is the foreground surface: one Escape closes it, and the
    // drawer beneath it keeps standing.
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeNull(),
    );
    expect(
      screen.getByRole("dialog", { name: catalogText(de, "writing.workspace.mobile.structure") }),
    ).toBeTruthy();

    // The next Escape is the drawer's own; the proposal still waits.
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: catalogText(de, "writing.workspace.mobile.structure") }),
      ).toBeNull(),
    );
    expect(screen.getByRole("button", { name: PILL })).toBeTruthy();
  }, 15000);

  it("an open shell menu owns Esc — it closes first, the ghost waits (#1135)", async () => {
    await openWithPendingGhost();
    // The topbar's user menu is a SHELL overlay: it stands outside the page's
    // own overlay set, so only the shell registry can tell the ghost it is
    // there. Before the registry, the ghost's capture listener ate the first
    // Escape and the menu stayed open with the proposal already gone.
    const trigger = within(screen.getByRole("banner")).getByRole("button", {
      name: catalogText(de, "shell.rail.user.named").replace("{name}", catalogText(de, "shell.rail.user")),
    });
    fireEvent.click(trigger);
    expect(await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeTruthy();
    // The editor's overlay contract sees the shell overlay: the ghost stands
    // down for this press.
    await waitFor(() => expect(editorProps.current?.overlayOpen).toBe(true));
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeNull(),
    );
    // The menu answered; the proposal still stands.
    expect(screen.getByRole("button", { name: PILL })).toBeTruthy();
    // The next Esc is the ghost's own.
    fireEvent.keyDown(screen.getByRole("textbox", { name: PROSE }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
  }, 15000);

  it("the leave guard is part of the editor's overlay state (#1012)", async () => {
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(
      strictReply(answer, {
        params: { path: { scene_id: S12.id } },
        body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version },
      }),
    );
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Ungesichert.");
    expect(editorProps.current?.overlayOpen).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    const delivered = api.PUT.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(500);
    // The page names the guard to the editor's keyboard contract; the
    // ghost's capture listener reads exactly this flag.
    await waitFor(() => expect(editorProps.current?.overlayOpen).toBe(true));

    const stay = screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") });
    await waitFor(() => expect(document.activeElement).toBe(stay));
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    // The guard closed (stay); the page hands the keyboard back.
    await waitFor(() => expect(editorProps.current?.overlayOpen).toBe(false));
  }, 15000);

  it("a quick pill's label rides the prompt body — the round-trip", async () => {
    const fetchMock = stubStream([
      'data: {"delta": "Der Nebel hob sich."}\n\n',
      "event: done\ndata: {}\n\n",
    ]);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.pillTension") }),
    );
    expect(await screen.findByRole("button", { name: PILL })).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/writing/scenes/${S12.id}/continue`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ prompt: "Spannungsspitze einbauen" }),
      }),
    );
  });

  it("a running stream is not an unsaved edit — a route leave passes without the guard", async () => {
    // The streaming phase itself, held open deterministically: one delta,
    // then the wire keeps running (no done). The E2E's fake crosses localhost
    // too fast to hold mid-flight (#899's boundary) — the resting face rides
    // the real-stack legs; here the running face asks the guard's question.
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"delta": "Der Nebel hob sich."}\n\n'));
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
      ),
    );
    const router = await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    // The streaming face stands — the Narratrix chip over the growing preview,
    // not the pending pill (the wire never reaches done).
    expect(await screen.findByTestId("ghost-preview")).toBeTruthy();
    // The visible chip speaks the writing voice; the hidden live region
    // carries the same words at the stream's start (#900) — scope to the chip.
    expect(
      within(screen.getByTestId("ghost-preview")).getByText(
        catalogText(de, "writing.workspace.ghost.writing"),
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: PILL })).toBeNull();

    // The leave: no draft, so the flush gate passes clean — no guard, no write.
    await router.navigate({ to: "/" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(api.PUT).not.toHaveBeenCalled();
  }, 10000);

  it("a pending body flushes before the ask — the PUT lands before /continue", async () => {
    // The order oracle: the save seam and the SSE door both record, and the
    // save must come first — the ghost continues the SAVED body, never the
    // stale row (the leave guard's flush-first rule, the ask's own door).
    const order: string[] = [];
    putSceneAnswer = async (_sceneId, _body, init) => { order.push("put"); return strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: ` Neue Worte.${S12.body}` }), { params: { path: { scene_id: S12.id } }, body: { body: ` Neue Worte.${S12.body}`, expected_version: "v-s12" } }); };
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"delta": "Der Nebel hob sich."}\n\n'));
        controller.enqueue(encoder.encode("event: done\ndata: {}\n\n"));
        controller.close();
      },
    });
    const fetchMock = vi.fn(async () => {
      order.push("continue");
      return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    });
    vi.stubGlobal("fetch", fetchMock);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Neue Worte.");

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    expect(await screen.findByRole("button", { name: PILL })).toBeTruthy();
    expect(order).toEqual(["put", "continue"]);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Neue Worte.");
    await expectReturned(api.PUT, 0, 200);
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/writing/scenes/${S12.id}/continue`,
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("a failed flush keeps the ask home — the autosave's failure face stands", async () => {
    const fetchMock = stubStream([
      'data: {"delta": "Der Nebel hob sich."}\n\n',
      "event: done\ndata: {}\n\n",
    ]);
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(strictReply(answer, { params: { path: { scene_id: S12.id } }, body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version } }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoScene(" Ungesichert.");

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    // The flush tried and failed — the writer saves first: the save's own
    // failure face answers, and no continue request ever leaves.
    expect(await screen.findByText(catalogText(de, "writing.workspace.foot.failed"))).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
    expect(screen.queryByTestId("ghost-error")).toBeNull();
    expect(screen.queryByRole("button", { name: PILL })).toBeNull();
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Ungesichert.");
    await expectReturned(api.PUT, 0, 500, answer);
  });

  it("a clean body asks as today — no save is owed before the wire", async () => {
    const fetchMock = stubStream([
      'data: {"delta": "Der Nebel hob sich."}\n\n',
      "event: done\ndata: {}\n\n",
    ]);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    expect(await screen.findByRole("button", { name: PILL })).toBeTruthy();
    // Today's behavior, byte for byte: the bare ask, no PUT owed.
    expect(api.PUT).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/writing/scenes/${S12.id}/continue`,
      expect.objectContaining({ method: "POST" }),
    );
  });
});

/** The world the refetch reads after a save — the typed body lands in the
 *  cache the remounting editor initializes from (the flush-first rule).
 *  Shared by the zen legs and the swap-window legs below. */
function liveBodyWorld(savedBody: string) {
  let s12Body = S12.body;
  scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? [S11, { ...S12, body: s12Body }] : chapterId === "c2" ? [S21] : []);
  putSceneAnswer = async (_sceneId, _body, init) => {
    s12Body = savedBody;
    return strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: savedBody }), { params: { path: { scene_id: S12.id } }, body: { body: savedBody, expected_version: "v-s12" } });
  };
}

async function typeIntoProse(text: string) {
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  const box = await screen.findByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") });
  await waitFor(() => expect(box.textContent).not.toBe(""));
  box.focus();
  await user.keyboard(text);
}

describe("zen mode (Task 18) — F9 clears the desk, Esc returns (D19)", () => {
  const EXIT = catalogText(de, "writing.workspace.zen.exit");
  const PROSE = catalogText(de, "writing.workspace.editor.proseLabel");

  function stubStream(chunks: readonly string[]) {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    });
    const fetchMock = vi.fn(async () =>
      new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  async function enterZen() {
    await pressZenKey("F9");
    expect(await screen.findByRole("button", { name: EXIT })).toBeTruthy();
  }

  it("F9 opens zen over the workspace — the columns yield, the counters read the aggregate", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    // The workspace chrome's room is gone — the zen surface owns the desk.
    expect(screen.queryByTestId("workspace-ribbon")).toBeNull();
    expect(screen.queryByTestId("workspace-running-head")).toBeNull();
    // The scene's own prose stands centered, the overline real. The editor
    // mounts asynchronously, so wait for its box instead of assuming it
    // landed in the same commit as the zen surface.
    const box = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(box.textContent).toContain("Ich kalibrierte die Sensoren."));
    expect(screen.getByText("Forschungsstation 7 · 27. Oktober 2094, 03:14 UTC")).toBeTruthy();
    // Today's words are the aggregate's own (412), the session starts at 0.
    expect(await screen.findByText(/Heute: \+412 W · Sitzung: 0 W/)).toBeTruthy();
    // The pomodoro starts full — session-only, nothing stored.
    expect(screen.getByText("25:00")).toBeTruthy();
  });

  it("F9 again returns the workspace — the chrome's room intact", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    fireEvent.keyDown(document, { key: "F9" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    expect(screen.queryByRole("button", { name: EXIT })).toBeNull();
    expect(
      screen.getByRole("heading", { level: 1, name: "Das Signal im Permafrost" }),
    ).toBeTruthy();
  });

  it("F9 is blocked while a shell menu is open — the menu keeps the foreground (#1135)", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const trigger = within(screen.getByRole("banner")).getByRole("button", {
      name: catalogText(de, "shell.rail.user.named").replace("{name}", catalogText(de, "shell.rail.user")),
    });
    fireEvent.click(trigger);
    expect(await screen.findByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeTruthy();
    await waitFor(() => expect(editorProps.current?.overlayOpen).toBe(true));

    await pressZenKey("F9");

    // The shell menu owns the foreground: the room does not open under it,
    // and the menu itself stands untouched.
    expect(screen.queryByRole("button", { name: EXIT })).toBeNull();
    expect(screen.getByTestId("workspace-ribbon")).toBeTruthy();
    expect(screen.getByRole("menu", { name: catalogText(de, "shell.rail.user") })).toBeTruthy();
  });

  it("Esc exits zen — D19's second door, the desk's focus returned", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") }),
      ),
    );
  });

  it("the pending focus flag dies with the page — unmount, remount, no door focus absent a fresh exit", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    // The hazard the unmount cleanup owns (Task 21's review): a focus flag
    // still pending when the page leaves. Production sets it only while the
    // room stands and the door is unmounted (returnFocusToDesk's other
    // branch); the case's subject is the page's unmount, which owns the flag
    // whatever set it, so it sets the flag directly.
    requestDeskFocus();
    cleanup();
    await renderWorkspace();
    const door = await screen.findByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") });
    // The fresh mount's door ref fired in-commit: had the flag survived the
    // unmount, the ref would have taken it and focused the door — unasked.
    expect(document.activeElement).not.toBe(door);
    // A fresh exit still returns the focus — the reset killed the stale
    // flag, not the mechanism. One exit, not two: the case owns two full
    // mounts already.
    await enterZen();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") }),
      ),
    );
    // The focus wait already proves the door is back; the ribbon is the room's
    // own face, asserted from that settled commit.
    expect(screen.getByTestId("workspace-ribbon")).toBeTruthy();
  });

  it("the ribbon's Fokus door opens zen — the interim ends (Task 18)", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const door = screen.getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") });
    expect(door.hasAttribute("disabled")).toBe(false);
    fireEvent.click(door);
    expect(await screen.findByRole("button", { name: EXIT })).toBeTruthy();
  });

  it("F9 without a scene does nothing — the empty book keeps its face", async () => {
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, []);
    await renderWorkspace();
    await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyBook.editorTitle"));
    await pressZenKey("F9");
    expect(screen.queryByRole("button", { name: EXIT })).toBeNull();
    expect(
      screen.getByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.emptyBook.editorTitle") }),
    ).toBeTruthy();
  });

  it("the ghost owns Esc first inside zen — the room stays until the ghost is gone", async () => {
    stubStream(['data: {"delta": "Der Nebel hob sich."}\n\n', "event: done\ndata: {}\n\n"]);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    expect(await screen.findByTestId("ghost-preview")).toBeTruthy();
    await enterZen();
    // The proposal rode into the room — PR 4's seam is not stranded.
    expect(screen.getByTestId("ghost-preview").textContent).toContain("Der Nebel hob sich.");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
    // The first Esc belonged to the ghost — zen stands.
    expect(screen.getByRole("button", { name: EXIT })).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
  });

  it("Tab accepts the ghost inside zen — the acceptance rides the one write path", async () => {
    liveBodyWorld(`${S12.body}\n\nDer Nebel hob sich.`);
    stubStream(['data: {"delta": "Der Nebel hob sich."}\n\n', "event: done\ndata: {}\n\n"]);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.promptBar.continue") }));
    expect(await screen.findByTestId("ghost-preview")).toBeTruthy();
    await enterZen();
    // The prose editor mounts asynchronously under the zen surface: wait for
    // its box instead of racing the commit that renders EXIT.
    const box = await screen.findByRole("textbox", { name: PROSE });
    fireEvent.keyDown(box, { key: "Tab" });
    await waitFor(() => expect(screen.queryByTestId("ghost-preview")).toBeNull());
    expect(box.textContent).toContain("Der Nebel hob sich.");
    // The acceptance is an edit: the autosave chain carries it to the PUT.
    await waitFor(() =>
      expect(api.PUT).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}",
        expect.objectContaining({
          params: { path: { scene_id: "s12" } },
          body: {
            body: `${S12.body}\n\nDer Nebel hob sich.`,
            expected_version: "v-s12",
          },
        }),
      ),
    );
    await expectReturned(api.PUT, 0, 200);
  });

  it("entry flushes the draft — zen opens on the saved words, never a stale body", async () => {
    liveBodyWorld(` Mehr Text.${S12.body}`);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoProse(" Mehr Text.");
    // F9 inside the debounce window: the flush lands the words first.
    await enterZen();
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/writing/scenes/{scene_id}",
      expect.objectContaining({
        params: { path: { scene_id: "s12" } },
        body: { body: ` Mehr Text.${S12.body}`, expected_version: "v-s12" },
      }),
    );
    await expectReturned(api.PUT, 0, 200);
    // The prose editor mounts asynchronously under the zen surface: wait for
    // its box instead of racing the commit that rendered the room.
    const box = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(box.textContent).toContain("Mehr Text."));
  });

  it("exit flushes zen's draft — the workspace returns on the saved words", async () => {
    liveBodyWorld(`${S12.body} Noch ein Satz.`);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    await typeIntoProse(" Noch ein Satz.");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/writing/scenes/{scene_id}",
      expect.objectContaining({
        params: { path: { scene_id: "s12" } },
        body: {
          body: `${S12.body} Noch ein Satz.`,
          expected_version: "v-s12",
        },
      }),
    );
    await expectReturned(api.PUT, 0, 200);
    // The desk returns asynchronously after the exit: wait for the prose box
    // instead of racing the commit that renders the workspace.
    const box = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(box.textContent).toContain("Noch ein Satz."));
  });

  it("a failed exit flush raises the guard — Esc stays with it, Bleiben keeps zen, Verwerfen leaves", async () => {
    liveBodyWorld(`${S12.body} Words.`);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    await typeIntoProse(" Words.");
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    let putStep = 0;
    const expectedBodies = [`${S12.body} Words.`, `${S12.body} Words. Bleibt.`];
    api.PUT.mockImplementation((path, init) => strictReply(answer, { params: { path: { scene_id: S12.id } }, body: { body: expectedBodies[putStep++], expected_version: S12.body_version } })(path, init));
    fireEvent.keyDown(document, { key: "Escape" });
    // The guard owns the room — the failed write asks before anything leaves.
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    // Esc belongs to the guard first (the page defers): stay, zen stands.
    // The guard's keyboard listener lands with its mount effect; wait for the
    // safe answer to take focus before sending the Escape that asks it.
    const stay = screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") });
    await waitFor(() => expect(document.activeElement).toBe(stay));
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByRole("button", { name: EXIT })).toBeTruthy();
    // The failed flush lifted the swap window — the room's prose edits
    // again (the pin: a failed flush leaves editing ON). Wait for the
    // editable state to land instead of asserting it synchronously, so a
    // slow remount under load cannot false-fail the pin.
    const stayedBox = screen.getByRole("textbox", { name: PROSE });
    await waitFor(() => expect(stayedBox.getAttribute("contenteditable")).toBe("true"));
    await typeIntoProse(" Bleibt.");
    await waitFor(() => expect(stayedBox.textContent).toContain("Bleibt."));
    // The next exit ask fails again — the draft is still unsaved.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    for (let i = 0; i < api.PUT.mock.results.length; i += 1) await expectReturned(api.PUT, i, 500, answer);
    expect(api.PUT.mock.calls.at(-1)![1].body.body).toContain("Bleibt.");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.discard") }));
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    // The discarded words never reached the wire — the cache's truth stands.
    // The desk's editor mounts asynchronously after the exit, so await it.
    const box = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(box.textContent).toContain("Ich kalibrierte die Sensoren."));
    expect(box.textContent).not.toContain("Words.");
    // The discard exit returns the desk's focus (the healthy exit's own
    // rule) — the guard's opener-restore no-ops on the detached zen node,
    // so the exit carries it. The door's ref takes the pending flag exactly
    // at remount (Task 21's deterministic return, no rAF race). Poll the
    // condition with an explicit ceiling: the remount lands in React's async
    // commit, which can run past the suite's implicit asyncUtilTimeout under
    // full-suite load.
    await waitFor(
      () =>
        expect(document.activeElement).toBe(
          screen.getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") }),
        ),
      { timeout: 10000 },
    );
  }, 15000);

  it("the session is the zen spell — re-entry starts a fresh timer and counter", async () => {
    liveBodyWorld(`${S12.body} Eins zwei.`);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    await typeIntoProse(" Eins zwei.");
    expect(await screen.findByText(/Sitzung: 2 W/)).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    await expectReturned(api.PUT, 0, 200);
    await enterZen();
    expect(screen.getByText("25:00")).toBeTruthy();
    expect(await screen.findByText(/Sitzung: 0 W/)).toBeTruthy();
  });

  it("an unavailable aggregate keeps the neutral in the counter — never an invented today", async () => {
    activityAnswer = async () => reply.get("/api/writing/activity", 422, { detail: [{ loc: ["query", "days"], msg: "unavailable", type: "value_error" }] });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await enterZen();
    expect(await screen.findByText(/Heute: — · Sitzung: 0 W/)).toBeTruthy();
  });
});

describe("the zen swap window (the Codacy fix) — the transition locks the live editor", () => {
  const PROSE = catalogText(de, "writing.workspace.editor.proseLabel");
  const FOCUS = catalogText(de, "writing.workspace.ribbon.focus");
  const FOCUS_BUSY = catalogText(de, "writing.workspace.ribbon.focusBusy");
  const EXIT = catalogText(de, "writing.workspace.zen.exit");
  const EXIT_BUSY = catalogText(de, "writing.workspace.zen.exitBusy");

  /** Hold the scene refetch the swap awaits — the window stands open until
   *  release. Armed AFTER the initial reads, so only the swap's own refetch
   *  (the flush's invalidation family) waits on the gate. */
  function refetchGate() {
    const base = scenesAnswer;
    let held = false;
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    scenesAnswer = async (chapterId) => {
      if (held) await gate;
      return base(chapterId);
    };
    return {
      hold: () => {
        held = true;
      },
      release: () => release?.(),
    };
  }

  it("entry: the window locks the desk editor and busies the Fokus door — the swap lifts both", async () => {
    liveBodyWorld(` Mehr Text.${S12.body}`);
    const gate = refetchGate();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoProse(" Mehr Text.");
    const box = screen.getByRole("textbox", { name: PROSE });
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    gate.hold();
    await pressZenKey("F9");
    // The flush lands; the refetch the swap awaits is held — the window stands.
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    await expectReturned(api.PUT, 0, 200);
    await waitFor(() => expect(box.getAttribute("contenteditable")).toBe("false"));
    const door = screen.getByRole("button", { name: FOCUS_BUSY });
    expect(door.hasAttribute("disabled")).toBe(true);
    // Keystrokes in the window are blocked — they would die with the unmount
    // (the refetched body predates them). No second write owes itself.
    await user.keyboard(" Fensterwort.");
    expect(box.textContent).not.toContain("Fensterwort.");
    expect(api.PUT).toHaveBeenCalledTimes(1);
    // A second F9 in the window is ignored — one swap, not a toggle race.
    await pressZenKey("F9");
    gate.release();
    // The swap lands: the room stands on the saved words, its editor live,
    // the pending flag lifted (the exit chip wears its resting face).
    expect(await screen.findByRole("button", { name: EXIT })).toBeTruthy();
    // The entry swap lands on a freshly mounted room: wait for its prose box
    // instead of racing the commit that rendered EXIT.
    const zenBox = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(zenBox.getAttribute("contenteditable")).toBe("true"));
    expect(zenBox.textContent).toContain("Mehr Text.");
    expect(zenBox.textContent).not.toContain("Fensterwort.");
    expect(screen.getByRole("button", { name: EXIT }).hasAttribute("disabled")).toBe(false);
  });

  it("exit: the window locks the room editor and busies the exit chip — the swap lifts both", async () => {
    liveBodyWorld(`${S12.body} Noch ein Satz.`);
    const gate = refetchGate();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await pressZenKey("F9");
    expect(await screen.findByRole("button", { name: EXIT })).toBeTruthy();
    await typeIntoProse(" Noch ein Satz.");
    const box = screen.getByRole("textbox", { name: PROSE });
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    gate.hold();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    await expectReturned(api.PUT, 0, 200);
    await waitFor(() => expect(box.getAttribute("contenteditable")).toBe("false"));
    const chip = screen.getByRole("button", { name: EXIT_BUSY });
    expect(chip.hasAttribute("disabled")).toBe(true);
    await user.keyboard(" Fensterwort.");
    expect(box.textContent).not.toContain("Fensterwort.");
    expect(api.PUT).toHaveBeenCalledTimes(1);
    // A second Esc in the window is ignored — the guard owns no ask here.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    gate.release();
    // The desk returns on the saved words, its editor live, the door resting.
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
    // The exit swap lands on a freshly mounted desk: wait for its prose box
    // instead of racing the commit that rendered the ribbon.
    const deskBox = await screen.findByRole("textbox", { name: PROSE });
    await waitFor(() => expect(deskBox.getAttribute("contenteditable")).toBe("true"));
    expect(deskBox.textContent).toContain("Noch ein Satz.");
    expect(deskBox.textContent).not.toContain("Fensterwort.");
    expect(screen.getByRole("button", { name: FOCUS }).hasAttribute("disabled")).toBe(false);
  });

  it("a failed entry flush keeps editing on — the window lifts, the room stays closed", async () => {
    liveBodyWorld(` Ungesichert.${S12.body}`);
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoProse(" Ungesichert.");
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(strictReply(answer, { params: { path: { scene_id: S12.id } }, body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version } }));
    await pressZenKey("F9");
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    // The failed flush keeps the room closed (the writer saves first) and
    // lifts the window: the door rests, the prose edits again.
    expect(screen.queryByRole("button", { name: EXIT })).toBeNull();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: FOCUS }).hasAttribute("disabled")).toBe(false),
    );
    const box = screen.getByRole("textbox", { name: PROSE });
    expect(box.getAttribute("contenteditable")).toBe("true");
    box.focus();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard(" Weiter.");
    expect(box.textContent).toContain("Weiter.");
    await expectReturned(api.PUT, 0, 500, answer);
  });
});

describe("book settings and the goal setters (Task 19) — the page's doors", () => {
  it("the identity card's door opens the book settings; Fertig returns the focus", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const door = screen.getByRole("button", { name: catalogText(de, "writing.workspace.identity.settings") });
    fireEvent.click(door);
    // The form mounts once the reads settle — the title field is its face.
    const titleField = (await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"))) as HTMLInputElement;
    expect(screen.getByRole("heading", { name: catalogText(de, "writing.settings.title") })).toBeTruthy();
    // The dialog reads the real novel — the title field opens on it.
    expect(titleField.value).toBe("Dead Signal");
    fireEvent.click(screen.getByRole("button", { name: `${catalogText(de, "writing.settings.close")} (${catalogText(de, "writing.workspace.crud.close")})` }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: catalogText(de, "writing.settings.title") })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(door));
  }, 15000);

  it("a settings save rides the novel PATCH and the shelf family refetches", async () => {
    const answer = reply.patch("/api/writing/novels/{novel_id}", 200, { ...NOVEL, title: "Dead Signal II" });
    const strictPatch = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { title: "Dead Signal II" },
    });
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const delivered = strictPatch(path, init);
      novelAnswer = async () => reply.get("/api/writing/novels/{novel_id}", 200, { ...NOVEL, title: "Dead Signal II" });
      return delivered;
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.identity.settings") }));
    const title = await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    fireEvent.change(title, { target: { value: "Dead Signal II" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ title: "Dead Signal II" });
    // The dialog closes; the refetched row speaks the new title.
    await waitFor(() => expect(screen.queryByRole("heading", { name: catalogText(de, "writing.settings.title") })).toBeNull());
    expect((await screen.findAllByText("Dead Signal II")).length).toBeGreaterThan(0);
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(api.PATCH.mock.results[0]?.value).toBe(answer);
    const delivered = api.PATCH.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(200);
  }, 15000);

  it("the ring's setter opens the daily goal dialog — the save rides the settings PATCH", async () => {
    const answer = reply.patch("/api/settings", 200, settings({ locale: "de", daily_goal_words: 500 }));
    api.PATCH.mockImplementation(
      strictReply(answer, { body: { locale: "de", daily_goal_words: 750 } }),
    );
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const ring = screen.getByTestId("explorer-ring");
    fireEvent.click(within(ring).getByRole("button", { name: catalogText(de, "writing.workspace.ring.edit") }));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    expect((field as HTMLInputElement).value).toBe("500");
    await waitFor(() => expect((screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(field, { target: { value: "750" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/settings");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ locale: "de", daily_goal_words: 750 });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(api.PATCH.mock.results[0]?.value).toBe(answer);
    const delivered = api.PATCH.mock.results[0]?.value as { response: Response };
    expect(delivered.response.status).toBe(200);
  }, 15000);

  it("the daily setter opens on the stored goal while the aggregate is pending", async () => {
    // The aggregate never answers — the ring keeps its skeleton, but the
    // setter's field reads the SETTINGS row (the save's own source).
    activityAnswer = () => new Promise(() => {});
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const ring = screen.getByTestId("explorer-ring");
    fireEvent.click(within(ring).getByRole("button", { name: catalogText(de, "writing.workspace.ring.edit") }));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.dailyLabel"));
    expect((field as HTMLInputElement).value).toBe("500");
  }, 15000);

  it("the ribbon pill's setter opens the chapter goal dialog — the save rides the chapter PUT", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const ribbon = screen.getByTestId("workspace-ribbon");
    fireEvent.click(within(ribbon).getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.targetEdit") }));
    const field = await screen.findByLabelText(catalogText(de, "writing.workspace.goal.chapterLabel"));
    fireEvent.change(field, { target: { value: "1000" } });
    putChapterAnswer = async (chapterId, body, init) => strictAt("/api/writing/chapters/{chapter_id}", init, reply.put("/api/writing/chapters/{chapter_id}", 200, { ...(chapterId === "c1" ? CH1 : CH2), ...(body as { target_words?: number | null }) }), { params: { path: { chapter_id: "c1" } }, body: { target_words: 1000 } });
    // The structure refetch reads the changed row — the goal stands.
    chaptersAnswer = async () => reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, target_words: 1000 }, CH2]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    const call = api.PUT.mock.calls.find((entry) => entry[0] === "/api/writing/chapters/{chapter_id}");
    expect(call?.[1].body).toEqual({ target_words: 1000 });
    // The pill reads the refetched row — the real pair stands.
    expect(
      await within(ribbon).findByText(
        catalogText(de, "writing.workspace.ribbon.targetValue").replace("{count, number}", "765").replace("{target, number}", "1.000"),
      ),
    ).toBeTruthy();
  }, 15000);
});

describe("the confirmed scene split — menu, atomic request, focus and one undo", () => {
  const SPLIT = catalogText(de, "writing.workspace.tree.splitScene");
  const CONFIRM = catalogText(de, "writing.workspace.split.confirm");
  const UNDO = catalogText(de, "writing.workspace.split.undoAction");
  const ORIGINAL = "Erster Absatz.\n\nZweiter Absatz.\n\nDritter Absatz.";
  const FLUSHED = ` Mehr.${ORIGINAL}`;

  async function openSceneMenu(sceneLabel: RegExp) {
    const row = screen.getByRole("button", { name: sceneLabel }).closest("[data-testid^='tree-scene-']");
    const trigger = within(row as HTMLElement).getByRole("button", {
      name: catalogText(de, "writing.workspace.tree.sceneOptions"),
    });
    fireEvent.click(trigger);
  }

  /** The world the split tests share. The menu door is an END split: the
   *  old scene keeps the whole body, the created scene starts empty and the
   *  panel carries the title. */
  function splitWorld(world: { splitBody?: string; splitVersion?: string; sceneId?: string } = {}) {
    const sceneId = world.sceneId ?? "s12";
    const baseScene = sceneId === "s11" ? S11 : S12;
    const splitBody = world.splitBody ?? (sceneId === "s11" ? S11.body : ORIGINAL);
    const splitVersion = world.splitVersion ?? (sceneId === "s11" ? S11.body_version : S12.body_version);
    let rows: Scene[] = [S11, { ...S12, body: ORIGINAL }];
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1" ? rows : chapterId === "c2" ? [S21] : []);
    splitSceneAnswer = async (_sceneId, _body, init) => {
      const base = { ...baseScene, body: splitBody, body_version: splitVersion };
      const scene: Scene = {
        ...base,
        body: splitBody,
        body_version: "v-split-old",
      };
      const created: Scene = {
        ...base,
        id: `${sceneId}-split`,
        position: base.position + 1,
        title: "",
        body: "",
        word_count: 0,
        body_version: "v-split-new",
      };
      // The refetches after the split must answer the committed world, not
      // the pre-split rows: the cache write is reconciled by a fresh read.
      rows = splitScenesInCache(rows, scene, created);
      return strictAt("/api/writing/scenes/{scene_id}/split", init, reply.post("/api/writing/scenes/{scene_id}/split", 201, { scene, created }), { params: { path: { scene_id: sceneId } }, body: { title: "", before: splitBody, after: "", expected_version: splitVersion } });
    };
    undoSplitAnswer = async (_sceneId, _body, init) => {
      const base = { ...baseScene, body: splitBody, body_version: splitVersion };
      const restored: Scene = { ...base, body_version: "v-undone" };
      rows = undoSplitScenesInCache(rows, restored, `${sceneId}-split`);
      return strictAt("/api/writing/scenes/{scene_id}/split/undo", init, reply.post("/api/writing/scenes/{scene_id}/split/undo", 200, restored), { params: { path: { scene_id: sceneId } }, body: { body: splitBody, next_scene_id: `${sceneId}-split`, expected_version: "v-split-old", next_expected_version: "v-split-new" } });
    };
  }

  it("the menu split posts the end seat, selects and focuses the new scene, and one undo restores both", async () => {
    splitWorld();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    const panel = await screen.findByTestId("scene-split-panel");
    expect((within(panel).getByLabelText(catalogText(de, "writing.workspace.split.titleLabel")) as HTMLInputElement).value).toBe("");
    fireEvent.click(within(panel).getByRole("button", { name: CONFIRM }));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}/split",
        expect.objectContaining({
          params: { path: { scene_id: "s12" } },
          body: {
            title: "",
            before: ORIGINAL,
            after: "",
            expected_version: "v-s12",
          },
        }),
      ),
    );
    // The created scene is the selection and the editor's focus.
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: catalogText(de, "writing.workspace.untitledScene"),
      }),
    ).toBeTruthy();
    await waitFor(() =>
      expect(document.activeElement?.closest(".workspace-prose-live")).not.toBeNull(),
    );
    const offer = screen.getByTestId("split-undo");
    expect(offer.textContent).toContain(catalogText(de, "writing.workspace.split.undoBody"));

    fireEvent.click(within(offer).getByRole("button", { name: UNDO }));
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}/split/undo",
        expect.objectContaining({
          params: { path: { scene_id: "s12" } },
          body: expect.objectContaining({
            body: ORIGINAL,
            next_scene_id: "s12-split",
            expected_version: "v-split-old",
            next_expected_version: "v-split-new",
          }),
        }),
      ),
    );
    // The original selection and body stand again; the offer is gone.
    expect(await screen.findByRole("heading", { level: 1, name: "Das Signal im Permafrost" })).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("split-undo")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toEqual({ title: "", before: ORIGINAL, after: "", expected_version: "v-s12" });
    expect(api.POST.mock.calls[1]![1].body).toEqual({ body: ORIGINAL, next_scene_id: "s12-split", expected_version: "v-split-old", next_expected_version: "v-split-new" });
    await expectReturned(api.POST, 0, 201); await expectReturned(api.POST, 1, 200);
  }, 20000);

  it("the split CAS carries the document's stamp, not a refetched cache row", async () => {
    splitWorld();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    // A background refetch moves the cached row's stamp. The live document
    // was initialized from v-s12 and was never saved, so its guard must stay
    // v-s12; sending the cache's v-other would overwrite the other writer.
    scenesAnswer = async (chapterId) => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c1"
          ? [S11, { ...S12, body: ORIGINAL, body_version: "v-other" }]
          : chapterId === "c2"
            ? [S21]
            : []);
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["scenes", "c1"] });
    });
    await waitFor(() => {
      const rows = queryClient.getQueryData<Scene[]>(["scenes", "c1"]);
      expect(rows?.find((row) => row.id === "s12")?.body_version).toBe("v-other");
    });

    // The stale split is refused: the server's stored version is not the
    // one the document carries.
    const answer = reply.post("/api/writing/scenes/{scene_id}/split", 409, {
      detail: { code: "scene_conflict", scene: { ...S12, body: ORIGINAL, body_version: "v-other" } },
    });
    api.POST.mockImplementation(strictReply(answer, {
      params: { path: { scene_id: "s12" } },
      body: { title: "", before: ORIGINAL, after: "", expected_version: "v-s12" },
    }));
    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}/split",
        expect.objectContaining({
          body: expect.objectContaining({ expected_version: "v-s12" }),
        }),
      ),
    );
    const error = await screen.findByTestId("scene-split-error");
    expect(error.textContent).toBe(catalogText(de, "writing.workspace.split.conflict"));
    expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/split", { params: { path: { scene_id: "s12" } }, body: { title: "", before: ORIGINAL, after: "", expected_version: "v-s12" } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.results[0]?.value).toBe(answer);
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  }, 20000);

  it("a refused split keeps the editor's body and names the failure in the open panel", async () => {
    splitWorld();
    const answer = reply.post("/api/writing/scenes/{scene_id}/split", 404, { detail: "scene not found" });
    api.POST.mockImplementation(strictReply(answer, {
      params: { path: { scene_id: "s12" } },
      body: { title: "", before: ORIGINAL, after: "", expected_version: "v-s12" },
    }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(
      await screen.findByRole("button", { name: CONFIRM }),
    );
    const error = await screen.findByTestId("scene-split-error");
    expect(error.textContent).toBe(catalogText(de, "writing.workspace.split.failed"));
    // The prose is untouched — the panel is the only thing that failed.
    expect(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).textContent).toContain(
      "Dritter Absatz.",
    );
    // The source was flushed BEFORE the request, so there is no draft to
    // re-schedule and no second PUT on the failure path.
    expect(api.PUT).not.toHaveBeenCalled();
    expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/split", { params: { path: { scene_id: "s12" } }, body: { title: "", before: ORIGINAL, after: "", expected_version: "v-s12" } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.results[0]?.value).toBe(answer);
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(404);
  }, 15000);

  it("the confirm flushes the pending draft first and splits with the flushed stamp", async () => {
    splitWorld({ splitBody: FLUSHED, splitVersion: "v-flushed" });
    // The flush advances the stamp; the split must carry the landed one, not
    // the document's pre-flush version.
    putSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: FLUSHED, body_version: "v-flushed" }), { params: { path: { scene_id: S12.id } }, body: { body: FLUSHED, expected_version: "v-s12" } });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await typeIntoProse(" Mehr.");

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));

    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/split", {
        params: { path: { scene_id: "s12" } },
        body: { title: "", before: FLUSHED, after: "", expected_version: "v-flushed" },
      }),
    );
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ body: FLUSHED, expected_version: "v-s12" });
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(
      api.PUT.mock.invocationCallOrder[0]! < api.POST.mock.invocationCallOrder[0]!,
    ).toBe(true);
    // The split landed: the offer stands, no failure faces the panel, and
    // both responses came back with their success statuses.
    expect(await screen.findByTestId("split-undo")).toBeTruthy();
    expect(screen.queryByTestId("scene-split-error")).toBeNull();
    await expectReturned(api.PUT, 0, 200); await expectReturned(api.POST, 0, 201);
  }, 20000);

  it("a failed flush keeps the panel open and cuts nothing", async () => {
    splitWorld();
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(strictReply(answer, {
      params: { path: { scene_id: "s12" } },
      body: { body: FLUSHED, expected_version: "v-s12" },
    }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await typeIntoProse(" Mehr.");

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));

    const error = await screen.findByTestId("scene-split-error");
    expect(error.textContent).toBe(catalogText(de, "writing.workspace.split.failed"));
    // Nothing was cut: no split request went out and the editor keeps the
    // words whose save failed.
    expect(api.POST).not.toHaveBeenCalled();
    expect(
      screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).textContent,
    ).toContain("Mehr.");
    expect(screen.getByTestId("scene-split-panel")).toBeTruthy();
    expect(api.PUT.mock.calls[0]![1].body.expected_version).toBe("v-s12");
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Mehr.");
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
  }, 20000);

  it("a conflict on the pre-split flush names the split's conflict copy", async () => {
    splitWorld();
    const answer = reply.put("/api/writing/scenes/{scene_id}", 409, {
      detail: { code: "scene_conflict", scene: { ...S12, body_version: "v-other" } },
    });
    api.PUT.mockImplementation(strictReply(answer, {
      params: { path: { scene_id: "s12" } },
      body: { body: FLUSHED, expected_version: "v-s12" },
    }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await typeIntoProse(" Mehr.");

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));

    const error = await screen.findByTestId("scene-split-error");
    expect(error.textContent).toBe(catalogText(de, "writing.workspace.split.conflict"));
    expect(api.POST).not.toHaveBeenCalled();
    expect(api.PUT.mock.calls[0]![1].body.expected_version).toBe("v-s12");
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Mehr.");
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(api.PUT.mock.results[0]?.value).toBe(answer);
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  }, 20000);

  it("a late pre-split refetch cannot overwrite the split pair", async () => {
    splitWorld();
    let splitCreated: Scene | null = null;
    splitSceneAnswer = async (_sceneId, _body, init) => {
      const scene: Scene = { ...S12, body: FLUSHED, body_version: "v-split-old" };
      splitCreated = { ...S12, id: "s12-split", position: S12.position + 1, title: "", body: "", word_count: 0, body_version: "v-split-new" };
      return strictAt("/api/writing/scenes/{scene_id}/split", init, reply.post("/api/writing/scenes/{scene_id}/split", 201, { scene, created: splitCreated }), { params: { path: { scene_id: "s12" } }, body: { title: "", before: FLUSHED, after: "", expected_version: "v-flushed" } });
    };
    putSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: FLUSHED, body_version: "v-flushed" }), { params: { path: { scene_id: S12.id } }, body: { body: FLUSHED, expected_version: "v-s12" } });

    let c1Reads = 0;
    let releaseStale!: () => void;
    let staleResolved = false;
    const staleGate = new Promise<void>((resolve) => {
      releaseStale = resolve;
    });
    scenesAnswer = async (chapterId) => {
      if (chapterId === "c2") return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S21]);
      if (chapterId !== "c1") return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
      c1Reads += 1;
      if (c1Reads === 1) {
        return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S11, { ...S12, body: ORIGINAL }]);
      }
      if (c1Reads === 2) {
        // The flush's save invalidated the scene key; this refetch carries
        // the pre-split rows and lands only after the split has answered.
        await staleGate;
        staleResolved = true;
        return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S11, { ...S12, body: ORIGINAL }]);
      }
      return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [
        S11,
        { ...S12, body: FLUSHED, body_version: "v-split-old" },
        ...(splitCreated === null ? [] : [splitCreated]),
      ]);
    };

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await typeIntoProse(" Mehr.");

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByTestId("split-undo");

    // The stale read lands after the split's pair was written.
    await act(async () => {
      releaseStale();
      await staleGate;
    });
    await waitFor(() => expect(staleResolved).toBe(true));

    await waitFor(() => {
      const rows = queryClient.getQueryData<Scene[]>(["scenes", "c1"]) ?? [];
      expect(rows.some((row) => row.id === "s12-split")).toBe(true);
      expect(rows.find((row) => row.id === "s12")?.body).toBe(FLUSHED);
      expect(rows.find((row) => row.id === "s12")?.body).not.toBe(ORIGINAL);
    });
    expect(screen.getByTestId("tree-scene-s12-split")).toBeTruthy();
    await expectReturned(api.PUT, 0, 200); await expectReturned(api.POST, 0, 201);
  }, 25000);

  it("a late post-split refetch cannot put the undone scene back", async () => {
    splitWorld();
    const splitRow: Scene = { ...S12, body: "Erster Absatz.", body_version: "v-split-old" };
    const createdRow: Scene = {
      ...S12,
      id: "s12-split",
      position: S12.position + 1,
      title: "",
      body: "Zweiter Absatz.\n\nDritter Absatz.",
      word_count: 3,
      body_version: "v-split-new",
    };
    const undoneRow: Scene = { ...S12, body: ORIGINAL, body_version: "v-undone" };
    let currentRows: Scene[] = [S11, { ...S12, body: ORIGINAL }];
    splitSceneAnswer = async (_sceneId, _body, init) => { currentRows = [S11, splitRow, createdRow]; return strictAt("/api/writing/scenes/{scene_id}/split", init, reply.post("/api/writing/scenes/{scene_id}/split", 201, { scene: splitRow, created: createdRow }), { params: { path: { scene_id: "s12" } }, body: { title: "", before: ORIGINAL, after: "", expected_version: S12.body_version } }); };
    undoSplitAnswer = async (_sceneId, _body, init) => { currentRows = [S11, undoneRow]; return strictAt("/api/writing/scenes/{scene_id}/split/undo", init, reply.post("/api/writing/scenes/{scene_id}/split/undo", 200, undoneRow), { params: { path: { scene_id: "s12" } }, body: { body: ORIGINAL, next_scene_id: "s12-split", expected_version: "v-split-old", next_expected_version: "v-split-new" } }); };

    let c1Reads = 0;
    let releaseStale!: () => void;
    let staleResolved = false;
    const staleGate = new Promise<void>((resolve) => {
      releaseStale = resolve;
    });
    scenesAnswer = async (chapterId) => {
      if (chapterId === "c2") return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S21]);
      if (chapterId !== "c1") return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
      c1Reads += 1;
      if (c1Reads === 1) return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, currentRows);
      if (c1Reads === 2) {
        // The split's reconciliation read carries the split rows and lands
        // only after the undo has answered.
        await staleGate;
        staleResolved = true;
        return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, [S11, splitRow, createdRow]);
      }
      return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, currentRows);
    };

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByTestId("split-undo");
    // The split's reconciliation read is open across the undo.
    await waitFor(() => expect(c1Reads).toBe(2));

    fireEvent.click(screen.getByRole("button", { name: UNDO }));
    await waitFor(() => {
      const rows = queryClient.getQueryData<Scene[]>(["scenes", "c1"]) ?? [];
      expect(rows.some((row) => row.id === "s12-split")).toBe(false);
      expect(rows.find((row) => row.id === "s12")?.body).toBe(ORIGINAL);
    });

    // The held read lands after the undo: it must not resurrect the split.
    await act(async () => {
      releaseStale();
      await staleGate;
    });
    await waitFor(() => expect(staleResolved).toBe(true));
    await waitFor(() => {
      const rows = queryClient.getQueryData<Scene[]>(["scenes", "c1"]) ?? [];
      expect(rows.some((row) => row.id === "s12-split")).toBe(false);
      expect(rows.find((row) => row.id === "s12")?.body).toBe(ORIGINAL);
    });
    expect(screen.queryByTestId("tree-scene-s12-split")).toBeNull();
    await expectReturned(api.POST, 0, 201); await expectReturned(api.POST, 1, 200);
  }, 25000);

  it("undo of the already-active scene restores the tail and the stamp", async () => {
    splitWorld();
    // A caret split moves the tail: the original keeps only the head and the
    // new scene carries the rest. Undo restores the full body on the SAME
    // scene row the editor is already showing. The read mock follows the
    // phase, because the mutations invalidate the scene family.
    let phase: "initial" | "split" | "undone" = "initial";
    const splitRow: Scene = {
      ...S12,
      body: "Erster Absatz.",
      body_version: "v-split-old",
    };
    const createdRow: Scene = {
      ...S12,
      id: "s12-split",
      position: 3,
      title: "",
      body: "Zweiter Absatz.\n\nDritter Absatz.",
      word_count: 3,
      body_version: "v-split-new",
    };
    scenesAnswer = async (chapterId) => {
      if (chapterId !== "c1") return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, chapterId === "c2" ? [S21] : []);
      const rows =
        phase === "split"
          ? [S11, splitRow, createdRow]
          : phase === "undone"
            ? [S11, { ...S12, body: ORIGINAL, body_version: "v-undone" }]
            : [S11, { ...S12, body: ORIGINAL }];
      return reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, rows);
    };
    splitSceneAnswer = async (_sceneId, _body, init) => { phase = "split"; return strictAt("/api/writing/scenes/{scene_id}/split", init, reply.post("/api/writing/scenes/{scene_id}/split", 201, { scene: splitRow, created: createdRow }), { params: { path: { scene_id: "s12" } }, body: { title: "", before: ORIGINAL, after: "", expected_version: S12.body_version } }); };
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByTestId("split-undo");

    // Back to the original row — the selection the undo will restore.
    fireEvent.click(screen.getByRole("button", { name: /Szene 2 · Das Signal im Permafrost/ }));
    // The selection change remounts the editor; read the fresh node, not the
    // created scene's detached one.
    await screen.findByRole("heading", { level: 1, name: "Das Signal im Permafrost" });
    await waitFor(() =>
      expect(
        screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).textContent,
      ).toContain("Erster Absatz."),
    );
    expect(
      screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).textContent,
    ).not.toContain("Dritter Absatz.");

    undoSplitAnswer = async (_sceneId, _body, init) => { phase = "undone"; return strictAt("/api/writing/scenes/{scene_id}/split/undo", init, reply.post("/api/writing/scenes/{scene_id}/split/undo", 200, { ...S12, body: ORIGINAL, body_version: "v-undone" }), { params: { path: { scene_id: "s12" } }, body: { body: ORIGINAL, next_scene_id: "s12-split", expected_version: "v-split-old", next_expected_version: "v-split-new" } }); };
    fireEvent.click(screen.getByRole("button", { name: UNDO }));
    await waitFor(() =>
      expect(
        screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") }).textContent,
      ).toContain("Dritter Absatz."),
    );

    // The restored row's stamp is the live guard: a save with the pre-undo
    // version would be refused, so the mock answers 409 for anything else.
    putSceneAnswer = async (_sceneId, body, init) => {
      const expected = (body as { expected_version?: string }).expected_version;
      if (expected !== "v-undone") return strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 409, { detail: { code: "scene_conflict", scene: { ...S12, body_version: "v-other" } } }), { params: { path: { scene_id: S12.id } }, body: { body: `${ORIGINAL} Mehr.`, expected_version: "v-split-old" } });
      return strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, body: `${ORIGINAL} Mehr.`, body_version: "v-after-undo" }), { params: { path: { scene_id: S12.id } }, body: { body: `${ORIGINAL} Mehr.`, expected_version: "v-undone" } });
    };
    await typeIntoProse(" Mehr.");
    await waitFor(() =>
      expect(api.PUT).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}",
        expect.objectContaining({
          params: { path: { scene_id: "s12" } },
          body: expect.objectContaining({ expected_version: "v-undone" }),
        }),
      ),
    );
    expect(screen.queryByTestId("save-conflict")).toBeNull();
    await expectReturned(api.POST, 0, 201); await expectReturned(api.POST, 1, 200); await expectReturned(api.PUT, 0, 200);
  }, 25000);

  it("the first prose edit dismisses the undo offer", async () => {
    splitWorld();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByRole("heading", { level: 1, name: catalogText(de, "writing.workspace.untitledScene") });
    await waitFor(() => expect(document.activeElement?.closest(".workspace-prose-live")).not.toBeNull());
    expect(screen.getByTestId("split-undo")).toBeTruthy();

    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard(" Mehr.");
    await waitFor(() => expect(screen.queryByTestId("split-undo")).toBeNull());
  }, 20000);

  it("a failed undo shows the alert and clears the offer", async () => {
    splitWorld();
    const basePost = api.POST.getMockImplementation();
    const answer = reply.post("/api/writing/scenes/{scene_id}/split/undo", 409, {
      detail: { code: "scene_conflict", scene: { ...S12, body: ORIGINAL, body_version: "v-other" } },
    });
    const strictUndo = strictReply(answer, {
      params: { path: { scene_id: "s12" } },
      body: {
        body: ORIGINAL,
        next_scene_id: "s12-split",
        expected_version: "v-split-old",
        next_expected_version: "v-split-new",
      },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path !== "/api/writing/scenes/{scene_id}/split/undo") return basePost!(path, init);
      return Promise.resolve(strictUndo(path, init));
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByTestId("split-undo");

    fireEvent.click(screen.getByRole("button", { name: UNDO }));
    const alert = await screen.findByTestId("split-undo-error");
    expect(alert.textContent).toContain(catalogText(de, "writing.workspace.split.undoFailed"));
    expect(screen.queryByTestId("split-undo")).toBeNull();
    expect(api.POST).toHaveBeenLastCalledWith("/api/writing/scenes/{scene_id}/split/undo", { params: { path: { scene_id: "s12" } }, body: { body: ORIGINAL, next_scene_id: "s12-split", expected_version: "v-split-old", next_expected_version: "v-split-new" } });
    expect(api.POST.mock.results[1]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[1]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(409);
  }, 20000);

  it("the undo bar stands over zen too", async () => {
    splitWorld();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());
    await openSceneMenu(/Szene 2 · Das Signal im Permafrost/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    fireEvent.click(await screen.findByRole("button", { name: CONFIRM }));
    await screen.findByTestId("split-undo");

    await pressZenKey("F9");
    expect(
      await screen.findByRole("button", { name: catalogText(de, "writing.workspace.zen.exit") }),
    ).toBeTruthy();
    expect(screen.getByTestId("split-undo")).toBeTruthy();
  }, 20000);

  it("a menu split on an inactive scene selects it first, then posts its end seat", async () => {
    splitWorld({ sceneId: "s11" });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    await openSceneMenu(/Szene 1 · An Bord der Vanguard/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    // The row's scene is selected before the editor that owns the token
    // mounts; the command opens there, never on the old scene.
    expect(await screen.findByRole("heading", { level: 1, name: "An Bord der Vanguard" })).toBeTruthy();
    fireEvent.click(
      await screen.findByRole("button", { name: CONFIRM }),
    );
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}/split",
        expect.objectContaining({
          params: { path: { scene_id: "s11" } },
          body: {
            title: "",
            before: S11.body,
            after: "",
            expected_version: "v-s11",
          },
        }),
      ),
    );
    expect(await screen.findByTestId("split-undo")).toBeTruthy();
    expect(screen.queryByTestId("scene-split-error")).toBeNull();
    await expectReturned(api.POST, 0, 201);
  }, 20000);

  it("a failed flush keeps the ask: discarding the guard opens the command on the target", async () => {
    splitWorld();
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(strictReply(answer, { params: { path: { scene_id: S12.id } }, body: { body: ` Wort.${ORIGINAL}`, expected_version: S12.body_version } }));
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await waitFor(() => expect(editorProps.instance).not.toBeNull());

    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const box = screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") });
    box.focus();
    await user.keyboard(" Wort.");

    await openSceneMenu(/Szene 1 · An Bord der Vanguard/);
    fireEvent.click(screen.getByRole("button", { name: SPLIT }));
    const guard = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(guard).getByRole("button", { name: catalogText(de, "writing.workspace.guard.discard") }),
    );

    expect(await screen.findByRole("heading", { level: 1, name: "An Bord der Vanguard" })).toBeTruthy();
    expect(await screen.findByTestId("scene-split-panel")).toBeTruthy();
    expect(api.PUT.mock.calls[0]![1].body.body).toContain("Wort.");
    await expectReturned(api.PUT, 0, 500, answer);
  }, 25000);
});

describe("the chat door (Ctrl+J)", () => {
  /** The door's chord at the page (jsdom's userAgent is no Mac, so Ctrl). */
  async function pressChatKey(target: Document | Element = document) {
    await act(async () => {});
    fireEvent.keyDown(target, { key: "j", ctrlKey: true });
  }

  it("toggles to the narratrix dock and back, and stands down while typing or in zen", async () => {
    const router = await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const basePath = `/novels/${NOVEL_ID}`;

    // On the desk it opens the dock.
    await pressChatKey();
    expect(await screen.findByTestId("chat-dock")).toBeTruthy();
    await waitFor(() => expect(router.state.location.pathname).toBe(`${basePath}/narratrix`));

    // While the writer types in a field (the chat composer itself), the
    // chord stands down — it must not toggle the dock shut under her text.
    // The negative waits a real beat (the positive toggle above needed
    // waitFor to land), so a wrong navigation has its chance to show.
    const composer = screen.getByLabelText(catalogText(de, "writing.chat.placeholder"));
    await act(async () => {});
    fireEvent.keyDown(composer, { key: "j", ctrlKey: true });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 100));
    });
    expect(router.state.location.pathname).toBe(`${basePath}/narratrix`);
    expect(screen.getByTestId("chat-dock")).toBeTruthy();

    // Pressed on the desk again it returns to the workspace base.
    await pressChatKey();
    await waitFor(() => expect(router.state.location.pathname).toBe(basePath));
    await waitFor(() => expect(screen.queryByTestId("chat-dock")).toBeNull());

    // In zen the room owns the desk: the chord stands down there too.
    await pressZenKey("F9");
    expect(await screen.findByRole("button", { name: catalogText(de, "writing.workspace.zen.exit") })).toBeTruthy();
    await pressChatKey();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 100));
    });
    expect(router.state.location.pathname).toBe(basePath);
    expect(screen.queryByRole("button", { name: catalogText(de, "writing.workspace.zen.exit") })).toBeTruthy();
    expect(screen.queryByTestId("chat-dock")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByTestId("workspace-ribbon")).toBeTruthy();
  }, 25000);
});

describe("a late hunk accept lands without remounting the scene now showing (2.2 H1)", () => {
  const ACCEPTED_S12: Scene = {
    ...S12,
    body: "Ich kalibrierte die Sensoren. Ersetzt.",
    body_version: "v-s12-2",
  };

  function pendingProposal(): ProposalRead {
    return {
      id: "p1",
      novel_id: NOVEL_ID,
      scene_id: "s12",
      kind: "rewrite",
      status: "pending",
      body_version: "v-s12",
      base_passage: "Ich kalibrierte die Sensoren.",
      base_start: 0,
      instruction: null,
      prompt_version: "p1",
      schema_version: "s1",
      model_config_hash: "h1",
      job_id: null,
      run_id: null,
      source_version_id: null,
      created_at: "2026-11-01T10:00:00Z",
      updated_at: "2026-11-01T10:00:00Z",
      hunks: [
        {
          id: "h1",
          proposal_id: "p1",
          ordinal: 0,
          base_start: 0,
          base_end: 29,
          replacement: "Ersetzt",
          quote: "Ich kalibrierte die Sensoren.",
          prefix: "",
          suffix: "",
          status: "pending",
          decided_at: null,
          created_at: "2026-11-01T10:00:00Z",
          updated_at: "2026-11-01T10:00:00Z",
        },
      ],
    };
  }

  function servePendingForS12() {
    proposalsAnswer = async (sceneId, status) =>
      reply.get(
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals",
        200,
        sceneId === "s12" && status === "pending" ? [pendingProposal()] : [],
      );
  }

  it("an accept for scene A resolving while B is active updates A's cache and leaves B's draft and editor untouched", async () => {
    servePendingForS12();
    const acceptPath = "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept";
    const answer = reply.post(acceptPath, 200, ACCEPTED_S12);
    const strictAccept = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID, scene_id: "s12", proposal_id: "p1", hunk_id: "h1" } },
      body: undefined,
    });
    let releaseAccept: (() => void) | null = null;
    let acceptRequested = false;
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const delivered = strictAccept(path, init);
      acceptRequested = true;
      return new Promise((resolve) => {
        releaseAccept = () => {
          liveScenes = liveScenes.map((row) => (row.id === "s12" ? ACCEPTED_S12 : row));
          resolve(delivered);
        };
      });
    });
    putSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S11, id: S11.id, body: ` Entwurf.${S11.body}` }), { params: { path: { scene_id: S11.id } }, body: { body: ` Entwurf.${S11.body}`, expected_version: "v-s11" } });

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const card = await screen.findByTestId("proposal-hunk-card");
    await user.click(within(card).getByTestId("proposal-hunk-accept"));
    await waitFor(() => expect(acceptRequested).toBe(true));

    // The writer moves to scene B and types an unsaved draft there.
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · An Bord der Vanguard/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "An Bord der Vanguard" })).toBeTruthy();
    const proseLabel = catalogText(de, "writing.workspace.editor.proseLabel");
    const textbox = await screen.findByRole("textbox", { name: proseLabel });
    const instanceBefore = editorProps.instance;
    textbox.focus();
    await user.keyboard(" Entwurf.");

    // The late accept for A resolves now.
    act(() => releaseAccept?.());
    await waitFor(() =>
      expect(
        queryClient.getQueryData<Scene[]>(["scenes", "c1"])?.find((row) => row.id === "s12")
          ?.body_version,
      ).toBe("v-s12-2"),
    );
    // No epoch bump for B: same editor instance, draft still in the prose.
    expect(editorProps.instance).toBe(instanceBefore);
    expect(textbox.textContent).toContain("Entwurf");
    // The draft lands on the wire under B's own stamp — never lost, never
    // written under A's accepted stamp.
    await waitFor(() => {
      const hit = api.PUT.mock.calls.find(
        (call) =>
          call[0] === "/api/writing/scenes/{scene_id}" &&
          call[1]?.params?.path?.scene_id === "s11" &&
          String(call[1]?.body?.body ?? "").includes("Entwurf"),
      );
      expect(hit).toBeDefined();
      expect(hit![1].body.expected_version).toBe("v-s11");
    });
    await expectReturned(api.PUT, 0, 200);
    expect(api.POST).toHaveBeenCalledWith(acceptPath, { params: { path: { novel_id: NOVEL_ID, scene_id: "s12", proposal_id: "p1", hunk_id: "h1" } } });
    await expectReturned(api.POST, 0, 200, answer);
  });

  it("an accept for the active scene remounts it as before (counter-probe)", async () => {
    servePendingForS12();
    const acceptPath = "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals/{proposal_id}/hunks/{hunk_id}/accept";
    const answer = reply.post(acceptPath, 200, ACCEPTED_S12);
    const strictAccept = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID, scene_id: "s12", proposal_id: "p1", hunk_id: "h1" } },
      body: undefined,
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path !== acceptPath) return Promise.reject(new Error(`unexpected POST: ${path}`));
      liveScenes = liveScenes.map((row) => (row.id === "s12" ? ACCEPTED_S12 : row));
      return Promise.resolve(strictAccept(path, init));
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const card = await screen.findByTestId("proposal-hunk-card");
    const instanceBefore = editorProps.instance;
    await user.click(within(card).getByTestId("proposal-hunk-accept"));
    expect(await screen.findByText(/Ersetzt\./)).toBeTruthy();
    await waitFor(() => expect(editorProps.instance).not.toBe(instanceBefore));
    expect(api.POST).toHaveBeenCalledWith(acceptPath, { params: { path: { novel_id: NOVEL_ID, scene_id: "s12", proposal_id: "p1", hunk_id: "h1" } } });
    await expectReturned(api.POST, 0, 200, answer);
  });
});

describe("scene version restores", () => {
  const restorePath = "/api/writing/scenes/{scene_id}/versions/{version_id}/restore";

  function answerVersionHistory() {
    const baseGet = api.GET.getMockImplementation();
    api.GET.mockImplementation(async (path, init) => {
      if (path !== "/api/writing/scenes/{scene_id}/versions") return baseGet!(path, init);
      const sceneId = init?.params?.path?.scene_id ?? "";
      return reply.get("/api/writing/scenes/{scene_id}/versions", 200, [{
        id: `old-${sceneId}`,
        scene_id: sceneId,
        novel_id: NOVEL_ID,
        kind: "manual",
        label: null,
        restored_from_version_id: null,
        char_count: 42,
        content_hash: `hash-${sceneId}`,
        created_at: "2026-12-14T10:00:00Z",
        is_live: false,
      }]);
    });
  }

  async function openVersionHistory() {
    fireEvent.click(await screen.findByTestId("version-history-door"));
    return screen.findByTestId("version-restore-door");
  }

  /** Reopens the panel through its own door only -- no door inside it is
   *  clicked, so a "no notice" assertion observes the remounted face
   *  before any dismissal path could clear the persisted entry. */
  async function reopenHistory() {
    fireEvent.click(await screen.findByTestId("version-history-door"));
    return screen.findByTestId("version-history");
  }

  async function selectScene(scene: Scene) {
    fireEvent.click(screen.getByRole("button", { name: new RegExp(`Szene \\d · ${scene.title}`) }));
    await screen.findByRole("heading", { level: 1, name: scene.title ?? "" });
  }

  function proseBox() {
    return screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") });
  }

  it("locks before the flush, keeps the lock across remounts, and releases scenes independently", async () => {
    answerVersionHistory();
    const finishSave = Promise.withResolvers<void>();
    const basePut = async (_sceneId: string, _body: unknown, init?: unknown) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: ` Ungesichert.${S12.body}` }), { params: { path: { scene_id: S12.id } }, body: { body: ` Ungesichert.${S12.body}`, expected_version: "v-s12" } });
    putSceneAnswer = async (sceneId, body, init) => {
      await finishSave.promise;
      return basePut(sceneId, body, init);
    };
    const restores = new Map<string, (scene: Scene) => void>();
    const restoreCalls = [
      { params: { path: { scene_id: "s12", version_id: "old-s12" } }, body: { expected_version: "v-s12" } },
      { params: { path: { scene_id: "s11", version_id: "old-s11" } }, body: { expected_version: "v-s11" } },
    ];
    let restoreStep = 0;
    const basePost = api.POST.getMockImplementation();
    api.POST.mockImplementation(async (path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      const expected = restoreCalls[restoreStep++];
      if (expected === undefined) throw new Error("unexpected restore call");
      strictAt(restorePath, init, reply.post(restorePath, 200, S12), expected);
      const sceneId = expected.params.path.scene_id;
      const restored = await new Promise<Scene>((resolve) => restores.set(sceneId, resolve));
      liveScenes = liveScenes.map((scene) => scene.id === restored.id ? restored : scene);
      return reply.post(restorePath, 200, restored);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    await typeIntoProse(DRAFT_WORDS);
    fireEvent.click(await openVersionHistory());
    const confirm = screen.getByTestId("version-restore-now");
    // Two confirmations in the same render: only the acquiring one may run.
    act(() => {
      fireEvent.click(confirm);
      fireEvent.click(confirm);
    });
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("false"));
    await waitFor(() => expect(api.PUT).toHaveBeenCalledWith(
      "/api/writing/scenes/{scene_id}", expect.objectContaining({ body: expect.anything() }),
    ));
    expect(api.POST.mock.calls.filter(([path]) => path === restorePath)).toHaveLength(0);
    finishSave.resolve();
    await waitFor(() => expect(restores.has(S12.id)).toBe(true));
    await expectReturned(api.PUT, 0, 200);

    // Closing just the panel does not release the editor.
    fireEvent.click(screen.getByTestId("version-history-door"));
    expect(screen.queryByTestId("version-history")).toBeNull();
    expect(proseBox().getAttribute("contenteditable")).toBe("false");
    await selectScene(S11);
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    await pressZenKey("F9");
    await screen.findByTestId("zen-mode");
    await pressZenKey("Escape");
    await screen.findByTestId("explorer-tree");

    await selectScene(S12);
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("false"));
    // Sync act: commit the keydown's state without draining the transition
    // chain — async act would run flush → invalidate → re-check to its end
    // and close the busy window before any assertion could see it.
    act(() => {
      fireEvent.keyDown(document, { key: "F9" });
    });
    // The refusal is synchronous: the Fokus door keeps its idle name. A
    // missing guard calls setZenTransition(true) in this same commit and
    // flips the name to focusBusy, so this lookup fails while the busy
    // window the old zen-mode absence check could not see still stands.
    expect(
      screen
        .getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") })
        .hasAttribute("disabled"),
    ).toBe(true);
    expect(screen.queryByTestId("zen-mode")).toBeNull();
    expect((await openVersionHistory()).hasAttribute("disabled")).toBe(true);

    await selectScene(S11);
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(restores.has(S11.id)).toBe(true));
    expect(api.POST.mock.calls.filter(([path]) => path === restorePath)).toHaveLength(2);
    await act(async () => restores.get(S12.id)!({
      ...S12, body: "Restored Alpha.", body_version: "restored-s12",
    }));
    expect(proseBox().getAttribute("contenteditable")).toBe("false");

    await selectScene(S12);
    await waitFor(() => {
      expect(proseBox().textContent).toBe("Restored Alpha.");
      expect(proseBox().getAttribute("contenteditable")).toBe("true");
    });
    await selectScene(S11);
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("false"));
    await act(async () => restores.get(S11.id)!({
      ...S11, body: "Restored Beta.", body_version: "restored-s11",
    }));
    await waitFor(() => {
      expect(proseBox().getAttribute("contenteditable")).toBe("true");
      expect(proseBox().textContent).toBe("Restored Beta.");
    });
    await expectReturned(api.POST, 0, 200); await expectReturned(api.POST, 1, 200);
  });

  it("shows a refused restore, unlocks the editor, and keeps the original prose", async () => {
    answerVersionHistory();
    const decline = Promise.withResolvers<void>();
    const basePost = api.POST.getMockImplementation();
    const answer = reply.post(restorePath, 404, { detail: "Scene or version not found" });
    const strictRestore = strictReply(answer, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    api.POST.mockImplementation((path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      const delivered = strictRestore(path, init);
      return decline.promise.then(() => delivered);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    const before = proseBox().textContent;
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("false"));
    decline.resolve();

    await within(screen.getByTestId("version-history")).findByText(
      catalogText(de, "writing.versions.restoreFailed"),
    );
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    expect(proseBox().textContent).toBe(before);
    expect(api.POST).toHaveBeenCalledWith(restorePath, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(404);
  });

  it("keeps a refused restore's notice with its scene across scene switches", async () => {
    answerVersionHistory();
    const basePost = api.POST.getMockImplementation();
    const answer = reply.post(restorePath, 404, { detail: "Scene or version not found" });
    const strictRestore = strictReply(answer, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    api.POST.mockImplementation((path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      return Promise.resolve(strictRestore(path, init));
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    const before = proseBox().textContent;
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await within(screen.getByTestId("version-history")).findByText(
      catalogText(de, "writing.versions.restoreFailed"),
    );
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    expect(proseBox().textContent).toBe(before);

    // The panel unmounts on a scene switch; the failure must not die
    // with it: coming back and reopening shows the same notice again
    // (only the panel door opens -- the row door is today's dismissal
    // path and would clear the entry under assertion).
    await selectScene(S11);
    await waitFor(() => expect(screen.queryByTestId("version-history")).toBeNull());
    await selectScene(S12);
    fireEvent.click(await screen.findByTestId("version-history-door"));
    expect(
      await within(screen.getByTestId("version-history")).findByText(
        catalogText(de, "writing.versions.restoreFailed"),
      ),
    ).toBeTruthy();
    // The editor stays unlocked and the prose untouched.
    expect(proseBox().getAttribute("contenteditable")).toBe("true");
    expect(proseBox().textContent).toBe(before);
    expect(api.POST).toHaveBeenCalledWith(restorePath, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(404);
  });

  it("records a mid-flight refusal under its own scene while the writer sits elsewhere", async () => {
    answerVersionHistory();
    const decline = Promise.withResolvers<void>();
    const basePost = api.POST.getMockImplementation();
    const answer = reply.post(restorePath, 404, { detail: "Scene or version not found" });
    const strictRestore = strictReply(answer, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    api.POST.mockImplementation((path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      const delivered = strictRestore(path, init);
      return decline.promise.then(() => delivered);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("false"));

    // The panel unmounts while the restore flies; the failure still
    // lands under S12 -- the doors closure holds its scene's id.
    await selectScene(S11);
    await act(async () => decline.resolve());

    // S11's editor never locked, so an unlock wait there would pass
    // regardless of the flight; back on S12 the released lock is the
    // landing's honest observable -- locked while in flight, unlocked
    // only once the refusal landed.
    await selectScene(S12);
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    fireEvent.click(await screen.findByTestId("version-history-door"));
    expect(
      await within(screen.getByTestId("version-history")).findByText(
        catalogText(de, "writing.versions.restoreFailed"),
      ),
    ).toBeTruthy();
    expect(proseBox().getAttribute("contenteditable")).toBe("true");
    expect(api.POST).toHaveBeenCalledWith(restorePath, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
    expect(delivered).toBe(answer);
    expect(delivered.response.status).toBe(404);
  });

  it("drops a superseded snapshot's late failure beside a newer restore", async () => {
    answerVersionHistory();
    const snapshotFlight = Promise.withResolvers<void>();
    let heldSnapshots = 0;
    let snapshotRejections = 0;
    let restoreCount = 0;
    const restored = { ...S12, body: "Restored last.", body_version: "restored-s12" };
    const basePost = api.POST.getMockImplementation();
    const versionsPath = "/api/writing/scenes/{scene_id}/versions";
    const expectedRestore = { params: { path: { scene_id: S12.id, version_id: "old-s12" } }, body: { expected_version: S12.body_version } };
    api.POST.mockImplementation(async (path, init) => {
      if (path === versionsPath) {
        // The snapshot flight is held across the panel's unmount, then
        // answers with a failure -- the superseded write under test.
        const answer = reply.post(versionsPath, 404, { detail: "snapshot refused" });
        strictAt(versionsPath, init, answer, { params: { path: { scene_id: S12.id } }, body: {} });
        heldSnapshots += 1;
        await snapshotFlight.promise;
        snapshotRejections += 1;
        return answer;
      }
      if (path !== restorePath) return basePost!(path, init);
      restoreCount += 1;
      if (restoreCount === 1) {
        return strictAt(restorePath, init, reply.post(restorePath, 404, { detail: "Scene or version not found" }), expectedRestore);
      }
      liveScenes = liveScenes.map((scene) => (scene.id === restored.id ? restored : scene));
      return strictAt(restorePath, init, reply.post(restorePath, 200, restored), expectedRestore);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");

    // A slow manual snapshot stays in flight across a scene switch and
    // the panel's remount.
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-snapshot"));
    await waitFor(() => expect(heldSnapshots).toBe(1));
    await selectScene(S11);
    await selectScene(S12);
    fireEvent.click(await screen.findByTestId("version-history-door"));

    // The restore starts (stamping after the snapshot) and fails: its
    // notice stands while the snapshot is still pending.
    fireEvent.click(screen.getByTestId("version-restore-door"));
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    expect(
      await within(screen.getByTestId("version-history")).findByText(
        catalogText(de, "writing.versions.restoreFailed"),
      ),
    ).toBeTruthy();

    // The stale snapshot rejects now: its write carries the older
    // stamp and is dropped -- the notice never flips to snapshot_failed.
    await act(async () => snapshotFlight.resolve());
    await waitFor(() => expect(snapshotRejections).toBe(1));
    await act(async () => {});
    expect(
      within(screen.getByTestId("version-history")).getByText(
        catalogText(de, "writing.versions.restoreFailed"),
      ),
    ).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "writing.versions.snapshotFailed"))).toBeNull();

    // A retry that lands clears the entry for good: the panel closes on
    // the epoch bump, the reopened one shows no notice at all.
    fireEvent.click(screen.getByTestId("version-restore-door"));
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(screen.queryByTestId("version-history")).toBeNull());
    await waitFor(() => expect(proseBox().textContent).toBe("Restored last."));
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    await reopenHistory();
    expect(screen.queryByText(catalogText(de, "writing.versions.restoreFailed"))).toBeNull();
    expect(screen.queryByText(catalogText(de, "writing.versions.snapshotFailed"))).toBeNull();
    expect(proseBox().textContent).toBe("Restored last.");
    await expectReturned(api.POST, 0, 404); await expectReturned(api.POST, 1, 404); await expectReturned(api.POST, 2, 200);
  });

  it("keeps the 409's stored scene with its scene across scene switches", async () => {
    answerVersionHistory();
    const stored = { ...S12, id: "s-other", body: "The other tab's text.", body_version: "v-other" };
    // The 409's scene conflict: the stored scene's body is the truth
    // the refused restore raced.
    const answer = reply.post(restorePath, 409, { detail: { code: "scene_conflict", scene: stored } });
    api.POST.mockImplementation(strictReply(answer, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    }));

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));

    const conflict = await within(screen.getByTestId("version-history")).findByTestId(
      "version-restore-conflict",
    );
    expect(conflict.textContent).toContain("The other tab's text.");

    // The stored body survives the panel's unmount with the scene
    // (only the panel door opens -- the row door is today's dismissal
    // path and would clear the entry under assertion).
    await selectScene(S11);
    await waitFor(() => expect(screen.queryByTestId("version-history")).toBeNull());
    await selectScene(S12);
    fireEvent.click(await screen.findByTestId("version-history-door"));
    const reopened = await within(screen.getByTestId("version-history")).findByTestId(
      "version-restore-conflict",
    );
    expect(reopened.textContent).toContain("The other tab's text.");
    expect(api.POST).toHaveBeenCalledWith(restorePath, { params: { path: { scene_id: S12.id, version_id: "old-s12" } }, body: { expected_version: S12.body_version } });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(api.POST.mock.results[0]?.value).toBe(answer);
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("clears a refused restore's notice when the retry lands", async () => {
    answerVersionHistory();
    let refusedOnce = false;
    const restored = { ...S12, body: "Restored after retry.", body_version: "restored-s12" };
    const basePost = api.POST.getMockImplementation();
    const expectedRestore = { params: { path: { scene_id: S12.id, version_id: "old-s12" } }, body: { expected_version: S12.body_version } };
    api.POST.mockImplementation(async (path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      if (!refusedOnce) {
        refusedOnce = true;
        return strictAt(restorePath, init, reply.post(restorePath, 404, { detail: "Scene or version not found" }), expectedRestore);
      }
      liveScenes = liveScenes.map((scene) => (scene.id === restored.id ? restored : scene));
      return strictAt(restorePath, init, reply.post(restorePath, 200, restored), expectedRestore);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await within(screen.getByTestId("version-history")).findByText(
      catalogText(de, "writing.versions.restoreFailed"),
    );

    // The retry rides today's dismissal path: the door click clears the
    // failure at once, the landing's epoch bump closes the panel, and
    // the reopened one must not resurrect the notice.
    fireEvent.click(screen.getByTestId("version-restore-door"));
    expect(screen.queryByText(catalogText(de, "writing.versions.restoreFailed"))).toBeNull();
    fireEvent.click(screen.getByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(screen.queryByTestId("version-history")).toBeNull());
    await waitFor(() => expect(proseBox().textContent).toBe("Restored after retry."));
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));

    await reopenHistory();
    expect(screen.queryByText(catalogText(de, "writing.versions.restoreFailed"))).toBeNull();
    expect(proseBox().textContent).toBe("Restored after retry.");
    await expectReturned(api.POST, 0, 404); await expectReturned(api.POST, 1, 200);
  });

  it("lands a restore even when cancelling stale scene reads fails", async () => {
    answerVersionHistory();
    const basePost = api.POST.getMockImplementation();
    const restored = { ...S12, body: "Restored under a failed cancel.", body_version: "restored-s12" };
    const answer = reply.post(restorePath, 200, restored);
    const strictRestore = strictReply(answer, {
      params: { path: { scene_id: S12.id, version_id: "old-s12" } },
      body: { expected_version: S12.body_version },
    });
    api.POST.mockImplementation(async (path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      const delivered = strictRestore(path, init);
      liveScenes = liveScenes.map((scene) => (scene.id === restored.id ? restored : scene));
      return delivered;
    });
    // The cancel is only belt to the restore's braces: the server already
    // restored, so its refusal must not turn the landing into a failure.
    const cancel = vi
      .spyOn(queryClient, "cancelQueries")
      .mockRejectedValueOnce(new Error("cancel failed"));
    try {
      await renderWorkspace();
      await findColdWorkspaceHeading(S12.title ?? "");
      fireEvent.click(await openVersionHistory());
      fireEvent.click(screen.getByTestId("version-restore-confirm-button"));

      await waitFor(() =>
        expect(proseBox().textContent).toBe("Restored under a failed cancel."),
      );
      await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
      // The landing remounts the scene key, closing the panel: no
      // restore-failed notice may stand anywhere on the page.
      expect(
        screen.queryByText(catalogText(de, "writing.versions.restoreFailed")),
      ).toBeNull();
      expect(cancel).toHaveBeenCalled();
      expect(api.POST.mock.results[0]?.type).toBe("return");
      const delivered = await (api.POST.mock.results[0]?.value as Promise<typeof answer>);
      expect(delivered).toBe(answer);
      expect(delivered.response.status).toBe(200);
    } finally {
      cancel.mockRestore();
    }
  });

  it("does not enter Zen when a restore starts for the target scene during the transition", async () => {
    answerVersionHistory();
    const finishSave = Promise.withResolvers<void>();
    const basePut = async (_sceneId: string, _body: unknown, init?: unknown) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S12, id: S12.id, body: ` Ungesichert.${S12.body}` }), { params: { path: { scene_id: S12.id } }, body: { body: ` Ungesichert.${S12.body}`, expected_version: "v-s12" } });
    putSceneAnswer = async (sceneId, body, init) => {
      await finishSave.promise;
      return basePut(sceneId, body, init);
    };
    const restores = new Map<string, (scene: Scene) => void>();
    const basePost = api.POST.getMockImplementation();
    api.POST.mockImplementation(async (path, init) => {
      if (path !== restorePath) return basePost!(path, init);
      strictAt(restorePath, init, reply.post(restorePath, 200, S12), { params: { path: { scene_id: "s12", version_id: "old-s12" } }, body: { expected_version: "v-s12" } });
      const sceneId = "s12";
      const restored = await new Promise<Scene>((resolve) => restores.set(sceneId, resolve));
      liveScenes = liveScenes.map((scene) => (scene.id === restored.id ? restored : scene));
      return reply.post(restorePath, 200, restored);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading(S12.title ?? "");
    await typeIntoProse(DRAFT_WORDS);
    // The transition waits on the held save.
    await pressZenKey("F9");
    // A restore for the same scene starts while the transition stands: the
    // lock is taken synchronously, its own flush waits behind the same save.
    fireEvent.click(await openVersionHistory());
    fireEvent.click(screen.getByTestId("version-restore-now"));
    expect(api.POST.mock.calls.filter(([path]) => path === restorePath)).toHaveLength(0);
    finishSave.resolve();
    // The transition completes — the Fokus door returns to its idle name —
    // and the post-await re-check refuses Zen for the now-restoring scene.
    await waitFor(() =>
      expect(
        screen
          .getByRole("button", { name: catalogText(de, "writing.workspace.ribbon.focus") })
          .hasAttribute("disabled"),
      ).toBe(true),
    );
    expect(screen.queryByTestId("zen-mode")).toBeNull();
    await waitFor(() =>
      expect(api.POST.mock.calls.filter(([path]) => path === restorePath)).toHaveLength(1),
    );
    await act(async () =>
      restores.get(S12.id)!({ ...S12, body: "Restored Alpha.", body_version: "restored-s12" }),
    );
    await waitFor(() => expect(proseBox().getAttribute("contenteditable")).toBe("true"));
    await expectReturned(api.PUT, 0, 200);
    await expectReturned(api.POST, 0, 200);
  });

  it("test_restore_landing_keeps_other_scene_pending_draft", async () => {
    // The versions read is the one path this test overrides (the
    // default mock would throw on it); the restore POST is held
    // unresolved so the landing can be timed after the switch.
    const baseGet = api.GET.getMockImplementation();
    api.GET.mockImplementation(async (path, init) => {
      if (path === "/api/writing/scenes/{scene_id}/versions") {
        return reply.get("/api/writing/scenes/{scene_id}/versions", 200, [
          {
            id: "v-s12",
            scene_id: "s12",
            novel_id: NOVEL_ID,
            kind: "manual",
            label: null,
            restored_from_version_id: null,
            char_count: 42,
            content_hash: "hash-s12",
            created_at: "2026-12-14T10:00:00Z",
            is_live: false,
          },
        ]);
      }
      return baseGet!(path, init);
    });
    let resolveRestore!: (value: unknown) => void;
    const basePost = api.POST.getMockImplementation();
    api.POST.mockImplementation(async (path, init) => {
      if (path === "/api/writing/scenes/{scene_id}/versions/{version_id}/restore") {
        strictAt(path, init, reply.post("/api/writing/scenes/{scene_id}/versions/{version_id}/restore", 200, S12), { params: { path: { scene_id: S12.id, version_id: "v-s12" } }, body: { expected_version: S12.body_version } });
        return new Promise((resolve) => {
          resolveRestore = resolve;
        });
      }
      return basePost!(path, init);
    });
    putSceneAnswer = async (_sceneId, _body, init) => strictAt("/api/writing/scenes/{scene_id}", init, reply.put("/api/writing/scenes/{scene_id}", 200, { ...S11, id: S11.id, body: ` Ungesichert.${S11.body}` }), { params: { path: { scene_id: S11.id } }, body: { body: ` Ungesichert.${S11.body}`, expected_version: "v-s11" } });

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");

    // Start the restore on the active scene and hold its answer.
    fireEvent.click(await screen.findByTestId("version-history-door"));
    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));

    // Switch to the neighbour and type there: its draft sits pending
    // behind the debounce while the restore is still in flight.
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · An Bord der Vanguard/ }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "An Bord der Vanguard" }),
    ).toBeTruthy();
    // The editor mount runs on real timers: wait for its prose textbox
    // before the fake timers take over.
    const prose = await screen.findByRole("textbox", {
      name: catalogText(de, "writing.workspace.editor.proseLabel"),
    });
    vi.useFakeTimers();
    try {
      vi.stubGlobal("jest", { advanceTimersByTime: vi.advanceTimersByTime.bind(vi) });
      const user = userEvent.setup({
        pointerEventsCheck: 0,
        advanceTimers: vi.advanceTimersByTime.bind(vi),
      });
      prose.focus();
      await user.keyboard(DRAFT_WORDS);
      expect(
        await screen.findByText(catalogText(de, "writing.workspace.ribbon.unsaved")),
      ).toBeTruthy();

      // The restore for the OTHER scene lands now. Its landing must
      // not discard this scene's pending draft.
      await act(async () => {
        resolveRestore(
          await reply.post("/api/writing/scenes/{scene_id}/versions/{version_id}/restore", 200, {
            ...S12,
            body_version: "v-restored",
          }),
        );
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(AUTOSAVE_DELAY_MS + 1);
      });

      const puts = api.PUT.mock.calls.filter(
        (call) =>
          call[0] === "/api/writing/scenes/{scene_id}" &&
          call[1]?.params?.path?.scene_id === "s11",
      );
      expect(puts.length, "the s11 draft PUT").toBeGreaterThan(0);
      expect(JSON.stringify(puts.at(-1)?.[1]?.body ?? "")).toContain(DRAFT_NEEDLE);
      await expectReturned(api.PUT, 0, 200);
      await expectReturned(api.POST, 0, 200);
    } finally {
      vi.useRealTimers();
    }
  });
  it("test_restore_landing_discards_same_scene_pending_draft", async () => {
    // The true branch of the same predicate: a draft queued on the
    // scene being restored (here inserted past the editor lock, the
    // sub-render window the F2 lock cannot fully close) is dropped
    // at landing and never PUTs over the restored text.
    const baseGet = api.GET.getMockImplementation();
    api.GET.mockImplementation(async (path, init) => {
      if (path === "/api/writing/scenes/{scene_id}/versions") {
        return reply.get("/api/writing/scenes/{scene_id}/versions", 200, [
          {
            id: "v-s12",
            scene_id: "s12",
            novel_id: NOVEL_ID,
            kind: "manual",
            label: null,
            restored_from_version_id: null,
            char_count: 42,
            content_hash: "hash-s12",
            created_at: "2026-12-14T10:00:00Z",
            is_live: false,
          },
        ]);
      }
      return baseGet!(path, init);
    });
    let resolveRestore: ((value: unknown) => void) | undefined;
    const basePost = api.POST.getMockImplementation();
    api.POST.mockImplementation(async (path, init) => {
      if (path === "/api/writing/scenes/{scene_id}/versions/{version_id}/restore") {
        strictAt(path, init, reply.post("/api/writing/scenes/{scene_id}/versions/{version_id}/restore", 200, S12), { params: { path: { scene_id: S12.id, version_id: "v-s12" } }, body: { expected_version: S12.body_version } });
        return new Promise((resolve) => {
          resolveRestore = resolve;
        });
      }
      return basePost!(path, init);
    });

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    fireEvent.click(await screen.findByTestId("version-history-door"));
    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));
    // Hold until the restore POST is actually in flight (the flush
    // gate landed first), then queue the draft past the lock.
    await waitFor(() => expect(resolveRestore).toBeDefined());

    vi.useFakeTimers();
    try {
      vi.stubGlobal("jest", { advanceTimersByTime: vi.advanceTimersByTime.bind(vi) });
      const instance = editorProps.instance as {
        commands: { insertContent: (content: string) => void };
      } | null;
      expect(instance, "the live editor instance").toBeTruthy();
      instance!.commands.insertContent(DRAFT_WORDS);
      const putsAtLanding = api.PUT.mock.calls.length;

      await act(async () => {
        resolveRestore!(
          await reply.post("/api/writing/scenes/{scene_id}/versions/{version_id}/restore", 200, {
            ...S12,
            body_version: "v-restored",
          }),
        );
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(AUTOSAVE_DELAY_MS + 1);
      });

      const needlePutsAfterLanding = api.PUT.mock.calls
        .slice(putsAtLanding)
        .filter((call) => JSON.stringify(call[1]?.body ?? "").includes(DRAFT_NEEDLE));
      expect(needlePutsAfterLanding, "no PUT carries the pre-restore draft").toEqual([]);
      expect(
        screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") })
          .textContent,
      ).not.toContain(DRAFT_NEEDLE);
      await expectReturned(api.POST, 0, 200);
    } finally {
      vi.useRealTimers();
    }
  });


});

it("offers immediate export and the fixed recovery address when this browser lacks storage", async () => {
  await renderWorkspace();
  const link = await screen.findByRole("link", { name: /Entwürfe retten/ }, { timeout: COLD_READY_TIMEOUT_MS });
  expect(link.getAttribute("href")).toBe("/recovery/");
  // The degraded face names both truths: the refused local store and the
  // unprepared reader — with the doors beside them.
  const strip = link.closest("[role='status']") as HTMLElement;
  // Both status lines arrive together on the degraded face; under full-suite
  // load the second can land after the link, so wait for both before reading.
  await waitFor(() => {
    expect(strip.textContent).toContain("Lokal speichern nicht möglich — jetzt exportieren.");
    expect(strip.textContent).toContain("Offline-Rettung nicht bereit. HTTPS oder localhost und lokalen Speicher prüfen.");
  });
  expect(within(strip).getByRole("button", { name: "Szenentext exportieren" })).toBeTruthy();
});

it("names the exported file in the reader's own language", async () => {
  // The export door composes the file name from the active language's
  // catalog at click time (writing.workspace.recovery.exportFilename) —
  // proven here for two languages on the real strip.
  const downloads: string[] = [];
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
    function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    },
  );
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  URL.createObjectURL = vi.fn(() => "blob:test") as typeof URL.createObjectURL;
  URL.revokeObjectURL = vi.fn(() => undefined) as typeof URL.revokeObjectURL;
  try {
    await renderWorkspace();
    const link = await screen.findByRole("link", { name: /Entwürfe retten/ }, { timeout: COLD_READY_TIMEOUT_MS });
    const strip = link.closest("[role='status']") as HTMLElement;
    const door = within(strip).getByRole("button", { name: "Szenentext exportieren" });
    fireEvent.click(door);
    expect(downloads).toEqual(["szene-s12.txt"]);
    await act(async () => { applyLocale("en"); });
    fireEvent.click(door);
    expect(downloads).toEqual(["szene-s12.txt", "scene-s12.txt"]);
  } finally {
    await act(async () => { applyLocale("de"); });
    click.mockRestore();
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
});

describe("the pending cleanup notice", () => {
  /** A failed cleanup that only succeeds when the test lets it: the retry
   *  door makes the shared failed-cleanup set empty again before leaving. */
  function queuedFailure() {
    let failing = true;
    queueCleanup(async () => !failing);
    return {
      resolve: () => {
        failing = false;
      },
    };
  }

  it("stands on its own with no active scene: the warning names the copies and the retry clears it", async () => {
    const cleanupText = catalogText(de, "writing.workspace.recovery.cleanup");
    const retryText = catalogText(de, "writing.workspace.recovery.retry");
    const failure = queuedFailure();
    chaptersAnswer = async () =>
      reply.get("/api/writing/novels/{novel_id}/chapters", 200, [{ ...CH1, scene_count: 0, word_count: 0 }]);
    scenesAnswer = async () => reply.get("/api/writing/chapters/{chapter_id}/scenes", 200, []);
    await renderWorkspace();
    expect(
      await findColdWorkspaceHeading(catalogText(de, "writing.workspace.emptyChapter.title")),
    ).toBeTruthy();
    // No active scene and no degraded strip in the way: the cleanup notice
    // is its own status region with its retry door.
    const warning = await screen.findByText(cleanupText);
    const notice = warning.closest("[role='status']") as HTMLElement;
    expect(notice).not.toBeNull();
    const retry = within(notice).getByRole("button", { name: retryText });
    failure.resolve();
    await act(async () => {
      retry.focus();
      fireEvent.click(retry);
    });
    await waitFor(() => expect(screen.queryByText(cleanupText)).toBeNull());
  });

  it("stays reachable inside the zen room and retries from there", async () => {
    const cleanupText = catalogText(de, "writing.workspace.recovery.cleanup");
    const retryText = catalogText(de, "writing.workspace.recovery.retry");
    const failure = queuedFailure();
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    try {
      await pressZenKey("F9");
      const zen = await screen.findByTestId("zen-mode");
      await waitFor(() => expect(within(zen).getByText(cleanupText)).toBeTruthy());
      // One notice only, and it lives inside the room's own surface (the
      // desk's notice unmounts while the room covers the page); the desk's
      // degraded strip is not mounted in zen.
      expect(screen.queryAllByText(cleanupText)).toHaveLength(1);
      expect(within(zen).getByText(cleanupText)).toBeTruthy();
      failure.resolve();
      await act(async () => {
        fireEvent.click(within(zen).getByRole("button", { name: retryText }));
      });
      await waitFor(() => expect(screen.queryAllByText(cleanupText)).toHaveLength(0));
    } finally {
      failure.resolve();
      if (screen.queryAllByText(cleanupText).length > 0) {
        const retry = screen.queryAllByRole("button", { name: retryText })[0];
        if (retry) fireEvent.click(retry);
        await waitFor(() => expect(screen.queryAllByText(cleanupText)).toHaveLength(0));
      }
    }
  });
});

describe("replaced scenes", () => {
  it("renders the entry only when the novel has rescue rows", async () => {
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    expect(screen.queryByTestId("displaced-scenes-door")).toBeNull();
    expect(screen.queryByTestId("displaced-scenes-error")).toBeNull();
  });

  it("shows a retryable error when the rescue list fails", async () => {
    let attempts = 0;
    displacedAnswer = async () => {
      attempts += 1;
      if (attempts === 1) {
        return reply.get("/api/writing/novels/{novel_id}/displaced-scenes", 404, {
          detail: "displaced scenes unavailable",
        });
      }
      return reply.get("/api/writing/novels/{novel_id}/displaced-scenes", 200, [
        DISPLACED_ENTRY,
      ]);
    };
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const error = await screen.findByTestId("displaced-scenes-error");
    expect(error.getAttribute("role")).toBe("alert");
    expect(error.textContent).toContain(catalogText(de, "writing.displaced.listFailed"));
    expect(screen.queryByTestId("displaced-scenes-door")).toBeNull();

    fireEvent.click(
      within(error).getByRole("button", { name: catalogText(de, "writing.displaced.retry") }),
    );
    expect(await screen.findByTestId("displaced-scenes-door")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("displaced-scenes-error")).toBeNull());
    expect(attempts).toBe(2);
  });

  it("opens the dialog and selects the restored scene in the chosen chapter", async () => {
    displacedAnswer = async () =>
      reply.get("/api/writing/novels/{novel_id}/displaced-scenes", 200, [DISPLACED_ENTRY]);
    displacedDetailAnswer = async () =>
      reply.get(
        "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}",
        200,
        DISPLACED_DETAIL,
      );
    const restorePath = "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}/restore";
    const basePost = api.POST.getMockImplementation();
    const restored = reply.post(restorePath, 201, RESTORED_SCENE);
    const strictRestore = strictReply(restored, { params: { path: { novel_id: NOVEL_ID, version_id: DISPLACED_ENTRY.id } }, body: { chapter_id: "c2" } });
    api.POST.mockImplementation(async (path, init) => {
      if (path === restorePath) {
        scenesAnswer = async (chapterId) =>
          reply.get(
            "/api/writing/chapters/{chapter_id}/scenes",
            200,
            chapterId === "c1" ? [S11, S12] : chapterId === "c2" ? [S21, RESTORED_SCENE] : [],
          );
        return strictRestore(path, init);
      }
      return basePost!(path, init);
    });
    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    const door = await screen.findByTestId("displaced-scenes-door");
    expect(door.textContent).toContain(catalogText(de, "writing.displaced.entry"));
    fireEvent.click(door);
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByRole("heading", { name: catalogText(de, "writing.displaced.title") }),
    ).toBeTruthy();
    const entry = await within(dialog).findByTestId("displaced-entry");
    fireEvent.click(entry);
    expect(await within(dialog).findAllByTestId("displaced-preview-paragraph")).toHaveLength(2);
    fireEvent.change(
      within(dialog).getByLabelText(catalogText(de, "writing.displaced.targetChapter")),
      { target: { value: "c2" } },
    );
    fireEvent.click(within(dialog).getByTestId("displaced-restore-button"));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Gerettete Szene" }),
    ).toBeTruthy();
    expect(screen.queryByTestId("displaced-scenes-dialog")).toBeNull();
    expect(await screen.findByText("Geretteter Absatz.")).toBeTruthy();
    const row = screen.getByRole("button", { name: /Szene 2 · Gerettete Szene/ });
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(api.POST.mock.calls[0]![1].body).toEqual({ chapter_id: "c2" }); await expectReturned(api.POST, 0, 201, restored);
  });

  it("pins the default-selected draft when a restore cannot save it", async () => {
    displacedAnswer = async () =>
      reply.get("/api/writing/novels/{novel_id}/displaced-scenes", 200, [DISPLACED_ENTRY]);
    displacedDetailAnswer = async () =>
      reply.get(
        "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}",
        200,
        DISPLACED_DETAIL,
      );
    const restorePath = "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}/restore";
    const basePost = api.POST.getMockImplementation();
    const restored = reply.post(restorePath, 201, RESTORED_LATEST);
    const strictRestore = strictReply(restored, { params: { path: { novel_id: NOVEL_ID, version_id: DISPLACED_ENTRY.id } }, body: { chapter_id: "c2" } });
    api.POST.mockImplementation(async (path, init) => {
      if (path === restorePath) {
        scenesAnswer = async (chapterId) =>
          reply.get(
            "/api/writing/chapters/{chapter_id}/scenes",
            200,
            chapterId === "c1"
              ? [S11, S12]
              : chapterId === "c2"
                ? [S21, RESTORED_LATEST]
                : [],
          );
        return strictRestore(path, init);
      }
      return basePost!(path, init);
    });
    const answer = reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
    api.PUT.mockImplementation(strictReply(answer, { params: { path: { scene_id: S12.id } }, body: { body: ` Ungesichert.${S12.body}`, expected_version: S12.body_version } }));

    await renderWorkspace();
    await findColdWorkspaceHeading("Das Signal im Permafrost");
    await typeIntoProse(DRAFT_WORDS);
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.ribbon.unsaved")),
    ).toBeTruthy();

    fireEvent.click(await screen.findByTestId("displaced-scenes-door"));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(await within(dialog).findByTestId("displaced-entry"));
    fireEvent.change(
      within(dialog).getByLabelText(catalogText(de, "writing.displaced.targetChapter")),
      { target: { value: "c2" } },
    );
    fireEvent.click(within(dialog).getByTestId("displaced-restore-button"));

    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    // The cache refresh brought the newest restored scene into the tree,
    // but the selection stayed pinned to the draft's scene.
    expect(
      await screen.findByRole("button", { name: /Szene 2 · Gerettete Szene/ }),
    ).toBeTruthy();
    expect(
      screen.getByRole("heading", { level: 1, name: "Das Signal im Permafrost" }),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.foot.failed"))).toBeTruthy();
    const prose = screen.getByRole("textbox", {
      name: catalogText(de, "writing.workspace.editor.proseLabel"),
    });
    expect(prose.textContent).toContain(DRAFT_NEEDLE);

    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(
      screen.getByRole("heading", { level: 1, name: "Das Signal im Permafrost" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.editor.proseLabel") })
        .textContent,
    ).toContain(DRAFT_NEEDLE);
    expect(screen.getByText(catalogText(de, "writing.workspace.foot.failed"))).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toEqual({ chapter_id: "c2" }); await expectReturned(api.POST, 0, 201, restored); await expectReturned(api.PUT, 0, 500, answer);
  });
});
