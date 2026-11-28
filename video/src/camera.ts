import type {DemoChapter, DemoFocus} from "./types";

export type Camera = {
  scale: number;
  x: number;
  y: number;
};

const FULL_FRAME: Camera = {scale: 1, x: 0, y: 0};
const CAMERA_EASE_FRAMES = 18;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

function targetFor(focus: DemoFocus | null, width: number, height: number): Camera {
  if (focus === null) return FULL_FRAME;

  const widthScale = (1.45 * 0.4) / focus.width;
  const heightScale = Math.max(1.2, 0.92 / focus.height);
  const scale = clamp(Math.min(widthScale, heightScale), 1, 1.75);
  const centerX = focus.x + focus.width / 2;
  const centerY = focus.y + focus.height / 2;
  const maxX = (width * (scale - 1)) / 2;
  const maxY = (height * (scale - 1)) / 2;
  const x = clamp((0.5 - centerX) * width * scale, -maxX, maxX);
  const y = clamp((0.5 - centerY) * height * scale, -maxY, maxY);
  return {scale, x, y};
}

function activeChapter(chapters: DemoChapter[], frame: number): number {
  for (let index = chapters.length - 1; index >= 0; index -= 1) {
    const chapter = chapters[index];
    if (frame >= chapter.localStartFrame) return index;
  }
  return 0;
}

export function cameraForFrame(
  chapters: DemoChapter[],
  frame: number,
  width: number,
  height: number,
): Camera {
  if (chapters.length === 0) return FULL_FRAME;
  const index = activeChapter(chapters, frame);
  const chapter = chapters[index];
  const target = targetFor(chapter.focus, width, height);
  const previous = index === 0 ? FULL_FRAME : targetFor(chapters[index - 1].focus, width, height);
  const progress = clamp((frame - chapter.localStartFrame) / CAMERA_EASE_FRAMES, 0, 1);
  const eased = 1 - (1 - progress) ** 3;

  const round = (value: number) => Math.round(value * 1000) / 1000;
  return {
    scale: round(previous.scale + (target.scale - previous.scale) * eased),
    x: round(previous.x + (target.x - previous.x) * eased),
    y: round(previous.y + (target.y - previous.y) * eased),
  };
}
