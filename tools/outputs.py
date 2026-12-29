"""只读盘点本单视频。仅在明确指定文件时追加本地交付记录。"""

import hashlib
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from audit_video import probe_video


LOG = "交付记录.jsonl"
VIDEOS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mxf", ".mpg", ".mpeg"}
SKIP = {"source", "原件", "cache", "缓存", "tmp", "temp", "node_modules", "__pycache__"}
LIMIT = 12


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def log_path(project):
    if project.is_symlink() or not project.is_dir():
        raise ValueError("需要本单目录")
    log = project / LOG
    if log.is_symlink() or (log.exists() and (not log.is_file() or log.stat().st_nlink > 1)):
        raise ValueError("请核对本单交付记录，不能使用链接或目录")
    return log


def work_file(project, name):
    rel = Path(name)
    if not rel.parts or rel.anchor or ".." in rel.parts or ":" in name or "\\" in name or rel == Path(LOG):
        raise ValueError(f"请指定本单作品的相对路径 {name}")
    path = project
    for part in rel.parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"不能经链接登记作品 {name}")
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"作品缺失或为空 {name}")
    return path


def category(rel):
    ext = rel.suffix.lower()
    if ext in VIDEOS:
        return "视频"
    if ext in {".srt", ".ass", ".vtt", ".ssa"}:
        return "字幕"
    if rel.parent.name == "画面" and ext in {".jpg", ".png", ".jpeg", ".webp"}:
        return "静帧"
    if ext in {".md", ".txt"}:
        return {"plans": "策划", "scripts": "脚本"}.get(rel.parts[0])


def scan(project):
    works, reports = {}, {}
    for folder, dirs, files in os.walk(project):
        base = Path(folder)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                   and not (base / d).is_symlink()]
        for name in files:
            path = base / name
            if name.startswith("."):
                continue
            kind = category(path.relative_to(project))
            if not kind and name != "audit_report.json":
                continue
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if kind:
                    works.setdefault(kind, []).append((path.stat().st_mtime_ns, path))
                    continue
                report = json.loads(path.read_text(encoding="utf8"))
            except (OSError, ValueError):
                continue
            if (isinstance(report, dict) and isinstance(report.get("video_sha256"), str)
                    and isinstance(report.get("passed"), bool) and isinstance(report.get("hard_errors"), list)):
                reports.setdefault(report["video_sha256"], []).append(report)
    return works, reports


def audit(matches):
    if not matches:
        return "未找到同版报告"
    results = {r["passed"] and not r["hard_errors"] for r in matches}
    if len(results) > 1:
        return "同版报告结论不一"
    return "同版技术检查通过" if all(results) else "同版技术检查未通过"


def modified(stat):
    return datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds")


def deliver(project: Path, files: list[str]) -> str:
    log = log_path(project)
    if not files:
        raise ValueError("请指定要登记的文件")
    paths = [work_file(project, name) for name in files]
    _, reports = scan(project)
    entries = []
    for path in paths:
        stat = path.stat()
        sha = digest(path)
        entry = dict(path=path.relative_to(project).as_posix(), sha256=sha, bytes=stat.st_size,
                     mtime=modified(stat), audit="不适用视频检查")
        if path.suffix.lower() in VIDEOS:
            matches = reports.get(sha, [])
            entry.update(audit=audit(matches), specs=specs(path, matches))
        after = path.stat()
        if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise ValueError(f"文件正在变化，导出结束后再登记 {path.name}")
        entries.append(entry)
    row = dict(recorded_at=datetime.now().astimezone().isoformat(timespec="seconds"), files=entries)
    with log.open("a", encoding="utf8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return f"已在本地登记 {len(entries)} 份文件，未发送。{log}"


def latest(project, log, hashes):
    if not log.exists():
        return ["暂无交付登记"]
    try:
        row = json.loads(log.read_text(encoding="utf8").splitlines()[-1])
        lines = [f"最近一次本地交付登记 {row['recorded_at']}（历史见 {LOG}）"]
        for item in row["files"]:
            name = item["path"]
            try:
                path = work_file(project, name)
                hashes[path] = digest(path)
                state = "与登记一致" if hashes[path] == item["sha256"] else "同名文件已变化"
            except (OSError, ValueError):
                state = "文件缺失或不可用"
            lines.append(f"  {name} · {state} · 登记时{item['audit']}")
        return lines
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return [f"最近一次登记无法读取，请核对 {LOG}"]


def specs(path, matches):
    try:
        meta = probe_video(path)
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError, ZeroDivisionError, TypeError):
        meta = next((r["metadata"] for r in matches if r.get("metadata")), {})
    try:
        duration = f"{meta['duration_sec']:g} 秒" if meta.get("duration_sec") else "时长未知"
        return f"{duration} · {meta['width']}×{meta['height']} · {meta['fps']:g} 帧/秒"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "视频规格未读出"


def inventory(project: Path) -> str:
    hashes = {}
    lines = latest(project, log_path(project), hashes)
    works, reports = scan(project)
    videos = sorted(works.pop("视频", []), reverse=True)
    limit = f"，仅列修改时间最近的 {LIMIT} 个" if len(videos) > LIMIT else ""
    lines.append(f"本单扫描发现 {len(videos)} 个视频{limit}")
    for _, path in videos[:LIMIT]:
        try:
            stat = path.stat()
            matches = reports.get(hashes.get(path) or digest(path), []) if reports else []
            lines.append(f"  {path.relative_to(project).as_posix()} · 修改时间 {modified(stat)} · "
                         f"{stat.st_size:,} 字节 · {specs(path, matches)} · {audit(matches)}")
        except OSError:
            lines.append(f"  {path.relative_to(project).as_posix()} · 文件不可读")
    for kind, entries in sorted(works.items()):
        if entries:
            recent = max(entries)[1].relative_to(project).as_posix()
            lines.append(f"  {kind} {len(entries)} 份 · 最近修改 {recent}")
    return "\n".join(lines)
