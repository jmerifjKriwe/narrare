// @vitest-environment jsdom
/**
 * The explorer column (W4 Tasks 11/13): the scene-centric draft's 280px
 * left column — the identity card (real cover chip, title, genre), the
 * REAL daily ring (the activity aggregate's goal fields, the shelf
 * banner's own source), the tension card (real stage label from the
 * storyboard, placeholder curve #879, real scene codes), the scene tree
 * (position order, tabular word counts, the last-edited active marker,
 * neutral status dots #873) and the shelf mini-card. The empty-book
 * invitation answers per Kachel 3.
 *
 * Task 13 went live: the create doors (chapter, scene, the invitation),
 * the row menus (the shelf quick menu's discipline — edit/rename, delete),
 * the draft's drag grips at BOTH levels (scene rows as drawn; the chapter
 * header carries the same grip one level up) with the keyboard's one-step
 * move on the focused grip, and the honest notice under the tree (create
 * refusal, reorder refusal, the 409 conflict). The tree itself still
 * writes nothing — every action asks the page through a callback.
 */
import { cleanup, createEvent, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import type { UseQueryResult } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Activity, Chapter, Novel, Scene, Storyboard } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { catalogText, de, en, fr } from "@shell/lib/test/catalogs";

import { ExplorerColumn } from "./ExplorerColumn";
import { orderedSceneEntries } from "./workspace";

/** The props' callbacks are vi.fn()s — the harness types them as the
 *  component's function props; the mock surface reads through the cast. */
function mock(fn: unknown): ReturnType<typeof vi.fn> {
  return fn as ReturnType<typeof vi.fn>;
}

/** The element a grip's `aria-describedby` names — the linked move hint. */
function describedHint(grip: Element): HTMLElement | null {
  const id = grip.getAttribute("aria-describedby");
  return id === null ? null : document.getElementById(id);
}

function novelRow(overrides: Partial<Novel> = {}): Novel {
  return {
    id: "11111111-1111-1111-1111-111111111111",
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
    ...overrides,
  };
}

const CH1: Chapter = {
  id: "c1",
  novel_id: "11111111-1111-1111-1111-111111111111",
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
  novel_id: "11111111-1111-1111-1111-111111111111",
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
  body: "Prosa eins",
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
  body: "Prosa zwei",
  setting: null,
  story_time: null,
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
  body: "Prosa drei",
  setting: null,
  story_time: null,
  position: 1,
  word_count: 1090,
  body_version: "v-s21",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-12T07:00:00Z",
};

const CHAPTERS = [CH1, CH2];
const SCENES = new Map<string, Scene[]>([
  ["c1", [S11, S12]],
  ["c2", [S21]],
]);
const ENTRIES = orderedSceneEntries(CHAPTERS, SCENES);

function activityRow(overrides: Partial<Activity> = {}): Activity {
  return {
    points: [],
    streak_days: 0,
    weekly_average: 0,
    today_words: 412,
    daily_goal_words: 500,
    goal_met: false,
    goal_remaining: 88,
    novels: [],
    ...overrides,
  };
}

const STORYBOARD: Storyboard = {
  novel_id: "11111111-1111-1111-1111-111111111111",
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

function queryOf<T>(data: T | undefined, state: "success" | "pending" | "error" = "success"): UseQueryResult<T> {
  return {
    data,
    isPending: state === "pending",
    isError: state === "error",
    isSuccess: state === "success",
  } as UseQueryResult<T>;
}

function sceneResults(): UseQueryResult<Scene[]>[] {
  return [queryOf([S11, S12]), queryOf([S21])];
}

/** The column under a bare router root — the mini-card's Link needs the
 *  router context; the chrome's own contract lives in its own tests. */
const harnessRoot = createRootRoute({ component: () => <Outlet /> });

type ExplorerProps = Parameters<typeof ExplorerColumn>[0];

function explorerProps(overrides: Partial<ExplorerProps> = {}): ExplorerProps {
  return {
    novel: novelRow(),
    chapters: CHAPTERS,
    sceneResults: sceneResults(),
    entries: ENTRIES,
    activeSceneId: "s12",
    activeChapterId: "c1",
    collapsed: new Set<string>(),
    onToggleChapter: vi.fn(),
    onSelectChapter: vi.fn(),
    onSelectScene: vi.fn(),
    onCreateChapter: vi.fn(),
    onCreateScene: vi.fn(),
    onEditChapter: vi.fn(),
    onEditScene: vi.fn(),
    onDeleteChapter: vi.fn(),
    onDeleteScene: vi.fn(),
    onSplitScene: vi.fn(),
    onReorderChapters: vi.fn(() => true),
    onReorderScenes: vi.fn(() => true),
    reorderBusy: false,
    createBusy: false,
    notice: null,
    onNoticeRetry: vi.fn(),
    onNoticeDismiss: vi.fn(),
    onOpenSettings: vi.fn(),
    onEditGoal: vi.fn(),
    activity: queryOf(activityRow()),
    storyboard: queryOf(STORYBOARD),
    ...overrides,
  };
}

async function renderExplorer(overrides: Partial<ExplorerProps> = {}) {
  const props = explorerProps(overrides);
  const harnessRoute = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/explorer-test",
    component: () => <ExplorerColumn {...props} />,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([harnessRoute]),
    history: createMemoryHistory({ initialEntries: ["/explorer-test"] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return props;
}

const ExplorerPropsContext = createContext<ExplorerProps | null>(null);

function ExplorerRouteProbe() {
  const props = useContext(ExplorerPropsContext);
  if (props === null) throw new Error("explorer probe rendered without props");
  return <ExplorerColumn {...props} />;
}

/** The interactive harness: rerenders the same mounted column with new props
 *  so the layout effects' state machine is exercised in place. */
async function renderInteractiveExplorer(overrides: Partial<ExplorerProps> = {}) {
  let props = explorerProps(overrides);
  const harnessRoute = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/explorer-test",
    component: ExplorerRouteProbe,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([harnessRoute]),
    history: createMemoryHistory({ initialEntries: ["/explorer-test"] }),
  });
  await router.load();
  const element = (value: ExplorerProps) => (
    <QueryClientProvider client={queryClient}>
      <ExplorerPropsContext.Provider value={value}>
        <RouterProvider router={router} />
      </ExplorerPropsContext.Provider>
    </QueryClientProvider>
  );
  const view = render(element(props));
  return {
    rerender(next: Partial<ExplorerProps> = {}) {
      props = { ...props, ...next };
      view.rerender(element(props));
    },
  };
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
});

describe("the identity card", () => {
  it("carries the real cover chip, the title, the author and the genre", async () => {
    await renderExplorer();
    const card = screen.getByTestId("explorer-identity");
    expect(within(card).getByText("Dead Signal")).toBeTruthy();
    expect(within(card).getByText("H. Calder")).toBeTruthy();
    expect(within(card).getByText("Hard Sci-Fi / Mystery")).toBeTruthy();
    expect(within(card).getByText("DS")).toBeTruthy();
  });

  it("a missing author or genre keeps the card honest — no invented line", async () => {
    await renderExplorer({ novel: novelRow({ author: null, genre: null }) });
    const card = screen.getByTestId("explorer-identity");
    expect(within(card).queryByText("H. Calder")).toBeNull();
    expect(within(card).queryByText("Hard Sci-Fi / Mystery")).toBeNull();
  });

  it("the settings door asks the page to open the book settings (Task 19)", async () => {
    const props = await renderExplorer();
    const card = screen.getByTestId("explorer-identity");
    const door = within(card).getByRole("button", { name: catalogText(de, "writing.workspace.identity.settings") });
    fireEvent.click(door);
    expect(mock(props.onOpenSettings)).toHaveBeenCalledTimes(1);
  });
});

describe("the daily ring — the aggregate's own goal fields", () => {
  it("renders the real progress: today over goal, the remainder, the floored percent", async () => {
    await renderExplorer();
    const card = screen.getByTestId("explorer-ring");
    expect(within(card).getByText("412")).toBeTruthy();
    expect(within(card).getByText("/ 500 W.")).toBeTruthy();
    expect(within(card).getByText("82 %")).toBeTruthy();
    expect(within(card).getByText("Noch 88 Wörter bis zum Etappenziel")).toBeTruthy();
    const ring = card.querySelector("svg path[data-ring-progress]");
    expect(ring?.getAttribute("stroke-dasharray")).toBe("82, 100");
  });

  it("no goal keeps the honest neutral — today alone, no percent, the setter ready", async () => {
    await renderExplorer({ activity: queryOf(activityRow({ daily_goal_words: null, goal_remaining: 0 })) });
    const card = screen.getByTestId("explorer-ring");
    expect(within(card).getByText("412")).toBeTruthy();
    expect(within(card).getByText("W.", { exact: false })).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "writing.workspace.ring.noGoal"))).toBeTruthy();
    expect(within(card).queryByText(/%/)).toBeNull();
    const edit = within(card).getByRole("button", { name: catalogText(de, "writing.workspace.ring.edit") });
    expect(edit.hasAttribute("disabled")).toBe(false);
  });

  it("the ring's setter affordance is live — it asks the page (D20, Task 19)", async () => {
    const props = await renderExplorer();
    const card = screen.getByTestId("explorer-ring");
    const edit = within(card).getByRole("button", { name: catalogText(de, "writing.workspace.ring.edit") });
    expect(edit.hasAttribute("disabled")).toBe(false);
    fireEvent.click(edit);
    expect(mock(props.onEditGoal)).toHaveBeenCalledTimes(1);
  });

  it("a reached day speaks the done copy at 100 percent", async () => {
    await renderExplorer({
      activity: queryOf(activityRow({ today_words: 500, goal_met: true, goal_remaining: 0 })),
    });
    const card = screen.getByTestId("explorer-ring");
    expect(within(card).getByText("100 %")).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "writing.workspace.ring.met"))).toBeTruthy();
  });

  it("a negative day is unfloored — the aggregate's own math, never a zero", async () => {
    await renderExplorer({
      activity: queryOf(activityRow({ today_words: -40, goal_remaining: 540 })),
    });
    const card = screen.getByTestId("explorer-ring");
    expect(within(card).getByText("-40")).toBeTruthy();
    expect(within(card).getByText("/ 500 W.")).toBeTruthy();
    expect(within(card).getByText("0 %")).toBeTruthy();
  });

  it("pending placeholders and the error neutral — never an invented zero", async () => {
    await renderExplorer({ activity: queryOf<Activity>(undefined, "pending") });
    expect(screen.getByTestId("explorer-ring").querySelector("[aria-hidden='true']")).not.toBeNull();
    expect(screen.queryByText("0 W.")).toBeNull();
    cleanup();
    await renderExplorer({ activity: queryOf<Activity>(undefined, "error") });
    expect(screen.getByTestId("explorer-ring").textContent).toContain("—");
  });
});

describe("the tension card", () => {
  it("the stage label is the storyboard's own — the curve a marked placeholder (#879)", async () => {
    await renderExplorer();
    const card = screen.getByTestId("explorer-tension");
    expect(within(card).getByText("Exposition")).toBeTruthy();
    const curve = card.querySelector("svg");
    expect(curve?.getAttribute("aria-hidden")).toBe("true");
    // The real codes: first, active (marked), last.
    expect(within(card).getByText("K1-S1")).toBeTruthy();
    expect(within(card).getByText(/K1-S2/)).toBeTruthy();
    expect(within(card).getByText(catalogText(de, "writing.workspace.tension.activeMark"))).toBeTruthy();
    expect(within(card).getByText("K2-S1")).toBeTruthy();
  });

  it("no storyboard answer keeps the label neutral — the page stands", async () => {
    await renderExplorer({ storyboard: queryOf<Storyboard>(undefined, "error") });
    const card = screen.getByTestId("explorer-tension");
    expect(within(card).queryByText("Exposition")).toBeNull();
  });

  it("no scenes, no codes — the card keeps its geometry", async () => {
    await renderExplorer({ entries: [], activeSceneId: null, chapters: [], sceneResults: [] });
    const card = screen.getByTestId("explorer-tension");
    expect(within(card).queryByText(/K\d/)).toBeNull();
  });
});

describe("the scene tree", () => {
  it("chapters and scenes stand in position order with their tabular word counts", async () => {
    await renderExplorer();
    const tree = screen.getByTestId("explorer-tree");
    expect(within(tree).getByText("Kapitel 1 — Ghost in the Machine")).toBeTruthy();
    expect(within(tree).getByText("Kapitel 2 — Nevada Echoes")).toBeTruthy();
    expect(within(tree).getByText("Szene 1 · An Bord der Vanguard")).toBeTruthy();
    expect(within(tree).getByText("Szene 2 · Das Signal im Permafrost")).toBeTruthy();
    expect(within(tree).getByText("Szene 1 · Sub-Basement")).toBeTruthy();
    expect(within(tree).getByText("765 W.")).toBeTruthy();
    expect(within(tree).getByText("342 W.")).toBeTruthy();
    expect(within(tree).getByText("Gesamt: 1.855 W.")).toBeTruthy();
  });

  it("the active scene carries the marker — the last-edited one by default", async () => {
    await renderExplorer();
    const active = screen.getByRole("button", { name: /Szene 2 · Das Signal im Permafrost/ });
    expect(active.getAttribute("aria-current")).toBe("true");
    const inactive = screen.getByRole("button", { name: /Szene 1 · An Bord der Vanguard/ });
    expect(inactive.getAttribute("aria-current")).toBeNull();
  });

  it("selecting a scene or a chapter asks the page — the tree itself writes nothing", async () => {
    const props = await renderExplorer();
    fireEvent.click(screen.getByRole("button", { name: /Szene 1 · Sub-Basement/ }));
    expect(props.onSelectScene).toHaveBeenCalledWith("s21");
    fireEvent.click(screen.getByRole("button", { name: /Kapitel 2 — Nevada Echoes/ }));
    expect(props.onSelectChapter).toHaveBeenCalledWith("c2");
  });

  it("the chevron collapses and expands — the scenes hide, the header stays", async () => {
    const props = await renderExplorer();
    const chevron = screen.getByRole("button", { name: "Kapitel 1 einklappen" });
    // D3: the tree's dense doors keep a 24px hit area, glyph aside.
    expect(chevron.className).toContain("h-6");
    expect(chevron.className).toContain("w-6");
    for (const grip of screen.getAllByRole("button", { name: /verschieben$/ })) {
      expect(grip.className).toContain("h-6");
      expect(grip.className).toContain("w-6");
      expect(grip.getAttribute("title")).toBeNull();
      expect(describedHint(grip)?.textContent).toBe(
        catalogText(de, "writing.workspace.tree.moveHint"),
      );
    }
    fireEvent.click(chevron);
    expect(props.onToggleChapter).toHaveBeenCalledWith("c1");
    cleanup();
    await renderExplorer({ collapsed: new Set(["c1"]) });
    expect(screen.queryByText("Szene 1 · An Bord der Vanguard")).toBeNull();
    expect(screen.getByText("Kapitel 1 — Ghost in the Machine")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Kapitel 1 ausklappen" })).toBeTruthy();
  });

  it("untitled chapters and scenes read the localized placeholder", async () => {
    const chapters = [{ ...CH1, title: "" }];
    const scenes = [{ ...S11, title: "  " }];
    await renderExplorer({
      chapters,
      sceneResults: [queryOf(scenes)],
      entries: orderedSceneEntries(chapters, new Map([["c1", scenes]])),
    });
    const tree = screen.getByTestId("explorer-tree");
    expect(within(tree).getByText(/Unbenanntes Kapitel/)).toBeTruthy();
    expect(within(tree).getByText(/Unbenannte Szene/)).toBeTruthy();
  });

  it("an empty chapter says so — D16's real state, no invented scene", async () => {
    const chapters = [CH1, { ...CH2, scene_count: 0, word_count: 0 }];
    await renderExplorer({
      chapters,
      sceneResults: [queryOf([S11, S12]), queryOf([])],
      entries: orderedSceneEntries(chapters, new Map([["c1", [S11, S12]]])),
    });
    expect(screen.getByText(catalogText(de, "writing.workspace.tree.emptyChapter"))).toBeTruthy();
  });

  it("a chapter whose scenes are still loading placeholders them — no false empty", async () => {
    await renderExplorer({ sceneResults: [queryOf<Scene[]>(undefined, "pending"), queryOf([S21])] });
    expect(screen.queryByText(catalogText(de, "writing.workspace.tree.emptyChapter"))).toBeNull();
  });

  it("long titles truncate with the full title in the tooltip (Kachel 5)", async () => {
    const long = "Die unterirdischen Frequenz-Archive von Svalbard und der unvollendete Bericht";
    const chapters = [{ ...CH1, title: long }];
    await renderExplorer({
      chapters,
      sceneResults: [queryOf([S11])],
      entries: orderedSceneEntries(chapters, new Map([["c1", [S11]]])),
    });
    const header = screen.getByText(`Kapitel 1 — ${long}`);
    expect(header.className).toContain("truncate");
    expect(header.getAttribute("title")).toBe(`Kapitel 1 — ${long}`);
  });

  it("many chapters scroll — every chapter stands, the count presentation holds (Kachel 6)", async () => {
    // Twelve chapters, three scenes each — the state tile's dense scale.
    const chapters = Array.from({ length: 12 }, (_, at) => ({
      ...CH1,
      id: `c${at + 1}`,
      position: at,
      title: `Kapitel ${at + 1} Titel`,
      scene_count: 3,
      target_words: null,
      word_count: 100,
    }));
    const scenesByChapter = new Map(
      chapters.map((chapter) => [
        chapter.id,
        Array.from({ length: 3 }, (_, at) => ({
          ...S11,
          id: `${chapter.id}-s${at + 1}`,
          chapter_id: chapter.id,
          position: at + 1,
          word_count: 33,
          title: `Titel ${chapter.id}-s${at + 1}`,
        })),
      ]),
    );
    await renderExplorer({
      novel: novelRow({ chapter_count: 12, word_count: 1200 }),
      chapters,
      sceneResults: chapters.map((chapter) => queryOf(scenesByChapter.get(chapter.id) ?? [])),
      entries: orderedSceneEntries(chapters, scenesByChapter),
      activeSceneId: "c9-s2",
      activeChapterId: "c9",
    });
    // The explorer body is the scroll container — the tree grows inside it.
    const body = screen.getByTestId("explorer-body");
    expect(body.className).toContain("overflow-y-auto");
    // Every chapter and every scene stands; the total is the rows' own Σ.
    expect(screen.getAllByText(/^Kapitel \d+ — Kapitel \d+ Titel$/)).toHaveLength(12);
    expect(screen.getAllByText(/^Szene \d · /)).toHaveLength(36);
    expect(screen.getByText("Gesamt: 1.200 W.")).toBeTruthy();
    // The active marker survives the density — chapter 9's second scene.
    expect(
      screen.getByRole("button", { name: /Szene 2 · Titel c9-s2/ }).getAttribute("aria-current"),
    ).toBe("true");
  });

  it("the create doors are live — the chapter door asks the page, the scene door names the active chapter", async () => {
    const props = await renderExplorer();
    const chapterDoor = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.newChapter") });
    expect(chapterDoor.hasAttribute("disabled")).toBe(false);
    fireEvent.click(chapterDoor);
    expect(props.onCreateChapter).toHaveBeenCalledTimes(1);
    const sceneDoor = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.newScene") });
    expect(sceneDoor.hasAttribute("disabled")).toBe(false);
    fireEvent.click(sceneDoor);
    // The active chapter is c1 (the active scene's own).
    expect(props.onCreateScene).toHaveBeenCalledWith("c1");
  });

  it("a busy create holds both doors — no double chapter from a double click", async () => {
    await renderExplorer({ createBusy: true });
    for (const name of [catalogText(de, "writing.workspace.tree.newChapter"), catalogText(de, "writing.workspace.tree.newScene")]) {
      expect(screen.getByRole("button", { name }).hasAttribute("disabled")).toBe(true);
    }
  });
});

describe("the row menus — the shelf quick menu's discipline on the tree", () => {
  it("every chapter and scene carries its options trigger", async () => {
    await renderExplorer();
    expect(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") })).toHaveLength(3);
  });

  it("the chapter menu hands the row to the page's rename and delete dialogs", async () => {
    const props = await renderExplorer();
    const chapterOptions = screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    expect(chapterOptions[1]).toBeDefined();
    fireEvent.click(chapterOptions[1]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") }));
    expect(props.onEditChapter).toHaveBeenCalledTimes(1);
    expect(mock(props.onEditChapter).mock.calls[0]![0]).toMatchObject({ id: "c2" });
    expect(typeof mock(props.onEditChapter).mock.calls[0]![1]).toBe("string");
    fireEvent.click(chapterOptions[1]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    expect(props.onDeleteChapter).toHaveBeenCalledTimes(1);
    expect(mock(props.onDeleteChapter).mock.calls[0]![0]).toMatchObject({ id: "c2" });
  });

  it("the scene menu hands the entry to the page's edit and delete dialogs", async () => {
    const props = await renderExplorer();
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") })[0]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.editScene") }));
    expect(props.onEditScene).toHaveBeenCalledTimes(1);
    expect(mock(props.onEditScene).mock.calls[0]![0]).toMatchObject({ scene: { id: "s11" }, chapter: { id: "c1" } });
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") })[0]!);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    expect(props.onDeleteScene).toHaveBeenCalledTimes(1);
    expect(mock(props.onDeleteScene).mock.calls[0]![0]).toMatchObject({ scene: { id: "s11" } });
  });

  it("the scene menu carries the split row between edit and delete; a chapter menu does not", async () => {
    const props = await renderExplorer();
    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.sceneOptions") })[0]!);
    const sceneMenu = screen.getByRole("dialog");
    expect(
      within(sceneMenu)
        .getAllByRole("button")
        .map((row) => row.textContent?.trim()),
    ).toEqual([
      catalogText(de, "writing.workspace.tree.editScene"),
      catalogText(de, "writing.workspace.tree.splitScene"),
      catalogText(de, "writing.workspace.tree.delete"),
    ]);
    fireEvent.click(
      within(sceneMenu).getByRole("button", { name: catalogText(de, "writing.workspace.tree.splitScene") }),
    );
    expect(props.onSplitScene).toHaveBeenCalledTimes(1);
    expect(props.onSplitScene).toHaveBeenCalledWith(
      expect.objectContaining({ scene: expect.objectContaining({ id: "s11" }) }),
    );

    fireEvent.click(screen.getAllByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") })[0]!);
    expect(
      within(screen.getByRole("dialog")).queryByRole("button", {
        name: catalogText(de, "writing.workspace.tree.splitScene"),
      }),
    ).toBeNull();
  });
});

describe("the reorder grips — the draft's handles, real at both levels", () => {
  function dataTransfer() {
    return { setData: vi.fn(), getData: vi.fn(), effectAllowed: "", dropEffect: "" };
  }

  // jsdom has no DragEvent constructor — the fallback Event drops clientY,
  // so the midpoint's coordinate is defined on the event explicitly.
  function dragOverAt(target: HTMLElement, clientY: number) {
    const event = createEvent.dragOver(target, { dataTransfer: dataTransfer() });
    Object.defineProperty(event, "clientY", { value: clientY });
    fireEvent(target, event);
  }

  it("scene rows carry the draft's grip, chapter headers the same one level up", async () => {
    await renderExplorer();
    const sceneGrip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    expect(sceneGrip.getAttribute("draggable")).toBe("true");
    expect(sceneGrip.getAttribute("aria-label")).toBe("Szene 1 in Kapitel 1 verschieben");
    expect(sceneGrip.getAttribute("title")).toBeNull();
    const sceneHint = describedHint(sceneGrip);
    expect(sceneHint?.hidden).toBe(true);
    expect(sceneHint?.hasAttribute("hidden")).toBe(true);
    expect(sceneHint?.className).not.toContain("sr-only");
    expect(sceneHint?.textContent).toBe(catalogText(de, "writing.workspace.tree.moveHint"));
    // The one hint in the row is the linked, hidden target — no second
    // reading-order copy of the same text.
    const rowHints = Array.from(
      screen.getByTestId("tree-scene-s11").querySelectorAll("span"),
    ).filter((element) => element.textContent === sceneHint?.textContent);
    expect(rowHints).toEqual([sceneHint]);
    expect(screen.getByRole("button", { name: "Szene 2 in Kapitel 1 verschieben" })).toBeTruthy();
    const chapterGrip = screen.getByRole("button", { name: "Kapitel 1 verschieben" });
    expect(chapterGrip.getAttribute("title")).toBeNull();
    const chapterHint = describedHint(chapterGrip);
    expect(chapterHint?.hidden).toBe(true);
    expect(chapterHint?.hasAttribute("hidden")).toBe(true);
    expect(chapterHint?.className).not.toContain("sr-only");
    expect(chapterHint?.textContent).toBe(catalogText(de, "writing.workspace.tree.moveHint"));
    expect(screen.getByRole("button", { name: "Kapitel 2 verschieben" })).toBeTruthy();
    // Every grip links its own hint id — chapter and scene ids never collide.
    const hintIds = screen
      .getAllByRole("button", { name: /verschieben$/ })
      .map((grip) => grip.getAttribute("aria-describedby"));
    expect(hintIds.every((id) => id !== null && id !== "")).toBe(true);
    expect(new Set(hintIds).size).toBe(hintIds.length);
  });

  it("the linked move hint speaks the active catalog — en", async () => {
    applyLocale("en");
    await renderExplorer();
    const sceneGrip = screen.getByRole("button", { name: "Move scene 1 in chapter 1" });
    expect(sceneGrip.getAttribute("aria-label")).toBe("Move scene 1 in chapter 1");
    expect(sceneGrip.getAttribute("title")).toBeNull();
    expect(describedHint(sceneGrip)?.hidden).toBe(true);
    expect(describedHint(sceneGrip)?.textContent).toBe(
      catalogText(en, "writing.workspace.tree.moveHint"),
    );
    const chapterGrip = screen.getByRole("button", { name: "Move chapter 1" });
    expect(describedHint(chapterGrip)?.hidden).toBe(true);
    expect(describedHint(chapterGrip)?.textContent).toBe(
      catalogText(en, "writing.workspace.tree.moveHint"),
    );
  });

  it("the linked move hint speaks the active catalog — fr", async () => {
    applyLocale("fr");
    await renderExplorer();
    const sceneGrip = screen.getByRole("button", { name: "Déplacer la scène 1 du chapitre 1" });
    expect(sceneGrip.getAttribute("aria-label")).toBe("Déplacer la scène 1 du chapitre 1");
    expect(sceneGrip.getAttribute("title")).toBeNull();
    expect(describedHint(sceneGrip)?.hidden).toBe(true);
    expect(describedHint(sceneGrip)?.textContent).toBe(
      catalogText(fr, "writing.workspace.tree.moveHint"),
    );
    const chapterGrip = screen.getByRole("button", { name: "Déplacer le chapitre 1" });
    expect(describedHint(chapterGrip)?.hidden).toBe(true);
    expect(describedHint(chapterGrip)?.textContent).toBe(
      catalogText(fr, "writing.workspace.tree.moveHint"),
    );
  });

  it("a scene drag asks the whole chapter order — the permutation, nothing less", async () => {
    const props = await renderExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    const target = screen.getByTestId("tree-scene-s12");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(target, 1);
    fireEvent.drop(target, { dataTransfer: dataTransfer() });
    expect(props.onReorderScenes).toHaveBeenCalledWith("c1", ["s12", "s11"]);
    expect(props.onReorderChapters).not.toHaveBeenCalled();
  });

  it("a drop above the target's midpoint inserts before it", async () => {
    // Three scenes: drag the third onto the first's top half — it leads.
    const scenes = [S11, S12, { ...S11, id: "s13", position: 3, title: "Dritte" }];
    const props = await renderExplorer({
      sceneResults: [queryOf(scenes), queryOf([S21])],
      entries: orderedSceneEntries(CHAPTERS, new Map([["c1", scenes], ["c2", [S21]]])),
    });
    const grip = screen.getByRole("button", { name: "Szene 3 in Kapitel 1 verschieben" });
    const target = screen.getByTestId("tree-scene-s11");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(target, -1);
    fireEvent.drop(target, { dataTransfer: dataTransfer() });
    expect(props.onReorderScenes).toHaveBeenCalledWith("c1", ["s13", "s11", "s12"]);
  });

  it("a chapter drag asks the whole rail order", async () => {
    const props = await renderExplorer();
    const grip = screen.getByRole("button", { name: "Kapitel 1 verschieben" });
    const target = screen.getByTestId("tree-chapter-c2");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(target, 1);
    fireEvent.drop(target, { dataTransfer: dataTransfer() });
    expect(props.onReorderChapters).toHaveBeenCalledWith(["c2", "c1"]);
  });

  it("a scene never crosses its chapter — the move is within-chapter (spec §12)", async () => {
    const props = await renderExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    const foreign = screen.getByTestId("tree-scene-s21");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(foreign, 1);
    fireEvent.drop(foreign, { dataTransfer: dataTransfer() });
    expect(props.onReorderScenes).not.toHaveBeenCalled();
  });

  it("a drop on the dragged row itself asks nothing", async () => {
    const props = await renderExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    const self = screen.getByTestId("tree-scene-s11");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(self, 1);
    fireEvent.drop(self, { dataTransfer: dataTransfer() });
    expect(props.onReorderScenes).not.toHaveBeenCalled();
  });

  it("the focused grip moves one step with the arrow keys — the keyboard's own drag", async () => {
    const props = await renderExplorer();
    fireEvent.keyDown(screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" }), { key: "ArrowDown" });
    expect(props.onReorderScenes).toHaveBeenCalledWith("c1", ["s12", "s11"]);
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 2 verschieben" }), { key: "ArrowUp" });
    expect(props.onReorderChapters).toHaveBeenCalledWith(["c2", "c1"]);
  });

  it("the ends hold — no step beyond the first or last row", async () => {
    const props = await renderExplorer();
    fireEvent.keyDown(screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" }), { key: "ArrowUp" });
    fireEvent.keyDown(screen.getByRole("button", { name: "Kapitel 1 verschieben" }), { key: "ArrowUp" });
    expect(props.onReorderScenes).not.toHaveBeenCalled();
    expect(props.onReorderChapters).not.toHaveBeenCalled();
  });

  it("a busy reorder holds the grips — one arrangement on the wire at a time", async () => {
    const props = await renderExplorer({ reorderBusy: true });
    fireEvent.keyDown(screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" }), { key: "ArrowDown" });
    expect(props.onReorderScenes).not.toHaveBeenCalled();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    const target = screen.getByTestId("tree-scene-s12");
    fireEvent.dragStart(grip, { dataTransfer: dataTransfer() });
    dragOverAt(target, 1);
    fireEvent.drop(target, { dataTransfer: dataTransfer() });
    expect(props.onReorderScenes).not.toHaveBeenCalled();
  });

  function movedSceneProps(): Partial<ExplorerProps> {
    const s12First = { ...S12, position: 1 };
    const s11Second = { ...S11, position: 2 };
    return {
      sceneResults: [queryOf([s12First, s11Second]), queryOf([S21])],
      entries: orderedSceneEntries(
        CHAPTERS,
        new Map([["c1", [s12First, s11Second]], ["c2", [S21]]]),
      ),
    };
  }

  function renderedSceneRows(): (string | null)[] {
    return Array.from(document.querySelectorAll('[data-testid^="tree-scene-"]')).map((row) =>
      row.getAttribute("data-testid"),
    );
  }

  it("keeps the keyboard focus watch armed through a same-order render and restores focus on reorder", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    expect(document.activeElement).toBe(grip);
    fireEvent.keyDown(grip, { key: "ArrowDown" });

    // The synchronous notice-clear render keeps the old arrangement — it
    // must not consume the pending focus watch.
    view.rerender({ notice: null });
    expect(document.activeElement).toBe(grip);

    grip.blur(); // the keyed DOM move drops focus to the body
    expect(document.activeElement).toBe(document.body);
    view.rerender({ ...movedSceneProps(), reorderBusy: true });
    const movedGrip = screen.getByRole("button", { name: "Szene 2 in Kapitel 1 verschieben" });
    expect(movedGrip).toBe(grip);
    expect(document.activeElement).toBe(movedGrip);
  });

  it("restores focus to the same grip when a rejected reorder reverts the order", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    grip.blur();
    view.rerender({ ...movedSceneProps(), reorderBusy: true });
    const movedGrip = screen.getByRole("button", { name: "Szene 2 in Kapitel 1 verschieben" });
    expect(document.activeElement).toBe(movedGrip);

    movedGrip.blur();
    expect(document.activeElement).toBe(document.body);
    view.rerender({
      sceneResults: sceneResults(),
      entries: ENTRIES,
      reorderBusy: false,
      notice: { kind: "reorderFailed", level: "scenes", chapterId: "c1", ids: ["s12", "s11"] },
    });
    const revertedGrip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    expect(revertedGrip).toBe(grip);
    expect(document.activeElement).toBe(revertedGrip);
  });

  it("restores focus to the same grip when a conflict or refetch settles a different order", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    grip.blur();
    view.rerender({ ...movedSceneProps(), reorderBusy: true });
    const movedGrip = screen.getByRole("button", { name: "Szene 2 in Kapitel 1 verschieben" });
    expect(document.activeElement).toBe(movedGrip);

    // The 409/refetch truth carries another row: neither the revert nor the
    // optimistic arrangement, while the moved grip still stands.
    movedGrip.blur();
    expect(document.activeElement).toBe(document.body);
    const s13 = { ...S11, id: "s13", position: 3, title: "Dritte" };
    view.rerender({
      sceneResults: [queryOf([S11, S12, s13]), queryOf([S21])],
      entries: orderedSceneEntries(CHAPTERS, new Map([["c1", [S11, S12, s13]], ["c2", [S21]]])),
      reorderBusy: false,
      notice: { kind: "reorderConflict" },
    });
    expect(renderedSceneRows()).toEqual([
      "tree-scene-s11",
      "tree-scene-s12",
      "tree-scene-s13",
      "tree-scene-s21",
    ]);
    const conflictedGrip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    expect(conflictedGrip).toBe(grip);
    expect(document.activeElement).toBe(conflictedGrip);
  });

  it("disarms the matched watch when the write settles with the expected order", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    grip.blur();
    view.rerender({ ...movedSceneProps(), reorderBusy: true });
    const movedGrip = screen.getByRole("button", { name: "Szene 2 in Kapitel 1 verschieben" });
    expect(document.activeElement).toBe(movedGrip);

    movedGrip.blur();
    // The write settles with the expected order and the notice clear — the
    // watch disarms instead of waiting forever for a revert.
    view.rerender({ reorderBusy: false, notice: null });
    expect(document.activeElement).toBe(document.body);
    view.rerender({ sceneResults: sceneResults(), entries: ENTRIES });
    expect(renderedSceneRows()).toEqual(["tree-scene-s11", "tree-scene-s12", "tree-scene-s21"]);
    expect(document.activeElement).toBe(document.body);
  });

  it("arms no focus watch when the page does not apply the reorder", async () => {
    const onReorderScenes = vi.fn(() => false);
    const view = await renderInteractiveExplorer({ onReorderScenes });
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    expect(onReorderScenes).toHaveBeenCalledWith("c1", ["s12", "s11"]);
    grip.blur();
    expect(document.activeElement).toBe(document.body);

    // No stale watch steals focus from a later same-order or reordered render.
    view.rerender({ notice: null });
    expect(document.activeElement).toBe(document.body);
    view.rerender(movedSceneProps());
    expect(document.activeElement).toBe(document.body);
  });

  it("restores a moved chapter grip after the rail reorder", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Kapitel 1 verschieben" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    grip.blur();
    const chapters = [{ ...CH2, position: 0 }, { ...CH1, position: 1 }];
    view.rerender({
      chapters,
      sceneResults: [queryOf([S21]), queryOf([S11, S12])],
      entries: orderedSceneEntries(chapters, new Map([["c1", [S11, S12]], ["c2", [S21]]])),
      reorderBusy: true,
    });
    const movedGrip = screen.getByRole("button", { name: "Kapitel 2 verschieben" });
    expect(movedGrip).toBe(grip);
    expect(document.activeElement).toBe(movedGrip);
  });

  it("leaves unrelated renders alone and never steals focus from another element", async () => {
    const view = await renderInteractiveExplorer();
    const grip = screen.getByRole("button", { name: "Szene 1 in Kapitel 1 verschieben" });
    grip.focus();
    view.rerender({ createBusy: true });
    expect(document.activeElement).toBe(grip);
    grip.blur();
    view.rerender({ createBusy: false });
    expect(document.activeElement).toBe(document.body);

    // A reorder landing after the writer moved focus elsewhere leaves it be.
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    const other = screen.getByRole("button", { name: "Kapitel 1 verschieben" });
    other.focus();
    view.rerender({ ...movedSceneProps(), reorderBusy: true });
    expect(document.activeElement).toBe(other);
  });
});

describe("the notice under the tree — the honest refusal, the retry", () => {
  it("a create refusal names the loss-free error and retries the very create", async () => {
    const props = await renderExplorer({ notice: { kind: "createChapterFailed" } });
    const notice = screen.getByTestId("explorer-notice");
    expect(notice.getAttribute("role")).toBe("alert");
    expect(within(notice).getByText(catalogText(de, "writing.workspace.crud.createChapterError"))).toBeTruthy();
    // D3: the notice's text doors keep the 24px floor, glyph aside.
    expect(within(notice).getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }).className).toContain("min-h-6");
    expect(within(notice).getByRole("button", { name: catalogText(de, "writing.workspace.crud.noticeClose") }).className).toContain("h-6");
    fireEvent.click(within(notice).getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    expect(props.onNoticeRetry).toHaveBeenCalledTimes(1);
    fireEvent.click(within(notice).getByRole("button", { name: catalogText(de, "writing.workspace.crud.noticeClose") }));
    expect(props.onNoticeDismiss).toHaveBeenCalledTimes(1);
  });

  it("the reorder conflict speaks the current truth, the refusal the loss-free line", async () => {
    await renderExplorer({ notice: { kind: "reorderConflict" } });
    expect(screen.getByText(catalogText(de, "writing.workspace.crud.reorderConflict"))).toBeTruthy();
    cleanup();
    await renderExplorer({
      notice: { kind: "reorderFailed", level: "scenes", chapterId: "c1", ids: ["s12", "s11"] },
    });
    expect(screen.getByText(catalogText(de, "writing.workspace.crud.reorderError"))).toBeTruthy();
  });
});

describe("the empty book (Kachel 3)", () => {
  it("the invitation replaces the tree — its create door live, the first chapter's door", async () => {
    const props = await renderExplorer({ chapters: [], sceneResults: [], entries: [], activeSceneId: null, activeChapterId: null });
    const invitation = screen.getByTestId("explorer-empty-book");
    expect(within(invitation).getByText(catalogText(de, "writing.workspace.emptyBook.eyebrow"))).toBeTruthy();
    expect(within(invitation).getByText(catalogText(de, "writing.workspace.emptyBook.title"))).toBeTruthy();
    expect(within(invitation).getByText(catalogText(de, "writing.workspace.emptyBook.body"))).toBeTruthy();
    const button = within(invitation).getByRole("button", { name: catalogText(de, "writing.workspace.emptyBook.action") });
    expect(button.hasAttribute("disabled")).toBe(false);
    fireEvent.click(button);
    expect(props.onCreateChapter).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("explorer-tree")).toBeNull();
  });
});

describe("the shelf mini-card", () => {
  it("links back to the shelf with the cover chip and the drafted lines", async () => {
    await renderExplorer();
    const link = screen.getByRole("link", { name: /Zurück zum Bücherregal/ });
    expect(link.getAttribute("href")).toBe("/");
    expect(screen.getByText(catalogText(de, "writing.workspace.mini.sub"))).toBeTruthy();
  });
});
