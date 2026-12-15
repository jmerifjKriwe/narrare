/**
 * The settings write seam, split out of the shell hub along the capability
 * boundary (#1261): the settings update mutation the settings surfaces
 * mount. The settings reads stay in the shell module, which the chrome
 * (top bar, icon rail) also reads.
 */

import { useMutation, useQuery, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";

import { client, type AuthorVoiceProfile } from "@shell/lib/api/client";
import { queryClient, refused } from "@shell/lib/query";

/** The fields a settings save may carry: the profile's two, the update
 *  check's interval and the atelier's four wizard defaults. Only these reach
 *  the PATCH body, beside the locale `useUpdateSettings` always carries (the
 *  hook's own contract, not an API rule, kept deliberately for the #933
 *  callers). `null` is the cleared state for the name and the goal — back to
 *  the email label and no goal; `null` on an atelier answer is its honest
 *  unset. The update check's interval rides its wire name and a carried
 *  `null` resets it to the product default. An absent field keeps the stored
 *  answer. */
export type SettingsChanges = {
  authorName?: string | null;
  dailyGoalWords?: number | null;
  update_check_interval_days?: number | null;
  authorTypology?: string | null;
  dramaticForm?: string | null;
  aiRole?: string | null;
  canonStrictness?: number | null;
};

/**
 * The preference row's write (the writing capability's GoalSetter and book
 * settings ride this same endpoint through their own hook — the settings
 * surface's home is here, beside the row's reads): this hook always carries
 * the locale, so the caller hands the stored one through unchanged — the
 * hook's own contract, not an API rule, kept deliberately for the #933
 * callers; the profile and atelier fields ride only when carried. The write
 * invalidates the whole `["settings"]` prefix — the chrome's row and the
 * surface's strict read move together — and the activity aggregate, whose
 * daily goal the row carries. A refusal carries its status and the 422's
 * detail, so the form can name a field refusal as the field refusal it is.
 */
export function useUpdateSettings(): UseMutationResult<
  void,
  Error,
  { locale: string | null } & SettingsChanges
> {
  return useMutation({
    mutationFn: async ({
      locale,
      authorName,
      dailyGoalWords,
      update_check_interval_days,
      authorTypology,
      dramaticForm,
      aiRole,
      canonStrictness,
    }) => {
      const body: {
        locale: string | null;
        author_name?: string | null;
        daily_goal_words?: number | null;
        update_check_interval_days?: number | null;
        author_typology?: string | null;
        dramatic_form?: string | null;
        ai_role?: string | null;
        canon_strictness?: number | null;
      } = { locale };
      if (authorName !== undefined) body.author_name = authorName;
      if (dailyGoalWords !== undefined) body.daily_goal_words = dailyGoalWords;
      if (update_check_interval_days !== undefined) {
        body.update_check_interval_days = update_check_interval_days;
      }
      if (authorTypology !== undefined) body.author_typology = authorTypology;
      if (dramaticForm !== undefined) body.dramatic_form = dramaticForm;
      if (aiRole !== undefined) body.ai_role = aiRole;
      if (canonStrictness !== undefined) body.canon_strictness = canonStrictness;
      const { error, response } = await client.PATCH("/api/settings", { body });
      if (!response.ok) {
        throw refused("settings update refused", response, error);
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
    },
  });
}

/** The author voice profile's editable fields (contract 2.3): exactly the
 *  PATCH body's shape — the shared core, the one-per-line lists as arrays,
 *  and the narrative extension. The psychological block never rides: the
 *  server refuses it for an author subject. */
export type AuthorVoiceProfileChanges = {
  diction?: string | null;
  syntax_habits?: string | null;
  rhythm_cadence?: string | null;
  speech_habits?: string | null;
  address_forms?: string | null;
  catchphrases?: string[];
  taboo_words?: string[];
  example_lines?: string[];
  narrative_person?: string | null;
  tense?: string | null;
  pov_habits?: string | null;
  narrator_distance?: string | null;
};

/** The resolved author voice profile for one scope (contract 2.3): a novel
 *  scope resolves override -> user-wide default server-side; 404 is the
 *  honest empty at both scopes, so the query carries the status and the
 *  form renders the blank fields on it — never a fabricated row. */
export function useAuthorVoiceProfileQuery(
  novelId: string | null,
): UseQueryResult<AuthorVoiceProfile> {
  return useQuery({
    queryKey: ["author-voice-profile", novelId ?? "default"],
    queryFn: async () => {
      const { data, error, response } =
        novelId === null
          ? await client.GET("/api/settings/voice-profile")
          : await client.GET("/api/settings/voice-profile", {
              params: { query: { novel_id: novelId } },
            });
      if (!response.ok || !data) {
        throw refused("author voice profile unavailable", response, error);
      }
      return data;
    },
  });
}

/** Upsert the author voice profile at the addressed scope: absent novel is
 *  the user-wide default, a novel id is that book's override row. On
 *  settling the scope's read re-asks, so the form re-renders from the
 *  server's row (normalised lists included), never from a guess. */
export function useUpdateAuthorVoiceProfile(): UseMutationResult<
  AuthorVoiceProfile,
  Error,
  { novelId: string | null; changes: AuthorVoiceProfileChanges }
> {
  return useMutation({
    mutationFn: async (input: {
      novelId: string | null;
      changes: AuthorVoiceProfileChanges;
    }) => {
      const { data, error, response } =
        input.novelId === null
          ? await client.PATCH("/api/settings/voice-profile", { body: input.changes })
          : await client.PATCH("/api/settings/voice-profile", {
              params: { query: { novel_id: input.novelId } },
              body: input.changes,
            });
      if (!response.ok || !data) throw refused("author voice profile update refused", response, error);
      return data;
    },
    onSettled: (_data, _error, input) => {
      if (input.novelId === null) {
        // The default tier resolves into every book scope's read:
        // the whole family re-asks, not only the default key.
        void queryClient.invalidateQueries({ queryKey: ["author-voice-profile"] });
      } else {
        void queryClient.invalidateQueries({
          queryKey: ["author-voice-profile", input.novelId],
        });
      }
    },
  });
}
