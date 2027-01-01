"""いくつかの統計を 1 枚にまとめるグラフの形（SVG。templates/graph_card.html に入る）。

- 折れ線（lines）：横は年の間隔どおり、縦の下の端は 0。線の名前と数は、線の両端のそばに書く。
  中ほどの点の数は、書ける幅があるときだけ、線の外側に少し小さく書く
- 増減（change）：0 の線から、増えた分は上へ、減った分は下へ。名前は、棒の反対の側に書く

長さの単位は、幅 1000 の中の割合。画面の文字のいちばん狭い幅（700px）でも、字は 24px より大きい。
色と字の太さは、テンプレートが class で決める。
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from typing import Any

from koten.script.graphs import CHANGE, change_text, name_parts, width
from koten.stats.series import to_decimal

W, H = 1000, 500
NAME, VALUE, SMALL = 38, 56, 36  # 名前・数・年（と 0 と、数のあとの単位）の字の大きさ
MID = 42  # 中ほどの点の数の、字の大きさ
GAP = 28  # 点と文字のあいだ
FOOT = 66  # 年を書く高さ
DOT = 13  # 点の大きさ
BLOCK = 104  # 名前と数の 2 行の高さ
THIN = 3  # 数と単位のあいだ


def _text(cls: str, x: float, y: float, body: str, anchor: str = "middle", size: int = 0) -> str:
    font = f' font-size="{size}"' if size else ""
    return f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{font}>{body}</text>'


def _axis(left: float, right: float, y: float) -> str:
    """0 の線。"""
    return f'<line class="axis" x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}"/>'


def _figure(text: str, unit: str) -> str:
    """数と、小さい単位。"""
    bare = text.removesuffix(unit) if unit else text
    if not unit:
        return html.escape(bare)
    small = f'<tspan class="unit" dx="{THIN}" font-size="{SMALL}">{html.escape(unit)}</tspan>'
    return html.escape(bare) + small


def _tail(unit: str) -> int:
    """数のあとの単位の幅。"""
    return THIN + len(unit) * SMALL if unit else 0


def _spread(ys: Sequence[float], low: float, high: float) -> list[float]:
    """文字のまん中の高さ。重なる文字は、同じだけ上と下へずらす（はじめの並びの順で返す）。"""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = [min(max(y, low), high) for y in ys]
    for a, b in zip(order, order[1:], strict=False):
        if (short := BLOCK - (out[b] - out[a])) > 0:
            top = min(max(out[a] - short / 2, low), high - BLOCK)
            out[a], out[b] = top, top + BLOCK
    return out


def _middle(
    spots: Sequence[Sequence[tuple[float, float]]], n: int, i: int, room: float, floor: float
) -> float | None:
    """n 本目の線の、中ほどの i 番目の点の数を書く高さ。幅か高さが足りなければ None。

    線が 2 本なら、上の線の数は点の上、下の線の数は点の下。1 本なら、谷の点だけ下に書く。
    """
    (x0, before), (x, y), (x1, after) = spots[n][i - 1 : i + 2]
    if min(x - x0, x1 - x) < room:
        return None
    others = [s[i][1] for k, s in enumerate(spots) if k != n]
    above = y <= min(others) if others else not (before < y and after < y)
    half = room / 2
    sides = (y + (before - y) * half / (x - x0), y + (after - y) * half / (x1 - x))
    if above:
        return min(y, *sides) - DOT - 10
    at = max(y, *sides) + DOT + 10 + MID * 0.78
    return at if at <= floor else None


def _lines(stat: dict[str, Any]) -> str:
    unit = str(stat.get("unit") or "")
    rows = [
        (str(r["name"]), [(int(p["year"]), str(p["value"]), str(p["label"])) for p in r["points"]])
        for r in stat["rows"]
    ]
    values = [[float(to_decimal(v) or 0) for _, v, _ in pts] for _, pts in rows]
    low, high = min(0.0, *map(min, values)), max(0.0, *map(max, values))
    side = GAP + max(
        max(width(name) * NAME, width(v) * VALUE + _tail(unit))
        for name, pts in rows
        for v in (pts[0][1], pts[-1][1])
    )
    first, last = rows[0][1][0][0], rows[0][1][-1][0]
    top, bottom = BLOCK / 2, H - FOOT

    def x_of(year: int) -> float:
        return side + (year - first) / ((last - first) or 1) * (W - 2 * side)

    def y_of(value: float) -> float:
        return bottom - (value - low) / ((high - low) or 1) * (bottom - top)

    zero = y_of(0)
    out = [_axis(side, W - side, zero)]
    marks = ("one", "two")
    spots = [
        [(x_of(p[0]), y_of(v)) for p, v in zip(pts, vals, strict=True)]
        for (_, pts), vals in zip(rows, values, strict=True)
    ]
    for cls, xy in zip(marks, spots, strict=False):
        at = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
        out.append(f'<polyline class="line {cls}" points="{at}"/>')
    for n, (cls, xy) in enumerate(zip(marks, spots, strict=False)):
        for i, (x, y) in enumerate(xy):
            # あとの線の点とほとんど重なる点は、大きくして、外側に見えるようにする
            under = any(abs(y - later[i][1]) < DOT for later in spots[n + 1 :])
            r = DOT * 1.7 if under else DOT
            out.append(f'<circle class="dot {cls}" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}"/>')
    starts = _spread([xy[0][1] for xy in spots], top, bottom - BLOCK / 2)
    ends = _spread([xy[-1][1] for xy in spots], top, bottom - BLOCK / 2)
    for (name, pts), cls, a, b in zip(rows, marks, starts, ends, strict=False):
        for y, x, anchor, value in (
            (a, side - GAP, "end", pts[0][1]),
            (b, W - side + GAP, "start", pts[-1][1]),
        ):
            out.append(_text("name", x, y - 14, html.escape(name), anchor, NAME))
            out.append(_text(f"value {cls}", x, y + 42, _figure(value, unit), anchor, VALUE))
    for n, ((_, pts), cls) in enumerate(zip(rows, marks, strict=False)):
        for i in range(1, len(pts) - 1):
            room = width(pts[i][1].removesuffix(unit)) * MID + _tail(unit) + 16
            at = _middle(spots, n, i, room, min(zero, bottom) - 10)
            if at is not None:
                x = spots[n][i][0]
                out.append(_text(f"mid {cls}", x, at, _figure(pts[i][1], unit), "middle", MID))
    if all(abs(y - zero) > BLOCK for y in starts):  # 0 から始まる目盛りだと分かるように
        out.append(_text("zero", side - GAP, zero + 4, html.escape(f"0{unit}"), "end", SMALL))
    shown: list[float] = []
    years = [(x_of(y), label) for y, _, label in rows[0][1]]
    for n, (x, label) in enumerate(years):
        room = width(label) * SMALL + 16
        near = shown and x - shown[-1] < room or n < len(years) - 1 and years[-1][0] - x < room
        if n and n < len(years) - 1 and near:
            continue
        shown.append(x)
        out.append(_text("year", x, H - 12, html.escape(label), "middle", SMALL))
    return "".join(out)


def _bars(stat: dict[str, Any]) -> str:
    unit = str(stat.get("unit") or "")
    rows = []
    for r in stat["rows"]:
        a, b = (str(p["value"]) for p in (r["points"][0], r["points"][-1]))
        diff = float((to_decimal(b) or 0) - (to_decimal(a) or 0))
        rows.append((name_parts(str(r["name"])), diff, change_text(a, b, unit)))
    slot = W / len(rows)
    figure = max(width(t.removesuffix(unit)) for _, _, t in rows)
    size = min(VALUE, int((slot - _tail(unit)) / (figure + 0.25)))
    up = max((d for _, d, _ in rows if d >= 0), default=None)  # 変わらない棒の数も、上に書く
    down = max((-d for _, d, _ in rows if d < 0), default=None)
    step = NAME + 6
    over = max((len(n) for n, d, _ in rows if d < 0), default=0) * step + 16  # 減った棒の名前
    under = max((len(n) for n, d, _ in rows if d >= 0), default=0) * step + 16
    room = size + 16  # 棒の先の数の高さ

    def zero_and_end(scale: float) -> tuple[float, float]:
        above = max(over, 0 if up is None else up * scale + room)
        return above, above + max(under, 0 if down is None else down * scale + room)

    least, most = 0.0, H / (max(up or 0, down or 0) or 1)
    for _ in range(40):  # 名前と数を入れて、枠に収まるいちばん長い棒にする
        mid = (least + most) / 2
        least, most = (mid, most) if zero_and_end(mid)[1] <= H else (least, mid)
    zero = zero_and_end(least)[0]
    thick = min(120.0, slot * 0.58)
    out = []
    for n, (name, diff, text) in enumerate(rows):
        x, tall = slot * (n + 0.5), abs(diff) * least
        cls = "up" if diff > 0 else "down" if diff < 0 else "same"
        top = zero if diff < 0 else zero - tall
        out.append(
            f'<rect class="bar {cls}" x="{x - thick / 2:.1f}" y="{top:.1f}" width="{thick:.1f}"'
            f' height="{tall:.1f}" rx="4"/>'
        )
        at = zero + tall + size * 0.95 if diff < 0 else top - 14
        out.append(_text(f"value {cls}", x, at, _figure(text, unit), "middle", size))
        start = zero - 18 - step * (len(name) - 1) if diff < 0 else zero + NAME + 6
        out += [
            _text("name", x, start + step * i, html.escape(part), "middle", NAME)
            for i, part in enumerate(name)
        ]
    out.append(_axis(0, W, zero))
    return "".join(out)


def graph_svg(stat: dict[str, Any]) -> str:
    """CardSpec.stat（shape・unit・rows）から SVG。文字はここでエスケープする。"""
    shape = str(stat.get("shape") or "")
    body = _bars(stat) if shape == CHANGE else _lines(stat)
    cls = re.sub(r"\W", "", shape)
    return f'<svg class="graph {cls}" viewBox="0 0 {W} {H}">{body}</svg>'
