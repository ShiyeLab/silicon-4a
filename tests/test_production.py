"""从指定的稿件跑本地移交，作品和评语均为临时测试数据。"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ProductionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.order = self.base / "projects" / "试单"
        self.order.mkdir(parents=True)
        for key in ("brief", "script", "state"):
            (self.order / (key + ".md")).write_text("客户原文" + key, encoding="utf8")

    def cmd(self, action, *args, fail=False, stdin=None):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/production.py"), action,
                            self.order.name, *args], cwd=self.base, text=True, capture_output=True, input=stdin,
                           env=dict(os.environ, TMPDIR=str(self.base)))
        self.assertEqual(r.returncode, 2 if fail else 0, r.stderr)
        return r.stderr if fail else r.stdout.strip()

    def issue(self):
        dispatch = Path(self.cmd("issue", "--lead", "主代理"))
        self.slot = sorted((self.order / "production").iterdir())[-1]
        return dispatch

    def record(self, role, who, *args, fail=False):
        return self.cmd("record", role, "--by", who, *args, fail=fail)

    def decision(self, verdict="通过"):
        (self.slot / "评审.md").write_text(verdict + "\n这一版的判断依据", encoding="utf8")

    def static(self, role):
        self.decision()
        (self.slot / "交稿.md").write_text(role+"创作原文", encoding="utf8")
        (self.slot / "画面").mkdir()
        (self.slot / "画面/主画面.png").write_bytes(b"static mock")

    def to_sample(self):
        self.issue()
        self.static("director")
        self.record("director", "甲")
        text = self.issue().read_text(encoding="utf8")
        for name in ("art", "image-direction", "fonts"):
            self.assertIn((ROOT / "methods" / (name+".md")).read_text(encoding="utf8"), text)
        self.assertIn("[导演交稿](../001-director/交稿.md)", text)
        self.assertNotIn("director创作原文", text)
        self.static("art")
        self.record("art", "乙", fail=True)
        (self.slot / "原件").mkdir()
        (self.slot / "原件/场景.blend").write_bytes(b"editable mock")
        self.record("art", "乙")
        self.issue()

    def media(self, role):
        self.decision()
        (self.slot / "交稿.md").write_text("制作说明", encoding="utf8")
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            self.skipTest("需要 ffmpeg 和 ffprobe")
        movie = self.slot / "画面.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=64x48:r=10:d=1",
                        "-c:v", "mpeg4", movie], check=True)
        audit = self.slot / "audit_report.json"
        audit.write_text(json.dumps(dict(passed=True, hard_errors=[],
                         video_sha256=hashlib.sha256(movie.read_bytes()).hexdigest())), encoding="utf8")
        self.assertIn("报告缺少", self.record(role, "丙", fail=True))
        subprocess.run([sys.executable, "-B", ROOT / "tools/audit_video.py", movie,
                        "--out-dir", self.slot, "--size", "64x48", "--fps", "10", "--duration", "1"],
                       check=True, stdout=subprocess.DEVNULL)
        self.record(role, "丙")

    def test_same_agent_and_changed_artifact(self):
        self.record("film", "甲", fail=True)
        path = self.issue()
        self.assertEqual(path, self.issue())
        text = path.read_text(encoding="utf8")
        self.assertIn("客户原文brief", text)
        self.assertIn("客户原文script", text)
        self.assertNotIn("客户原文state", text)
        self.assertIn((ROOT/"methods/directing.md").read_text(encoding="utf8"), text)
        self.decision()
        (self.slot / "交稿.md").write_text("只有文字", encoding="utf8")
        self.record("director", "甲", fail=True)
        self.static("director")
        self.record("director", "主代理")
        (self.slot / "画面/主画面.png").write_bytes(b"changed")
        self.assertIn("作品已变化", self.cmd("status"))
        text = Path(self.cmd("issue", "film")).read_text(encoding="utf8")
        self.assertIn("请复核", text)
        self.assertNotIn("本轮评审通过", text)

    def test_parallel_no_receipts_or_lead_required(self):
        first = Path(self.cmd("issue", "film"))
        other = Path(self.cmd("issue", "art"))
        again = Path(self.cmd("issue", "film"))
        self.assertEqual(first.parent.name, "001-film")
        self.assertEqual(other.parent.name, "002-art")
        self.assertEqual(again.parent.name, "003-film")
        self.cmd("withdraw", "film", "--reason", "未接手", fail=True)
        self.cmd("withdraw", "001-film", "--reason", "未接手")
        self.assertFalse((again.parent / "回执.json").exists())
        self.assertTrue(first.exists())
        self.assertIn("已撤回", self.cmd("status"))

    def test_return_reaches_its_role_during_parallel_work(self):
        self.slot = Path(self.cmd("issue", "art")).parent
        self.static("art")
        self.decision("退回")
        self.cmd("issue", "film")
        self.record("001-art", "甲", "--back", "art")
        text = Path(self.cmd("issue", "art")).read_text(encoding="utf8")
        for item in ("这一版的判断依据", "../001-art/评审.md", "../001-art/画面/"):
            self.assertIn(item, text)
        self.assertNotIn("这一版的判断依据", Path(self.cmd("issue", "art")).read_text(encoding="utf8"))

    def test_notes_after_template(self):
        template = (ROOT / "templates/project/state.md").read_text(encoding="utf8")
        (self.order / "state.md").write_text(template + "\n待补配音", encoding="utf8")
        self.assertIn("待补配音", self.cmd("status"))

    def test_concurrent_reviews_by_folder(self):
        one = Path(self.cmd("issue", "director"))
        two = Path(self.cmd("issue", "director"))
        for path in (two, one):
            self.slot = path.parent
            self.static("director")
            if path == two:
                self.record("director", "主理", fail=True)
            self.record(path.parent.name, "主理")
        self.assertIn("002-director/评审.md", Path(self.cmd("issue", "art")).read_text(encoding="utf8"))

    def test_delivery_ignores_stage_and_selection(self):
        (self.order / "script.md").unlink()
        folder = self.order / "另剪"
        folder.mkdir()
        file = folder / "试片.mov"
        file.write_bytes(b"test")
        self.assertIn("暂无交付登记", self.cmd("status"))
        self.assertFalse((self.order / "交付记录.jsonl").exists())
        self.cmd("deliver", "另剪/试片.mov")
        status = self.cmd("status")
        self.assertIn("与登记一致", status)
        self.assertNotIn("通过", status)
        self.assertNotIn("已选用", status)
        self.assertFalse((self.order / "production").exists())
        file.write_bytes(b"edit")
        self.assertIn("同名文件已变化", self.cmd("status"))

    def test_new_brief_does_not_force_old_receipt(self):
        old = Path(self.cmd("issue", "sample"))
        (self.order / "request.md").write_text("改做一段竖屏", encoding="utf8")
        new = Path(self.cmd("issue", "film"))
        self.assertIn("改做一段竖屏", new.read_text(encoding="utf8"))
        self.assertTrue(old.exists())
        self.assertFalse((old.parent / "回执.json").exists())

    def test_input_change(self):
        self.issue()
        self.static("director")
        (self.order / "script.md").write_text("已换稿", encoding="utf8")
        self.record("director", "甲", fail=True)

    def test_sample_to_film_and_delivery(self):
        self.to_sample()
        self.media("sample")
        self.assertIn("003-sample  本轮评审通过", self.cmd("status"))
        dispatch = self.issue()
        self.assertEqual(dispatch.parent.name, "004-film")
        self.assertIn("../003-sample/画面.mp4", dispatch.read_text(encoding="utf8"))
        self.media("film")
        self.assertIn("004-film  本轮评审通过", self.cmd("status"))
        self.cmd("issue", fail=True)
        self.assertEqual(len(list(self.slot.parent.iterdir())), 4)
        self.assertNotIn("first_view", json.loads((self.slot / "回执.json").read_text(encoding="utf8")))
        (self.slot / "画面.mp4").write_bytes(b"new edit")
        self.assertIn("请复核", self.cmd("status"))

    def legacy_screen(self, step):
        """在上个交稿后放一份旧格式的在途首看单。"""
        info = json.loads((self.slot / "发单.json").read_text(encoding="utf8"))
        screen = Path(tempfile.mkdtemp(prefix="screen-", dir=self.base))
        (screen / "放映.mp4").write_bytes((self.slot / "画面.mp4").read_bytes())
        note = screen / "委托.md"
        note.write_text("旧版独立观片委托", encoding="utf8")
        self.slot = self.slot.parent / f"{int(self.slot.name[:3]) + 1:03d}-{step}"
        self.slot.mkdir()
        (self.slot / "委托.md").write_bytes(note.read_bytes())
        legacy = dict(lead=info["lead"], inputs=info["inputs"], order=info["order"], shared=False,
                      send=str(note), dispatch=hashlib.sha256(note.read_bytes()).hexdigest())
        (self.slot / "发单.json").write_text(json.dumps(legacy), encoding="utf8")

    def test_withdraw_legacy_review(self):
        self.to_sample()
        self.media("sample")
        self.legacy_screen("preview")
        self.assertIn("004-preview  已发单，未登记评审", self.cmd("status"))
        self.cmd("withdraw", "--reason", "取消首看")
        self.assertEqual(self.issue().parent.name, "005-film")
        self.media("film")
        self.legacy_screen("review")
        self.cmd("withdraw", "--reason", "取消首看")
        self.assertIn("暂无交付登记", self.cmd("status"))

    def test_read_legacy_without_reissuing(self):
        self.to_sample()
        self.media("sample")
        self.legacy_screen("preview")
        original = (self.slot / "委托.md").read_bytes()
        film = self.issue()
        self.assertEqual(film.parent.name, "005-film")
        self.assertIn("../003-sample/画面.mp4", film.read_text(encoding="utf8"))
        self.assertEqual((film.parent.parent / "004-preview/委托.md").read_bytes(), original)
        self.assertIn("004-preview", self.cmd("status"))

    def test_craft_travels_with_production(self):
        craft = (ROOT / "methods/craft.md").read_text(encoding="utf8")
        self.assertNotIn(craft, self.issue().read_text(encoding="utf8"))
        for step in ("sample", "film"):
            path = Path(self.cmd("issue", step, "--task", "制作画面"))
            text = path.read_text(encoding="utf8")
            self.assertEqual(text.count(craft), 1)
            self.assertNotIn("docs/craft.md", text)

        # A project inside a checkout can also resolve the link to runnable examples.
        for folder in ("tools", "methods", "templates"):
            shutil.copytree(ROOT / folder, self.base / folder)
        (self.base / "docs").mkdir()
        shutil.copyfile(ROOT / "docs/craft.md", self.base / "docs/craft.md")
        result = subprocess.run([sys.executable, "-B", "tools/production.py", "issue", self.order.name,
                                 "film", "--task", "制作画面"], cwd=self.base, check=True,
                                capture_output=True, text=True)
        path = Path(result.stdout.strip())
        link = "../../../../docs/craft.md"
        self.assertIn(f"]({link})", path.read_text(encoding="utf8"))
        self.assertTrue((path.parent / link).is_file())

    def test_production_receives_single_standalone_order(self):
        task = "创意方向与主体已经确定。\n制作带字幕的静帧，保留可编辑图层。"
        self.cmd("issue", "director", "--to-production", fail=True)
        for step in ("director", "art"):
            path = Path(self.cmd("issue", step, "--to-production", "--task", "-", stdin=task))
            self.assertEqual(list(path.parent.glob("*.md")), [path])
            text = path.read_text(encoding="utf8")
            self.assertEqual(text.count(task), 1)
            self.assertIn("Production", text)
            self.assertIn("画面构思", text)
            self.assertIn((ROOT / "methods/craft.md").read_text(encoding="utf8"), text)
            self.assertIn("../../script.md", text)
            for method in ("art", "directing"):
                self.assertNotIn((ROOT / f"methods/{method}.md").read_text(encoding="utf8"), text)
            saved = json.loads((path.parent / "发单.json").read_text(encoding="utf8"))
            self.assertEqual(saved["dispatch"], hashlib.sha256(path.read_bytes()).hexdigest())
        path.write_text("被修改", encoding="utf8")
        self.assertIn("委托已变化", self.cmd("status"))

    def test_warn_if_task_refers_to_moved_original(self):
        result = subprocess.run([sys.executable, "-B", ROOT / "tools/production.py", "issue", self.order.name,
                                 "sample", "--task", "取用[脚本](../../script.md)和[录音](../../audio/旧录音.wav)。"],
                                cwd=self.base, text=True, capture_output=True, check=True)
        self.assertIn("旧录音.wav", result.stderr)
        self.assertNotIn("script.md", result.stderr)
        self.assertTrue(Path(result.stdout.strip()).is_file())

    def test_trials_keep_approved_files(self):
        for index in [1, 2]:
            self.slot = Path(self.cmd("issue", "director")).parent
            self.static("director")
            self.record(self.slot.name, "甲")
        self.slot = Path(self.cmd("issue", "director")).parent
        self.static("director")
        body = Path(self.cmd("issue", "art")).read_text(encoding="utf8")
        for index in [1, 2]:
            self.assertIn(f"../00{index}-director/画面/", body)
        self.assertEqual(body.count("本轮评审通过"), 2)
        self.assertIn("已发单，未登记评审", body)

    def test_edited_return_links_to_decision_without_copying(self):
        initial = self.issue()
        self.decision("退回")
        self.record("director", "甲", "--back", "director")
        initial.with_name("评审.md").write_text("退回\n后来新写的意见", encoding="utf8")
        self.cmd("issue", "art")
        revised = Path(self.cmd("issue", "director")).read_text(encoding="utf8")
        self.assertIn("评审记录已变化", revised)
        self.assertIn("../001-director/评审.md", revised)
        self.assertNotIn("后来新写的意见", revised)

    def test_keep_relatives_at_original_location(self):
        (self.order / "request.md").write_text("[原始图片](source/照片.png)", encoding="utf8")
        dispatch = self.issue()
        self.assertIn("../../request.md", dispatch.read_text(encoding="utf8"))
        self.assertNotIn("](source/", dispatch.read_text(encoding="utf8"))
        (self.slot / "原件").mkdir()
        (self.slot / "原件/字幕.py").write_text("# test", encoding="utf8")
        decision = self.slot / "评审.md"
        decision.write_text("退回\n请使用[原字幕](原件/字幕.py)", encoding="utf8")
        self.record("director", "甲", "--back", "director")
        next_file = self.issue()
        text = next_file.read_text(encoding="utf8")
        self.assertNotIn("](原件/", text)
        self.assertIn("../001-director/评审.md", text)
        self.assertTrue((next_file.parent / "../001-director/评审.md").samefile(decision))

    def test_rejection_returns_without_reusing_approval(self):
        self.to_sample()
        self.media("sample")
        self.issue()
        self.decision("退回")
        self.record("film", "丙", fail=True)
        self.record("film", "丙", "--back", "preview", fail=True)
        self.record("film", "丙", "--back", "director")
        revised = self.issue()
        self.assertEqual(revised.parent.name, "005-director")
        self.assertIn("这一版的判断依据", revised.read_text(encoding="utf8"))
        self.static("director")
        self.record("director", "甲")
        self.assertEqual(self.issue().parent.name, "006-art")
        self.assertTrue((self.order / "production/001-director/交稿.md").exists())

    def test_revision_and_links_remain_current(self):
        self.issue()
        self.decision("退回")
        self.record("director", "甲", "--back", "director")
        (self.order / "request.md").write_text("原方案改为现场合唱，保留开头。", encoding="utf8")
        proposal = self.issue()
        self.assertIn("现场合唱", proposal.read_text(encoding="utf8"))
        self.static("director")
        (self.slot / "交稿.md").write_text("[舞台](画面/主画面.png)", encoding="utf8")
        self.record("director", "甲")
        dispatch = self.issue()
        text = dispatch.read_text(encoding="utf8")
        self.assertIn("现场合唱", text)
        self.assertNotIn("客户原文script", text)
        self.assertNotIn("[舞台]", text)
        for path in ("../002-director/交稿.md", "../002-director/画面/", "../../script.md", "../../brief.md"):
            self.assertIn(path, text)
            self.assertTrue((dispatch.parent / path).exists())

    def test_changed_order_reissue(self):
        self.issue()
        (self.order / "request.md").write_text("首演推迟", encoding="utf8")
        self.cmd("issue", fail=True)
        self.decision("退回")
        self.record("director", "甲", "--back", "director")
        self.assertIn("首演推迟", self.issue().read_text(encoding="utf8"))

    def test_solo_film_with_font_defaults(self):
        (self.order / "team.txt").write_text("codex", encoding="utf8")
        dispatch = Path(self.cmd("issue", "film", "--lead", "丙"))
        text = dispatch.read_text(encoding="utf8")
        self.assertNotIn("Antigravity", text)
        self.assertIn((ROOT / "methods/fonts.md").read_text(encoding="utf8"), text)
        self.slot = dispatch.parent
        self.media("film")
        self.assertIn("暂无交付登记", self.cmd("status"))
        changed = Path(self.cmd("issue", "--start", "film"))
        self.assertNotEqual(changed, dispatch)
        self.assertTrue(dispatch.exists())
        self.assertIn("002-film  已发单，未登记评审", self.cmd("status"))

    def test_read_current_progress_and_mixed(self):
        dispatch = self.issue()
        self.assertNotIn("Antigravity", dispatch.read_text(encoding="utf8"))
        self.assertIn("客户原文state", self.cmd("status"))

    def test_only_one_piece_without_full_script(self):
        for key in ("brief.md", "script.md"):
            (self.order / key).unlink()
        (self.order / "request.md").write_text("只交无声舞台投影试片，素材另附。", encoding="utf8")
        dispatch = Path(self.cmd("issue", "--lead", "主代理", "--only", "sample"))
        self.assertNotIn("script.md", dispatch.read_text(encoding="utf8"))
        self.assertIn((ROOT / "methods/fonts.md").read_text(encoding="utf8"), dispatch.read_text(encoding="utf8"))
        self.slot = dispatch.parent
        self.decision("退回")
        self.record("sample", "丙", "--back", "sample")
        self.issue()
        self.media("sample")
        status = self.cmd("status")
        self.assertIn("002-sample  本轮评审通过", status)
        self.assertNotIn("待主代理交付", status)
        self.cmd("issue", fail=True)
        self.assertTrue(Path(self.cmd("issue", "--start", "sample")).exists())

    def test_unclaimed_reassignment_and_lead_change(self):
        initial = self.issue()
        self.cmd("issue", "--lead", "新主代理", fail=True)
        self.assertEqual(str(initial), self.cmd("issue"))
        self.cmd("withdraw", "--reason", "尚无人接手，换人")
        self.assertTrue(initial.exists())
        self.slot = Path(self.cmd("issue", "--lead", "新主代理")).parent
        self.static("director")
        self.cmd("withdraw", "--reason", "已交稿", fail=True)
        self.record("director", "新主代理")
        self.slot = Path(self.cmd("issue", "--start", "film", "--lead", "第三位")).parent
        self.media("film")
