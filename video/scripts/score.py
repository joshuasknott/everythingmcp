"""Frame-locked full-track music edit, cinema tactile Foley, and broadcast mastering for EverythingMCP."""

import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from film_clock import ROOT, bundled_binary, read_edit
from scipy import signal
from scipy.io import wavfile

edit = read_edit()
S, C = edit["scene"], edit["cue"]
RATE = 48000
FPS = edit["FPS"]
BPM = edit["BPM"]
BEAT = 60.0 / BPM
STEP = RATE // FPS
N = S["end"] * STEP
TAU = 2 * np.pi
rng = np.random.default_rng(20261210)

SOURCE_MP3 = ROOT / "public/audio/source-track.mp3"
OUTPUT_WAV = ROOT / "public/audio/launch-master.wav"
LEGACY_WAV = ROOT / "public/audio/switchyard-master.wav"

TARGET_LUFS = -14.00
CEILING_DBTP = -1.90


def decode_source_mp3():
    """Decode source-track.mp3 to 48 kHz stereo float64 using Remotion's bundled ffmpeg."""
    ffmpeg = bundled_binary("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="emcp-audio-") as tmp:
        wav_path = Path(tmp) / "source.wav"
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(SOURCE_MP3),
                "-ar",
                str(RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s24le",
                str(wav_path),
            ],
            check=True,
        )
        sr, raw = wavfile.read(wav_path)
        if sr != RATE:
            raise RuntimeError(f"Expected {RATE} Hz decoded audio, got {sr} Hz")
        scale = 2**31 if raw.dtype == np.int32 else 2**15
        return raw.astype(np.float64) / scale


def clock(seconds):
    return np.arange(max(1, round(seconds * RATE))) / RATE


def env(t, attack, release):
    return np.clip(t / max(attack, 1e-5), 0, 1) * np.clip(
        (t[-1] - t) / max(release, 1e-5), 0, 1
    )


def filter_audio(x, cutoff, kind="lowpass", order=2):
    sos = signal.butter(order, cutoff, btype=kind, fs=RATE, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def place(bus, sec, sig, gain, pan=0.0):
    """Place mono or stereo signal into the stereo bus at exact second offset."""
    i = round(sec * RATE)
    if i < 0:
        sig = sig[-i:]
        i = 0
    count = min(len(sig), N - i)
    if count <= 0:
        return
    if sig.ndim == 2:
        if pan != 0.0:
            angle = (pan + 1.0) * np.pi / 4.0
            bal = np.array([np.cos(angle), np.sin(angle)]) * np.sqrt(2.0)
            bus[i : i + count] += sig[:count] * (gain * bal)
        else:
            bus[i : i + count] += sig[:count] * gain
    else:
        angle = (pan + 1.0) * np.pi / 4.0
        bus[i : i + count] += sig[:count, None] * (
            gain * np.array([np.cos(angle), np.sin(angle)])
        )


def place_frame(bus, frame, sig, gain, pan=0.0):
    place(bus, frame / FPS, sig, gain, pan)


def duck_window(bus, frame, dur_sec, depth_db=-2.0, attack_ms=3.5):
    """Apply a smooth gain pocket on the music bed so tactile SFX punch cleanly."""
    i0 = round((frame / FPS) * RATE)
    n = min(round(dur_sec * RATE), len(bus) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n) / RATE
    att = np.clip(t / (attack_ms * 0.001), 0.0, 1.0)
    rel = np.clip((t[-1] - t) / max(dur_sec - attack_ms * 0.001, 0.01), 0.0, 1.0)
    shape = att * (rel**1.35)
    target = 10 ** (depth_db / 20.0)
    gain = 1.0 - (1.0 - target) * shape
    bus[i0 : i0 + n] *= gain[:, None]


def splice_beat(
    dst, src, dst_sec, src_beat, dur_sec, pre_ms=10.0, post_ms=16.0, gain_db=0.0
):
    """Place a beat-aligned slice from src into dst with smooth pre-downbeat crossfade."""
    n = round(dur_sec * RATE)
    i_dst = round(dst_sec * RATE)
    i_src = round(src_beat * BEAT * RATE)
    pre = min(round(pre_ms * 0.001 * RATE), i_src, i_dst)
    post = min(round(post_ms * 0.001 * RATE), len(src) - (i_src + n))
    seg = src[i_src - pre : i_src + n + post].copy() * (10 ** (gain_db / 20.0))
    w = np.ones(len(seg), dtype=np.float64)
    if pre > 0:
        w[:pre] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, pre))
    elif i_src == 0:
        ramp = min(96, len(seg))
        w[:ramp] = np.linspace(0.0, 1.0, ramp)
    if post > 0:
        w[-post:] = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, post))
    seg *= w[:, None]
    out_start = max(0, i_dst - pre)
    avail = min(len(seg), len(dst) - out_start)
    if avail > 0:
        dst[out_start : out_start + avail] += seg[:avail]


def build_music_bed(src):
    """Assemble the 100% pure-instrumental (zero-vocal) 30.000s Deep Urban cut locked to timeline.ts.

    Full 4:48 vocal-free instrumental audit (124 BPM, A minor):
    - Beat 1 (0.000s..2.900s, 6 beats): Bars 0..1.5 (beats 0..6) sparse pulsing tension intro
    - Beat 2 (2.900s..5.500s, 6 beats): Bars 6.5..8 (beats 26..32) crisp rim/clap build
    - Breath (5.500s..5.800s): Exact 0.150s silent breath + 0.150s stereo suction riser
    - Beat 3 (5.800s..9.683s, 8 beats): 1-indexed Bar 9..10 (beats 32..40) unmistakable kick+bass Drop
    - Beat 4 (9.683s..17.417s, 16 beats): Bars 16..20 (beats 64..80) warm Rhodes + crisp groove lift
    - Beat 5 (17.417s..27.100s, 20 beats): Bars 76..81 (beats 304..324) soaring analog synth lead
      + driving open hi-hat instrumental climax (zero vocal chops)
    - Beat 6 (27.100s..30.000s, 6 beats): Bar 124 (beat 496) luminous stripped synth-chord breakdown
      outro (zero vocals, kick & sub drop cleanly), then warm low-pass decay from cue.tail (1742f).
    """
    bed = np.zeros((N, 2), dtype=np.float64)

    frust_sec = S["frustration"] / FPS
    drop_sec = S["drop"] / FPS
    proof_sec = S["proof"] / FPS
    trust_sec = S["trust"] / FPS
    finale_sec = S["finale"] / FPS

    # Beat 1: sparse pulsing tension intro (0.000s..2.900s)
    splice_beat(bed, src, 0.0, 0.0, 6 * BEAT, pre_ms=0.0, post_ms=10.0, gain_db=0.4)
    # Beat 2: crisp rim/clap build starting on scene.frustration (2.900s..5.800s)
    splice_beat(bed, src, frust_sec, 26.0, 6 * BEAT, pre_ms=8.0, post_ms=14.0, gain_db=0.7)

    # Exact 0.150s silent breath + 0.150s intake window right before the Cobalt Drop
    a, d = C["silence"] * STEP, C["drop"] * STEP
    fade_n = round(0.020 * RATE)
    bed[a - fade_n : a] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade_n)))[:, None]
    bed[a:d] = 0.0

    # Beat 3: Unmistakable Bar 9 (1-indexed, beat 32) kick+bass Beat Drop (8 beats = 2 bars)
    splice_beat(bed, src, drop_sec, 32.0, 8 * BEAT, pre_ms=2.0, post_ms=14.0, gain_db=0.0)

    # Beat 4: Pure-instrumental Warm Rhodes + crisp groove lift (Bars 16..20, beats 64..80, 4 bars)
    splice_beat(bed, src, proof_sec, 64.0, 16 * BEAT, pre_ms=8.0, post_ms=14.0, gain_db=-0.2)

    # Beat 5: Pure-instrumental Soaring Analog Synth Lead + Open Hi-Hats climax (Bars 76..81, beats 304..324, 5 bars)
    splice_beat(bed, src, trust_sec, 304.0, 20 * BEAT, pre_ms=8.0, post_ms=16.0, gain_db=0.9)

    # Beat 6: Pure-instrumental Bar 124 stripped shimmering synth-chord breakdown outro (kick & sub out)
    tail_dur = N / RATE - finale_sec
    splice_beat(bed, src, finale_sec, 496.0, tail_dur, pre_ms=8.0, post_ms=0.0, gain_db=1.8)

    # Precision micro-pockets on the music bed so tactile UI hits & cinema slams stay razor-sharp
    duck_window(bed, C["addGmail"], 0.16, depth_db=-2.2)
    duck_window(bed, C["hubSnap"], 0.10, depth_db=-1.5)
    duck_window(bed, C["promptSend"], 0.12, depth_db=-2.2)
    duck_window(bed, C["privateBadge"], 0.14, depth_db=-2.6)
    duck_window(bed, C["toggleOff"], 0.12, depth_db=-2.8)
    duck_window(bed, C["revoke"], 0.17, depth_db=-3.0)
    for slam_frame in C["slams"]:
        duck_window(bed, slam_frame, 0.24, depth_db=-4.6)

    # Natural musical ending: warm low-pass sweep + soft exponential release after cue.tail (1742f)
    tail_idx = C["tail"] * STEP
    tail_len = N - tail_idx
    if tail_len > 0:
        warm = filter_audio(bed[tail_idx - 2048 :], 380.0, "lowpass", order=2)[2048:]
        u = np.linspace(0.0, 1.0, tail_len)
        bright_mix = (1.0 - u) ** 1.75
        amp_curve = (0.5 + 0.5 * np.cos(np.pi * u)) ** 1.55
        bed[tail_idx:] = (
            bed[tail_idx:] * bright_mix[:, None] + warm * (1.0 - bright_mix)[:, None]
        ) * amp_curve[:, None]
        bed[-64:] *= np.linspace(1.0, 0.0, 64)[:, None]

    return bed


# --- Cinema-Grade Tactile Foley, Optical Whooshes & Sub-Impact Synthesis ---


def sfx_camera_whoosh(dur_sec=0.26, direction="in", pan_start=0.0, pan_end=0.0, weight=1.0):
    """Silky Apple/Linear optical camera air whoosh with dynamic spectral sweep & stereo travel."""
    t = clock(dur_sec)
    u = t / max(t[-1], 1e-6)
    raw = rng.normal(size=(len(t), 2))
    lo = filter_audio(raw, [140, 560], "bandpass")
    mid = filter_audio(raw, [520, 1900], "bandpass")
    hi = filter_audio(raw, [1600, 5200], "bandpass")

    if direction == "in":
        # Forward dolly/zoom-in: builds smoothly into crisp mid-high peak near 78%
        shape = np.sin(np.pi * (u**0.75)) ** 1.35
        air = (
            lo * (0.85 * (1.0 - 0.55 * u))[:, None]
            + mid * (1.15 * np.sin(np.pi * u))[:, None]
            + hi * (0.95 * (u**1.5))[:, None]
        )
        body_f = 95.0 + 135.0 * (u**1.4)
        body = np.sin(TAU * np.cumsum(body_f) / RATE) * (shape**1.6) * 0.14
    elif direction == "out":
        # Pull-back reveal: starts crisp & wide, settles warm and airy
        shape = np.sin(np.pi * (u**1.25)) ** 1.25
        air = (
            lo * (0.95 * (0.4 + 0.6 * u))[:, None]
            + mid * (1.05 * np.sin(np.pi * u))[:, None]
            + hi * (0.85 * ((1.0 - u) ** 1.3))[:, None]
        )
        body_f = 190.0 - 110.0 * (u**0.85)
        body = np.sin(TAU * np.cumsum(body_f) / RATE) * (shape**1.6) * 0.12
    else:
        # Fast horizontal whip-pan: razor-sharp mid peak dead-center with directional stereo throw
        shape = np.sin(np.pi * u) ** 1.65
        air = (
            lo * 0.65
            + mid * (1.65 * np.sin(np.pi * u))[:, None]
            + hi * (1.15 * (np.sin(np.pi * u) ** 2.0))[:, None]
        )
        body_f = 135.0 + 110.0 * np.sin(np.pi * u)
        body = np.sin(TAU * np.cumsum(body_f) / RATE) * (shape**1.5) * 0.18

    sig = (0.58 * air + body[:, None]) * (shape * weight)[:, None]

    # Dynamic stereo trajectory across pan_start -> pan_end
    pan_curve = pan_start + (pan_end - pan_start) * (0.5 - 0.5 * np.cos(np.pi * u))
    angle = (pan_curve + 1.0) * np.pi / 4.0
    mono_sum = 0.55 * (sig[:, 0] + sig[:, 1])
    side_diff = 0.45 * (sig[:, 0] - sig[:, 1])
    out = np.column_stack(
        [
            mono_sum * np.cos(angle) * np.sqrt(2.0) + side_diff * 0.5,
            mono_sum * np.sin(angle) * np.sqrt(2.0) - side_diff * 0.5,
        ]
    )
    return out * env(t, 0.008, 0.025)[:, None]


def sfx_word_punch(pitch=1.0):
    """Tight kinetic 8th-note micro-punch for Beat 1 'Don't Blink' staccato word flashes."""
    t = clock(0.052)
    f = (135.0 * pitch) * np.exp(-t * 34.0) + 58.0
    thump = np.sin(TAU * np.cumsum(f) / RATE) * np.exp(-t * 68.0)
    wood = np.sin(TAU * 420.0 * pitch * t) * np.exp(-t * 140.0)
    snap = filter_audio(rng.normal(size=len(t)), [1700, 5400], "bandpass") * np.exp(
        -t * 210.0
    )
    return (0.72 * thump + 0.24 * wood + 0.44 * snap) * env(t, 0.0012, 0.015)


def sfx_hook_settle():
    """Warm minimalist focal settle for 'You don't have one life.'"""
    t = clock(0.14)
    body = np.sin(TAU * (110.0 * np.exp(-t * 10.0) + 55.0) * t) * np.exp(-t * 26.0)
    chime = np.sin(TAU * 440.0 * t) * np.exp(-t * 44.0)
    tap = filter_audio(rng.normal(size=len(t)), [1100, 3600], "bandpass") * np.exp(
        -t * 165.0
    )
    return (0.65 * body + 0.22 * chime + 0.28 * tap) * env(t, 0.0015, 0.035)


def sfx_hook_pop(freq=587.33):
    """Crisp tactile glass-wood pop tuned to A minor for the spatial deck cascade."""
    t = clock(0.048)
    tone = np.sin(TAU * freq * t * np.exp(-t * 4.5)) * np.exp(-t * 95.0)
    click = filter_audio(rng.normal(size=len(t)), [1800, 5600], "bandpass") * np.exp(
        -t * 220.0
    )
    return (0.58 * tone + 0.42 * click) * env(t, 0.001, 0.016)


def sfx_error_thud():
    """Visceral click + heavy muted double-knock recoil for 'Only 1 Gmail supported.'"""
    t = clock(0.21)
    # Crisp initial pointer click right at frame 203
    click = filter_audio(rng.normal(size=len(t)), [2200, 6200], "bandpass") * np.exp(
        -t * 240.0
    )
    f1 = 122.0 - 62.0 * (1.0 - np.exp(-t / 0.022))
    body1 = np.tanh(1.35 * np.sin(TAU * np.cumsum(f1) / RATE)) * np.exp(-t * 22.0)
    tap1 = filter_audio(rng.normal(size=len(t)), [620, 2100], "bandpass") * np.exp(
        -t * 130.0
    )
    hit1 = 0.36 * click + 0.94 * body1 + 0.34 * tap1

    dt = np.maximum(0.0, t - 0.048)
    mask = (t >= 0.048).astype(np.float64)
    f2 = 94.0 - 44.0 * (1.0 - np.exp(-dt / 0.022))
    body2 = np.tanh(1.25 * np.sin(TAU * np.cumsum(f2 * mask) / RATE)) * np.exp(-dt * 25.0) * mask
    tap2 = (
        filter_audio(rng.normal(size=len(t)), [480, 1650], "bandpass")
        * np.exp(-dt * 140.0)
        * mask
    )
    return (hit1 + 0.74 * body2 + 0.26 * tap2) * env(t, 0.0012, 0.04)


def sfx_polarity_tick(accent=1.0):
    """Crisp architectural polarity cut hit for 'One GitHub.' / 'One Outlook.'"""
    t = clock(0.075)
    f = 165.0 * np.exp(-t * 26.0) + 55.0
    thump = np.sin(TAU * np.cumsum(f) / RATE) * np.exp(-t * 52.0)
    snap = filter_audio(rng.normal(size=len(t)), [1500, 5400], "bandpass") * np.exp(
        -t * 175.0
    )
    return accent * (0.74 * thump + 0.48 * snap) * env(t, 0.001, 0.02)


def sfx_intake_riser(dur_sec):
    """Smooth stereo reverse-air suction whoosh into the Cobalt Beat Drop."""
    t = clock(dur_sec)
    u = t / t[-1]
    raw = rng.normal(size=(len(t), 2))
    lo_air = filter_audio(raw, [180, 760], "bandpass")
    mid_air = filter_audio(raw, [620, 2400], "bandpass")
    hi_air = filter_audio(raw, [1800, 5600], "bandpass")
    air = (
        lo_air * ((1.0 - u) ** 1.15)[:, None]
        + mid_air * (1.28 * np.sin(np.pi * u))[:, None]
        + hi_air * (u**1.85)[:, None]
    )
    freq_sweep = 92.0 + 148.0 * (u**1.75)
    sub_swell = np.sin(TAU * np.cumsum(freq_sweep) / RATE) * (u**2.3)
    swell = (u**1.85) * (np.sin(np.pi * u) ** 0.22)
    pocket = np.clip((t[-1] - t) / 0.0022, 0.0, 1.0)
    return (0.52 * air + 0.16 * sub_swell[:, None]) * (swell * pocket)[:, None]


def sfx_drop_shockwave():
    """Tight cinema sub-shockwave (55 Hz A1) + crisp transient burst for Beat 3 Cobalt Drop."""
    t = clock(0.28)
    f = 55.0 + 72.0 * np.exp(-t / 0.018)
    sub = np.tanh(1.45 * np.sin(TAU * np.cumsum(f) / RATE)) * np.exp(-t * 11.5)
    snap = filter_audio(rng.normal(size=len(t)), [1600, 6200], "bandpass") * np.exp(
        -t * 185.0
    )
    air = filter_audio(rng.normal(size=(len(t), 2)), [700, 3800], "bandpass") * (
        np.exp(-t * 16.0)[:, None]
    )
    mono = (0.72 * sub + 0.36 * snap) * env(t, 0.001, 0.05)
    return mono[:, None] + 0.18 * air * env(t, 0.002, 0.08)[:, None]


def sfx_glass_click():
    """Crisp Apple-glass click + high crystalline confirmation tick for 'Copied ✓'."""
    t = clock(0.11)
    click = filter_audio(rng.normal(size=len(t)), [2400, 7000], "bandpass") * np.exp(
        -t * 250.0
    )
    ping1 = np.sin(TAU * 1318.51 * t) * np.exp(-t * 58.0)
    dt = np.maximum(0.0, t - 0.022)
    mask = (t >= 0.022).astype(np.float64)
    ping2 = np.sin(TAU * 1760.0 * dt) * np.exp(-dt * 44.0) * mask
    return (0.48 * click + 0.34 * ping1 + 0.38 * ping2) * env(t, 0.0008, 0.025)


def sfx_fiber_shimmer():
    """Optical fiber surge & magnetic core lock for Beat 3 hubSnap ('One MCP endpoint.')."""
    t = clock(0.24)
    # Crisp optical lock transient right at frame 465
    click = filter_audio(rng.normal(size=len(t)), [2000, 6800], "bandpass") * np.exp(
        -t * 190.0
    )
    core = np.sin(TAU * (220.0 * np.exp(-t * 18.0) + 110.0) * t) * np.exp(-t * 28.0)
    # Stereo crystalline fiber shimmer (A minor chord overtones)
    shimmer_l = (
        0.45 * np.sin(TAU * 440.0 * t)
        + 0.35 * np.sin(TAU * 659.25 * t + 0.3)
        + 0.25 * np.sin(TAU * 1318.51 * t + 0.7)
    ) * np.exp(-t * 14.0)
    shimmer_r = (
        0.45 * np.sin(TAU * 441.2 * t + 0.2)
        + 0.35 * np.sin(TAU * 880.0 * t + 0.5)
        + 0.25 * np.sin(TAU * 1567.98 * t + 1.0)
    ) * np.exp(-t * 14.5)
    air = filter_audio(rng.normal(size=(len(t), 2)), [2400, 7200], "bandpass") * (
        np.exp(-t * 22.0)[:, None]
    )
    center = 0.48 * click + 0.42 * core
    out = np.column_stack([center + 0.36 * shimmer_l, center + 0.36 * shimmer_r]) + 0.20 * air
    return out * env(t, 0.001, 0.055)[:, None]


def sfx_arp_chime(freq):
    """Pure crystalline A-minor arpeggio chime for the 5 sequential AI beams."""
    t = clock(0.24)
    tone = (
        0.68 * np.sin(TAU * freq * t) * np.exp(-t * 18.0)
        + 0.24 * np.sin(TAU * freq * 2.0 * t + 0.15) * np.exp(-t * 36.0)
        + 0.10 * np.sin(TAU * freq * 3.0 * t + 0.4) * np.exp(-t * 58.0)
    )
    pluck = filter_audio(rng.normal(size=len(t)), [2600, 7400], "bandpass") * np.exp(
        -t * 230.0
    )
    return (tone + 0.16 * pluck) * env(t, 0.001, 0.05)


def sfx_key_tap(pitch=1.0):
    """Authentic crisp tactile low-profile mechanical keycap tap."""
    t = clock(0.028)
    thock = np.sin(TAU * 360.0 * pitch * t * np.exp(-t * 16.0)) * np.exp(-t * 145.0)
    tick = filter_audio(rng.normal(size=len(t)), [1650, 4800], "bandpass") * np.exp(
        -t * 270.0
    )
    return (0.48 * thock + 0.52 * tick) * env(t, 0.0007, 0.008)


def sfx_send_thump():
    """Satisfying tactile Enter/Send thump + crisp glass return click."""
    t = clock(0.14)
    f = 165.0 - 102.0 * (1.0 - np.exp(-t / 0.015))
    thump = np.tanh(1.2 * np.sin(TAU * np.cumsum(f) / RATE)) * np.exp(-t * 36.0)
    click = filter_audio(rng.normal(size=len(t)), [1900, 6200], "bandpass") * np.exp(
        -t * 220.0
    )
    confirm = np.sin(TAU * 880.0 * t) * np.exp(-t * 52.0)
    return (0.82 * thump + 0.46 * click + 0.24 * confirm) * env(t, 0.001, 0.025)


def sfx_source_ping(freq):
    """Crisp crystalline UI scan chime tuned to the track's A minor harmony."""
    t = clock(0.22)
    tone = (
        0.70 * np.sin(TAU * freq * t) * np.exp(-t * 22.0)
        + 0.24 * np.sin(TAU * freq * 2.0 * t + 0.2) * np.exp(-t * 42.0)
    )
    air = filter_audio(rng.normal(size=len(t)), [2200, 6800], "bandpass") * np.exp(
        -t * 185.0
    )
    return (tone + 0.16 * air) * env(t, 0.0012, 0.04)


def sfx_magnetic_lock():
    """Heavy magnetic vault lock-clasp for the crimson Firewall Bar (privateBadge)."""
    t = clock(0.18)
    # Initial ceramic-metal clasp snap
    clasp1 = filter_audio(rng.normal(size=len(t)), [2100, 6400], "bandpass") * np.exp(
        -t * 230.0
    )
    ring1 = np.sin(TAU * 1174.66 * t) * np.exp(-t * 85.0)
    # Weighted magnetic bolt seal at +28ms
    dt = np.maximum(0.0, t - 0.028)
    mask = (t >= 0.028).astype(np.float64)
    f = 138.0 - 78.0 * (1.0 - np.exp(-dt / 0.014))
    bolt = np.tanh(1.35 * np.sin(TAU * np.cumsum(f * mask) / RATE)) * np.exp(-dt * 34.0) * mask
    clasp2 = (
        filter_audio(rng.normal(size=len(t)), [750, 2900], "bandpass")
        * np.exp(-dt * 155.0)
        * mask
    )
    return (0.44 * clasp1 + 0.20 * ring1 + 0.92 * bolt + 0.36 * clasp2) * env(
        t, 0.001, 0.032
    )


def sfx_stream_pop(freq):
    """Soft liquid-clean chunk-stream arrival pop for Codex reply lines."""
    t = clock(0.09)
    tone = np.sin(TAU * freq * t * (1.0 + 0.08 * np.exp(-t * 60.0))) * np.exp(-t * 46.0)
    soft_air = filter_audio(rng.normal(size=len(t)), [1600, 4400], "bandpass") * np.exp(
        -t * 190.0
    )
    return (0.68 * tone + 0.22 * soft_air) * env(t, 0.0015, 0.02)


def sfx_toggle_clunk():
    """Heavy luxury physical switch detent click + damped mechanical clunk (Read -> Off)."""
    t = clock(0.12)
    # Sharp hardware switch detent
    detent = filter_audio(rng.normal(size=len(t)), [2000, 6400], "bandpass") * np.exp(
        -t * 240.0
    )
    # Weighted downward chassis clunk
    f = 158.0 - 98.0 * (1.0 - np.exp(-t / 0.015))
    body = np.tanh(1.35 * np.sin(TAU * np.cumsum(f) / RATE)) * np.exp(-t * 40.0)
    # Tiny secondary settle click at +24ms
    dt = np.maximum(0.0, t - 0.024)
    mask = (t >= 0.024).astype(np.float64)
    settle = (
        filter_audio(rng.normal(size=len(t)), [900, 3200], "bandpass")
        * np.exp(-dt * 180.0)
        * mask
    )
    return (0.52 * detent + 0.92 * body + 0.30 * settle) * env(t, 0.0009, 0.024)


def sfx_revoke_hydraulic():
    """Two-stage hydraulic magnetic Revoke latch (click + pressurized release -> heavy cutoff bolt)."""
    t = clock(0.21)
    # Stage 1: actuator click + pressurized micro-hiss
    click1 = filter_audio(rng.normal(size=len(t)), [2300, 6800], "bandpass") * np.exp(
        -t * 230.0
    )
    ping1 = np.sin(TAU * 987.77 * t) * np.exp(-t * 95.0)
    hiss = (
        filter_audio(rng.normal(size=len(t)), [1800, 5600], "bandpass")
        * np.clip(t / 0.006, 0, 1)
        * np.clip((0.042 - t) / 0.012, 0, 1)
    )
    # Stage 2 (+38ms): heavy magnetic cutoff bolt slam
    dt = np.maximum(0.0, t - 0.038)
    mask = (t >= 0.038).astype(np.float64)
    f = 178.0 - 122.0 * (1.0 - np.exp(-dt / 0.015))
    lock_body = (
        np.tanh(1.50 * np.sin(TAU * np.cumsum(f * mask) / RATE))
        * np.exp(-dt * 26.0)
        * mask
    )
    click2 = (
        filter_audio(rng.normal(size=len(t)), [780, 3200], "bandpass")
        * np.exp(-dt * 140.0)
        * mask
    )
    return (
        0.48 * click1 + 0.24 * ping1 + 0.22 * hiss + 0.96 * lock_body + 0.42 * click2
    ) * env(t, 0.001, 0.038)


def sfx_pre_slam_suction(dur_sec=0.090):
    """Subtle tight reverse-air pre-hit suction leading into each Beat 5c cinema slam."""
    t = clock(dur_sec)
    u = t / max(t[-1], 1e-6)
    raw = rng.normal(size=(len(t), 2))
    air = filter_audio(raw, [550, 3400], "bandpass")
    swell = (u**2.4) * np.clip((t[-1] - t) / 0.002, 0.0, 1.0)
    return 0.42 * air * swell[:, None]


def sfx_sub_slam(accent=1.0):
    """Bigger, tighter 55 Hz (A1) cinema sub-impact with crisp chest-punch transient."""
    t = clock(0.36)
    f = 55.0 + 92.0 * np.exp(-t / 0.017)
    sub = np.sin(TAU * np.cumsum(f) / RATE) * np.exp(-t * 8.2)
    punch = np.tanh(1.68 * sub)
    chest = np.sin(TAU * (225.0 * np.exp(-t * 36.0) + 88.0) * t) * np.exp(-t * 44.0)
    crack_stereo = filter_audio(rng.normal(size=(len(t), 2)), [520, 4400], "bandpass") * (
        np.exp(-t * 110.0)[:, None]
    )
    center = (0.98 * punch + 0.44 * chest) * env(t, 0.001, 0.07)
    return accent * (center[:, None] + 0.34 * crack_stereo * env(t, 0.001, 0.04)[:, None])


def sfx_twilight_shimmer():
    """Warm stereo A-minor9 twilight shimmer blooming into the night switchyard finale."""
    t = clock(2.60)
    pad_l = (
        0.46 * np.sin(TAU * 220.0 * t + 0.2) * np.exp(-t * 1.05)
        + 0.32 * np.sin(TAU * 329.63 * t + 0.5) * np.exp(-t * 1.15)
        + 0.16 * np.sin(TAU * 493.88 * t + 0.9) * np.exp(-t * 1.35)
    )
    pad_r = (
        0.46 * np.sin(TAU * 220.4 * t + 0.4) * np.exp(-t * 1.05)
        + 0.32 * np.sin(TAU * 440.0 * t + 0.1) * np.exp(-t * 1.20)
        + 0.16 * np.sin(TAU * 659.25 * t + 0.7) * np.exp(-t * 1.40)
    )
    air = filter_audio(rng.normal(size=(len(t), 2)), [1800, 4800], "bandpass") * (
        0.05 * np.exp(-t * 1.6)[:, None]
    )
    return (np.column_stack([pad_l, pad_r]) + air) * env(t, 0.04, 0.95)[:, None]


def sfx_glint_sheen(dur_sec=0.46):
    """Feather-light diagonal specular CTA pill sheen sweeping L->R before hold."""
    t = clock(dur_sec)
    u = t / max(t[-1], 1e-6)
    shape = np.sin(np.pi * u) ** 1.8
    raw = rng.normal(size=len(t))
    sheen = filter_audio(raw, [2600, 6400], "bandpass")
    glass = 0.28 * np.sin(TAU * 1318.51 * t) + 0.16 * np.sin(TAU * 1760.0 * t + 0.3)
    mono = (0.55 * sheen + glass) * shape * env(t, 0.02, 0.08)
    pan_curve = -0.45 + 0.90 * u
    angle = (pan_curve + 1.0) * np.pi / 4.0
    return np.column_stack([mono * np.cos(angle), mono * np.sin(angle)])


def build_sfx_bus():
    sfx = np.zeros((N, 2), dtype=np.float64)

    # --- Beat 1: Staccato word-flash micro-punches + hook settle + deck pull-back & pop cascade ---
    wf_pitches = [0.94, 1.00, 1.06, 1.14]
    wf_pans = [-0.18, 0.18, -0.14, 0.14]
    for frame, pitch, pan in zip(C["wordFlashes"], wf_pitches, wf_pans):
        place_frame(sfx, frame, sfx_word_punch(pitch), 0.17, pan)

    place_frame(sfx, C["hookLine"], sfx_hook_settle(), 0.13, 0.0)
    place_frame(
        sfx,
        C["lifeSplit"] - 3,
        sfx_camera_whoosh(0.26, "out", 0.0, 0.0, weight=0.95),
        0.13,
    )

    chip_freqs = [440.00, 493.88, 523.25, 587.33, 659.25, 783.99]
    for idx, (frame, freq) in enumerate(zip(C["hookChips"], chip_freqs)):
        pan = -0.36 + 0.144 * idx
        place_frame(sfx, frame, sfx_hook_pop(freq), 0.11, pan)

    # --- Beat 2: 1.95x macro dolly whoosh + heavy recoil double-knock + polarity hits + riser ---
    place_frame(
        sfx,
        C["macroSettings"],
        sfx_camera_whoosh(0.28, "in", 0.0, -0.22, weight=1.0),
        0.15,
    )
    place_frame(sfx, C["addGmail"], sfx_error_thud(), 0.31, 0.06)
    place_frame(sfx, C["oneGithub"], sfx_polarity_tick(1.00), 0.19, -0.18)
    place_frame(sfx, C["oneOutlook"], sfx_polarity_tick(1.08), 0.21, 0.18)

    # Stereo reverse-air suction riser directly into the Beat 3 Cobalt Drop
    b_samp = C["intake"] * STEP
    d_samp = C["drop"] * STEP
    riser = sfx_intake_riser((d_samp - b_samp) / RATE)
    sfx[b_samp:d_samp] += riser * 0.46

    # --- Beat 3: Drop shockwave + glass endpoint copy + optical fiber shimmer + 5-note Am7 arp + Codex punch-zoom ---
    place_frame(sfx, C["drop"], sfx_drop_shockwave(), 0.28, 0.0)
    place_frame(sfx, C["endpointCopy"], sfx_glass_click(), 0.17, 0.10)
    place_frame(sfx, C["connectOnce"], sfx_hook_pop(659.25), 0.09, -0.14)
    place_frame(sfx, C["hubSnap"], sfx_fiber_shimmer(), 0.24, 0.0)

    # 5-note ascending A-minor crystalline arpeggio (hubFan + 0, 3, 6, 9, 12f)
    arp_notes = [880.00, 1046.50, 1318.51, 1567.98, 1760.00]
    arp_pans = [-0.42, -0.21, 0.0, 0.21, 0.42]
    for i, (freq, pan) in enumerate(zip(arp_notes, arp_pans)):
        place_frame(sfx, C["hubFan"] + i * 3, sfx_arp_chime(freq), 0.165 + 0.010 * i, pan)

    # 15f kinetic camera punch-zoom straight into Codex badge bridging into Beat 4
    place_frame(
        sfx,
        C["zoomToCodex"],
        sfx_camera_whoosh(0.26, "in", 0.20, 0.0, weight=1.18),
        0.25,
    )
    place_frame(sfx, S["proof"], sfx_word_punch(0.88), 0.12, 0.0)

    # --- Beat 4: Brisk keyboard burst + tactile Send thump + source pings + magnetic firewall lock + stream pops ---
    prompt_t0 = C["prompt"] / FPS
    prompt_t1 = C["promptEnd"] / FPS
    sec = prompt_t0
    while sec < prompt_t1:
        place(
            sfx,
            sec,
            sfx_key_tap(rng.uniform(0.91, 1.11)),
            rng.uniform(0.052, 0.078),
            rng.uniform(-0.20, 0.20),
        )
        sec += rng.uniform(0.050, 0.068)

    place_frame(sfx, C["promptSend"], sfx_send_thump(), 0.30, 0.08)
    place_frame(
        sfx,
        C["promptSend"] + 2,
        sfx_camera_whoosh(0.24, "out", 0.0, 0.0, weight=0.75),
        0.11,
    )

    for i, (frame, freq) in enumerate(zip(C["sources"], [880.00, 1046.50, 1318.51])):
        place_frame(sfx, frame, sfx_source_ping(freq), 0.19, -0.24 + 0.24 * i)

    place_frame(sfx, C["privateBadge"], sfx_magnetic_lock(), 0.32, -0.06)

    reply_freqs = [523.25, 587.33, 659.25]
    for r_start, r_end, freq in zip(C["reply"], C["replyEnd"], reply_freqs):
        place_frame(sfx, r_start, sfx_stream_pop(freq), 0.145, 0.10)
        t_tick = r_start / FPS + 0.065
        while t_tick < r_end / FPS:
            place(
                sfx,
                t_tick,
                sfx_key_tap(rng.uniform(1.06, 1.18)),
                rng.uniform(0.024, 0.038),
                rng.uniform(-0.14, 0.14),
            )
            t_tick += rng.uniform(0.085, 0.115)

    place_frame(sfx, C["caption"], sfx_stream_pop(880.00), 0.075, 0.0)

    # --- Beat 5: 2.20x macro toggle + whip-pan hydraulic Revoke + 3 pre-suction 55 Hz cinema slams ---
    place_frame(
        sfx,
        C["macroToggle"],
        sfx_camera_whoosh(0.30, "in", 0.0, 0.26, weight=1.05),
        0.17,
    )
    place_frame(sfx, C["toggleOff"], sfx_toggle_clunk(), 0.37, 0.14)
    place_frame(
        sfx,
        C["keepPersonal"],
        sfx_camera_whoosh(0.24, "out", 0.22, 0.0, weight=0.80),
        0.11,
    )

    # Continuous horizontal whip-pan onto Devin + 2.05x macro dolly
    place_frame(
        sfx,
        C["devinView"] - 2,
        sfx_camera_whoosh(0.24, "whip", -0.78, 0.78, weight=1.22),
        0.30,
    )
    place_frame(sfx, C["revoke"], sfx_revoke_hydraulic(), 0.35, 0.12)
    place_frame(
        sfx,
        C["cutOffAi"],
        sfx_camera_whoosh(0.24, "out", 0.18, 0.0, weight=0.80),
        0.10,
    )

    # 3 cinema sub-impacts with subtle 90ms pre-hit air suction
    for idx, frame in enumerate(C["slams"]):
        pre_sec = frame / FPS - 0.090
        place(sfx, pre_sec, sfx_pre_slam_suction(0.090), 0.15 + 0.02 * idx)
        accent = [0.98, 1.05, 1.14][idx]
        place_frame(sfx, frame, sfx_sub_slam(accent), 0.42, 0.0)

    # --- Beat 6: Wide finale sweep + warm twilight shimmer + specular CTA pill glint ---
    place_frame(
        sfx,
        S["finale"] - 4,
        sfx_camera_whoosh(0.34, "out", 0.0, 0.0, weight=0.95),
        0.15,
    )
    place_frame(sfx, S["finale"], sfx_twilight_shimmer(), 0.075, 0.0)
    place_frame(sfx, C["glint"], sfx_glint_sheen(0.46), 0.065, 0.0)

    # Tight modern studio early-reflection micro-room glue on the Foley bus
    room_len = round(0.40 * RATE)
    t_ir = np.arange(room_len) / RATE
    ir = np.zeros((room_len, 2), dtype=np.float64)
    for sec_tap, left, right in [
        (0.007, 0.26, 0.10),
        (0.014, 0.11, 0.25),
        (0.023, 0.17, -0.09),
        (0.032, -0.08, 0.16),
    ]:
        ir[round(sec_tap * RATE)] += [left, right]
    ir += filter_audio(rng.normal(size=(room_len, 2)), [300, 4800], "bandpass") * (
        0.042 * np.exp(-t_ir / 0.10)
    )[:, None]
    ir /= np.sqrt(np.sum(ir**2, axis=0)) + 1e-12

    wet = np.zeros_like(sfx)
    for ch in range(2):
        wet[:, ch] = signal.oaconvolve(sfx[:, ch], ir[:, ch], mode="full")[:N]
    sfx_total = sfx + 0.15 * wet

    # Keep the 0.150s silent breath window [silence : intake] strictly zeroed
    a, b = C["silence"] * STEP, C["intake"] * STEP
    sfx_total[a - 240 : a] *= np.linspace(1.0, 0.0, 240)[:, None]
    sfx_total[a:b] = 0.0

    # Smooth tail fade and clean frame-0 micro-ramp
    sfx_total[:72] *= np.linspace(0.0, 1.0, 72)[:, None]
    tail_fade = round(0.35 * RATE)
    sfx_total[-tail_fade:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, tail_fade)))[
        :, None
    ]
    sfx_total[-64:] *= np.linspace(1.0, 0.0, 64)[:, None]
    return sfx_total


def loudness_lufs(x):
    """ITU-R BS.1770-4 integrated loudness at 48 kHz with absolute & relative gating."""
    k = signal.lfilter(
        [1.53512485958697, -2.69169618940638, 1.19839281085285],
        [1.0, -1.69065929318241, 0.73248077421585],
        x,
        axis=0,
    )
    k = signal.lfilter(
        [1.0, -2.0, 1.0],
        [1.0, -1.99004745483398, 0.99007225036621],
        k,
        axis=0,
    )
    energy = np.sum(k**2, axis=1)
    hop = RATE // 10
    blocks = np.array(
        [energy[i : i + 4 * hop].mean() for i in range(0, len(energy) - 4 * hop + 1, hop)]
    )
    abs_gate = blocks[blocks > 10 ** ((-70.0 + 0.691) / 10.0)]
    rel_thresh = abs_gate.mean() / 10.0
    return float(-0.691 + 10.0 * np.log10(abs_gate[abs_gate > rel_thresh].mean()))


def true_peak_db(x):
    up = signal.resample_poly(x, 4, 1, axis=0)
    return float(20.0 * np.log10(np.max(np.abs(up)) + 1e-12))


def lookahead_limit(x, ceiling_db=CEILING_DBTP):
    """Stereo-linked 4x-oversampled 5 ms lookahead limiter with 80 ms release."""
    block = 48  # 1 ms blocks
    pad = (block - (len(x) % block)) % block
    xp = np.pad(x, ((0, pad), (0, 0)))
    up = signal.resample_poly(xp, 4, 1, axis=0)
    block_peaks = np.abs(up).max(axis=1).reshape(-1, block * 4).max(axis=1)

    look_blocks = 5
    upcoming = np.maximum.reduce(
        [
            np.pad(block_peaks, (0, look_blocks))[i : i + len(block_peaks)]
            for i in range(look_blocks + 1)
        ]
    )
    ceiling = 10 ** (ceiling_db / 20.0)
    want = np.minimum(1.0, ceiling / np.maximum(upcoming, 1e-12))
    gain = np.ones_like(want)
    decay = np.exp(-0.001 / 0.080)
    for i in range(len(gain)):
        prev = gain[i - 1] if i else 1.0
        gain[i] = min(want[i], 1.0 - (1.0 - prev) * decay)

    sample_gain = np.interp(np.arange(len(x)) / block, np.arange(len(gain)), gain)
    limited = x * sample_gain[:, None]
    tp = true_peak_db(limited)
    if tp > ceiling_db:
        limited *= 10 ** ((ceiling_db - tp) / 20.0)
    return limited


def master_audio(mix):
    """Master cleanly to -14.00 LUFS integrated and -1.90 dBTP (leaving >=0.7 dB AAC margin)."""
    a, b = C["silence"] * STEP, C["intake"] * STEP
    # Zero-delay symmetric 15.5 kHz FIR LP + DC removal avoids causal phase ringing
    # and keeps AAC MDCT Gibbs overshoot cleanly below -1.20 dBTP.
    lp_taps = signal.firwin(129, 15500.0, fs=RATE)
    cleaned = signal.oaconvolve(mix, lp_taps[:, None], mode="same", axes=0)
    cleaned -= np.mean(cleaned, axis=0, keepdims=True)
    cleaned[a - 96 : a] *= np.linspace(1.0, 0.0, 96)[:, None]
    cleaned[a:b] = 0.0
    cleaned[:48] *= np.linspace(0.0, 1.0, 48)[:, None]
    cleaned[-64:] *= np.linspace(1.0, 0.0, 64)[:, None]

    drive_db = TARGET_LUFS - loudness_lufs(cleaned)
    master = lookahead_limit(cleaned * 10 ** (drive_db / 20.0), CEILING_DBTP)
    for _ in range(4):
        err = TARGET_LUFS - loudness_lufs(master)
        if abs(err) < 0.02:
            break
        drive_db += err
        master = lookahead_limit(cleaned * 10 ** (drive_db / 20.0), CEILING_DBTP)
    master[a:b] = 0.0
    return master


def write_wav_24bit(path, audio):
    clipped = np.clip(audio, -0.999999, 0.999999)
    pcm = np.ascontiguousarray(np.rint(clipped * (2**23 - 1)), dtype="<i4")
    packed = pcm.view(np.uint8).reshape(-1, 4)[:, :3].copy()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 3, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(packed.tobytes())


def main():
    src = decode_source_mp3()
    bed = build_music_bed(src)
    sfx = build_sfx_bus()
    mix = bed + sfx
    master = master_audio(mix)
    write_wav_24bit(OUTPUT_WAV, master)

    if LEGACY_WAV.exists():
        LEGACY_WAV.unlink()

    lufs = loudness_lufs(master)
    tp = true_peak_db(master)
    dbfs = 20.0 * np.log10(np.max(np.abs(master)) + 1e-12)
    breath_s = (C["intake"] - C["silence"]) / FPS
    print(
        f"{OUTPUT_WAV.name} | {N / RATE:.3f}s ({S['end']}f @ {FPS}fps, {BPM} BPM) | "
        f"24-bit 48kHz stereo | {lufs:.2f} LUFS | {tp:.2f} dBTP | {dbfs:.2f} dBFS | "
        f"{breath_s:.3f}s silent breath"
    )


if __name__ == "__main__":
    main()
