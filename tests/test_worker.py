import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import worker


class WorkerTests(unittest.TestCase):
    def test_explicit_launch_and_input(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, "run") as run:
            task = Path(folder) / "执行 委托.md"
            task.write_text("渲染舞台，保留文件名 $(example)", encoding="utf-8")
            with patch.object(sys, "argv", ["worker", str(task)]):
                self.assertEqual(worker.main(), 0)
            run.assert_not_called()
            run.return_value.returncode = 7
            with patch.object(sys, "argv", ["worker", str(task), "--zsh", "--run"]):
                self.assertEqual(worker.main(), 7)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[:2], ["zsh", "-ic"])
            self.assertNotIn("example", str(cmd))
            self.assertEqual(run.call_args.kwargs["cwd"], task.resolve().parent)
            self.assertIn("$(example)", run.call_args.kwargs["input"].decode())
            self.assertEqual(worker.command(False)[:2], ["codex", "exec"])
