"""組・枠・1 件に同じ額・コスト・くらべる組・でたらめな選び直し（docs/jquants_added.md 1.2・1.6・1.7）。

どの番号も、選び方が作った組（Group）の並びを、ここの同じ数え方に通す。本物の側・くらべる側・でたらめな 300 回は、1 つの表の行として
並べ、買えない会社・続けて持つ会社・売れない日を、どの側でも同じ式で扱う。儲けは月ごとにしか使わないので、値打ちは月の変わり目と、
買う朝・売る朝だけを見る。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .prices import Prices

DRAWS = 300                                 # でたらめに選ぶ回数（1.7）
SIDE = 0.0005                               # 売り買いした額にかかる割合（買い・売りのそれぞれ。往復 0.10%。1.6）
FEW = 10                                    # 最初と最後の月の営業日がこれに満たなければ、となりの月に足す（1.6）
NO_BUY, NO_BUY_POOL = "買えなかった（選んだ側）", "買えなかった（くらべる側）"
GONE_N = "もう値段が付かず、続けて持つ会社に数えなかった"
NO_PRICE_N, LEFT_N, STUCK_N = "売る日に値段が無かった", "そのうち、上場をやめた会社", "売る日に、値幅の下限に張り付いていた"
COUNTS = (NO_BUY, NO_BUY_POOL, GONE_N, NO_PRICE_N, LEFT_N, STUCK_N)


@dataclass(frozen=True)
class Form:
    slots: int = 0                          # 枠の数 K（0 ＝ 発表のたびに買う形。1 件に同じ額）
    ramp: bool = False                      # はじめの、そろわない間は、始まっている枠の数で割る（17・18・19・20・24・28）
    keep: bool = False                      # でたらめな版でも、前の回の組から残す数をそろえる（毎月か 3 か月ごとに選ぶ形）
    side: float = SIDE
    cash: bool = False                      # くらべる相手が現金（34）
    first: pd.Period | None = None          # 数え始める月と、数え終える月（36。無ければ、最初の組の月から、データの終わりまで）
    last: pd.Period | None = None


@dataclass
class Group:
    """同じ日に買った株の集まり。pick・draw・exits・kind・base は、どれも pool と同じ並び。"""

    b: int                                  # 買う朝の行
    e: int                                  # 売る朝の行（データの終わりを超えるなら、行の数）
    pool: np.ndarray                        # くらべる組の会社（列の番号）
    pick: np.ndarray                        # 選んだ会社（真偽。買えない会社を外す前）
    draw: np.ndarray | None = None          # でたらめに選ぶ母集団（真偽。None ＝ pool の全部）
    slot: int = 0
    exits: np.ndarray | None = None         # 会社ごとの売る朝（15 だけ）
    kind: np.ndarray | None = None          # 会社ごとの業種（24 だけ。でたらめに選ぶのは、会社ではなく業種）
    base: np.ndarray | None = None          # くらべる組に入る会社（真偽。None ＝ pool の全部。発表の形だけ）


@dataclass
class Result:
    months: pd.PeriodIndex
    gross: np.ndarray                       # 月ごとの d（コストの前）
    turn: np.ndarray                        # 月ごとの、売り買いした額（全体を 1 として）
    rand: np.ndarray                        # でたらめな版の、月ごとの d（回 × 月。コストの前）
    sides: np.ndarray                       # 選んだ側・くらべる側の、月ごとの値打ちの変化（枠の形だけ）
    unit: float                             # 1 件ぶん（発表の形だけ）
    items: pd.DataFrame                     # 1 件ごと: 買った行・会社・入れたお金・終わりの差・本当に売れた行（同じ枠の次の組でも持つなら、その組の行）
    counts: dict[str, int] = field(default_factory=dict)

    def net(self, side: float = SIDE) -> np.ndarray:
        return self.gross - side * self.turn


class Months:
    """数える月の並びと、行 → 月の番号（はみ出した行・日の足りない月は、となりに寄せる）。"""

    def __init__(self, index: pd.DatetimeIndex, first: int, last: pd.Period | None = None):
        self.of = index.to_period("M").asi8
        self.end = len(index) if last is None else int(np.searchsorted(self.of, last.ordinal, side="right"))
        inside = self.of[first:self.end]
        lo, hi = int(inside[0]), int(inside[-1])
        self.lo = lo + int((inside == lo).sum() < FEW and hi > lo)
        self.hi = hi - int((inside == hi).sum() < FEW and hi > self.lo)
        self.first = first
        self.starts = np.flatnonzero(np.diff(self.of)) + 1
        self.names = pd.PeriodIndex.from_ordinals(np.arange(self.lo, self.hi + 1), freq="M")

    def at(self, rows) -> np.ndarray:
        return np.clip(self.of[np.minimum(rows, self.end - 1)], self.lo, self.hi) - self.lo

    def cuts(self, b: int, e: int, more: Iterable[int] = ()) -> np.ndarray:
        """b から e までの、月の変わり目（と more）で区切った行。"""
        mid = np.union1d(self.starts, np.asarray(list(more), dtype=np.int64))
        return np.concatenate([[b], mid[(mid > b) & (mid < e)], [e]]).astype(np.int64)


def counted(index: pd.DatetimeIndex, groups: list[Group], form: Form) -> Months:
    """その形で数える月の並び。"""
    b = min(g.b for g in groups)
    if form.first is not None:
        b = min(b, int(np.searchsorted(index.to_period("M").asi8, form.first.ordinal)))
    return Months(index, b, form.last)


def holding(p: Prices, b: int, picks: np.ndarray, held: np.ndarray | None) -> np.ndarray:
    """b の朝に、本当に持つ会社。新しく買う会社は、買えなければ外す。前の組から続けて持つ会社は、もう値段の付かないものだけを外す（1.2）。"""
    return picks & (p.can_buy[b] if held is None else np.where(held, p.lives[b], p.can_buy[b]))


def draw(rng: np.random.Generator, draws: int, pool: np.ndarray, number: int, kept: int = 0, before: np.ndarray | None = None) -> np.ndarray:
    """仲間（pool。真偽）から number 社を、draws 回選ぶ。kept 社は、前の回のでたらめな組（before。回 × 全体）から残す（1.7）。"""
    out = np.zeros((draws, len(pool)), dtype=bool)
    cols = np.flatnonzero(pool)
    if number >= len(cols):
        out[:, cols] = True
        return out
    here = before[:, cols] if before is not None else np.zeros((draws, len(cols)), dtype=bool)
    have = here.sum(1)
    stay = np.maximum(np.minimum(kept, have), number - (len(cols) - have))        # 足りなければいる分だけ。前にいなかった仲間が足りなければ、前の組から
    order = np.argsort(rng.random(here.shape, dtype=np.float32) + ~here, axis=1)  # 前の組にいた会社が先。それぞれの中は、でたらめな順
    place = np.arange(number)
    take = np.where(place < stay[:, None], place, have[:, None] + place - stay[:, None])
    out[np.arange(draws)[:, None], cols[np.take_along_axis(order, take, axis=1)]] = True
    return out


def run(p: Prices, groups: list[Group], form: Form, seed: int | None = None, bench: np.ndarray | None = None) -> Result:
    """組の並びから、月ごとの差・売り買いした額・でたらめな版を数える。

    seed ＝ 乱数の種（None なら、でたらめな版は作らない）。bench ＝ くらべる組の代わりに使う、投資信託の朝の値打ち（行の数 ＋ 1）。
    """
    groups = sorted(groups, key=lambda g: (g.b, g.slot))
    if not groups:
        return Result(pd.PeriodIndex([], freq="M"), *(np.zeros(0),) * 2, np.zeros((0, 0)), np.zeros((2, 0)), np.nan, _items([]), dict.fromkeys(COUNTS, 0))
    mon = counted(p.index, groups, form)
    rng = None if seed is None else np.random.default_rng(seed)
    return (_slots if form.slots else _events)(p, groups, form, mon, rng, bench)


def _items(rows: list[tuple]) -> pd.DataFrame:
    cols = ["b", "company", "money", "excess", "until"]
    if not rows:
        return pd.DataFrame(columns=cols).astype({"b": int, "company": int, "money": float, "excess": float, "until": int})
    return pd.DataFrame({c: np.concatenate(v) for c, v in zip(cols, zip(*rows, strict=True), strict=True)})


def _until(p: Prices, b: int, e: int, cols: np.ndarray) -> np.ndarray:
    """b の朝に買った会社を、e の朝に売ろうとして、本当に売れた行（値段が無ければ、次に付いた行。データの終わりなら、行の数）。"""
    return np.minimum(p.sell_at[e, cols] if e < len(p.index) else e, p.stop[b, cols])


def _marks(p: Prices, b: int, e: int, rows: np.ndarray, cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """b の朝に買った会社の、rows の朝の値打ち（買った朝 ＝ 1）と、e の朝に売ったときの値打ち（1.5「売れなかった株」）。"""
    stop, base = p.stop[b, cols], p.grow[b, cols]                                 # stop ＝ 同じコードを、別の会社が使い始める行
    v = p.grow[np.minimum(rows[:, None], stop), cols] / base
    sold = p.grow[_until(p, b, e, cols), cols] / base if e < len(p.index) else v[-1]
    return v, sold


def _count_sales(p: Prices, e: int, cols: np.ndarray, counts: dict[str, int]) -> None:
    """e の朝に売ろうとした会社のうち、その朝に売れなかった数（わけごと）。"""
    counts[NO_PRICE_N] += int((~p.priced[e, cols]).sum())
    counts[LEFT_N] += int((~p.lives[e, cols]).sum())                              # この先 60 営業日、値段が付かない
    counts[STUCK_N] += int((p.priced[e, cols] & (p.sell_at[e, cols] != e)).sum())


# --------------------------------------------------------------------------- 枠の形
def _slots(p: Prices, groups: list[Group], form: Form, mon: Months, rng, bench) -> Result:
    n, m, draws = len(p.index), len(p.codes), 0 if rng is None else DRAWS
    acc, turn = np.zeros((2 + draws, len(mon.names))), np.zeros(len(mon.names))   # 行 ＝ 選んだ側・くらべる側・でたらめな版
    counts, items = dict.fromkeys(COUNTS, 0), []
    begun = np.sort([min(g.b for g in groups if g.slot == k) for k in {g.slot for g in groups}])
    weight = lambda rows: 1 / (np.searchsorted(begun, rows, side="right") if form.ramp else np.full(np.shape(rows), form.slots))
    kinds = 1 + max((int(g.kind.max()) for g in groups if g.kind is not None and len(g.kind)), default=0)
    still: dict[int, tuple[Group, np.ndarray]] = {}                               # 枠ごとの、今の組と、持っている会社（行 × 会社）
    last: tuple[Group, np.ndarray, np.ndarray] | None = None                      # 1 つ前に始めた組と、持った会社・選んだ業種

    def close(slot: int, new: np.ndarray | None) -> None:
        """枠の組を閉じて、月ごとの差と、売り買いした額を足す。new ＝ 同じ朝に、同じ枠で始まる組が持つ会社（無ければ None）。"""
        g, have = still.pop(slot)
        cols, e = g.pool, min(g.e, n)
        rows = mon.cuts(g.b, e, begun if form.ramp else ())
        v, sold = _marks(p, g.b, e, rows, cols)
        side = have[:, cols].astype(float)
        stay = side * new[:, cols] if new is not None else np.zeros_like(side)    # 次の組でも続けて持つ会社は、売らない
        many = np.maximum(side.sum(1), 1)
        mean = side @ v.T
        mean[:, -1] = (side - stay) @ sold + stay @ v[-1]
        mean = np.where(side.any(1)[:, None], mean / many[:, None], 1.0)
        if bench is not None:
            mean[1] = bench[rows] / bench[g.b]
        np.add.at(acc.T, mon.at(rows[:-1]), (np.diff(mean, axis=1) * weight(rows[:-1])).T)
        end = np.where(stay[0] > 0, v[-1], sold)                                  # 選んだ側の会社の、終わりの値打ち
        mine = np.flatnonzero(side[0])
        until = np.where(stay[0] > 0, e, _until(p, g.b, e, cols))
        items.append((np.full(len(mine), g.b), cols[mine], np.full(len(mine), weight(g.b) / many[0]), end[mine] - mean[1, -1], until[mine]))
        if e == n:
            return                                                                # データの終わりで途中の組は、まだ売っていない
        out = cols[(side[0] > 0) & (stay[0] == 0)]
        _count_sales(p, e, out, counts)
        before, after = np.zeros(m), np.zeros(m)
        before[cols] = end * side[0] / many[0]
        if new is not None:
            after = new[0] / max(new[0].sum(), 1)
        turn[mon.at(e)] += weight(e) * np.abs(after - before).sum()               # 両方の組にいる会社は、差の分だけ

    def picks_of(g: Group) -> tuple[np.ndarray, np.ndarray | None]:
        """選んだ側・くらべる側・でたらめな版が、持とうとする会社（行 × 会社）と、選んだ業種（24 だけ）。"""
        want = np.zeros((2 + draws, m), dtype=bool)
        want[0, g.pool[g.pick]], want[1, g.pool] = True, True
        if not draws:
            return want, None
        near = form.keep and last is not None and (last[0].e == g.b if form.slots == 1 else mon.of[last[0].b] == mon.of[g.b] - 1)  # 前の回があるか
        if g.kind is None:
            want[2:] = draw(rng, draws, want[1], int(want[0].sum()), int((last[1][0] & want[0]).sum()) if near else 0, last[1][2:] if near else None)
            return want, None
        chosen, here = np.zeros((1 + draws, kinds), dtype=bool), np.zeros(kinds, dtype=bool)                                       # 会社ではなく、業種を選ぶ
        chosen[0, g.kind[g.pick]], here[g.kind] = True, True
        chosen[1:] = draw(rng, draws, here, int(chosen[0].sum()), int((last[2][0] & chosen[0]).sum()) if near else 0, last[2][1:] if near else None)
        want[2:, g.pool] = chosen[1:][:, g.kind]
        return want, chosen

    for g in groups:
        want, chosen = picks_of(g)
        joined = g.slot in still and still[g.slot][0].e == g.b
        held = still[g.slot][1] if joined else None
        have = holding(p, g.b, want, held)
        missed = want & ~have & (True if held is None else ~held)                 # 新しく買おうとして、買えなかった会社
        counts[NO_BUY] += int(missed[0].sum())
        counts[NO_BUY_POOL] += int(missed[1].sum())
        counts[GONE_N] += int((want[0] & held[0] & ~have[0]).sum()) if joined else 0
        if g.slot in still:
            close(g.slot, have if joined else None)
        if not joined and have[0].any():
            turn[mon.at(g.b)] += weight(g.b)
        still[g.slot], last = (g, have), (g, have, chosen)
    for slot in list(still):
        close(slot, None)
    return Result(mon.names, acc[0] - acc[1], turn, acc[2:] - acc[1], acc[:2].copy(), np.nan, _items(items), counts)


# --------------------------------------------------------------------------- 発表のたびに買う形（1 件に同じ額）
def _events(p: Prices, groups: list[Group], form: Form, mon: Months, rng, bench) -> Result:
    n, draws = len(p.index), 0 if rng is None or form.cash else DRAWS
    acc, turn = np.zeros((1 + draws, len(mon.names))), np.zeros(len(mon.names))
    counts, items, held = dict.fromkeys(COUNTS, 0), [], np.zeros(n)
    for g in groups:
        cols, ok = g.pool, p.can_buy[g.b, g.pool]
        able, whole = (np.ones(len(cols), dtype=bool) if x is None else x for x in (g.draw, g.base))
        want = np.zeros((1 + draws, len(cols)), dtype=bool)
        want[0] = g.pick
        if draws:
            want[1:] = draw(rng, draws, able, int(g.pick.sum()))
        have = want & ok
        counts[NO_BUY] += int((g.pick & ~ok).sum())
        counts[NO_BUY_POOL] += int((whole & ~ok).sum())
        ends = np.minimum(np.full(len(cols), g.e) if g.exits is None else g.exits, n)
        for e in np.unique(ends[have.any(0)]):
            who = have.any(0) & (ends == e)                                       # この朝に売る会社（本物・でたらめな版のどれかで持つもの）
            rows = mon.cuts(g.b, e)
            v, sold = _marks(p, g.b, e, rows, cols)
            v[-1] = sold
            base = np.ones(len(rows)) if form.cash else bench[rows] / bench[g.b] if bench is not None else v[:, whole & ok].mean(1)
            over = v[:, who] - base[:, None]
            np.add.at(acc.T, mon.at(rows[:-1]), np.diff(over, axis=0) @ have[:, who].T.astype(float))
            mine = np.flatnonzero(have[0, who])
            if not len(mine):
                continue
            held[g.b:e] += len(mine)
            items.append((np.full(len(mine), g.b), cols[who][mine], np.ones(len(mine)), over[-1, mine], _until(p, g.b, e, cols[who][mine])))
            turn[mon.at(g.b)] += len(mine)
            if e < n:
                out = cols[who][mine]
                turn[mon.at(e)] += v[-1, who][mine].sum()
                _count_sales(p, e, out, counts)
    many = held[mon.first:mon.end].mean()                                         # 数え始めてからの全部の日の、同時に持つ件数の平均
    unit = 1 / many if many > 0 else 0.0
    each = _items(items)
    each["money"] *= unit
    gross = acc[0] * unit
    rand = acc[1:] * unit
    if form.cash and rng is not None:                                             # くらべる相手が現金なら、月ごとの符号を、でたらめに入れ替える
        rand = gross * rng.choice([-1.0, 1.0], size=(DRAWS, len(gross)))
    return Result(mon.names, gross, turn * unit, rand, np.zeros((2, len(gross))), unit, each, counts)


# --------------------------------------------------------------------------- 投資信託か、現金か（29・37）
def timing(index: pd.DatetimeIndex, fund: np.ndarray, hold: np.ndarray, first: int, changes: np.ndarray | None = None, seed: int | None = None) -> Result:
    """投資信託を持つ日（hold）と待つ日を決める形の、ずっと持ち続ける形との差。

    fund ＝ 投資信託の、朝の値打ち（行の数 ＋ 1）。changes ＝ 週ごとの、決め直した後の、最初の朝の行（でたらめな版は、持つ・待つの並びを、週の数でずらす）。
    """
    n, mon = len(index), Months(index, first)
    move, days = fund[1:] / fund[:-1] - 1, np.arange(first, n)
    by_month = lambda x: np.bincount(mon.at(days), weights=x[first:n], minlength=len(mon.names))
    gross = by_month(np.where(hold, 0.0, -move))
    flips = np.zeros(n)
    flips[first + 1:] = hold[first + 1:] != hold[first:-1]
    flips[first] = not hold[first]                                                # 始めの日に現金なら、持ち続ける形から、手放したと数える
    rand = np.zeros((0, len(mon.names)))
    if seed is not None:
        rng = np.random.default_rng(seed)
        cuts = np.union1d([first], changes[changes >= first]).astype(np.int64)
        on, width = hold[cuts], np.diff(np.append(cuts, n))
        rand = np.zeros((DRAWS, len(mon.names)))
        for i, k in enumerate(rng.integers(1, len(cuts), DRAWS)):
            moved = np.concatenate([np.zeros(first, dtype=bool), np.repeat(np.roll(on, k), width)])
            rand[i] = by_month(np.where(moved, 0.0, -move))
    return Result(mon.names, gross, by_month(flips), rand, np.zeros((2, len(gross))), np.nan, _items([]), dict.fromkeys(COUNTS, 0))
