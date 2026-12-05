#!/usr/bin/env python3
"""从 media/flux.svg 的标志形状生成 Flux IDE 多尺寸图标。

不依赖 SVG 渲染器：直接用 Pillow 按 flux.svg 的路径坐标重绘
（线框菱形 + 电光青绿闪电），超采样后缩放，输出:

    apps/vscode-extension/media/icons/flux-ide-<size>.png  (16/24/32/48/64/128/256/512)
    apps/vscode-extension/media/icons/flux-ide.ico        (16/32/48/256)

只提交生成结果；构建脚本在组装 VSCodium 底座后用它替换原版图标。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 32, 48, 256)
SS = 8  # 超采样倍数

DIAMOND = [(12.0, 2.6), (20.5, 6.0), (20.5, 18.0), (12.0, 21.4), (3.5, 18.0), (3.5, 6.0)]
BOLT = [
    (13.5, 7.4),
    (8.5, 13.1),
    (11.7, 13.1),
    (10.5, 17.4),
    (15.5, 11.5),
    (12.3, 11.5),
]


def render(size: int) -> Image.Image:
    work = size * SS
    scale = work / 24.0
    image = Image.new("RGBA", (work, work), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    diamond = [(x * scale, y * scale) for x, y in DIAMOND]
    stroke = max(1, round(1.6 * scale))
    draw.line(diamond + [diamond[0]], fill=(201, 211, 208, 255), width=stroke, joint="curve")

    bolt = [(x * scale, y * scale) for x, y in BOLT]
    # 路径末尾的 Z 自动闭合；显式补上起点更稳
    draw.polygon(bolt, fill=(61, 245, 168, 255))

    return image.resize((size, size), Image.LANCZOS)


def main() -> int:
    out_dir = Path(__file__).resolve().parent.parent / "apps/vscode-extension/media/icons"
    out_dir.mkdir(parents=True, exist_ok=True)

    for size in SIZES:
        render(size).save(out_dir / f"flux-ide-{size}.png")

    base = render(256)
    base.save(out_dir / "flux-ide.ico", format="ICO", sizes=[(s, s) for s in ICO_SIZES])

    print(f"已生成 Flux IDE 图标到 {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
