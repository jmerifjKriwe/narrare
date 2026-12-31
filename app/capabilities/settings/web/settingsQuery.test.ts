// @vitest-environment jsdom

/**
 * The settings write seam (#1261 split): useUpdateSettings beside
 * settingsQuery. The settled-write test seeds the activity entry under
 * its public key instead of mounting writing's hook.
 */

import { QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
vi.mock("@shell/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/api/client")>();
  return {
    ...actual,
    client: {
      GET: vi.fn(),
      POST: vi.fn(),
      PATCH: vi.fn(),
      PUT: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});
import { queryClient, useSettings } from "@shell/lib/query";
import { useUpdateAuthorVoiceProfile, useUpdateSettings } from "./settingsQuery";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { settings } from "@shell/lib/test/fixtures";

const SETTINGS_ROW = {
  locale: "de",
  theme: "light",
  author_name: "H. Calder",
  daily_goal_words: 500,
  update_check_interval_days: 7,
  email: "h.calder@station7.de",
  author_typology: null,
  dramatic_form: null,
  ai_role: null,
  canon_strictness: null,
};

/** The wire row behind SETTINGS_ROW: the full SettingsRead the server sends
 *  (the mapped expectations above pick their fields from it). */
const SETTINGS_WIRE = settings({ ...SETTINGS_ROW });



const api = apiMock();

/** The provider the app mounts everything under — the one real client, so
 *  the hooks run with the defaults they run with in the app (`retry: false`). */
function wrapper({ children }: { children: ReactNode }) {
  return createElement(QueryClientProvider, { client: queryClient }, children);
}

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("useUpdateSettings — the preference write, the novel-update rule", () => {
  it("carries the locale always and only the dirtied profile fields", async () => {
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 200, SETTINGS_WIRE), {
        body: { locale: "de", author_name: "Neuer Name" },
      }),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", authorName: "Neuer Name" });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: "de", author_name: "Neuer Name" });
    // Absent keeps: the body names no goal key at all — the server's
    // model_fields_set reads the absence as "no change".
    expect("daily_goal_words" in (call?.[1].body ?? {})).toBe(false);
  });

  it("carries the update check's interval under its wire name", async () => {
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 200, SETTINGS_WIRE), {
        body: { locale: "de", update_check_interval_days: 3 },
      }),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", update_check_interval_days: 3 });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: "de", update_check_interval_days: 3 });
    expect("author_name" in (call?.[1].body ?? {})).toBe(false);
    expect("daily_goal_words" in (call?.[1].body ?? {})).toBe(false);
  });

  it("a carried null clears — the name back to the email label, the goal to no goal", async () => {
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings", 200, { ...SETTINGS_WIRE, author_name: null }), {
        body: { locale: null, author_name: null, daily_goal_words: null },
      }),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: null, authorName: null, dailyGoalWords: null });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: null, author_name: null, daily_goal_words: null });
  });

  it("a settled write invalidates the settings prefix beside the activity key", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") return reply.get("/api/settings", 200, SETTINGS_WIRE);
      if (path === "/api/writing/activity") {
        return reply.get("/api/writing/activity", 200, {
          points: [],
          streak_days: 0,
          weekly_average: 0,
          today_words: 0,
          daily_goal_words: null,
          goal_met: false,
          goal_remaining: 0,
          novels: [],
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings", 200, SETTINGS_WIRE), {
        body: { locale: "de", daily_goal_words: 750 },
      }),
    );
    const settings = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(settings.result.current.isSuccess).toBe(true));
    // The activity aggregate stands seeded under its public key (writing's
    // hook stays writing's own test surface): the settled write must mark
    // it invalidated beside the settings prefix it refetches.
    queryClient.setQueryData(["activity", { days: 30 }], {
      points: [],
      streak_days: 0,
      weekly_average: 0,
      today_words: 0,
      daily_goal_words: null,
      goal_met: false,
      goal_remaining: 0,
      novels: [],
    });
    const reads = () => api.GET.mock.calls.length;
    const before = reads();
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", dailyGoalWords: 750 });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    expect(queryClient.getQueryState(["activity", { days: 30 }])?.isInvalidated).toBe(true);
  });

  it("a 422 refusal carries status and detail across the mutation boundary", async () => {
    api.PATCH.mockImplementationOnce(
      strictReply(
        reply.patch("/api/settings", 422, {
          detail: [{ loc: ["body", "daily_goal_words"], msg: "out of bounds", type: "value_error" }],
        }),
        { body: { locale: "de", daily_goal_words: 0 } },
      ),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", dailyGoalWords: 0 });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect((api.PATCH.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings", {
      body: { locale: "de", daily_goal_words: 0 },
    });
    expect((result.current.error as Error & { status?: number }).status).toBe(422);
    expect((result.current.error as Error & { detail?: unknown }).detail).toEqual([
      { loc: ["body", "daily_goal_words"], msg: "out of bounds", type: "value_error" },
    ]);
  });
});
const AUTHOR_VOICE_ROW = {
  id: "v1",
  user_id: "u1",
  subject_kind: "author",
  entity_id: null,
  novel_id: null,
  diction: "knapp",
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
  created_at: "2026-11-18T10:00:00Z",
  updated_at: "2026-11-18T10:00:00Z",
};

describe("useUpdateAuthorVoiceProfile — the scope family's invalidation", () => {
  it("a default-tier write invalidates the whole family (every book scope resolves through it)", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/settings/voice-profile", 200, AUTHOR_VOICE_ROW), {
        body: { diction: "knapp" },
      }),
    );
    queryClient.setQueryData(["author-voice-profile", "default"], AUTHOR_VOICE_ROW);
    queryClient.setQueryData(["author-voice-profile", "book-1"], AUTHOR_VOICE_ROW);

    const save = renderHook(() => useUpdateAuthorVoiceProfile(), { wrapper });
    await save.result.current.mutateAsync({
      novelId: null,
      changes: { diction: "knapp" },
    });

    expect(queryClient.getQueryState(["author-voice-profile", "default"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["author-voice-profile", "book-1"])?.isInvalidated).toBe(true);
  });

  it("a book write invalidates only its own scope key", async () => {
    api.PATCH.mockImplementation(
      strictReply(
        reply.patch("/api/settings/voice-profile", 200, {
          ...AUTHOR_VOICE_ROW,
          novel_id: "book-1",
        }),
        {
          params: { query: { novel_id: "book-1" } },
          body: { diction: "dieses Buch" },
        },
      ),
    );
    queryClient.setQueryData(["author-voice-profile", "default"], AUTHOR_VOICE_ROW);
    queryClient.setQueryData(["author-voice-profile", "book-1"], AUTHOR_VOICE_ROW);

    const save = renderHook(() => useUpdateAuthorVoiceProfile(), { wrapper });
    await save.result.current.mutateAsync({
      novelId: "book-1",
      changes: { diction: "dieses Buch" },
    });

    expect(queryClient.getQueryState(["author-voice-profile", "book-1"])?.isInvalidated).toBe(true);
    expect(
      queryClient.getQueryState(["author-voice-profile", "default"])?.isInvalidated,
    ).toBe(false);
  });
});
