import {Composition} from "remotion";

import {DemoVideo} from "./DemoVideo";
import type {DemoVideoProps} from "./types";

const defaultProps: DemoVideoProps = {
  title: "From conversation to canon",
  subtitle: "Watch the entity interview turn a few answers into a reviewed, connected lore entry.",
  locale: "en",
  fps: 30,
  width: 1920,
  height: 1080,
  introFrames: 60,
  outroFrames: 45,
  totalFrames: 105,
  clips: [],
  outro: null,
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
