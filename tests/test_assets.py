"""assets/icon.ico: what PyInstaller embeds in the exe and the window shows (tools/make_icon.py draws it)."""
import struct
from pathlib import Path

ICO = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"


def test_icon_has_every_windows_size_as_png():
    data = ICO.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)  # an icon, not a cursor
    sizes = []
    for i in range(count):
        w, h, _, _, planes, bpp, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
        assert data[offset:offset + 8] == b"\x89PNG\r\n\x1a\n" and offset + size <= len(data)
        png_w, png_h = struct.unpack(">II", data[offset + 16:offset + 24])
        assert (png_w, png_h) == (w or 256, h or 256) and bpp == 32
        sizes.append(png_w)
    # 256 first: it is the frame Tk's wm iconbitmap falls back to (see helpers.set_window_icon)
    assert sizes == [256, 16, 20, 24, 28, 32, 40, 48, 56, 64, 72, 80, 96, 128]
