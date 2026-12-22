"""サムネイルの絵の部品（templates/thumb/*.svg）を書き出す。色は templates/thumb.html が決める。

場面は 幅 560・高さ 640 の箱。desk は夜まで机に向かう人と書類の柱、plain は何も無い台。
猫は、desk のいちばん高い書類の柱の上（y 101）に座る場所と大きさで書き出す。

uv run --no-project --with shapely --with scipy python thumb_parts.py
"""

import math
import pathlib
import re

import poses

OUT = pathlib.Path(__file__).resolve().parents[3] / "templates" / "thumb"
CATS = {"sleep": (345, 101, 0.86), "side": (338, 101, 0.6), "loaf": (338, 101, 0.72)}
RIM = 6  # 黒地の猫のふちの太さ


def rect(x, y, w, h, cls, rx=0):
    r = f' rx="{rx}"' if rx else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}"{r} class="{cls}"/>'


def line(x1, y1, x2, y2, w):
    ends = f'x1="{x1}" y1="{y1}" x2="{x2:.1f}" y2="{y2:.1f}"'
    return f'<line {ends} class="line" stroke-width="{w}"/>'


def desk():
    cx, cy = 112, 118  # 時計（針だけ。11 時）
    p = [f'<circle cx="{cx}" cy="{cy}" r="58" class="line" stroke-width="7"/>']
    for deg, length, w in ((-30, 30, 9), (0, 44, 6)):
        a = math.radians(deg - 90)
        p.append(line(cx, cy, cx + length * math.cos(a), cy + length * math.sin(a), w))
    for x, w, h in ((292, 96, 300), (398, 96, 214), (226, 58, 108)):  # 書類の柱
        p.append(rect(x, 400 - h, w, h, "paper"))
        p += [
            rect(x, 400 - k * 54, w, 5, "ground")
            for k in range(1, h // 54 + 1)
            if k * 54 < h - 10
        ]
    p += [rect(36, 400, 490, 18, "ink"), rect(470, 418, 14, 182, "ink")]  # 机
    p.append(line(0, 600, 560, 600, 7))
    p += [rect(36, 486, 96, 13, "ink", 4), rect(78, 499, 13, 101, "ink")]  # 腰かけ
    p += [  # 人：胴・もも・すね・腕・頭
        line(92, 470, 160, 392, 62),
        line(98, 474, 168, 474, 38),
        line(170, 476, 170, 592, 32),
        line(160, 388, 262, 388, 24),
        '<circle cx="214" cy="346" r="36" class="ink"/>',
    ]
    return p


def plain():
    return [
        rect(36, 400, 490, 18, "ink"),
        rect(78, 418, 14, 182, "ink"),
        rect(470, 418, 14, 182, "ink"),
        line(0, 600, 560, 600, 7),
    ]


def cat(pose):
    x, y, k = CATS[pose]
    s = poses.ALL[pose]().svg(x, y, k, rim="rim", rimw=RIM / k)
    head, paths = s.split(">", 1)  # 線の点だけ、小数 1 けたにする
    s = head + ">" + re.sub(r"-?\d+\.\d+", lambda m: f"{float(m[0]):.1f}", paths)
    s = s.replace('fill="rim"', 'class="rim"').replace('fill="#161616"', 'class="cat"')
    return s.replace('fill="#f08a24"', 'class="kaki"')


OUT.mkdir(exist_ok=True)
for name, parts in {"desk": desk(), "plain": plain()}.items():
    (OUT / f"{name}.svg").write_text("\n".join(parts) + "\n", encoding="utf-8")
for name in CATS:
    (OUT / f"cat_{name}.svg").write_text(cat(name) + "\n", encoding="utf-8")
