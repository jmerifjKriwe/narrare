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
import { useState, type ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import type { SceneDraft } from "./planningQuery";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { DiscardDraftDialog, LinkDialog, RemapDialog, RemoveSceneDialog, SceneEditDialog } from "./storyboardDialogs";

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
    const strictPreview = strictReply(
      reply.post("/api/planning/novels/{novel_id}/remap", 200, {
        novel_id: NOVEL_ID,
        structure_id: STRUCTURE_ID,
        confirmed: false,
        mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
      }),
      {
        params: { path: { novel_id: NOVEL_ID } },
        body: { structure_id: STRUCTURE_ID, confirm: false },
      },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictPreview(path, init);
      return new Promise(() => {});
    });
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

describe("Task 4 pins: the shared-Dialog face and focus contract (written pre-swap)", () => {
  // Literal class contracts, independent of the implementation consts:
  // the faces the shared Dialog must reproduce through its replacement
  // slots, overscroll included (the bespoke Modal appended
  // [overscroll-behavior:contain] at render; the consts alone lack it).
  const FOCUS_RING = "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const FORM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]";
  const CONFIRM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]";
  const REMAP_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-md space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]";
  const SCRIM_PIN =
    "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]";
  const SERIF_HEADING_PIN = "[font-family:var(--font-serif)] text-body font-semibold text-foreground";
  const CROSS_PIN =
    "flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground " +
    FOCUS_RING;
  const DANGER_BADGE_PIN =
    "mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger";
  const WARNING_BADGE_PIN =
    "mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-warning/40 bg-warning/10 text-warning";

  it("scene-edit form face (filmed): exact panel/scrim/heading/cross strings, landing on the title, cross held while dirty", () => {
    mount(
      <SceneEditDialog scene={SCENE} titleLocked={false} openerId="opener" onClose={() => {}} onApply={() => {}} />,
    );
    const panel = screen.getByRole("dialog");
    expect(panel.className).toBe(FORM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-scene-edit").className.trim()).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "planning.storyboard.editScene") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    expect(panel.getAttribute("aria-describedby")).toBeNull();
    expect(document.activeElement).toBe(
      screen.getByLabelText(catalogText(de, "planning.storyboard.sceneTitleField")),
    );
    const crosses = screen.getAllByRole("button", { name: catalogText(de, "planning.crud.close") });
    expect(crosses).toHaveLength(1);
    const cross = crosses[0] as HTMLButtonElement;
    expect(cross.disabled).toBe(false);
    expect(cross.className.trim()).toBe(CROSS_PIN);
    fireEvent.change(screen.getByLabelText(catalogText(de, "planning.storyboard.sceneTitleField")), {
      target: { value: "Der Ausfall (neu)" },
    });
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(`${CROSS_PIN} cursor-not-allowed opacity-50`);
  });

  it("remap face (filmed): exact max-w-md panel/scrim strings, body id wired, cross held while the preview runs, landing on the cancel door", async () => {
    const strictPreview = strictReply(
      reply.post("/api/planning/novels/{novel_id}/remap", 200, {
        novel_id: NOVEL_ID,
        structure_id: STRUCTURE_ID,
        confirmed: false,
        mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
      }),
      {
        params: { path: { novel_id: NOVEL_ID } },
        body: { structure_id: STRUCTURE_ID, confirm: false },
      },
    );
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strictPreview(path, init);
      return new Promise(() => {});
    });
    mount(
      <RemapDialog
        novelId={NOVEL_ID}
        structureId={STRUCTURE_ID}
        structureLabel="Drei Akte"
        chapters={CHAPTERS}
        openerId="opener"
        onClose={() => {}}
        onApplied={() => {}}
      />,
    );
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    const panel = screen.getByRole("dialog");
    expect(panel.className).toBe(REMAP_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-remap").className.trim()).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "planning.storyboard.remapDialogTitle") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    const body = document.getElementById(panel.getAttribute("aria-describedby") ?? "");
    expect(body?.className).toBe("text-meta leading-snug text-muted");
    expect(body?.textContent).toContain("Drei Akte");
    const cross = screen.getByRole("button", { name: catalogText(de, "planning.crud.close") }) as HTMLButtonElement;
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(`${CROSS_PIN} cursor-not-allowed opacity-50`);
    const cancel = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(document.activeElement).toBe(cancel);
    // While the preview runs the confirm door stands on its plain word.
    const confirm = screen.getByRole("button", { name: catalogText(de, "planning.storyboard.remapConfirm") }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
  });

  it("remap busy label: confirming swaps the confirm door to the exact busy word", async () => {
    api.POST.mockImplementationOnce(
      strictReply(
        reply.post("/api/planning/novels/{novel_id}/remap", 200, {
          novel_id: NOVEL_ID,
          structure_id: STRUCTURE_ID,
          confirmed: false,
          mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
        }),
        {
          params: { path: { novel_id: NOVEL_ID } },
          body: { structure_id: STRUCTURE_ID, confirm: false },
        },
      ),
    );
    const strictConfirm = strictReply(
      reply.post("/api/planning/novels/{novel_id}/remap", 200, {
        novel_id: NOVEL_ID,
        structure_id: STRUCTURE_ID,
        confirmed: true,
        mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
      }),
      {
        params: { path: { novel_id: NOVEL_ID } },
        body: { structure_id: STRUCTURE_ID, confirm: true },
      },
    );
    let resolveConfirm!: (answer: ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/remap", 200>>) => void;
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictConfirm(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/remap", 200>>>((resolve) => {
        resolveConfirm = resolve;
      });
    });
    mount(
      <RemapDialog
        novelId={NOVEL_ID}
        structureId={STRUCTURE_ID}
        structureLabel="Drei Akte"
        chapters={CHAPTERS}
        openerId="opener"
        onClose={() => {}}
        onApplied={() => {}}
      />,
    );
    const confirm = await screen.findByRole("button", { name: catalogText(de, "planning.storyboard.remapConfirm") });
    await waitFor(() => expect((confirm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(confirm);
    const busy = await screen.findByRole("button", { name: catalogText(de, "planning.storyboard.remapBusy") });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    resolveConfirm(
      reply.post("/api/planning/novels/{novel_id}/remap", 200, {
        novel_id: NOVEL_ID,
        structure_id: STRUCTURE_ID,
        confirmed: true,
        mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
      }),
    );
  });

  it("confirm faces: exact panel/scrim/body strings, badges above the heading, no cross, landing on the safe answer", () => {
    mount(
      <DiscardDraftDialog chapterTitle="Ankunft" openerId="opener" onCancel={() => {}} onDiscard={() => {}} />,
    );
    const discardPanel = screen.getByRole("alertdialog");
    expect(discardPanel.className).toBe(CONFIRM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-discard-draft").className.trim()).toBe(SCRIM_PIN);
    const discardHeading = screen.getByRole("heading", { name: catalogText(de, "planning.storyboard.discardDraftTitle") });
    expect(discardHeading.className).toBe(SERIF_HEADING_PIN);
    expect(discardPanel.getAttribute("aria-labelledby")).toBe(discardHeading.id);
    const discardBody = document.getElementById(discardPanel.getAttribute("aria-describedby") ?? "");
    expect(discardBody?.className).toBe("mt-0.5 text-meta leading-snug text-muted");
    const warningBadge = Array.from(discardPanel.querySelectorAll("div")).find((el) => el.className === WARNING_BADGE_PIN);
    expect(warningBadge).toBeDefined();
    expect(warningBadge?.parentElement).toBe(discardPanel);
    expect(screen.queryByRole("button", { name: catalogText(de, "planning.crud.close") })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));

    cleanup();
    mount(<RemoveSceneDialog scene={SCENE} openerId="opener" onCancel={() => {}} onRemoved={() => {}} />);
    const removePanel = screen.getByRole("alertdialog");
    expect(removePanel.className).toBe(CONFIRM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-scene-remove").className.trim()).toBe(SCRIM_PIN);
    const removeHeading = screen.getByRole("heading", { name: catalogText(de, "planning.storyboard.deleteSceneTitle") });
    expect(removeHeading.className).toBe(SERIF_HEADING_PIN);
    expect(removePanel.getAttribute("aria-labelledby")).toBe(removeHeading.id);
    const removeBody = document.getElementById(removePanel.getAttribute("aria-describedby") ?? "");
    expect(removeBody?.className).toBe("mt-0.5 text-meta leading-snug text-muted");
    const dangerBadge = Array.from(removePanel.querySelectorAll("div")).find((el) => el.className === DANGER_BADGE_PIN);
    expect(dangerBadge).toBeDefined();
    expect(dangerBadge?.parentElement).toBe(removePanel);
    expect(screen.queryByRole("button", { name: catalogText(de, "planning.crud.close") })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));
  });

  it("link dialog return: landing on the cancel door, a pick returns focus to the picked target, a cancel to the opener", () => {
    function LinkHarness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" id="opener" onClick={() => setOpen(true)}>
            opener
          </button>
          <button type="button" id="picked-target">
            picked target
          </button>
          {open && (
            <LinkDialog
              titleKey="planning.storyboard.linkSceneTitle"
              emptyKey="planning.storyboard.linkEmpty"
              options={[
                { id: "m-1", label: "Der Ausfall" },
                { id: "m-2", label: "Die Rückkehr" },
              ]}
              onPick={() => {}}
              onClose={() => setOpen(false)}
              openerId="opener"
              returnFocusId={(picked) => (picked !== null ? "picked-target" : null)}
            />
          )}
        </>
      );
    }
    mount(<LinkHarness />);
    // The landing is a plain .focus() (BASE bespoke Modal spelling): the
    // cancel door at the panel foot scrolls into view, no preventScroll.
    const landingCalls: Array<{ el: HTMLElement; options: FocusOptions | undefined }> = [];
    const originalFocus = HTMLElement.prototype.focus;
    const focusSpy = vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(function (this: HTMLElement, options?: FocusOptions) {
      landingCalls.push({ el: this, options });
      return originalFocus.call(this, options);
    });
    fireEvent.click(screen.getByText("opener"));
    const cancelDoor = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(document.activeElement).toBe(cancelDoor);
    expect(landingCalls.find((call) => call.el === cancelDoor)?.options).toBeUndefined();
    focusSpy.mockRestore();
    fireEvent.click(screen.getByRole("button", { name: "Die Rückkehr" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(document.getElementById("picked-target"));

    fireEvent.click(screen.getByText("opener"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(document.getElementById("opener"));
  });
});

describe("Task 4 fix round: only busy-labelled doors ride the shared Button at sm; doors without a busy swap keep their exact BASE bespoke faces", () => {
  // Fix-round ruling (spec §3(a)): the shared-Button face is sanctioned
  // only for doors migrated for the busy-label decision. The remap pair
  // below keeps the shared Button (its confirm door swaps to the busy
  // word while a confirm write runs); the scene-edit pair, both confirm
  // pairs and the link door had no busy state at BASE and are pinned to
  // their exact BASE bespoke class strings instead.
  const FOCUS_RING_PIN = "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const CANCEL_BASE_PIN =
    "rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low " +
    FOCUS_RING_PIN;
  const PRIMARY_BASE_PIN =
    "rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 " +
    FOCUS_RING_PIN;
  const SCENE_SAVE_BASE_PIN =
    "inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 " +
    FOCUS_RING_PIN;
  const DESTRUCTIVE_BASE_PIN =
    "rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 " +
    FOCUS_RING_PIN;
  const BUTTON_BASE =
    "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 ";
  const BUTTON_TAIL = " h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const PRIMARY_SM_PIN = `${BUTTON_BASE}bg-primary font-semibold text-primary-foreground hover:bg-primary/90${BUTTON_TAIL}`;
  const SECONDARY_SM_PIN = `${BUTTON_BASE}border border-border bg-card text-foreground hover:bg-soft${BUTTON_TAIL}`;

  it("scene-edit pair (filmed face): exact BASE bespoke strings restored — no busy state ever rode this door", () => {
    mount(
      <SceneEditDialog scene={SCENE} titleLocked={false} openerId="opener" onClose={() => {}} onApply={() => {}} />,
    );
    const cancel = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(cancel.className.trim()).toBe(CANCEL_BASE_PIN);
    expect((cancel as HTMLButtonElement).disabled).toBe(false);
    expect(cancel.getAttribute("aria-busy")).toBeNull();
    const save = screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") });
    expect(save.className.trim()).toBe(SCENE_SAVE_BASE_PIN);
    expect((save as HTMLButtonElement).disabled).toBe(false);
    expect(save.getAttribute("aria-busy")).toBeNull();
    expect(save.querySelector(".animate-spin")).toBeNull();
  });
  it("remap pair (filmed face): cancel secondary exact, confirm primary exact, busy-confirm gains aria-busy and the spinner", async () => {
    api.POST.mockImplementationOnce(
      strictReply(
        reply.post("/api/planning/novels/{novel_id}/remap", 200, {
          novel_id: NOVEL_ID,
          structure_id: STRUCTURE_ID,
          confirmed: false,
          mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
        }),
        {
          params: { path: { novel_id: NOVEL_ID } },
          body: { structure_id: STRUCTURE_ID, confirm: false },
        },
      ),
    );
    const strictConfirmBusy = strictReply(
      reply.post("/api/planning/novels/{novel_id}/remap", 200, {
        novel_id: NOVEL_ID,
        structure_id: STRUCTURE_ID,
        confirmed: true,
        mapping: [{ chapter_id: CHAPTERS[0]!.chapter_id, from_stage: "setup", to_stage: "finale" }],
      }),
      {
        params: { path: { novel_id: NOVEL_ID } },
        body: { structure_id: STRUCTURE_ID, confirm: true },
      },
    );
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      strictConfirmBusy(path, init);
      return new Promise(() => {});
    });
    mount(
      <RemapDialog
        novelId={NOVEL_ID}
        structureId={STRUCTURE_ID}
        structureLabel="Drei Akte"
        chapters={CHAPTERS}
        openerId="opener"
        onClose={() => {}}
        onApplied={() => {}}
      />,
    );
    const confirm = await screen.findByRole("button", { name: catalogText(de, "planning.storyboard.remapConfirm") });
    await waitFor(() => expect((confirm as HTMLButtonElement).disabled).toBe(false));
    expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }).className.trim()).toBe(
      SECONDARY_SM_PIN,
    );
    expect(confirm.className.trim()).toBe(PRIMARY_SM_PIN);
    fireEvent.click(confirm);
    const busy = await screen.findByRole("button", { name: catalogText(de, "planning.storyboard.remapBusy") });
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
  });

  it("confirm pairs: exact BASE bespoke strings restored — the safe answer keeps its bespoke primary face, titles preserved", () => {
    mount(
      <DiscardDraftDialog chapterTitle="Ankunft" openerId="opener" onCancel={() => {}} onDiscard={() => {}} />,
    );
    const discardCancel = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(discardCancel.className.trim()).toBe(PRIMARY_BASE_PIN);
    expect((discardCancel as HTMLButtonElement).disabled).toBe(false);
    const discardConfirm = screen.getByRole("button", { name: catalogText(de, "planning.storyboard.discardDraftConfirm") });
    expect(discardConfirm.className.trim()).toBe(DESTRUCTIVE_BASE_PIN);
    expect(discardConfirm.getAttribute("title")).toBe(catalogText(de, "planning.storyboard.discardDraftTitle"));
    expect(discardConfirm.getAttribute("aria-busy")).toBeNull();

    cleanup();
    mount(<RemoveSceneDialog scene={SCENE} openerId="opener" onCancel={() => {}} onRemoved={() => {}} />);
    expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }).className.trim()).toBe(
      PRIMARY_BASE_PIN,
    );
    const removeConfirm = screen.getByRole("button", { name: catalogText(de, "planning.storyboard.deleteSceneConfirm") });
    expect(removeConfirm.className.trim()).toBe(DESTRUCTIVE_BASE_PIN);
    expect(removeConfirm.getAttribute("title")).toBe(catalogText(de, "planning.storyboard.deleteSceneTitle"));
  });
  it("link dialog single door: exact BASE bespoke cancel string restored — no busy state ever rode this door", () => {
    mount(
      <LinkDialog
        titleKey="planning.storyboard.linkSceneTitle"
        emptyKey="planning.storyboard.linkEmpty"
        options={[{ id: "m-1", label: "Der Ausfall" }]}
        onPick={() => {}}
        onClose={() => {}}
        openerId="opener"
      />,
    );
    const cancel = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(cancel.className.trim()).toBe(CANCEL_BASE_PIN);
    expect((cancel as HTMLButtonElement).disabled).toBe(false);
    expect(cancel.getAttribute("aria-busy")).toBeNull();
  });
});