"""Estimate beats, strong onsets and RMS from a supplied audio file."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import librosa
import numpy as np


def analyze_audio(audio_path: Path, fps: float = 30.0) -> dict[str, Any]:
    y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))

    last = max(0, math.ceil(duration * fps) - 1)
    tempo_arr, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    bpm = float(np.atleast_1d(tempo_arr)[0])
    beat_times = librosa.frames_to_time(beat_frames, sr=sr)

    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    onset_frames = librosa.onset.onset_detect(
        onset_envelope=onset_env,
        sr=sr,
        backtrack=False,
        pre_max=6,
        post_max=6,
        pre_avg=10,
        post_avg=10,
        delta=0.35,
        wait=12,
    )
    onset_times = librosa.frames_to_time(onset_frames, sr=sr)
    onset_strengths = onset_env[onset_frames] if len(onset_frames) else np.array([])
    threshold = float(np.percentile(onset_strengths, 72)) if len(onset_strengths) > 4 else 0.0
    strong_onsets = [
        {"sec": round(float(t), 3), "frame": min(last, round(float(t) * fps)), "strength": round(float(s), 2)}
        for t, s in zip(onset_times, onset_strengths)
        if float(s) >= threshold
    ]

    hop = int(sr * 0.5)
    energy_curve = []
    for start in range(0, len(y), hop):
        seg = y[start : start + hop]
        if len(seg) == 0:
            continue
        rms = float(np.sqrt(np.mean(seg * seg)))
        energy_curve.append({"sec": round(start / sr, 2), "rms": round(rms, 4)})

    return {
        "audio": audio_path.name,
        "duration_sec": round(duration, 3),
        "fps": fps,
        "bpm": round(bpm, 2),
        "beat_count": len(beat_times),
        "beats_sec": [round(float(t), 3) for t in beat_times],
        "beats_frames": [min(last, round(float(t) * fps)) for t in beat_times],
        "strong_onsets": strong_onsets,
        "energy_curve_half_sec": energy_curve,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audio", type=Path)
    p.add_argument("--fps", type=float, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if not math.isfinite(args.fps) or args.fps <= 0:
        p.error("Invalid frame rate")
    report = analyze_audio(args.audio, args.fps)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as dest:
        print(json.dumps(report, ensure_ascii=False, indent=2), file=dest)


if __name__ == "__main__":
    main()
