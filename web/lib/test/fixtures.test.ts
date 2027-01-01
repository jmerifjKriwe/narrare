import { describe, expect, it } from "vitest";

import { deadSignalNovel, novel, novelRow } from "./fixtures";

describe("novel fixtures", () => {
  it("keeps novel's wire defaults and applies overrides", () => {
    expect(novel()).toMatchObject({
      id: "11111111-1111-4111-8111-111111111111", title: "A Novel", chapter_count: 0, inherit_series_voice: true,
    });
    expect(novel({ title: "Andere", word_count: 42 })).toMatchObject({ title: "Andere", word_count: 42, genre: null });
  });
  it("fills novelRow for the caller's id and title and applies overrides", () => {
    expect(novelRow({ id: "n1", title: "Titel" })).toEqual({
      id: "n1", title: "Titel", genre: null, blurb: null, author: null, language: null,
      chapter_count: 0, word_count: 0, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-10T10:00:00Z",
      last_exported_at: null, status: null, series_title: null, series_volume: null,
      inherit_series_voice: true, archived_at: null, target_words: null,
    });
    expect(novelRow({ id: "n1", title: "Titel", status: "draft", word_count: 900 })).toMatchObject({
      status: "draft", word_count: 900, genre: null,
    });
  });
  it("requires id and title on novelRow at the type level", () => {
    // @ts-expect-error — id and title are the caller's own facts
    novelRow({});
    // @ts-expect-error — title is required beside id
    novelRow({ id: "n1" });
    // @ts-expect-error — id is required beside title
    novelRow({ title: "A Novel" });
    expect(true).toBe(true);
  });
  it("defaults deadSignalNovel to the workspace draft and applies overrides", () => {
    expect(deadSignalNovel()).toMatchObject({
      id: "11111111-1111-1111-1111-111111111111", title: "Dead Signal", genre: "Science Fiction",
      author: "H. Calder", status: "draft", chapter_count: 2, word_count: 1855,
      target_words: 85000, inherit_series_voice: true, archived_at: null,
    });
    expect(deadSignalNovel({ genre: "Hard Sci-Fi / Mystery", author: null, target_words: null })).toMatchObject({
      genre: "Hard Sci-Fi / Mystery", author: null, target_words: null, word_count: 1855,
    });
  });
});
