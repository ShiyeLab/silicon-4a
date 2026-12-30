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
            args.extend(["-f", "lavfi", "-i", "sine=d=2" if audio is True else audio, "-c:a", "aac"])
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

        self.assertTrue(any("音轨终点" in n for n in report["review_notes"]))
        self.assertLess(report["audio_metrics"]["integrated_lufs"], 0)
        self.assertLess(report["audio_metrics"]["true_peak_dbtp"], 0)

    def test_silent_track_depends_on_requested_sound(self):
        self.make_clip("color=white:s=48x64:r=10:d=2", "anullsrc=d=2")
        report = self.audit()
        self.assertTrue(report["audio_metrics"]["silent"])
        self.assertIsNone(report["audio_metrics"]["true_peak_dbtp"])
        self.assertIn("全程静音", str(report["review_notes"]))
        self.assertIn("全程静音", str(self.audit("--require-audio", fail=True)["hard_errors"]))
        self.audit("--min-lufs", "-24", fail=True)

    def test_audio_limits_and_quiet_span(self):
        self.make_clip("color=blue:s=64x48:r=10:d=2", "sine=d=2,volume=0:enable='gte(t,0.6)'")
        report = self.audit("--max-lufs", "0", "--min-lufs", "-60", "--max-true-peak", "0")
        span = report["audio_metrics"]["quiet_spans"][0]
        self.assertAlmostEqual(span["start_sec"], .6, delta=.1)
        failed = self.audit("--min-lufs", "-5", "--max-true-peak", "-36", fail=True)
        self.assertEqual(len(failed["hard_errors"]), 2)
        self.audit("--max-lufs", "-60", fail=True)

    def test_flash_near_cut_flags_review(self):
        self.make_clip("color=black:s=64x48:r=10:d=1,negate=enable='eq(n,5)'")
        sheet = self.root / "cuts.json"
        sheet.write_text('{"shots":[{"start_frame":5}]}', encoding="utf-8")
        report = self.audit("--storyboard", sheet, "--allow-dark")
        self.assertIn("切点附近", str(report["review_notes"]))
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
