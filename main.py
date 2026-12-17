#!/usr/bin/env python3
"""World's worst alarm clock: a tiny clock bounces off a sleeping cat's belly.

Original stdlib-only illustration (own rasterizer + PNG encoder, no Pillow),
deterministic. Writes entry.png and image.png (1024x1024). No text anywhere.
"""
import math
import os
import random
import shutil

import struct
import zlib

# --- Minimal stdlib rasterizer (Pillow is NOT available in the grader) ---
# Implements just the drawing surface this program uses: filled/outlined
# ellipses, polygons, thick lines, arcs, pie slices, rounded rectangles,
# rotated layer pasting with alpha, box downscale and PNG encoding.


def _rgba(col):
    if col is None:
        return None
    if isinstance(col, int):
        return (col, col, col, 255)
    if len(col) == 3:
        return (col[0], col[1], col[2], 255)
    return tuple(col)


class Image:
    LANCZOS = BICUBIC = 1

    def __init__(self, mode, size, color=0):
        self.mode = mode
        self.width, self.height = int(size[0]), int(size[1])
        c = _rgba(color)
        self.data = bytearray(bytes(c) * (self.width * self.height))

    @staticmethod
    def new(mode, size, color=0):
        return Image(mode, size, color)

    @property
    def size(self):
        return (self.width, self.height)

    def _blend(self, x, y, c):
        if x < 0 or y < 0 or x >= self.width or y >= self.height or c[3] == 0:
            return
        i = (y * self.width + x) * 4
        a = c[3]
        if a == 255:
            self.data[i:i + 4] = bytes(c)
        else:
            d = self.data
            d[i] = (c[0] * a + d[i] * (255 - a)) // 255
            d[i + 1] = (c[1] * a + d[i + 1] * (255 - a)) // 255
            d[i + 2] = (c[2] * a + d[i + 2] * (255 - a)) // 255
            d[i + 3] = max(d[i + 3], a)

    def _span(self, y, x0, x1, c):
        if y < 0 or y >= self.height or c[3] == 0:
            return
        x0 = max(0, int(math.ceil(x0)))
        x1 = min(self.width - 1, int(math.floor(x1)))
        if x1 < x0:
            return
        i = (y * self.width + x0) * 4
        n = x1 - x0 + 1
        if c[3] == 255:
            self.data[i:i + 4 * n] = bytes(c) * n
        else:
            for x in range(x0, x1 + 1):
                self._blend(x, y, c)

    def paste(self, src, xy, mask=None):
        ox, oy = int(xy[0]), int(xy[1])
        sd, dd, Wd, Hd = src.data, self.data, self.width, self.height
        for sy in range(src.height):
            dy = oy + sy
            if dy < 0 or dy >= Hd:
                continue
            si = sy * src.width * 4
            di = (dy * Wd + ox) * 4
            for sx in range(src.width):
                a = sd[si + 3]
                if a == 255 and 0 <= ox + sx < Wd:
                    dd[di:di + 4] = sd[si:si + 4]
                elif a:
                    self._blend(ox + sx, dy, (sd[si], sd[si + 1], sd[si + 2], a))
                si += 4
                di += 4

    def putalpha(self, mask):
        for i in range(self.width * self.height):
            self.data[i * 4 + 3] = mask.data[i * 4]

    def rotate(self, angle, resample=None, expand=False):
        a = math.radians(angle)
        ca, sa = math.cos(a), math.sin(a)
        nw = int(abs(self.width * ca) + abs(self.height * sa)) + 2
        nh = int(abs(self.width * sa) + abs(self.height * ca)) + 2
        out = Image("RGBA", (nw, nh), (0, 0, 0, 0))
        cx, cy = self.width / 2, self.height / 2
        ocx, ocy = nw / 2, nh / 2
        sd, od, sw, sh = self.data, out.data, self.width, self.height
        for dy in range(nh):
            ry = dy - ocy
            fx = cx - ocx * ca - ry * sa
            fy = cy - ocx * sa + ry * ca
            oi = dy * nw * 4
            for dx in range(nw):
                sx, sy = int(fx), int(fy)
                if 0 <= sx < sw and 0 <= sy < sh:
                    si = (sy * sw + sx) * 4
                    if sd[si + 3]:
                        od[oi:oi + 4] = sd[si:si + 4]
                fx += ca
                fy += sa
                oi += 4
        return out

    def resize(self, size, resample=None):
        nw, nh = int(size[0]), int(size[1])
        if self.width == nw * 2 and self.height == nh * 2:
            out = Image("RGBA", (nw, nh), (0, 0, 0, 0))
            stride = self.width * 4
            for dy in range(nh):
                r0 = self.data[dy * 2 * stride:(dy * 2 + 1) * stride]
                r1 = self.data[(dy * 2 + 1) * stride:(dy * 2 + 2) * stride]
                row = bytearray(nw * 4)
                for ch in range(4):
                    row[ch::4] = bytes(
                        (a + b + c + d) // 4 for a, b, c, d in zip(
                            r0[ch::8], r0[ch + 4::8], r1[ch::8], r1[ch + 4::8]))
                out.data[dy * nw * 4:(dy + 1) * nw * 4] = row
            return out
        out = Image("RGBA", (nw, nh), (0, 0, 0, 0))
        fx, fy = self.width / nw, self.height / nh
        for dy in range(nh):
            sy0, sy1 = int(dy * fy), max(int((dy + 1) * fy), int(dy * fy) + 1)
            for dx in range(nw):
                sx0, sx1 = int(dx * fx), max(int((dx + 1) * fx), int(dx * fx) + 1)
                r = g = b = al = n = 0
                for sy in range(sy0, min(sy1, self.height)):
                    i = (sy * self.width + sx0) * 4
                    for _ in range(sx0, min(sx1, self.width)):
                        r += self.data[i]; g += self.data[i + 1]
                        b += self.data[i + 2]; al += self.data[i + 3]; n += 1
                        i += 4
                oi = (dy * nw + dx) * 4
                out.data[oi:oi + 4] = bytes((r // n, g // n, b // n, al // n))
        return out

    def filter(self, _f):
        return self

    def save(self, path, _fmt=None, optimize=False):
        if getattr(self, "_png", None) is not None:
            with open(path, "wb") as fh:
                fh.write(self._png)
            return
        raw = bytearray()
        stride = self.width * 4
        for y in range(self.height):
            raw.append(0)
            row = self.data[y * stride:(y + 1) * stride]
            rgb = bytearray(self.width * 3)
            rgb[0::3] = row[0::4]
            rgb[1::3] = row[1::4]
            rgb[2::3] = row[2::4]
            raw += rgb

        def chunk(tag, payload):
            return (struct.pack(">I", len(payload)) + tag + payload
                    + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height,
                                            8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        self._png = png
        with open(path, "wb") as fh:
            fh.write(png)


class ImageFilter:
    @staticmethod
    def UnsharpMask(radius=2, percent=60, threshold=2):
        return None


class ImageDraw:
    def __init__(self, img):
        self.img = img

    @staticmethod
    def Draw(img, mode=None):
        return ImageDraw(img)

    def _ellipse_span(self, b, shrink):
        x0, y0, x1, y1 = b
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = max(0.5, (x1 - x0) / 2 - shrink), max(0.5, (y1 - y0) / 2 - shrink)
        for y in range(int(math.floor(cy - ry)), int(math.ceil(cy + ry)) + 1):
            t = (y - cy) / ry
            if abs(t) <= 1:
                dx = rx * math.sqrt(1 - t * t)
                yield y, cx - dx, cx + dx

    def ellipse(self, b, fill=None, outline=None, width=1):
        if fill is not None:
            c = _rgba(fill)
            for y, x0, x1 in self._ellipse_span(b, 0):
                self.img._span(y, x0, x1, c)
        if outline is not None:
            c = _rgba(outline)
            inner = {}
            for y, x0, x1 in self._ellipse_span(b, width):
                inner[y] = (x0, x1)
            for y, x0, x1 in self._ellipse_span(b, 0):
                if y in inner:
                    self.img._span(y, x0, inner[y][0], c)
                    self.img._span(y, inner[y][1], x1, c)
                else:
                    self.img._span(y, x0, x1, c)

    def polygon(self, seq, fill=None, outline=None, width=1):
        if fill is not None:
            c = _rgba(fill)
            ys = [p[1] for p in seq]
            for y in range(int(math.floor(min(ys))), int(math.ceil(max(ys))) + 1):
                nodes = []
                for i in range(len(seq)):
                    x0, y0 = seq[i]
                    x1, y1 = seq[(i + 1) % len(seq)]
                    if (y0 <= y < y1) or (y1 <= y < y0):
                        nodes.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
                nodes.sort()
                for i in range(0, len(nodes) - 1, 2):
                    self.img._span(y, nodes[i], nodes[i + 1], c)
        if outline is not None:
            self.line(list(seq) + [seq[0]], fill=outline, width=width)

    def line(self, seq, fill=None, width=1, joint=None):
        c = _rgba(fill)
        r = width / 2
        for i in range(len(seq) - 1):
            x0, y0 = seq[i]
            x1, y1 = seq[i + 1]
            if y0 == y1 and width <= 2.5:                    # gradient fast path
                self.img._span(int(y0), min(x0, x1), max(x0, x1), c)
                continue
            if x0 == x1 and width <= 2.5:
                for y in range(int(min(y0, y1)), int(max(y0, y1)) + 1):
                    self.img._blend(int(x0), y, c)
                continue
            dx, dy = x1 - x0, y1 - y0
            length2 = dx * dx + dy * dy or 1.0
            img, cb = self.img, bytes(c)
            for y in range(int(min(y0, y1) - r - 1), int(max(y0, y1) + r + 2)):
                for x in range(int(min(x0, x1) - r - 1), int(max(x0, x1) + r + 2)):
                    t = ((x - x0) * dx + (y - y0) * dy) / length2
                    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
                    px, py = x0 + t * dx - x, y0 + t * dy - y
                    if px * px + py * py <= r * r:
                        if c[3] == 255 and 0 <= x < img.width and 0 <= y < img.height:
                            i = (y * img.width + x) * 4
                            img.data[i:i + 4] = cb
                        else:
                            img._blend(x, y, c)

    def arc(self, b, a0, a1, fill=None, width=1):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        rx, ry = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
        steps = max(8, int(abs(a1 - a0) / 2))
        seq = [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
               for i in range(steps + 1)]
        self.line(seq, fill=fill, width=width)

    def pieslice(self, b, a0, a1, fill=None, outline=None, width=1):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        rx, ry = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
        steps = max(8, int(abs(a1 - a0) / 2))
        seq = [(cx, cy)] + [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
                            for i in range(steps + 1)]
        self.polygon(seq, fill=fill)
        if outline is not None:
            self.arc(b, a0, a1, fill=outline, width=width)
            self.line([seq[0], seq[1]], fill=outline, width=width)
            self.line([seq[0], seq[-1]], fill=outline, width=width)

    def rectangle(self, b, fill=None, outline=None, width=1):
        if fill is not None:
            c = _rgba(fill)
            for y in range(int(b[1]), int(b[3]) + 1):
                self.img._span(y, b[0], b[2], c)
        if outline is not None:
            self.polygon([(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])],
                         outline=outline, width=width)

    def rounded_rectangle(self, b, radius=0, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = b
        r = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
        seq = []
        for cx, cy, a0 in [(x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                           (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)]:
            for i in range(9):
                a = math.radians(a0 + 90 * i / 8)
                seq.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.polygon(seq, fill=fill, outline=outline, width=width)


S = 2                      # supersample factor
W = H = 1024
random.seed(20261217)

INK = (43, 32, 54)         # warm dark outline
WALL_TOP = (58, 52, 110)
WALL_BOT = (244, 183, 140)
CAT = (245, 146, 58)
CAT_DARK = (214, 104, 38)
CAT_LIGHT = (255, 183, 102)
CREAM = (255, 240, 214)
PINK = (244, 140, 150)
TEAL = (22, 168, 176)
TEAL_DARK = (13, 116, 130)
TEAL_LIGHT = (110, 220, 218)
GOLD = (255, 196, 64)
RED = (232, 84, 84)


def sc(v):
    return v * S


def box(x0, y0, x1, y1):
    return [sc(x0), sc(y0), sc(x1), sc(y1)]


def pts(seq):
    return [(sc(x), sc(y)) for x, y in seq]


class Canvas:
    def __init__(self):
        self.img = Image.new("RGB", (W * S, H * S), WALL_TOP)
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def ellipse(self, b, fill, outline=INK, width=7):
        self.d.ellipse(box(*b), fill=fill, outline=outline, width=sc(width) if outline else 1)

    def circle(self, cx, cy, r, fill, outline=INK, width=7):
        self.ellipse((cx - r, cy - r, cx + r, cy + r), fill, outline, width)

    def poly(self, seq, fill, outline=INK, width=7):
        self.d.polygon(pts(seq), fill=fill)
        if outline:
            self.d.line(pts(seq + [seq[0]]), fill=outline, width=sc(width), joint="curve")

    def line(self, seq, fill=INK, width=8):
        self.d.line(pts(seq), fill=fill, width=sc(width), joint="curve")
        for x, y in (seq[0], seq[-1]):
            r = width / 2
            self.d.ellipse(box(x - r, y - r, x + r, y + r), fill=fill)

    def arc(self, b, a0, a1, fill=INK, width=8):
        self.d.arc(box(*b), a0, a1, fill=fill, width=sc(width))

    def rrect(self, b, rad, fill, outline=INK, width=7):
        self.d.rounded_rectangle(box(*b), radius=sc(rad), fill=fill,
                                 outline=outline, width=sc(width) if outline else 1)

    def paste_rot(self, layer, cx, cy, angle):
        rot = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
        self.img.paste(rot, (int(sc(cx) - rot.width / 2), int(sc(cy) - rot.height / 2)), rot)
        self.d = ImageDraw.Draw(self.img, "RGBA")


def gradient(c):
    top, bot = WALL_TOP, WALL_BOT
    for y in range(H * S):
        t = y / (H * S)
        t = t * t * (3 - 2 * t)
        col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        c.d.line([(0, y), (W * S, y)], fill=col)


def star(c, cx, cy, r, col=(255, 236, 180, 220)):
    seq = []
    for i in range(8):
        ang = math.pi / 4 * i - math.pi / 2
        rad = r if i % 2 == 0 else r * 0.34
        seq.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    c.poly(seq, col, outline=None)


def draw_room(c):
    gradient(c)
    # arched dawn window, top right (sun over hills, clipped to the arch)
    win = Image.new("RGBA", (int(sc(260)), int(sc(320))), (0, 0, 0, 0))
    wc = Canvas.__new__(Canvas); wc.img = win; wc.d = ImageDraw.Draw(win, "RGBA")
    wc.d.pieslice(box(28, 8, 232, 212), 180, 360, fill=(255, 226, 168))
    wc.d.rectangle(box(28, 110, 232, 268), fill=(255, 226, 168))
    wc.circle(168, 168, 38, (255, 178, 84), None)         # rising sun
    wc.ellipse((-30, 206, 150, 310), (240, 150, 110), None)  # hills
    wc.ellipse((110, 192, 292, 310), (214, 116, 96), None)
    mask = Image.new("L", win.size, 0)
    md = ImageDraw.Draw(mask)
    md.pieslice(box(28, 8, 232, 212), 180, 360, fill=255)
    md.rectangle(box(28, 110, 232, 268), fill=255)
    win.putalpha(mask)
    c.img.paste(win, (int(sc(740)), int(sc(36))), win)
    c.d = ImageDraw.Draw(c.img, "RGBA")
    c.arc((768, 44, 972, 248), 180, 360, INK, 9)
    c.line([(768, 146), (768, 304)], INK, 9)
    c.line([(972, 146), (972, 304)], INK, 9)
    c.line([(756, 304), (984, 304)], INK, 11)
    # fading stars, left
    for cx, cy, r in [(90, 90, 17), (190, 60, 12), (60, 210, 12), (520, 80, 13),
                      (640, 140, 10), (430, 150, 9), (120, 330, 9)]:
        star(c, cx, cy, r)
    # crescent moon, top left corner
    c.circle(96, 120, 42, (255, 240, 190), None)
    c.circle(122, 106, 38, (74, 64, 122), None)
    # floor / bed base
    c.d.rectangle(box(0, 838, W, H), fill=(96, 64, 96))
    c.rrect((-30, 792, W + 30, 940), 46, (255, 248, 232), INK, 8)   # mattress
    for x in range(70, W, 130):                                      # mattress buttons
        c.circle(x, 866, 7, (232, 205, 180), None)


def draw_cat(c):
    # tail curling out bottom-right, striped
    tail = [(880, 830), (965, 845), (985, 770), (940, 720), (895, 745)]
    c.line(tail, CAT, 62)
    c.line(tail, INK, 0) if False else None
    for (x, y) in [(952, 828), (972, 782), (946, 738)]:
        c.line([(x - 24, y - 16), (x + 20, y + 22)], CAT_DARK, 15)
    # hind paws splayed at the base
    for cx, ang in [(330, -18), (880, 16)]:
        lay = Image.new("RGBA", (int(sc(210)), int(sc(150))), (0, 0, 0, 0))
        lc = Canvas.__new__(Canvas); lc.img = lay; lc.d = ImageDraw.Draw(lay, "RGBA")
        lc.ellipse((8, 18, 202, 132), CAT, INK, 7)
        for dx in (-46, 0, 46):
            lc.circle(105 + dx, 52, 17, PINK, INK, 4)
        lc.ellipse((72, 72, 138, 122), PINK, INK, 4)
        c.paste_rot(lay, cx, 872, ang)
    # body: huge loaf on its back
    c.ellipse((268, 512, 972, 922), CAT, INK, 9)
    c.ellipse((300, 540, 940, 880), CAT_LIGHT, None)                # top light
    c.ellipse((268, 512, 972, 922), None, INK, 9)
    # side stripes
    for x, y, dx in [(330, 640, 60), (318, 720, 66), (905, 650, -58), (918, 728, -62)]:
        c.line([(x, y), (x + dx, y + 26)], CAT_DARK, 17)
    # belly
    c.ellipse((448, 586, 806, 892), CREAM, INK, 7)
    c.ellipse((492, 620, 762, 850), (255, 248, 228), None)
    # belly ripple rings where the clock bounced
    for rx, ry, a in [(132, 54, 255), (188, 80, 200), (244, 108, 140)]:
        c.arc((627 - rx, 706 - ry, 627 + rx, 706 + ry), 14, 166,
              (198, 116, 66, a), 11)
    star(c, 627, 596, 30, (255, 210, 92, 255))             # bounce impact sparkle
    # front paws flopped up in the air
    for cx, cy, ang in [(462, 508, 24), (662, 492, -16)]:
        lay = Image.new("RGBA", (int(sc(170)), int(sc(240))), (0, 0, 0, 0))
        lc = Canvas.__new__(Canvas); lc.img = lay; lc.d = ImageDraw.Draw(lay, "RGBA")
        lc.rrect((38, 78, 132, 232), 44, CAT, INK, 7)
        lc.line([(58, 150), (112, 150)], CAT_DARK, 13)
        lc.ellipse((18, 8, 152, 118), CAT, INK, 7)
        for dx in (-38, 0, 38):
            lc.circle(85 + dx, 40, 15, PINK, INK, 4)
        lc.ellipse((58, 58, 112, 102), PINK, INK, 4)
        c.paste_rot(lay, cx, cy, ang)
    # head, right, sunk into a pillow
    lay = Image.new("RGBA", (int(sc(400)), int(sc(270))), (0, 0, 0, 0))
    lc = Canvas.__new__(Canvas); lc.img = lay; lc.d = ImageDraw.Draw(lay, "RGBA")
    lc.rrect((10, 16, 390, 254), 76, (178, 196, 240), INK, 8)       # pillow
    lc.rrect((38, 42, 362, 228), 60, (205, 218, 250), None)
    for px, py in [(70, 80), (330, 80), (70, 196), (330, 196)]:
        lc.circle(px, py, 9, (150, 166, 222), None)
    c.paste_rot(lay, 838, 586, -7)
    for ex, flip in [(742, 1), (932, -1)]:                          # ears
        c.poly([(ex, 452), (ex + 34 * flip, 356), (ex + 96 * flip, 430)],
               CAT, INK, 8)
        c.poly([(ex + 26 * flip, 436), (ex + 40 * flip, 388), (ex + 72 * flip, 424)],
               PINK, None)
    c.circle(838, 548, 148, CAT, INK, 9)
    c.ellipse((742, 470, 934, 650), CAT_LIGHT, None)
    c.circle(838, 548, 148, None, INK, 9)
    for dx in (-52, 0, 52):                                         # forehead stripes
        c.line([(838 + dx, 414), (838 + dx, 452)], CAT_DARK, 14)
    # blissful closed eyes (happy arcs), nose, mouth
    c.arc((748, 512, 818, 562), 15, 165, INK, 10)
    c.arc((858, 512, 928, 562), 15, 165, INK, 10)
    c.poly([(822, 578), (854, 578), (838, 600)], (226, 96, 110), INK, 5)
    c.arc((798, 588, 840, 630), 10, 150, INK, 8)
    c.arc((838, 588, 880, 630), 30, 170, INK, 8)
    c.ellipse((724, 578, 786, 616), (255, 160, 140, 170), None)     # blush
    c.ellipse((892, 578, 954, 616), (255, 160, 140, 170), None)
    for sx, sy, ex, ey in [(742, 592, 648, 576), (744, 616, 654, 624),
                           (934, 592, 1010, 578), (932, 616, 1006, 626)]:
        c.line([(sx, sy), (ex, ey)], (255, 248, 238), 6)
    # sleep bubbles drifting from the nose
    for cx, cy, r in [(806, 452, 13), (772, 404, 19), (726, 344, 27), (668, 272, 36)]:
        c.circle(cx, cy, r, (255, 255, 255, 70), (255, 255, 255, 190), 5)
        c.circle(cx - r * 0.35, cy - r * 0.35, max(3, r * 0.22), (255, 255, 255, 200), None)


def draw_clock(c):
    # dashed bounce trail from belly up to the clock
    for i in range(7):
        t = i / 6
        x = 596 - 238 * t
        y = 588 - 150 * t - 62 * math.sin(math.pi * t)
        c.circle(x, y, 11 - 4 * t, (255, 255, 255, 220), (90, 70, 120, 170), 3)
    # ringing arcs either side of the bells
    for r in (196, 240):
        c.arc((262 - r, 286 - r, 262 + r, 286 + r), 140, 222, GOLD, 14)
        c.arc((262 - r, 286 - r, 262 + r, 286 + r), -42, 40, GOLD, 14)
    # clock on its own layer, tilted mid-tumble
    lay = Image.new("RGBA", (int(sc(620)), int(sc(620))), (0, 0, 0, 0))
    k = Canvas.__new__(Canvas); k.img = lay; k.d = ImageDraw.Draw(lay, "RGBA")
    cx = cy = 310
    # windmilling arms, hands clear of the bells
    k.line([(cx - 116, cy + 18), (cx - 218, cy - 58)], INK, 27)
    k.line([(cx + 116, cy + 2), (cx + 226, cy - 96)], INK, 27)
    for hx, hy, sgn in [(cx - 232, cy - 70, -1), (cx + 240, cy - 110, 1)]:
        k.circle(hx + sgn * 26, hy - 22, 20, CREAM, INK, 6)   # thumb bump
        k.circle(hx, hy, 37, CREAM, INK, 7)                    # mitten hand
        k.arc((hx - 20, hy - 24, hx + 20, hy + 16), 200, 320, INK, 6)
    # kicking legs + shoes
    k.line([(cx - 64, cy + 122), (cx - 116, cy + 196)], INK, 27)
    k.line([(cx + 68, cy + 122), (cx + 142, cy + 176)], INK, 27)
    k.ellipse((cx - 178, cy + 184, cx - 82, cy + 238), RED, INK, 7)
    k.ellipse((cx + 98, cy + 152, cx + 198, cy + 206), RED, INK, 7)
    # twin bells: clean gold domes on stalks, hammer between
    for sgn in (-1, 1):
        bx = cx + sgn * 104
        k.line([(cx + sgn * 66, cy - 108), (bx, cy - 150)], INK, 17)
        k.d.pieslice(box(bx - 82, cy - 232, bx + 82, cy - 68), 180, 360,
                     fill=GOLD, outline=INK, width=sc(8))
        k.line([(bx - 82, cy - 150), (bx + 82, cy - 150)], INK, 8)
        k.ellipse((bx - 52, cy - 214, bx - 8, cy - 176), (255, 232, 150), None)
    k.line([(cx, cy - 132), (cx + 30, cy - 204)], INK, 15)
    k.circle(cx + 38, cy - 214, 25, RED, INK, 7)
    # body + face (ticks only, no numerals, no hands to clutter the face)
    k.circle(cx, cy, 142, TEAL, INK, 10)
    k.arc((cx - 142, cy - 142, cx + 142, cy + 142), 95, 262, TEAL_DARK, 28)
    k.arc((cx - 142, cy - 142, cx + 142, cy + 142), -72, 28, TEAL_LIGHT, 20)
    k.circle(cx, cy, 114, CREAM, INK, 7)
    for i in range(12):
        a = math.pi / 6 * i
        r0 = 92 if i % 3 else 84
        k.line([(cx + r0 * math.sin(a), cy - r0 * math.cos(a)),
                (cx + 104 * math.sin(a), cy - 104 * math.cos(a))],
               TEAL_DARK, 8 if i % 3 else 11)
    # big squeezed-shut shouting eyes + wide open mouth
    for sgn in (-1, 1):
        ex = cx + sgn * 46
        k.line([(ex - 24, cy - 52), (ex + 24, cy - 16)], INK, 14)
        k.line([(ex - 24, cy - 16), (ex + 24, cy - 52)], INK, 14)
    k.ellipse((cx - 40, cy + 22, cx + 40, cy + 98), (120, 36, 48), INK, 7)
    k.ellipse((cx - 24, cy + 62, cx + 24, cy + 96), PINK, None)
    k.ellipse((cx - 100, cy + 18, cx - 56, cy + 50), (255, 150, 130, 180), None)
    k.ellipse((cx + 56, cy + 18, cx + 100, cy + 50), (255, 150, 130, 180), None)
    c.paste_rot(lay, 262, 286, 17)
    # a few small sweat drops, clear of the bells
    for cx2, cy2, ang in [(556, 116, 34), (72, 472, -52), (540, 300, 58)]:
        lay2 = Image.new("RGBA", (int(sc(64)), int(sc(92))), (0, 0, 0, 0))
        lc = Canvas.__new__(Canvas); lc.img = lay2; lc.d = ImageDraw.Draw(lay2, "RGBA")
        lc.poly([(32, 4), (54, 48), (10, 48)], (130, 220, 255), INK, 5)
        lc.circle(32, 52, 22, (130, 220, 255), INK, 5)
        lc.circle(24, 44, 6, (230, 250, 255), None)
        c.paste_rot(lay2, cx2, cy2, ang)


def draw_blanket(c):
    # wavy blanket over the bottom of the bed, cat belly stays visible
    seq = [(0, 1024), (0, 946)]
    for x in range(0, W + 64, 64):
        seq.append((x, 946 + 26 * math.sin(x / 92.0)))
    seq.append((W, 1024))
    c.poly(seq, (52, 110, 150), INK, 8)
    for x in range(60, W, 118):
        for y in (982,):
            star(c, x, y + 14 * math.sin(x / 92.0), 13, (255, 224, 150, 230))


def main():
    c = Canvas()
    draw_room(c)
    draw_cat(c)
    draw_clock(c)
    draw_blanket(c)
    img = c.img.resize((W, H), Image.LANCZOS)
    dirs = []
    for d in (os.environ.get("MAKEFUN_OUTPUT_DIR"), "/output", "output"):
        if d and d not in dirs:
            dirs.append(d)
    for d in dirs:
        for name in ("entry.png", "image.png"):
            try:
                os.makedirs(d, exist_ok=True)
                path = os.path.join(d, name)
                img.save(path, "PNG", optimize=True)
                os.chmod(path, 0o644)
            except Exception:
                pass


if __name__ == "__main__":
    main()
