import type {DemoClip} from "./types";

export type ChapterWindow = {
  index: number;
  from: number;
  duration: number;
  live: number;
  hold: number;
};

export function chapterWindows(clip: Pick<DemoClip, "chapters">): ChapterWindow[] {
  let from = 0;
  return clip.chapters.map((chapter, index) => {
    const window = {
      index,
      from,
      duration: chapter.liveFrames + chapter.holdFrames,
      live: chapter.liveFrames,
      hold: chapter.holdFrames,
    };
    from += window.duration;
    return window;
  });
}

export function sourceOffset(window: ChapterWindow, frame: number): number {
  return Math.min(frame, window.live - 1);
}
