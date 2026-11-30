import {describe, expect, test} from "vitest";

import {chapterWindows, sourceOffset} from "./timeline";
import type {DemoChapter, DemoClip} from "./types";

function chapter(overrides: Partial<DemoChapter> & Pick<DemoChapter, "id">): DemoChapter {
  return {
    title: overrides.id,
    caption: "",
    focus: null,
    keepClear: null,
    camera: "ease",
    localStartFrame: 0,
    liveFrames: 0,
    holdFrames: 0,
    gapFrames: 0,
    durationFrames: 0,
    ...overrides,
  };
}

function clip(chapters: DemoChapter[]): DemoClip {
  return {
    id: "demo",
    src: "captures/demo.webm",
    fromFrame: 0,
    durationFrames: chapters.reduce((total, item) => total + item.liveFrames + item.holdFrames, 0),
    trimBeforeFrames: 0,
    chapters,
  };
}

describe("chapterWindows", () => {
  test("windows are contiguous and add up to the clip", () => {
    const demo = clip([
      chapter({id: "a", liveFrames: 60, holdFrames: 74, durationFrames: 134}),
      chapter({id: "b", liveFrames: 90, holdFrames: 10, durationFrames: 100}),
    ]);

    const windows = chapterWindows(demo);

    expect(windows).toEqual([
      {index: 0, from: 0, duration: 134, live: 60, hold: 74},
      {index: 1, from: 134, duration: 100, live: 90, hold: 10},
    ]);
    expect(windows.reduce((total, window) => total + window.duration, 0)).toBe(
      demo.durationFrames,
    );
  });
});

describe("sourceOffset", () => {
  test("a hold keeps showing the last live frame", () => {
    expect(sourceOffset({index: 0, from: 0, duration: 134, live: 60, hold: 74}, 59)).toBe(59);
    expect(sourceOffset({index: 0, from: 0, duration: 134, live: 60, hold: 74}, 133)).toBe(59);
  });
});
