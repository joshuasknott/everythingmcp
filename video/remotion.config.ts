/**
 * Note: When using the Node.JS APIs, the config file
 * doesn't apply. Instead, pass options directly to the APIs.
 *
 * All configuration options: https://remotion.dev/docs/config
 */

import { Config } from "@remotion/cli/config";

Config.setRspack(true);
Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);
Config.setDefaultPremountInSeconds(2);
Config.setCrf(16);
Config.setJpegQuality(98);
Config.setPixelFormat("yuv420p");
Config.setX264Preset("medium");
Config.setAudioBitrate("320k");
Config.setSampleRate(48000);
Config.setColorSpace("bt709");
Config.setConcurrency(4);
if (process.env.REMOTION_BROWSER_EXECUTABLE) {
  Config.setBrowserExecutable(process.env.REMOTION_BROWSER_EXECUTABLE);
}
