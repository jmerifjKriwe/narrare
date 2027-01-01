import type { Novel } from "../api/client";
import type { components } from "../api/schema";

/** A novel as the wire sends it: every field `NovelRead` requires, with
 *  fixed defaults a test can override field by field. */
export function novel(overrides: Partial<Novel> = {}): Novel {
  return {
    author: null,
    blurb: null,
    chapter_count: 0,
    created_at: "2026-01-01T00:00:00Z",
    genre: null,
    id: "11111111-1111-4111-8111-111111111111",
    inherit_series_voice: true,
    language: null,
    last_exported_at: null,
    title: "A Novel",
    updated_at: "2026-01-01T00:00:00Z",
    word_count: 0,
    ...overrides,
  };
}

/** A shelf/chrome novel row: every field the shelf and chrome tests
 *  script, with the optional shelf fields at their honest unset. The caller
 *  owns the id and title. */
export function novelRow(overrides: Partial<Novel> & { id: string; title: string }): Novel {
  return {
    genre: null,
    blurb: null,
    author: null,
    language: null,
    chapter_count: 0,
    word_count: 0,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-10T10:00:00Z",
    last_exported_at: null,
    status: null,
    series_title: null,
    series_volume: null,
    inherit_series_voice: true,
    archived_at: null,
    target_words: null,
    ...overrides,
  };
}

/** The workspace's own draft — Dead Signal as the editor, inspector and
 *  explorer columns read it — with the columns' overrides on top. */
export function deadSignalNovel(overrides: Partial<Novel> = {}): Novel {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    title: "Dead Signal",
    genre: "Science Fiction",
    blurb: null,
    author: "H. Calder",
    language: null,
    chapter_count: 2,
    word_count: 1855,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-14T10:00:00Z",
    last_exported_at: null,
    status: "draft",
    series_title: null,
    series_volume: null,
    inherit_series_voice: true,
    archived_at: null,
    target_words: 85000,
    ...overrides,
  };
}

type Settings = components["schemas"]["SettingsRead"];

/** A settings row as the wire sends it: every field `SettingsRead` requires,
 *  null until a test scripts otherwise — the pre-setup row's honest unset. */
export function settings(overrides: Partial<Settings> = {}): Settings {
  return {
    ai_disabled: null,
    ai_role: null,
    author_name: null,
    author_typology: null,
    canon_strictness: null,
    daily_goal_words: null,
    dramatic_form: null,
    email: null,
    locale: null,
    theme: null,
    update_check_interval_days: null,
    ...overrides,
  };
}
