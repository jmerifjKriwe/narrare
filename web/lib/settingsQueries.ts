/**
 * The settings queries, split out of query.ts: settings rows, the
 * settings read and the theme application.
 */

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useCallback } from "react";
import { client } from "./api/client";
import { applyTheme, type Theme } from "./theme";
import { queryClient, refused } from "./queryCore";


/**
 * The wire's settings payload, as both reads see it. One shape for the
 * tolerant chrome read, the strict settings read and the floor's direct ask,
 * so a field added to the row is added here once.
 */
export type SettingsPayload = {
  locale?: string | null;
  theme?: string | null;
  author_name?: string | null;
  daily_goal_words?: number | null;
  update_check_interval_days?: number | null;
  email?: string | null;
  author_typology?: string | null;
  dramatic_form?: string | null;
  ai_role?: string | null;
  canon_strictness?: number | null;
};


/**
 * The stored settings row, as `{ locale, theme, author_name, daily_goal_words,
 * email, author_typology, dramatic_form, ai_role, canon_strictness }` — the
 * same contract the boot effect in the
 * shell used to own: an answer carries the row's choices, an unreachable
 * service resolves to `null`s, and the browser's language and the system's
 * colour scheme decide from there. The outage is an answer, not an error
 * state, so no consumer needs a fallback branch of its own. The profile's
 * fields (W4 Tasks 10/19) ride the same read: the chrome's user block
 * names `author_name`, falling back to the row's `email` label, and the
 * book-settings atelier section edits the name and the daily goal — the
 * settings capability owns the user row. The atelier's four wizard
 * defaults (#905) ride the same row: they are user scope, the explicit
 * source a new book inherits from, and `null` is the honest unset.
 */
export type SettingsRow = {
  locale: string | null;
  theme: string | null;
  author_name: string | null;
  daily_goal_words: number | null;
  email: string | null;
  author_typology: string | null;
  dramatic_form: string | null;
  ai_role: string | null;
  canon_strictness: number | null;
};


/** The settings surface's row: the chrome's fields plus the update check. */
export type SettingsReadRow = SettingsRow & {
  update_check_interval_days: number | null;
};


/** The outage's answer: the nulls the boot gate opens on. */
function emptySettingsRow(): SettingsRow {
  return {
    locale: null,
    theme: null,
    author_name: null,
    daily_goal_words: null,
    email: null,
    author_typology: null,
    dramatic_form: null,
    ai_role: null,
    canon_strictness: null,
  };
}


/** The tolerant read's success shape, from any settings payload. */
export function settingsRow(data: SettingsPayload | undefined): SettingsRow {
  return {
    locale: data?.locale ?? null,
    theme: data?.theme ?? null,
    author_name: data?.author_name ?? null,
    daily_goal_words: data?.daily_goal_words ?? null,
    email: data?.email ?? null,
    author_typology: data?.author_typology ?? null,
    dramatic_form: data?.dramatic_form ?? null,
    ai_role: data?.ai_role ?? null,
    canon_strictness: data?.canon_strictness ?? null,
  };
}


/** The strict read's success shape — the tolerant one plus the update check. */
export function settingsReadRow(data: SettingsPayload): SettingsReadRow {
  return {
    ...settingsRow(data),
    update_check_interval_days: data.update_check_interval_days ?? null,
  };
}


export function useSettingsQuery(): UseQueryResult<SettingsRow> {
  return useQuery({
    queryKey: ["settings"],
    // No refetch on window focus: a focus refetch while the service is down
    // would erase the values adopted at boot. The row changes only through
    // the switchers, which invalidate this key themselves.
    refetchOnWindowFocus: false,
    queryFn: async () => {
      // A refetch that fails may not erase the row the boot already adopted:
      // the outage's nulls are the answer only when nothing is cached. A
      // landed write's invalidation is the path that would otherwise turn the
      // page to the browser.
      const cached = queryClient.getQueryData<SettingsRow>(["settings"]);
      try {
        const { data, response } = await client.GET("/api/settings");
        if (!response.ok || !data) return cached ?? emptySettingsRow();
        return settingsRow(data);
      } catch {
        return cached ?? emptySettingsRow();
      }
    },
  });
}


/**
 * The settings surface's own read (W7 Task 3): the strict one. The chrome's
 * `useSettingsQuery` above answers an outage with nulls so the boot gate can
 * open — the right contract for the shell, and the wrong one for a settings
 * page, whose whole job is showing the row's truth: dressed-up nulls would
 * render the outage as an empty profile. This hook demands the answer — a
 * refusal or a dead service is an error, and the page answers with the
 * outage face and its retry. The key sits under the `["settings"]` prefix,
 * so every write's invalidation (the language contract's, the theme door's,
 * `useUpdateSettings`'s) refetches both reads together. `refetchOnWindowFocus`
 * rides the chrome read's reason: a focus refetch while the service is down
 * would erase the answers the form holds.
 */
export function useSettings(): UseQueryResult<SettingsReadRow> {
  return useQuery({
    queryKey: ["settings", "read"],
    refetchOnWindowFocus: false,
    queryFn: async () => {
      const { data, error, response } = await client.GET("/api/settings");
      if (!response.ok || !data) throw refused("settings unavailable", response, error);
      return settingsReadRow(data);
    },
  });
}


/**
 * The one theme write (W7 Task 3) — the rail's tri-state toggle and the
 * settings page's three appearance cards share this seam, so there is no
 * second mechanism: the choice paints at once (`applyTheme`, the mirror
 * its cache), PATCHes the theme's own door, and a refusal restores the prior
 * appearance — the exact discipline the rail's inline toggle rode before
 * the page needed the write too. The theme rides the chrome's tolerant read:
 * on an outage the chrome keeps its appearance and the toggle still answers.
 */
export function useTheme(): {
  theme: string | null;
  setTheme: (next: Theme | null) => Promise<void>;
} {
  const settings = useSettingsQuery();
  const theme = settings.data?.theme ?? null;
  const setTheme = useCallback(async (next: Theme | null) => {
    const previous = theme;
    // The choice stands in the settings caches at once, like a language
    // choice: the boot effect re-runs off the row, and an in-flight read
    // cannot replace the pending choice with the older server answer.
    void queryClient.cancelQueries({ queryKey: ["settings"] });
    const moved: Array<{ key: readonly unknown[]; priorTheme: string | null }> = [];
    for (const key of [["settings", "read"], ["settings"]] as const) {
      const cached = queryClient.getQueryData<{ theme: string | null }>(key);
      if (cached === undefined) continue;
      moved.push({ key, priorTheme: cached.theme });
      queryClient.setQueryData(key, { ...cached, theme: next });
    }
    applyTheme(next);
    try {
      const { error, response } = await client.PATCH("/api/settings/theme", {
        body: { theme: next },
      });
      if (!response.ok) throw refused("refused", response, error);
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    } catch {
      for (const entry of moved) {
        const current = queryClient.getQueryData<{ theme: string | null }>(entry.key);
        if (current !== undefined) queryClient.setQueryData(entry.key, { ...current, theme: entry.priorTheme });
      }
      applyTheme(previous === "light" || previous === "dark" ? previous : null);
    }
  }, [theme]);
  return { theme, setTheme };
}
