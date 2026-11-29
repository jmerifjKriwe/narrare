export type DemoFocus = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export type DemoCameraMode = "ease" | "cut";

export type DemoChapter = {
  id: string;
  title: string;
  caption: string;
  focus: DemoFocus | null;
  keepClear: DemoFocus | null;
  camera: DemoCameraMode;
  /** A package-local multiplier on the focus's camera scale; unset means 1. */
  zoom?: number;
  localStartFrame: number;
  liveFrames: number;
  holdFrames: number;
  gapFrames: number;
  durationFrames: number;
};

export type DemoClip = {
  id: string;
  src: string;
  fromFrame: number;
  durationFrames: number;
  trimBeforeFrames: number;
  chapters: DemoChapter[];
};

export type DemoOutro = {
  title: string;
};

export type DemoVideoProps = {
  title: string;
  locale: string;
  fps: number;
  width: number;
  height: number;
  introFrames: number;
  outroFrames: number;
  totalFrames: number;
  clips: DemoClip[];
  outro: DemoOutro | null;
};
