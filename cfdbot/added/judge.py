"""判定と、並べて書く「偶然でもいくつ通るか」（docs/jquants_added.md 1.7〜1.9・7 章）。月ごとの差の並びだけを見る。

線は、2026-11-12 の利用者の決めのとおり、どれも「初めて試した 1 つ目」として読む。通し番号で上げた線（2.681）は、参考の列だけ。
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from ..stats import expected_max_z
from ..wide import core as K
from ..wide.core import T_MIN, t_value

LAST = 155                                  # 計画した最後の番号（超えるときだけ、計算の前に、ここを上げる。番号が若くなっても、下げない）
LINE = round(expected_max_z(LAST), 3)       # 参考の線（LAST で 1 つ。2.681。1.8）
LEAST, LEAST_YEARS = 60, 15                 # 判定に要る月の数（1.8）・21 だけは、回の数（JM-21）
ROUNDS = (2009, 2025)                       # JM-21 で買う、最初と最後の年の終わり（17 回）
PASS = 0.95                                 # でたらめに選ぶ 300 回の、これだけより良い
GOOD, UNSURE, BAD, SHORT = "使えそう", "まだ判断できない", "使えない", K.SHORT
EIGHT = (1, 2, 3, 10, 16, 20, 38, 40)       # はじめからのおすすめ（値動きを見る前に決めた。後から変えない。1.8）
NAMES = {
    1: "小さい会社のうち、安い 20%", 2: "安くて、よく稼ぐ会社の上位 10%", 3: "配当の割合が高く、減らしていない会社", 4: "現金などを多く持つ小さい会社",
    5: "すぐ現金になる財産で、借金を返してもおつりが多い会社", 6: "安い 20% のうち、決算の中身が良くなった会社", 7: "現金の裏づけの無い利益の会社を外す",
    8: "急に大きくした会社・株を増やした会社を外す", 9: "つぶれる心配の大きい会社を外す", 10: "小さい会社の、配当の予想の引き上げの後 30 日",
    11: "計画より良く終わり、次の予想は控えめな会社 120 日", 12: "小さい会社の、予想を大きく上回る決算の後 60 日", 13: "利益の予想の引き上げ ＋ その後の 3 日も強い 60 日",
    14: "安い会社の、利益の予想の引き上げの後 60 日", 15: "決算の予定日を、去年より早く決めた会社", 16: "優待・配当の権利の日の前に持つ", 17: "昼の間に売られた小さめの株 3 か月",
    18: "売り買いの少ない会社の、下げすぎた株 3 か月", 19: "3 年さえなかった小さい会社 1 年", 20: "売り買いの少ない小さい会社 1 年", 21: "年末の税の売りの後 1 月末まで",
    22: "値動きの静かな株", 23: "去年の同じ月に強かった株", 24: "大きい会社が上がった業種の、小さい会社 3 か月", 26: "信用買いの残りが少ない株",
    27: "大口の空売りの入っている株を外す", 28: "信用の新しい買いが減っている株 3 か月", 29: "海外の投資家が買い越している間だけ投資信託", 30: "親会社も上場している子会社 1 年",
    31: "「重要な提案」つきの大量保有の後 40 日", 32: "名前で選んだ「物言う株主」の届出の後 20 日", 33: "持ち合いの株を減らしている会社 1 年", 34: "買い取りで値段が動かなくなった株",
    35: "上場して半年〜3 年の会社", 36: "東証一部に移った会社 1 か月", 37: "オプションの「こわがり」の後だけ投資信託", 38: "安さ・稼ぐ力・引き上げの平均で上位 20%",
    39: "30 の手がかりを機械に学ばせる", 40: "はじめから勧めていた 13 個を 1 本に束ねる"}
CHEAP, QUIET = "安い会社", "静か・人気の無い株"
KINDS = {CHEAP: (1, 2, 3, 4, 5, 6, 38, 39), "外すだけ": (7, 8, 9, 27), "会社の発表": (10, 11, 12, 13, 14, 15), "下がった株": (17, 18, 19, 21),
         QUIET: (20, 22, 26, 28), "大量保有の届出": (31, 32), "投資信託か現金か": (29, 37)}
FLIPS = 10_000                              # 月ごとの符号の入れ替えの回数


def kind(number: int, joined: bool = False) -> str | None:
    """その番号の種類（1.8。15 個）。40 は、ほかの平均なので無い。joined ＝ JM-20 と JM-1 の重なりが 50% を超えた。"""
    if number == 40:
        return None
    if number == 20 and joined:
        return CHEAP
    return next((name for name, those in KINDS.items() if number in those), NAMES[number])


# --------------------------------------------------------------------------- 判定
def judge(months: pd.PeriodIndex, net: np.ndarray, gross: np.ndarray, rand: np.ndarray, least: int = LEAST, times: int = 12) -> dict:
    """4 つの線で判定する。net ＝ 月ごとの d（コストの後）・gross と rand ＝ コストの前（rand は 回 × 月）。

    least に届かなければ、判定せず、成績の数字も出さない（1.8）。times ＝ 1 年に直すときの倍率（1 回を 1 年と数える 21 は 1）。
    """
    n = len(net)
    out = {"n": n, "start": months[0] if n else None, "split": months[n // 2] if n else None, "end": months[-1] if n else None}
    if n < least:
        return out | dict.fromkeys(("year", "first", "second", "t", "t2", "better"), float("nan")) | {"verdict": SHORT, "verdict_ref": SHORT}
    a, b = net[:n // 2], net[n // 2:]
    t, t2, better = t_value(net), t_value(b), float((rand.mean(axis=1) < gross.mean()).mean())
    plus = a.mean() > 0 and b.mean() > 0 and better >= PASS

    def word(bar: float) -> str:
        return GOOD if plus and t2 >= T_MIN and t >= bar else UNSURE if plus and t >= T_MIN else BAD
    return out | {"year": float(net.mean() * times), "first": float(a.mean()), "second": float(b.mean()), "t": t, "t2": t2, "better": better,
                  "verdict": word(T_MIN), "verdict_ref": word(LINE)}


def yearly(months: pd.PeriodIndex, *rows: np.ndarray) -> tuple[pd.PeriodIndex, list[np.ndarray]]:
    """JM-21: 12 月に買って 2 月に売る 1 回分（12 月〜次の 11 月）を足して、その 1 月の数字にする。rows ＝ 月の並び（行 × 月でもよい）。

    最後の回の次の 12 月からは、もう組が無いので、除く（残すと、0 の回が 1 つ増えて、17 回が 18 回になる）。
    """
    year = (months.asi8 + 1) // 12                                                # 12 月は、次の年の分
    on = year <= ROUNDS[1] + 1 - 1970
    year, rows = year[on], [x[..., on] for x in rows]
    cuts = np.flatnonzero(np.append(True, year[1:] != year[:-1])[:len(year)])
    return pd.PeriodIndex.from_ordinals(year[cuts] * 12, freq="M"), [np.add.reduceat(x, cuts, axis=-1) for x in rows]


# --------------------------------------------------------------------------- 偶然でもいくつ通るか
def flips(series: dict[int, pd.Series], n: int = FLIPS) -> pd.DataFrame:
    """月ごとに、全部の番号の符号をそろえて、でたらめに入れ替える（回 × 番号の真偽。でたらめに選ぶ 300 回との比べは、入らない）。"""
    every = sorted(set().union(*(s.dropna().index for s in series.values())))     # 月の並びをそろえると、どの番号にも同じ入れ替えが当たる
    return pd.DataFrame({k: K.flip_counts({k: series[k].reindex(every)}, n=n).astype(bool) for k in sorted(series)})


def by_chance(passes: pd.DataFrame, passed: Iterable[int], joined: bool = False, market_only: bool = False) -> dict:
    """本物で通った数と、でたらめで通った数（個数・種類の数・はじめからの 8 個だけ）。market_only ＝ 34 は、市場が上がっただけかもしれない（7 章）。"""
    passed = set(passed)
    counted = {k: kind(k, joined) for k in passes.columns if k != 40}
    kinds = passes[list(counted)].T.groupby(pd.Series(counted)).any().sum()
    eight, many = passes[[k for k in passes.columns if k in EIGHT]].sum(axis=1), passes.sum(axis=1)
    return {"real": len(passed), "mean": float(many.mean()), "any": float((many >= 1).mean()), "atleast": float((many >= len(passed)).mean()),
            "real_kinds": len({kind(k, joined) for k in passed if k != 40 and not (k == 34 and market_only)}),
            "any_kinds": float((kinds >= 1).mean()), "three_kinds": float((kinds >= 3).mean()),
            "real_eight": len(passed & set(EIGHT)), "mean_eight": float(eight.mean()), "any_eight": float((eight >= 1).mean())}


def reading(kinds: int) -> str:
    """通った種類の数の読み方（値動きを見る前に決めた。1.8）。"""
    return "使えるものは見つからなかった" if kinds == 0 else "まぐれと見分けられない" if kinds <= 2 else "まぐれだけでは起きにくい"


def best_of(series: dict[int, pd.Series], n: int = FLIPS) -> tuple[int, float, float]:
    """まとめてくらべる物差し（1.9 の 3）: いちばん高い t 値の番号・その t 値・でたらめな世界の、いちばん高い t 値がそれ以上になる割合。40 は入れない。"""
    use = {k: s.dropna() for k, s in series.items() if k != 40}
    t = {k: t_value(s) for k, s in use.items()}
    best = max((k for k in t if np.isfinite(t[k])), key=lambda k: t[k])
    return best, t[best], K.flip_pvalue(use, t[best], n=n)
