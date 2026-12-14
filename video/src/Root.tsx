import { Composition } from "remotion";
import { LaunchFilm } from "./Composition";
import { FPS, scene } from "./timeline";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="EverythingMCP-Launch"
      component={LaunchFilm}
      durationInFrames={scene.end}
      fps={FPS}
      width={1920}
      height={1080}
    />
  );
};
