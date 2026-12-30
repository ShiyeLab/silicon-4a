"""在空目录里检查建单、发单和资料边界。"""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PrepareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "工作目录"
        for name in ("templates", "methods", "tools"):
            shutil.copytree(ROOT / name, self.root / name)
        for name in ("AGENTS.md", "README.md", "LICENSE", ".gitignore"):
            shutil.copyfile(ROOT / name, self.root / name)
        self.command("new", "试单")
        self.project = self.root / "projects" / "试单"
        self.source = self.project / "source"
        self.request = self.project / "request.md"
        self.result = self.project / "dispatch.md"

    def command(self, *args, success=True):
        process = subprocess.run(
            [sys.executable, str(self.root / "tools" / "prepare.py"), *args],
            cwd=self.root.parent, capture_output=True, text=True,
        )
        self.assertEqual(process.returncode, 0 if success else 2, process.stderr)
        return process.stdout

    def test_copy_and_resume(self):
        self.assertTrue((self.project / "plans").is_dir())
        self.request.write_text("保留原话", encoding="utf-8")
        self.command("new", "试单", success=False)
        self.assertEqual(self.request.read_text(encoding="utf-8"), "保留原话")

    def test_public_links(self):
        pages = [ROOT / "README.md", ROOT / "AGENTS.md"]
        for folder in ("templates", "docs", "methods"):
            pages.extend((ROOT / folder).rglob("*.md"))
        for page in pages:
            page_text = page.read_text(encoding="utf-8")
            links = re.findall(r"\]\(([^)]+)\)", page_text)
            links.extend(re.findall(r'(?:src|href)="([^"]+)"', page_text))
            for link in links:
                if "://" not in link and not link.startswith("#"):
                    target = page.parent / link.split("#")[0]
                    self.assertTrue(target.is_dir() if link.endswith("/") else target.is_file(), (page, link))

    def test_originals_only(self):
        self.request.write_text("给新用户的委托原文", encoding="utf-8")
        for name in ("brief.md", "state.md", "plans/001.md", "source/未选.txt"):
            (self.project / name).write_text("本地留存", encoding="utf-8")
        (self.source / "资料").mkdir()
        original = "原件首行\r\n  保留空格\r\n# 原件标题\r\n"
        (self.source / "资料/介绍.md").write_bytes(original.encode())
        (self.source / "附录.txt").write_text("第二份原件", encoding="utf-8")
        args = ("pack", "试单", "--source", "资料/介绍.md", "--source", "附录.txt")
        self.command(*args)
        result = self.result.read_bytes().decode()
        method = (self.root / "methods/planning.md").read_text(encoding="utf-8")
        for content in (method, "给新用户的委托原文", original, "第二份原件"):
            self.assertEqual(result.count(content), 1)
        self.assertLess(result.index(original), result.index("第二份原件"))
        self.assertNotIn("本地留存", result)
        self.assertNotIn(str(self.root), result)
        self.command(*args)
        self.assertEqual((self.project / "dispatch-2.md").read_bytes(), result.encode())
        self.assertEqual(self.result.read_bytes(), result.encode())

    def test_copywriting_receives_only_selected_plan(self):
        self.request.write_text("客户刚确认的使用方式", encoding="utf-8")
        (self.source / "产品.md").write_text("产品材料原文", encoding="utf-8")
        selected = "选定创意\r\n  保留空格\r\n# 示例脚本\r\n"
        (self.project / "plans/001.md").write_bytes(selected.encode())
        for name in ("plans/002.md", "scripts/001.md", "script.md", "state.md", "brief.md"):
            (self.project / name).write_text("无关旧稿与讨论", encoding="utf-8")
        self.command("pack", "试单", "--source", "产品.md")
        planning = self.result.read_bytes()
        self.command("pack", "试单", "--plan", "001.md", "--source", "产品.md")
        text = (self.project / "dispatch-2.md").read_bytes().decode()
        method = (self.root / "methods/copywriting.md").read_text(encoding="utf-8")
        for content in (method, "客户刚确认的使用方式", "产品材料原文", selected):
            self.assertEqual(text.count(content), 1)
        self.assertNotIn("无关旧稿与讨论", text)
        self.assertNotIn((self.root / "methods/planning.md").read_text(encoding="utf-8"), text)
        self.assertNotIn(method.encode(), planning)
        self.assertNotIn(selected.encode(), planning)
        self.assertEqual(self.result.read_bytes(), planning)

    def test_plan_must_be_one_known_file(self):
        self.request.write_text("本次委托", encoding="utf-8")
        plans = self.project / "plans"
        (plans / "001.md").write_text("一个方案", encoding="utf-8")
        (plans / "空.md").write_text("  ", encoding="utf-8")
        for name in ("未交.md", "空.md", "../request.md", str(self.request)):
            self.command("pack", "试单", "--plan", name, success=False)
        self.command("pack", "试单", "--plan", "001.md", "--plan", "001.md", success=False)
        self.assertFalse(self.result.exists())

    def test_plan_directory_cannot_be_link(self):
        self.request.write_text("本次委托", encoding="utf-8")
        plans = self.project / "plans"
        plans.rmdir()
        try:
            plans.symlink_to(self.project, target_is_directory=True)
        except OSError:
            self.skipTest("本机不允许建立链接")
        self.command("pack", "试单", "--plan", "request.md", success=False)
        self.assertFalse(self.result.exists())

    def test_missing_materials(self):
        self.command("pack", "试单", success=False)
        self.request.write_text("口头要求", encoding="utf-8")
        (self.source / "另附.pdf").write_bytes(b"attachment")
        self.command("pack", "试单", success=False)
        for name in ("缺失.md", "另附.pdf", "../state.md", str(self.request)):
            self.command("pack", "试单", "--source", name, success=False)
        self.assertFalse(self.result.exists())
        self.command("pack", "试单", "--attachments")
        self.assertIn("随单附件", self.result.read_text(encoding="utf-8"))

    def test_external_scope_and_local_inventory(self):
        self.request.write_text("制作任务", encoding="utf8")
        (self.project / "brief.md").write_text("内部定价", encoding="utf8")
        (self.source / "内部文件名.md").write_text("可用的介绍", encoding="utf8")
        out = self.command("pack", "试单", "--source", "内部文件名.md", "--scope", "不公布单价")
        self.assertIn("source/内部文件名.md", out)
        body = self.result.read_text(encoding="utf8")
        self.assertIn("不公布单价", body)
        for private in ("内部定价", "内部文件名", "Gemini", "Kimi", "主理方", "Antigravity"):
            self.assertNotIn(private, body)

    def test_plain_request(self):
        self.request.write_text("仅有产品名", encoding="utf-8")
        self.command("pack", "试单")
        self.assertIn("仅有产品名", self.result.read_text(encoding="utf-8"))

    def test_path_boundaries(self):
        for name in ("..", "../其他", "甲/乙"):
            self.command("new", name, success=False)
        self.request.write_text("本次委托", encoding="utf-8")
        try:
            (self.source / "链接").symlink_to(self.project, target_is_directory=True)
        except OSError:
            self.skipTest("本机不允许建立链接")
        self.command("pack", "试单", "--source", "链接/state.md", success=False)
        self.assertFalse(self.result.exists())

    def test_check_includes_notes_and_preserves_original(self):
        path = self.project / "plans" / "001.md"
        command = [sys.executable, str(self.root / "tools/check_delivery.py"), str(path)]
        plain = "# 提案\n\n## 选材依据\n\n来自客户提交的产品介绍。\n"
        path.write_text(plain, encoding="utf-8")
        subprocess.run(command, check=True)
        original = (plain + "\n待**实机**核定。\n").encode()
        path.write_bytes(original)
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("第 7 行", result.stdout)
        self.assertNotIn("实机", result.stdout)
        self.assertEqual(path.read_bytes(), original)

    @unittest.skipUnless(shutil.which("git"), "需要本机 Git")
    def test_local_materials_stay_local(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        result = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=self.root, capture_output=True, text=True, check=True,
        )
        self.assertIn("methods/planning.md", result.stdout)
        self.assertNotIn("projects/", result.stdout)

    def test_other_lead_stays_local(self):
        self.command("new", "其他分工", "--mode", "另一位主代理")
        project = self.root / "projects/其他分工"
        (project / "request.md").write_text("介绍新产品", encoding="utf8")
        self.command("pack", "其他分工")
        self.assertEqual((project / "team.txt").read_text(encoding="utf8").strip(), "另一位主代理")
        self.assertNotIn("另一位主代理", (project / "dispatch.md").read_text(encoding="utf8"))

    def test_local_project_and_solo(self):
        workspace = self.root.parent / "工作台"
        workspace.mkdir()
        args = ["混合现场", "--workspace", str(workspace)]
        self.command("new", *args, "--mode", "codex")
        order = workspace / "projects/混合现场"
        (order / "request.md").write_text("庆祝首航", encoding="utf-8")
        self.command("pack", *args)
        content = (order / "dispatch.md").read_text(encoding="utf-8")
        self.assertNotIn("Codex", content)
        self.assertNotIn("Antigravity", content)
        self.assertFalse((self.root / "projects/混合现场").exists())


if __name__ == "__main__":
    unittest.main()
