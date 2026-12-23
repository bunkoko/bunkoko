"""買う線と売る線を離す（AX-1）。決まりは docs/arxiv_calc.md 2.5。

作った世界だけ。くらべるのは「上位 1 割を毎日選び、5 日ずつ持つ」今の形と、売る線を離した形:
いつも 49 銘柄を持ち、「上位 x%」より下に落ちた株だけを外して、空いた数だけ、まだ持っていない株を、順位の高い順に入れる。
見込みの儲けは点数に比例すると置くので、値動きのくじは要らない（持っている銘柄の点数の平均が、そのまま儲けの大きさになる）。
"""

from __future__ import annotations

import numpy as np

from cfdbot import ax as A

NAMES, SLOTS, YEARS, YEAR = 490, 49, 16, 245                                  # 日本の株の 1 年は 245 日
CARRY, LAYERS = 0.87, 5
LINES = tuple(range(10, 81, 5))                                               # 売る線（上位何 % から落ちたら外すか）
POWERS = (0.037, 0.074, 0.148)                                                # 今の形での、コストの前の儲け（1 年）
COSTS = (0.0005, 0.0010, 0.0020)                                              # 往復
MID = (0.074, 0.0010)                                                         # 読み方で見る組（M2 くらいの力・往復 0.10%）
NEAR = 0.003                                                                  # いちばん良い線と「ほとんど同じ」とみなす差
WARM = 245                                                                    # 始めの、数えない日
LABEL = {0.037: "半分（年 3.7%）", 0.074: "M2 くらい（年 7.4%）", 0.148: "2 倍（年 14.8%）"}


def scores(days: int, names: int, rng: np.random.Generator) -> np.ndarray:
    """日 × 銘柄の点数。前の日の 0.87 倍を引き継ぎ、毎日、銘柄の間で平均 0・ばらつき 1 にそろえる。"""
    e = rng.standard_normal((days, names))
    e[1:] *= np.sqrt(1 - CARRY ** 2)                                          # 1 日めは、もう長く続いた後の形（ばらつき 1）
    for t in range(1, days):
        e[t] += CARRY * e[t - 1]
    e -= e.mean(axis=1, keepdims=True)
    return e / e.std(axis=1, keepdims=True)


def keep_counts(names: int, lines=LINES) -> list[int]:
    """売る線（%）を、上位何番までに直す。端数は切り捨て。"""
    return [names * x // 100 for x in lines]


def apart(s: np.ndarray, slots: int, keep) -> tuple[np.ndarray, np.ndarray]:
    """売る線を離した形。keep 番までに居る間は持ち続け、空いた所に、まだ持っていない上位から入れる。

    返すのは、日 × 線の「持っている銘柄の、その日の点数の平均」と「その日に入れ替えた割合」。"""
    limit = np.asarray(keep)[:, None]
    held = np.zeros((len(limit), s.shape[1]), dtype=bool)
    inside = np.arange(s.shape[1])[None, :] < limit
    gain, replaced = np.zeros((2, len(s), len(limit)))
    for t, order in enumerate(np.argsort(-s, axis=1, kind="stable")):
        before = held[:, order]                                               # 順位の順に並べ替えて考える
        stay = before & inside
        free = ~stay
        now = stay | (free & (np.cumsum(free, axis=1) <= slots - stay.sum(axis=1, keepdims=True)))
        gain[t] = now @ s[t, order] / slots
        replaced[t] = (now ^ before).sum(axis=1) / 2 / slots
        held[:, order] = now
    return gain, replaced


def every(s: np.ndarray, slots: int, keep: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """参考: slots 番までに入った株は全部買い、keep 番より下に落ちるまで持つ形（持つ数は決めず、毎日、等分に直す）。3 つ目は、持っている数。"""
    held, last = np.zeros((2, s.shape[1]))
    gain, replaced, count = np.zeros((3, len(s)))
    for t, order in enumerate(np.argsort(-s, axis=1, kind="stable")):
        now = np.zeros(s.shape[1])
        now[order[:keep]] = held[order[:keep]]
        now[order[:slots]] = 1
        w = now / now.sum()
        gain[t], replaced[t], count[t] = w @ s[t], np.abs(w - last).sum() / 2, now.sum()
        held, last = now, w
    return gain, replaced, count


def drawn(s: np.ndarray, slots: int, keep: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """参考: 持つ数は slots のままで、空いた所に、slots 番までの、まだ持っていない株を、くじで入れる形。"""
    held = np.zeros(s.shape[1], dtype=bool)
    gain, replaced = np.zeros((2, len(s)))
    for t, order in enumerate(np.argsort(-s, axis=1, kind="stable")):
        now = np.zeros_like(held)
        now[order[:keep]] = held[order[:keep]]
        top = order[:slots]
        now[rng.permutation(top[~now[top]])[:slots - now.sum()]] = True
        gain[t], replaced[t] = s[t, now].mean(), (now ^ held).sum() / 2 / slots
        held = now
    return gain, replaced


def present(s: np.ndarray, slots: int, layers: int = LAYERS) -> tuple[np.ndarray, np.ndarray]:
    """今の形。毎日の上位を選び、layers 日ずつ持つ（お金を layers 等分）。始めの数日は、まだ埋まっていない分を空けておく。"""
    order = np.argsort(-s, axis=1, kind="stable")[:, :slots]
    gain, replaced = np.zeros((2, len(s)))
    last = np.zeros(s.shape[1])
    for t in range(len(s)):
        w = np.bincount(order[max(t - layers + 1, 0):t + 1].ravel(), minlength=s.shape[1]) / (slots * layers)
        gain[t], replaced[t] = w @ s[t], np.abs(w - last).sum() / 2
        last = w
    return gain, replaced


def after(gain, replaced, power: float, cost: float):
    """コストの後の 1 年の儲け。gain は、今の形を 1 とした大きさ。"""
    return gain * power - replaced * cost * YEAR


def cases(gain, replaced, now_replaced: float, lines=LINES, powers=POWERS, costs=COSTS) -> list[dict]:
    """印の力 × コストごとの、いちばん良い売る線と、ほとんど同じ線の幅。"""
    out = []
    for p in powers:
        for c in costs:
            net, now = after(np.asarray(gain), np.asarray(replaced), p, c), after(1.0, now_replaced, p, c)
            best = int(net.argmax())
            near = [x for x, n in zip(lines, net) if net[best] - n < NEAR]
            out.append({"power": p, "cost": c, "line": int(lines[best]), "near": [int(near[0]), int(near[-1])],
                        "replaced": float(replaced[best]), "now": float(now), "better": float(net[best] - now)})
    return out


def compute(names: int = NAMES, slots: int = SLOTS, years: int = YEARS, warm: int = WARM) -> dict:
    s = scores(warm + years * YEAR, names, A.rng("買う線と売る線を離す"))
    now_gain, now_replaced = (float(x[warm:].mean()) for x in present(s, slots))
    gain, replaced = (x[warm:].mean(axis=0) for x in apart(s, slots, keep_counts(names)))
    gain = gain / now_gain
    found = cases(gain, replaced, now_replaced)
    mid = next(c for c in found if (c["power"], c["cost"]) == MID)
    keep = keep_counts(names, (mid["line"],))[0]
    ways = {"every": every(s, slots, keep), "drawn": drawn(s, slots, keep, A.rng("空いた所に、くじで入れる"))}
    other = {k: float(after(x[0][warm:].mean() / now_gain, x[1][warm:].mean(), *MID) - mid["now"]) for k, x in ways.items()}
    return {"names": names, "slots": slots, "years": years, "lines": list(LINES), "now_replaced": now_replaced,
            "gain": gain.tolist(), "replaced": replaced.tolist(), "cases": found,
            "other": {"line": mid["line"], "held": float(ways["every"][2][warm:].mean()), **other}}


def _span(near: list[int]) -> str:
    return f"{near[0]}% だけ" if near[0] == near[1] else f"{near[0]}〜{near[1]}%"


def _grows_with_cost_over_power(got: list[dict]) -> bool:
    """コスト ÷ 印の力 が大きいほど、いちばん良い線が下（数字は大）になっているか。"""
    line = [c["line"] for c in sorted(got, key=lambda c: (c["cost"] / c["power"], c["line"]))]
    return line == sorted(line) and line[0] < line[-1]


def lines(got: dict) -> list[str]:
    by = {(c["power"], c["cost"]): c for c in got["cases"]}
    signed = lambda x: f"{100 * x:+.1f}%"  # noqa: E731
    one = [[LABEL[p], A.pct(k, 2), f"**上位 {c['line']}%**" + ("（調べた端）" if c["line"] in (got["lines"][0], got["lines"][-1]) else ""),
            A.pct(c["replaced"], 1), signed(c["better"]), A.pct(c["now"] + c["better"], 1), _span(c["near"])] for (p, k), c in by.items()]
    two = [[LABEL[p], A.pct(p, 1), *(A.pct(by[p, k]["now"], 1) for k in COSTS)] for p in POWERS]
    mid, other = by[MID], got["other"]
    read = (f"**読み方**: M2 くらいの力・往復のコスト 0.10% なら、いちばん良い売る線は上位 {mid['line']}%（{_span(mid['near'])} なら、ほとんど同じ）。"
            f"1 日の入れ替えは {A.pct(got['now_replaced'], 1)} から {A.pct(mid['replaced'], 1)} に、コストの後は、今の形より年 {signed(mid['better'])}。")
    saved = (got["now_replaced"] - mid["replaced"]) * mid["cost"] * YEAR
    if 0 < saved < mid["better"]:
        read += f"このうち {100 * saved:.1f} ポイントは、コストが減った分。残りの {100 * (mid['better'] - saved):.1f} ポイントは、空いた所に、順位のいちばん高い株から入れる分。"
    if _grows_with_cost_over_power(got["cases"]):
        read += "印の力が弱いほど、コストが高いほど、売る線はゆるく（上位 25% より 40%、40% より 55% のように、数字を大きく）したほうがよい。"
    read += "これから登録する「順位で選ぶ検証」に使う線の候補。済んだ検証（M2・E1・T1 など）には当てはめない。"
    return [f"作った世界（{got['names']} 銘柄・{got['years']} 年）。いつも {got['slots']} 銘柄を持つ形で、「売る線」より下に落ちた株だけを外し、空いた数だけ、まだ持っていない株を、順位の高い順に入れる"
            f"（上位 {got['slots']} 番に入っても、空きが無ければ買わない）。これを、今の形（上位 {got['slots']} 銘柄を毎日選び、{LAYERS} 日ずつ持つ。1 日の入れ替え {A.pct(got['now_replaced'], 1)}）とくらべた。", "",
            "**表 1: いちばん良い売る線**", "",
            *A.table(["印の力（今の形の、コストの前）", "往復のコスト", "売る線", "1 日の入れ替え", "今の形との差（年・コストの後）", "この形の、コストの後（年）", "差が 0.3 ポイントより小さい線"], one), "",
            "**表 2: 今の形の、コストの後（年）**", "",
            *A.table(["印の力", "コストの前", *(f"往復 {A.pct(k, 2)}" for k in COSTS)], two), "", read, "",
            f"参考（決まりの外。2026-12-23 に、点検の後に足した）: 同じ売る線（上位 {other['line']}%）で、買い方だけを替えると、今の形との差は小さくなる。空いた所に、上位 {got['slots']} 番の中から、くじで入れる形なら、年 {signed(other['drawn'])}。"
            f"上位 {got['slots']} 番に入った株を全部買う形（持つ数は、平均 {other['held']:.0f} 銘柄に増える。毎日、等分に直す）なら、年 {signed(other['every'])}。だから、これから登録するときは、売る線だけでなく、買い方（持つ数を決めて、順位の高い順に入れる）も書く。", "",
            "作った世界での数字で、儲けの約束ではない。見込みの儲けが、点数に比例し、点数が毎日同じ速さで古くなると置いた。本物の印は、上位だけ効く・急に効かなくなる、などがあるので、差はこのとおりには出ない。"
            "本物のデータで、ほぼ同じ形をくらべたときは、年 +0.7%・t 値 0.49 で、偶然と見分けられなかった（docs/stocks_short.md の Q1）。"]


PARTS = (A.Part("5", "買う線と売る線を離す", "AX-1", compute, lines),)
