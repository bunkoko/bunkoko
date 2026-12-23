"""季節の癖は、手元の値段では確かめられない（AX-9。docs/arxiv_calc.md 2.4。計算する前に決めたもの）。判定はしない・試した数に入れない。

本当の季節の癖が 1 つも無い、作った世界に、毎月 1 回の「乗り換えの段差」だけを足す。そこに、暦の癖をまとめて平均する決まり
（arXiv 2611.15657 の形）を当てると、段差だけで、どれくらいの強さに見えてしまうか。相場のデータは使わない。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot import ax as A

# 作った世界
YEARS = (2001, 2025)                           # 始めの年と終わりの年（平日だけ）
GOODS, MOVE = 14, 0.015                        # 商品の数と、1 日のふれ
ORDINARY = MOVE * np.sqrt(2 / np.pi)           # ふだんの 1 日の動き（大きさの平均。釣り鐘のくじなので、ふれの 0.8 倍）
GAPS = (0.0, 0.005, 0.01, 0.02)                # 1 回の段差の大きさ（g）
ROLL = (3, 18)                                 # 乗り換えは、その月の 3〜18 日めの平日のどれか（商品ごとに決まっている）
WORLDS, EDGE = 40, 4                           # 世界の数と、「弱いほう・強いほうから何番目」を出すか
# 決まり
CALENDARS = {"月": (31, (1, 5)), "四半期": (92, (1, 5, 21, 42)), "半年": (183, (1, 5, 21, 42, 63, 84, 105)),
             "年": (366, (1, 5, 21, 42, 63, 84, 105, 126))}      # 暦ごとの、位置の数と、先の長さ m（営業日）
WIDTH = 0.5                                    # となりの日を混ぜる、釣り鐘の重みの幅（日）
LEARN, CLIP, LAG = 10, 2.0, 2                  # 学び始めの年数・合図を切る所・売り買いのおくれ（営業日）
ALL = "全部"                                    # 4 つの暦と先の長さの、21 組を全部、同じ重みで平均したもの
# 読み方
NEAR, SEEN = 0.1, 0.3                          # 「0 の近く」と「強さが 0.3 以上に見える」


# --------------------------------------------------------------------------- 暦
def weekdays(first: int, last: int) -> pd.DatetimeIndex:
    return pd.bdate_range(f"{first}-01-01", f"{last}-12-31")


def places(days: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    """暦ごとの、その日の位置（0 から）。後ろの半年は 184 日あるので、12 月 31 日は、位置 182 に一緒に入れる。"""
    year = days.dayofyear.to_numpy() - 1
    half = year - np.where(days.month >= 7, 181 + days.is_leap_year, 0)
    quarter = (days - days.to_period("Q").start_time).days.to_numpy()
    return {"月": days.day.to_numpy() - 1, "四半期": quarter, "半年": np.minimum(half, CALENDARS["半年"][0] - 1), "年": year}


def nth_weekday(days: pd.DatetimeIndex) -> np.ndarray:
    """その月の何日めの平日か（1 から）。days には、月の始めからの平日が全部入っていること。"""
    return pd.Series(1, index=days).groupby([days.year, days.month]).cumsum().to_numpy()


# --------------------------------------------------------------------------- 作った世界
def gaps(days: pd.DatetimeIndex, nth: np.ndarray, fixed: np.ndarray, phase: np.ndarray) -> np.ndarray:
    """乗り換えの段差（日 × 商品。g を 1 としたもの）: 月に 1 回、nth 日めの平日に、商品ごとに決まった分 ＋ 1 年で 1 回りする波（波だけのばらつきが 1）。"""
    wave = np.sqrt(2.0) * np.sin(2.0 * np.pi * days.dayofyear.to_numpy()[:, None] / 365.25 + phase)
    return np.where(nth_weekday(days)[:, None] == nth, fixed + wave, 0.0)


# --------------------------------------------------------------------------- 決まり（論文の形）
def learned(r: np.ndarray, place: np.ndarray, size: int, ahead: int, starts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """暦の位置ごとの「次の日から ahead 営業日の、1 日あたりの動き」の過去の平均（学び直し × 位置 × 列）と、学んだ日の数（学び直し × 位置）。

    r は 日 × 列。starts は、学び直す年の、最初の平日の行。学ぶのは、先の ahead 日が、その行より前に終わっている日だけ。
    位置ごとの合計と数の両方に、となりの位置を釣り鐘の重みで混ぜてから割る（日の少ない位置は、となりから多く借りる）。
    """
    cols, times = r.shape[1], len(starts)
    total = np.vstack([np.zeros(cols), np.cumsum(r, axis=0)])
    t = np.arange(len(r) - ahead)
    later = (total[t + 1 + ahead] - total[t + 1]) / ahead          # t + 1 〜 t + ahead 日の平均
    turn = np.searchsorted(starts, t + ahead, side="right")        # その日を初めて使える学び直し
    use = turn < times
    cell = turn[use] * size + place[t][use]
    count = np.bincount(cell, minlength=times * size).reshape(times, size).cumsum(axis=0)
    where = (cell[:, None] * cols + np.arange(cols)).ravel()
    amount = np.bincount(where, weights=later[use].ravel(), minlength=times * size * cols).reshape(times, size, cols).cumsum(axis=0)
    apart = np.arange(size)[:, None] - np.arange(size)
    near = np.exp(-0.5 * (apart / WIDTH) ** 2)
    return (near @ amount) / (count @ near)[:, :, None], count


def scaled(value: np.ndarray, count: np.ndarray) -> np.ndarray:
    """学んだ日の平均とばらつきでそろえ、±CLIP で切る。"""
    w = (count / count.sum(axis=1, keepdims=True))[:, :, None]
    middle = (w * value).sum(axis=1, keepdims=True)
    spread = np.sqrt((w * (value - middle) ** 2).sum(axis=1, keepdims=True))
    return np.clip((value - middle) / spread, -CLIP, CLIP)


def held(r: np.ndarray, days: pd.DatetimeIndex, learn: int = LEARN) -> tuple[int, dict[str, np.ndarray]]:
    """毎日の合図（日 × 列）。暦ごとに、先の長さの分を平均したものと、全部の組を平均したもの。始めの行（learn 年学んだ次の年の、最初の平日）も返す。

    合図は、その日の暦の位置と、その年の始まりまでの動きだけで決まる。
    """
    year = days.year.to_numpy()
    starts = np.flatnonzero(np.r_[True, year[1:] != year[:-1]])[learn:]
    begin = int(starts[0])
    turn = np.searchsorted(starts, np.arange(begin, len(days)), side="right") - 1
    out, spot = {}, places(days)
    for name, (size, aheads) in CALENDARS.items():
        z = sum(scaled(*learned(r, spot[name], size, m, starts)) for m in aheads)
        out[name] = z[turn, spot[name][begin:]]
    pairs = {name: len(aheads) for name, (_, aheads) in CALENDARS.items()}
    out[ALL] = sum(out.values()) / sum(pairs.values())
    return begin, {name: x if name == ALL else x / pairs[name] for name, x in out.items()}


def earned(hold: np.ndarray, r: np.ndarray) -> np.ndarray:
    """1 日ごとの成績: ある日の合図は、LAG 営業日後の動きを受ける。最後の軸が商品で、同じ重み。コストを引く前。"""
    return (hold[:-LAG] * r[LAG:]).mean(axis=-1)


def strength(daily: np.ndarray) -> np.ndarray:
    """強さ ＝ 1 年の平均の儲け ÷ 1 年のふれ。"""
    return daily.mean(axis=0) / daily.std(axis=0, ddof=1) * np.sqrt(A.DAYS)


# --------------------------------------------------------------------------- 世界を回す
def world(gen: np.random.Generator, days: pd.DatetimeIndex, goods: int = GOODS) -> tuple[np.ndarray, np.ndarray]:
    """1 つの世界: くじだけの値動き（日 × 商品）と、g を 1 としたときの段差（日 × 商品）。"""
    noise = gen.normal(0.0, MOVE, (len(days), goods))
    nth = gen.integers(ROLL[0], ROLL[1] + 1, goods)
    fixed, phase = gen.normal(0.0, 1.0, goods), gen.uniform(0.0, 2.0 * np.pi, goods)
    return noise, gaps(days, nth, fixed, phase)


def compute(worlds: int = WORLDS, years: tuple[int, int] = YEARS, learn: int = LEARN, goods: int = GOODS,
            sizes: tuple[float, ...] = GAPS, edge: int = EDGE) -> dict:
    """段差の大きさごとの強さ。くじ・乗り換えの日・段差の形は、どの大きさでも同じものを使う（ちがいは段差の大きさだけ）。"""
    days, gen, g = weekdays(*years), A.rng("季節の癖"), np.array(sizes)
    found = {name: np.empty((worlds, len(g))) for name in (ALL, *CALENDARS)}
    typical = []
    for w in range(worlds):
        noise, shape = world(gen, days, goods)
        typical.append(np.abs(shape).sum() / np.count_nonzero(shape))
        r = (noise[:, None, :] + g[:, None] * shape[:, None, :]).reshape(len(days), -1)          # 列は、段差の大きさ → 商品 の順
        begin, hold = held(r, days, learn)
        after = r[begin:].reshape(-1, len(g), goods)
        for name, h in hold.items():
            found[name][w] = strength(earned(h.reshape(after.shape), after))
    order = np.sort(found[ALL], axis=0)
    rows = [{"gap": float(x), "typical": float(x * np.mean(typical)), "times": float(x * np.mean(typical) / ORDINARY), "middle": float(np.median(order[:, i])),
             "low": float(order[edge - 1, i]), "high": float(order[-edge, i]),
             "calendars": {name: float(np.median(found[name][:, i])) for name in CALENDARS}} for i, x in enumerate(g)]
    return {"worlds": worlds, "edge": edge, "learn": learn, "goods": goods, "used": years[1] - years[0] + 1 - learn, "rows": rows, "strengths": found[ALL]}


# --------------------------------------------------------------------------- 報告の行
def _num(x: float) -> str:
    return f"{x + 0.0:.2f}".replace("-0.00", "0.00").replace("-", "−")


def _gap(x: float) -> str:
    return "無し" if x == 0 else f"{100 * x:g}%"


def reading(rows: list[dict]) -> str:
    """計算の前に決めた読み方: 段差が無いときに 0 の近くで、段差を入れると 0.3 以上に見えるか。"""
    calm = [r for r in rows if r["gap"] == 0][0]["middle"]
    seen = [r for r in rows if r["gap"] > 0 and r["middle"] >= SEEN]
    if abs(calm) > NEAR:
        return (f"段差が無い世界でも、まん中が {_num(calm)} で、0 の近く（±{NEAR:g} まで）に入らなかった。"
                "決まりか道具のどこかに、かたよりがあるおそれがあるので、この表からは何も言わない（指令役が見直す）。")
    if not seen:
        return (f"段差が無い世界では {_num(calm)} で 0 の近く。段差を入れても、まん中が {SEEN:g} に届かなかった。"
                "この表だけでは、「段差を季節の癖と読み違えるから計算しない」とは言えない。")
    first = min(seen, key=lambda r: r["gap"])
    return (f"段差が無い世界では {_num(calm)} で 0 の近く。1 回 {_gap(first['gap'])} の段差を入れると、本当の癖は 1 つも無いのに、強さが {_num(first['middle'])} に見えた"
            f"（決めておいた線は {SEEN:g}）。**手元の値段で計算しても、段差を季節の癖と読み違える。だから計算しない。** "
            f"ただし、これは、1 回 {_gap(first['gap'])} 以上の段差が、どの商品にも毎月あると置いた話。段差がもっと小さければ（または、ふだんの動きがもっと大きければ）、読み違えも小さくなる。"
            "本物の段差の大きさは、この表では分からない（原油だけ、Mac の表〈`docs/arxiv_calc.md` 8.3.1 の表 1〉で測った）。")


def lines(got: dict) -> list[str]:
    rows, edge = got["rows"], got["edge"]
    big = max(rows, key=lambda r: r["gap"])
    top = max(CALENDARS, key=lambda c: big["calendars"][c])
    return [
        f"本当の季節の癖が 1 つも無い、くじだけの世界を {got['worlds']} 個作り、月に 1 回の「乗り換えの段差」だけを足した。"
        "段差とは、先物の期限が来る前に次の契約へ乗り換える日に、2 つの契約の値段のちがいが、値動きのように見えてしまうもの（本当は手に入らない）。"
        f"そこに、季節の癖を探す決まり（{got['learn']} 年学んでから、{got['used']} 年使う）を当てた。"
        f"商品は {got['goods']} 個、ふだんの 1 日の動きは、大きさの平均で {A.pct(ORDINARY, 1)} ほど（ふれ {A.pct(MOVE, 1)}）と置いた。相場のデータは使っていない。", "",
        "**表 1: 段差だけで、どれくらいの強さに見えるか（往復のコストを引く前）**", "",
        *A.table(["1 回の段差（目安）", "段差の大きさの平均", "ふだんの 1 日の動きの", "強さのまん中", f"弱いほうから {edge} 番目", f"強いほうから {edge} 番目"],
                 [[_gap(r["gap"]), *(("—", "—") if r["gap"] == 0 else (A.pct(r["typical"], 1), f"{r['times']:.1f} 倍")), _num(r["middle"]), _num(r["low"]), _num(r["high"])]
                  for r in rows]), "",
        f"いちばん右の 2 つは、{got['worlds']} 個の世界を弱い順に並べたときの {edge} 番目と、強い順の {edge} 番目（どちらも、これより外に出るのは {got['worlds'] // edge} 回に 1 回ほど）。", "",
        reading(rows), "",
        "段差の大きさの感じ: 100 万円分なら、乗り換えのたびに、上か下に平均で "
        + "・".join(f"{100 * r['typical']:.1f} 万円（目安 {_gap(r['gap'])}）" for r in rows if r["gap"] > 0) + "ほど飛んで見える。", "",
        "**表 2: 暦ごとの強さのまん中**", "",
        *A.table(["1 回の段差（目安）", *CALENDARS], [[_gap(r["gap"]), *(_num(r["calendars"][c]) for c in CALENDARS)] for r in rows]), "",
        f"段差がいちばん大きい世界（{_gap(big['gap'])}）で、いちばん強く見えた暦は「{top}」。"
        "本物の原油の段差が、ふだんの 1 日の動きの何倍かは、Mac の表（`docs/arxiv_calc.md` 8.3.1 の表 1）にある。上の表の「何倍」の列と見くらべる"
        "（% ではなく、何倍かで見くらべる: 強さを決めるのは、ふだんの動きとくらべた大きさ）。ほかの商品の段差は、手元のデータでは分からない。",
    ]


PARTS = (A.Part("4", "季節の癖は、手元の値段では確かめられない", "AX-9", compute, lines),)
