import {chapterWindows} from "./timeline";
import type {DemoChapter, DemoFocus} from "./types";

export type Camera = {
  scale: number;
  x: number;
  y: number;
};

const FULL_FRAME: Camera = {scale: 1, x: 0, y: 0};
const CAMERA_EASE_FRAMES = 18;
// Kept in step with scripts/demo_video_manifest.py MAX_CAMERA_SCALE.
export const MAX_CAMERA_SCALE = 1.75;
export const EDGE_SNAP_FRACTION = 0.06;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

function targetFor(focus: DemoFocus | null, width: number, height: number, zoom = 1): Camera {
  if (focus === null) return FULL_FRAME;

  const widthScale = (1.45 * 0.4) / focus.width;
  const heightScale = Math.max(1.2, 0.92 / focus.height);
  const base = clamp(Math.min(widthScale, heightScale), 1, MAX_CAMERA_SCALE);
  const scale = clamp(base * zoom, 1, MAX_CAMERA_SCALE);
  const centerX = focus.x + focus.width / 2;
  const centerY = focus.y + focus.height / 2;
  const maxX = (width * (scale - 1)) / 2;
  const maxY = (height * (scale - 1)) / 2;
  const x = clamp((0.5 - centerX) * width * scale, -maxX, maxX);
  const y = clamp((0.5 - centerY) * height * scale, -maxY, maxY);
  return {scale, x, y};
}

const round = (value: number) => Math.round(value * 1000) / 1000;

export function chapterCamera(
  chapter: DemoChapter,
  previous: DemoChapter | null,
  localFrame: number,
  width: number,
  height: number,
): Camera {
  const target = targetFor(chapter.focus, width, height, chapter.zoom ?? 1);
  if (chapter.camera === "cut") {
    // A navigation happened between the chapters: the old page must not ease in.
    return {scale: round(target.scale), x: round(target.x), y: round(target.y)};
  }
  const from =
    previous === null ? FULL_FRAME : targetFor(previous.focus, width, height, previous.zoom ?? 1);
  const progress = clamp(localFrame / CAMERA_EASE_FRAMES, 0, 1);
  const eased = 1 - (1 - progress) ** 3;

  return {
    scale: round(from.scale + (target.scale - from.scale) * eased),
    x: round(from.x + (target.x - from.x) * eased),
    y: round(from.y + (target.y - from.y) * eased),
  };
}

export function snapToPageEdges(camera: Camera, width: number, height: number): Camera {
  const {scale} = camera;
  if (scale <= 1) return camera;

  // The page layer scales around its centre, so the visible region of the page is
  // offset from the viewport by (half the scaled overflow - the pan) / scale.
  // Flush means the page's own edge sits exactly on the viewport edge:
  // x = +width*(scale-1)/2 for the left, -that for the right (and likewise y).
  const halfX = (width * (scale - 1)) / 2;
  const halfY = (height * (scale - 1)) / 2;
  const left = (halfX - camera.x) / scale;
  const right = left + width / scale;
  const top = (halfY - camera.y) / scale;
  const bottom = top + height / scale;
  let {x, y} = camera;

  if (left >= 0 && left <= width * EDGE_SNAP_FRACTION) {
    x = halfX;
  } else if (right <= width && width - right <= width * EDGE_SNAP_FRACTION) {
    x = -halfX;
  }
  if (top >= 0 && top <= height * EDGE_SNAP_FRACTION) {
    y = halfY;
  } else if (bottom <= height && height - bottom <= height * EDGE_SNAP_FRACTION) {
    y = -halfY;
  }
  return {scale, x: round(x), y: round(y)};
}

export function cameraForFrame(
  chapters: DemoChapter[],
  frame: number,
  width: number,
  height: number,
): Camera {
  if (chapters.length === 0) return FULL_FRAME;
  const windows = chapterWindows({chapters});
  let index = 0;
  for (let candidate = windows.length - 1; candidate >= 0; candidate -= 1) {
    if (frame >= windows[candidate].from) {
      index = candidate;
      break;
    }
  }
  const previous = index === 0 ? null : chapters[index - 1];
  return chapterCamera(chapters[index], previous, frame - windows[index].from, width, height);
}
