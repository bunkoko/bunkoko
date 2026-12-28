"""場面の絵の部品：台本ごとに描く SVG（config/pictures/<回>/NN.svg）を、どの回も同じ画風で描く。

画面は 1920×1080、地は夜の黒、床の線は y=866（FLOOR）。左右の隅には黒い猫が座る（顔は床の線の
高さ。左は x 19〜168、右は x 1751〜1900、どちらも y 807〜1069）ので、床の線は x 230〜1690 で止め、
隅に大事な物を置かない。文字と数字は描かない。人は丸い頭と太い線で、顔は描かない。髪と服（Wear）
は、性別や職業を区別したほうが分かりやすい絵だけ（2026-12-28 オーナー）。
描き方の決まりと手順は docs/scene_pictures.md。

動きは SVG の中の動き（SMIL）で書く。一度で終わる動作は Act(秒)（1 回だけ動いて止まる）、続くのが
自然な動作は Act(秒, loop=True)（くり返す。始めと終わりの姿をそろえる）。

    def p01():
        act = Act(1.8)
        me = act.person(lambda t: keys(t, (0, sitting(560)), (1.2, sitting(560, droop=1))))
        return picture(desk(740, 1190) + stack(830, 604, 8) + me + floor(), play=1.8)

    if __name__ == "__main__":
        save(__file__, globals())  # 同じフォルダの 01.svg に書く
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

# 色：黒い地と生成り色に、水色（見てほしい物）と灯の色だけを足す
INK, PAPER, FAR, DARK = "#eee7d8", "#5a6068", "#2c3238", "#1c2024"  # 主役・脇の物・遠く・地
SKY, LAMP, OTHER = "#86cff5", "#f0c46a", "#8d897f"  # 見てほしい物・明かり・ほかの人
MID, WALL, GLASS = "#3d444c", "#343b41", "#345061"  # 暗い物・壁や棚・夜の窓
FLOOR = 866  # 床の線
FPS = 20  # 動きを刻む細かさ

Point = tuple[float, float]


def _n(v: float) -> str:
    text = f"{v:.1f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


# --- 線と形 -------------------------------------------------------------------


def line(x1: float, y1: float, x2: float, y2: float, w: float, c: str = INK) -> str:
    return (
        f'<line x1="{_n(x1)}" y1="{_n(y1)}" x2="{_n(x2)}" y2="{_n(y2)}" stroke="{c}"'
        f' stroke-width="{_n(w)}" stroke-linecap="round"/>'
    )


def rect(x: float, y: float, w: float, h: float, c: str, r: float = 0) -> str:
    return (
        f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" rx="{_n(r)}" fill="{c}"/>'
    )


def dot(x: float, y: float, r: float, c: str = INK) -> str:
    return f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" fill="{c}"/>'


def ring(x: float, y: float, r: float, w: float, c: str = INK) -> str:
    return (
        f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" fill="none" stroke="{c}"'
        f' stroke-width="{_n(w)}"/>'
    )


def shape(d: str, c: str) -> str:
    """塗った形（d は SVG の道）。"""
    return f'<path d="{d}" fill="{c}"/>'


def stroke(d: str, w: float, c: str = INK) -> str:
    """線だけの形（d は SVG の道）。"""
    return (
        f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{_n(w)}" stroke-linecap="round"'
        ' stroke-linejoin="round"/>'
    )


def _d(points: Iterable[Point]) -> str:
    return "M" + "L".join(f"{_n(x)} {_n(y)}" for x, y in points)


def limb(points: Iterable[Point], w: float, c: str = INK) -> str:
    """点をつなぐ、端の丸い太い線。"""
    return stroke(_d(points), w, c)


def put(
    body: str, x: float = 0, y: float = 0, *, scale: float = 1, turn: float = 0, flip: bool = False
) -> str:
    """body を (x, y) に置く。body は原点のまわりに描いておく。flip で左右を返す。"""
    steps = [f"translate({_n(x)} {_n(y)})"]
    if turn:
        steps.append(f"rotate({_n(turn)})")
    if scale != 1 or flip:
        steps.append(f"scale({'-' if flip else ''}{scale:g} {scale:g})")
    return f'<g transform="{" ".join(steps)}">{body}</g>'


def fade(body: str, opacity: float) -> str:
    return f'<g opacity="{opacity:g}">{body}</g>'


def zoom(body: str, k: float, x: float = 960) -> str:
    """床の上の点 (x, FLOOR) を動かさずに k 倍にする（人や机を大きく見せる。床の線は入れない）。"""
    return put(body, x * (1 - k), FLOOR * (1 - k), scale=k)


def clip(name: str, x: float, y: float, w: float, h: float, body: str) -> str:
    """四角い枠の中だけを見せる（窓の外の空など）。name は、1 枚の絵の中で重ならない名前。"""
    return (
        f'<clipPath id="{name}">{rect(x, y, w, h, INK, 6)}</clipPath>'
        f'<g clip-path="url(#{name})">{body}</g>'
    )


def glow(x: float, y: float, rx: float, ry: float | None = None, *, sky: bool = False) -> str:
    """ぼんやりした明かり（sky で水色）。"""
    return (
        f'<ellipse cx="{_n(x)}" cy="{_n(y)}" rx="{_n(rx)}" ry="{_n(ry or rx)}"'
        f' fill="url(#{"sky" if sky else "lamp"})"/>'
    )


# --- 物 -----------------------------------------------------------------------


def floor(x1: float = 230, x2: float = 1690) -> str:
    return line(x1, FLOOR, x2, FLOOR, 10)


def desk(x1: float, x2: float, y: float = 604, *, c: str = INK) -> str:
    """横から見た机。天板の上の面が y。"""
    legs = "".join(rect(x, y + 20, 20, FLOOR - y - 20, c) for x in (x1 + 40, x2 - 60))
    return rect(x1, y, x2 - x1, 22, c, 4) + legs


def chair(x: float, d: int = 1, *, c: str = PAPER) -> str:
    """横から見た椅子。x は座る人の腰。d=1 は右を向いて座る。"""
    return put(rect(-110, 742, 150, 20, c, 6) + rect(-44, 760, 20, 106, c), x, flip=d < 0)


def stack(x: float, y: float, n: int, *, w: float = 150, c: str = PAPER) -> str:
    """積んだ書類 n 冊。(x, y) は左の下の角。"""
    return "".join(rect(x + (i * 7) % 11 - 5, y - (i + 1) * 22, w, 17, c, 2) for i in range(n))


def sheet(x: float, y: float, *, turn: float = 0, scale: float = 1, c: str = PAPER) -> str:
    """1 枚の紙。(x, y) は真ん中。"""
    lines = "".join(line(-34, v, w, v, 8, DARK) for v, w in ((-40, 34), (-8, 34), (24, 10)))
    return put(rect(-62, -80, 124, 160, c, 6) + lines, x, y, scale=scale, turn=turn)


def window(x: float, y: float, w: float, h: float, *, night: bool = True, moon: bool = True) -> str:
    glass = rect(x, y, w, h, GLASS if night else "#6f7f86", 6)
    if night and moon:
        glass += put(_MOON, x + w * 0.75, y + h * 0.15, scale=0.4)
    bars = line(x + w / 2, y, x + w / 2, y + h, 10, DARK) + line(
        x, y + h / 2, x + w, y + h / 2, 10, DARK
    )
    frame = (
        f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" rx="6" fill="none"'
        f' stroke="{PAPER}" stroke-width="12"/>'
    )
    return glass + bars + frame


def clock_hand(x: float, y: float, turn: float, length: float) -> Point:
    """時計の針の先。turn は 12 時からの角度（度）。"""
    a = math.radians(turn)
    return x + length * math.sin(a), y - length * math.cos(a)


def clock(x: float, y: float, hour: float, minute: float = 0, *, r: float = 92) -> str:
    """丸い時計。hour・minute は針の指す時刻。"""
    long = clock_hand(x, y, minute * 6, r * 0.7)
    short = clock_hand(x, y, (hour % 12 + minute / 60) * 30, r * 0.52)
    return ring(x, y, r, 11) + line(x, y, *long, 10) + line(x, y, *short, 14)


_MOON = fade(shape("M0 0 a80 80 0 1 0 70 128 a66 66 0 0 1 -70 -128z", INK), 0.85)


def moon(x: float, y: float, *, scale: float = 1) -> str:
    """三日月（どの絵でも同じ形）。(x, y) は上の先。"""
    return put(_MOON, x, y, scale=scale)


def pendant(x: float, y: float, *, top: float = 0) -> str:
    """天井から下がる灯。y は笠の下の端。"""
    shade = shape(f"M{_n(x - 70)} {_n(y)} q10 -60 70 -60 q60 0 70 60z", LAMP)
    return line(x, top, x, y - 40, 6, PAPER) + shade


def bubble(
    x: float, y: float, w: float, h: float, *, c: str = INK, tail: int = 1, dots: bool = True
) -> str:
    """吹き出し。tail=1 は左の下、-1 は右の下に口が向く。dots は「…」。"""
    root = x + w * (0.25 if tail > 0 else 0.75)
    b = rect(x, y, w, h, c, h / 2) + shape(
        f"M{_n(root)} {_n(y + h - 8)} l{-34 * tail} 46 l{70 * tail} -40z", c
    )
    if dots:
        b += "".join(dot(x + w * f, y + h / 2, 9, DARK) for f in (0.3, 0.5, 0.7))
    return b


def city(buildings: Sequence[Point], *, w: float = 160, c: str = FAR) -> str:
    """遠くの建物。(左の端, 高さ) の並び。"""
    return "".join(rect(x, 860 - h, w, h, c) for x, h in buildings)


def laptop(x: float, y: float, d: int = 1, *, c: str = SKY) -> str:
    """開いたノートパソコンを横から見た形。x は打つ人の側の端、y は机の面。d=1 は右に画面。"""
    return limb([(x, y - 2), (x + 160 * d, y - 2), (x + 210 * d, y - 124)], 16, c)


def cup(x: float, y: float, *, steam: bool = True) -> str:
    """湯気の立つカップ。(x, y) は底の真ん中。"""
    b = rect(x - 28, y - 48, 56, 48, INK, 8) + stroke(
        f"M{_n(x + 28)} {_n(y - 38)} q24 0 24 14 q0 14 -24 14", 9
    )
    if steam:
        for v in (-12, 14):
            b += stroke(f"M{_n(x + v)} {_n(y - 68)} q-12 -20 0 -40", 6, PAPER)
    return b


# --- 人 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Wear:
    """髪と服。性別や職業を区別したほうが分かりやすい絵だけに付ける。"""

    style: str = "short"  # short・long・bun・tail（tail は横向きだけ）・""（髪なし）
    hair: str = "#7a5a4a"
    skin: str = "#e3cdb4"
    shirt: str = INK
    sleeve: str = "#ddd5c4"
    pants: str = "#5d6875"
    shoe: str = "#3d444c"


GUEST = Wear(  # 脇の人（色を落とす）
    hair="#5f5653",
    skin="#c2b09c",
    shirt=OTHER,
    sleeve="#7d7970",
    pants="#50565d",
    shoe="#353b41",
)


@dataclass(frozen=True)
class Pose:
    """人の姿勢（画面の中の点）。腕は（肩, ひじ, 手）、足は（腰, ひざ, 足首）。奥・手前の順。"""

    head: Point
    neck: Point
    hip: Point
    arms: tuple[tuple[Point, ...], ...]
    legs: tuple[tuple[Point, ...], ...]
    tilt: float = 0.0  # 髪のある頭の傾き（度）

    def shift(self, dx: float = 0, dy: float = 0) -> Pose:
        def go(v: Any) -> Any:
            if isinstance(v[0], tuple):
                return tuple(go(x) for x in v)
            return (v[0] + dx, v[1] + dy)

        return replace(
            self, **{k: go(getattr(self, k)) for k in ("head", "neck", "hip", "arms", "legs")}
        )


def flip(pose: Pose, x: float) -> Pose:
    """縦の線 x で左右を返す。"""

    def go(v: Any) -> Any:
        return tuple(go(i) for i in v) if isinstance(v[0], tuple) else (2 * x - v[0], v[1])

    parts = {k: go(getattr(pose, k)) for k in ("head", "neck", "hip", "arms", "legs")}
    return replace(pose, **parts, tilt=-pose.tilt)


def ik(a: Point, b: Point, l1: float, l2: float, toward: Point) -> tuple[Point, Point]:
    """a から b へ、長さ l1・l2 の 2 本でつなぐ。戻り値は（ひじ・ひざの点, 届いた先）。

    曲がる向きは 2 つあるので、toward（向き）に近いほうへ曲げる。届かなければ、まっすぐ伸ばす。
    """
    dx, dy = b[0] - a[0], b[1] - a[1]
    far = min(max(math.hypot(dx, dy), abs(l1 - l2) + 0.1), l1 + l2 - 0.1)
    turn = math.acos((l1 * l1 + far * far - l2 * l2) / (2 * l1 * far))
    base = math.atan2(dy, dx)
    bends = [
        (a[0] + l1 * math.cos(base + s * turn), a[1] + l1 * math.sin(base + s * turn))
        for s in (1, -1)
    ]
    e = max(bends, key=lambda q: (q[0] - a[0]) * toward[0] + (q[1] - a[1]) * toward[1])
    r = math.atan2(b[1] - e[1], b[0] - e[0])
    return e, (e[0] + l2 * math.cos(r), e[1] + l2 * math.sin(r))


ARM = 80  # 腕の長さ（肩からひじ・ひじから手）


def standing(x: float, left: Point | None = None, right: Point | None = None) -> Pose:
    """前を向いて立つ人。left・right は、画面の左・右の手を置く所（省くと下ろす）。

    手を動かすときは、姿勢どうしのあいだでなく、手の置き場所を動かす（腕が縮まない）：
    lambda t: standing(960, right=keys(t, (0.2, (1040, 700)), (1.2, (1010, 400))))
    """

    def arm(s: int, hand: Point | None) -> tuple[Point, ...]:
        shoulder = (x + 62 * s, 542)
        return ((x, 546), shoulder, *ik(shoulder, hand or (x + 80 * s, 700), ARM, ARM, (s, 0.4)))

    legs = tuple(((x + 26 * s, 700), (x + 26 * s, 772), (x + 26 * s, 843)) for s in (-1, 1))
    return Pose((x, 420), (x, 546), (x, 676), (arm(-1, left), arm(1, right)), legs)


def sitting(
    x: float,
    d: int = 1,
    *,
    hand: Point | None = None,
    far_hand: Point | None = None,
    droop: float = 0,
) -> Pose:
    """横を向いて椅子に座る人。x は腰、d=1 は右を向く。hand は手前の手を置く所（奥の手もそばに
    付く。別に置くときは far_hand）、droop（0〜1）はうなだれる深さ。"""
    k = droop
    neck = (70 + 6 * k, 588 + 14 * k)
    head = (100 + 34 * k, 474 + 34 * k)
    shoulder = (neck[0] + 8, neck[1] + 4)
    to = (190, 592) if hand is None else ((hand[0] - x) * d, hand[1])
    near = (shoulder, *ik(shoulder, to, ARM, ARM, (-0.2, 1)))
    far = tuple((px - 14, py) for px, py in near)
    if far_hand is not None:
        to = ((far_hand[0] - x) * d, far_hand[1])
        far = (far[0], *ik(far[0], to, ARM, ARM, (-0.2, 1)))
    legs = tuple(((0, 700), (140 + v, 700), (142 + v, 843)) for v in (-22, 0))
    pose = Pose(head, neck, (0, 690), (far, near), legs, 22 * k)
    return (pose if d > 0 else flip(pose, 0)).shift(x)


STRIDE = 247  # 歩く 1 周（2 歩）で進む長さ
_STOP = 0.35  # 止まる所の、1 周のうちの姿（ここで止まると、足をそろえるときにすべらない）


def walking(x: float, phase: float, d: int = 1, *, swing: float = 1) -> Pose:
    """横を向いて歩く人の、1 周のうちの phase（0〜1）の姿。x は腰。phase を (進んだ長さ)/STRIDE に
    すると、足が床をすべらない。swing は腕の振り（物を持つときは小さく）。"""

    def foot(p: float) -> Point:
        p %= 1
        half = 0.3 * STRIDE
        if p < 0.6:  # 床に着いている
            return (half - p / 0.6 * 2 * half, 836)
        k = (p - 0.6) / 0.4
        return (-half + 2 * half * ease(k), 836 - 36 * math.sin(math.pi * k))

    # 腰は、片足で立つとき高く、両足が着くとき低い（着いている足のひざが、ほぼ伸びる）
    bob = 15 * math.sin(2 * math.pi * (phase - 0.05)) ** 2 - 2
    hip = (0.0, 684 - bob)
    neck, head = (10, 550 - bob), (20, 432 - bob)
    legs = []
    for p in (phase + 0.5, phase):
        knee, ankle = ik(hip, foot(p), 85, 85, (1, 0))
        legs.append((hip, knee, ankle))
    arms = []
    for s in (-1, 1):
        a = s * swing * 0.55 * math.cos(2 * math.pi * phase)
        shoulder = (neck[0], neck[1] + 14)
        elbow = (shoulder[0] - ARM * math.sin(a), shoulder[1] + ARM * math.cos(a))
        b = a - 0.35
        hand = (elbow[0] - ARM * math.sin(b), elbow[1] + ARM * math.cos(b))
        arms.append((shoulder, elbow, hand))
    pose = Pose(head, neck, hip, tuple(arms), tuple(legs))
    return (pose if d > 0 else flip(pose, 0)).shift(x)


def stride(x1: float, x2: float, seconds: float) -> Callable[[float], Pose]:
    """x1 から x2 まで歩いて止まる。止まったら足をそろえる（どの長さでも、足は床をすべらない）。"""
    d = 1 if x2 >= x1 else -1
    way = abs(x2 - x1)

    def at(t: float) -> Pose:
        k = min(max(t / seconds, 0), 1)
        gone = way * (1 - (1 - k) ** 1.6)
        x = x1 + d * gone
        pose = walking(x, _STOP + (gone - way) / STRIDE, d, swing=1 - 0.7 * k)
        rest = walking(x, 0.8, d, swing=0)
        hip = rest.hip
        legs = tuple((hip, (x + v * d, 762), (x + v * d, 836)) for v in (18, -18))
        still = replace(rest, legs=legs)
        return mix(pose, still, ease((t - seconds * 0.82) / (seconds * 0.3)))

    return at


def _hair_side(d: int, c: str, style: str) -> str:
    b = shape(
        f"M{44 * d} -24 Q{30 * d} -34 {8 * d} -28 Q{-8 * d} -22 {-10 * d} 4 L{-22 * d} 22"
        f" Q{-60 * d} 30 {-62 * d} -8 Q{-60 * d} -66 0 -68 Q{56 * d} -66 {58 * d} -18"
        f" Q{54 * d} -22 {44 * d} -24Z",
        c,
    )
    if style == "long":
        b += shape(
            f"M{-20 * d} -20 Q{-72 * d} -10 {-64 * d} 60 Q{-50 * d} 92 {-22 * d} 80"
            f" Q{-30 * d} 30 {-10 * d} 6Z",
            c,
        )
    elif style == "bun":
        b += dot(-62 * d, -34, 24, c)
    elif style == "tail":
        b += shape(
            f"M{-52 * d} -30 Q{-96 * d} -20 {-84 * d} 50 Q{-66 * d} 30 {-52 * d} 4Z",
            c,
        )
    return b


def _hair_front(c: str, style: str) -> tuple[str, str]:
    """前を向いた頭の髪（頭のうしろに描く分, 前に描く分）。"""
    fringe = shape(
        "M-60 6 Q-66 -68 0 -68 Q66 -68 60 6 L48 -4 Q44 -28 14 -30 Q-20 -28 -46 -16 L-48 -2Z", c
    )
    back = ""
    if style == "long":
        back = shape("M-60 -6 Q-74 50 -58 78 L58 78 Q74 50 60 -6Z", c)
    elif style == "bun":
        back = dot(0, -72, 26, c)
    return back, fringe


# --- 動き ---------------------------------------------------------------------


def ease(k: float) -> float:
    """ゆっくり始まり、ゆっくり止まる（0〜1）。"""
    k = min(max(k, 0.0), 1.0)
    return k * k * (3 - 2 * k)


def mix[T](a: T, b: T, k: float) -> T:
    """a と b のあいだ（k は 0〜1）。数・点・点の並び・姿勢のどれでも。"""
    if isinstance(a, Pose):
        return replace(
            a, **{f.name: mix(getattr(a, f.name), getattr(b, f.name), k) for f in fields(a)}
        )
    if isinstance(a, tuple):
        if len(a) != len(b):  # type: ignore[arg-type]
            raise ValueError("点の数が違う姿勢のあいだは動かせません")
        return tuple(mix(x, y, k) for x, y in zip(a, b, strict=True))  # type: ignore[arg-type, return-value]
    return a + (b - a) * k  # type: ignore[operator, return-value]


def keys[T](t: float, *marks: tuple[float, T]) -> T:
    """（秒, 値）の並びのあいだを、なめらかに動く。同じ値を続けると、そのあいだは止まる。"""
    if t <= marks[0][0]:
        return marks[0][1]
    for (t1, a), (t2, b) in zip(marks, marks[1:], strict=False):
        if t <= t2:
            return mix(a, b, ease((t - t1) / (t2 - t1)))
    return marks[-1][1]


def _anim(tag: str, vals: list[str], act: Act) -> str:
    if len(set(vals)) == 1:
        return ""
    end = ' repeatCount="indefinite"' if act.loop else ' fill="freeze"'
    return (
        f'<{tag} values="{";".join(vals)}" dur="{_n(act.seconds)}s" begin="{_n(act.begin)}s"{end}/>'
    )


@dataclass(frozen=True)
class Act:
    """seconds 秒の動き。f(t) は、begin からの秒 t の姿・場所を返す関数。

    loop=False は 1 回だけ動いて最後の姿で止まり、loop=True はくり返す（f(0) と f(seconds) を
    同じにする）。begin は、ほかの動きが終わってから始めるときの秒。
    """

    seconds: float
    loop: bool = False
    begin: float = 0

    def _samples[T](self, f: Callable[[float], T]) -> list[T]:
        n = max(1, round(self.seconds * FPS))
        return [f(self.seconds * i / n) for i in range(n + 1)] if self.seconds else [f(0)]

    def line(self, f: Callable[[float], Iterable[Point]], w: float, c: str = INK) -> str:
        """形の変わる太い線。f(t) は点の並び（数はいつも同じ）。"""
        return self._line([_d(p) for p in self._samples(f)], w, c)

    def _line(self, ds: list[str], w: float, c: str) -> str:
        return (
            f'<path d="{ds[0]}" fill="none" stroke="{c}" stroke-width="{_n(w)}"'
            ' stroke-linecap="round" stroke-linejoin="round">'
            f"{_anim('animate attributeName="d"', ds, self)}</path>"
        )

    def shape(self, f: Callable[[float], Iterable[Point]], c: str) -> str:
        """形の変わる、塗った形（影・帯など）。f(t) は輪郭の点の並び（数はいつも同じ）。"""
        ds = [_d(p) + "Z" for p in self._samples(f)]
        move = _anim('animate attributeName="d"', ds, self)
        return f'<path d="{ds[0]}" fill="{c}">{move}</path>'

    def _transform(self, kind: str, vals: list[str], body: str) -> str:
        tag = f'animateTransform attributeName="transform" type="{kind}"'
        return f'<g transform="{kind}({vals[0]})">{_anim(tag, vals, self)}{body}</g>'

    def move(self, body: str, f: Callable[[float], Point]) -> str:
        """body を動かす。f(t) は、ずらす (x, y)。"""
        return self._transform("translate", [f"{_n(x)} {_n(y)}" for x, y in self._samples(f)], body)

    def turn(self, body: str, f: Callable[[float], float], x: float, y: float) -> str:
        """body を (x, y) のまわりに回す。f(t) は度。"""
        return self._transform(
            "rotate", [f"{_n(a)} {_n(x)} {_n(y)}" for a in self._samples(f)], body
        )

    def stretch(self, body: str, f: Callable[[float], Point], x: float, y: float) -> str:
        """body を、(x, y) を動かさずに伸び縮みさせる。f(t) は横・縦の倍率。"""
        vals = [f"{a:.3f} {b:.3f}" for a, b in self._samples(f)]
        return put(self._transform("scale", vals, put(body, -x, -y)), x, y)

    def show(self, body: str, f: Callable[[float], float]) -> str:
        """body の濃さを変える。f(t) は 0（見えない）〜1。"""
        vals = [f"{v:.2f}" for v in self._samples(f)]
        move = _anim('animate attributeName="opacity"', vals, self)
        return f'<g opacity="{vals[0]}">{move}{body}</g>'

    def person(
        self,
        f: Callable[[float], Pose] | Pose,
        c: str = INK,
        *,
        wear: Wear | None = None,
        side: int = 1,
        parts: Sequence[str] = ("far", "body", "near"),
    ) -> str:
        """人。f は姿勢か、f(t) が姿勢を返す関数。side は 1（右向き）・-1（左向き）・0（前向き）。

        parts は奥から順に、far（奥の腕と足）・body（胴・頭・手前の足）・near（手前の腕）。机や
        持っている物を、体と手前の腕のあいだに描くときは、分けて呼ぶ。
        """
        poses = self._samples(f) if callable(f) else [f]
        front = side == 0
        far_c = c if front else shade(c)

        def draw(get: Callable[[Pose], Iterable[Point]], w: float, color: str) -> str:
            return self._line([_d(get(p)) for p in poses], w, color)

        def at(get: Callable[[Pose], Point], body: str, turn: bool = False) -> str:
            if turn and any(p.tilt for p in poses):
                vals = [_n(p.tilt) for p in poses]
                body = self._transform("rotate", vals, body)
            vals = [f"{_n(x)} {_n(y)}" for x, y in map(get, poses)]
            return self._transform("translate", vals, body)

        def arm(i: int, color: str) -> str:
            b = draw(lambda p: p.arms[i], 34, color)
            return b + (at(lambda p: p.arms[i][-1], dot(0, 0, 18, wear.skin)) if wear else "")

        def leg(i: int, color: str) -> str:
            b = draw(lambda p: p.legs[i], 46, color)
            if wear:
                toe = (
                    line(-5, 13, 5, 13, 26, wear.shoe)
                    if front
                    else line(0, 13, 24 * side, 13, 26, wear.shoe)
                )
                b += at(lambda p: p.legs[i][-1], toe)
            return b

        cloth = (wear.shirt, wear.sleeve, wear.pants) if wear else (c, c, c)
        far = (shade(wear.sleeve), shade(wear.pants)) if wear else (far_c, far_c)
        out = ""
        if "far" in parts and not front:
            out += arm(0, far[0]) + leg(0, far[1])
        if "body" in parts:
            out += "".join(leg(i, cloth[2]) for i in ((0, 1) if front else (1,)))
            out += draw(lambda p: (p.neck, p.hip), 112 if front else 100, cloth[0])
            if wear:
                out += draw(
                    lambda p: (mix(p.neck, p.head, 0.35), mix(p.neck, p.head, 0.7)), 32, wear.skin
                )
            out += self._head(at, c, wear, side)
        if "near" in parts:
            out += "".join(arm(i, cloth[1]) for i in ((0, 1) if front else (1,)))
        return out

    def _head(self, at: Callable[..., str], c: str, wear: Wear | None, side: int) -> str:
        if wear is None:
            return at(lambda p: p.head, dot(0, 0, 58, c))
        head = dot(0, 0, 58, wear.skin)
        if wear.style and side == 0:
            back, fringe = _hair_front(wear.hair, wear.style)
            head = back + head + fringe
        elif wear.style:
            head += _hair_side(side, wear.hair, wear.style)
        return at(lambda p: p.head, head, True)


def person(pose: Pose, c: str = INK, **kw: Any) -> str:
    """動かない人。引数は Act.person と同じ。"""
    return Act(0).person(pose, c, **kw)


def shade(c: str, k: float = 0.82) -> str:
    """色を少し暗くする（奥の腕と足を、手前と見分けられるように）。"""
    return "#" + "".join(f"{round(int(c[i : i + 2], 16) * k):02x}" for i in (1, 3, 5))


# --- 1 枚の絵 ------------------------------------------------------------------

_DEFS = (
    '<defs><radialGradient id="ground" cx=".5" cy=".45" r=".75">'
    f'<stop offset="0" stop-color="#262b30"/><stop offset=".95" stop-color="{DARK}"/>'
    "</radialGradient>"
    + "".join(
        f'<radialGradient id="{k}"><stop offset="0" stop-color="{c}" stop-opacity="{o}"/>'
        f'<stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient>'
        for k, c, o in (("lamp", LAMP, 0.34), ("sky", SKY, 0.3))
    )
    + "</defs>"
)


def picture(body: str, *, play: float = 0, loop: float = 0) -> str:
    """1 枚の絵の SVG。play は 1 回だけ動く秒、loop は、そのあとくり返す 1 周の秒。"""
    motion = "".join(f' data-{k}="{_n(v)}"' for k, v in (("play", play), ("loop", loop)) if v)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920"'
        f' height="1080"{motion}>{_DEFS}<rect width="1920" height="1080" fill="url(#ground)"/>'
        f"{body}</svg>"
    )


def save(here: str | Path, drawings: Mapping[str, Any]) -> list[str]:
    """p01・p02 … という名前の関数の絵を、here と同じフォルダの 01.svg・02.svg … に書く。

    動画に使えない書き方があれば、書いたうえで並べる（戻り値も同じ）。
    """
    from koten.visuals.pictures import picture_issues

    folder = Path(here).resolve().parent
    problems = []
    for name, f in sorted(drawings.items()):
        if not (re.fullmatch(r"p\d{2,}", name) and callable(f)):
            continue
        svg = f()
        (folder / f"{name[1:]}.svg").write_text(svg, "utf-8")
        found = picture_issues(svg)
        problems += [f"{name[1:]}：{x}" for x in found]
        print(
            f"{name[1:]}.svg（{len(svg) / 1000:.0f} KB）{'　' + '／'.join(found) if found else ''}"
        )
    return problems
