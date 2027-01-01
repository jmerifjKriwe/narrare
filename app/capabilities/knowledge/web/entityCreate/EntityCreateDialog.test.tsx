// @vitest-environment jsdom
/**
 * The entity create dialog (W9 Task 11, moved from crudDialogs): the form the
 * graph and the dossiers mount — a name and a type gate the save, a duplicate
 * name is a notice, a relation row the save will drop is counted rather than
 * lost, and the wire's coded refusals keep their code beside the answers.
 * The face speaks du-tone in all three catalogs.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { EntityCreateDialog } from "./EntityCreateDialog";
import type { EntityPrefill } from "../entityCreate";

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

describe("EntityCreateDialog — create by hand", () => {
  const harnessCreate = harness((close) => (
    <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
  ));

  function openCreate() {
    mount(harnessCreate);
    openDialog();
    return screen.getByTestId("entity-create-dialog");
  }

  it("save stays disabled until name and type are set", () => {
    openCreate();
    const save = screen.getByTestId("entity-create-save") as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    expect(save.disabled).toBe(false);
  });

  it("the duplicate-name notice shows and keeps save enabled", () => {
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "  dr. maya chen  " },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "character" } });
    expect(screen.getByTestId("entity-create-duplicate-note").textContent).toContain(
      catalogText(de, "knowledge.create.duplicateNote").slice(0, 20),
    );
    expect((screen.getByTestId("entity-create-save") as HTMLButtonElement).disabled).toBe(false);
  });

  it("an added relation row is sent", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nevada-Trümmerfeld", type: "location" })), {
        body: {
          novel_id: NOVEL_ID,
          name: "Nevada-Trümmerfeld",
          type: "location",
          aliases: [],
          tags: [],
          content: "",
          relations: [{ to_entity_id: "e3", relation_type: "located_in", note: "nördlich" }],
        },
      })(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    fireEvent.change(screen.getByTestId("entity-create-relation-0-entity"), {
      target: { value: "Station 7" },
    });
    fireEvent.change(screen.getByTestId("entity-create-relation-0-label"), {
      target: { value: catalogText(de, "knowledge.relation.located_in") },
    });
    fireEvent.change(screen.getByTestId("entity-create-relation-0-note"), {
      target: { value: "  nördlich  " },
    });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities", {
      body: {
        novel_id: NOVEL_ID,
        name: "Nevada-Trümmerfeld",
        type: "location",
        aliases: [],
        tags: [],
        content: "",
        relations: [
          { to_entity_id: "e3", relation_type: "located_in", note: "nördlich" },
        ],
      },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(201);
  });

  it("the add control stops at twelve rows and names the bound", () => {
    openCreate();
    const add = screen.getByTestId("entity-create-add-relation") as HTMLButtonElement;
    expect(screen.queryByTestId("entity-create-relation-limit-note")).toBeNull();
    for (let index = 0; index < 12; index += 1) fireEvent.click(add);
    expect(screen.getAllByTestId(/entity-create-relation-\d+-entity$/)).toHaveLength(12);
    expect(add.disabled).toBe(true);
    const limitNote = screen.getByTestId("entity-create-relation-limit-note");
    expect(limitNote.textContent).toBe(catalogText(de, "knowledge.create.relationLimit"));
    // The note is readable on its own and describes the control it explains.
    expect(limitNote.id).not.toBe("");
    expect(add.getAttribute("aria-describedby")).toBe(limitNote.id);

    // Removing a row reopens the door.
    fireEvent.click(screen.getAllByLabelText(catalogText(de, "knowledge.create.removeRelation"))[0]!);
    expect(add.disabled).toBe(false);
    expect(screen.queryByTestId("entity-create-relation-limit-note")).toBeNull();
    expect(add.getAttribute("aria-describedby")).toBeNull();
  });

  it("a resolved target without a label says so at its own row, not in the section notice", () => {
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    fireEvent.change(screen.getByTestId("entity-create-relation-0-entity"), {
      target: { value: "Station 7" },
    });
    // The target resolves, so this row is not an unresolved target: the
    // section notice speaks only of those, and this row's own note names the
    // reason it is still left out.
    expect(screen.queryByTestId("entity-create-unresolved-note")).toBeNull();
    const note = screen.getByTestId("entity-create-relation-0-missing-label");
    expect(note.textContent).toBe(catalogText(de, "knowledge.create.missingLabelNote"));
    const label = screen.getByTestId("entity-create-relation-0-label");
    expect(label.getAttribute("aria-invalid")).toBe("true");
    // The marked field points at the note that says why.
    expect(note.id).not.toBe("");
    expect(label.getAttribute("aria-describedby")).toBe(note.id);

    // Filling the label lifts both signals: the row will land.
    fireEvent.change(label, { target: { value: catalogText(de, "knowledge.relation.located_in") } });
    expect(screen.queryByTestId("entity-create-relation-0-missing-label")).toBeNull();
    expect(label.getAttribute("aria-describedby")).toBeNull();
    expect(label.getAttribute("aria-invalid")).toBeNull();
  });

  it("the duplicate-name notice sits directly under the name field", () => {
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Dr. Maya Chen" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "character" } });
    const nameField = screen.getByTestId("entity-create-name").closest("div") as HTMLElement;
    const note = screen.getByTestId("entity-create-duplicate-note");
    const typeField = screen.getByTestId("entity-create-type").closest("div") as HTMLElement;
    expect(nameField.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(note.compareDocumentPosition(typeField) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the fields hold while the save is pending", async () => {
    const strictCreate = strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nevada-Trümmerfeld", type: "location" })), {
      body: {
        novel_id: NOVEL_ID,
        name: "Nevada-Trümmerfeld",
        type: "location",
        aliases: [],
        tags: [],
        content: "",
        relations: [],
      },
    });
    let resolveCreate: () => void = () => {};
    api.POST.mockImplementation((path: string, init?: unknown) => {
      const answer = strictCreate(path, init);
      return new Promise((resolve) => { resolveCreate = () => resolve(answer); });
    });
    openCreate();
    const name = screen.getByTestId("entity-create-name") as HTMLInputElement;
    const type = screen.getByTestId("entity-create-type") as HTMLSelectElement;
    fireEvent.change(name, { target: { value: "Nevada-Trümmerfeld" } });
    fireEvent.change(type, { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.getByTestId("entity-create-save").textContent).toContain(catalogText(de, "knowledge.crud.busy")));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    // The fieldset disables its fields; :disabled sees the ancestor's state.
    expect(name.closest("fieldset")?.disabled).toBe(true);
    expect(name.matches(":disabled")).toBe(true);
    expect(type.matches(":disabled")).toBe(true);
    expect(screen.getByTestId("entity-create-tags").matches(":disabled")).toBe(true);
    resolveCreate();
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toEqual({
      novel_id: NOVEL_ID,
      name: "Nevada-Trümmerfeld",
      type: "location",
      aliases: [],
      tags: [],
      content: "",
      relations: [],
    });
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(201);
  });

  it("a chip draft is committed on blur", () => {
    openCreate();
    const aliases = screen.getByTestId("entity-create-aliases") as HTMLInputElement;
    expect(aliases.className).toContain("min-h-6");
    fireEvent.change(aliases, { target: { value: "  Nevada  " } });
    fireEvent.blur(aliases);
    expect(screen.getByText("Nevada")).toBeTruthy();
    expect(aliases.value).toBe("");
  });

  it("a chip draft the writer never confirmed still rides the save and is capped at 200", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nevada-Trümmerfeld", type: "location" })), {
        body: {
          novel_id: NOVEL_ID,
          name: "Nevada-Trümmerfeld",
          type: "location",
          aliases: [],
          tags: ["Ruine"],
          content: "",
          relations: [],
        },
      })(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    const tags = screen.getByTestId("entity-create-tags") as HTMLInputElement;
    expect(tags.maxLength).toBe(200);
    // No Enter, no blur: only the save flushes this draft.
    fireEvent.change(tags, { target: { value: "  Ruine  " } });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const call = api.POST.mock.calls[0];
    expect(call).toBeDefined();
    expect(call![1].body.tags).toEqual(["Ruine"]);
    expect(call![1].body).toEqual({ novel_id: NOVEL_ID, name: "Nevada-Trümmerfeld", type: "location", aliases: [], tags: ["Ruine"], content: "", relations: [] });
  });

  it("a blank target with a typed label is counted, not dropped silently", () => {
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    const target = screen.getByTestId("entity-create-relation-0-entity");
    fireEvent.change(screen.getByTestId("entity-create-relation-0-label"), {
      target: { value: catalogText(de, "knowledge.relation.located_in") },
    });
    expect(screen.getByTestId("entity-create-unresolved-note").textContent).toBe(
      catalogText(de, "knowledge.create.unresolvedNote"),
    );
    expect(target.getAttribute("aria-invalid")).toBe("true");
    // A blank target's marked field names the same note.
    expect(target.getAttribute("aria-describedby")).toBe(
      screen.getByTestId("entity-create-unresolved-note").id,
    );

    // The target the writer meant lifts both signals.
    fireEvent.change(target, { target: { value: "Station 7" } });
    expect(screen.queryByTestId("entity-create-unresolved-note")).toBeNull();
    expect(target.getAttribute("aria-invalid")).toBeNull();
    expect(target.getAttribute("aria-describedby")).toBeNull();
  });

  it("an HTTP failure without a coded detail speaks the catalog, not the raw message", async () => {
    const expectedBody = {
      novel_id: NOVEL_ID,
      name: "Nevada-Trümmerfeld",
      type: "location",
      aliases: [],
      tags: [],
      content: "",
      relations: [],
    };
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 500, undefined), {
        body: expectedBody,
      })(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "knowledge.create.failedUnexpected"));
    expect(alert.textContent).not.toContain("create refused");
    expect(
      within(alert).getByRole("button", { name: new RegExp(catalogText(de, "knowledge.crud.retry")) }).className,
    ).toContain("min-h-6");
    expect(within(alert).queryByTestId("entity-create-refusal-code")).toBeNull();
    // The refused POST really went out with the full body and landed a 500.
    expect(api.POST.mock.calls[0]![0]).toBe("/api/knowledge/entities");
    expect(api.POST.mock.calls[0]![1].body).toEqual(expectedBody);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(500);
  });

  it("a transport failure speaks the catalog's sentence, never the browser's English", async () => {
    api.POST.mockRejectedValue(new TypeError("Failed to fetch"));
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "knowledge.create.failedTransport"));
    expect(alert.textContent).not.toContain("Failed to fetch");
    // «transport» is a front-end pseudo-code, not a wire code: no chip.
    expect(within(alert).queryByTestId("entity-create-refusal-code")).toBeNull();
    // The fields stand; the dialog is the writer's again.
    expect((screen.getByTestId("entity-create-name") as HTMLInputElement).value).toBe(
      "Nevada-Trümmerfeld",
    );
  });

  it("a coded refusal speaks the catalog and keeps the code chip", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(
        reply.post("/api/knowledge/entities", 422, {
          detail: {
            code: "relation-target-invalid",
            detail: "relation row 0 names an entity outside the novel",
            row: 0,
          },
        }),
        {
          body: {
            novel_id: NOVEL_ID,
            name: "Nevada-Trümmerfeld",
            type: "location",
            relations: [{ to_entity_id: "e3", relation_type: "located_in" }],
          },
        },
      )(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    fireEvent.change(screen.getByTestId("entity-create-relation-0-entity"), {
      target: { value: "Station 7" },
    });
    fireEvent.change(screen.getByTestId("entity-create-relation-0-label"), {
      target: { value: catalogText(de, "knowledge.relation.located_in") },
    });
    fireEvent.click(screen.getByTestId("entity-create-save"));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "knowledge.create.refused.relation-target-invalid"));
    expect(alert.textContent).not.toContain("relation row 0");
    expect(within(alert).getByTestId("entity-create-refusal-code").textContent).toBe(
      "relation-target-invalid",
    );
    // The refused row is the one on screen, and its field describes the alert.
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-invalid"),
    ).toBe("true");
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-describedby"),
    ).toBe(alert.id);
    expect(alert.id).not.toBe("");
    // The answer is kept, the dialog stands.
    expect((screen.getByTestId("entity-create-name") as HTMLInputElement).value).toBe(
      "Nevada-Trümmerfeld",
    );
    expect(screen.getByTestId("entity-create-dialog")).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
  });

  it("a duplicate refusal's sent row maps to the visible row it names", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(
        reply.post("/api/knowledge/entities", 422, {
          detail: { code: "relation-duplicate", detail: "relation row 1 duplicates an earlier relation", row: 1 },
        }),
        {
          body: {
            novel_id: NOVEL_ID,
            name: "Nevada-Trümmerfeld",
            type: "location",
            aliases: [],
            tags: [],
            content: "",
            relations: [
              { to_entity_id: "e3", relation_type: "located_in", note: null },
              { to_entity_id: "e3", relation_type: "located_in", note: null },
            ],
          },
        },
      )(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    // Row 0 stays an untouched add-row: dropped before the wire, so the sent
    // list starts at visible row 1.
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    for (const index of [1, 2]) {
      fireEvent.click(screen.getByTestId("entity-create-add-relation"));
      fireEvent.change(screen.getByTestId(`entity-create-relation-${index}-entity`), {
        target: { value: "Station 7" },
      });
      fireEvent.change(screen.getByTestId(`entity-create-relation-${index}-label`), {
        target: { value: catalogText(de, "knowledge.relation.located_in") },
      });
    }
    fireEvent.click(screen.getByTestId("entity-create-save"));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "knowledge.create.refused.relation-duplicate"));
    expect(alert.textContent).not.toContain("relation row 1");
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);

    // Sent row 1 is visible row 2; the blank row 0 is not the refusal's row.
    expect(
      screen.getByTestId("entity-create-relation-2-entity").closest("[data-refused]"),
    ).not.toBeNull();
    expect(
      screen.getByTestId("entity-create-relation-0-entity").closest("[data-refused]"),
    ).toBeNull();
  });

  it("two rows with one target and a localized label beside its key are both flagged", () => {
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    fireEvent.change(screen.getByTestId("entity-create-relation-0-entity"), {
      target: { value: "Station 7" },
    });
    fireEvent.change(screen.getByTestId("entity-create-relation-0-label"), {
      target: { value: catalogText(de, "knowledge.relation.located_in") },
    });
    fireEvent.click(screen.getByTestId("entity-create-add-relation"));
    fireEvent.change(screen.getByTestId("entity-create-relation-1-entity"), {
      target: { value: "Station 7" },
    });
    fireEvent.change(screen.getByTestId("entity-create-relation-1-label"), {
      target: { value: "located_in" },
    });

    expect(screen.getByTestId("entity-create-relation-duplicate-note").textContent).toBe(
      catalogText(de, "knowledge.create.relationDuplicate"),
    );
    const duplicateNoteId = screen.getByTestId("entity-create-relation-duplicate-note").id;
    expect(duplicateNoteId).not.toBe("");
    for (const index of [0, 1]) {
      expect(
        screen.getByTestId(`entity-create-relation-${index}-entity`).getAttribute("aria-invalid"),
      ).toBe("true");
      expect(
        screen.getByTestId(`entity-create-relation-${index}-entity`).getAttribute("aria-describedby"),
      ).toBe(duplicateNoteId);
      expect(
        screen.getByTestId(`entity-create-relation-${index}-label`).getAttribute("aria-invalid"),
      ).toBe("true");
      expect(
        screen.getByTestId(`entity-create-relation-${index}-label`).getAttribute("aria-describedby"),
      ).toBe(duplicateNoteId);
    }
    // The duplicate is a flag, not a block: the save stays possible.
    expect((screen.getByTestId("entity-create-save") as HTMLButtonElement).disabled).toBe(false);

    // A genuinely different label lifts both flags.
    fireEvent.change(screen.getByTestId("entity-create-relation-1-label"), {
      target: { value: catalogText(de, "knowledge.relation.enemy_of") },
    });
    expect(screen.queryByTestId("entity-create-relation-duplicate-note")).toBeNull();
    for (const index of [0, 1]) {
      expect(
        screen.getByTestId(`entity-create-relation-${index}-entity`).getAttribute("aria-invalid"),
      ).toBeNull();
    }
  });

  it("a refused and duplicated row describes both the duplicate and the failure", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(
        reply.post("/api/knowledge/entities", 422, {
          detail: { code: "relation-duplicate", detail: "relation row 0 duplicates an earlier relation", row: 0 },
        }),
        {
          body: {
            novel_id: NOVEL_ID,
            name: "Nevada-Trümmerfeld",
            type: "location",
            aliases: [],
            tags: [],
            content: "",
            relations: [
              { to_entity_id: "e3", relation_type: "located_in", note: null },
              { to_entity_id: "e3", relation_type: "located_in", note: null },
            ],
          },
        },
      )(path, init),
    );
    openCreate();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nevada-Trümmerfeld" },
    });
    fireEvent.change(screen.getByTestId("entity-create-type"), { target: { value: "location" } });
    // Two sent rows with the same target and label: both carry the duplicate
    // note, and the server's refusal names the first of them.
    for (const index of [0, 1]) {
      fireEvent.click(screen.getByTestId("entity-create-add-relation"));
      fireEvent.change(screen.getByTestId(`entity-create-relation-${index}-entity`), {
        target: { value: "Station 7" },
      });
      fireEvent.change(screen.getByTestId(`entity-create-relation-${index}-label`), {
        target: { value: catalogText(de, "knowledge.relation.located_in") },
      });
    }
    fireEvent.click(screen.getByTestId("entity-create-save"));
    const alert = await screen.findByRole("alert");

    const duplicateNoteId = screen.getByTestId("entity-create-relation-duplicate-note").id;
    expect(duplicateNoteId).not.toBe("");
    expect(alert.id).not.toBe("");
    // The joined value names both reasons, in the order they are drawn.
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-describedby"),
    ).toBe(`${duplicateNoteId} ${alert.id}`);
    expect(
      screen.getByTestId("entity-create-relation-0-label").getAttribute("aria-describedby"),
    ).toBe(`${duplicateNoteId} ${alert.id}`);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(422);
  });

  it("the dialog's own close control clears the 24 px hit area floor", () => {
    openCreate();
    const close = screen.getByRole("button", { name: catalogText(de, "knowledge.crud.close") });

    // jsdom lays nothing out: the box is the class contract, as the toast's
    // own test reads it (WCAG 2.2 2.5.8).
    expect(close.className.split(/\s+/)).toEqual(
      expect.arrayContaining(["h-6", "w-6", "items-center", "justify-center"]),
    );
    // The glyph stays 14 px; only the hit area grew.
    const icon = close.querySelector("svg");
    expect(icon?.getAttribute("width")).toBe("14");
    expect(icon?.getAttribute("height")).toBe("14");
  });

  it("a chip's remove control clears the 24 px hit area floor", () => {
    openCreate();
    const aliases = screen.getByTestId("entity-create-aliases") as HTMLInputElement;
    fireEvent.change(aliases, { target: { value: "Nevada" } });
    fireEvent.keyDown(aliases, { key: "Enter" });
    const remove = screen.getByRole("button", {
      name: `${catalogText(de, "knowledge.create.removeChip")}: Nevada`,
    });

    expect(remove.className.split(/\s+/)).toEqual(
      expect.arrayContaining(["h-6", "w-6", "items-center", "justify-center"]),
    );
    // The glyph stays 10 px; only the hit area grew.
    const icon = remove.querySelector("svg");
    expect(icon?.getAttribute("width")).toBe("10");
    expect(icon?.getAttribute("height")).toBe("10");
  });

  it("«Beziehung hinzufügen» clears the 24 px hit area floor", () => {
    openCreate();
    const add = screen.getByTestId("entity-create-add-relation");

    expect(add.className.split(/\s+/)).toEqual(
      expect.arrayContaining(["min-h-6", "items-center"]),
    );
    // The glyph stays 14 px; the box around the text line does not.
    const icon = add.querySelector("svg");
    expect(icon?.getAttribute("width")).toBe("14");
    expect(icon?.getAttribute("height")).toBe("14");
  });
});

const INTERVIEW_PREFILL: EntityPrefill = {
  name: "Resonanz-Transponder LC-89",
  type: "object",
  aliases: ["LC-89", "Transponder"],
  tags: ["Technologie", "Relikt"],
  content: "Verschlossenes Prototyp-Subraumrelais.",
  suggested: { aliases: ["Transponder"], tags: ["Technologie"], content: true },
  relations: [
    { target: "Station 7", relation_type: "related_to", note: "dort gefunden", suggested: true },
  ],
};

describe("EntityCreateDialog — from the interview", () => {
  function harnessInterview(prefill: EntityPrefill, entities: readonly Entity[] = ENTITIES) {
    return harness((close) => (
      <EntityCreateDialog
        novelId={NOVEL_ID}
        entities={entities}
        openerId="opener"
        onClose={close}
        source="interview"
        prefill={prefill}
      />
    ));
  }

  function openInterview(prefill: EntityPrefill, entities: readonly Entity[] = ENTITIES) {
    mount(harnessInterview(prefill, entities));
    openDialog();
    return screen.getByTestId("entity-create-dialog");
  }

  it("a re-render with another prefill changes neither the values nor the marks", () => {
    const other: EntityPrefill = {
      name: "Anderes Relais",
      type: "object",
      aliases: ["B-Alpha"],
      tags: ["B-Tag"],
      content: "Ein andere Entwurf.",
      suggested: { aliases: ["B-Alpha"], tags: ["B-Tag"], content: false },
      relations: [{ target: "Nebel", relation_type: "related_to", suggested: false }],
    };
    const view = render(
      <QueryClientProvider client={queryClient}>
        <EntityCreateDialog
          novelId={NOVEL_ID}
          entities={ENTITIES}
          openerId="opener"
          onClose={() => {}}
          source="interview"
          prefill={INTERVIEW_PREFILL}
        />
      </QueryClientProvider>,
    );
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <EntityCreateDialog
          novelId={NOVEL_ID}
          entities={ENTITIES}
          openerId="opener"
          onClose={() => {}}
          source="interview"
          prefill={other}
        />
      </QueryClientProvider>,
    );

    // The door's own starting state is frozen: the second prefill never
    // reaches a mounted form, so its values and its suggested marks stand.
    expect((screen.getByTestId("entity-create-name") as HTMLInputElement).value).toBe(
      "Resonanz-Transponder LC-89",
    );
    expect((screen.getByTestId("entity-create-content") as HTMLTextAreaElement).value).toBe(
      "Verschlossenes Prototyp-Subraumrelais.",
    );
    expect(screen.getByText("Transponder")).toBeTruthy();
    expect(screen.queryByText("B-Alpha")).toBeNull();
    const aliasChip = screen.getByText("Transponder").closest("span") as HTMLElement;
    expect(within(aliasChip).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();
    const description = screen.getByText(catalogText(de, "knowledge.create.descriptionLabel"));
    expect(within(description).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();
    expect(screen.getByTestId("entity-create-relation-0-suggested")).toBeTruthy();
  });

  it("suggested parts are marked", () => {
    openInterview(INTERVIEW_PREFILL);

    expect(screen.getByText(catalogText(de, "knowledge.create.sourceInterview"))).toBeTruthy();
    // The type is a locked chip, not a select.
    expect(screen.queryByTestId("entity-create-type")).toBeNull();
    const locked = screen.getByTestId("entity-create-type-locked");
    expect(locked.textContent).toContain(catalogText(de, "knowledge.type.object"));
    expect(locked.textContent).toContain(catalogText(de, "knowledge.create.locked"));
    expect(locked.querySelector("svg")).not.toBeNull();

    const aliasChip = screen.getByText("Transponder").closest("span") as HTMLElement;
    expect(within(aliasChip).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();
    const ownAlias = screen.getByText("LC-89").closest("span") as HTMLElement;
    expect(within(ownAlias).queryByText(catalogText(de, "knowledge.interview.suggested"))).toBeNull();

    const tagChip = screen.getByText("Technologie").closest("span") as HTMLElement;
    expect(within(tagChip).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();
    const ownTag = screen.getByText("Relikt").closest("span") as HTMLElement;
    expect(within(ownTag).queryByText(catalogText(de, "knowledge.interview.suggested"))).toBeNull();

    const description = screen.getByText(catalogText(de, "knowledge.create.descriptionLabel"));
    expect(within(description).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();

    // The proposed row carries the spark before its entity name, with the
    // mark's text alternative (the icon itself stays decorative).
    const spark = screen.getByTestId("entity-create-relation-0-suggested");
    expect(within(spark).getByText(catalogText(de, "knowledge.interview.suggested"))).toBeTruthy();
    expect(spark.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(
      (screen.getByTestId("entity-create-relation-0-entity") as HTMLInputElement).value,
    ).toBe("Station 7");
  });

  it("save sends the locked type and the suggested parts", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(
        reply.post(
          "/api/knowledge/entities",
          201,
          entityRow({ id: "e9", name: "Resonanz-Transponder LC-89", type: "object" }),
        ),
        {
          body: {
            novel_id: NOVEL_ID,
            name: "Resonanz-Transponder LC-89",
            type: "object",
            aliases: ["LC-89", "Transponder"],
            tags: ["Technologie", "Relikt"],
            content: "Verschlossenes Prototyp-Subraumrelais.",
            relations: [{ to_entity_id: "e3", relation_type: "related_to", note: "dort gefunden" }],
          },
        },
      )(path, init),
    );
    openInterview(INTERVIEW_PREFILL);
    expect(screen.getByTestId("entity-create-save").textContent).toContain(
      catalogText(de, "knowledge.create.save"),
    );
    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const call = api.POST.mock.calls[0];
    expect(call).toBeDefined();
    expect(call![1].body).toEqual({
      novel_id: NOVEL_ID,
      name: "Resonanz-Transponder LC-89",
      type: "object",
      aliases: ["LC-89", "Transponder"],
      tags: ["Technologie", "Relikt"],
      content: "Verschlossenes Prototyp-Subraumrelais.",
      relations: [
        { to_entity_id: "e3", relation_type: "related_to", note: "dort gefunden" },
      ],
    });
  });

  it("a target naming one row and aliasing another stays unresolved until the writer picks", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "LC-89", type: "object" })), {
        body: {
          novel_id: NOVEL_ID,
          name: "LC-89",
          type: "object",
          aliases: [],
          tags: [],
          content: "",
          relations: [{ to_entity_id: "e5", relation_type: "related_to", note: null }],
        },
      })(path, init),
    );
    // The browser leg's collision shape: «Kavic» names the location and is
    // Mira's alias, so the typed word resolves to both rows.
    const KAVIC = entityRow({ id: "e5", name: "Kavic", type: "location" });
    const MIRA = entityRow({ id: "e6", name: "Mira", aliases: ["Kavic"] });
    openInterview(
      {
        name: "LC-89",
        type: "object",
        relations: [{ target: "Kavic", relation_type: "related_to", suggested: true }],
      },
      [KAVIC, MIRA],
    );

    const many = screen.getByTestId("entity-create-relation-0-many");
    expect(many.textContent).toContain(catalogText(de, "knowledge.create.multipleMatches"));
    expect(within(many).getByText("Kavic")).toBeTruthy();
    expect(within(many).getByText("Mira")).toBeTruthy();
    // Before the pick the row is unresolved: the save would drop it.
    expect(screen.getByTestId("entity-create-unresolved-note")).toBeTruthy();
    // The field names the choices panel that explains it.
    const target = screen.getByTestId("entity-create-relation-0-entity");
    expect(many.id).not.toBe("");
    expect(target.getAttribute("aria-describedby")?.split(" ")).toContain(many.id);

    fireEvent.click(screen.getByTestId("entity-create-relation-0-choice-e5"));
    expect(screen.queryByTestId("entity-create-relation-0-many")).toBeNull();
    expect((target as HTMLInputElement).value).toBe("Kavic");
    // The pick is the row's answer even though the word still names two rows;
    // without it the save would drop the relation instead of placing this one.
    expect(screen.queryByTestId("entity-create-unresolved-note")).toBeNull();

    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const call = api.POST.mock.calls[0];
    expect(call).toBeDefined();
    expect(call![1].body.relations).toEqual([
      { to_entity_id: "e5", relation_type: "related_to", note: null },
    ]);
    expect(call![1].body).toEqual({ novel_id: NOVEL_ID, name: "LC-89", type: "object", aliases: [], tags: [], content: "", relations: [{ to_entity_id: "e5", relation_type: "related_to", note: null }] });
  });

  it("unresolved rows are counted and left out", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "LC-89", type: "object" })), {
        body: {
          novel_id: NOVEL_ID,
          name: "LC-89",
          type: "object",
          aliases: [],
          tags: [],
          content: "",
          relations: [{ to_entity_id: "e3", relation_type: "related_to", note: null }],
        },
      })(path, init),
    );
    openInterview({
      name: "LC-89",
      type: "object",
      relations: [
        { target: "Nebel", relation_type: "related_to", suggested: false },
        { target: "Station 7", relation_type: "related_to", suggested: false },
      ],
    });

    expect(screen.getByTestId("entity-create-relation-0-no-match").textContent).toBe(
      catalogText(de, "knowledge.create.noMatch"),
    );
    expect(screen.getByTestId("entity-create-unresolved-note").textContent).toBe(
      catalogText(de, "knowledge.create.unresolvedNote"),
    );
    // The field names the per-row «Kein Treffer» sentence, not only the
    // section note that counts it.
    const noMatch = screen.getByTestId("entity-create-relation-0-no-match");
    expect(noMatch.id).not.toBe("");
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-describedby")?.split(" "),
    ).toContain(noMatch.id);
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-invalid"),
    ).toBe("true");
    // Neither row has a missing label, so no per-row label note appears.
    expect(screen.queryByTestId("entity-create-relation-0-missing-label")).toBeNull();
    expect(screen.queryByTestId("entity-create-relation-1-missing-label")).toBeNull();

    fireEvent.click(screen.getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const call = api.POST.mock.calls[0];
    expect(call).toBeDefined();
    expect(call![1].body.relations).toEqual([
      { to_entity_id: "e3", relation_type: "related_to", note: null },
    ]);
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(201);
  });

  it("an unloaded roster shows no outcome and keeps the save closed", () => {
    const prefill: EntityPrefill = {
      name: "LC-89",
      type: "object",
      relations: [{ target: "Station 7", relation_type: "related_to", suggested: false }],
    };
    function RosterHarness({ settled }: { settled: boolean }) {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button id="opener" type="button" onClick={() => setOpen(true)}>
            opener
          </button>
          {open && (
            <EntityCreateDialog
              novelId={NOVEL_ID}
              // The production wiring is `entities.data ?? []`: while the
              // query is pending the roster is empty, so the empty list is the
              // pending case's real input — a populated one would keep the
              // «Kein Treffer» assertion true without the suppression.
              entities={settled ? ENTITIES : []}
              openerId="opener"
              onClose={() => setOpen(false)}
              source="interview"
              prefill={prefill}
              rosterSettled={settled}
            />
          )}
        </>
      );
    }
    const tree = (settled: boolean) => (
      <QueryClientProvider client={queryClient}>
        <RosterHarness settled={settled} />
      </QueryClientProvider>
    );
    const view = render(tree(false));
    openDialog();

    // The roster is still loading: no verdict on any proposed row, no drop,
    // and the save waits for the rows the outcome depends on.
    expect(screen.queryByTestId("entity-create-relation-0-no-match")).toBeNull();
    expect(screen.queryByTestId("entity-create-unresolved-note")).toBeNull();
    expect(
      screen.getByTestId("entity-create-relation-0-entity").getAttribute("aria-invalid"),
    ).toBeNull();
    expect((screen.getByTestId("entity-create-save") as HTMLButtonElement).disabled).toBe(true);

    view.rerender(tree(true));
    // Settled: the row resolves, so its outcome and the save return.
    expect(screen.queryByTestId("entity-create-relation-0-no-match")).toBeNull();
    expect((screen.getByTestId("entity-create-save") as HTMLButtonElement).disabled).toBe(false);
  });

  it("an untouched prefilled dialog closes on Escape; the first edit holds it", () => {
    mount(harnessInterview(INTERVIEW_PREFILL));
    openDialog();
    expect(screen.getByTestId("entity-create-dialog")).toBeTruthy();

    // The prefill is the door's starting state, not a change of its own.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("entity-create-dialog")).toBeNull();

    openDialog();
    const name = screen.getByTestId("entity-create-name") as HTMLInputElement;
    fireEvent.change(name, { target: { value: `${name.value} II` } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByTestId("entity-create-dialog")).toBeTruthy();
    // «Abbrechen» remains the explicit way out of a changed draft.
    fireEvent.click(screen.getByTestId("entity-create-cancel"));
    expect(screen.queryByTestId("entity-create-dialog")).toBeNull();
  });

  it("an untouched hand-made dialog closes on Escape; the first edit holds it", () => {
    const harnessManual = harness((close) => (
      <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(harnessManual);
    openDialog();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("entity-create-dialog")).toBeNull();

    openDialog();
    fireEvent.change(screen.getByTestId("entity-create-name"), {
      target: { value: "Nebelhaus" },
    });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByTestId("entity-create-dialog")).toBeTruthy();
  });
});

describe("Task 7: the create dialog's fields ride the shared control face (D8)", () => {
  it("name, type and description carry the shared face and height", () => {
    const Harness = harness((close) => (
      <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    for (const control of [
      screen.getByTestId("entity-create-name"),
      screen.getByTestId("entity-create-type"),
      screen.getByTestId("entity-create-content"),
    ]) {
      expect(control.className).toContain("rounded-[var(--radius-control)]");
      expect(control.className).toContain("bg-surface-container-lowest");
      expect(control.className).toContain("focus-visible:ring-2");
    }
    expect(screen.getByTestId("entity-create-name").className).toContain("h-9");
    expect(screen.getByTestId("entity-create-type").className).toContain("h-9");
    expect(screen.getByTestId("entity-create-content").className).toContain("min-h-9");
    // The save door names its transitioned properties (#1388).
    expect(screen.getByTestId("entity-create-save").className).not.toContain("transition-all");
  });

  it("the chip fields describe their hint", () => {
    const Harness = harness((close) => (
      <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const aliases = screen.getByTestId("entity-create-aliases") as HTMLInputElement;
    const describedBy = aliases.getAttribute("aria-describedby") ?? "";
    expect(describedBy).not.toBe("");
    expect(document.getElementById(describedBy.split(" ")[0]!)?.textContent).toContain(
      catalogText(de, "knowledge.create.addHint"),
    );
  });
});

describe("Task 3 pins: the create dialog's shared-Dialog face (the filmed face)", () => {
  // Literal class contracts, independent of the implementation consts:
  // the entity-interview film shows this dialog, so its panel, heading,
  // badge and cross must come through the shared Dialog class-identical.
  const CREATE_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-xl space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]";
  const SCRIM_PIN =
    "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]";
  const BADGE_PIN =
    "shrink-0 rounded-[var(--radius-sm)] bg-surface-container-high px-2 py-0.5 text-meta font-medium text-foreground";
  const CROSS_PIN =
    "flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

  it("manual face: exact panel/scrim, serif heading, source badge beside it, one cross held while dirty, landing on the name", () => {
    const Harness = harness((close) => (
      <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const panel = screen.getByTestId("entity-create-dialog");
    expect(panel.className).toBe(CREATE_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim").className).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "knowledge.create.title") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    const badge = screen.getByText(catalogText(de, "knowledge.create.manualBadge"));
    expect(badge.className).toBe(BADGE_PIN);
    // Beside placement: badge and heading share one flex group.
    expect(badge.parentElement).toBe(heading.parentElement);
    expect(heading.parentElement?.className).toBe("flex min-w-0 items-center gap-2");
    expect(document.activeElement).toBe(screen.getByTestId("entity-create-name"));
    const crosses = screen.getAllByRole("button", { name: catalogText(de, "knowledge.crud.close") });
    expect(crosses).toHaveLength(1);
    const cross = crosses[0] as HTMLButtonElement;
    expect(cross.disabled).toBe(false);
    expect(cross.className.trim()).toBe(CROSS_PIN);
    fireEvent.change(screen.getByTestId("entity-create-name"), { target: { value: "Nevada" } });
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(`${CROSS_PIN} cursor-not-allowed opacity-50`);
    expect(screen.getAllByRole("button", { name: catalogText(de, "knowledge.crud.close") })).toHaveLength(1);
  });

  it("interview face: the interview badge stands beside the heading and the untouched prefill leaves the cross enabled", () => {
    const Harness = harness((close) => (
      <EntityCreateDialog
        novelId={NOVEL_ID}
        entities={ENTITIES}
        openerId="opener"
        onClose={close}
        source="interview"
        prefill={INTERVIEW_PREFILL}
      />
    ));
    mount(Harness);
    openDialog();
    const heading = screen.getByRole("heading", { name: catalogText(de, "knowledge.create.title") });
    const badge = screen.getByText(catalogText(de, "knowledge.create.sourceInterview"));
    expect(badge.className).toBe(BADGE_PIN);
    expect(badge.parentElement).toBe(heading.parentElement);
    expect((screen.getByRole("button", { name: catalogText(de, "knowledge.crud.close") }) as HTMLButtonElement).disabled).toBe(false);
  });
});

describe("Task 3 sanctioned delta: the create footer pair rides the shared Button at the sm rung", () => {
  // Same measurement as the CRUD footers (see crudDialogs pins): bespoke
  // row 31.04px -> sm 32px. The filmed face otherwise stays identical.
  it("cancel secondary and save primary, both h-8, exact labels and gating", () => {
    const Harness = harness((close) => (
      <EntityCreateDialog novelId={NOVEL_ID} entities={ENTITIES} openerId="opener" onClose={close} />
    ));
    mount(Harness);
    openDialog();
    const cancel = screen.getByTestId("entity-create-cancel");
    const save = screen.getByTestId("entity-create-save");
    expect(cancel.className).toContain("h-8");
    expect(cancel.className).toContain("border-border");
    expect(cancel.className).toContain("bg-card");
    expect(cancel.textContent?.trim()).toBe(catalogText(de, "knowledge.crud.cancel"));
    expect(save.className).toContain("h-8");
    expect(save.className).toContain("bg-primary");
    expect(save.className).toContain("hover:bg-primary/90");
    expect(save.className).not.toContain("py-1.5");
    expect(save.textContent?.trim()).toBe(catalogText(de, "knowledge.create.save"));
    expect((save as HTMLButtonElement).disabled).toBe(true);
  });
});
