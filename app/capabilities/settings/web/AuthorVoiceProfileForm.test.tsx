// @vitest-environment jsdom
/**
 * The Stimmprofil section (contract 2.3, Task 3) — the settings surface's
 * third dirty form. The pins: a 404 opens the honest blank form (no row, no
 * invented content); a stored row renders its answers per scope; the scope
 * picker addresses the row being edited (a book without an override opens
 * on the resolved default, its badge naming the book); the save is
 * diff-only at the addressed scope; discard restores the baseline.
 *
 * The API client is mocked at its module boundary; the query client and the
 * locale catalog are the real ones, so the assertions read the words a
 * writer would see.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

// Pass-through wrapper around the real hook: a test can force `seeded` to
// false or true while the hook's own query/seed lifecycle stays genuine.
const voiceDraftOverride = vi.hoisted(() => ({ seeded: null as boolean | null }));

vi.mock("@shell/lib/voiceDraft", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/voiceDraft")>();
  return {
    ...actual,
    useVoiceDraft: <Row, F extends Record<string, string>>(
      config: Parameters<typeof actual.useVoiceDraft<Row, F>>[0],
    ) => {
      const draft = actual.useVoiceDraft(config);
      return voiceDraftOverride.seeded === null
        ? draft
        : { ...draft, seeded: voiceDraftOverride.seeded };
    },
  };
});

import type { AuthorVoiceProfile } from "@shell/lib/api/client";
import type { MessageKey } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";
import { novel } from "@shell/lib/test/fixtures";

import { AuthorVoiceProfileForm } from "./AuthorVoiceProfileForm";

const api = apiMock();

// Four seconds, under vitest's five: a wait whose condition never arrives
// reports its own last assertion instead of a bare test timeout. The waits
// here stay far below it: tests measured in this file took up to 337 ms (a
// cold first test in an idle run), 299 ms for the per-book save test under
// coverage with three busy cores beside it.
configure({ asyncUtilTimeout: 4000 });

const BOOK_ID = "22222222-2222-4222-8222-222222222222";

let defaultRow: AuthorVoiceProfile | null;
let novelRow: AuthorVoiceProfile | null;
let novelsList: ReturnType<typeof novel>[];
let profileStatus = 200;
let novelsStatus = 200;

function voiceRow(overrides: Partial<AuthorVoiceProfile> = {}): AuthorVoiceProfile {
  return {
    id: "33333333-3333-4333-8333-333333333333",
    user_id: "11111111-1111-4111-8111-111111111111",
    subject_kind: "author",
    entity_id: null,
    novel_id: null,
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

type WireInit = {
  params?: { query?: { novel_id?: string } };
  body?: Record<string, unknown>;
};

function scriptApi() {
  api.GET.mockImplementation(async (path: string, init?: WireInit) => {
    if (path === "/api/writing/novels") {
      if (novelsStatus !== 200) {
        return reply.get("/api/writing/novels", 422, {
          detail: [{ loc: ["query"], msg: "boom", type: "value_error" }],
        });
      }
      return reply.get("/api/writing/novels", 200, novelsList);
    }
    if (path === "/api/settings/voice-profile") {
      if (profileStatus !== 200) {
        return reply.get("/api/settings/voice-profile", 500, undefined);
      }
      const novelId = init?.params?.query?.novel_id;
      const row = novelId !== undefined ? (novelRow ?? defaultRow) : defaultRow;
      if (row === null) {
        return reply.get("/api/settings/voice-profile", 404, { detail: "voice profile not found" });
      }
      return reply.get("/api/settings/voice-profile", 200, row);
    }
    throw new Error(`unexpected request: ${path}`);
  });
  api.PATCH.mockImplementation((path: string, init?: WireInit) => {
    if (path !== "/api/settings/voice-profile") throw new Error(`unexpected request: ${path}`);
    const novelId = init?.params?.query?.novel_id ?? null;
    // Copy-on-first-write (F2): a novel row created when none stands seeds
    // from the default row; the carried body merges over the seed below.
    const current =
      novelId !== null
        ? (novelRow ??
          (defaultRow !== null
            ? { ...defaultRow, novel_id: novelId }
            : voiceRow({ novel_id: novelId })))
        : (defaultRow ?? voiceRow());
    const merged: AuthorVoiceProfile = {
      ...current,
      ...(init?.body as Partial<AuthorVoiceProfile>),
      novel_id: novelId,
      updated_at: "2026-01-02T00:00:00Z",
    };
    const expectedBody =
      novelId !== null
        ? { tense: "Präsens" }
        : init?.body?.catchphrases !== undefined
          ? { diction: "Nuanciert", catchphrases: ["Hör zu.", "Komm her."] }
          : { diction: "Entwurf" };
    const answer = reply.patch("/api/settings/voice-profile", 200, merged);
    const validated = strictReply(answer, {
      ...(novelId !== null ? { params: { query: { novel_id: BOOK_ID } } } : {}),
      body: expectedBody,
    })(path, init);
    if (novelId !== null) novelRow = merged;
    else defaultRow = merged;
    return validated;
  });
}

function renderForm() {
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthorVoiceProfileForm />
    </QueryClientProvider>,
  );
}

const voicePatches = () => api.PATCH.mock.calls.filter(([path]) => path === "/api/settings/voice-profile");

function field(labelKey: MessageKey): HTMLInputElement | HTMLTextAreaElement {
  return screen.getByLabelText(catalogText(de, labelKey)) as HTMLInputElement;
}

function scopeSelect(): HTMLSelectElement {
  return screen.getByLabelText(catalogText(de, "settings.voice.scope.label")) as HTMLSelectElement;
}

function saveButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: catalogText(de, "settings.voice.save") }) as HTMLButtonElement;
}

beforeEach(() => {
  api.GET.mockReset();
  api.PATCH.mockReset();
  defaultRow = null;
  novelRow = null;
  novelsList = [novel({ id: BOOK_ID, title: "Dead Signal" })];
  profileStatus = 200;
  novelsStatus = 200;
  voiceDraftOverride.seeded = null;
  scriptApi();
  queryClient.clear();
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  voiceDraftOverride.seeded = null;
  vi.clearAllMocks();
  applyLocale(null);
});

describe("the Stimmprofil section", () => {
  it("renders the blank form on a 404 — empty means empty, no invented content", async () => {
    renderForm();
    expect(
      await screen.findByRole("heading", { name: catalogText(de, "settings.voice.heading") }),
    ).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.voice.sub"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.voice.core.heading"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.voice.narrative.heading"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "settings.voice.scope.helper"))).toBeTruthy();
    for (const key of [
      "settings.voice.core.diction",
      "settings.voice.core.syntaxHabits",
      "settings.voice.core.rhythmCadence",
      "settings.voice.core.speechHabits",
      "settings.voice.core.addressForms",
      "settings.voice.core.catchphrases",
      "settings.voice.core.tabooWords",
      "settings.voice.core.exampleLines",
      "settings.voice.narrative.narrativePerson",
      "settings.voice.narrative.tense",
      "settings.voice.narrative.povHabits",
      "settings.voice.narrative.narratorDistance",
    ] as const) {
      expect(field(key).value).toBe("");
    }
    expect(screen.getAllByText(catalogText(de, "settings.voice.core.onePerLine"))).toHaveLength(3);
    expect(screen.queryByText(catalogText(de, "settings.voice.dirty"))).toBeNull();
    expect(saveButton().disabled).toBe(true);
    expect(scopeSelect().value).toBe("");
  });

  it("renders the stored default row's answers", async () => {
    defaultRow = voiceRow({
      diction: "knapp und klar",
      tense: "Präsens",
      catchphrases: ["Hör zu.", "Komm her."],
    });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("knapp und klar"));
    expect(field("settings.voice.narrative.tense").value).toBe("Präsens");
    expect(field("settings.voice.core.catchphrases").value).toBe("Hör zu.\nKomm her.");
    expect(saveButton().disabled).toBe(true);
  });

  it("the scope picker addresses the edited row: override for its book, default elsewhere", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    novelRow = voiceRow({ id: "44444444-4444-4444-8444-444444444444", novel_id: BOOK_ID, diction: "Nur dieses Buch" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));

    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Nur dieses Buch"));
    // The second "Dead Signal" is the scope badge naming the edited book
    // (the first is the picker's option).
    expect(screen.getAllByText("Dead Signal").length).toBeGreaterThanOrEqual(2);

    fireEvent.change(scopeSelect(), { target: { value: "" } });
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
  });

  it("a book without an override opens on the resolved default row", async () => {
    defaultRow = voiceRow({ diction: "Standard", tense: "Präteritum" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    // The addressed scope and its editable form, never the value alone: the
    // default row carries it too (see the per-book save test below).
    await waitFor(() => {
      expect(scopeSelect().value).toBe(BOOK_ID);
      expect(field("settings.voice.core.diction").disabled).toBe(false);
      expect(field("settings.voice.core.diction").value).toBe("Standard");
    });
    expect(screen.getAllByText("Dead Signal").length).toBeGreaterThanOrEqual(2);
  });

  it("the save carries only the dirtied fields at the default scope", async () => {
    defaultRow = voiceRow({ diction: "Standard", tense: "Präsens" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));

    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Nuanciert" } });
    fireEvent.change(field("settings.voice.core.catchphrases"), {
      target: { value: "Hör zu.\n\nHör zu.\nKomm her." },
    });
    expect(screen.getByText(catalogText(de, "settings.voice.dirty"))).toBeTruthy();
    // While dirty the scope picker rests: discard first, explicitly.
    expect(scopeSelect().disabled).toBe(true);

    fireEvent.click(saveButton());
    await waitFor(() => expect(voicePatches().length).toBe(1));
    const [, init] = voicePatches()[0] as [string, WireInit];
    expect(init.params).toBeUndefined();
    expect(init.body).toEqual({ diction: "Nuanciert", catchphrases: ["Hör zu.", "Komm her."] });
    expect(screen.queryByText(catalogText(de, "settings.voice.dirty"))).toBeNull();
    expect(field("settings.voice.core.catchphrases").value).toBe("Hör zu.\nKomm her.");
  });

  it("a per-book save addresses that book's scope with only its dirtied field", async () => {
    defaultRow = voiceRow({ diction: "Standard", tense: "Präteritum", catchphrases: ["Hör zu."] });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    // The default row carries this tense too, but a scope switch blanks the
    // form and the controls stay disabled until the addressed scope is
    // seeded. Wait for the addressed scope and its editable form, never for
    // the value alone.
    await waitFor(() => {
      expect(scopeSelect().value).toBe(BOOK_ID);
      expect(field("settings.voice.narrative.tense").disabled).toBe(false);
      expect(field("settings.voice.narrative.tense").value).toBe("Präteritum");
    });

    fireEvent.change(field("settings.voice.narrative.tense"), { target: { value: "Präsens" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(voicePatches().length).toBe(1));
    const [, init] = voicePatches()[0] as [string, WireInit];
    expect(init.params).toEqual({ query: { novel_id: BOOK_ID } });
    expect(init.body).toEqual({ tense: "Präsens" });
    // Post-save reload (onSettled re-asks the scope): the saved row stands in
    // the form, and the fields seeded from the default survive the tense-only
    // book save, never blanked. While the mutation is pending the button wears
    // settings.saving, so saveButton() throws and the wait keeps retrying; once
    // it is back, `disabled` reads true here only because the form is no longer
    // dirty — this scope is loaded, readable and available, so the button's
    // other causes (loading, a failed read, an unavailable book, an unseeded
    // scope) are ruled out.
    await waitFor(() => {
      expect(saveButton().disabled).toBe(true);
      expect(field("settings.voice.narrative.tense").value).toBe("Präsens");
    });
    expect(field("settings.voice.core.diction").value).toBe("Standard");
    expect(field("settings.voice.core.catchphrases").value).toBe("Hör zu.");
  });

  it("discard restores the baseline and frees the scope picker; a pristine save asks nothing", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));

    fireEvent.submit(screen.getByRole("form", { name: catalogText(de, "settings.voice.heading") }));
    expect(voicePatches().length).toBe(0);

    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Entwurf" } });
    expect(screen.getByText(catalogText(de, "settings.voice.dirty"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }));
    expect(field("settings.voice.core.diction").value).toBe("Standard");
    expect(screen.queryByText(catalogText(de, "settings.voice.dirty"))).toBeNull();
    expect(scopeSelect().disabled).toBe(false);
    expect(saveButton().disabled).toBe(true);
  });
  it("a dirty draft survives a background refetch with a newer row; untouched fields follow, the baseline advances", async () => {
    defaultRow = voiceRow({ diction: "Standard", tense: "Präsens" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));

    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Entwurf" } });
    expect(screen.getByText(catalogText(de, "settings.voice.dirty"))).toBeTruthy();

    // Another tab saved meanwhile: the refetch brings a newer row whose
    // diction differs from both the old baseline and the draft.
    defaultRow = voiceRow({
      diction: "Server neu",
      tense: "Präteritum",
      updated_at: "2026-01-03T00:00:00Z",
    });
    await queryClient.invalidateQueries({ queryKey: ["author-voice-profile", "default"] });

    // The draft stands; the untouched tense followed the server.
    await waitFor(() => expect(field("settings.voice.narrative.tense").value).toBe("Präteritum"));
    expect(field("settings.voice.core.diction").value).toBe("Entwurf");

    // The baseline advanced to the new row: the save carries only the draft.
    fireEvent.click(saveButton());
    await waitFor(() => expect(voicePatches().length).toBe(1));
    const [, init] = voicePatches()[0] as [string, WireInit];
    expect(init.body).toEqual({ diction: "Entwurf" });
  });

  it("a clean form re-seeds on a background refetch", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));

    defaultRow = voiceRow({
      diction: "Aktualisiert",
      updated_at: "2026-01-03T00:00:00Z",
    });
    await queryClient.invalidateQueries({ queryKey: ["author-voice-profile", "default"] });

    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Aktualisiert"));
    expect(saveButton().disabled).toBe(true);
  });

  it("keeps draft controls disabled while the addressed scope is unseeded, leaving the scope picker up", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    const view = renderForm();
    // The query and seed have landed: the real hook rendered its values and
    // the form is editable before the forced unseeded render.
    await waitFor(() => {
      expect(field("settings.voice.core.diction").value).toBe("Standard");
      expect(field("settings.voice.core.diction").disabled).toBe(false);
      expect(scopeSelect().disabled).toBe(false);
    });

    voiceDraftOverride.seeded = false;
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <AuthorVoiceProfileForm />
      </QueryClientProvider>,
    );
    expect(field("settings.voice.core.diction").disabled).toBe(true);
    expect(field("settings.voice.narrative.tense").disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "settings.voice.save") }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    // The scope picker keeps its independent guard so a failed read can be
    // left; being unseeded alone never locks it.
    expect(scopeSelect().disabled).toBe(false);

    voiceDraftOverride.seeded = true;
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <AuthorVoiceProfileForm />
      </QueryClientProvider>,
    );
    expect(field("settings.voice.core.diction").disabled).toBe(false);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }) as HTMLButtonElement)
        .disabled,
    ).toBe(false);
    expect(scopeSelect().disabled).toBe(false);
    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Neu" } });
    expect(saveButton().disabled).toBe(false);

    // A dirtied but unseeded form rests save too, and a direct submit asks
    // nothing even though the button is disabled.
    voiceDraftOverride.seeded = false;
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <AuthorVoiceProfileForm />
      </QueryClientProvider>,
    );
    expect(saveButton().disabled).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    fireEvent.submit(screen.getByRole("form", { name: catalogText(de, "settings.voice.heading") }));
    expect(voicePatches().length).toBe(0);
  });

  it("a failed profile read keeps the scope picker enabled while the inputs rest", async () => {
    profileStatus = 500;
    defaultRow = voiceRow({ diction: "Standard" });
    renderForm();
    expect(
      await screen.findByText(catalogText(de, "settings.voice.loadFailed")),
    ).toBeTruthy();
    // Walking away to another scope is the writer's door out of a failed
    // read: the picker stays usable, the inputs rest.
    expect(scopeSelect().disabled).toBe(false);
    expect(field("settings.voice.core.diction").disabled).toBe(true);
  });

  it("a failed novels read names the error at the picker and retries; the addressed option stands", async () => {
    novelsStatus = 500;
    renderForm();
    expect(
      await screen.findByText(catalogText(de, "settings.voice.scope.novelsFailed")),
    ).toBeTruthy();
    // The picker silently emptied would strand the writer: the default
    // (addressed) option stands and the retry re-asks the list.
    expect(scopeSelect().value).toBe("");
    expect(Array.from(scopeSelect().options).map((option) => option.value)).toContain("");
    const novelsAsks = () =>
      api.GET.mock.calls.filter(([path]) => path === "/api/writing/novels").length;
    const before = novelsAsks();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.retry") }));
    await waitFor(() => expect(novelsAsks()).toBeGreaterThan(before));
  });

  it("a book removed from the novels list reads as unavailable, rests the save, and switching away clears it", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    await screen.findByRole("option", { name: "Dead Signal" });
    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    await waitFor(() => {
      expect(scopeSelect().value).toBe(BOOK_ID);
      expect(field("settings.voice.core.diction").disabled).toBe(false);
      expect(field("settings.voice.core.diction").value).toBe("Standard");
    });

    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Entwurf" } });
    expect(saveButton().disabled).toBe(false);

    // The book vanishes (deleted or archived in another tab).
    novelsList = [];
    await queryClient.invalidateQueries({ queryKey: ["novels", { include_archived: false }] });

    const unavailable = catalogText(de, "settings.voice.scope.unavailable");
    await waitFor(() => expect(screen.getAllByText(unavailable).length).toBeGreaterThanOrEqual(2));
    // Badge and the standing option both name the unavailable book —
    // neither wears the default's label.
    const standing = Array.from(scopeSelect().options).find((option) => option.value === BOOK_ID);
    expect(standing?.textContent).toBe(unavailable);
    expect(
      screen.getByText(catalogText(de, "settings.voice.scope.unavailableNote")),
    ).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    expect(field("settings.voice.core.diction").disabled).toBe(true);

    // Discard frees the picker; switching to the default clears it.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }));
    fireEvent.change(scopeSelect(), { target: { value: "" } });
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    expect(screen.queryByText(unavailable)).toBeNull();
    expect(screen.queryByText(catalogText(de, "settings.voice.scope.unavailableNote"))).toBeNull();
    expect(screen.getAllByText(catalogText(de, "settings.voice.scope.default")).length).toBe(2);
  });

  it("a failed novels read labels the addressed book scope unavailable, not the default", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    novelRow = voiceRow({
      id: "44444444-4444-4444-8444-444444444444",
      novel_id: BOOK_ID,
      diction: "Nur dieses Buch",
    });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Nur dieses Buch"));

    // The novels read now fails outright: the addressed book is not in
    // any list the form can see.
    novelsStatus = 500;
    await queryClient.resetQueries({ queryKey: ["novels", { include_archived: false }] });

    const unavailable = catalogText(de, "settings.voice.scope.unavailable");
    await waitFor(() => expect(screen.getAllByText(unavailable).length).toBeGreaterThanOrEqual(2));
    expect(
      await screen.findByText(catalogText(de, "settings.voice.scope.novelsFailed")),
    ).toBeTruthy();
    const standing = Array.from(scopeSelect().options).find((option) => option.value === BOOK_ID);
    expect(standing?.textContent).toBe(unavailable);
    expect(field("settings.voice.core.diction").disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);
    // The picker itself stays up: switching away is the door out.
    expect(scopeSelect().disabled).toBe(false);
  });

  it("a failed novels refresh retaining cached data labels the addressed book unavailable, rests inputs and save, and a successful retry recovers", async () => {
    defaultRow = voiceRow({ diction: "Standard" });
    novelRow = voiceRow({
      id: "44444444-4444-4444-8444-444444444444",
      novel_id: BOOK_ID,
      diction: "Nur dieses Buch",
    });
    renderForm();
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Standard"));
    fireEvent.change(scopeSelect(), { target: { value: BOOK_ID } });
    await waitFor(() => expect(field("settings.voice.core.diction").value).toBe("Nur dieses Buch"));
    // Populated cache, scope addressed: the badge names the cached book.
    expect(screen.getAllByText("Dead Signal").length).toBeGreaterThanOrEqual(2);
    expect(field("settings.voice.core.diction").disabled).toBe(false);

    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Entwurf" } });
    expect(saveButton().disabled).toBe(false);

    // A background refresh fails: react-query retains the last data
    // (the book still cached) alongside the error — modelled here by
    // invalidating against a failing mock, not by clearing the cache.
    novelsStatus = 500;
    await queryClient.invalidateQueries({ queryKey: ["novels", { include_archived: false }] });

    expect(
      await screen.findByText(catalogText(de, "settings.voice.scope.novelsFailed")),
    ).toBeTruthy();
    const unavailable = catalogText(de, "settings.voice.scope.unavailable");
    await waitFor(() => expect(screen.getAllByText(unavailable).length).toBeGreaterThanOrEqual(2));
    const standing = Array.from(scopeSelect().options).find((option) => option.value === BOOK_ID);
    expect(standing?.textContent).toBe(unavailable);
    // The novels-failed alert+retry is the notice in the error case;
    // the unavailable note is suppressed rather than doubled.
    expect(screen.queryByText(catalogText(de, "settings.voice.scope.unavailableNote"))).toBeNull();
    expect(field("settings.voice.core.diction").disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);

    // Discard frees the picker (it rests only on busy/loading/dirty,
    // never on unavailability); the inputs stay rested while unavailable.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.voice.discard") }));
    expect(scopeSelect().disabled).toBe(false);
    expect(field("settings.voice.core.diction").disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);

    // A successful refetch recovers availability: the cached book's
    // title is the badge again, the inputs open, and an edit saves.
    novelsStatus = 200;
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "settings.retry") }));
    await waitFor(() => expect(field("settings.voice.core.diction").disabled).toBe(false));
    expect(screen.getAllByText("Dead Signal").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(unavailable)).toBeNull();
    fireEvent.change(field("settings.voice.core.diction"), { target: { value: "Wieder da" } });
    expect(saveButton().disabled).toBe(false);
  });
});
