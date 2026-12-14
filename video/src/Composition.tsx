import { AbsoluteFill, Html5Audio, Sequence, staticFile } from "remotion";
import { FontGate } from "./design";
import { Opening, Frustration } from "./scenes/Opening";
import { Drop } from "./scenes/Drop";
import { Assistant } from "./scenes/Assistant";
import { Switchboard } from "./scenes/Product";
import { Finale } from "./scenes/Railway";
import { scene } from "./timeline";
import "./film.css";

export function LaunchFilm() {
  return (
    <AbsoluteFill
      style={{
        background: "#091130",
        fontFamily: "Inter, sans-serif",
        overflow: "hidden",
      }}
    >
      <FontGate />
      <Html5Audio
        name="EverythingMCP Launch · master score and Foley"
        src={staticFile("audio/launch-master.wav")}
      />
      <Sequence name="Beat 1 · Recognition hook" durationInFrames={scene.frustration}>
        <Opening />
      </Sequence>
      <Sequence
        name="Beat 2 · Frustration beat"
        from={scene.frustration}
        durationInFrames={scene.drop - scene.frustration}
      >
        <Frustration />
      </Sequence>
      <Sequence
        name="Beat 3 · Cobalt drop arrival"
        from={scene.drop}
        durationInFrames={scene.proof - scene.drop}
      >
        <Drop />
      </Sequence>
      <Sequence
        name="Beat 4 · Multi-account proof"
        from={scene.proof}
        durationInFrames={scene.trust - scene.proof}
      >
        <Assistant />
      </Sequence>
      <Sequence
        name="Beat 5 · Trust & control"
        from={scene.trust}
        durationInFrames={scene.finale - scene.trust}
      >
        <Switchboard />
      </Sequence>
      <Sequence
        name="Beat 6 · Signature switchyard end card"
        from={scene.finale}
        durationInFrames={scene.end - scene.finale}
      >
        <Finale />
      </Sequence>
    </AbsoluteFill>
  );
}
