"""ogui.icons.png_flatten: transparency removed (App Store ITMS-90717), composited on white, pixels otherwise kept."""
import struct
import zlib

import pytest

from ogui.icons import png_flatten, png_header


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def _filter(rows, bpp, f):
    """Encode rows (lists of byte values) with PNG filter f (0-4) on every row; f=None cycles through all five."""
    out, prev = bytearray(), [0] * len(rows[0])
    for y, row in enumerate(rows):
        ft = y % 5 if f is None else f
        enc = []
        for i, x in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            pred = (0, a, b, (a + b) >> 1, _paeth(a, b, c))[ft]
            enc.append((x - pred) & 255)
        out += bytes([ft]) + bytes(enc)
        prev = row
    return bytes(out)


def make_png(w, h, ctype, rows, bpp, f=None, depth=8, extra=()):
    ihdr = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0)
    body = b"".join(_chunk(k, b) for k, b in extra)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + body
            + _chunk(b"IDAT", zlib.compress(_filter(rows, bpp, f))) + _chunk(b"IEND", b""))


def chunks(data):
    pos, res = 8, []
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(kind + body) & 0xFFFFFFFF
        res.append((kind, body))
        pos += 12 + n
    return res


def pixels(data, bpp):
    """Rows of an unfiltered (filter 0 on every row) 8-bit PNG, as png_flatten writes them."""
    w, h, *_ = png_header(data)
    raw = zlib.decompress(b"".join(b for k, b in chunks(data) if k == b"IDAT"))
    rows = []
    for y in range(h):
        line = raw[y * (1 + w * bpp):(y + 1) * (1 + w * bpp)]
        assert line[0] == 0
        rows.append(list(line[1:]))
    return rows


def on_white(c, a):
    return (c * a + 255 * (255 - a)) // 255


# 4×3 RGBA image: opaque, half and fully transparent pixels, varied enough that every filter predicts differently
RGBA = [[10, 20, 30, 255, 200, 100, 50, 128, 0, 0, 0, 0, 255, 255, 255, 255],
        [1, 2, 3, 64, 90, 80, 70, 255, 33, 66, 99, 200, 7, 8, 9, 1],
        [250, 5, 125, 255, 0, 255, 0, 0, 128, 128, 128, 128, 60, 70, 80, 255]]


@pytest.mark.parametrize("f", [0, 1, 2, 3, 4, None])
def test_rgba_composited_on_white_with_every_filter(f):
    out, changed = png_flatten(make_png(4, 3, 6, RGBA, 4, f))
    assert changed
    w, h, depth, ctype, *_ , interlace = png_header(out)
    assert (w, h, depth, ctype, interlace) == (4, 3, 8, 2, 0)
    expected = [[on_white(r[i + k], r[i + 3]) for i in range(0, 16, 4) for k in range(3)] for r in RGBA]
    assert pixels(out, 3) == expected
    assert expected[0][6:9] == [255, 255, 255]  # fully transparent → white
    assert expected[0][0:3] == [10, 20, 30]      # opaque → unchanged


def test_grey_alpha():
    rows = [[0, 255, 100, 0], [200, 128, 50, 255]]  # 2×2 grey+alpha
    out, changed = png_flatten(make_png(2, 2, 4, rows, 2, None))
    assert changed and png_header(out)[3] == 0
    assert pixels(out, 1) == [[0, 255], [on_white(200, 128), 50]]


def test_opaque_png_unchanged():
    data = make_png(2, 1, 2, [[1, 2, 3, 4, 5, 6]], 3)
    assert png_flatten(data) == (data, False)
    pal = make_png(2, 1, 3, [[0, 1]], 1, extra=[(b"PLTE", bytes([1, 2, 3, 4, 5, 6]))])
    assert png_flatten(pal) == (pal, False)


def test_palette_with_trns():
    plte = bytes([255, 0, 0, 0, 0, 255, 9, 9, 9])  # red, blue, grey
    trns = bytes([0, 128])                        # red fully transparent, blue half; grey (no entry) opaque
    data = make_png(3, 1, 3, [[0, 1, 2]], 1, extra=[(b"PLTE", plte), (b"tRNS", trns)])
    out, changed = png_flatten(data)
    assert changed
    kinds = dict(chunks(out))
    assert b"tRNS" not in kinds
    assert list(kinds[b"PLTE"]) == [255, 255, 255, on_white(0, 128), on_white(0, 128), 255, 9, 9, 9]
    # the indices themselves are untouched
    src_idat = dict(chunks(data))[b"IDAT"]
    assert zlib.decompress(kinds[b"IDAT"]) == zlib.decompress(src_idat)


@pytest.mark.parametrize("f", [0, 1, 4, None])
def test_rgb_colour_key(f):
    rows = [[1, 2, 3, 0, 255, 0, 1, 2, 3], [0, 255, 0, 0, 255, 1, 7, 7, 7]]
    trns = struct.pack(">3H", 0, 255, 0)  # pure green is transparent
    out, changed = png_flatten(make_png(3, 2, 2, rows, 3, f, extra=[(b"tRNS", trns)]))
    assert changed and b"tRNS" not in dict(chunks(out))
    assert pixels(out, 3) == [[1, 2, 3, 255, 255, 255, 1, 2, 3], [255, 255, 255, 0, 255, 1, 7, 7, 7]]


def test_grey_colour_key():
    out, changed = png_flatten(make_png(3, 1, 0, [[5, 0, 9]], 1, extra=[(b"tRNS", struct.pack(">H", 0))]))
    assert changed and pixels(out, 1) == [[5, 255, 9]]


def test_colour_space_chunks_kept_and_sbit_dropped():
    extra = [(b"gAMA", struct.pack(">I", 45455)), (b"sRGB", b"\x00"), (b"sBIT", b"\x08\x08\x08\x08"),
             (b"tEXt", b"Software\x00x")]
    kinds = [k for k, _ in chunks(png_flatten(make_png(4, 3, 6, RGBA, 4, 0, extra=extra))[0])]
    assert kinds == [b"IHDR", b"gAMA", b"sRGB", b"IDAT", b"IEND"]


def test_unsupported_transparency_is_refused():
    rows16 = [[0, 1, 0, 2, 0, 3, 255, 255]]  # 1×1 RGBA, 16 bits per sample
    with pytest.raises(ValueError, match="16-bit"):
        png_flatten(make_png(1, 1, 6, rows16, 8, 0, depth=16))
    with pytest.raises(ValueError, match="16-bit"):
        png_flatten(make_png(1, 1, 2, [[0, 1, 0, 2, 0, 3]], 6, 0, depth=16, extra=[(b"tRNS", b"\0" * 6)]))


def test_not_a_png():
    with pytest.raises(ValueError, match="not a PNG"):
        png_flatten(b"GIF89a" + b"\0" * 40)
