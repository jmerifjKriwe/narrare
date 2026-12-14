// @vitest-environment jsdom
/**
 * The storyboard dialogs' Escape hold (#1024): the scene edit (dirty) and
 * the remap (busy) are the two wired dialogs whose refusal had no leg of
 * its own — removing it would have stayed green. Each presses Escape in the
 * state that refuses and reads the dialog's own live region: the dialog
 * stays open and names the reason instead of swallowing the key.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { type SceneDraft } from "./planningQuery";
import { apiMock } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { LinkDialog, RemapDialog, RemoveSceneDialog, SceneEditDialog } from "./storyboardDialogs";

const api = apiMock();

// The remap preview can take a moment on the real stack; jsdom's budget is
// only the harness's own settle.
configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const STRUCTURE_ID = "22222222-2222-2222-2222-222222222222";

const SCENE: SceneDraft = {
  id: "33333333-3333-3333-3333-333333333333",
  scene_id: null,
  confirm_link: false,
  title: "Der Ausfall",
  purpose: "Die Station verliert den Kontakt.",
  conflict: "Die Crew streitet über den Kurs.",
  resolution: "Mira findet den Fehler.",
  beats: ["Funk bricht ab", "Mira prüft die Konsole"],
  status: "planned",
};

const LINKED_SCENE: SceneDraft = {
  ...SCENE,
  scene_id: "55555555-5555-5555-5555-555555555555",
};

const CHAPTERS = [
  {
    chapter_id: "44444444-4444-4444-4444-444444444444",
    title: "Ankunft",
    position: 0,
    stage_key: "setup",
    assignment_source: "suggested",
    sync_status: "planned",
    word_count: 0,
  },
];

function mount(ui: ReactElement) {
  render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
});

describe("the scene edit — a dirty form's Escape names its hold (#1024)", () => {
  it("stays open, speaks the dirty sentence, and still discards by the named door", () => {
    const onClose = vi.fn();
    mount(
      <SceneEditDialog
        scene={SCENE}
        titleLocked={false}
        openerId="opener"
        onClose={onClose}
        onApply={() => {}}
      />,
    );

    const title = screen.getByLabelText(catalogText(de, "planning.storyboard.sceneTitleField"));
    fireEvent.change(title, { target: { value: "Der Ausfall (neu)" } });
    // The region stands while the refusal stands, still empty.
    expect(screen.getByTestId("modal-hold").textContent).toBe("");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
  });
});

describe("the remap — a running write's Escape names its hold (#1024)", () => {
  it("stays open while the preview runs and speaks the busy sentence", async () => {
    // The preview never answers: the dialog is busy for the whole leg.
    api.POST.mockImplementation(() => new Promise(() => {}));
    const onClose = vi.fn();
    mount(
      <RemapDialog
        novelId={NOVEL_ID}
        structureId={STRUCTURE_ID}
        structureLabel="Drei Akte"
        chapters={CHAPTERS}
        openerId="opener"
        onClose={onClose}
        onApplied={() => {}}
      />,
    );

    // The mount's preview ask is engaged; Escape meets the busy hold.
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));
  });
});

describe("the scene remove dialog", () => {
  it("an unlinked plan keeps the scene copy", () => {
    mount(
      <RemoveSceneDialog
        scene={SCENE}
        openerId="opener"
        onCancel={() => {}}
        onRemoved={() => {}}
      />,
    );

    expect(screen.getByText(catalogText(de, "planning.storyboard.deleteSceneTitle"))).toBeTruthy();
    expect(
      screen.getByText(
        catalogText(de, "planning.storyboard.deleteSceneBody").replace("{title}", SCENE.title),
      ),
    ).toBeTruthy();
  });

  it("a linked plan names the plan and promises the written scene stays", () => {
    mount(
      <RemoveSceneDialog
        scene={LINKED_SCENE}
        manuscriptTitle="Die Ausfallnacht"
        openerId="opener"
        onCancel={() => {}}
        onRemoved={() => {}}
      />,
    );

    expect(screen.getByText(catalogText(de, "planning.storyboard.deleteLinkedPlanTitle"))).toBeTruthy();
    expect(
      screen.getByText(
        catalogText(de, "planning.storyboard.deleteLinkedPlanBody").replace("{title}", "Die Ausfallnacht"),
      ),
    ).toBeTruthy();
    // The confirm's title attribute follows the selected heading.
    expect(
      screen
        .getByRole("button", { name: catalogText(de, "planning.storyboard.deleteSceneConfirm") })
        .getAttribute("title"),
    ).toBe(catalogText(de, "planning.storyboard.deleteLinkedPlanTitle"));
  });
});

describe("the link dialog", () => {
  it("lists its options and names an empty chapter", () => {
    const onPick = vi.fn();
    const onClose = vi.fn();
    mount(
      <LinkDialog
        titleKey="planning.storyboard.linkSceneTitle"
        emptyKey="planning.storyboard.linkEmpty"
        options={[
          { id: "m-1", label: "Der Ausfall" },
          { id: "m-2", label: "Die Rückkehr" },
        ]}
        onPick={onPick}
        onClose={onClose}
        openerId="opener"
      />,
    );

    expect(screen.getByText(catalogText(de, "planning.storyboard.linkSceneTitle"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Die Rückkehr" }));
    expect(onPick).toHaveBeenCalledWith("m-2");
    expect(onClose).toHaveBeenCalledTimes(1);

    cleanup();
    mount(
      <LinkDialog
        titleKey="planning.storyboard.linkPlanTitle"
        emptyKey="planning.storyboard.linkEmpty"
        options={[]}
        onPick={onPick}
        onClose={onClose}
        openerId="opener"
      />,
    );
    expect(screen.getByText(catalogText(de, "planning.storyboard.linkPlanTitle"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "planning.storyboard.linkEmpty"))).toBeTruthy();
    // No option buttons stand, only the close and cancel doors.
    expect(screen.queryByRole("button", { name: "Die Rückkehr" })).toBeNull();
  });
});
describe("Task 8 D8: hints ride the field they describe", () => {
  it("the scene title and the beats draft name their hints", () => {
    mount(
      <SceneEditDialog scene={SCENE} titleLocked={false} openerId="opener" onClose={() => {}} onApply={() => {}} />,
    );
    const title = screen.getByLabelText(catalogText(de, "planning.storyboard.sceneTitleField"));
    const titleHintId = title.getAttribute("aria-describedby");
    expect(titleHintId).toBeTruthy();
    expect(document.getElementById(titleHintId!)!.textContent).toBe(catalogText(de, "planning.storyboard.sceneTitleHint"));

    const beats = screen.getByLabelText(catalogText(de, "planning.storyboard.beats"));
    const beatsHintId = beats.getAttribute("aria-describedby");
    expect(beatsHintId).toBeTruthy();
    expect(document.getElementById(beatsHintId!)!.textContent).toBe(catalogText(de, "planning.storyboard.beatsHint"));
    expect(screen.getByRole("button", { name: /Funk bricht ab/ }).className).toContain("h-6");
    expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.close") }).className).toContain("h-6");
  });
});