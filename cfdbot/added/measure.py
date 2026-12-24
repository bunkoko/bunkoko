"""番号ごとの、本物の成績と、参考の列（docs/jquants_added.md 1.6〜1.9・2 章の「参考の列を足す」）。

動かすのは、1 回だけの計算（study.py）だけ。参考の列は、どれも、判定しない・ここから良いものを選んで作り直さない。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import book as B
from . import judge as Q
from . import news, news_extra, picks, picks_extra
from .funds import Switch
from .judge import t_value
from .picks import Plan
from .prices import Prices
from .ready import FUND, VARIANTS, Fund, Ready
from .world import ALL, World

SEED = 20261224                             # でたらめに選ぶ 300 回の、乱数の種（番号を足す。番号ごとに別の並びにするため）
COSTLY, INDEX = "コストを往復 0.5% にした版（5 は 3%）", "ふつうの指数の投資信託（1306）との差"
BEFORE, AFTER = "2024-10 まで", "2024-11 から"
LATER = pd.Period("2024-11", "M")           # 引けが 15:30 になった最初の月
NO_INDEX, NO_LAST = (29, 34, 37), (34,)     # 1306 との差を出さない番号・上場をやめる前の 5 日を除く版を出さない番号（1.9 の 2・6）
MARKET, MIXED = "市場の動きを除いた残り", "JM-38 との差（同じ月だけ）"
KEYS = {INDEX: "index", **{words: name for name, words in VARIANTS.items()}}      # 数え直した参考の列 → 月ごとの数字を残すときの名前（40 が、束ねるときに使う）
Log = Callable[[str], None]


def side(number: int) -> float:
    """コスト（売り買いした額の、片道）。5 だけは、往復 1.5%（1.6）。"""
    return 0.0075 if number == 5 else B.SIDE


def wide(number: int) -> float:
    """参考の列の、高いほうのコスト（1.9 の 1）。"""
    return 0.015 if number == 5 else 0.0025


@dataclass
class Got:
    """1 つの番号の、計算の結果。"""

    number: int
    plan: Plan | Switch | None              # 40 には無い（ほかの番号の数字を、束ねるだけ）
    result: B.Result
    judged: dict
    lines: dict[str, pd.Series | None] = field(default_factory=dict)              # 数え直した参考の列の、月ごとの d（KEYS。作れないものは None）
    common: dict[str, dict | None] = field(default_factory=dict)                  # どの番号にも付ける、参考の列（1.9）
    own: dict[str, dict | None] = field(default_factory=dict)                     # 番号ごとの、参考の列（2 章）
    more: dict = field(default_factory=dict)                                      # 番号ごとの、ほかの数字
    big: dict | None = None                                                       # 上位 1% の件（1.9 の 10）
    overs: int = 0                                                                # 持っている間に ±30% を超えた数

    @property
    def net(self) -> pd.Series:
        """月ごとの d（コストの後）。"""
        return pd.Series(self.result.net(side(self.number)), index=self.result.months)


# --------------------------------------------------------------------------- 1 行の数字
def counted(number: int, net: pd.Series) -> pd.Series:
    """月ごとの差の並びを、判定で数える形にする（21 は、12 月〜次の 11 月の 1 回分を、1 つにまとめる）。数字の無い月は、除く。"""
    net = net.dropna()
    if number != 21 or not len(net):
        return net
    months, (x,) = Q.yearly(pd.PeriodIndex(net.index), net.to_numpy())
    return pd.Series(x, index=months)


def _stat(number: int, x: pd.Series) -> dict | None:
    """判定で数える形（counted）にした並びの、1 年の平均と t 値。1 つも無ければ None。"""
    return {"year": float(x.mean() * (1 if number == 21 else 12)), "t": t_value(x.to_numpy()), "n": len(x), "start": str(x.index[0])} if len(x) else None


def stat(number: int, net: pd.Series | None) -> dict | None:
    """月ごとの差の並びの、1 年の平均と t 値。"""
    return None if net is None else _stat(number, counted(number, net))


def judged(number: int, x: B.Result, least: int | None = None) -> dict:
    """1 回目としての判定。least ＝ 判定に要る月の数（21 は、回の数）。決まりの数（1.8）のほかを渡すのは、通しの予行（drill.py）だけ。"""
    rows = x.net(side(number)), x.gross, x.rand
    if number == 21:
        months, rows = Q.yearly(x.months, *rows)
        return Q.judge(months, *rows, least=least or Q.LEAST_YEARS, times=1)
    return Q.judge(x.months, *rows, least=least or Q.LEAST)


def references(number: int, x: B.Result, lines: dict[str, pd.Series | None]) -> dict[str, dict | None]:
    """どの番号にも付ける、参考の列（1.9 の 1・2・4・5・6・7・9）。lines ＝ 数え直した版の、月ごとの d。"""
    net = counted(number, pd.Series(x.net(side(number)), index=x.months))         # 前と後は、1 回にまとめてから分ける（21 は、12 月〜次の 11 月が 1 回。途中で切らない）
    return {COSTLY: stat(number, pd.Series(x.net(wide(number)), index=x.months)), INDEX: stat(number, lines[INDEX]),
            BEFORE: _stat(number, net[net.index < LATER]), AFTER: _stat(number, net[net.index >= LATER]), **{words: stat(number, lines[words]) for words in VARIANTS.values()}}


def years(got: Got) -> pd.Series:
    """年ごとの差の合計（1.9 の 8）。21 は、1 回（12 月〜次の 11 月）を、その 1 月の年に。"""
    x = counted(got.number, got.net)
    return x.groupby(x.index.year).sum()


def big(x: np.ndarray, draws: int = 200) -> dict:
    """上位 1%（件数 × 0.01 を四捨五入。最低 1 件）が、儲けの合計に占める割合（top。low は下位 1%）。

    ruler ＝ 同じ件数・同じ平均・同じばらつきで、かたよりの無い散らばり方をした数字での、上位 1% の割合の見当。合計が 0 以下なら出さない。
    """
    n, k, total = len(x), max(1, (len(x) + 50) // 100), float(np.sum(x))
    if n < 2 or total <= 0:
        return {"n": n, "k": k} | dict.fromkeys(("top", "low", "ruler"), float("nan"))
    line = np.sort(x)
    fake = np.sort(np.random.default_rng(SEED).normal(x.mean(), x.std(ddof=1), (draws, n)), axis=1)[:, n - k:].sum(axis=1).mean()
    return {"n": n, "k": k, "top": float(line[n - k:].sum() / total), "low": float(line[:k].sum() / total), "ruler": float(fake / total)}


def overs(p: Prices, items: pd.DataFrame) -> int:
    """本当に持った会社を、買った朝から売れた朝まで持っている間に、昼か夜の分が ±30% を超えた数。"""
    total = np.vstack([np.zeros((1, p.over.shape[1]), dtype=np.int32), np.cumsum(p.over, axis=0, dtype=np.int32)])
    b, j, until = (items[k].to_numpy(dtype=np.int64) for k in ("b", "company", "until"))
    return int((total[until, j] - total[b, j]).sum())


# --------------------------------------------------------------------------- 番号ごとの、ほかの数字
def fall(x: np.ndarray) -> float:
    """月ごとの動きを掛け合わせた線の、いちばん深い下げ（月の終わりどうしで見る）。"""
    line = np.append(1.0, np.cumprod(1 + x))
    return float((line / np.maximum.accumulate(line) - 1).min())


def market(w: World, first: int) -> pd.Series:
    """市場の月の動き（JM-34 の参考の ③）: 大きい会社も入れた対象の会社を、月の最初の営業日の朝に同じ金額ずつ買って、次の月の最初の営業日の朝まで。

    first ＝ JM-34 の最初の組を買った行。ここから始めるので、月の途中からの分も、日の足りない月を足した分も、d と同じ日だけになる。
    """
    groups, b = [], first
    while b < len(w.index):
        pool, e = np.flatnonzero(w.target(b, ALL)), w.first(int(w.month[b]) + 1)
        groups.append(B.Group(b=b, e=e, pool=pool, pick=np.ones(len(pool), dtype=bool)))
        b = e
    x = B.run(w.prices, groups, B.Form(1))
    return pd.Series(x.sides[1], index=x.months)


def remainder(d: pd.Series, m: pd.Series) -> dict:
    """d を、市場の動き m に、まっすぐな線で当てはめて、市場が動かなかった月の分（1 年に直す）と、その t 値。slope ＝ 市場が 1 動いたときの d の動き。"""
    x, y = np.column_stack([np.ones(len(d)), m.reindex(d.index).to_numpy()]), d.to_numpy()
    inside = np.linalg.inv(x.T @ x)
    a, slope = inside @ x.T @ y
    left = y - x @ [a, slope]
    return {"year": float(a * 12), "t": float(a / np.sqrt(left @ left / (len(y) - 2) * inside[0, 0])), "slope": float(slope)}


def _more(w: World, got: Got, others: dict[int, pd.Series]) -> dict:
    if got.number == 22:
        out = {}
        for label, x in zip(("選んだ側", "くらべる組"), got.result.sides, strict=True):
            out |= {f"{label}の、1 年のふれ": float(np.std(x, ddof=1) * np.sqrt(12)), f"{label}の、いちばん深い下げ": fall(x)}
        return out
    if got.number == 34 and len(got.net) > 2:
        return {MARKET: remainder(got.net, market(w, min(g.b for g in got.plan.groups)))}
    if got.number == 39 and 38 in others:
        return {MIXED: stat(39, (got.net - others[38]).dropna())}
    return {}


# --------------------------------------------------------------------------- 全部
def measure(r: Ready, plans: dict[int, Plan | Switch], funds: dict[str, Fund], before: dict[int, pd.Series] | None = None, log: Log | None = None,
            least: int | None = None) -> dict[int, Got]:
    """plans の番号の全部を計算する。funds ＝ 投資信託の値打ち（1306 は、いつも要る）・before ＝ 前の回に計算した番号の、月ごとの d（39 を、38 とくらべるため）。

    値打ちの表は大きいので、参考の列は、表を 1 つずつ作り、全部の番号を数えてから捨てる。
    """
    w, out = r.w, {}

    def timed(plan: Switch, line: np.ndarray, seed: int | None = None) -> B.Result:
        return B.timing(w.index, line, plan.hold, plan.first, plan.changes, seed)

    def redo(number: int, plan: Plan, p: Prices, **kw) -> pd.Series | None:
        """数え方や組を替えて、もう一度数えた、月ごとの d（コストの後）。"""
        if not plan.groups:
            return None
        x = B.run(p, plan.groups, plan.form, **kw)
        return pd.Series(x.net(side(number)), index=x.months)

    def other(n: int, name: str, p: Prices | None) -> pd.Series | None:
        """参考の列（VARIANTS の 1 つ）。投資信託を持つ・待つ形には、引けの値段の版だけがある。"""
        if isinstance(plans[n], Switch):
            x = timed(plans[n], funds[plans[n].ticker].evening) if name == "close" else None
            return x and pd.Series(x.net(side(n)), index=x.months)
        return None if p is None or (name == "last" and n in NO_LAST) else redo(n, plans[n], p)
    for n in sorted(plans):
        plan, seed = plans[n], SEED + n
        fund = isinstance(plan, Switch)
        x = timed(plan, funds[plan.ticker].morning, seed) if fund else B.run(w.prices, plan.groups, plan.form, seed=seed)
        got = out[n] = Got(n, plan, x, judged(n, x, least))
        if got.judged["verdict"] == Q.SHORT:                                      # 月が足りない番号は、成績を 1 つも出さない（1.8）
            continue
        got.lines[INDEX] = None if n in NO_INDEX else redo(n, plan, w.prices, bench=funds[FUND].morning)
        if fund:
            continue
        got.overs = overs(w.prices, x.items)
        part = next((m for m in (picks, picks_extra, news, news_extra) if n in m.REFS), None)
        got.own = {label: stat(n, redo(n, changed, w.prices)) for label, changed in part.refs(w, n, plan).items()} if part else {}
        if not plan.form.slots or n == 16:                                        # 発表のたびに買う形の全部と 16（1.9 の 10）
            got.big = big((x.items["money"] * x.items["excess"]).to_numpy(dtype=float))
        got.more = _more(w, got, (before or {}) | {k: v.net for k, v in out.items()})
        if log:
            log(f"  JM-{n} を数えた")
    shown = [n for n in out if out[n].judged["verdict"] != Q.SHORT]
    for name, words in VARIANTS.items():
        p = None if not shown or (name == "paid" and r.paid is None) else r.variant(name)
        for n in shown:
            out[n].lines[words] = other(n, name, p)
        if log:
            log(f"  参考の列（{words}）を数えた")
    for n in shown:
        out[n].common = references(n, out[n].result, out[n].lines)
    return out
