"""Cut a character out of a JPEG that has a baked-in grey and white checkerboard.

Pixels that are grey or white and connected to the image edge are made transparent.
Outlined characters stop the fill at their dark outline, so the inside stays opaque.
Usage: python tools/cutout.py SOURCE.jpg DEST.png [crop_bottom_px]
"""
import sys
from collections import deque

from PIL import Image


def is_checker(r, g, b):
    return max(r, g, b) - min(r, g, b) <= 14 and min(r, g, b) >= 165


def cut(src, dst, crop_bottom=None):
    im = Image.open(src).convert("RGB")
    w, h = im.size
    px = im.load()
    mask = bytearray(w * h)  # 1 means background
    q = deque()

    def seed(x, y):
        i = y * w + x
        if not mask[i] and is_checker(*px[x, y]):
            mask[i] = 1
            q.append((x, y))

    for x in range(w):
        seed(x, 0)
        seed(x, h - 1)
    for y in range(h):
        seed(0, y)
        seed(w - 1, y)

    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                i = ny * w + nx
                if not mask[i] and is_checker(*px[nx, ny]):
                    mask[i] = 1
                    q.append((nx, ny))

    out = Image.new("RGBA", (w, h))
    op = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            op[x, y] = (r, g, b, 0 if mask[y * w + x] else 255)
    if crop_bottom:
        out = out.crop((0, 0, w, crop_bottom))
    out = out.crop(out.getchannel("A").getbbox())
    out.save(dst)
    return out.size


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    crop = int(sys.argv[3]) if len(sys.argv) > 3 else None
    print(cut(src, dst, crop))
