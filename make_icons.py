# -*- coding: utf-8 -*-
"""生成肯度助手「线条工具箱 + 助手星芒」图标（与 webui/logo-app.svg 一致）。"""
from PIL import Image, ImageDraw

S = 1024
K = S / 24.0
BG = (0xFF, 0xF8, 0xEE, 255)
BLUE = (0x25, 0x63, 0xEB, 255)
ORANGE = (0xFF, 0x6B, 0x35, 255)
YELLOW = (0xFF, 0xD1, 0x66, 255)
GREEN = (0x06, 0xD6, 0xA0, 255)


def line(d, pts, width, fill):
    w = int(round(width))
    d.line([(x * K, y * K) for x, y in pts], fill=fill, width=w, joint="curve")
    r = width / 2.0
    for x, y in (pts[0], pts[-1]):
        d.ellipse([x * K - r, y * K - r, x * K + r, y * K + r], fill=fill)


def dot(d, x, y, r, fill):
    d.ellipse([(x - r) * K, (y - r) * K, (x + r) * K, (y + r) * K], fill=fill)


def main():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(6 * K), fill=BG)
    # 工具箱提手（橙色连续线条）
    import math
    handle = [(9, 7.4), (9, 6.0)]
    for i in range(1, 13):
        a = math.radians(180 + 90 * i / 12)
        handle.append((10.5 + 1.5 * math.cos(a), 6.0 + 1.5 * math.sin(a)))
    handle.append((13.5, 4.5))
    for i in range(1, 13):
        a = math.radians(270 + 90 * i / 12)
        handle.append((13.5 + 1.5 * math.cos(a), 6.0 + 1.5 * math.sin(a)))
    handle.append((15, 7.4))
    line(d, handle, 1.8 * K, ORANGE)
    # 蓝色工具箱线条轮廓 + 分隔线
    d.rounded_rectangle([3.4 * K, 7.4 * K, 20.6 * K, 19 * K], radius=int(2.6 * K),
                        outline=BLUE, width=int(1.8 * K))
    d.rectangle([3.4 * K, (11.6 - 0.75) * K, 20.6 * K, (11.6 + 0.75) * K], fill=BLUE)
    # 助手星芒
    star = [(12, 9.4), (12.95, 11.85), (15.4, 12.8), (12.95, 13.75),
            (12, 16.2), (11.05, 13.75), (8.6, 12.8), (11.05, 11.85)]
    d.polygon([(x * K, y * K) for x, y in star], fill=YELLOW)
    d.line([(x * K, y * K) for x, y in star + [star[0]]], fill=ORANGE, width=int(0.9 * K), joint="curve")
    # 青绿铆钉
    dot(d, 6.2, 14.6, 1, GREEN)
    dot(d, 17.8, 14.6, 1, GREEN)
    sizes = [256, 128, 64, 48, 32, 24, 16]
    icons = [img.resize((s, s), Image.LANCZOS) for s in sizes]
    icons[0].save("app_icon.png")
    icons[0].save("app_icon.ico", format="ICO", sizes=[(s, s) for s in sizes])
    prev = img.resize((512, 512), Image.LANCZOS)
    canvas = Image.new("RGBA", (640, 640), (244, 247, 248, 255))
    canvas.alpha_composite(prev, (64, 40))
    canvas.convert("RGB").save("新Logo预览.png")
    print("icons + preview saved: toolbox assistant")


if __name__ == "__main__":
    main()
