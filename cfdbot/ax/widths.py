"""ふれの少ない答え合わせ（docs/arxiv_calc.md 2.14。AX-23。決まりは計算の前に書いた）。

「ニュースの急増の次の日は、ふだんより荒れる」が本当に続いているとき、「終値の動き」で答え合わせするのと「1 日の高値と安値の幅」で
答え合わせするのとで、どちらが見分けやすいか。作った世界だけ・本物の値段は使わない・docs/news.md 8 章の決まりには何も足さない。
"""

from __future__ import annotations

import numpy as np

from cfdbot import ax as A

WORLDS = 400
EFFECTS = (1.0, 1.10, 1.17)                    # 急増の次の日のふれが、何倍になるか（1.17 は、過去の geo_vol で見えた大きさ）
USUAL = 60                                     # ふだん ＝ その前の日までの 60 日の平均
STEPS = 48                                     # 1 日の中の刻み
ALIKE = np.array([[1, 0.95, 0.2], [0.95, 1, 0.2], [0.2, 0.2, 1]])     # よく似た 2 商品と、別の 1 商品
SURGE_DAYS, RUN = 20, 2.0                      # 急増の日の数（1 年）と、続く長さの平均
SHIFTS, NEAR, FAR = 200, 30, 222               # 時期をずらした偶然: 回数と、ずらす日の数の幅
BETTER = 0.90                                  # 偶然の何割より上なら「続いた」か
# ふれそのものの、日ごとの揺れ（対数）: 前の日の KEEP 倍を引き継ぐ波と、その日だけの跳ね
KEEP, WAVE, JUMP = 0.94, 0.12, 0.25
THIRD = (0.3, 0.95)                            # 3 つ目の商品の波 ＝ 0.3 × 1 つ目の波 ＋ 0.95 × 別の波


# --------------------------------------------------------------------------- 作った世界
def paths(rng: np.random.Generator, days: int) -> np.ndarray:
    """日 × 刻み × 商品 の値段の道（前の日の終値を 0 と見る。1 日のふれは 1）。"""
    steps = rng.standard_normal((days, STEPS, 3)) @ np.linalg.cholesky(ALIKE).T / np.sqrt(STEPS)
    return steps.cumsum(axis=1)


def yardsticks(path: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """1 日の物差し 2 つ（日 × 商品）: 終値の動きの大きさと、高値と安値の幅（前の日の終値も入れる）。"""
    return np.abs(path[:, -1]), np.maximum(path.max(axis=1), 0) - np.minimum(path.min(axis=1), 0)


def surges(rng: np.random.Generator) -> np.ndarray:
    """「急増の次の日」の印（1 年ぶん）。続きで起きる急増を、SURGE_DAYS 日に届くまで足す。"""
    after = np.zeros(A.DAYS, bool)
    while after.sum() < SURGE_DAYS:
        start = rng.integers(A.DAYS)
        after[start: start + 1 + rng.poisson(RUN - 1)] = True
    return after


def roughness(rng: np.random.Generator, days: int) -> np.ndarray:
    """日 × 商品 の、その日のふれ（荒れる時期が続き、日ごとにも揺れる）。似た 2 商品は同じ。"""
    def wave() -> np.ndarray:
        push = rng.standard_normal(days) * WAVE
        x = np.empty(days)
        x[0] = push[0] / np.sqrt(1 - KEEP**2)
        for t in range(1, days):
            x[t] = KEEP * x[t - 1] + push[t]
        return x + JUMP * rng.standard_normal(days)

    first, other = wave(), wave()
    return np.exp(np.stack([first, first, THIRD[0] * first + THIRD[1] * other], axis=1))


# --------------------------------------------------------------------------- 答え合わせ（docs/news.md 8 章と同じ形）
def ratios(size: np.ndarray) -> np.ndarray:
    """その日の大きさ ÷ その前の日までの 60 日の平均。始めの 60 日は、平均を作るためだけに使う。"""
    total = np.vstack([np.zeros(size.shape[1]), size.cumsum(axis=0)])
    return size[USUAL:] / ((total[USUAL:-1] - total[:-USUAL - 1]) / USUAL)


def judge(ratio: np.ndarray, after: np.ndarray, shifts: np.ndarray) -> tuple[float, float]:
    """3 商品 × 印の日をまとめた平均と、時期をずらした偶然のうち、それより小さいものの割合。はみ出た分は、年の始めに回す。"""
    day = ratio.mean(axis=1)                                     # どの日も 3 商品がそろうので、先に商品をならしても同じ
    moved = after[(np.arange(len(after)) - shifts[:, None]) % len(after)]
    value = float(day[after].mean())
    return value, float(np.mean(moved @ day / after.sum() < value))


def lasted(value: float, better: float) -> bool:
    return bool(value > 1 and better >= BETTER)


def compute(worlds: int = WORLDS, effects=EFFECTS) -> dict:
    """倍率 × 物差しごとに、「続いた」になる割合。倍率がちがっても、同じ世界（道・荒れ方・急増・ずらし方）を使う。"""
    rng, seen = A.rng("AX-23"), {(e, k): [] for e in effects for k in ("close", "span")}
    for _ in range(worlds):
        days = USUAL + A.DAYS
        rough, after = roughness(rng, days), surges(rng)
        close, span = yardsticks(paths(rng, days))
        shifts = rng.integers(NEAR, FAR + 1, SHIFTS)
        for e in effects:
            swing = rough.copy()
            swing[USUAL:][after] *= e
            for k, size in (("close", close), ("span", span)):
                seen[e, k].append(judge(ratios(size * swing), after, shifts))
    out: dict = {"worlds": worlds}
    for (e, k), pairs in seen.items():
        values = [v for v, _ in pairs]
        out.setdefault(f"{e:g}", {})[k] = {"lasted": float(np.mean([lasted(*p) for p in pairs])), "ratio": float(np.mean(values)), "spread": float(np.std(values))}
    return out


def lines(got: dict) -> list[str]:
    by = {e: v for e, v in got.items() if e != "worlds"}

    def name(e: str) -> str:
        return "1.00 倍（効き目なし。「続いた」は、まぐれ）" if float(e) == 1 else f"{float(e):.2f} 倍"

    rows = [[name(e), *(A.pct(v[k]["lasted"]) for k in ("close", "span")), *(f"{v[k]['ratio']:.2f}（{v[k]['spread']:.2f}）" for k in ("close", "span"))] for e, v in by.items()]
    old, new = (by["1.17"][k]["lasted"] for k in ("close", "span"))
    luck = by["1"]["close"]
    if new > old:
        said = (f"過去と同じ 1.17 倍が本当に続いていても、「続いた」になるのは、終値の動きで {A.pct(old)}。幅で答え合わせすると、この作った世界では、{A.pct(old)} から {A.pct(new)} に上がる"
                "（どれくらい上がるかは、荒れ方の置き方で変わる。本物の相場で、同じだけ上がるとは言えない）")
    else:
        said = f"過去と同じ 1.17 倍が本当に続いた世界で、「続いた」になる割合は、幅で答え合わせしても上がらなかった（{A.pct(old)} と {A.pct(new)}）"
    return [f"作った世界を {got['worlds']} 回。1 年・3 商品（よく似た 2 つと、別の 1 つ）・急増は 20 日ほど。「続いた」＝ 急増の次の日の大きさが、ふだんの 1 倍を超え、時期をずらした偶然の 9 割より上。", "",
            "**表 1: 「続いた」になる割合**", "",
            *A.table(["急増の次の日のふれ", "終値の動きで見る", "高値と安値の幅で見る", "見えた倍率（終値の動き）", "見えた倍率（幅）"], rows), "",
            "- 「見えた倍率」は平均。かっこの中は、世界ごとのばらつき（小さいほど、答えがふれにくい）",
            f"- 効き目が無くても、「続いた」になることが {A.pct(luck['lasted'])} ある（終値の動き）。偶然の 9 割より上、という線なので、10 回に 1 回ほどは、まぐれで通る。"
            f"{got['worlds']} 回の世界で数えたので、表 1 の割合には、2〜5 ポイントほどの運の幅がある。見えた倍率の平均も、効き目が無いのに 1 より少し上（{luck['ratio']:.2f} 倍）になる",
            f"- **読み方**: {said}。だから、「続いた」にならなくても、効き目が無いとは言い切れない",
            "- 登録してある先の確かめ（docs/news.md 8 章）の決まり・報告・言葉には、何も足さない。幅の表は、それが済んだ後に、別の「見るだけ」の表として出す"]


PARTS = (A.Part("14", "ふれの少ない答え合わせ", "AX-23", compute, lines),)
