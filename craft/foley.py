"""Place short synthesized effects on a 48 kHz stereo track."""

from __future__ import annotations

import argparse
import json
import math
import wave
from pathlib import Path

import numpy as np

SR = 48000


def fft_bandpass(stereo: np.ndarray, low_hz: float | None = None, high_hz: float | None = None) -> np.ndarray:
    n = len(stereo)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    mask = np.ones_like(freqs)
    if low_hz is not None and low_hz > 0:
        mask *= 1.0 / np.sqrt(1.0 + (low_hz / np.maximum(freqs, 1e-3)) ** 4)
    if high_hz is not None:
        mask *= 1.0 / np.sqrt(1.0 + (freqs / high_hz) ** 4)
    out = np.empty_like(stereo)
    for ch in range(2):
        out[:, ch] = np.fft.irfft(np.fft.rfft(stereo[:, ch]) * mask, n=n)
    return out


def pan_mono(sig: np.ndarray, pan: float = 0.0) -> np.ndarray:
    p = max(-1.0, min(1.0, pan))
    left = sig * math.cos((p + 1.0) * math.pi / 4.0)
    right = sig * math.sin((p + 1.0) * math.pi / 4.0)
    return np.stack([left, right], axis=1)


def foley_keystroke(rng: np.random.Generator, gain: float = 0.16, pitch: float = 1.0, pan: float = 0.0) -> np.ndarray:
    n = int(SR * 0.044)
    t = np.arange(n, dtype=np.float32) / SR
    thump = np.sin(2.0 * np.pi * (350.0 * pitch) * t) * np.exp(-t * 165.0) * 0.55
    raw_n = rng.standard_normal(n).astype(np.float32)
    click = fft_bandpass(np.stack([raw_n, raw_n], axis=1), 1650.0 * pitch, 5900.0)[:, 0] * np.exp(-t * 310.0) * 0.95
    sig = (thump + click) * (1.0 - np.exp(-t * 4400.0))
    sig = (sig / (np.max(np.abs(sig)) + 1e-6)) * gain
    return pan_mono(sig, pan)


def foley_enter_key(rng: np.random.Generator, gain: float = 0.28, pan: float = 0.0) -> np.ndarray:
    n = int(SR * 0.14)
    t = np.arange(n, dtype=np.float32) / SR
    thump = np.sin(2.0 * np.pi * (175.0 - t * 280.0) * t) * np.exp(-t * 48.0) * 0.8
    raw_n = rng.standard_normal(n).astype(np.float32)
    snap = fft_bandpass(np.stack([raw_n, raw_n], axis=1), 1100.0, 4200.0)[:, 0] * np.exp(-t * 220.0) * 0.9
    sig = (thump + snap) * (1.0 - np.exp(-t * 4500.0))
    sig = (sig / (np.max(np.abs(sig)) + 1e-6)) * gain
    return pan_mono(sig, pan)


def foley_mouse_click(rng: np.random.Generator, gain: float = 0.18, pitch: float = 1.0, pan: float = 0.0) -> np.ndarray:
    n = int(SR * 0.068)
    t = np.arange(n, dtype=np.float32) / SR
    n1 = rng.standard_normal(n).astype(np.float32)
    c1 = fft_bandpass(np.stack([n1, n1], axis=1), 1900.0 * pitch, 6800.0)[:, 0] * np.exp(-t * 360.0)
    b1 = np.sin(2.0 * np.pi * (880.0 * pitch) * t) * np.exp(-t * 280.0) * 0.35
    sig = (c1 * 1.4 + b1) * (1.0 - np.exp(-t * 5000.0))
    t2 = np.maximum(0.0, t - 0.024)
    act2 = (t >= 0.024).astype(np.float32)
    n2 = rng.standard_normal(n).astype(np.float32)
    c2 = fft_bandpass(np.stack([n2, n2], axis=1), 2400.0 * pitch, 7500.0)[:, 0] * np.exp(-t2 * 440.0) * act2
    sig = sig + c2 * 0.48
    sig = (sig / (np.max(np.abs(sig)) + 1e-6)) * gain
    return pan_mono(sig, pan)


def foley_air_whoosh(rng: np.random.Generator, dur: float = 0.65, gain: float = 0.24) -> np.ndarray:
    n = int(SR * dur)
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    env = np.maximum(0.0, np.sin(np.pi * t)) ** 2.2
    noise = rng.standard_normal((n, 2)).astype(np.float32)
    shaped = fft_bandpass(noise, 110.0, 1100.0) * env[:, None]
    shaped = (shaped / (np.max(np.abs(shaped)) + 1e-6)) * gain
    return shaped


EFFECTS = {"key": foley_keystroke, "enter": foley_enter_key, "click": foley_mouse_click, "whoosh": foley_air_whoosh}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("events", type=Path, help="JSON array of t (seconds), type and optional gain")
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, default=17)
    args = p.parse_args()
    if not math.isfinite(args.duration) or args.duration * SR < 1:
        p.error("Invalid duration")
    track = np.zeros((round(args.duration * SR), 2), dtype=np.float32)
    for event in json.loads(args.events.read_text(encoding="utf-8")):
        start = float(event["t"])
        effect = EFFECTS.get(event["type"])
        gain = float(event.get("gain", 1))
        if effect is None or not 0 <= start < len(track) / SR or not 0 <= gain <= 1:
            p.error("Invalid event: check t, type and gain (0 to 1)")
        at = round(start * SR)
        # Adding a different cue must not resample the following sounds.
        rng = np.random.default_rng([args.seed, at, *event["type"].encode("ascii")])
        clip = effect(rng) * gain
        n = min(len(clip), len(track) - at)
        if n < 1:
            p.error("Event starts after the last sample")
        track[at:at+n] += clip[:n]
    track /= max(1, float(np.max(np.abs(track))) / .95)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as dest, wave.open(dest, "wb") as wav:
        wav.setparams((2, 2, SR, 0, "NONE", ""))
        wav.writeframes((track * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    main()
