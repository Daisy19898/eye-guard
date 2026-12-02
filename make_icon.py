# -*- coding: utf-8 -*-
"""生成应用图标 eye.ico / eye.png（开发用，运行一次即可）。"""

import math
import os

from PIL import Image, ImageDraw, ImageFilter

HOME = os.path.dirname(os.path.abspath(__file__))
N = 256


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def main():
    # 背景：深色渐变 + 一圈柔光
    top, bottom = (18, 40, 47), (6, 15, 19)
    bg = Image.new("RGB", (N, N))
    d = ImageDraw.Draw(bg)
    for y in range(N):
        d.line([(0, y), (N, y)], fill=lerp(top, bottom, (y / (N - 1)) ** 0.9))

    glow = Image.new("RGB", (N, N), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for k in range(40):
        r = 118 - k * 2.6
        gd.ellipse([N / 2 - r, N * 0.52 - r, N / 2 + r, N * 0.52 + r],
                   fill=lerp((8, 30, 32), (24, 92, 88), k / 39.0))
    glow = glow.filter(ImageFilter.GaussianBlur(26))
    bg = Image.blend(bg, glow, 0.55)

    img = bg.convert("RGBA")
    mask = rounded_mask(N, 58)

    # 眼睛（杏形）：上下两条对称正弦曲线
    cx, cy = N / 2, N * 0.52
    w, h = 166, 88
    upper, lower = [], []
    steps = 140
    for i in range(steps + 1):
        t = i / steps
        x = cx - w / 2 + w * t
        s = math.sin(math.pi * t) ** 1.25
        upper.append((x, cy - h / 2 * s))
        lower.append((x, cy + h / 2 * s))

    eye = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ed = ImageDraw.Draw(eye)
    ed.polygon(upper + lower[::-1], fill=(70, 210, 192, 255))

    # 瞳孔 + 高光
    pr = 29
    pcy = cy + 2
    ed.ellipse([cx - pr, pcy - pr, cx + pr, pcy + pr], fill=(5, 33, 31, 255))
    ed.ellipse([cx - pr + 7, pcy - pr + 7, cx + pr - 7, pcy + pr - 7],
               outline=(120, 232, 217, 220), width=3)
    ed.ellipse([cx - 12, pcy - 14, cx + 0, pcy - 2], fill=(235, 255, 252, 235))

    img = Image.alpha_composite(img, eye)

    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    out.save(os.path.join(HOME, "eye.png"))

    # 注意：ICO 里的小尺寸必须是 BMP(DIB) 帧。全部写成 PNG 时资源管理器
    # 拿不到像素，桌面/任务栏会显示成空白图标。
    sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48),
             (64, 64), (96, 96), (128, 128), (256, 256)]
    ico = os.path.join(HOME, "eye.ico")
    try:
        out.save(ico, sizes=sizes, bitmap_format="bmp")
    except TypeError:                       # 老版本 Pillow 没有该参数
        out.save(ico, sizes=sizes)
    print("icon ok", os.path.getsize(ico), "bytes")


if __name__ == "__main__":
    main()
