"""Draws assets/icon.ico (the exe and window icon) and assets/icon.png (1024 px).
Needs Pillow, only for this script: python -m pip install pillow; python tools/make_icon.py
32-256 px: an iPhone outline with a terminal prompt (>_) on a gray gradient; 16 and 24 px: the prompt alone,
since the phone outline turns to mush that small."""
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

N = 1024  # drawing size; every icon size is scaled down from it
TOP, BOTTOM = (107, 114, 128), (55, 65, 81)  # gray-500 -> gray-700
OUT = Path(__file__).resolve().parent.parent / "assets"


def background():
    grad = Image.linear_gradient("L").resize((N, N))
    bg = Image.composite(Image.new("RGB", (N, N), BOTTOM), Image.new("RGB", (N, N), TOP), grad).convert("RGBA")
    mask = Image.new("L", (N, N), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, N - 40, N - 40), radius=210, fill=255)
    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    out.paste(bg, (0, 0), mask)
    return out


def prompt(d, cx, cy, scale, width):
    """>_ centred on (cx, cy): the chevron and the underscore, with round ends."""
    pts = [(cx - 102 * scale, cy - 92 * scale), (cx - 2 * scale, cy), (cx - 102 * scale, cy + 92 * scale)]
    d.line(pts, fill="white", width=width, joint="curve")
    for x, y in pts:
        d.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill="white")
    d.rounded_rectangle((cx + 28 * scale, cy + 88 * scale - width / 2, cx + 128 * scale, cy + 88 * scale + width / 2),
                        radius=width / 2, fill="white")


def full():
    img = background()
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((300, 150, 724, 874), radius=90, outline="white", width=58)  # the phone
    d.rounded_rectangle((452, 200, 572, 236), radius=18, fill="white")               # its speaker
    prompt(d, 512, 512, 1.0, 52)
    return img


def small():
    img = background()
    prompt(ImageDraw.Draw(img), 470, 500, 2.3, 130)
    return img


def ico(frames):
    """An .ico of PNG frames (Windows Vista and later read PNG entries), one per size."""
    blobs = []
    for im in frames:
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        blobs.append(buf.getvalue())
    head = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = b""
    for im, blob in zip(frames, blobs):
        w = im.width if im.width < 256 else 0  # 0 means 256
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    return head + entries + b"".join(blobs)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    big, tiny = full(), small()
    frames = [(tiny if s <= 24 else big).resize((s, s), Image.LANCZOS) for s in (16, 24, 32, 48, 64, 128, 256)]
    (OUT / "icon.ico").write_bytes(ico(frames))
    big.save(OUT / "icon.png", optimize=True)
    print("written:", OUT / "icon.ico", OUT / "icon.png")
