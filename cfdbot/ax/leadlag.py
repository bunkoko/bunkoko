"""「先に動く・後から動く」の見える限界（docs/arxiv_calc.md 2.13。AX-22。決まりは計算の前に書いた）。

市場どうしに関係が何も無い世界で、「昨日の動き → 今日の動き」を総当たりすると、いちばん良いものが、偶然だけでどれくらい強く見えるか。
作った世界だけ・コストの前・判定はしない・試した数に入れない。
"""

from __future__ import annotations

import numpy as np

from cfdbot import ax as A

WORLDS = 200
MARKETS = (10, 25, 59)
YEARS = (5, 10, 25)


def best_pair(moves: np.ndarray) -> float:
    """いちばん良い 1 組の強さ。moves は 日 × 市場。

    1 組 ＝「市場 i の昨日の動き × 市場 j の今日の動き」を毎日の成績と見たもの。向き（同じ・逆）は、見た後で良いほうに決めるので、大きさだけを見る。
    i と j が同じ組（自分の昨日と今日）も数える。
    """
    before, after, days = moves[:-1], moves[1:], len(moves) - 1
    average = before.T @ after / days
    square = (before**2).T @ after**2 / days
    return float(np.max(np.abs(average) / np.sqrt(square - average**2)) * np.sqrt(A.DAYS))


def _table(moves: np.ndarray) -> np.ndarray:
    """昨日の市場（行）× 今日の市場（列）の、1 日の成績の平均。"""
    return moves[:-1].T @ moves[1:] / (len(moves) - 1)


def best_mix(moves: np.ndarray) -> float:
    """いちばん良い混ぜ方の強さ。

    昨日の動きを重み u で混ぜて 1 つの合図にし、今日の動きを重み v で混ぜた 1 つの束を、合図の分だけ持つ（持つ量 ＝ v × 合図）。
    重みは、どちらも 2 乗の合計が 1。市場の動きは、たがいに関係が無く、ふれが 1 なので、成績の 1 日のふれも 1 になる。
    このとき、1 日の成績の平均のいちばん大きい値は、_table の 1 番目の特異値と同じ。
    """
    return float(np.linalg.norm(_table(moves), 2) * np.sqrt(A.DAYS))


def all_pairs(moves: np.ndarray) -> float:
    """参考: どの組にも好きな重みを付けてよい（重みの 2 乗の合計が 1。これも 1 日のふれは 1）ときの、いちばん大きい強さ。"""
    return float(np.linalg.norm(_table(moves)) * np.sqrt(A.DAYS))


SEARCHES = {"pair": best_pair, "mix": best_mix, "all": all_pairs}


def compute(worlds: int = WORLDS, markets=MARKETS, years=YEARS) -> dict:
    """市場の数 × 年数ごとに、見かけの強さの、まん中と 20 回に 1 回。小さい表は、大きい世界の、始めの市場・始めの年だけを使う。"""
    rng = A.rng("AX-22")
    seen = {(n, y, k): [] for n in markets for y in years for k in SEARCHES}
    for _ in range(worlds):
        moves = rng.standard_normal((A.DAYS * max(years) + 1, max(markets)))
        for n, y, k in seen:
            seen[n, y, k].append(SEARCHES[k](moves[: A.DAYS * y + 1, :n]))

    def two(n, y, k):
        return {"middle": float(np.median(seen[n, y, k])), "rare": float(np.quantile(seen[n, y, k], 0.95))}

    return {"worlds": worlds, **{str(n): {str(y): {"pairs": n * n, **{k: two(n, y, k) for k in SEARCHES}} for y in years} for n in markets}}


def lines(got: dict) -> list[str]:
    by = {n: v for n, v in got.items() if n != "worlds"}
    years = list(next(iter(by.values())))

    def rows(key: str) -> list[list[str]]:
        return [[f"{n}（{v[years[0]]['pairs']:,} 組）", *(f"{v[y][key]['middle']:.2f}（{v[y][key]['rare']:.2f}）" for y in years)] for n, v in by.items()]

    head = ["市場の数", *(f"{y} 年ぶん" for y in years)]
    n, y = list(by)[-1], years[-1]
    widest = by[n][y]
    return [f"関係が何も無い世界を {got['worlds']} 回作って、「昨日の動き → 今日の動き」を総当たりした。本当の強さは、どれも 0。数字は、偶然だけで見えてしまう強さの、まん中（かっこの中は、20 回に 1 回の、もっと運の良いとき）。コストを引く前。", "",
            "**表 1: いちばん良い 1 組**（「A が動いた次の日に、B が動く」。同じ向きか逆の向きかは、見た後で良いほうに決める。自分の昨日と今日の組も数える）", "",
            *A.table(head, rows("pair")), "",
            "**表 2: いちばん良い混ぜ方**（全部の市場の昨日の動きを、いちばん良く見える重みで混ぜて 1 つの合図にし、いちばん良く見える重みの束を持つ）", "",
            *A.table(head, rows("mix")), "",
            f"- **読み方**: {n} の市場を {y} 年ぶん総当たりするとき、強さ {widest['pair']['rare']:.2f} より弱い関係は、総当たりでは見分けられない"
            f"（1 つの合図と 1 つの束に混ぜるところまで探すなら {widest['mix']['rare']:.2f}、どの組にも好きな重みを付けるなら {widest['all']['rare']:.1f}）。組を探す案が出たときに、この表の数字を先に書く",
            f"- {widest['pair']['rare']:.2f} より強ければ必ず見つかる、という意味ではない。本当の強さが、ちょうど {widest['pair']['rare']:.2f} の関係でも、この線を超えて見えるのは半分ほど",
            f"- 自由に選べるものが多いほど、過去の成績は良く見える。どの組にも好きな重みを付けると、関係が何も無くても、まん中で {widest['all']['middle']:.1f} に見える（{n} の市場・{y} 年ぶん）",
            "- 本物の市場は、たがいに似て動いたり、大きく跳ねたりするので、この表の数字は目安"]


PARTS = (A.Part("13", "「先に動く・後から動く」の見える限界", "AX-22", compute, lines),)
