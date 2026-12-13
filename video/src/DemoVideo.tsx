import {
  AbsoluteFill,
  Freeze,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {Video} from "@remotion/media";

import {chapterCamera, snapToPageEdges, type Camera} from "./camera";
import {captionOpacity} from "./caption";
import {introCopy, resolvedOutro} from "./copy";
import {
  CAPTION_MAX_WIDTH,
  captionCorner,
  captionInset,
} from "./placement";
import {chapterWindows, sourceOffset, type ChapterWindow} from "./timeline";
import type {DemoChapter, DemoClip, DemoOutro, DemoVideoProps} from "./types";

const INK = "#1E1B16";
const PAPER = "#F6F3ED";
const UMBER = "#743B1F";
const COPPER = "#D39562";
const OLIVE = "#606127";

const serif = '"EB Garamond", Georgia, serif';
const sans = '"Plus Jakarta Sans", "Segoe UI", Arial, sans-serif';

function Intro({title, locale}: {title: string; locale: string}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const reveal = spring({frame, fps, config: {damping: 22, stiffness: 90}});
  const opacity = interpolate(frame, [0, 12], [0, 1], {extrapolateRight: "clamp"});

  return (
    <AbsoluteFill style={{background: PAPER, color: INK, padding: "7% 9%"}}>
      <div
        style={{
          position: "absolute",
          top: "9%",
          left: "9%",
          width: 72,
          height: 72,
          borderRadius: 18,
          background: UMBER,
          color: PAPER,
          display: "grid",
          placeItems: "center",
          fontFamily: serif,
          fontSize: 42,
          fontWeight: 700,
          opacity,
        }}
      >
        N
      </div>
      <div
        style={{
          position: "absolute",
          left: "9%",
          right: "9%",
          bottom: "16%",
          transform: `translateY(${(1 - reveal) * 34}px)`,
          opacity,
        }}
      >
        <div style={{fontFamily: sans, fontSize: 25, letterSpacing: 1, marginBottom: 28}}>
          {introCopy(locale)}
        </div>
        <div style={{fontFamily: serif, fontSize: 94, lineHeight: 1.02, maxWidth: 1500}}>
          {title}
        </div>
      </div>
      <div
        style={{
          position: "absolute",
          left: "9%",
          right: "9%",
          bottom: "7%",
          height: 3,
          background: UMBER,
          transformOrigin: "left",
          transform: `scaleX(${reveal})`,
        }}
      />
    </AbsoluteFill>
  );
}

function Outro({title, locale, outro}: {title: string; locale: string; outro: DemoOutro | null}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const copy = resolvedOutro(locale, outro);
  const reveal = spring({frame, fps, config: {damping: 24, stiffness: 80}});

  return (
    <AbsoluteFill
      style={{
        background: PAPER,
        color: INK,
        padding: "10% 11%",
        justifyContent: "center",
      }}
    >
      <div style={{fontFamily: sans, fontSize: 25, color: UMBER, marginBottom: 30}}>
        {copy.eyebrow}
      </div>
      <div style={{fontFamily: serif, fontSize: 88, lineHeight: 1.05, maxWidth: 1450}}>
        {copy.title}
      </div>
      <div
        style={{
          position: "absolute",
          bottom: "9%",
          left: "11%",
          fontFamily: sans,
          fontSize: 22,
          color: "#6E6B65",
          opacity: reveal,
        }}
      >
        {title} · {copy.footer}
      </div>
    </AbsoluteFill>
  );
}

function ChapterCaption({clip, index, camera}: {clip: DemoClip; index: number; camera: Camera}) {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();
  const chapter = clip.chapters[index];
  if (chapter === undefined) {
    throw new Error(`Missing chapter at index ${index}`);
  }
  const opacity = captionOpacity(frame, chapter.durationFrames);
  const translate = interpolate(frame, [0, 10], [18, 0], {extrapolateRight: "clamp"});
  const corner = captionCorner(
    chapter.keepClear ?? chapter.focus,
    camera,
    chapter.caption,
    width,
    height,
  );

  return (
    <div
      style={{
        position: "absolute",
        ...captionInset(corner),
        maxWidth: CAPTION_MAX_WIDTH,
        width: "fit-content",
        padding: "18px 22px 20px",
        background: "rgba(30, 27, 22, 0.94)",
        borderLeft: `5px solid ${OLIVE}`,
        color: PAPER,
        opacity,
        transform: `translateY(${translate}px)`,
      }}
    >
      <div style={{fontFamily: sans, fontSize: 16, color: COPPER, marginBottom: 7}}>
        {String(index + 1).padStart(2, "0")} / {String(clip.chapters.length).padStart(2, "0")}
      </div>
      <div style={{fontFamily: serif, fontSize: 40, lineHeight: 1.08}}>{chapter.title}</div>
      <div style={{fontFamily: sans, fontSize: 32, lineHeight: 1.3, marginTop: 8}}>
        {chapter.caption}
      </div>
    </div>
  );
}

function ChapterScene({
  clip,
  chapter,
  previous,
  index,
  window,
}: {
  clip: DemoClip;
  chapter: DemoChapter;
  previous: DemoChapter | null;
  index: number;
  window: ChapterWindow;
}) {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();
  const camera = snapToPageEdges(chapterCamera(chapter, previous, frame, width, height), width, height);
  const captionCamera = snapToPageEdges(
    chapterCamera(chapter, previous, chapter.durationFrames, width, height),
    width,
    height,
  );

  return (
    <>
      <div
        style={{
          position: "absolute",
          inset: 0,
          transform: `translate(${camera.x}px, ${camera.y}px) scale(${camera.scale})`,
          transformOrigin: "center center",
        }}
      >
        <Freeze frame={sourceOffset(window, frame)} active={frame >= window.live}>
          <Video
            src={staticFile(clip.src)}
            trimBefore={clip.trimBeforeFrames + chapter.localStartFrame}
            style={{width: "100%", height: "100%"}}
            objectFit="cover"
          />
        </Freeze>
      </div>
      <ChapterCaption clip={clip} index={index} camera={captionCamera} />
    </>
  );
}

function ClipScene({clip}: {clip: DemoClip}) {
  const windows = chapterWindows(clip);

  return (
    <AbsoluteFill style={{background: INK, overflow: "hidden"}}>
      {windows.map((window) => {
        const chapter = clip.chapters[window.index];
        if (chapter === undefined) {
          throw new Error(`Missing chapter at index ${window.index}`);
        }
        let previous: DemoChapter | null = null;
        if (window.index !== 0) {
          const previousChapter = clip.chapters[window.index - 1];
          if (previousChapter === undefined) {
            throw new Error(`Missing chapter at index ${window.index - 1}`);
          }
          previous = previousChapter;
        }
        return (
          <Sequence
            key={chapter.id}
            from={window.from}
            durationInFrames={window.duration}
            name={chapter.title}
          >
            <ChapterScene
              clip={clip}
              chapter={chapter}
              previous={previous}
              index={window.index}
              window={window}
            />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
}

export function DemoVideo(props: DemoVideoProps) {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, props.totalFrames], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{background: INK}}>
      <Sequence durationInFrames={props.introFrames} name="Intro">
        <Intro title={props.title} locale={props.locale} />
      </Sequence>
      {props.clips.map((clip) => (
        <Sequence
          key={clip.id}
          from={clip.fromFrame}
          durationInFrames={clip.durationFrames}
          name={clip.id}
        >
          <ClipScene clip={clip} />
        </Sequence>
      ))}
      <Sequence
        from={props.totalFrames - props.outroFrames}
        durationInFrames={props.outroFrames}
        name="Outro"
      >
        <Outro title={props.title} locale={props.locale} outro={props.outro} />
      </Sequence>
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 0,
          height: 5,
          background: COPPER,
          transformOrigin: "left",
          transform: `scaleX(${progress})`,
        }}
      />
    </AbsoluteFill>
  );
}
