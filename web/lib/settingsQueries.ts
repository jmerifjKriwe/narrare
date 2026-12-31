/**
 * The settings queries, split out of query.ts: settings rows, the
 * settings read and the theme application.
 */

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useCallback } from "react";
import { client } from "./api/client";
import { registerCatalogReset } from "./catalog";
import { adoptServerTheme, applyTheme, normalizeTheme, type Theme } from "./theme";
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


/**
 * Pending theme writes, shared by every useTheme hook instance. The queue is
 * serialized so the server receives choices in click order and each write
 * settles against a known confirmed baseline; `themeVersion` moves on every
 * local choice and settle so a read that began before the movement cannot
 * carry its older server theme over the local authority.
 */
type ThemeWriteChoice = {
  theme: Theme | null;
  resolve: () => void;
};

let themeVersion = 0;
let themeWriteQueue: ThemeWriteChoice[] = [];
let themeWriteRunning = false;
let themeWriteGeneration = 0;
let confirmedTheme: string | null = null;
let confirmedThemeKnown = false;

/** The read-version snapshot a settings read passes to the row shapers. */
export function themeStateVersion(): number {
  return themeVersion;
}

/** The latest locally chosen theme while a write is pending, else undefined. */
function pendingThemeChoice(): Theme | null | undefined {
  const latest = themeWriteQueue[themeWriteQueue.length - 1];
  return latest === undefined ? undefined : latest.theme;
}

/**
 * The theme a shaped settings row carries. A pending local choice is
 * authoritative over every server read (unrelated fields still come from the
 * read); after a local write settles, a read that began before that movement
 * gets the confirmed theme instead of its older server answer. A read that
 * spans no local movement is server truth and refreshes the baseline.
 */
function themeForRead(serverTheme: string | null, sinceVersion: number): string | null {
  const pending = pendingThemeChoice();
  if (pending !== undefined) return pending;
  if (sinceVersion !== themeVersion) {
    return confirmedThemeKnown ? confirmedTheme : serverTheme;
  }
  confirmedTheme = serverTheme;
  confirmedThemeKnown = true;
  return serverTheme;
}

/** Patch only the theme field in both settings caches, preserving the rest. */
function setCachedTheme(theme: string | null): void {
  for (const key of [["settings"], ["settings", "read"]] as const) {
    const cached = queryClient.getQueryData<{ theme: string | null }>(key);
    if (cached !== undefined) queryClient.setQueryData(key, { ...cached, theme });
  }
}

function rollbackThemeToConfirmed(): void {
  const baseline = confirmedThemeKnown ? confirmedTheme : null;
  setCachedTheme(baseline);
  applyTheme(normalizeTheme(baseline));
}

function startThemeWriteLoop(): void {
  if (themeWriteRunning) return;
  themeWriteRunning = true;
  const generation = themeWriteGeneration;
  void (async () => {
    try {
      while (generation === themeWriteGeneration && themeWriteQueue.length > 0) {
        const choice = themeWriteQueue[0];
        if (choice === undefined) break;
        let accepted = false;
        try {
          const { error, response } = await client.PATCH("/api/settings/theme", {
            body: { theme: choice.theme },
          });
          if (generation !== themeWriteGeneration) {
            choice.resolve();
            return;
          }
          if (!response.ok) throw refused("refused", response, error);
          accepted = true;
        } catch {
          if (generation !== themeWriteGeneration) {
            choice.resolve();
            return;
          }
        }
        if (generation !== themeWriteGeneration) {
          choice.resolve();
          return;
        }
        if (accepted) {
          confirmedTheme = choice.theme;
          confirmedThemeKnown = true;
        }
        themeWriteQueue.shift();
        themeVersion += 1;
        if (themeWriteQueue.length === 0) {
          if (accepted) {
            setCachedTheme(choice.theme);
            adoptServerTheme(choice.theme);
          } else {
            rollbackThemeToConfirmed();
          }
        }
        if (accepted) {
          void queryClient.invalidateQueries({ queryKey: ["settings"] });
        }
        choice.resolve();
      }
    } finally {
      if (generation === themeWriteGeneration) themeWriteRunning = false;
    }
  })();
}

function submitThemeChoice(next: Theme | null): Promise<void> {
  if (themeWriteQueue.length === 0) {
    const cached =
      queryClient.getQueryData<SettingsRow>(["settings"]) ??
      queryClient.getQueryData<SettingsReadRow>(["settings", "read"]);
    confirmedTheme = cached?.theme ?? null;
    confirmedThemeKnown = cached !== undefined;
  }
  themeVersion += 1;
  const pending = new Promise<void>((resolve) => {
    themeWriteQueue.push({ theme: next, resolve });
  });
  // A cached refetch is cancelled so it cannot land over the optimistic row;
  // an uncached read (the strict page's first load) stays alive — cancelling
  // it with no data leaves that page loading forever if the write is refused.
  void queryClient.cancelQueries({
    queryKey: ["settings"],
    predicate: (query) => query.state.data !== undefined,
  });
  setCachedTheme(next);
  applyTheme(next);
  startThemeWriteLoop();
  return pending;
}

registerCatalogReset(() => {
  themeWriteGeneration += 1;
  const dropped = themeWriteQueue;
  themeWriteQueue = [];
  themeWriteRunning = false;
  themeVersion += 1;
  confirmedTheme = null;
  confirmedThemeKnown = false;
  for (const choice of dropped) choice.resolve();
});


/**
 * Restore a language layer's row snapshot without letting its stale theme
 * overwrite a newer choice. The live cache row keeps every non-locale field
 * (including its pending/confirmed theme authority); only the locale comes
 * from the snapshot. If no row stands, the snapshot is rebuilt with the
 * current theme authority rather than its captured theme.
 */
export function restoreLocaleSnapshot(key: readonly unknown[], snapshot: unknown): void {
  if (typeof snapshot !== "object" || snapshot === null) return;
  const row = snapshot as { locale?: string | null; theme?: string | null } & Record<string, unknown>;
  const current = queryClient.getQueryData<Record<string, unknown>>(key);
  if (current !== undefined) {
    queryClient.setQueryData(key, { ...current, locale: row.locale ?? null });
    return;
  }
  const pending = pendingThemeChoice();
  const theme =
    pending !== undefined
      ? pending
      : confirmedThemeKnown
        ? confirmedTheme
        : (row.theme ?? null);
  queryClient.setQueryData(key, { ...row, theme });
}


/** The tolerant read's success shape, from any settings payload. */
export function settingsRow(
  data: SettingsPayload | undefined,
  sinceThemeVersion: number = themeStateVersion(),
): SettingsRow {
  return {
    locale: data?.locale ?? null,
    theme: themeForRead(data?.theme ?? null, sinceThemeVersion),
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
export function settingsReadRow(
  data: SettingsPayload,
  sinceThemeVersion: number = themeStateVersion(),
): SettingsReadRow {
  return {
    ...settingsRow(data, sinceThemeVersion),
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
      const sinceThemeVersion = themeStateVersion();
      const outageRow = (): SettingsRow => {
        const row = cached ?? emptySettingsRow();
        return { ...row, theme: themeForRead(row.theme ?? null, sinceThemeVersion) };
      };
      try {
        const { data, response } = await client.GET("/api/settings");
        if (!response.ok || !data) return outageRow();
        return settingsRow(data, sinceThemeVersion);
      } catch {
        return outageRow();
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
      const sinceThemeVersion = themeStateVersion();
      const { data, error, response } = await client.GET("/api/settings");
      if (!response.ok || !data) throw refused("settings unavailable", response, error);
      return settingsReadRow(data, sinceThemeVersion);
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
  const pending = pendingThemeChoice();
  const theme = pending !== undefined ? pending : (settings.data?.theme ?? null);
  const setTheme = useCallback(async (next: Theme | null) => {
    await submitThemeChoice(next);
  }, []);
  return { theme, setTheme };
}
