import type { Novel } from "../api/client";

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
    language: null,
    last_exported_at: null,
    title: "A Novel",
    updated_at: "2026-01-01T00:00:00Z",
    word_count: 0,
    ...overrides,
  };
}
