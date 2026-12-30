"""只用临时项目验证作品发现和本地登记。"""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import outputs


META = dict(width=640, height=360, fps=24, duration_sec=2, has_audio=False,
            video_codec="h264", audio_codec=None)


class OutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "试单"
        self.project.mkdir()
        self.log = self.project / "交付记录.jsonl"
        self.edit = "另剪/换轨版.mp4"

    def put(self, name, data=b"test"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def report(self, data, passed=True, folder="检查"):
        value = dict(video_sha256=hashlib.sha256(data).hexdigest(), passed=passed,
                     hard_errors=[] if passed else ["时长不符"], metadata=META,
                     requirements=dict(size="640x360", fps=24, duration_sec=2, require_audio=False),
                     review_notes=[], physics_metrics=dict(frame_count=48))
        self.put(folder + "/audit_report.json", json.dumps(value).encode())

    @patch.object(outputs, "probe_video", return_value=META)
    def test_inventory_uses_matching_bytes_only(self, probe):
        self.put("production/001-film/画面.mp4", b"original")
        self.put(self.edit, b"new")
        self.put("另剪/audit_report.json", b"invalid")
        self.report(b"original")
        self.report(b"new", False, "新检查")
        for folder in ["source", "production/001-film/原件", "cache", ".backup", "缓存"]:
            self.put(folder + "/素材.mp4")
        for name in ["plans/003.md", "scripts/001.md", "另剪/中文.srt", "production/画面/01.png"]:
            self.put(name)
        before = set(self.project.rglob("*"))
        result = outputs.inventory(self.project)
        self.assertEqual(before, set(self.project.rglob("*")))
        self.assertEqual(probe.call_count, 2)
        self.assertIn("暂无交付登记", result)
        self.assertNotIn("素材.mp4", result)
        self.assertIn("2 秒 · 640×360 · 24 帧/秒", result)
        self.assertIn("修改时间", result)
        self.assertIn("字节", result)
        self.assertRegex(result, r"画面.mp4.*同版已检项目通过（分辨率、帧率、时长）")
        self.assertRegex(result, r"换轨版.mp4.*同版技术检查未通过")
        for item in ["策划", "脚本", "字幕", "静帧"]:
            self.assertIn(item + " 1 份", result)

    @patch.object(outputs, "probe_video", side_effect=FileNotFoundError)
    def test_registration_and_later_changes(self, probe):
        movie = self.put(self.edit, b"v1")
        sub = self.put("另剪/字幕.srt")
        self.report(b"v1")
        outputs.deliver(self.project, [self.edit, "另剪/字幕.srt"])
        self.assertIn("与登记一致", outputs.inventory(self.project))
        movie.write_bytes(b"v2")
        sub.unlink()
        result = outputs.inventory(self.project)
        for state in ["同名文件已变化", "文件缺失", "视频规格未读出", "未找到同版报告"]:
            self.assertIn(state, result)
        outputs.deliver(self.project, [self.edit])
        first, second = map(json.loads, self.log.read_text(encoding="utf8").splitlines())
        self.assertEqual(first["files"][0]["sha256"], hashlib.sha256(b"v1").hexdigest())
        self.assertEqual(first["files"][1]["path"], "另剪/字幕.srt")
        self.assertIn("未复测文件参数", first["files"][0]["audit"])
        self.assertEqual(first["files"][0]["checks"][0]["decoded_frames"], 48)
        self.assertEqual(second["files"][0]["audit"], "未找到同版报告")

    @patch.object(outputs, "probe_video", side_effect=FileNotFoundError)
    def test_reports_without_probe(self, probe):
        self.put(self.edit)
        self.report(b"test")
        report = self.project / "检查/audit_report.json"
        value = json.loads(report.read_text(encoding="utf8"))
        value["metadata"] = dict(width=1920, height=1080, fps=30, duration_sec=90)
        report.write_text(json.dumps(value), encoding="utf8")
        self.assertIn("90 秒 · 1920×1080", outputs.inventory(self.project))
        outputs.deliver(self.project, [self.edit])
        self.assertIn("90 秒 · 1920×1080", json.loads(self.log.read_text(encoding="utf8"))["files"][0]["specs"])
        self.report(b"test", False, "按新规格复检")
        self.assertIn("同版报告结论不一", outputs.inventory(self.project))
        del value["hard_errors"]
        report.write_text(json.dumps(value), encoding="utf8")
        self.assertIn("同版技术检查未通过", outputs.inventory(self.project))

    @patch.object(outputs, "probe_video", return_value=META)
    def test_report_scope_and_missing_evidence(self, probe):
        self.put(self.edit)
        self.report(b"test")
        path = self.project / "检查/audit_report.json"
        item = json.loads(path.read_text(encoding="utf8"))
        item["requirements"] = dict(size=None, fps=None, duration_sec=None, require_audio=False)
        item["review_notes"] = ["0.4 秒闪白"]
        path.write_text(json.dumps(item), encoding="utf8")
        outputs.deliver(self.project, [self.edit])
        registered = json.loads(self.log.read_text(encoding="utf8"))["files"][0]
        self.assertIn("未指定交付规格", registered["audit"])
        self.assertEqual(registered["checks"][0]["review_notes"], item["review_notes"])
        self.assertEqual(registered["measured"], META)
        self.assertIn("规格不符", outputs.audit([item], dict(META, fps=12)))
        self.assertIn("读取失败", outputs.audit([item], {}))
        item["requirements"]["require_audio"] = True
        self.assertIn("与输出不符", outputs.audit([item], META))
        brief = {k: item[k] for k in ("video_sha256", "passed", "hard_errors")}
        path.write_text(json.dumps(brief), encoding="utf8")
        self.assertIn("报告缺少", outputs.inventory(self.project))
        self.assertNotIn("通过", outputs.audit([brief], META))

    @patch.object(outputs, "probe_video", side_effect=RuntimeError)
    def test_limit(self, probe):
        for i in range(15):
            self.put(f"{i}.mov")
        result = outputs.inventory(self.project)
        self.assertIn("15 个视频", result)
        self.assertIn("最近的 12 个", result)
        self.assertEqual(probe.call_count, 12)

    def test_validate_whole_set_before_registration(self):
        path = self.put("提案.md", b"[test](../../anything)")
        for bad in ["缺件.md", "../提案.md", str(path), "交付记录.jsonl"]:
            with self.assertRaises(ValueError):
                outputs.deliver(self.project, ["提案.md", bad])
        self.assertFalse(self.log.exists())
        outputs.deliver(self.project, ["提案.md"])
        self.assertNotIn("anything", self.log.read_text(encoding="utf8"))

    def test_no_link_traversal(self):
        original = self.put("source/原件.mp4")
        try:
            (self.project / "目录").symlink_to(original.parent, target_is_directory=True)
            (self.project / "链接.mp4").symlink_to(original)
            self.log.symlink_to(original)
        except OSError:
            self.skipTest("本环境无法建立链接")
        with self.assertRaises(ValueError):
            outputs.deliver(self.project, ["source/原件.mp4"])
        self.assertEqual(original.read_bytes(), b"test")
        self.log.unlink()
        for path in ["目录/原件.mp4", "链接.mp4"]:
            with self.assertRaises(ValueError):
                outputs.deliver(self.project, [path])
        self.assertIn("发现 0 个视频", outputs.inventory(self.project))
