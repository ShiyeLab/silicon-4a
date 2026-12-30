"""Exercise the frame boundary and the exported tracks using temporary media."""

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "craft" / "encode.py"


def png(width, color):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, 32, 8, 2, 0, 0, 0)
    pixels = (b"\0" + bytes(color) * width) * 32
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


class CraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "clip.mp4"
        for i in range(8):
            (self.root / f"{i:06d}.png").write_bytes(png(48, (i * 20, 55, 200)))

    def run_encode(self, *args, ok=False):
        result = subprocess.run([sys.executable, "-B", SCRIPT, self.root, "--frames", "8",
                                 "--fps", "8", "--out", self.dest, *args],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return result.stderr

    def test_partial_motion_render_matches_full_sequence(self):
        node = shutil.which("node")
        if not node or subprocess.run([node, "-e", "require('@napi-rs/canvas')"], cwd=SCRIPT.parent,
                                      capture_output=True).returncode:
            self.skipTest("requires Node.js and @napi-rs/canvas")
        cmd = [node, SCRIPT.parent / "motion.cjs", "--frames", "9", "--width", "128", "--height", "72"]
        subprocess.run(cmd + ["--out", self.root / "all"], check=True)
        subprocess.run(cmd + ["--out", self.root / "one", "--frame", "4"], check=True)
        self.assertEqual((self.root / "all/000004.png").read_bytes(), (self.root / "one/000004.png").read_bytes())
        self.assertNotEqual((self.root / "all/000003.png").read_bytes(), (self.root / "one/000004.png").read_bytes())

    def test_unrelated_cue_does_not_change_later_foley(self):
        if subprocess.run([sys.executable, "-c", "import numpy"], capture_output=True).returncode:
            self.skipTest("requires NumPy")
        events = self.root / "events.json"
        cues = [{"type": "click", "t": .5}]
        tracks = []
        for track in ("a.wav", "b.wav"):
            events.write_text(json.dumps(cues), encoding="utf-8")
            subprocess.run([sys.executable, SCRIPT.parent / "foley.py", events, "--duration", "1",
                            "--out", self.root / track], check=True)
            with wave.open(str(self.root / track)) as src:
                tracks.append((src.readframes(24000), src.readframes(24000)))
            cues.insert(0, {"type": "key", "t": .1})
        self.assertNotEqual(tracks[0][0], tracks[1][0])
        self.assertTrue(any(tracks[0][1]))
        self.assertEqual(tracks[0][1], tracks[1][1])

    def test_invalid_sequence_and_existing_output(self):
        middle = self.root / "000004.png"
        middle.unlink()
        self.assertIn(middle.name, self.run_encode())
        middle.write_bytes(png(50, (10, 20, 30)))
        self.assertIn("size changed", self.run_encode())
        self.assertFalse(self.dest.exists())
        self.dest.write_bytes(b"old")
        self.assertIn("new .mp4", self.run_encode())
        self.assertEqual(self.dest.read_bytes(), b"old")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_export_all_frames_audio_and_captions(self):
        audio = self.root / "mix.wav"
        srt = self.root / "test.srt"
        srt.write_text("1\n00:00:00,100 --> 00:00:00,900\nTest\n", encoding="utf-8")
        for seconds in (2, 1):
            with wave.open(str(audio), "wb") as mix:
                mix.setparams((1, 2, 48000, 0, "NONE", ""))
                mix.writeframes(bytes(seconds * 48000 * 2))
            if seconds == 2:
                self.assertIn("duration", self.run_encode("--audio", audio))
                self.assertFalse(self.dest.exists())
        self.run_encode("--audio", audio, "--srt", srt, ok=True)
        probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                    "-of", "json", self.dest]))
        tracks = {s["codec_type"]: s for s in probe["streams"]}
        self.assertEqual(tracks["video"]["nb_frames"], "8")
        self.assertAlmostEqual(float(tracks["audio"]["duration"]), 1, delta=.03)
        self.assertEqual(tracks["subtitle"]["codec_name"], "mov_text")
