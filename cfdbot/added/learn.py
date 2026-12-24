"""30 の手がかりの重みを、機械に学ばせて、月に 1 回選ぶ（docs/jquants_added.md 2.5 の JM-39）。

入力は、どれも、選ぶ日 s の夜に分かる数字を、その日の仲間の中の位置（0〜1）に直したもの。毎年 1 月に、その前の年の 11 月の終わりまでに
選んだ月だけで学び直す。答えに入れる配当は、その 1 月の s までに出た開示だけから作る（後から出た金額で学ばない）。
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from .. import fins_events as F
from ..agents.earnings import GBM_PARAMS
from . import book as B
from . import news as E
from . import payouts as D
from . import picks as K
from . import prices as P
from . import world as W
from .world import ALL, World

ALPHA = 10.0                                # まっすぐな式（リッジ回帰）の、縮める強さ
LEAST = 20                                  # 30 個のうち、これだけそろっている会社が仲間
LEARN, PICK = "2009-06", "2014-01"          # 学ぶ最初の月・数え始める月
CHEAP = ("純資産 ÷ 時価総額", "予想の純利益 ÷ 時価総額", "終わった期の純利益 ÷ 時価総額", "予想の売上 ÷ 時価総額", "予想の配当 ÷ 株価", "予想の営業利益 ÷（時価総額 ＋ 負債）")
STRONG = ("予想の営業利益 ÷ 総資産", "終わった期の純利益 ÷ 純資産", "営業の現金の流れ ÷ 総資産", "（純利益 − 営業の現金の流れ）÷ 総資産", "純資産 ÷ 総資産",
          "予想の配当 ÷ 予想の 1 株利益")
CHANGED = ("3 か月の、純利益の予想の変化率", "3 か月の、配当の予想の変化率", "予想の純利益の、前の期からの伸び", "予想の売上の、前の期からの伸び", "総資産の 1 年の伸び",
           "株の数の 1 年の伸び")
MOVED = ("この 5 営業日の値動き", "この 20 営業日の値動き", "この 60 営業日の値動き", "245〜20 営業日前の値動き", "1 年の高値への近さ", "20 営業日の、昼の間の分",
         "20 営業日の、夜の間の分")
WAVES = ("1 年のふれ", "60 営業日のふれ", "60 営業日の売買代金 ÷ 時価総額", "20 営業日 ÷ 120 営業日の売買代金", "時価総額")
INPUTS = CHEAP + STRONG + CHANGED + MOVED + WAVES


def _news(w: World) -> np.ndarray:
    """発表の表の行ごとの、配当の予想の変化率（JM-10 と同じ前の予想・同じ分割の見方。0 円から上がれば ＋100%）。"""
    t = E.dividend_change(w)
    new, old = t["new"].to_numpy(), t["old"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(old > 0, np.clip(new / old - 1, -1, 1), (new > 0).astype(float))
    near = t["back"].to_numpy() & (np.abs(new - old) <= (W.ROUND + W.TINY) * old)   # 数え方を戻した予想の、丸めの違い
    return np.where(t["known"], np.where(near, 0.0, rate), np.nan)


def night_part(w: World, s: int, days: int = 20, least: int = 15) -> np.ndarray:
    """直近 days 営業日の、前の引けから寄りまでの値動きの合計（least 日以上ある会社だけ）。"""
    a = max(s - days + 1, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return K.total(w.open[a:s + 1] / w.held[a - 1:s] - 1, least)


def near_high(w: World, s: int) -> np.ndarray:
    """終値 ÷ 直近 245 営業日の、いちばん高い終値（値段が 200 日以上ある会社だけ）。"""
    x = w.close[max(s - W.YEAR + 1, 0):s + 1]
    with np.errstate(invalid="ignore"):
        return np.where(np.isfinite(x).sum(axis=0) >= W.YEAR_LEAST, w.held[s] / np.fmax.reduce(x), np.nan)


def inputs(w: World, s: int, news: np.ndarray | None = None) -> np.ndarray:
    """30 個の入力（順位に直す前。入力 × 会社。空は欠け）。news ＝ _news(w)（毎月、作り直さないため）。"""
    v, op = w.company.as_of(s).v, K.earning(w, s)
    amount = lambda days: np.where((w.spell[s] >= 0) & (w.spell[s] <= s - days + 1), w.value[max(s - days + 1, 0):s + 1].sum(axis=0, dtype=float), np.nan)      # 上場から、その日数に満たない会社は、空
    got = {
        "純資産 ÷ 時価総額": K.over(v["eq"], v["cap"]), "予想の純利益 ÷ 時価総額": K.over(v["f_np"], v["cap"]), "終わった期の純利益 ÷ 時価総額": K.over(v["np"], v["cap"]),
        "予想の売上 ÷ 時価総額": K.over(v["f_sales"], v["cap"]), "予想の配当 ÷ 株価": v["div_yield"], "予想の営業利益 ÷（時価総額 ＋ 負債）": K.over(op, v["cap"] + v["debt"]),
        "予想の営業利益 ÷ 総資産": K.over(op, v["ta"]), "終わった期の純利益 ÷ 純資産": K.over(v["np"], v["year_eq"]), "営業の現金の流れ ÷ 総資産": K.over(v["cfo"], v["year_ta"]),
        "（純利益 − 営業の現金の流れ）÷ 総資産": K.over(v["np"] - v["cfo"], v["year_ta"]), "純資産 ÷ 総資産": K.over(v["eq"], v["ta"]),
        "予想の配当 ÷ 予想の 1 株利益": K.over(v["f_div"], v["f_eps"]),
        "3 か月の、純利益の予想の変化率": K.raised(w, s), "3 か月の、配当の予想の変化率": K.summed(w, s, _news(w) if news is None else news),
        "予想の純利益の、前の期からの伸び": growth(v["f_np"], v["np"]), "予想の売上の、前の期からの伸び": growth(v["f_sales"], v["sales"]),
        "総資産の 1 年の伸び": v["g_ta"], "株の数の 1 年の伸び": v["g_shares"],
        "この 5 営業日の値動き": w.change(s - 5, s), "この 20 営業日の値動き": w.change(s - 20, s), "この 60 営業日の値動き": w.change(s - 60, s),
        "245〜20 営業日前の値動き": w.change(s - 245, s - 20), "1 年の高値への近さ": near_high(w, s), "20 営業日の、昼の間の分": K.day_part(w, s),
        "20 営業日の、夜の間の分": night_part(w, s),
        "1 年のふれ": w.spread(s), "60 営業日のふれ": w.spread(s, 60, 50), "60 営業日の売買代金 ÷ 時価総額": K.traded(w, s),
        "20 営業日 ÷ 120 営業日の売買代金": K.over(amount(20), amount(120)), "時価総額": np.where(v["cap"] > 0, v["cap"], np.nan)}
    return np.array([got[name] for name in INPUTS])


def growth(new: np.ndarray, old: np.ndarray) -> np.ndarray:
    """どれだけ増えるか（S-E1 の変化率と同じ数え方: 下の数は、前の数の大きさ。−100%〜＋100%）。"""
    return np.array([F.ratio(a, b) for a, b in zip(new.tolist(), old.tolist(), strict=True)], dtype=float)


def prepared(w: World, s: int, news: np.ndarray | None = None, notes: K.Notes | None = None) -> tuple[np.ndarray, np.ndarray]:
    """s の夜の、仲間（真偽）と、仲間の入力（会社 × 30。仲間の中の位置。空は、まん中の 0.5）。"""
    x, on = inputs(w, s, news), w.target(s + 1, ALL, finance=False)
    pool = on & (np.isfinite(x).sum(axis=0) >= LEAST)
    if notes is not None:
        for name, row in zip(INPUTS, x, strict=True):
            notes.add(name, w.index[s].year, (np.isfinite(row) & on).sum(), on.sum())
    return pool, np.nan_to_num(np.array([W.place(row, pool) for row in x])[:, pool].T, nan=0.5).astype(np.float32)


def lessons(w: World, january: int) -> list[int]:
    """1 月の終わり（行 january）の夜に学ぶ、選ぶ日の並び: 2009 年 6 月から、前の年の 11 月まで。"""
    return [s for s in w.ends(LEARN) if w.month[s] <= w.month[january] - 2]


def answers(w: World, january: int, picks: list[int]) -> list[np.ndarray]:
    """選ぶ日ごとの、次の 1 か月（b の朝から、次の月の b の朝まで）の、会社ごとの値動き。配当は、january までに出た開示だけから。"""
    frame = lambda x: pd.DataFrame(x, index=w.index, columns=w.codes)
    table, _ = D.table(w.company, until=january)
    p = P.build(frame(w.open), frame(w.close), raw=frame(w.company.raw), dividends=table)
    cols, out = np.arange(len(w.codes)), []
    for s in picks:
        b = s + 1
        e = np.minimum(w.first(int(w.month[b]) + 1), p.stop[b])
        out.append(p.grow[e, cols] / p.grow[b] - 1)
    return out


def fit(x: np.ndarray, y: np.ndarray) -> list:
    """学び方は 2 つ: まっすぐな式と、木の集まり。"""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    return [Ridge(alpha=ALPHA).fit(x, y), HistGradientBoostingRegressor(**GBM_PARAMS).fit(x, y)]


def scores(w: World, notes: K.Notes, log: Callable[[str], None] | None = None, since: str = PICK) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """選ぶ日ごとの、仲間と点数（会社ごと。2 つの学び方の、点数の位置の平均）。since ＝ 選び始める月（1 月）。"""
    news, ends = _news(w), w.ends(LEARN)
    ready = {s: prepared(w, s, news, notes if w.month[s] >= W._month(since) else None) for s in ends}
    out, models = {}, None
    for s in w.ends(since):
        if w.index[s].month == 1:
            past = lessons(w, s)
            y = [W.place(move, ready[t][0])[ready[t][0]] for t, move in zip(past, answers(w, s, past), strict=True)]
            models = fit(np.concatenate([ready[t][1] for t in past]), np.concatenate(y))
            if log:
                log(f"  {w.index[s].year} 年: {len(past)} か月・{sum(map(len, y)):,} 件で学んだ")
        pool, x = ready[s]
        guess = np.full((len(models), len(w.codes)), np.nan)
        if pool.any():
            guess[:, pool] = [m.predict(x) for m in models]
        out[s] = pool, W.mean_place(guess, pool)
    return out


def counted(w: World) -> K.Plan:
    """点検のためだけ: 学ばずに、入力ごとの埋まり方と、仲間・選ぶ会社の数を数える（値動きの答えは見ない）。"""
    plan, news = K.Plan(B.Form(1, keep=True)), _news(w)
    for s in w.ends(LEARN):
        pool, _ = prepared(w, s, news, plan.notes)
        plan.rows.append((s, int(w.target(s + 1, ALL, finance=False).sum()), int(pool.sum()), W.share(pool.sum(), 20)))
    return plan


def start(w: World, plan: K.Plan) -> str | None:
    """通しの予行（drill.py）で、選び始める月: 学ぶ会社が 1 つでもある、最初の 1 月（決まりの PICK より早くはしない）。無ければ None。plan ＝ 点検で数えたもの（counted）。"""
    pool = {s: many for s, _, many, _ in plan.rows}
    return next((f"{w.index[s]:%Y-%m}" for s in w.ends(PICK, months=(1,)) if sum(pool.get(t, 0) for t in lessons(w, s))), None)


def jm39(w: World, log: Callable[[str], None] | None = None, since: str = PICK) -> K.Plan:
    """since ＝ 選び始める月。決まりの PICK のほかを渡すのは、通しの予行だけ。"""
    notes = K.Notes()
    got = scores(w, notes, log, since)

    def pick(s: int, held: np.ndarray | None):
        pool, score = got[s]
        return w.target(s + 1, ALL, finance=False), pool, W.sell_line(score, pool, held)
    plan = K.calendar(w, w.ends(since), 1, pick, line=True, keep=True)
    plan.notes = notes
    return plan
