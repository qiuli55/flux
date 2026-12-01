#!/usr/bin/env python3
"""生成打包用的 Noto Serif SC 子集（FE-01）。

来源：系统安装的 Noto Serif CJK TTC 中 familyName 含 "Noto Serif CJK SC" 的那一份
（本机为 NotoSerifCJK-Regular.ttc / -Bold.ttc 的索引 2）。

保留字符集：
  1. GB2312 一级常用字 3755 个（区位 16–55）；
  2. ASCII 可打印字符；
  3. 中文标点；
  4. 规格 01 里出现的全部汉字（保证固定文案不落到回退字体）。

输出到 `core/designsystem/src/main/res/font/`，每个文件须 ≤ 3 MiB；超限时脚本
自动改为只保留「一级字 + 规格汉字」，再超限则失败。

用法（在 apps/mobile-controller 下）：
    python3 core/designsystem/tools/subset_serif.py
可选参数：
    --spec  /path/to/01_布局与组件尺寸.md
    --out   core/designsystem/src/main/res/font
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTCollection

FONT_DIR = Path("/usr/share/fonts/opentype/noto")
REGULAR_TTC = FONT_DIR / "NotoSerifCJK-Regular.ttc"
BOLD_TTC = FONT_DIR / "NotoSerifCJK-Bold.ttc"
DEFAULT_SPEC = Path("/workspace/flux-app-redesign/规格/01_布局与组件尺寸.md")
DEFAULT_OUT = Path("core/designsystem/src/main/res/font")
MAX_BYTES = 3 * 1024 * 1024

PUNCTUATION = "，。；：？！、（）【】《》「」『』〈〉…—·～“”‘’￥％"
ASCII = "".join(chr(c) for c in range(0x20, 0x7F))


def gb2312_level1() -> set[str]:
    """GB2312 一级汉字：0xB0A1–0xD7F9，共 3755 个。"""
    chars: set[str] = set()
    for hi in range(0xB0, 0xD8):
        for lo in range(0xA1, 0xFF):
            if hi == 0xD7 and lo > 0xF9:
                continue
            try:
                chars.add(bytes([hi, lo]).decode("gb2312"))
            except UnicodeDecodeError:
                continue
    return chars


def spec_han(spec: Path) -> set[str]:
    """规格文件里出现的全部汉字（含扩展区）。"""
    if not spec.is_file():
        print(f"[warn] 找不到规格文件 {spec}，只保留一级字与标点", file=sys.stderr)
        return set()
    text = spec.read_text(encoding="utf-8")
    return {ch for ch in text if "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿"}


def find_sc_index(ttc: TTCollection) -> int:
    for index, font in enumerate(ttc.fonts):
        family = font["name"].getDebugName(1) or ""
        if "Noto Serif CJK SC" in family:
            return index
    raise SystemExit("TTC 中找不到 Noto Serif CJK SC")


def make_subset(ttc_path: Path, out_path: Path, chars: set[str]) -> int:
    collection = TTCollection(str(ttc_path))
    index = find_sc_index(collection)
    font = collection.fonts[index]

    options = subset.Options()
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    options.layout_features = ["*"]
    options.drop_tables += ["DSIG"]
    options.notdef_outline = True
    options.recalc_bounds = True
    options.recalc_timestamp = False

    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=[ord(ch) for ch in chars])
    subsetter.subset(font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    font.save(str(out_path))
    return out_path.stat().st_size


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    base = gb2312_level1()
    full = base | set(ASCII) | set(PUNCTUATION) | spec_han(args.spec)
    print(f"一级字 {len(base)}，规格汉字 {len(spec_han(args.spec))}，合计码位 {len(full)}")

    outputs = [
        (REGULAR_TTC, args.out / "noto_serif_sc_regular.otf"),
        (BOLD_TTC, args.out / "noto_serif_sc_bold.otf"),
    ]

    for ttc, out in outputs:
        size = make_subset(ttc, out, full)
        if size > MAX_BYTES:
            print(f"[warn] {out.name} 为 {size / 1048576:.2f} MiB，超过 3 MiB，退化为一级字 + 规格汉字")
            fallback = base | set(PUNCTUATION) | spec_han(args.spec)
            size = make_subset(ttc, out, fallback)
        if size > MAX_BYTES:
            raise SystemExit(f"{out.name} 仍为 {size / 1048576:.2f} MiB，超过 3 MiB 上限")
        print(f"{out}  {size / 1048576:.2f} MiB  ({size} bytes)")


if __name__ == "__main__":
    main()
