// @vitest-environment jsdom
/**
 * The knowledge CRUD dialogs (W5 Task 4) — the editing layer the graph and
 * the dossiers mount, on the modal discipline the writing dialogs speak
 * (`@shell/ui/modalKeys`): the trap and the wrap shared, the Escape answer
 * each dialog's own (forms hold while dirty or busy, the destructive confirms
 * cancel unless busy), focus lands on the first answer and returns to the
 * opener on every close. The mutations fire the REAL client calls (the client
 * mocked at its module boundary, the house pattern); a refusal keeps the
 * answers and names the loss-free error with a retry, a 409 on an edge names
 * the duplicate it is. The merge names source → target and the loss before it
 * happens. New-entity creation moved to `entityCreate/` in W9 Task 11; this
 * module keeps the shared modal frame those dialogs ride. The faces speak
 * du-tone in all three catalogs.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity, Relation } from "@shell/lib/api/client";
import type { Catalog } from "@shell/lib/generated/catalogs";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en, fr, merged } from "@shell/lib/test/catalogs";

import {
  CreateRelationDialog,
  DeleteEntityDialog,
  DeleteRelationDialog,
  EditEntityDialog,
  EditRelationDialog,
  MergeDialog,
} from "./crudDialogs";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";


function entityRow(overrides: Partial<Entity> & { id: string; name: string }): Entity {
  return {
    novel_id: NOVEL_ID,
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

const MAYA = entityRow({ id: "e1", name: "Dr. Maya Chen", content: "Leitende Bio-Physikerin." });
const ARIA = entityRow({ id: "e2", name: "ARIA", content: "Autonome Schiffs-KI." });
const STATION = entityRow({ id: "e3", name: "Station 7", type: "location" });
const ENTITIES = [MAYA, ARIA, STATION];

function relationRow(overrides: Partial<Relation> & { id: string }): Relation {
  return {
    from_entity_id: "e1",
    to_entity_id: "e2",
    relation_type: "ally_of",
    note: null,
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const R1 = relationRow({ id: "r1", relation_type: "ally_of", note: "Symbiotische Co-Pilotin." });

/** An opener button plus the dialog it opens; closing unmounts the dialog so
 *  the focus-return contract can be read off the opener. */
function harness(dialog: (close: () => void) => ReactNode, openerId = "opener") {
  return function Harness() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button id={openerId} type="button" onClick={() => setOpen(true)}>
          opener
        </button>
        {open && dialog(() => setOpen(false))}
      </>
    );
  };
}

function mount(Harness: () => ReactNode) {
  render(
    <QueryClientProvider client={queryClient}>
      <Harness />
    </QueryClientProvider>,
  );
}

function openDialog() {
  fireEvent.click(screen.getByText("opener"));
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("EditEntityDialog", () => {
  const harnessEdit = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);

  it("opens prefilled with the row's name, type and description; focus on the name", () => {
    mount(harnessEdit);
    openDialog();
    const name = screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")) as HTMLInputElement;
    expect(name.value).toBe("Dr. Maya Chen");
    expect(document.activeElement).toBe(name);
    const type = screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")) as HTMLSelectElement;
    expect(type.value).toBe("character");
    // The type box offers the real eight, no invented type.
    expect(type.querySelectorAll("option")).toHaveLength(8);
    const desc = screen.getByLabelText(catalogText(de, "knowledge.crud.descriptionLabel")) as HTMLTextAreaElement;
    expect(desc.value).toBe("Leitende Bio-Physikerin.");
  });

  it("retyping a character away names the voice-profile loss; staying character does not", () => {
    mount(harnessEdit);
    openDialog();
    expect(screen.queryByText(catalogText(de, "knowledge.crud.editRetypeVoiceNote"))).toBeNull();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")), { target: { value: "location" } });
    expect(screen.getByText(catalogText(de, "knowledge.crud.editRetypeVoiceNote"))).toBeTruthy();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")), { target: { value: "character" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.editRetypeVoiceNote"))).toBeNull();
  });

  it("a non-character entity's edit never names a voice-profile retype loss", () => {
    mount(harness((close) => <EditEntityDialog entity={STATION} openerId="opener" onClose={close} />));
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")), { target: { value: "character" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.editRetypeVoiceNote"))).toBeNull();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")), { target: { value: "location" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.editRetypeVoiceNote"))).toBeNull();
  });

  it("the form header row holds heading and close cross together in one justify-between row", () => {
    mount(harnessEdit);
    openDialog();
    const dialog = screen.getByRole("dialog");
    const heading = screen.getByRole("heading", { name: catalogText(de, "knowledge.crud.editEntityTitle") });
    const cross = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.close") });
    expect(dialog.contains(heading)).toBe(true);
    expect(cross.parentElement).toBe(heading.parentElement);
    expect(heading.parentElement?.className).toContain("justify-between");
  });

  it("a blank name is refused before the wire — the required guard", () => {
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(screen.getByText(catalogText(de, "knowledge.crud.nameRequired"))).toBeTruthy();
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("save fires the real PATCH with the carried fields and closes on success", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, { ...MAYA, name: "Maya" }), {
        params: { path: { entity_id: "e1" } },
        body: { name: "Maya", type: "location", content: "Leitende Bio-Physikerin." },
      }),
    );
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.typeLabel")), { target: { value: "location" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}", {
      params: { path: { entity_id: "e1" } },
      body: { name: "Maya", type: "location", content: "Leitende Bio-Physikerin." },
    });
  });

  it("an empty description clears the body to null", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, MAYA), {
        params: { path: { entity_id: "e1" } },
        body: { name: "Dr. Maya Chen", type: "character", content: null },
      }),
    );
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.descriptionLabel")), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PATCH.mock.calls[0]![1].body.content).toBeNull();
  });

  it("a refusal keeps the answers and names the loss-free error with a retry", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 500, undefined), {
        params: { path: { entity_id: "e1" } },
        body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
      }),
    );
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.error"))).toBeTruthy();
    // The answer is kept, the dialog stands.
    expect((screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")) as HTMLInputElement).value).toBe("Maya");
    expect(screen.getByRole("dialog")).toBeTruthy();
    // The retry re-runs the very ask.
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, MAYA), {
        params: { path: { entity_id: "e1" } },
        body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
      }),
    );
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.crud.retry") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(2);
  });

  it("busy holds every close path; Escape and the scrim wait", async () => {
    const strictPatch = strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, MAYA), {
      params: { path: { entity_id: "e1" } },
      body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
    });
    let resolvePatch: () => void = () => {};
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPatch(path, init);
      return new Promise((resolve) => { resolvePatch = () => resolve(answer); });
    });
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.busy") })).toBeTruthy());
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    // Escape does not close while busy — and says why instead of going
    // silent (#1024).
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));
    // The cross is unavailable while busy.
    expect((screen.getByRole("button", { name: catalogText(de, "knowledge.crud.close") }) as HTMLButtonElement).disabled).toBe(true);
    resolvePatch();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ name: "Maya", type: "character", content: "Leitende Bio-Physikerin." });
    expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });

  it("the dirty rule: Escape closes pristine, holds while edits stand; focus returns to the opener", () => {
    mount(harnessEdit);
    openDialog();
    // Pristine — no hold region stands, and Escape closes and hands focus
    // back.
    expect(screen.queryByTestId("modal-hold")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
    // Reopen, type a change — Escape now holds, and names the reason in the
    // dialog's own live region (#1024).
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
    // Cancel leaves with edits standing and returns focus.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
  });

  it("Tab wraps inside the panel at both ends", () => {
    mount(harnessEdit);
    openDialog();
    const panel = screen.getByRole("dialog");
    const focusables = Array.from(panel.querySelectorAll<HTMLElement>("button:not([disabled]), input, select, textarea"));
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    expect(last).toBeDefined();
    last!.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it("the scrim is a presentation layer, not a keyboard stop; a press outside closes the form", () => {
    mount(harnessEdit);
    openDialog();
    const scrim = screen.getByTestId("modal-scrim");
    // The backdrop names itself as the presentational click-catcher it is:
    // it closes the dialog for a pointer, and stays out of the tab ring.
    expect(scrim.getAttribute("role")).toBe("presentation");
    expect(scrim.hasAttribute("tabindex")).toBe(false);
    scrim.focus();
    expect(document.activeElement).not.toBe(scrim);

    fireEvent.mouseDown(scrim);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
  });
});

describe("DeleteEntityDialog — the destructive confirm family", () => {
  const harnessDelete = harness((close) => (
    <DeleteEntityDialog entity={MAYA} relationCount={2} openerId="opener" onClose={close} />
  ));

  it("names the loss with the real relation count; focus on the safe answer", () => {
    mount(harnessDelete);
    openDialog();
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(catalogText(de, "knowledge.crud.deleteEntityTitle"))).toBeTruthy();
    expect(within(dialog).getByText(/Dr\. Maya Chen/)).toBeTruthy();
    expect(within(dialog).getByText(/2 Relationen/)).toBeTruthy();
    // Maya is a character: the dialog names her voice profile in the loss.
    expect(within(dialog).getByText(/Sprachprofil wird mit gelöscht/)).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }).getAttribute("title"),
    ).toBe(catalogText(de, "knowledge.crud.deleteEntityNoteWithProfile"));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
  });

  it("a non-character delete names no voice profile — a place has none", () => {
    mount(
      harness((close) => (
        <DeleteEntityDialog entity={STATION} relationCount={0} openerId="opener" onClose={close} />
      )),
    );
    openDialog();
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(/Station 7/)).toBeTruthy();
    expect(within(dialog).queryByText(/Sprachprofil/)).toBeNull();
    expect(
      within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }).getAttribute("title"),
    ).toBe(catalogText(de, "knowledge.crud.deleteEntityNote"));
  });

  it("confirm fires the real DELETE and closes; the scrim does not dismiss", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 204, undefined), {
        params: { path: { entity_id: "e1" } },
      }),
    );
    mount(harnessDelete);
    openDialog();
    // A press on the scrim is not an answer.
    const scrim = screen.getByTestId("modal-scrim");
    expect(scrim.getAttribute("role")).toBe("presentation");
    fireEvent.mouseDown(scrim);
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}", {
      params: { path: { entity_id: "e1" } },
    });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("Escape cancels and returns focus to the opener", () => {
    mount(harnessDelete);
    openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
  });

  it("a refusal names the delete error and keeps the question", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 500, undefined), {
        params: { path: { entity_id: MAYA.id } },
      }),
    );
    mount(harnessDelete);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.deleteError"))).toBeTruthy();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}", {
      params: { path: { entity_id: "e1" } },
    });
  });

  it("a canon 409 names its blockers instead of the generic line (fix round 1, finding 5)", async () => {
    const canon = entityRow({ id: "c1", name: "Alpha Kanon", novel_id: null, series_id: "s1", scope: "series" });
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/knowledge/entities/{entity_id}", 409, {
          detail: "series canon is still referenced by other volumes",
          canon_count: 1,
          blockers: [{ novel_id: "22222222-2222-2222-2222-222222222222", count: 2, overlay_count: 1, relation_count: 1 }],
        }),
        { params: { path: { entity_id: "c1" } } },
      ),
    );
    const Harness = harness((close) => (
      <DeleteEntityDialog entity={canon} relationCount={0} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Löschen blockiert: 2 Verweise zeigen noch auf diesen Kanon. Entferne sie zuerst.")).toBeTruthy();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("a canon-canon-only 409 reads the plain referenced sentence, not an outage", async () => {
    const canon = entityRow({ id: "c1", name: "Alpha Kanon", novel_id: null, series_id: "s1", scope: "series" });
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/knowledge/entities/{entity_id}", 409, {
          detail: "series canon is still referenced by 1 series-canon relation(s); remove the relation(s) first",
          canon_count: 1,
          blockers: [],
        }),
        { params: { path: { entity_id: "c1" } } },
      ),
    );
    const Harness = harness((close) => (
      <DeleteEntityDialog entity={canon} relationCount={1} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.canon.deleteBlockedPlain"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("the singular relation count reads the locale's own plural", () => {
    const Harness = harness((close) => (
      <DeleteEntityDialog entity={MAYA} relationCount={1} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    expect(screen.getByText(/1 Relation\b/)).toBeTruthy();
  });
});

describe("CreateRelationDialog", () => {
  const harnessAdd = harness((close) => (
    <CreateRelationDialog novelId={NOVEL_ID} entities={ENTITIES} from={MAYA} openerId="opener" onClose={close} />
  ));

  it("from is fixed and named; to is selectable from the novel's entities; focus on the to box", () => {
    mount(harnessAdd);
    openDialog();
    // From is fixed: no from select, the name shown as a read-only row.
    expect(screen.queryByLabelText(catalogText(de, "knowledge.crud.fromLabel"))).toBeNull();
    expect(screen.getAllByText("Dr. Maya Chen").length).toBeGreaterThan(0);
    const to = screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")) as HTMLSelectElement;
    expect(document.activeElement).toBe(to);
    // Every entity of the novel is an option (self-relations allowed); the
    // empty placeholder is not an end.
    const ends = Array.from(to.querySelectorAll("option")).filter((option) => option.value !== "");
    expect(ends).toHaveLength(ENTITIES.length);
  });

  it("a missing end or type is refused before the wire", () => {
    mount(harnessAdd);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(screen.getByText(catalogText(de, "knowledge.crud.toRequired"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(screen.getByText(catalogText(de, "knowledge.crud.relationTypeRequired"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("a picked suggestion resolves to its key; the note is optional; the real POST fires", async () => {
    api.POST.mockImplementation(strictReply(reply.post("/api/knowledge/entities/{entity_id}/relations", 201, R1), { params: { path: { entity_id: "e1" } }, body: { to_entity_id: "e2", relation_type: "ally_of" } }));
    mount(harnessAdd);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), {
      target: { value: catalogText(de, "knowledge.relation.ally_of") },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}/relations", {
      params: { path: { entity_id: "e1" } },
      body: { to_entity_id: "e2", relation_type: "ally_of", note: undefined },
    });
  });

  it("free text rides as the type it is (D7); a carried note rides trimmed", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/relations", 201, R1), {
        params: { path: { entity_id: "e1" } },
        body: { to_entity_id: "e3", relation_type: "Neuro-Link", note: "Direkter Kanal" },
      }),
    );
    mount(harnessAdd);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e3" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "Neuro-Link" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.noteLabel")), { target: { value: "  Direkter Kanal  " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.calls[0]![1].body).toEqual({
      to_entity_id: "e3",
      relation_type: "Neuro-Link",
      note: "Direkter Kanal",
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
  });

  it("a 409 names the duplicate, not an outage", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/relations", 409, { detail: "this relation exists already" }), {
        params: { path: { entity_id: "e1" } },
        body: { to_entity_id: "e2", relation_type: "ally_of" },
      }),
    );
    mount(harnessAdd);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "ally_of" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.relationExists"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("with no fixed end the from box appears and is required", () => {
    const Harness = harness((close) => (
      <CreateRelationDialog novelId={NOVEL_ID} entities={ENTITIES} from={null} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const from = screen.getByLabelText(catalogText(de, "knowledge.crud.fromLabel")) as HTMLSelectElement;
    expect(document.activeElement).toBe(from);
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "ally_of" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(screen.getByText(catalogText(de, "knowledge.crud.fromRequired"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });
});

describe("EditRelationDialog", () => {
  const harnessEdit = harness((close) => (
    <EditRelationDialog relation={R1} entities={ENTITIES} openerId="opener" onClose={close} />
  ));

  it("prefills the type's wording and the note; the ends are named and immutable", () => {
    mount(harnessEdit);
    openDialog();
    expect((screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")) as HTMLInputElement).value).toBe(
      catalogText(de, "knowledge.relation.ally_of"),
    );
    expect((screen.getByLabelText(catalogText(de, "knowledge.crud.noteLabel")) as HTMLTextAreaElement).value).toBe(
      "Symbiotische Co-Pilotin.",
    );
    expect(screen.getByText(/Dr\. Maya Chen → ARIA/)).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.crud.editRelationHint"))).toBeTruthy();
    // No end selectors — the ends cannot move.
    expect(screen.queryByLabelText(catalogText(de, "knowledge.crud.toLabel"))).toBeNull();
  });

  it("save fires the real PATCH with type and note only", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/relations/{relation_id}", 200, R1), {
        params: { path: { relation_id: "r1" } },
        body: { relation_type: "enemy_of", note: null },
      }),
    );
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "enemy_of" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.noteLabel")), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledWith("/api/knowledge/relations/{relation_id}", {
      params: { path: { relation_id: "r1" } },
      body: { relation_type: "enemy_of", note: null },
    });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("a 409 names the duplicate", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/relations/{relation_id}", 409, { detail: "this relation exists already" }), {
        params: { path: { relation_id: "r1" } },
        body: { relation_type: "rival_of", note: "Symbiotische Co-Pilotin." },
      }),
    );
    mount(harnessEdit);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "rival_of" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.relationExists"))).toBeTruthy();
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ relation_type: "rival_of", note: "Symbiotische Co-Pilotin." });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
  });

  it("a label-colliding free-text type saves UNCHANGED on an untouched save (review fix)", async () => {
    // The stored type is free text that happens to spell the de label of ally_of.
    const colliding = catalogText(de, "knowledge.relation.ally_of");
    const freeTextRelation = relationRow({ id: "r9", relation_type: colliding, note: null });
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/relations/{relation_id}", 200, freeTextRelation), {
        params: { path: { relation_id: "r9" } },
        body: { relation_type: colliding, note: null },
      }),
    );
    const Harness = harness((close) => (
      <EditRelationDialog relation={freeTextRelation} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    // The box opens on the free text itself; save without touching it.
    expect((screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")) as HTMLInputElement).value).toBe(colliding);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalled());
    expect(api.PATCH.mock.calls[0]![1].body.relation_type).toBe(colliding);
    expect(api.PATCH.mock.calls[0]![1].body.relation_type).not.toBe("ally_of");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ relation_type: colliding, note: null });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });
});

describe("DeleteRelationDialog — the destructive confirm family", () => {
  const harnessDelete = harness((close) => (
    <DeleteRelationDialog relation={R1} entities={ENTITIES} openerId="opener" onClose={close} />
  ));

  it("names the edge and that both entities stay; focus on the safe answer", () => {
    mount(harnessDelete);
    openDialog();
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(/Dr\. Maya Chen → ARIA/)).toBeTruthy();
    expect(within(dialog).getByText(catalogText(de, "knowledge.crud.deleteRelationTitle"))).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
  });

  it("confirm fires the real DELETE on the edge and closes", async () => {
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/knowledge/relations/{relation_id}", 204, undefined), { params: { path: { relation_id: "r1" } } }));
    mount(harnessDelete);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).toHaveBeenCalledWith("/api/knowledge/relations/{relation_id}", {
      params: { path: { relation_id: "r1" } },
    });
  });
});

describe("MergeDialog — source → target, the confirm family", () => {
  const harnessMerge = harness((close) => (
    <MergeDialog novelId={NOVEL_ID} entities={ENTITIES} source={MAYA} openerId="opener" onClose={close} />
  ));

  it("names the fixed source and offers the others as target; focus on the safe answer", () => {
    mount(harnessMerge);
    openDialog();
    expect(screen.getByText(catalogText(de, "knowledge.crud.mergeSourceLabel"))).toBeTruthy();
    const target = screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")) as HTMLSelectElement;
    // The source itself is not a target — an entity cannot merge into itself.
    const values = Array.from(target.querySelectorAll("option")).map((option) => option.value);
    expect(values).toContain("e2");
    expect(values).not.toContain("e1");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
  });

  it("the body names source → target and the loss before it happens", () => {
    mount(harnessMerge);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    const body = screen.getByRole("alertdialog");
    // The consequence paragraph (aria-describedby) names source → target.
    const para = document.getElementById(body.getAttribute("aria-describedby") ?? "");
    expect(para?.textContent).toContain("Dr. Maya Chen");
    expect(para?.textContent).toContain("ARIA");
    expect(within(body).getByText(catalogText(de, "knowledge.crud.mergeNote"))).toBeTruthy();
  });

  it("a character source folding into a non-character names the voice profile not carried over", () => {
    mount(harnessMerge);
    openDialog();
    // A character target takes the profile over: no loss to name.
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.mergeVoiceNote"))).toBeNull();
    // A non-character target has no home for it: the note stands.
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e3" } });
    expect(screen.getByText(catalogText(de, "knowledge.crud.mergeVoiceNote"))).toBeTruthy();
  });

  it("a non-character source names no voice-profile loss on merge", () => {
    const Harness = harness((close) => (
      <MergeDialog novelId={NOVEL_ID} entities={ENTITIES} source={STATION} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e1" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.mergeVoiceNote"))).toBeNull();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    expect(screen.queryByText(catalogText(de, "knowledge.crud.mergeVoiceNote"))).toBeNull();
  });

  it("confirm is held until a target stands; then the real merge POST fires", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/merge", 200, ARIA), {
        params: { path: { entity_id: "e1" } },
        body: { target_id: "e2" },
      }),
    );
    mount(harnessMerge);
    openDialog();
    const confirm = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.mergeConfirm") }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}/merge", {
      params: { path: { entity_id: "e1" } },
      body: { target_id: "e2" },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("with no fixed source the source box appears and the target excludes it", () => {
    const Harness = harness((close) => (
      <MergeDialog novelId={NOVEL_ID} entities={ENTITIES} source={null} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const source = screen.getByLabelText(catalogText(de, "knowledge.crud.mergeSourceLabel")) as HTMLSelectElement;
    fireEvent.change(source, { target: { value: "e3" } });
    const target = screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")) as HTMLSelectElement;
    const values = Array.from(target.querySelectorAll("option")).map((option) => option.value);
    expect(values).not.toContain("e3");
    expect(values).toContain("e1");
  });

  it("the prompt names the missing SOURCE when a target stands but no source (review fix)", () => {
    const Harness = harness((close) => (
      <MergeDialog novelId={NOVEL_ID} entities={ENTITIES} source={null} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    // Pick a target while the source is still empty — the corner the old
    // prompt mislabeled as „choose the target".
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    const body = screen.getByRole("alertdialog");
    const para = document.getElementById(body.getAttribute("aria-describedby") ?? "");
    expect(para?.textContent).toBe(catalogText(de, "knowledge.crud.mergeSourceRequired"));
    expect(para?.textContent).not.toBe(catalogText(de, "knowledge.crud.mergeTargetRequired"));
    // Once the source stands too, the body names the fold.
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeSourceLabel")), { target: { value: "e1" } });
    expect(para?.textContent).toContain("Dr. Maya Chen");
  });

  it("a refusal names the merge error and keeps the question", async () => {
    api.POST.mockImplementation(strictReply(reply.post("/api/knowledge/entities/{entity_id}/merge", 500, undefined), { params: { path: { entity_id: "e1" } }, body: { target_id: "e2" } }));
    mount(harnessMerge);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.mergeConfirm") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.crud.mergeError"))).toBeTruthy();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.POST.mock.calls[0]![1].body).toEqual({ target_id: "e2" });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
  });

  it("Escape cancels unless busy", async () => {
    const strictMerge = strictReply(reply.post("/api/knowledge/entities/{entity_id}/merge", 200, ARIA), {
      params: { path: { entity_id: "e1" } },
      body: { target_id: "e2" },
    });
    let resolveMerge: () => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const answer = strictMerge(path, init);
      return new Promise((resolve) => { resolveMerge = () => resolve(answer); });
    });
    mount(harnessMerge);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.mergeConfirm") }));
    await waitFor(() => expect(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.mergeBusy") })).toBeTruthy());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    resolveMerge();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toEqual({ target_id: "e2" });
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });
});

describe("the focus survivor contract — a write that retires its opener (review fix)", () => {
  function survivorHarness(dialog: (close: () => void) => ReactNode, survivorId: string) {
    return function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button id="opener" type="button" onClick={() => setOpen(true)}>
            opener
          </button>
          <div id={survivorId} tabIndex={-1}>
            survivor
          </div>
          {open && dialog(() => setOpen(false))}
        </>
      );
    };
  }

  it("a relation delete lands focus on the surviving list, not the body", async () => {
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/knowledge/relations/{relation_id}", 204, undefined), { params: { path: { relation_id: "r1" } } }));
    const Harness = survivorHarness(
      (close) => (
        <DeleteRelationDialog relation={R1} entities={ENTITIES} openerId="opener" onClose={close} fallbackFocusId="survivor-list" />
      ),
      "survivor-list",
    );
    mount(Harness);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(document.activeElement).toBe(document.getElementById("survivor-list"));
    });
  });

  it("an entity delete lands focus on the surviving container, not the body", async () => {
    api.DELETE.mockImplementation(strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 204, undefined), { params: { path: { entity_id: "e1" } } }));
    const Harness = survivorHarness(
      (close) => (
        <DeleteEntityDialog entity={MAYA} relationCount={2} openerId="opener" onClose={close} fallbackFocusId="survivor-dossier" />
      ),
      "survivor-dossier",
    );
    mount(Harness);
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(document.activeElement).toBe(document.getElementById("survivor-dossier"));
    });
  });

  it("a CANCEL still returns focus to the opener — the survivor is the write's path only", () => {
    const Harness = survivorHarness(
      (close) => (
        <DeleteRelationDialog relation={R1} entities={ENTITIES} openerId="opener" onClose={close} fallbackFocusId="survivor-list" />
      ),
      "survivor-list",
    );
    mount(Harness);
    openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
  });
});

describe("the face speaks du-tone in every catalog — no German fallback", () => {
  it("the English edit dialog speaks the English catalog's own copy", () => {
    applyLocale("en");
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    expect(screen.getByText(en["knowledge.crud.editEntityTitle"])).toBeTruthy();
    expect(screen.getByRole("button", { name: en["knowledge.crud.save"] })).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "knowledge.crud.editEntityTitle"))).toBeNull();
  });

  it("the French merge dialog speaks the French catalog's own copy", () => {
    applyLocale("fr");
    const Harness = harness((close) => (
      <MergeDialog novelId={NOVEL_ID} entities={ENTITIES} source={MAYA} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    expect(screen.getByText(catalogText(fr, "knowledge.crud.mergeTitle"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "knowledge.crud.mergeTitle"))).toBeNull();
  });

  it("the three catalogs carry the crud keys in parity, each translated", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge.crud."));
    expect(keys.length).toBeGreaterThan(0);
    for (const key of keys) {
      for (const locale of ["en", "fr"] as const) {
        expect(catalogText(merged[locale], key as keyof Catalog), `${locale}/${key}`).toBeTruthy();
      }
    }
    const translated = ["knowledge.crud.save", "knowledge.crud.cancel", "knowledge.crud.mergeTitle", "knowledge.crud.nameRequired"] as const;
    for (const key of translated) {
      expect(en[key], key).not.toBe(catalogText(de, key));
      expect(catalogText(fr, key), key).not.toBe(catalogText(de, key));
    }
  });

  it("the German copy keeps the du register — no Sie form sneaks in", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    for (const [key, value] of Object.entries(deCatalog)) {
      if (!key.startsWith("knowledge.crud.")) continue;
      expect(value, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre)\b/);
    }
    expect(catalogText(de, "knowledge.crud.error")).toContain("Deine");
    expect(catalogText(de, "knowledge.crud.fromRequired")).toContain("Wähle");
  });
});

describe("the panels' viewport law (#926)", () => {
  it("the form panel keeps to a short viewport — the overflow scrolls inside the frame", () => {
    const harnessEdit = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(harnessEdit);
    openDialog();
    const form = screen.getByRole("dialog");
    expect(form.className).toContain("max-h-[calc(100vh-2rem)]");
    expect(form.className).toContain("overflow-y-auto");
  });

  it("the confirm panel keeps to a short viewport too", () => {
    const harnessDelete = harness((close) => (
      <DeleteEntityDialog entity={MAYA} relationCount={2} openerId="opener" onClose={close} />
    ));
    mount(harnessDelete);
    openDialog();
    const confirm = screen.getByRole("alertdialog");
    expect(confirm.className).toContain("max-h-[calc(100vh-2rem)]");
    expect(confirm.className).toContain("overflow-y-auto");
  });
});

describe("Task 7 form wiring: the shared standard reaches the knowledge dialogs (D8)", () => {
  it("a refused blank name wires aria-invalid and describedby to its error", () => {
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    const name = screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")) as HTMLInputElement;
    fireEvent.change(name, { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(name.getAttribute("aria-invalid")).toBe("true");
    const describedBy = name.getAttribute("aria-describedby") ?? "";
    expect(describedBy).not.toBe("");
    const errorEl = document.getElementById(describedBy.split(" ")[0]!);
    expect(errorEl?.textContent).toContain(catalogText(de, "knowledge.crud.nameRequired"));
  });

  it("the relation create wires the from select's error to the field", () => {
    const Harness = harness((close) => (
      <CreateRelationDialog novelId={NOVEL_ID} entities={ENTITIES} from={null} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const from = screen.getByLabelText(catalogText(de, "knowledge.crud.fromLabel")) as HTMLSelectElement;
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "ally_of" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(from.getAttribute("aria-invalid")).toBe("true");
    const describedBy = from.getAttribute("aria-describedby") ?? "";
    expect(describedBy).not.toBe("");
    expect(document.getElementById(describedBy.split(" ")[0]!)?.textContent).toContain(
      catalogText(de, "knowledge.crud.fromRequired"),
    );
  });

  it("the relation type field keeps its hint describedby beside the error", () => {
    const Harness = harness((close) => (
      <CreateRelationDialog novelId={NOVEL_ID} entities={ENTITIES} from={null} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const type = screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")) as HTMLInputElement;
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.fromLabel")), { target: { value: "e1" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    expect(type.getAttribute("aria-invalid")).toBe("true");
    const ids = (type.getAttribute("aria-describedby") ?? "").split(" ").filter(Boolean);
    const texts = ids.map((id) => document.getElementById(id)?.textContent ?? "");
    expect(texts.some((text) => text.includes(catalogText(de, "knowledge.crud.relationTypeHint")))).toBe(true);
    expect(texts.some((text) => text.includes(catalogText(de, "knowledge.crud.relationTypeRequired")))).toBe(true);
  });

  it("the relation edit's hint stands describedby the type field", () => {
    const Harness = harness((close) => (
      <EditRelationDialog relation={R1} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const type = screen.getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")) as HTMLInputElement;
    const ids = (type.getAttribute("aria-describedby") ?? "").split(" ").filter(Boolean);
    const texts = ids.map((id) => document.getElementById(id)?.textContent ?? "");
    expect(texts.some((text) => text.includes(catalogText(de, "knowledge.crud.editRelationHint")))).toBe(true);
  });
});

describe("Task 7 fix round 1: the dialogs' retry doors meet the dense floor (D3)", () => {
  it("the error line's retry carries the 24px hit area", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 500, undefined), {
        params: { path: { entity_id: "e1" } },
        body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
      }),
    );
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    const alert = await screen.findByRole("alert");
    const retry = within(alert).getByRole("button", { name: new RegExp(catalogText(de, "knowledge.crud.retry")) });
    expect(retry.className).toContain("min-h-6");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ name: "Maya", type: "character", content: "Leitende Bio-Physikerin." });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
  });
});

describe("Task 3 pins: the shared-Dialog face contract (panel, heading, cross, badge)", () => {
  // Literal class contracts, independent of the implementation consts:
  // these strings are the faces the shared Dialog must reproduce through
  // its replacement slots, overscroll included (the bespoke Modal appended
  // [overscroll-behavior:contain] at render; the consts alone lack it).
  const FOCUS_RING = "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const FORM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]";
  const CONFIRM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]";
  const SCRIM_PIN =
    "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]";
  const SERIF_HEADING_PIN = "[font-family:var(--font-serif)] text-body font-semibold text-foreground";
  const CROSS_PIN =
    "flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground " +
    FOCUS_RING;

  it("form face: exact panel/scrim strings, serif heading wired by id, one cross — enabled pristine, held while dirty", () => {
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    const panel = screen.getByRole("dialog");
    expect(panel.className).toBe(FORM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim").className).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "knowledge.crud.editEntityTitle") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(heading.id).not.toBe("");
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    // A form dialog carries no body description id.
    expect(panel.getAttribute("aria-describedby")).toBeNull();
    // Landing: the name field (existing suites pin the return to the opener).
    expect(document.activeElement).toBe(
      screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")),
    );
    const crosses = screen.getAllByRole("button", { name: catalogText(de, "knowledge.crud.close") });
    expect(crosses).toHaveLength(1);
    const cross = crosses[0] as HTMLButtonElement;
    expect(cross.disabled).toBe(false);
    expect(cross.className.trim()).toBe(CROSS_PIN);
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), {
      target: { value: "Maya" },
    });
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(`${CROSS_PIN} cursor-not-allowed opacity-50`);
    expect(screen.getAllByRole("button", { name: catalogText(de, "knowledge.crud.close") })).toHaveLength(1);
  });

  it("confirm face: exact panel string, badge above the heading, heading/body ids wired, no cross, landing on the safe answer", () => {
    const Harness = harness((close) => (
      <DeleteEntityDialog entity={MAYA} relationCount={2} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const panel = screen.getByRole("alertdialog");
    expect(panel.className).toBe(CONFIRM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim").className).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "knowledge.crud.deleteEntityTitle") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    const body = document.getElementById(panel.getAttribute("aria-describedby") ?? "");
    expect(body?.className).toBe("mt-0.5 text-meta leading-snug text-muted");
    expect(body?.textContent).toContain("Dr. Maya Chen");
    const badge = Array.from(panel.querySelectorAll("div")).find(
      (el) =>
        el.className ===
        "mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger",
    );
    expect(badge).toBeDefined();
    expect(badge?.parentElement).toBe(panel);
    expect(badge!.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The confirm face stands without a cross.
    expect(screen.queryByRole("button", { name: catalogText(de, "knowledge.crud.close") })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }));
  });

  it("busy face: the save label swaps to the busy word, cancel and cross are held", async () => {
    const strictPatch = strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, MAYA), {
      params: { path: { entity_id: "e1" } },
      body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
    });
    let resolvePatch: () => void = () => {};
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPatch(path, init);
      return new Promise((resolve) => { resolvePatch = () => resolve(answer); });
    });
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    const busySave = await screen.findByRole("button", { name: catalogText(de, "knowledge.crud.busy") });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(busySave.textContent?.trim()).toBe(catalogText(de, "knowledge.crud.busy"));
    expect((busySave as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: catalogText(de, "knowledge.crud.close") }) as HTMLButtonElement).disabled).toBe(true);
    resolvePatch();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ name: "Maya", type: "character", content: "Leitende Bio-Physikerin." });
    expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });
});

describe("Task 3 sanctioned delta: the footer pairs ride the shared Button at the sm rung", () => {
  // Measured bespoke heights (tokens): text-meta line 0.75rem x 1.42 =
  // 17.04px + py-1.5 12px = 29.04px borderless, +2px border on the
  // bordered door -> footer row 31.04px. Nearest rung sm (h-8 = 32px,
  // ~1px on the row; spec §3(a)) — the identical bespoke pair in
  // GoalSetter rides sm. Labels and gating are unchanged (pinned above
  // and in the family suites); only the door face is the shared one.
  it("form pair: cancel secondary, save primary busy-labelled, both h-8", async () => {
    const strictPatch = strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, MAYA), {
      params: { path: { entity_id: "e1" } },
      body: { name: "Maya", type: "character", content: "Leitende Bio-Physikerin." },
    });
    let resolvePatch: () => void = () => {};
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPatch(path, init);
      return new Promise((resolve) => { resolvePatch = () => resolve(answer); });
    });
    const Harness = harness((close) => <EditEntityDialog entity={MAYA} openerId="opener" onClose={close} />);
    mount(Harness);
    openDialog();
    const cancel = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") });
    const save = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.save") });
    expect(cancel.className).toContain("h-8");
    expect(cancel.className).toContain("border-border");
    expect(cancel.className).toContain("bg-card");
    expect(save.className).toContain("h-8");
    expect(save.className).toContain("bg-primary");
    expect(save.className).toContain("hover:bg-primary/90");
    expect(save.className).not.toContain("opacity-95");
    expect(save.className).not.toContain("py-1.5");
    fireEvent.change(screen.getByLabelText(catalogText(de, "knowledge.crud.nameLabel")), { target: { value: "Maya" } });
    fireEvent.click(save);
    const busySave = await screen.findByRole("button", { name: catalogText(de, "knowledge.crud.busy") });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(busySave.getAttribute("aria-busy")).toBe("true");
    expect(busySave.querySelector(".animate-spin")).not.toBeNull();
    resolvePatch();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ name: "Maya", type: "character", content: "Leitende Bio-Physikerin." });
    expect(((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status).toBe(200);
  });

  it("confirm pair: safe answer primary, destructive answer destructive, both h-8, consequence title kept", () => {
    const Harness = harness((close) => (
      <DeleteEntityDialog entity={MAYA} relationCount={2} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const cancel = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.cancel") });
    const confirm = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") });
    expect(cancel.className).toContain("h-8");
    expect(cancel.className).toContain("bg-primary");
    // The exact shared-Button destructive face at sm (variant + size +
    // the base string; trimmed only for buttonClassName's trailing
    // template space) — a bare "border-danger" substring would also have
    // matched the retired bespoke border-danger/40 door.
    expect(confirm.className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 border border-danger text-danger hover:bg-danger/10 h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    // Maya is a character: the consequence title is the voice-aware note
    // (the branch's delete copy), not the bare entity note.
    expect(confirm.getAttribute("title")).toBe(
      catalogText(de, "knowledge.crud.deleteEntityNoteWithProfile"),
    );
  });
});
