"""投資信託を、持つ日と待つ日（現金）に分ける番号（29・37）の決め方（docs/jquants_added.md 2.4）。

週に 1 回、夜のうちに分かる数字で決めて、次の営業日の朝から持つ（手放す）。くらべる相手は、同じ投資信託を、ずっと持ち続ける形（book.timing）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import company as C
from .news import following
from .picks import Notes
from .picks_extra import day_of, numbers, row_of
from .world import World, once

FIRST_SECTION, PRIME, REFORM = "TSE1st", "TSEPrime", "2022-04-04"                  # 29: 2022-04-04 に、東証一部がプライムに替わった
NEWEST = 4                                  # 29: 合計する週の数
SETTLED, PUT = "002", "1"                   # 37: 清算の値段を計算したときの行・プット
AHEAD, YEAR_ROWS = 14, 252                  # 37: 取引の最後の日までの、いちばん短い日数・くらべる 1 年の営業日の数
OUT, AT = 0.9, 1.0                          # 37: こわがりをはかる、2 つの行使価格（もとの指数に対する割合）


@dataclass
class Switch:
    """投資信託を持つ日と待つ日。"""

    ticker: str
    hold: np.ndarray                        # 行ごとの、その日の朝から次の朝まで持っているか
    changes: np.ndarray                     # 週ごとの、決めた後の、最初の朝の行
    first: int                              # 数え始める行（始められなければ、行の数）
    notes: Notes = field(default_factory=Notes)


def _keep(n: int, at: np.ndarray, on: np.ndarray) -> np.ndarray:
    """at の行の朝から、次に決めるまで on のまま。はじめに決める前は、待つ。"""
    out = np.zeros(n + 1, dtype=bool)
    for a, b, x in zip(at, np.append(at, n)[1:], on, strict=True):
        out[a:b] = x
    return out[:n]


# --------------------------------------------------------------------------- JM-29
@once
def foreign(w: World) -> pd.DataFrame:
    """東証一部（2022-04 からはプライム）の、海外の投資家の、1 週間の買い越し。end ＝ 週の終わりの日・pub ＝ 公表の日・value。公表の順。"""
    t = w.whole("investors", "PubDate", "EnDate", "Section", "FrgnBal").drop_duplicates()
    t = t.assign(pub=day_of(t["PubDate"]), end=day_of(t["EnDate"]), value=numbers(t["FrgnBal"]))
    top = np.where(t["end"] < (pd.Timestamp(REFORM) - pd.Timestamp(0)).days, FIRST_SECTION, PRIME)
    t = t[(t["Section"] == top) & (t["pub"] > C.NEVER) & (t["end"] > C.NEVER) & np.isfinite(t["value"])]
    return t[["end", "pub", "value"]].sort_values(["pub", "end"], kind="stable").reset_index(drop=True)


def jm29(w: World) -> Switch:
    t, n = foreign(w), len(w.index)
    known: dict[int, float] = {}
    at, on, fresh = [], [], []
    for (pub, rows) in t.groupby("pub"):                                          # 公表の日ごとに、その夜までに分かった、いちばん新しい 4 週を足す
        new = not set(rows["end"]) <= set(known)
        known |= dict(zip(rows["end"], rows["value"], strict=True))
        b = int(following(w, np.array([pub]))[0])
        if len(known) >= NEWEST and 0 < b < n:
            at.append(b)
            on.append(sum(known[e] for e in sorted(known)[-NEWEST:]) > 0)
            fresh.append(new)
    at, on = np.array(at, dtype=np.int64), np.array(on, dtype=bool)
    first = w.first("2008-06") if len(at) else n
    while first < n and first < at[0]:
        first = w.first(int(w.month[first]) + 1)                                  # 4 週そろった後の、最初の月から
    return Switch("1306.T", _keep(n, at, on), at[np.array(fresh, dtype=bool)], first)


# --------------------------------------------------------------------------- JM-37
@once
def fear(w: World) -> pd.DataFrame:
    """週の最後の営業日の行ごとの、こわがり（value。IV が空か 0 なら欠け）と、選んだ行使価格の、もとの指数に対する割合（out・at）。"""
    t = w.whole("options", "Date", "Code", "Strike", "EmMrgnTrgDiv", "PCDiv", "LTD", "IV", "UnderPx")
    t = t.sort_values("EmMrgnTrgDiv", key=lambda x: x == SETTLED, kind="stable").drop_duplicates(["Date", "Code"], keep="last")
    t = t[t["PCDiv"] == PUT]
    t = pd.DataFrame({"row": row_of(w, t["Date"]), "ahead": day_of(t["LTD"]) - day_of(t["Date"]), "strike": numbers(t["Strike"]), "iv": numbers(t["IV"]), "under": numbers(t["UnderPx"])})
    t = t[(t["row"] >= 0) & (t["ahead"] >= AHEAD) & (t["strike"] > 0) & (t["under"] > 0)]
    t = t[t["ahead"] == t.groupby("row")["ahead"].transform("min")]               # いちばん近い限月
    out = {}
    for row, x in t.groupby("row"):
        ratio = (x["strike"] / x["under"]).to_numpy()
        i, k = (int(np.lexsort((ratio, np.abs(ratio - want).round(9)))[0]) for want in (OUT, AT))      # 同じ近さなら、低いほう
        a, b = x["iv"].to_numpy()[[i, k]]
        out[int(row)] = (a - b if a > 0 and b > 0 else np.nan, ratio[i], ratio[k])
    return pd.DataFrame.from_dict(out, orient="index", columns=["value", "out", "at"])


def jm37(w: World) -> Switch:
    x, n = fear(w), len(w.index)
    rows, value = x.index.to_numpy(dtype=np.int64), x["value"].to_numpy(dtype=float)
    week = (w.index - pd.to_timedelta(w.index.weekday, unit="D")).to_numpy()
    starts = np.flatnonzero(np.append(True, week[1:] != week[:-1]))               # 週の、最初の営業日の行
    at, on = [], []
    for i, r in enumerate(rows):
        past = value[(rows >= r - YEAR_ROWS) & (rows < r) & np.isfinite(value)]
        if np.isfinite(value[i]) and len(past) and r + 1 < n:                     # どちらかの IV が空か 0 の週は、前のまま
            at.append(r + 1)
            on.append(value[i] > np.median(past))
    at = np.array(at, dtype=np.int64)
    first = starts[starts >= max(w.first("2017-08"), at[0])] if len(at) else starts[:0]
    return Switch("1321.T", _keep(n, at, np.array(on, dtype=bool)), starts, int(first[0]) if len(first) else n)


# --------------------------------------------------------------------------- 番号の表
PLANS: dict[int, Callable[[World], Switch]] = {29: jm29, 37: jm37}


def plan(w: World, number: int) -> Switch:
    return PLANS[number](w)


__all__ = ["Switch", "plan"]
