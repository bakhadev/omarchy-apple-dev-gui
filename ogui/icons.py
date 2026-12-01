"""PNG app icon: alpha removal without Pillow, finding the icon in an .appiconset."""
import json
import struct
import zlib


def png_header(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    return struct.unpack(">IIBBBBB", data[16:29])  # w, h, depth, ctype, comp, filt, interlace


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def _chunks(data):
    """(kind, body) of every chunk after the signature."""
    pos = 8
    while pos + 8 <= len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        yield data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        pos += 12 + n


# Ancillary chunks kept when the colour type changes: colour space and pixel size stay valid without alpha
# (sBIT, bKGD, hIST and the like depend on the colour type and are dropped).
KEEP = (b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"pHYs")


def _png(w, h, depth, ctype, chunks, kept):
    ihdr = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0)
    body = b"".join(_chunk(k, b) for k, b in kept) + b"".join(_chunk(k, b) for k, b in chunks)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + body + _chunk(b"IEND", b"")


def _unfilter(raw, w, h, bpp):
    """Rows of an 8-bit, non-interlaced image with the PNG filters undone (bpp: bytes per pixel)."""
    stride = w * bpp
    prev = bytearray(stride)
    rows, p = [], 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0:
            raise ValueError(f"broken PNG: unknown filter {f}")
        rows.append(line)
        prev = line
    return rows


def _on_white(c, a):
    return (c * a + 255 * (255 - a)) // 255


def png_flatten(data):
    """Remove transparency (App Store rejects icons with alpha, ITMS-90717), compositing on white. Covers an alpha
    channel (grey+alpha, RGBA) and tRNS transparency (palette, grey or RGB with a transparent colour).
    Returns (png, changed)."""
    w, h, depth, ctype, _, _, interlace = png_header(data)
    chunks = list(_chunks(data))
    trns = next((b for k, b in chunks if k == b"tRNS"), None)
    idat = b"".join(b for k, b in chunks if k == b"IDAT")
    kept = [(k, b) for k, b in chunks if k in KEEP]
    if ctype == 3:  # palette: transparency is per palette entry, so only the palette changes
        if trns is None:
            return data, False
        plte = next((b for k, b in chunks if k == b"PLTE"), None)
        if plte is None:
            raise ValueError("broken PNG: palette image without PLTE")
        pal = bytearray(plte)
        for i, a in enumerate(trns[:len(pal) // 3]):
            for k in range(3):
                pal[3 * i + k] = _on_white(pal[3 * i + k], a)
        return _png(w, h, depth, 3, [(b"PLTE", bytes(pal)), (b"IDAT", idat)], kept), True
    if ctype in (0, 2):  # grey / RGB: tRNS names one fully transparent colour
        if trns is None:
            return data, False
        if depth != 8 or interlace:
            raise ValueError("16-bit, low-bit-depth or interlaced PNG with a transparent colour: "
                             "save it without transparency")
        ch = 1 if ctype == 0 else 3
        key = bytes(v & 255 for v in struct.unpack(f">{ch}H", trns[:2 * ch]))
        out = bytearray()
        for row in _unfilter(zlib.decompress(idat), w, h, ch):
            for x in range(0, w * ch, ch):
                if row[x:x + ch] == key:
                    row[x:x + ch] = b"\xff" * ch
            out += b"\x00" + row
        return _png(w, h, 8, ctype, [(b"IDAT", zlib.compress(bytes(out), 9))], kept), True
    if ctype not in (4, 6):
        raise ValueError(f"unsupported PNG colour type {ctype}")
    if depth != 8 or interlace:
        raise ValueError("16-bit or interlaced PNG with transparency: save it without an alpha channel")
    bpp = 4 if ctype == 6 else 2
    ch = bpp - 1
    out = bytearray()
    for line in _unfilter(zlib.decompress(idat), w, h, bpp):
        alpha = line[ch::bpp]
        cols = [bytearray(line[k::bpp]) for k in range(ch)]
        if alpha != b"\xff" * w:
            for x in range(w):
                al = alpha[x]
                if al != 255:
                    for col in cols:
                        col[x] = _on_white(col[x], al)
        o = bytearray(w * ch)
        for k in range(ch):
            o[k::ch] = cols[k]
        out += b"\x00" + o
    return _png(w, h, 8, 2 if ctype == 6 else 0, [(b"IDAT", zlib.compress(bytes(out), 9))], kept), True


def iconset_best_png(iconset_dir):
    """Largest PNG an .appiconset lists (path), or None."""
    try:
        images = json.loads((iconset_dir / "Contents.json").read_text(encoding="utf-8")).get("images", [])
    except Exception:
        return None, 0

    def px(i):
        try:
            return float(str(i.get("size", "0x0")).split("x")[0]) * float(str(i.get("scale", "1x")).rstrip("x"))
        except ValueError:
            return 0
    files = [i for i in images if i.get("filename") and (iconset_dir / i["filename"]).exists()]
    if not files:
        return None, len(images)
    return iconset_dir / max(files, key=px)["filename"], len(images)
