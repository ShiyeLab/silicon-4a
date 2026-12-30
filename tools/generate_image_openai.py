#!/usr/bin/env python3
"""用 OpenAI 图像接口从文字生成单张图片。"""

from __future__ import annotations

import argparse
import base64
import binascii
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_MODEL = "gpt-image-2.5-sunburst"
FORMATS = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def load_openai_key() -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY ABSENT")
    return key


def decode_image(body: bytes, fmt: str) -> bytes:
    try:
        items = json.loads(body)["data"]
        if not isinstance(items, list) or len(items) != 1:
            raise ValueError
        data = base64.b64decode(items[0]["b64_json"], validate=True)
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise RuntimeError("响应中缺少有效的单张图片数据。") from None

    if fmt == "png":
        valid = (data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                 and b"IDAT" in data and data.endswith(b"IEND\xaeB`\x82"))
    elif fmt == "jpeg":
        valid = data.startswith(b"\xff\xd8\xff") and b"\xff\xda" in data and data.endswith(b"\xff\xd9")
    else:
        valid = (data.startswith(b"RIFF") and data[8:15] == b"WEBPVP8"
                 and int.from_bytes(data[4:8], "little") + 8 == len(data))
    if not valid:
        raise RuntimeError("图片数据不完整或与输出后缀不符。")
    return data


def generate_image(
    prompt: str,
    out_path: Path,
    model: str | None = None,
    size: str = "1536x1024",
    quality: str = "high",
) -> Path:
    out_path = Path(out_path)
    fmt = FORMATS.get(out_path.suffix.lower())
    if not fmt:
        raise ValueError("输出后缀须为 .png、.jpg、.jpeg 或 .webp。")
    if not prompt.strip():
        raise ValueError("提示词不能为空。")
    if out_path.exists() or out_path.is_symlink():
        raise FileExistsError("输出文件已存在，请另选路径。")

    key = load_openai_key()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model": model or os.environ.get("OPENAI_IMAGE_MODEL", "").strip() or DEFAULT_MODEL,
        "prompt": prompt, "size": size, "quality": quality, "output_format": fmt, "n": 1,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=180) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        hint = {400: "请核对模型、尺寸、画质和输入格式。", 401: "请核对当前账号的接口凭证。",
                403: "请核对账号与模型的访问权限。", 404: "请核对所选模型是否可用。",
                429: "请核对调用频率和账户额度。"}.get(exc.code, "请核对接口服务状态。")
        raise RuntimeError(f"图像接口返回 HTTP {exc.code}。{hint}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise RuntimeError("图像请求未完成，请核对执行环境的联网权限、网络和配置。") from None

    data = decode_image(body, fmt)
    with out_path.open("xb") as output:
        output.write(data)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="调用 OpenAI 单图文生图接口，现有文件不会被覆盖。")
    parser.add_argument("--check", action="store_true", help="仅离线检查环境变量是否存在")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--prompt", help="提示词")
    source.add_argument("--prompt-file", type=Path, help="保存提示词的 UTF-8 文本文件")
    parser.add_argument("--out", type=Path, help="新图片路径，支持 .png、.jpg、.jpeg、.webp")
    parser.add_argument("--model", help=f"优先于 OPENAI_IMAGE_MODEL，默认 {DEFAULT_MODEL}")
    parser.add_argument("--size", default="1536x1024", help="输出尺寸，默认 1536x1024")
    parser.add_argument("--quality", default="high", help="画质，默认 high")
    args = parser.parse_args()
    if args.check:
        for name in ("OPENAI_API_KEY", "OPENAI_IMAGE_MODEL"):
            print(name, "PRESENT" if os.environ.get(name, "").strip() else "ABSENT")
        return 0
    if args.out is None or (args.prompt is None and args.prompt_file is None):
        parser.error("请指定 --out，并用 --prompt 或 --prompt-file 提供提示词。")
    try:
        prompt = args.prompt_file.read_text(encoding="utf-8") if args.prompt_file else args.prompt
        out = generate_image(prompt, args.out, args.model, args.size, args.quality)
    except (RuntimeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"已保存单张图片 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
