"""サムネイルの絵の部品（templates/thumb/*.svg）を書き出す。色は templates/thumb.html が決める。

場面は 幅 560・高さ 640 の箱（床は y 600）。黒い人が悩んでいる本人、灰色の人はまわりの人。
- desk：夜まで机に向かう人と書類の柱（仕事の量・時間・忙しさ）
- apart：話している 2 人と、離れた机に 1 人でいる人（職場の人間関係）
- road：先が消えていく道の手前で立ち止まる人（将来への不安）
- spill：散らばる書類の中でしゃがむ人（失敗・責任）
- doors：2 つの扉の前に立つ人（転職の迷い）
- plain：何も無い台（場面の絵がまだ無いテーマ）
猫は、desk のいちばん高い書類の柱の上（y 101）に座る場所と大きさで書き出す。ほかの場面での
場所と大きさは templates/thumb.html の .pose が決める。

uv run --no-project --with shapely --with scipy python thumb_parts.py
"""

import math
import pathlib
import re

import poses

OUT = pathlib.Path(__file__).resolve().parents[3] / "templates" / "thumb"
CATS = {
    "sleep": (345, 101, 0.86),
    "side": (338, 101, 0.6),
    "loaf": (338, 101, 0.72),
    "sit": (330, 101, 0.6),
}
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


def pale(x1, y1, x2, y2, w):
    return line(x1, y1, x2, y2, w).replace('class="line"', 'class="pale"')


def standing(x, top, pen=line, cls="ink", arms=True):
    """立っている人。top は頭のてっぺん、足は床（y 600）。"""
    s = (600 - top) / 330  # 330 の背の人を 1 とした大きさ
    y = lambda v: round(top + v * s, 1)  # noqa: E731
    p = [
        pen(x, y(122), x, y(190), round(66 * s, 1)),
        pen(x - 15 * s, y(195), x - 15 * s, 600 - 14 * s, round(28 * s, 1)),
        pen(x + 15 * s, y(195), x + 15 * s, 600 - 14 * s, round(28 * s, 1)),
        f'<circle cx="{x}" cy="{y(36)}" r="{36 * s:.1f}" class="{cls}"/>',
    ]
    if arms:
        p += [
            pen(x - 42 * s, y(110), x - 50 * s, y(205), round(20 * s, 1)),
            pen(x + 42 * s, y(110), x + 50 * s, y(205), round(20 * s, 1)),
        ]
    return p


def sheet(x, y, deg, w=62, h=82):
    """宙を舞う書類 1 枚。"""
    lines = "".join(rect(-w / 2 + 11, -h / 2 + 18 + k * 17, w - 22, 5, "ground") for k in range(3))
    return (
        f'<g transform="translate({x},{y}) rotate({deg})">'
        f'{rect(-w / 2, -h / 2, w, h, "paper", 3)}{lines}</g>'
    )


def apart():
    p = [pale(404, 398, 440, 372, 18), pale(520, 398, 484, 372, 18)]  # 話す 2 人の手ぶり
    p += standing(396, 286, pale, "paper", arms=False)
    p += standing(528, 286, pale, "paper", arms=False)
    p += [  # 2 人の上の吹き出し
        rect(392, 150, 140, 84, "paper", 26),
        '<path d="M446 228L462 262L480 228Z" class="paper"/>',
        *[f'<circle cx="{x}" cy="192" r="8" class="ground"/>' for x in (430, 462, 494)],
    ]
    p += [rect(96, 436, 244, 16, "ink"), rect(318, 452, 13, 148, "ink")]  # 離れた机
    p += [rect(6, 502, 84, 12, "ink", 4), rect(41, 514, 12, 86, "ink")]
    p += [  # 1 人でいる人：うつむいて座る
        line(52, 482, 62, 392, 56),
        line(54, 488, 122, 488, 34),
        line(124, 490, 124, 586, 28),
        line(70, 392, 128, 424, 22),
        '<circle cx="88" cy="326" r="33" class="ink"/>',
        line(0, 600, 560, 600, 7),
    ]
    return p


def road():
    def across(half0, y):  # 奥の消える点（280, 120）へ細くなる幅の半分
        return half0 * (y - 120) / 480

    def band(half0, y0, y1, cls):
        a, b = across(half0, y0), across(half0, y1)
        pts = f"{280 - a:.1f},{y0} {280 + a:.1f},{y0} {280 + b:.1f},{y1} {280 - b:.1f},{y1}"
        return f'<polygon points="{pts}" class="{cls}"/>'

    p = [band(250, 600, 290, "paper")]
    p += [band(9, a, b, "ground") for a, b in ((590, 520), (490, 436), (412, 372), (352, 322))]
    # 霧：地の色の帯で道を隠し、はみ出した所に灰色の帯を流す
    fog = ((60, 226, 440, 46), (110, 276, 360, 26), (20, 316, 420, 16), (190, 350, 330, 9))
    p += [rect(x, y, w, h, "ground", h / 2) for x, y, w, h in fog]
    streaks = ((150, 206, 250), (250, 240, 240), (76, 262, 260), (318, 300, 190), (36, 306, 150))
    p += [pale(x, y, x + w, y, 9) for x, y, w in streaks]
    return [*p, line(0, 600, 560, 600, 7), *standing(178, 276)]


def spill():
    p = [sheet(*a) for a in ((70, 246, -24), (196, 128, 16), (330, 236, -12), (470, 150, 28))]
    p += [sheet(420, 340, -38), sheet(498, 408, 14)]
    p += [  # 床に落ちた書類
        f'<path d="M{x} 594l22 -15h74l-22 15Z" class="paper"/>' for x in (6, 296, 464)
    ]
    p += [  # しゃがんで頭をかかえる人
        line(130, 548, 158, 446, 62),
        line(132, 560, 232, 486, 36),
        line(234, 490, 234, 584, 30),
        line(166, 440, 238, 456, 24),
        line(238, 456, 226, 398, 22),
        '<circle cx="206" cy="396" r="36" class="ink"/>',
        line(0, 600, 560, 600, 7),
    ]
    return p


def doors():
    p = []
    for x, knob in ((26, 158), (354, 380)):
        p += [
            rect(x, 176, 180, 424, "ink", 4),
            rect(x + 12, 188, 156, 412, "paper"),
            f'<circle cx="{knob + (12 if knob < 200 else 0)}" cy="410" r="10" class="ink"/>',
        ]
    return [*p, line(0, 600, 560, 600, 7), *standing(280, 262)]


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
for make in (desk, apart, road, spill, doors, plain):
    name, parts = make.__name__, make()
    (OUT / f"{name}.svg").write_text("\n".join(parts) + "\n", encoding="utf-8")
for name in CATS:
    (OUT / f"cat_{name}.svg").write_text(cat(name) + "\n", encoding="utf-8")
