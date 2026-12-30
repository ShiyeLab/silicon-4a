"""用固定响应检查单图工具，不访问网络或用户配置。"""

import base64
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools" / "generate_image_openai.py"
spec = importlib.util.spec_from_file_location("generate_image_openai", TOOL)
image = importlib.util.module_from_spec(spec)
spec.loader.exec_module(image)
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


class ImageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "单张.png"
        self.env = {}
        env = patch.object(image.os, "environ", self.env)
        env.start()
        self.addCleanup(env.stop)
        factory = patch.object(image.urllib.request, "build_opener")
        self.opener = factory.start()
        self.addCleanup(factory.stop)
        self.send = self.opener.return_value.open
        self.send.return_value = io.BytesIO(json.dumps({"data": [{"b64_json": PNG}]}).encode())

    def run_cli(self, *args):
        with patch.object(sys, "argv", ["image", *args]), patch("sys.stdout", new_callable=io.StringIO) as stdout, \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            status = image.main()
        return status, stdout.getvalue() + stderr.getvalue()

    def test_offline_check_and_absent_key(self):
        self.env["OPENAI_IMAGE_MODEL"] = "configured"
        self.assertEqual(self.run_cli("--check"), (0, "OPENAI_API_KEY ABSENT\nOPENAI_IMAGE_MODEL PRESENT\n"))
        with self.assertRaises(RuntimeError):
            image.generate_image("文字", self.out)
        self.opener.assert_not_called()

    def test_file_prompt_and_explicit_model(self):
        self.env.update(OPENAI_API_KEY="dummy", OPENAI_IMAGE_MODEL="configured")
        prompt = self.out.with_suffix(".txt")
        prompt.write_text("一行\n另一行", encoding="utf-8")
        status, _ = self.run_cli("--prompt-file", str(prompt), "--out", str(self.out),
                                 "--model", "selected", "--size", "1024x1024", "--quality", "low")
        self.assertEqual(status, 0)
        self.send.assert_called_once()
        req = self.send.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.openai.com/v1/images/generations")
        self.assertEqual(json.loads(req.data), dict(model="selected", prompt="一行\n另一行",
                         n=1, output_format="png", size="1024x1024", quality="low"))
        self.assertEqual(self.out.read_bytes(), base64.b64decode(PNG))

    def test_defaults_and_no_overwrite(self):
        self.env["OPENAI_API_KEY"] = "dummy"
        self.assertEqual(image.generate_image("文字", self.out), self.out)
        self.assertEqual(json.loads(self.send.call_args.args[0].data)["model"], "gpt-image-2.5-sunburst")
        with self.assertRaises(FileExistsError):
            image.generate_image("其他", self.out)
        self.send.assert_called_once()

    def test_http_error_does_not_disclose_details_or_retry(self):
        self.env.update(OPENAI_API_KEY="dummy", OPENAI_IMAGE_MODEL="configured")
        self.send.side_effect = urllib.error.HTTPError("unused", 429, "dummy", {}, io.BytesIO(b"details"))
        self.assertEqual(self.run_cli("--prompt", "文字", "--out", str(self.out)),
                         (1, "图像接口返回 HTTP 429。请核对调用频率和账户额度。\n"))
        self.send.assert_called_once()
        self.assertEqual(json.loads(self.send.call_args.args[0].data)["model"], "configured")
        self.assertFalse(self.out.exists())

    def test_redirect_and_untrusted_or_invalid_responses(self):
        self.env["OPENAI_API_KEY"] = "dummy"
        self.send.return_value = io.BytesIO(b'{"data":[{"url":"https://example.invalid"}]}')
        with self.assertRaises(RuntimeError):
            image.generate_image("文字", self.out)
        self.assertFalse(self.out.exists())
        self.send.assert_called_once()
        handler = self.opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "https://example.invalid"))
        for encoded, fmt in ((PNG, "jpeg"), ("invalid!", "png"), ("dGV4dA==", "png")):
            with self.assertRaises(RuntimeError):
                image.decode_image(json.dumps({"data": [{"b64_json": encoded}]}).encode(), fmt)
