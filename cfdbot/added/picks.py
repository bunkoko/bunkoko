"""暦のとおりに選ぶ番号（1〜3・7〜9・16〜24・35・38）の選び方（docs/jquants_added.md 2 章）。

番号ごとに、選ぶ日 s の夜に分かることだけから、組（book.Group）の並びを作る。儲けは数えない（book.run に渡すのは、判定の所）。
発表の後に買う番号は news.py、機械に学ばせる 39 は learn.py。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from . import book as B
from . import company as C
from . import payouts as D
from . import world as W
from .judge import ROUNDS
from .world import ALL, SMALL, World

POOL, LEAST = 100, 20                       # 仲間・選ばれる会社がこれに満たない日は、組を作らない（2 章の頭。16 と 35 の選ばれる会社は 10 社）
SLOW = dict(slots=3, ramp=True, keep=True)  # 毎月始めて、3 か月持つ形
NEAR_N = "数え方を戻した予想が、実績より少ないが、丸めの違い（2% 以内）とみなした"            # JM-3（1.4）


class Notes:
    """点検に出す数。言葉ごと・年ごとに、当てはまった数と、そのもとの数（割合で見ないものは 0）。"""

    def __init__(self) -> None:
        self.got: dict[str, dict[int, list[int]]] = {}

    def add(self, label: str, year: int, n: int = 1, of: int = 0) -> None:
        cell = self.got.setdefault(label, {}).setdefault(int(year), [0, 0])
        cell[0] += int(n)
        cell[1] += int(of)


@dataclass
class Plan:
    form: B.Form
    groups: list[B.Group] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    notes: Notes = field(default_factory=Notes)

    @property
    def sizes(self) -> pd.DataFrame:
        """選んだ日ごとの、対象・仲間・選んだ会社の数（組を作らなかった日も）。"""
        return pd.DataFrame(self.rows, columns=["s", "target", "pool", "pick"])


def over(a, b) -> np.ndarray:
    """a ÷ b。割る数が 0 以下なら、空（2 章の頭）。"""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.asarray(b) > 0, a / np.asarray(b, dtype=float), np.nan)


# --------------------------------------------------------------------------- 組の並べ方
Pick = Callable[[int, np.ndarray | None], tuple[np.ndarray, np.ndarray, np.ndarray]]


def calendar(w: World, ends: list[int], hold: int, pick: Pick, line: bool = False, least: int = LEAST, kind: Callable[[int], np.ndarray] | None = None,
             **form) -> Plan:
    """選ぶ日の並びから、組を作る。pick(s, 前から持っている会社) → 対象・仲間・選んだ会社（どれも真偽）。hold ＝ 持つ月の数。

    line ＝ 売る線を使う（前の組で本当に持った会社を、pick に渡す）。kind ＝ でたらめに選ぶ単位（24 の業種）。
    """
    plan = Plan(B.Form(**{"slots": 1} | form))
    held, until = None, None
    for s in ends:
        b, month = s + 1, int(w.month[s + 1])
        held = held if until == b else None                                       # すぐ前の組が、この朝まで続いているときだけ
        target, pool, chosen = pick(s, held)
        plan.rows.append((s, int(target.sum()), int(pool.sum()), int(chosen.sum())))
        if pool.sum() < POOL or chosen.sum() < least:
            continue
        cols = np.flatnonzero(pool)
        g = B.Group(b=b, e=w.first(month + hold), pool=cols, pick=chosen[cols], slot=month % plan.form.slots, kind=None if kind is None else kind(s)[cols])
        plan.groups.append(g)
        if line:
            held, until = B.holding(w.prices, b, chosen, held), g.e
    return plan


def ranked(w: World, size: str, score: Callable[[int], np.ndarray], percent: int = 20, low: bool = False, drop: bool = False, line: bool = False,
           **target) -> Pick:
    """点数（会社ごと。無ければ欠け）の高い（low なら低い）ほうの percent % を選ぶ形。drop ＝ その会社を外して、残りを全部。line ＝ 売る線。"""
    def pick(s: int, held: np.ndarray | None):
        on = w.target(s + 1, size, **target)
        x = score(s)
        pool = on & ~np.isnan(x)
        if line:
            return on, pool, W.sell_line(-x if low else x, pool, held, percent)
        best = W.top(x, pool, W.share(pool.sum(), percent), low)
        return on, pool, pool & ~best if drop else best
    return pick


def without(plan: Plan, w: World, drop: Callable[[int, np.ndarray], np.ndarray], since: int = 0, least: int = LEAST) -> Plan:
    """参考の列: 選んだ会社から、drop(s, 仲間) の会社を外した版（since より前の s の組は、作らない）。"""
    out = Plan(plan.form)
    for g in plan.groups:
        pool = W.mask(g.pool, len(w.codes))
        chosen = g.pick & ~drop(g.b - 1, pool)[g.pool]
        if g.b - 1 >= since and chosen.sum() >= least:
            out.groups.append(replace(g, pick=chosen))
    return out


def june(w: World, year: int) -> list[int]:
    return w.ends(f"{year}-06", months=(6,))


# --------------------------------------------------------------------------- 安い会社・中身の良い会社
def cheap_marks(w: World, s: int) -> np.ndarray:
    """安さの 3 つの印: 純資産 ÷ 時価総額・予想の純利益 ÷ 時価総額・予想の配当 ÷ 株価。"""
    v = w.company.as_of(s).v
    return np.array([over(v["eq"], v["cap"]), over(v["f_np"], v["cap"]), v["div_yield"]])


def earning(w: World, s: int) -> np.ndarray:
    """予想の営業利益。空なら、終わった期の実績（JM-2）。"""
    v = w.company.as_of(s).v
    return np.where(np.isfinite(v["f_op"]), v["f_op"], v["op"])


def jm1(w: World) -> Plan:
    def pick(s, held):
        on, marks = w.target(s + 1, SMALL), cheap_marks(w, s)
        pool = on & (np.isfinite(marks).sum(axis=0) >= 2)
        return on, pool, W.top(W.mean_place(marks, pool), pool, W.share(pool.sum(), 20))
    return calendar(w, june(w, 2009), 12, pick)


def jm1_refs(w: World, plan: Plan) -> dict[str, Plan]:
    def drop(s, pool):
        v = w.company.as_of(s).v
        grown = pool & np.isfinite(v["g_ta"])
        return (v["g_shares"] >= 0.05) | W.top(v["g_ta"], grown, W.share(grown.sum(), 20))
    return {"株の数を 5% 以上増やした会社と、総資産の伸びが上位 20% の会社を外した版（2010 年 6 月の組から）": without(plan, w, drop, since=w.last("2010-06"))}


def jm2(w: World) -> Plan:
    def pick(s, held):
        v, op = w.company.as_of(s).v, earning(w, s)
        on, marks = w.target(s + 1, ALL, finance=False), np.array([over(op, v["cap"] + v["debt"]), over(op, v["ta"])])
        pool = on & np.isfinite(marks).all(axis=0)
        return on, pool, W.top(W.mean_place(marks, pool), pool, W.share(pool.sum(), 10))
    return calendar(w, june(w, 2009), 12, pick)


def cut(w: World, s: int) -> tuple[np.ndarray, np.ndarray]:
    """配当を減らした会社（JM-3）: 今期の予想・この 3 期の実績のどれかが、その前の期の実績より少ない。くらべられない期は、数えない。

    2 つ目は、数え方を戻した予想が実績より少ないが、丸めの違い（2% 以内）とみなした会社（1.4）。
    """
    k, d, cols = w.company.as_of(s), w.company.docs, np.arange(len(w.codes), dtype=np.int64)
    row = lambda days: C.rows_of(w.index, days)
    split = lambda start, end: w.company.splits.between(cols, row(start - 1), end)[1] > 0
    year = [k.at[f"year{n}"] for n in range(4)]
    paid, mixed = [d["div"][i] for i in year], [split(d["fy_start"][i], row(d["fy_end"][i])) for i in year]
    start = np.nan_to_num(k.v["fy_start"], nan=C.NEVER).astype(np.int64)
    now, back = k.v["div_now"], k.v["div_note"] == 2                              # 2 ＝ これからの分割・併合を、割って戻した予想
    less = (now < paid[0]) & ~mixed[0] & ~split(start, np.full(len(cols), s))
    out = less & (now < paid[0] * np.where(back, 1 - W.ROUND - W.TINY, 1))
    near = less & ~out
    for a, b in ((0, 1), (1, 2), (2, 3)):
        out |= (paid[a] < paid[b]) & ~mixed[a] & ~mixed[b]
    return out, near


def jm3(w: World) -> Plan:
    notes = Notes()

    def pick(s, held):
        x = w.company.as_of(s).v["div_yield"]
        on = w.target(s + 1, ALL, median=1e8)
        pool = on & (x < D.TOO_BIG)
        high, (less, near) = W.top(x, pool, W.share(pool.sum(), 20)), cut(w, s)
        notes.add(NEAR_N, w.index[s].year, (high & near).sum())
        return on, pool, high & ~less
    plan = calendar(w, june(w, 2009), 12, pick)
    plan.notes = notes
    return plan


def jm7(w: World) -> Plan:
    def score(s):
        v = w.company.as_of(s).v
        return over(v["np"] - v["cfo"], v["year_ta"])
    return calendar(w, june(w, 2009), 12, ranked(w, SMALL, score, drop=True, finance=False))


def jm8(w: World) -> Plan:
    def pick(s, held):
        v = w.company.as_of(s).v
        on = w.target(s + 1, SMALL, finance=False)
        pool = on & np.isfinite(v["g_ta"])
        return on, pool, pool & ~W.top(v["g_ta"], pool, W.share(pool.sum(), 20)) & ~(v["g_shares"] >= 0.05)
    return calendar(w, june(w, 2010), 12, pick)


def distance(w: World, s: int) -> np.ndarray:
    """つぶれるまでの遠さ（JM-9）。負債が 0 以下なら、いちばん遠い。"""
    v = w.company.as_of(s).v
    e, f, wave = v["cap"], v["debt"], w.spread(s) * np.sqrt(W.YEAR)
    with np.errstate(divide="ignore", invalid="ignore"):
        mixed = (wave * e + (0.05 + 0.25 * wave) * f) / (e + f)
        far = (np.log((e + f) / f) - mixed ** 2 / 2) / mixed
    return np.where(~((e > 0) & np.isfinite(f) & np.isfinite(wave)), np.nan, np.where(f <= 0, np.inf, far))


def jm9(w: World) -> Plan:
    pick = ranked(w, SMALL, lambda s: distance(w, s), low=True, drop=True, finance=False)
    return calendar(w, w.ends("2009-05", months=(2, 5, 8, 11)), 3, pick, keep=True)


# --------------------------------------------------------------------------- 暦
def rights_row(w: World, month: int) -> int:
    """その月の、権利の日 L（その日の引けに持っていれば、権利が取れる最後の日）の行。"""
    end = np.array([(pd.Period(ordinal=month, freq="M").to_timestamp(how="end").normalize() - pd.Timestamp(0)).days])
    return int(D.ex_rows(w.index, end)[0]) - 1


def jm16(w: World) -> Plan:
    plan, docs = Plan(B.Form(3)), w.company.docs
    for m in range(pd.Period("2010-03", "M").ordinal, int(w.month[-1]) + 1):
        e, last = rights_row(w, m), rights_row(w, m - 12)
        b = e - 59
        if e >= len(w.index) or last < 20:                                        # L がデータの後・1 年前の 20 営業日がそろわない
            continue
        middle = np.median(w.volume[last - 20:last], axis=0)
        mark = (middle > 0) & (w.volume[last] >= 5 * middle) & (w.spell[b - 1] >= 0) & (w.spell[b - 1] <= last - 20)
        pool = w.target(b, ALL)
        chosen = pool & mark
        plan.rows.append((b - 1, int(pool.sum()), int(pool.sum()), int(chosen.sum())))
        ok = pool.sum() >= POOL and chosen.sum() >= 10
        year = pd.Period(ordinal=m, freq="M")
        plan.notes.add(f"{year.month} 月の権利の印", year.year, chosen.sum())
        told = docs["j"][(docs["row"] == last) | (docs["row"] == last - 1)]       # 大商いが、決算のせいかもしれないもの（見るだけ）
        plan.notes.add("印のうち、1 年前の権利の日か、その前の日に、決算か予想の修正が出ていた", year.year, chosen[np.unique(told)].sum(), chosen.sum())
        plan.notes.add("組を作れた権利の月", year.year, ok, 1)
        if ok:
            plan.groups.append(B.Group(b=b, e=e, pool=np.flatnonzero(pool), pick=chosen[pool], slot=m % 3))
    return plan


def jm16_refs(w: World, plan: Plan) -> dict[str, Plan]:
    big = [g for g in plan.groups if w.index[g.e].month in (3, 9)]
    return {"3 月と 9 月の権利の組だけ": Plan(plan.form, big), "それ以外の月の組だけ": Plan(plan.form, [g for g in plan.groups if w.index[g.e].month not in (3, 9)])}


def day_part(w: World, s: int, days: int = 20, least: int = 15) -> np.ndarray:
    """直近 days 営業日の、寄りから引けまでの値動きの合計（least 日以上ある会社だけ）。"""
    a = max(s - days + 1, 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return total(w.close[a:s + 1] / w.open[a:s + 1] - 1, least)


def total(x: np.ndarray, least: int) -> np.ndarray:
    on = np.isfinite(x)
    return np.where(on.sum(axis=0) >= least, np.where(on, x, 0.0).sum(axis=0), np.nan)


def jm17(w: World) -> Plan:
    return calendar(w, w.ends("2008-08"), 3, ranked(w, SMALL, lambda s: day_part(w, s), low=True), **SLOW)


def jm17_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return {"1 か月で入れ替える版": calendar(w, w.ends("2008-08"), 1, ranked(w, SMALL, lambda s: day_part(w, s), low=True), keep=True)}


def traded(w: World, s: int, days: int = 60) -> np.ndarray:
    """直近 days 営業日の、売買代金の合計 ÷ 時価総額（JM-20 の印）。"""
    return over(w.value[max(s - days + 1, 0):s + 1].sum(axis=0, dtype=float), w.company.as_of(s).v["cap"])


def jm18(w: World) -> Plan:
    def pick(s, held):
        on, quiet, move = w.target(s + 1, SMALL), traded(w, s), w.change(s - 20, s)
        half = on & np.isfinite(quiet)
        half = W.top(quiet, half, W.share(half.sum(), 50), low=True) & np.isfinite(move)
        sector = w.lists.sector[w.lists.use[s + 1]].astype(np.int64)
        many = np.bincount(sector[half], minlength=sector.max() + 1)
        mean = over(np.bincount(sector[half], weights=move[half], minlength=len(many)), many)
        pool = half & (many[sector] >= 5) & (sector != W.OTHERS)                  # 同じ業種の仲間が 5 社以上（自分も数える）
        return on, pool, W.top(move - mean[sector], pool, W.share(pool.sum(), 20), low=True)
    return calendar(w, w.ends("2008-08"), 3, pick, **SLOW)


def jm19(w: World) -> Plan:
    def score(s):
        a, t = w.last(int(w.month[s]) - 36), w.last(int(w.month[s]) - 12)
        return np.where((w.spell[s] >= 0) & (w.spell[s] <= a), w.change(a, t, exact=True), np.nan)
    return calendar(w, w.ends("2011-05"), 12, ranked(w, SMALL, score, low=True), slots=12, ramp=True, keep=True)


def jm20(w: World) -> Plan:
    return calendar(w, w.ends("2008-08"), 12, ranked(w, SMALL, lambda s: traded(w, s), low=True, median=1e7), slots=12, ramp=True, keep=True)


def jm21(w: World) -> Plan:
    ends = [w.last(f"{y}-12") - (2 if y >= 2019 else 3) for y in range(ROUNDS[0], ROUNDS[1] + 1) if w.last(f"{y - 1}-12") >= 0 and w.first(f"{y + 1}-01") < len(w.index)]

    def score(s):
        a = w.last(f"{w.index[s].year - 1}-12")
        return np.where(np.isfinite(w.close[a]), w.change(a, w.last(f"{w.index[s].year}-11")), np.nan)
    return calendar(w, ends, 2, ranked(w, ALL, score, low=True))


def jm22(w: World) -> Plan:
    def score(s):
        a = max(s - 9, 0)
        with np.errstate(invalid="ignore"):
            stuck = np.fmax.reduce(w.high[a:s + 1]) / np.fmin.reduce(w.low[a:s + 1]) - 1 <= 0.01 + W.TINY    # 買い取りの値段に張り付いた株
        return np.where(stuck, np.nan, w.spread(s))
    return calendar(w, w.ends("2009-05"), 1, ranked(w, ALL, score, low=True, line=True), line=True, keep=True)


def jm23(w: World) -> Plan:
    p = w.prices

    def score(s):
        m = int(w.month[s + 1])
        if m - 12 < w.month[0]:                                                   # 1 年前の同じ月が、データの始まりより前
            return np.full(len(w.codes), np.nan)
        a, z = w.first(m - 12), w.first(m - 11)
        ok = p.priced[a] & p.priced[z] & (w.spell[s] >= 0) & (w.spell[s] <= a)
        return np.where(ok, p.grow[z] / p.grow[a] - 1, np.nan)
    return calendar(w, w.ends("2009-05"), 1, ranked(w, ALL, score), keep=True)


# --------------------------------------------------------------------------- 業種
def jm24(w: World, small: bool = False) -> Plan:
    """small ＝ 参考の列: 業種の平均を、小さい会社どうしで作った版。"""
    plan_notes = Notes()

    def pick(s, held):
        on, k = w.target(s + 1, SMALL), w.lists.use[s + 1]
        sector = w.lists.sector[k].astype(np.int64)
        move = w.change(w.last(int(w.month[s]) - 1), s)
        base = (on if small else (w.lists.size[k] >= 1) & (w.lists.size[k] < W.OUTSIDE) & w.lists.stock[k]) & np.isfinite(move) & (sector != W.OTHERS)
        many = np.bincount(sector[base], minlength=sector.max() + 1)
        mean = np.where(many >= 3, over(np.bincount(sector[base], weights=move[base], minlength=len(many)), many), np.nan)
        pool = on & np.isfinite(mean[sector])
        have = np.bincount(sector[pool], minlength=len(mean)) > 0                 # 平均を出せて、小さい会社のいる業種
        plan_notes.add("平均を出せた業種（月ごとの合計）", w.index[s].year, have.sum())
        return on, pool, pool & W.top(mean, have, 7)[sector]
    plan = calendar(w, w.ends("2008-08"), 3, pick, kind=lambda s: w.lists.sector[w.lists.use[s + 1]].astype(np.int64), **SLOW)
    plan.notes = plan_notes
    return plan


def jm24_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return {"業種の平均を、小さい会社どうしで作った版": jm24(w, small=True)}


# --------------------------------------------------------------------------- 上場して間もない会社
def head(name: str) -> str:
    """会社の名前の、はじめの 2 文字（文字の幅をそろえ、空白と、会社の種類の言葉を取ってから）。"""
    return re.sub(r"\s|\(株\)|\(有\)|株式会社|有限会社|合同会社", "", unicodedata.normalize("NFKC", str(name)))[:2]


MOVED_N, REMADE_N, NEW_N = "2013 年 7 月に初めて出たので外した", "持株会社などへの作り替えとみて外した", "一覧に初めて出た会社"
SIZED_N = "作り替えとはみなさなかったが、初めて出た一覧で、もう規模の区分が付いていた会社"        # ふつうの上場なら、区分は後から付く。名前の変わった作り替えの、見落としの見当（数えるだけ）


def newcomers(w: World, notes: Notes) -> np.ndarray:
    """会社ごとの、月末の一覧に初めて出てきた月（通し番号。どの市場でも）。いつ上場したか分からない会社・外す会社は −1。"""
    li, out = w.lists, np.full(len(w.codes), -1, dtype=np.int64)
    left: dict[tuple[int, str], list[int]] = {}                                   # （最後に出た月, 名前の頭）→ 次の一覧で消えた、株の会社
    for k, j in zip(*np.nonzero(li.listed[:-1] & ~li.listed[1:] & li.stock[:-1]), strict=True):
        left.setdefault((int(li.months[k]), head(li.name[k, j])), []).append(int(j))
    first = np.argmax(li.listed, axis=0)
    for j in np.flatnonzero((first > 0) & li.stock.any(axis=0)):
        m, name = int(li.months[first[j]]), head(li.name[first[j], j])
        year = pd.Period(ordinal=m, freq="M").year
        notes.add(NEW_N, year)
        if m == pd.Period("2013-07", "M").ordinal:                                # 大証と東証が 1 つになった月
            notes.add(MOVED_N, year)
        elif name and any(i != j for back in range(3) for i in left.get((m - back, name), ())):
            notes.add(REMADE_N, year)
        else:
            out[j] = m
            if li.sized[first[j], j]:
                notes.add(SIZED_N, year)
    return out


def jm35(w: World) -> Plan:
    notes = Notes()
    born = newcomers(w, notes)

    def pick(s, held):
        on, age = w.target(s + 1, ALL), int(w.month[s]) - born
        return on, on, on & (born >= 0) & (age >= 6) & (age <= 36)
    plan = calendar(w, w.ends("2008-06"), 1, pick, least=10, keep=True)
    plan.notes = notes
    return plan


# --------------------------------------------------------------------------- 混ぜる
def window(w: World, s: int, months: int = 3) -> tuple[int, int]:
    """「この 3 か月」（s の月と、その前の 2 つの月）の、始まりの日と s の日（1970-01-01 からの日数）。"""
    start = pd.Period(ordinal=int(w.month[s]) - months + 1, freq="M").to_timestamp()
    return (start - pd.Timestamp(0)).days, (w.index[s] - pd.Timestamp(0)).days


def summed(w: World, s: int, value: np.ndarray) -> np.ndarray:
    """この 3 か月の開示の、value（発表の表と同じ並び。空は 0）の、会社ごとの合計。"""
    a, z = window(w, s)
    day = w.company.events["day"].to_numpy()
    on = (day >= a) & (day <= z) & np.isfinite(value)
    return np.bincount(w.company.events["j"].to_numpy()[on], weights=value[on], minlength=len(w.codes))


def raised(w: World, s: int) -> np.ndarray:
    """この 3 か月の、純利益の予想の変化率の合計（JM-38 の ③）。"""
    return summed(w, s, w.company.events["rev"].to_numpy(dtype=float))


def jm38(w: World, line: bool = True) -> Plan:
    def pick(s, held):
        on, wave = w.target(s + 1, ALL, finance=False), w.spread(s)
        calm = on & np.isfinite(wave)
        calm &= ~W.top(wave, calm, W.share(calm.sum(), 20))
        marks, strong = cheap_marks(w, s), over(earning(w, s), w.company.as_of(s).v["ta"])
        pool = calm & (np.isfinite(marks).sum(axis=0) >= 2) & np.isfinite(strong)
        score = W.mean_place(np.array([W.mean_place(marks, pool), strong, raised(w, s)]), pool)
        return on, pool, W.sell_line(score, pool, held if line else None)
    return calendar(w, w.ends("2009-06"), 1, pick, line=line, keep=True)


def jm38_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return {"売る線を使わない版（毎月、上位 20% にそろえる）": jm38(w, line=False)}


# --------------------------------------------------------------------------- 番号の表
PLANS: dict[int, Callable[[World], Plan]] = {1: jm1, 2: jm2, 3: jm3, 7: jm7, 8: jm8, 9: jm9, 16: jm16, 17: jm17, 18: jm18, 19: jm19, 20: jm20, 21: jm21,
                                             22: jm22, 23: jm23, 24: jm24, 35: jm35, 38: jm38}
REFS: dict[int, Callable[[World, Plan], dict[str, Plan]]] = {1: jm1_refs, 16: jm16_refs, 17: jm17_refs, 24: jm24_refs, 38: jm38_refs}


def plan(w: World, number: int) -> Plan:
    return PLANS[number](w)


def refs(w: World, number: int, of: Plan | None = None) -> dict[str, Plan]:
    """番号ごとの、参考の列（別の組の並び）。無ければ空。"""
    return REFS[number](w, of or plan(w, number)) if number in REFS else {}


__all__ = ["Notes", "Plan", "calendar", "plan", "ranked", "refs"]
