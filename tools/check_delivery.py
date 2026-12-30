"""只读检查提案或脚本全文，包括来源和尾注。输出需复核的行号。"""

import argparse
from pathlib import Path
import re
import sys

PATTERN = re.compile(
    r"(?:尚待|有待|仍需|还需|需待|待|须|需要)(?:后续|另行|上线后|通过|进行|再)*"
    r"(?:实机|真机|实际产品|正式版本)(?:进行)?(?:核定|确认|核实|核验|验证|测试|为准)"
    r"|(?:暂未|尚未|未能).{0,16}(?:实机|真机)(?:验证|核验|确认|测试)"
    r"|(?:无法|不能|不构成).{0,8}(?:承诺|保证).{0,6}(?:功能|上线|效果)"
    r"|以(?:实际产品|实机|正式版本|上线版本|最终上线内容).{0,6}为准"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="提案或脚本路径")
    args = parser.parse_args()
    try:
        text = args.file.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if not text.strip():
        parser.error("稿件为空")
    lines = [n for n, line in enumerate(text.splitlines(), 1)
             if PATTERN.search(re.sub(r"[\s*_]+", "", line))]
    for n in lines:
        print(f"第 {n} 行，请复核事实依据和公开范围。内部核验留在 brief.md。")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
