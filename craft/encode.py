"""Encode a flattened, zero-based PNG sequence and optional final audio to MP4."""

import argparse
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path


def check_frames(folder, count):
    size = None
    for i in range(count):
        frame = folder / f"{i:06d}.png"
        with frame.open("rb") as f:
            header = f.read(24)
        if (len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n"
                or header[12:16] != b"IHDR"):
            raise ValueError(f"Invalid PNG: {frame.name}")
        width, height = struct.unpack(">II", header[16:])
        if not width or not height or width % 2 or height % 2:
            raise ValueError(f"Expected even width and height: {frame.name}")
        if size and size != (width, height):
            raise ValueError(f"Frame size changed: {frame.name}")
        size = width, height
    if (folder / f"{count:06d}.png").exists():
        raise ValueError("Sequence longer than --frames, check the output folder")


def streams(file):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(file.resolve())
    ]))["streams"]


def encode(args):
    check_frames(args.folder, args.frames)
    seconds = args.frames / args.fps
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", "-framerate",
           str(args.fps), "-start_number", "0", "-i", str(args.folder.resolve() / "%06d.png")]
    if args.audio:
        track = next((s for s in streams(args.audio) if s["codec_type"] == "audio"), None)
        if not track or abs(float(track.get("duration", -1)) - seconds) > 1 / args.fps:
            raise ValueError("Supply a mix matching the duration of the sequence (within one frame)")
        cmd += ["-i", str(args.audio.resolve())]
    if args.srt:
        cmd += ["-f", "srt", "-i", str(args.srt.resolve())]
    cmd += ["-map", "0:v:0", "-c:v", "libx264", "-crf", str(args.crf),
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    if args.audio:
        cmd += ["-map", "1:a:0", "-af", f"atrim=end={seconds}", "-c:a", "aac", "-b:a", "192k"]
    if args.srt:
        cmd += ["-map", "2:s:0" if args.audio else "1:s:0", "-c:s", "mov_text"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        mp4 = Path(tmp) / "output.mp4"
        subprocess.run(cmd + ["-map_metadata", "-1", "-movflags",
                              "+faststart", str(mp4)], check=True)
        tracks = {s["codec_type"]: s for s in streams(mp4)}
        if int(tracks["video"]["nb_frames"]) != args.frames:
            raise ValueError("Unexpected encoded frame count")
        if args.audio and abs(float(tracks["audio"]["duration"]) - seconds) > 1 / args.fps:
            raise ValueError("Unexpected encoded audio duration")
        if args.srt and ("subtitle" not in tracks or float(tracks["subtitle"]["duration"]) > seconds + .001):
            raise ValueError("Check subtitle timing against the sequence")
        # Publish only a finished file, without replacing another render.
        with mp4.open("rb") as src, args.out.open("xb") as dest:
            shutil.copyfileobj(src, dest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--frames", required=True, type=int)
    p.add_argument("--fps", required=True, type=int)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--crf", type=int, default=17)
    p.add_argument("--audio", type=Path)
    p.add_argument("--srt", type=Path)
    args = p.parse_args()
    if args.frames < 1 or args.fps < 1 or not 0 <= args.crf <= 51:
        p.error("Check --frames, --fps and --crf")
    if args.out.suffix.lower() != ".mp4" or args.out.exists():
        p.error("Choose a new .mp4 file")
    try:
        encode(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
