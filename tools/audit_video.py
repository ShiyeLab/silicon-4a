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
        "stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration:stream_disposition=attached_pic",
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
        "fps": fps,
        "duration_sec": float(v_stream.get("duration", 0)),
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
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
        "mean_luma_yavg": round(mean_yavg, 2),
        "dark_frame_ratio": round(dark_ratio, 3),
        "darkness_alert": mean_yavg < 32 or dark_ratio > 0.40,
        "dark_spans": low_spans(yavgs, times, 26),
        "mean_motion_ydif": round(sum(ydifs) / len(ydifs), 3),
        "stagnant_spans": low_spans(ydifs, times, stagnation_ydif_threshold, max_stagnation_sec),
        "flicker_alerts": flicker_alerts,
        "flicker_alert_count": len(flicker_alerts),
    }


def check_specs(meta, args):
    errors = []
    size = f"{meta['width']}x{meta['height']}"
    if args.size and args.size != size:
        errors.append(f"画幅 {size}，委托要求 {args.size}")
    if args.fps and round(meta["fps"], 3) != round(args.fps, 3):
        errors.append(f"平均帧率 {meta['fps']:.3f}，委托要求 {args.fps:g}")
    if args.duration and abs(meta["duration_sec"] - args.duration) > 1 / meta["fps"] + 1e-6:
        errors.append(f"画面时长 {meta['duration_sec']:.3f} 秒，与委托的 {args.duration:g} 秒相差超过一帧")
    if args.require_audio and not meta["has_audio"]:
        errors.append("委托要求有音轨，实际缺少音轨")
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
    errors = report["hard_errors"]
    errors.extend(check_specs(meta, args))
    if sig["flicker_alerts"]:
        first = sig["flicker_alerts"][0]
        errors.append(f"发现 {len(sig['flicker_alerts'])} 处往复亮度尖峰，首处在 {first['time_sec']} 秒")

    notes = report["review_notes"]
    if not args.allow_dark:
        for span in sig["dark_spans"]:
            notes.append(f"{span['start_sec']}–{span['end_sec']} 秒画面偏暗，复看主体能否辨认。")
        if sig["darkness_alert"] and not sig["dark_spans"]:
            notes.append(f"全段 0–{meta['duration_sec']:.3f} 秒平均亮度偏低，复看主体能否辨认。")
    for span in sig["stagnant_spans"]:
        notes.append(f"{span['start_sec']}–{span['end_sec']} 秒画面变化较小，结合阅读和落版用时复看。")

    meta["fps"] = round(meta["fps"], 3)
    meta["duration_sec"] = round(meta["duration_sec"], 3)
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
    parser.add_argument("--require-audio", action="store_true", help="委托要求有音轨时指定")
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

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "video": str(args.video), "video_sha256": None,
        "metadata": {}, "contact_sheet": None, "dense_frames_count": 0, "physics_metrics": {},
        "requirements": {"size": args.size, "fps": args.fps, "duration_sec": args.duration,
                         "require_audio": args.require_audio},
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
    print("技术检查未通过。" if errors else "技术检查通过。", path)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
