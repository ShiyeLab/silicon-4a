import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools" / "audit_video.py"


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 ffmpeg 和 ffprobe")
class VideoAuditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.movie = self.root / "画面.mp4"

    def make_clip(self, source, audio=False):
        args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source]
        if audio:
            args.extend(["-f", "lavfi", "-i", "anullsrc=d=2", "-c:a", "aac"])
        subprocess.run([*args, "-c:v", "mpeg4", "-movflags", "+faststart", self.movie], check=True)

    def audit(self, *args, fail=False):
        result = subprocess.run([sys.executable, "-B", TOOL, self.movie, "--out-dir", self.root, *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, int(fail), result.stderr + result.stdout)
        report = json.loads((self.root / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["video_sha256"], hashlib.sha256(self.movie.read_bytes()).hexdigest())
        self.assertEqual(report["passed"], not fail)
        self.assertEqual(bool(report["hard_errors"]), fail)
        return report

    def test_dark_hold_is_located_without_failing_silent_video(self):
        self.make_clip("color=black:s=64x48:r=10:d=4")
        report = self.audit()
        metrics = report["physics_metrics"]
        self.assertEqual(metrics["frame_count"], 40)
        self.assertEqual(metrics["stagnant_spans"][0]["duration_sec"], 4)
        self.assertEqual(metrics["dark_spans"][0]["start_sec"], 0)
        self.assertEqual(len(report["review_notes"]), 2)
        self.assertTrue(Path(report["contact_sheet"]).is_file())
        mismatch = self.audit("--size", "48x64", "--fps", "30", "--duration", "3", "--require-audio",
                              "--allow-dark", fail=True)
        self.assertEqual(len(mismatch["hard_errors"]), 4)
        self.assertEqual(len(mismatch["review_notes"]), 1)

    def test_portrait_and_video_duration_with_longer_audio(self):
        self.make_clip("color=white:s=48x64:r=10:d=1", audio=True)
        report = self.audit("--size", "48x64", "--fps", "10", "--duration", "1.1", "--require-audio")
        self.assertEqual(report["metadata"]["duration_sec"], 1)
        self.assertTrue(report["metadata"]["has_audio"])

    def test_flash_near_cut_keeps_timestamp_and_blocks(self):
        self.make_clip("color=black:s=64x48:r=10:d=1,negate=enable='eq(n,5)'")
        sheet = self.root / "cuts.json"
        sheet.write_text('{"shots":[{"start_frame":5}]}', encoding="utf-8")
        report = self.audit("--storyboard", sheet, "--allow-dark", fail=True)
        spike = report["physics_metrics"]["flicker_alerts"][0]
        self.assertTrue(spike["near_cut"])
        self.assertEqual(spike["time_sec"], 0.5)

    def test_truncated_stream_replaces_previous_pass(self):
        self.make_clip("testsrc2=s=64x48:r=10:d=1")
        self.audit()
        data = self.movie.read_bytes()
        self.movie.write_bytes(data[:len(data) // 2])
        failed = self.audit(fail=True)
        self.assertEqual(failed["metadata"]["width"], 64)
