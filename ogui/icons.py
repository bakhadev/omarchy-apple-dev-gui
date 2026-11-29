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


def png_flatten(data):
    """Drop the alpha channel (App Store rejects icons with alpha, ITMS-90717), compositing on white."""
    w, h, depth, ctype, _, _, interlace = png_header(data)
    if ctype not in (4, 6):
        return data, False
    if depth != 8 or interlace:
        raise ValueError("16-bit or interlaced PNG with transparency: save it without an alpha channel")
    pos, idat = 8, []
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        if kind == b"IDAT":
            idat.append(data[pos + 8:pos + 8 + n])
        pos += 12 + n
    raw = zlib.decompress(b"".join(idat))
    bpp = 4 if ctype == 6 else 2
    stride = w * bpp
    prev = bytearray(stride)
    out = bytearray()
    p = 0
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
        prev = line
        ch = bpp - 1
        alpha = line[ch::bpp]
        cols = [bytearray(line[k::bpp]) for k in range(ch)]
        if alpha != b"\xff" * w:
            for x in range(w):
                al = alpha[x]
                if al != 255:
                    for col in cols:
                        col[x] = (col[x] * al + 255 * (255 - al)) // 255
        o = bytearray(w * ch)
        for k in range(ch):
            o[k::ch] = cols[k]
        out += b"\x00" + o
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2 if ctype == 6 else 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(out), 9))
            + _chunk(b"IEND", b"")), True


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
