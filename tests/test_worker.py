import contextlib
import io
import os
import shutil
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

    def test_edited_order_is_not_launched(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, "run") as run:
            task = Path(folder) / "委托.md"
            task.write_text("修改后的委托", encoding="utf8")
            task.with_name("发单.json").write_text('{"dispatch":"old"}', encoding="utf8")
            with patch.object(sys, "argv", ["worker", str(task), "--run"]), \
                    contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
                worker.main()
            self.assertIn("委托已变化", errors.getvalue())
            run.assert_not_called()

    def test_pass_only_named_api_keys(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, "run") as run:
            task = Path(folder) / "委托.md"
            task.write_text("匹配已许可的接口", encoding="utf8")
            argv = ["worker", str(task), "--run", "--pass-env", "ALLOWED_API_KEY"]
            env = dict(ALLOWED_API_KEY="test", OTHER_API_KEY="test", PATH="test")
            with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", argv):
                worker.main()
            self.assertEqual(set(run.call_args.kwargs["env"]), {"ALLOWED_API_KEY", "PATH"})
            self.assertNotIn("test", run.call_args.args[0])

    @unittest.skipUnless(shutil.which("zsh"), "需要 zsh")
    def test_zsh_startup_filters_reloaded_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            rc = Path(folder) / ".zshrc"
            rc.write_text("export OTHER_API_KEY=test ALLOWED_API_KEY=test\n"
                          'function codex() { [[ -z $OTHER_API_KEY && -n $ALLOWED_API_KEY && $1 = exec ]] }\n',
                          encoding="utf8")
            env = dict(HOME=folder, ZDOTDIR=folder, PATH="/usr/bin:/bin")
            subprocess.run(worker.command(True, ["ALLOWED_API_KEY"]), env=env,
                           cwd=folder, capture_output=True, check=True)
