"""Decode the MP4 and compare its picture and soundtrack against their sources."""

import io
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from film_clock import ROOT, read_edit
from scipy import signal
from scipy.io import wavfile

edit = read_edit()
fps = edit["FPS"]
frames = edit["scene"]["end"]
master = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else ROOT / "out/everythingmcp-launch.mp4"
)


def binary(name):
    filename = name + (".exe" if os.name == "nt" else "")
    bundled = next(
        (ROOT / "node_modules/@remotion").glob("compositor-*/" + filename), None
    )
    return str(bundled or shutil.which(name) or name)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def decode_rgb(filename):
    return [
        binary("ffmpeg"),
        "-v",
        "error",
        "-xerror",
        "-i",
        str(filename),
        "-map",
        "0:v:0",
        "-vf",
        "scale=384:216:flags=area",
        "-pix_fmt",
        "rgb24",
        "-threads",
        "1",
        "-c:v",
        "rawvideo",
        "-f",
        "image2pipe",
        "pipe:1",
    ]


info = json.loads(
    subprocess.check_output(
        [
            binary("ffprobe"),
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            master,
        ]
    )
)
video = next(s for s in info["streams"] if s["codec_type"] == "video")
audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
require(
    (video["codec_name"], video["pix_fmt"], video["width"], video["height"])
    == ("h264", "yuv420p", 1920, 1080),
    "Unexpected video format",
)
require(
    video["avg_frame_rate"] == video["r_frame_rate"] == f"{fps}/1"
    and int(video["nb_frames"]) == frames,
    "Frame count or cadence differs from the edit",
)
require(
    float(info["format"]["duration"]) == frames / fps, "Unexpected container duration"
)
for stream in (video, audio):
    require(
        float(stream["start_time"]) == 0 and float(stream["duration"]) == frames / fps,
        f"Unexpected {stream['codec_type']} start or duration",
    )
require(
    (audio["codec_name"], audio["channels"], int(audio["sample_rate"]))
    == ("aac", 2, 48000),
    "Unexpected audio format",
)
audio_kbps = int(audio["bit_rate"]) / 1000
require(310 <= audio_kbps <= 330, f"Expected ~320 kb/s AAC stream, got {audio_kbps:.1f}")
require(video.get("color_space") == "bt709", "Unexpected picture colour space")
require(b"crf=16.0" in master.read_bytes(), "Expected the x264 CRF 16 encoder setting")

# Walk every decoded frame once. Check the compositing and color of all editorial
# reference stills at feed size. A lossless PNG and compressed YUV naturally differ.
refs = set(edit["qaFrames"])
require(len(refs) >= 1, "Expected at least one QA reference frame")
matched = 0
size = 384 * 216 * 3
worst = (float("inf"), 0)
hold = edit["cue"]["hold"]
require(frames - hold == round(1.5 * fps), "Unexpected final hold length")
hold_mask = None
with subprocess.Popen(decode_rgb(master), stdout=subprocess.PIPE) as proc:
    for index in range(frames):
        pixels = proc.stdout.read(size)
        require(len(pixels) == size, f"Incomplete video at frame {index}")
        if index >= hold:
            # The wordmark stays still while the cars and the lamps behind it move.
            rgb = np.frombuffer(pixels, np.uint8).reshape(216, 384, 3)
            ink = rgb[65:102, 78:306].min(axis=2) > 220
            if hold_mask is None:
                require(ink.sum() > 200, "Missing final wordmark")
                hold_mask = ink
            overlap = np.count_nonzero(ink & hold_mask) / np.count_nonzero(
                ink | hold_mask
            )
            require(overlap > 0.975, f"Final wordmark moved at frame {index}")
        if index in refs:
            reference = ROOT / f"out/qa-v2/frame-{index:04d}.png"
            png = subprocess.check_output(decode_rgb(reference))
            delta = np.frombuffer(png, np.uint8).astype(np.float32) - np.frombuffer(
                pixels, np.uint8
            )
            psnr = 10 * np.log10(255**2 / max(1e-8, np.mean(delta**2)))
            worst = min(worst, (psnr, index))
            matched += 1
    require(
        not proc.stdout.read(1) and proc.wait() == 0,
        "Unexpected trailing frames or decode error",
    )
require(matched == len(refs), "Did not verify all QA reference frames")
require(worst[0] > 32, f"Source and encoded picture disagree at frame {worst[1]}")

# Check the limit, Beat 3 drop, MCP hub snap, prompt send, toggle off, revoke, first slam, and finale.
rate, source = wavfile.read(ROOT / "public/audio/launch-master.wav")
source = source.astype(np.float64) / 2**31
encoded = subprocess.check_output(
    [
        binary("ffmpeg"),
        "-v",
        "error",
        "-xerror",
        "-i",
        master,
        "-map",
        "0:a:0",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "pipe:1",
    ]
)
samples = frames * rate // fps
with wave.open(io.BytesIO(encoded)) as pcm:
    require(
        pcm.getframerate() == rate and pcm.getnchannels() == 2, "Unexpected PCM format"
    )
    raw = pcm.readframes(samples + 2048)
sound = np.frombuffer(raw, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32768
require(
    len(source) == samples and samples <= len(sound) < samples + 1024,
    "Unexpected audio length",
)
sound = sound[:samples]
contacts = {
    k: edit["cue"][k]
    for k in ("addGmail", "drop", "hubSnap", "promptSend", "toggleOff", "revoke")
}
contacts["slam1"] = edit["cue"]["slams"][0]
contacts["finale"] = edit["scene"]["finale"]
for name, frame in contacts.items():
    start = frame * rate // fps
    window, radius = rate // 5, 1800
    ref = source[start : start + window, 0]
    vicinity = sound[start - radius : start + window + radius, 0]
    sums = np.r_[0.0, np.cumsum(vicinity**2)]
    power = np.maximum(sums[window:] - sums[:-window], 1e-12)
    match = signal.correlate(vicinity, ref, mode="valid") / np.sqrt(power)
    lag = int(np.argmax(match)) - radius
    require(abs(lag) < 4, f"{name} moved by {lag} samples")
    correlation = np.corrcoef(ref, sound[start : start + window, 0])[0, 1]
    require(correlation > 0.97, f"{name} waveform does not match the source")
a, b = [edit["cue"][key] * rate // fps for key in ["silence", "intake"]]
require(b - a == round(rate * 0.15), "The musical breath must be exactly 0.150 seconds")
require(not np.any(source[a:b]), "The score has sound in its silent hold")
require(
    np.max(np.abs(sound[a + 1536 : b - 1536])) < 0.0002,
    "Noise in the encoded silent hold",
)
true_peak = 20 * np.log10(np.max(np.abs(signal.resample_poly(sound, 4, 1, axis=0))))
require(true_peak < -1.0, f"The encoded soundtrack true peak {true_peak:.2f} dBTP exceeds -1.0 dBTP")

# ITU-R BS.1770 K-weighting coefficients at 48 kHz, with absolute and relative gating.
weighted = signal.lfilter(
    [1.53512485958697, -2.69169618940638, 1.19839281085285],
    [1, -1.69065929318241, 0.73248077421585],
    sound,
    axis=0,
)
weighted = signal.lfilter(
    [1, -2, 1], [1, -1.99004745483398, 0.99007225036621], weighted, axis=0
)
energy = np.sum(weighted**2, axis=1)
hop = rate // 10
gates = np.array(
    [energy[i : i + 4 * hop].mean() for i in range(0, len(energy) - 4 * hop + 1, hop)]
)
audible = gates[gates > 10 ** ((-70 + 0.691) / 10)]
loudness = -0.691 + 10 * np.log10(np.mean(audible[audible > audible.mean() / 10]))
require(
    -15.5 <= loudness <= -12.5,
    f"Integrated loudness {loudness:.2f} LUFS outside [-15.5, -12.5]",
)
print(
    f"{master.name} | {frames} decoded frames | {frames / fps:.3f}s | 1920x1080 | {fps} fps"
)
print(
    f"H.264 CRF 16 / {video['pix_fmt']} | AAC {audio_kbps:.1f} kb/s average | 48 kHz stereo"
)
print(
    f"{matched} picture matches | lowest PSNR {worst[0]:.1f} dB at frame {worst[1]}"
)
print(
    f"{len(contacts)} sample-aligned audio cues | {(b - a) / rate:.3f}s silent breath | "
    f"{true_peak:.2f} dBTP | {loudness:.1f} LUFS | {frames - hold} frames of stable lockup"
)
