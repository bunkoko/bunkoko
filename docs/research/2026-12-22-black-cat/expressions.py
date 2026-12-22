"""聞き手の猫の姿（話さない・首をかしげる・はっとする・しみじみする）。体の大きさと置き場所は同じ。

uv run --no-project --with shapely --with scipy python expressions.py（1 つずつ SVG に書き出す）
"""

import math
import pathlib

from catlib import Cat, blob, head, join, limb
from shapely import affinity as A
from shapely.ops import unary_union

# 輪郭の点。首をかしげる姿だけ、首を左へ寄せる
TILTED = [(-24, -222), (12, -222), (20, -194), (30, -162), (36, -130), (42, -98), (52, -62)]
TILTED += [(56, -30), (47, -5), (26, 3), (-26, 3), (-47, -5), (-56, -30), (-52, -62)]
TILTED += [(-43, -98), (-38, -130), (-34, -162), (-28, -194)]
UPRIGHT = [(-18, -222), (18, -222), (24, -194), (32, -162), (37, -130), (43, -98), (52, -62)]
UPRIGHT += [(56, -30), (47, -5), (26, 3), (-26, 3), (-47, -5), (-56, -30), (-52, -62)]
UPRIGHT += [(-43, -98), (-37, -130), (-32, -162), (-24, -194)]


def cat(rot=0, hx=0, hy=-216, ear=1.0, perk=0, eyes=False, lines=False):
    b = A.scale(blob(TILTED if rot < -5 else UPRIGHT), 1, 0.9, origin=(0, 0))
    tail = [(46, -20, 9), (40, -9, 10), (10, -7, 10), (-26, -7, 9.4), (-56, -9, 8.6), (-78, -13, 7)]
    h, w = head(hx, hy, 1.0, rot, ear=ear, perk=perk)
    edge = [(48, -36, 0.4), (38, -22, 1.7), (10, -19.5, 2), (-26, -18.5, 2), (-46, -19, 1.8)]
    line = [limb([(1, -62, 0.4), (1, -40, 1.5), (0, -20, 2.1)]), limb([*edge, (-60, -22, 0.6)])]
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))

    def on_head(x, y):
        return hx + x * c - y * s, hy + x * s + y * c

    if eyes:  # 閉じた目
        for m in (-22, 22):
            eye = [(*on_head(m - 10, 3), 0.8), (*on_head(m, 9), 2.3), (*on_head(m + 10, 3), 0.8)]
            line.append(limb(eye))
    marks = None
    if lines:  # はっとしたときの柿色の線
        ends = [((-66, -292), (-80, -306)), ((-46, -309), (-51, -328)), ((-76, -268), (-95, -273))]
        marks = unary_union([limb([(*p, 3.4), (*q, 3.4)]) for p, q in ends])
    return Cat(join(unary_union([b, limb(tail)]), h, 3.4), w, unary_union(line), marks)


EXPRESSIONS = {
    "neutral": cat(),
    "tilt": cat(-14, -9, -208, 1.05),
    "wow": cat(0, 0, -217, 1.12, 2, lines=True),
    "feel": cat(9, 5, -205, 0.96, eyes=True),
}
VIEW = "-104 -336 190 346"  # どの姿も同じ枠（重ねたときに体が動かない）

if __name__ == "__main__":
    for name, c in EXPRESSIONS.items():
        pathlib.Path(f"listener-{name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VIEW}">'
            f"{c.svg(rim='#f6f1e4', rimw=5)}</svg>\n",
            encoding="utf-8",
        )
