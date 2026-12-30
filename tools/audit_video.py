#!/usr/bin/env python3
"""用 ffmpeg 和 ffprobe 检查视频，输出检测结果与本次画面文件的校验值。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

YAVG_RE = re.compile(r"lavfi\.signalstats\.YAVG=([0-9.]+)")
YDIF_RE = re.compile(r"lavfi\.signalstats\.YDIF=([0-9.]+)")
PTS_RE = re.compile(r"pts_time:\s*([-+0-9.eE]+)")


def probe_video(video_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,r_frame_rate,duration,start_time:"
        "stream_disposition=attached_pic:stream_side_data=rotation",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(proc.stdout)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"
                     and not s.get("disposition", {}).get("attached_pic")), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise RuntimeError("未检测到视频流。")

    rate = v_stream.get("avg_frame_rate")
    fps = float(Fraction(rate if rate and rate != "0/0" else v_stream.get("r_frame_rate", "0")))
    if min(v_stream.get("width", 0), v_stream.get("height", 0), fps) <= 0:
        raise ValueError("无法确定有效的视频尺寸和帧率。")

    return {
        "width": int(v_stream.get("width", 0)),
        "height": int(v_stream.get("height", 0)),
        "video_codec": v_stream.get("codec_name"),
        "pixel_format": v_stream.get("pix_fmt"),
        "rotation": next((s["rotation"] for s in v_stream.get("side_data_list", []) if "rotation" in s), 0),
        "fps": fps,
        "duration_sec": float(v_stream.get("duration", 0)),
        "start_sec": float(v_stream.get("start_time", 0)),
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "audio_start_sec": float(a_stream.get("start_time", 0)) if a_stream else None,
        "audio_duration_sec": float(a_stream["duration"]) if a_stream and "duration" in a_stream else None,
    }


def build_contact_sheet(video_path: Path, out_dir: Path, duration: float, cols: int = 4, rows: int = 4) -> Path:
    total = cols * rows
    interval = max(duration / total, 0.15)
    out_img = out_dir / "contact_sheet.jpg"
    vf = f"fps=1/{interval:.4f}:round=up,scale=640:-1,tile={cols}x{rows}"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(video_path), "-map", "0:V:0", "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_img)],
        check=True,
    )
    return out_img


def export_dense_frames(video_path: Path, out_dir: Path, interval_sec: float) -> list[str]:
    frames_dir = out_dir / "dense_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("frame_*.jpg"):
        old.unlink()
    vf = f"fps=1/{interval_sec:.4f},scale=1280:-1"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(video_path), "-map", "0:V:0", "-vf", vf, "-q:v", "2", str(frames_dir / "frame_%03d.jpg")],
        check=True,
    )
    return sorted(str(p) for p in frames_dir.glob("frame_*.jpg"))


def low_spans(values, times, limit, min_seconds=0.0):
    """用解码时间戳定位连续低值区间，times 最后一项为结束时间。"""
    spans = []
    start = None
    for i, value in enumerate([*values, limit]):
        if value < limit:
            if start is None:
                start = times[i]
        elif start is not None:
            if times[i] - start >= min_seconds:
                spans.append(dict(start_sec=round(start, 3), end_sec=round(times[i], 3),
                                  duration_sec=round(times[i] - start, 3)))
            start = None
    return spans


def scan_signal_metrics(
    video_path: Path,
    fps: float,
    cut_frames: set[int],
    spike_threshold: float = 18.0,
    stagnation_ydif_threshold: float = 0.45,
    max_stagnation_sec: float = 3.5,
) -> dict[str, Any]:
    # 完整解码主画面和已有的首条音轨。用同一次解码取得每帧的时间、亮度和变化量。
    cmd = [
        "ffmpeg", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
        "-i", str(video_path), "-map", "0:V:0", "-map", "0:a:0?",
        "-vf", "scale=320:-1,format=yuv420p,signalstats,metadata=print:file=-",
        "-f", "null", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    times = list(map(float, PTS_RE.findall(raw)))
    yavgs = list(map(float, YAVG_RE.findall(raw)))
    ydifs = list(map(float, YDIF_RE.findall(raw)))
    if not times or len(times) != len(yavgs) or len(times) != len(ydifs):
        raise ValueError("未解码出有效画面或帧数据不完整。")
    times.append(times[-1] + 1 / fps)
    irregular = [{"frame": i, "time_sec": t, "interval_sec": round(t - times[i-1], 6)}
                 for i, t in enumerate(times[1:-1], 1) if abs((t - times[i-1]) * fps - 1) > 0.5]

    flicker_alerts = []
    for i in range(1, len(yavgs) - 1):
        before, after = yavgs[i] - yavgs[i - 1], yavgs[i + 1] - yavgs[i]
        if abs(before) >= spike_threshold and before * after < 0 and abs(after) >= spike_threshold * 0.65:
            flicker_alerts.append({
                "frame": i, "time_sec": round(times[i], 3),
                "near_cut": any(abs(i - cut) <= 2 for cut in cut_frames),
                "yavg_window": [round(y, 2) for y in yavgs[i - 1:i + 2]],
            })

    mean_yavg = sum(yavgs) / len(yavgs)
    dark_ratio = sum(y < 26 for y in yavgs) / len(yavgs)
    return {
        "frame_count": len(yavgs),
        "irregular_timestamps": irregular,
        "mean_luma_yavg": round(mean_yavg, 2),
        "dark_frame_ratio": round(dark_ratio, 3),
        "darkness_alert": mean_yavg < 32 or dark_ratio > 0.40,
        "dark_spans": low_spans(yavgs, times, 26),
        "mean_motion_ydif": round(sum(ydifs) / len(ydifs), 3),
        "stagnant_spans": low_spans(ydifs, times, stagnation_ydif_threshold, max_stagnation_sec),
        "flicker_alerts": flicker_alerts,
        "flicker_alert_count": len(flicker_alerts),
    }


def measure_audio(path):
    """从解码采样判断是否全静音。低电平区间和满刻度采样只供定位复听。"""
    filters = ("astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
               "ametadata=mode=print:key=lavfi.astats.Overall.Peak_level:file=-,"
               "silencedetect=noise=-60dB:d=1,ebur128=peak=true:framelog=verbose")
    run = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-i", str(path),
                          "-map", "0:a:0", "-af", filters, "-f", "null", "-"],
                         capture_output=True, text=True, errors="replace", check=True)
    times = [float(x) for x in PTS_RE.findall(run.stdout)]
    levels = [float(x) for x in re.findall(r"lavfi\.astats\.Overall\.Peak_level=(\S+)", run.stdout)]
    summary = run.stderr.rsplit("Summary:", 1)[-1]
    loudness = re.search(r"\bI:\s+([-\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(\S+) dB", summary)
    if not levels or len(times) != len(levels) or not peak or not loudness:
        raise ValueError("未能完整测量音频，请核对 FFmpeg 的 astats、silencedetect 与 ebur128 支持")
    starts = re.findall(r"silence_start: ([-+\d.eE]+)", run.stderr)
    ends = re.findall(r"silence_end: ([-+\d.eE]+)", run.stderr)
    silent = max(levels) == -math.inf
    return {
        "silent": silent,
        "integrated_lufs": None if silent else float(loudness[1]),
        "true_peak_dbtp": None if peak[1] == "-inf" else float(peak[1]),
        "sample_peak_dbfs": None if silent else max(levels),
        "full_scale_sec": [round(t, 3) for t, db in zip(times, levels) if db >= 0],
        "quiet_spans": [{"start_sec": float(a), "end_sec": float(b)} for a, b in zip(starts, ends)],
    }


def check_specs(meta, required, sound=None):
    """检查报告和登记交付使用相同的规格与精度。"""
    errors = []
    size = f"{meta['width']}x{meta['height']}"
    if required["size"] and required["size"] != size:
        errors.append(f"画幅 {size}，委托要求 {required['size']}")
    if required["fps"] and round(meta["fps"], 3) != round(required["fps"], 3):
        errors.append(f"平均帧率 {meta['fps']:.3f}，委托要求 {required['fps']:g}")
    duration = required["duration_sec"]
    if duration and abs(meta["duration_sec"] - duration) > 1 / meta["fps"] + 1e-6:
        errors.append(f"画面时长 {meta['duration_sec']:.3f} 秒，与委托的 {duration:g} 秒相差超过一帧")
    if required["require_audio"] and not meta["has_audio"]:
        errors.append("委托要求有声，实际缺少音轨")
    elif required["require_audio"] and sound and sound["silent"]:
        errors.append("首条音轨全程静音。")
    else:
        for key, limit, sign, label in (("integrated_lufs", required.get("min_lufs"), -1, "综合响度"),
                                        ("integrated_lufs", required.get("max_lufs"), 1, "综合响度"),
                                        ("true_peak_dbtp", required.get("max_true_peak"), 1, "真峰值")):
            if limit is not None:
                value = sound.get(key) if sound else None
                if value is None or sign * (value - limit) > 0:
                    errors.append(f"{label}实测 {value}，未满足约定{'上限' if sign > 0 else '下限'} {limit:g}")
    return errors


def audit(args, report):
    meta = probe_video(args.video)
    report["metadata"] = meta
    cuts = set()
    if args.storyboard and args.storyboard.exists():
        sb = json.loads(args.storyboard.read_text(encoding="utf-8"))
        cuts = {shot["start_frame"] for shot in sb["shots"] if isinstance(shot.get("start_frame"), int)}

    sig = scan_signal_metrics(args.video, meta["fps"], cuts, args.threshold,
                              max_stagnation_sec=args.max_stagnation_sec)
    report["physics_metrics"] = sig
    if not meta["duration_sec"]:
        meta["duration_sec"] = sig["frame_count"] / meta["fps"]
    sound = None
    notes = report["review_notes"]
    for flash in sig["flicker_alerts"]:
        where = "（切点附近）" if flash["near_cut"] else ""
        notes.append(f"{flash['time_sec']} 秒亮度往复突变{where}，复看是否符合转场或动作设计。")
    for event in sig["irregular_timestamps"]:
        notes.append(f"{event['time_sec']} 秒画面时间戳间隔 {event['interval_sec']} 秒，复核节奏。")
    if meta["has_audio"]:
        sound = report["audio_metrics"] = measure_audio(args.video)
        if sound["silent"]:
            if not args.require_audio:
                notes.append("首条音轨全程静音。")
        else:
            for span in sound["quiet_spans"]:
                notes.append(f"{span['start_sec']:g}–{span['end_sec']:g} 秒音量极低，复听是否为留白。")
            full = sound["full_scale_sec"]
            if full:
                notes.append(f"{full[0]} 秒起有 {len(full)} 个音频块触及满刻度，复听是否削波。")
            elif (sound["true_peak_dbtp"] or 0) > 0:
                notes.append(f"真峰值 {sound['true_peak_dbtp']} dBTP，复核输出余量。")
        delta = meta["audio_start_sec"] - meta["start_sec"]
        if abs(delta) > 1 / meta["fps"]:
            notes.append(f"音轨起点相对画面 {delta:+.3f} 秒，复核开场。")
        if meta["audio_duration_sec"] is not None:
            end = meta["audio_duration_sec"] + delta - meta["duration_sec"]
            if abs(end) > 1 / meta["fps"]:
                notes.append(f"音轨终点相对画面 {end:+.3f} 秒，复核片尾。")
    report["hard_errors"].extend(check_specs(meta, report["requirements"], sound))
    if not args.allow_dark:
        for span in sig["dark_spans"]:
            notes.append(f"{span['start_sec']}–{span['end_sec']} 秒画面偏暗，复看主体能否辨认。")
        if sig["darkness_alert"] and not sig["dark_spans"]:
            notes.append(f"全段 0–{meta['duration_sec']:.3f} 秒平均亮度偏低，复看主体能否辨认。")
    for span in sig["stagnant_spans"]:
        notes.append(f"{span['start_sec']}–{span['end_sec']} 秒画面变化较小，结合阅读和落版用时复看。")

    report["contact_sheet"] = str(build_contact_sheet(args.video, args.out_dir, meta["duration_sec"]))
    if args.dense_frames > 0:
        report["dense_frames_count"] = len(export_dense_frames(args.video, args.out_dir, args.dense_frames))
    print(f"{meta['width']}×{meta['height']}，每秒 {meta['fps']} 帧，{meta['duration_sec']} 秒，"
          f"{'有' if meta['has_audio'] else '无'}音轨，已解码 {sig['frame_count']} 帧。")


def main() -> int:
    parser = argparse.ArgumentParser(description="检查视频解码、委托规格及亮度突变，标出建议复看的片段。")
    parser.add_argument("video", type=Path, help="待审视频路径")
    parser.add_argument("--out-dir", type=Path, required=True, help="审片报告与抽帧输出目录")
    parser.add_argument("--size", help="约定的画幅，如 1920x1080")
    parser.add_argument("--fps", type=float, help="约定的平均帧率，如 30 或 23.976")
    parser.add_argument("--duration", type=float, help="约定的画面秒数，允许一帧误差")
    parser.add_argument("--require-audio", action="store_true", help="要求首条音轨有声")
    parser.add_argument("--min-lufs", type=float, help="约定的综合响度下限（LUFS）")
    parser.add_argument("--max-lufs", type=float, help="约定的综合响度上限（LUFS）")
    parser.add_argument("--max-true-peak", type=float, help="约定的真峰值上限（dBTP）")
    parser.add_argument("--storyboard", type=Path, help="标注亮度尖峰是否临近所列切点")
    parser.add_argument("--threshold", type=float, default=18.0, help="亮度反跳阈值（默认 18）")
    parser.add_argument("--max-stagnation-sec", type=float, default=3.5, help="低变化片段提示秒数（默认 3.5）")
    parser.add_argument("--allow-dark", action="store_true", help="暗场为有意安排时省略复看提示，保留测量值")
    parser.add_argument("--dense-frames", type=float, default=0.0, help="按指定秒数间隔抽帧，如 0.5")
    args = parser.parse_args()
    if args.size is not None and not re.fullmatch(r"[1-9][0-9]*x[1-9][0-9]*", args.size):
        parser.error("画幅请用宽x高表示，如 1920x1080")
    for value in (args.fps, args.duration, args.threshold, args.max_stagnation_sec):
        if value is not None and not (0 < value < math.inf):
            parser.error("帧率、时长及检测阈值须为正数。")

    limits = [x for x in (args.min_lufs, args.max_lufs, args.max_true_peak) if x is not None]
    if any(not math.isfinite(x) for x in limits):
        parser.error("响度与真峰值须为有限值")
    if args.min_lufs is not None and args.max_lufs is not None and args.min_lufs > args.max_lufs:
        parser.error("响度下限不能高于上限")
    args.require_audio = args.require_audio or bool(limits)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "version": 2,
        "video": str(args.video), "video_sha256": None,
        "metadata": {}, "contact_sheet": None, "dense_frames_count": 0, "physics_metrics": {},
        "requirements": {"size": args.size, "fps": args.fps, "duration_sec": args.duration,
                         "require_audio": args.require_audio, "min_lufs": args.min_lufs,
                         "max_lufs": args.max_lufs, "max_true_peak": args.max_true_peak},
        "hard_errors": [], "review_notes": [],
    }
    errors = report["hard_errors"]
    try:
        media_hash = hashlib.sha256()
        with args.video.open("rb") as media:
            for chunk in iter(lambda: media.read(1024 * 1024), b""):
                media_hash.update(chunk)
        report["video_sha256"] = media_hash.hexdigest()
        audit(args, report)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()[:500]
        errors.append(f"{exc.cmd[0]} 未能完成媒体检查。{detail}")
    except (OSError, ValueError, RuntimeError, ZeroDivisionError, KeyError) as exc:
        errors.append(str(exc))

    report["passed"] = not errors
    path = args.out_dir / "audit_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for note in report["review_notes"]:
        print("复看提示", note)
    for error in errors:
        print("检查失败", error, file=sys.stderr)
    print("技术检查未通过。" if errors else "已检项目通过。", path)
    print("已核对的约定", [k for k, v in report["requirements"].items() if v is not None and v is not False]
          or "未指定交付规格")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
