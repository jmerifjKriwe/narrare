const clamp = (value: number) => Math.min(1, Math.max(0, value));

export function captionOpacity(frame: number, durationFrames: number): number {
  if (durationFrames <= 0) return 0;
  const fade = Math.min(8, durationFrames / 3);
  const fadeIn = clamp(frame / fade);
  const fadeOut = clamp((durationFrames - 1 - frame) / fade);
  return Math.min(fadeIn, fadeOut);
}
