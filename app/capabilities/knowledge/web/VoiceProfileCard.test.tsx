// @vitest-environment jsdom
/**
 * The character voice card (contract 2.3) — the dossier's editable
 * profile over the shared voice-draft hook. The pins: the save is
 * diff-only against the stored baseline (an unchanged field never
 * rides and can never clobber a concurrent edit); a background
 * refetch merges against a dirty draft instead of eating it; a clean
 * card re-seeds; a 404 opens the honest blank whose first save carries
 * only what was typed.
 *
 * The API client is mocked at its module boundary; the query client
 * and the locale catalog are the real ones, so the assertions read the
 * words a writer would see.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity, VoiceProfile } from "@shell/lib/api/client";
import type { MessageKey } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { VoiceProfileCard } from "./VoiceProfileCard";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

const ENTITY: Entity = {
  id: "e1",
  novel_id: "n1",
  scope: "volume",
  name: "Dr. Mira Chen",
  type: "character",
  aliases: [],
  tags: [],
  content: "",
  created_at: "2026-11-18T10:00:00Z",
  updated_at: "2026-11-18T10:00:00Z",
};

let row: VoiceProfile | null;
let expectedPatchBody: Record<string, unknown> | null = null;

function voiceRow(overrides: Partial<VoiceProfile> = {}): VoiceProfile {
  return {
    id: "v1",
    user_id: "u1",
    subject_kind: "character",
    entity_id: "e1",
    novel_id: "n1",
    diction: null,
    syntax_habits: null,
    rhythm_cadence: null,
    speech_habits: null,
    address_forms: null,
    catchphrases: [],
    taboo_words: [],
    example_lines: [],
    want: null,
    need: null,
    lie: null,
    narrative_person: null,
    tense: null,
    pov_habits: null,
    narrator_distance: null,
    origin: "user",
    prompt_key: null,
    prompt_version: null,
    shape_version: "voice-profile/1",
    evidence_span_ids: [],
    analysis_run_id: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

type WireInit = { body?: Record<string, unknown> };

function scriptApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/knowledge/entities/{entity_id}/voice-profile") {
      if (row === null) {
        return reply.get("/api/knowledge/entities/{entity_id}/voice-profile", 404, {
          detail: "voice profile not found",
        });
      }
      return reply.get("/api/knowledge/entities/{entity_id}/voice-profile", 200, row);
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation(async (path: string, init?: WireInit) => {
    if (path !== "/api/knowledge/entities/{entity_id}/voice-profile") {
      throw new Error(`unexpected request: ${path}`);
    }
    if (expectedPatchBody === null) throw new Error(`unexpected PATCH: ${path}`);
    const merged: VoiceProfile = {
      ...(row ?? voiceRow()),
      ...(init?.body as Partial<VoiceProfile>),
      updated_at: "2026-01-02T00:00:00Z",
    };
    const answer = reply.patch("/api/knowledge/entities/{entity_id}/voice-profile", 200, merged);
    const validated = strictReply(answer, {
      params: { path: { entity_id: "e1" } },
      body: expectedPatchBody,
    })(path, init);
    row = merged;
    return validated;
  });
}

function renderCard() {
  render(
    <QueryClientProvider client={queryClient}>
      <VoiceProfileCard entity={ENTITY} />
    </QueryClientProvider>,
  );
}

const voicePatches = () =>
  api.PATCH.mock.calls.filter(([path]) => path === "/api/knowledge/entities/{entity_id}/voice-profile");

function field(labelKey: MessageKey): HTMLInputElement | HTMLTextAreaElement {
  return screen.getByLabelText(catalogText(de, labelKey)) as HTMLInputElement;
}

function saveButton(): HTMLButtonElement {
  return screen.getByTestId("dossier-voice-profile-save") as HTMLButtonElement;
}

beforeEach(() => {
  api.GET.mockReset();
  api.PATCH.mockReset();
  row = null;
  expectedPatchBody = null;
  scriptApi();
  queryClient.clear();
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
});

describe("the character voice card", () => {
  it("the save carries only the changed fields against the stored baseline", async () => {
    row = voiceRow({ want: "Heim", diction: "knapp und klar" });
    expectedPatchBody = { want: "Weg" };
    renderCard();
    await waitFor(() => expect(field("knowledge.voiceProfile.want").value).toBe("Heim"));

    fireEvent.change(field("knowledge.voiceProfile.want"), { target: { value: "Weg" } });
    fireEvent.click(saveButton());

    await waitFor(() => expect(voicePatches().length).toBe(1));
    const [, init] = voicePatches()[0] as [string, WireInit];
    // diction stands stored server-side: absent here, never overwritten
    // by the form's untouched copy.
    expect(init.body).toEqual({ want: "Weg" });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      ((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status,
    ).toBe(200);
    // The saved row re-seeds the form: the save button rests again.
    await waitFor(() => expect(saveButton().disabled).toBe(true));
    expect(field("knowledge.voiceProfile.diction").value).toBe("knapp und klar");
  });

  it("a dirty draft survives a background refetch with a newer row; untouched fields follow", async () => {
    row = voiceRow({ want: "Heim", diction: "Alt" });
    renderCard();
    await waitFor(() => expect(field("knowledge.voiceProfile.want").value).toBe("Heim"));

    fireEvent.change(field("knowledge.voiceProfile.want"), { target: { value: "Entwurf" } });

    row = voiceRow({ want: "Server neu", diction: "Aktualisiert", updated_at: "2026-01-03T00:00:00Z" });
    await queryClient.invalidateQueries({ queryKey: ["knowledge", "voice-profile", "e1"] });

    await waitFor(() =>
      expect(field("knowledge.voiceProfile.diction").value).toBe("Aktualisiert"),
    );
    expect(field("knowledge.voiceProfile.want").value).toBe("Entwurf");
  });

  it("a clean card re-seeds on a background refetch", async () => {
    row = voiceRow({ want: "Heim" });
    renderCard();
    await waitFor(() => expect(field("knowledge.voiceProfile.want").value).toBe("Heim"));

    row = voiceRow({ want: "Aktualisiert", updated_at: "2026-01-03T00:00:00Z" });
    await queryClient.invalidateQueries({ queryKey: ["knowledge", "voice-profile", "e1"] });

    await waitFor(() => expect(field("knowledge.voiceProfile.want").value).toBe("Aktualisiert"));
  });

  it("a 404 opens the honest blank; the first save carries only what was typed", async () => {
    row = null;
    expectedPatchBody = { want: "Heim" };
    renderCard();
    expect(await screen.findByTestId("dossier-voice-profile-save")).toBeTruthy();
    // The 404 settled: the blank stands and its inputs are enabled (they
    // rest while the first read is in flight, as a writer's would).
    await waitFor(() => expect(field("knowledge.voiceProfile.want").disabled).toBe(false));
    expect(field("knowledge.voiceProfile.want").value).toBe("");

    fireEvent.change(field("knowledge.voiceProfile.want"), { target: { value: "Heim" } });
    fireEvent.click(saveButton());

    await waitFor(() => expect(voicePatches().length).toBe(1));
    const [, init] = voicePatches()[0] as [string, WireInit];
    // The untouched blanks ride absent — the server keeps its (empty)
    // stored values instead of receiving explicit clears for fields the
    // writer never touched.
    expect(init.body).toEqual({ want: "Heim" });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      ((await api.PATCH.mock.results[0]!.value) as { response: Response }).response.status,
    ).toBe(200);
  });
});
