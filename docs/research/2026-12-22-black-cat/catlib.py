"""黒い猫のシルエット。部品を合わせてから輪郭全体をなめらかにし、1 本の線にする。"""

import numpy as np
from scipy.interpolate import CubicSpline
from shapely import affinity as A
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

INK = "#161616"
KAKI = "#f08a24"


def cr(pts, closed=True, n=16):
    """通る点を決めて、曲がり方まで続くなめらかな線（3 次スプライン）にする。"""
    P = [tuple(map(float, p)) for p in pts]
    if closed:
        P = P + [P[0]]
    P = np.array(P)
    d = np.maximum(np.hypot(*np.diff(P[:, :2], axis=0).T), 1e-6) ** 0.62
    t = np.r_[0, np.cumsum(d)]
    f = CubicSpline(t, P, bc_type="periodic" if closed else "natural")
    u = np.linspace(0, t[-1], n * (len(P) - 1) + 1)
    q = f(u)
    if closed:
        q = q[:-1]
    return [tuple(x) for x in q]


def blob(pts):
    return Polygon(cr(pts)).buffer(0)


def limb(pts, n=14):
    """(x, y, 太さの半分) を通る、太さの変わる線。"""
    q = cr(pts, closed=False, n=n)
    parts = []
    for a, b in zip(q, q[1:], strict=False):
        parts.append(
            unary_union(
                [Point(a[:2]).buffer(max(a[2], 0.3), 24), Point(b[:2]).buffer(max(b[2], 0.3), 24)]
            ).convex_hull
        )
    return unary_union(parts)


def ell(x, y, rx, ry, rot=0):
    return A.translate(
        A.rotate(A.scale(Point(0, 0).buffer(1, 48), rx, ry), rot, origin=(0, 0)), x, y
    )


def smooth(g, dent=8, tip=1.6):
    """dent：へこんだ角（つなぎ目）の丸み、tip：出っぱった角（耳の先）の丸み。"""
    g = g.buffer(dent, 32).buffer(-dent, 32)
    return g.buffer(-tip, 32).buffer(tip, 32)


def soft(g, sig=5.0, step=1.0):
    """輪郭を点の列にして、となりの点とならす（ぎこちない曲がりを消す）。"""
    out = []
    for p in g.geoms if hasattr(g, "geoms") else [g]:
        rings = []
        for r in [p.exterior, *p.interiors]:
            n = max(24, int(r.length / step))
            q = np.array([r.interpolate(i / n, normalized=True).coords[0] for i in range(n)])
            k = int(sig * 3 / step) + 1
            w = np.exp(-0.5 * (np.arange(-k, k + 1) * step / sig) ** 2)
            w /= w.sum()
            q = sum(w[j + k] * np.roll(q, j, axis=0) for j in range(-k, k + 1))
            rings.append(q)
        out.append(Polygon(rings[0], rings[1:]).buffer(0))
    return unary_union(out)


def head(x, y, s=1, rot=0, ear=1.0, perk=0, wh=(1, 1), wl=1.0):
    """正面の頭。横に少し広い丸で、ほおが張り、あごは小さい。耳は低めで外へ開く。"""
    H = [
        (0, -38),
        (21, -35),
        (40, -23),
        (51, -2),
        (49, 15),
        (37, 29),
        (18, 36),
        (0, 37.5),
        (-18, 36),
        (-37, 29),
        (-49, 15),
        (-51, -2),
        (-40, -23),
        (-21, -35),
    ]
    skull = blob(H)

    def earp(sg):
        tip = (39.5 + perk, -34 - 35 * ear)
        o = cr([(42, -10), (45, -36), tip], False)
        i = cr([tip, (25, -51 - 5 * ear), (10, -32)], False)
        return Polygon([(sg * a, b) for a, b in o + i[1:] + [(0, 0)]]).buffer(0)

    g = smooth(unary_union([skull, earp(1), earp(-1)]), 6, 1.2)
    g = smooth(soft(g, 2.2, 0.5), 0.5, 1.2)
    w = []
    for sg, on in ((-1, wh[0]), (1, wh[1])):
        if not on:
            continue
        for y0, dy, L in ((4, -7, 33), (11.5, 0, 37), (19, 7, 32)):
            L *= wl
            w.append(
                limb(
                    [
                        (sg * 38, y0, 1.35),
                        (sg * (38 + L * 0.55), y0 + dy * 0.32, 1.15),
                        (sg * (38 + L), y0 + dy, 0.5),
                    ],
                    8,
                )
            )

    def f(q):
        return A.translate(A.rotate(A.scale(q, s, s, origin=(0, 0)), rot, origin=(0, 0)), x, y)

    return f(g), f(unary_union(w)) if w else Polygon()


def join(body, hd, sig=5, neck=12, ground=True, tail=None):
    b = soft(smooth(body, 8, 1.5), sig)
    if tail is not None:
        b = soft(smooth(unary_union([b, soft(tail, 1.5)]), 16, 1.5), 1.5)
    if ground:
        b = b.intersection(box(-400, -600, 400, 0))
    return smooth(unary_union([b, hd]), neck, 1.6)


def path(g, tol=0.025):
    if g.is_empty:
        return ""
    d = ""
    for p in g.geoms if hasattr(g, "geoms") else [g]:
        if p.geom_type != "Polygon":
            continue
        p = p.simplify(tol)
        for r in [p.exterior, *p.interiors]:
            c = list(r.coords)[:-1]
            d += "M" + "L".join(f"{x:.2f},{y:.2f}" for x, y in c) + "Z"
    return d


class Cat:
    """体（body）・ひげ（whisk）・体の中の細いすき間（line）・柿色の印（marks）。"""

    def __init__(self, body, whisk=None, line=None, marks=None):
        self.body = body
        self.whisk = whisk or Polygon()
        self.line = line or Polygon()
        self.marks = marks or Polygon()

    def svg(self, x=0, y=0, k=1, col=INK, mark=KAKI, rim=None, rimw=5, flip=False):
        """rim：暗い画面で黒い猫が見えるように付けるふちの色。"""
        solid = self.body if self.line.is_empty else self.body.difference(self.line)
        o = ""
        if rim:
            edge = unary_union([self.body.buffer(rimw), self.whisk.buffer(rimw * 0.45)])
            o += f'<path d="{path(edge)}" fill="{rim}"/>'
        o += f'<path d="{path(solid)}" fill="{col}" fill-rule="evenodd"/>'
        o += f'<path d="{path(self.whisk)}" fill="{col}"/>'
        if not self.marks.is_empty:
            o += f'<path d="{path(self.marks)}" fill="{mark}"/>'
        return f'<g transform="translate({x},{y}) scale({-k if flip else k},{k})">{o}</g>'
