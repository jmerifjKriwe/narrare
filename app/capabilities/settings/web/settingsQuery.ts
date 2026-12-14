/**
 * The settings write seam, split out of the shell hub along the capability
 * boundary (#1261): the settings update mutation the settings surfaces
 * mount. The settings reads stay in the shell module, which the chrome
 * (top bar, icon rail) also reads.
 */

import { useMutation, type UseMutationResult } from "@tanstack/react-query";

import { client } from "@shell/lib/api/client";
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
