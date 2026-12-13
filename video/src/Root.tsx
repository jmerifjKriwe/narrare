import {Composition} from "remotion";

import {DemoVideo} from "./DemoVideo";
import type {DemoVideoProps} from "./types";

const defaultProps: DemoVideoProps = {
  title: "From conversation to canon",
  locale: "en",
  fps: 30,
  width: 1920,
  height: 1080,
  introFrames: 120,
  outroFrames: 120,
  totalFrames: 240,
  clips: [],
  outro: null,
  introSubtitle: null,
  introFadeFrames: 0,
};

export function Root() {
  return (
    <Composition
      id="DemoVideo"
      component={DemoVideo}
      durationInFrames={defaultProps.totalFrames}
      fps={defaultProps.fps}
      width={defaultProps.width}
      height={defaultProps.height}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => ({
        durationInFrames: props.totalFrames,
        fps: props.fps,
        width: props.width,
        height: props.height,
        defaultCodec: "h264",
        defaultPixelFormat: "yuv420p",
      })}
    />
  );
}
